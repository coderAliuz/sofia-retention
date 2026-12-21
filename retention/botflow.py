"""What the Telegram bot does, without any Telegram library (TZ §7)."""
import datetime
from dataclasses import dataclass

from django.db import transaction
from django.utils import timezone

from . import nudges, sending, services
from .demo import PREFIX
from .llm import Writer
from .models import (
    ActivityEvent,
    Gamification,
    Lesson,
    Nudge,
    NudgeAction,
    Participant,
    RiskScore,
    SubscriptionEvent,
)

Status = Participant.Status
Action = NudgeAction.Action
PERSONA_PREFIX = f"{PREFIX}persona"
PAUSE_DAYS = 14
BAR_WIDTH = 12
Kind = Nudge.Kind
# The message a persona gets right after being chosen, by its risk level.
KIND_BY_LEVEL = {
    RiskScore.Level.HIGH: Kind.WINBACK,
    RiskScore.Level.MEDIUM: Kind.DIGEST,
    RiskScore.Level.LOW: Kind.MILESTONE,
}
# /demo order: the pause offer goes last because its buttons change the subscription.
DEMO_KINDS = [Kind.DIGEST, Kind.MILESTONE, Kind.WINBACK, Kind.PAUSE_OFFER]

NEED_START = "Чтобы начать, отправьте /start и выберите персонажа."
STALE = "Это предложение уже не действует."


@dataclass
class Reply:
    text: str
    keyboard: dict | None = None
    nudge_id: int | None = None  # to be marked as sent once delivered
    bound: bool = False  # a persona was just chosen


def _personas():
    return Participant.objects.filter(external_id__startswith=PERSONA_PREFIX).order_by(
        "external_id"
    )


def start():
    rows = [[{"text": p.name, "callback_data": f"p:{p.pk}"}] for p in _personas()]
    if not rows:
        return Reply("Демо-данные ещё не созданы. Запустите seed_demo.")
    return Reply(
        "Здравствуйте! Это демо Sofia Retention. Выберите, за кого хотите посмотреть:",
        {"inline_keyboard": rows},
    )


@transaction.atomic
def choose(telegram_id, pk):
    """Bind this Telegram account to a persona and restore the persona for a new demo."""
    persona = _personas().select_for_update().filter(pk=pk).first()
    if persona is None:
        return Reply(NEED_START)
    Participant.objects.filter(telegram_id=telegram_id).exclude(pk=persona.pk).update(
        telegram_id=None
    )
    persona.telegram_id = telegram_id
    persona.status = Status.ACTIVE
    persona.paused_until = None
    persona.save(update_fields=["telegram_id", "status", "paused_until"])
    persona.nudges.filter(
        kind=Nudge.Kind.PAUSE_OFFER, cycle=persona.renewal_date
    ).delete()
    services.recalculate(Participant.objects.filter(pk=persona.pk))
    return Reply(
        f"Теперь вы — «{persona.name}». Сообщения из дашборда будут приходить сюда.\n"
        "/progress — ваш прогресс, /demo — все виды сообщений.",
        bound=True,
    )


def _bound_persona(telegram_id):
    return _personas().filter(telegram_id=telegram_id).first()


def auto_kind(telegram_id):
    """The kind of message that fits the persona's current risk level, or None."""
    persona = _bound_persona(telegram_id)
    if persona is None or persona.status != Status.ACTIVE:
        return None
    score = persona.risk_scores.order_by("-computed_at").first()
    return KIND_BY_LEVEL[score.level] if score else None


def demo_refusal(telegram_id):
    """Why /demo cannot run now, or None."""
    persona = _bound_persona(telegram_id)
    if persona is None:
        return Reply(NEED_START)
    if persona.status != Status.ACTIVE:
        return Reply("Подписка персонажа приостановлена или отменена. Нажмите /start и выберите заново.")
    return None


def persona_message(telegram_id, kind, writer=None):
    """A message of this kind for the bound persona, ignoring the repeat rules (demo only).

    An existing one is reused; a template text is rewritten if the LLM is available now.
    """
    persona = _bound_persona(telegram_id)
    if persona is None or persona.status != Status.ACTIVE:
        return None
    existing = persona.nudges.filter(kind=kind)
    if kind == Kind.MILESTONE:
        milestone, _ = nudges.next_milestone(persona)
        if not milestone:
            return None
        existing = existing.filter(milestone=milestone)
    else:
        existing = existing.filter(cycle=persona.renewal_date)
    nudge = existing.first()
    if nudge is None or nudge.source == Nudge.Source.TEMPLATE:
        today = services.local_date(timezone.now())
        fresh = nudges.compose(kind, persona, today, writer or Writer())
        if nudge is None:
            fresh.save()
            nudge = fresh
        elif fresh.source == Nudge.Source.LLM:
            nudge.text, nudge.source = fresh.text, fresh.source
            nudge.save(update_fields=["text", "source"])
    nudge.participant = persona
    return Reply(nudge.text, sending.keyboard(nudge), nudge_id=nudge.pk)


def mark_sent(nudge_id):
    Nudge.objects.filter(pk=nudge_id).update(status=Nudge.Status.SENT, sent_at=timezone.now())


def progress(telegram_id):
    person = Participant.objects.filter(telegram_id=telegram_id).first()
    if person is None:
        return Reply(NEED_START)
    lessons = list(Lesson.objects.filter(tariff=person.tariff))
    done = {
        meta.get("lesson")
        for meta in person.events.filter(type=ActivityEvent.Type.LESSON_COMPLETED).values_list(
            "meta", flat=True
        )
    }
    count = sum(1 for lesson in lessons if lesson.number in done)
    filled = round(BAR_WIDTH * count / len(lessons)) if lessons else 0
    game = Gamification.objects.filter(participant=person).first()
    lines = [
        f"Баллы: {game.points if game else 0}",
        f"Дней подряд: {game.streak_days if game else 0}",
        f"{'▰' * filled}{'▱' * (BAR_WIDTH - filled)} {count} из {len(lessons)} уроков",
    ]
    milestone, left = nudges.next_milestone(person)
    if milestone:
        lines.append(f"Следующий этап: «{milestone}», осталось уроков: {left}")
    return Reply("\n".join(lines))


def _record(nudge, action):
    NudgeAction.objects.get_or_create(nudge=nudge, action=action)


def _offer_pause(person, original):
    if person.status == Status.CHURNED:
        return Reply("Подписка уже отменена.")
    _record(original, Action.CANCEL_REQUESTED)
    offer = nudges.pause_offer(person)
    if offer.status != Nudge.Status.SENT:
        offer.status, offer.sent_at = Nudge.Status.SENT, timezone.now()
        offer.save(update_fields=["status", "sent_at"])
    offer.participant = person
    return Reply(offer.text, sending.keyboard(offer))


def _subscription_event(person, kind):
    SubscriptionEvent.objects.create(participant=person, type=kind)


@transaction.atomic
def _decide(nudge_id, person_pk, code):
    """Accept the pause or confirm the cancellation."""
    person = Participant.objects.select_for_update().get(pk=person_pk)
    nudge = person.nudges.get(pk=nudge_id)
    if nudge.kind != Nudge.Kind.PAUSE_OFFER or person.status == Status.CHURNED:
        return Reply(STALE)
    if code == "pause":
        # A button from an earlier period must not pause the subscription again.
        if person.status != Status.ACTIVE or nudge.cycle != person.renewal_date:
            return Reply(STALE)
        pause = datetime.timedelta(days=PAUSE_DAYS)
        person.status = Status.PAUSED
        person.paused_until = services.local_date(timezone.now()) + pause
        person.renewal_date += pause
        person.save(update_fields=["status", "paused_until", "renewal_date"])
        _subscription_event(person, SubscriptionEvent.Type.PAUSED)
        _record(nudge, Action.PAUSED)
        return Reply(
            f"Готово: пауза до {person.paused_until:%d.%m}. Прогресс сохранён, "
            f"следующее продление — {person.renewal_date:%d.%m}."
        )
    person.status = Status.CHURNED
    person.paused_until = None
    person.save(update_fields=["status", "paused_until"])
    _subscription_event(person, SubscriptionEvent.Type.CANCELLED)
    _record(nudge, Action.CANCEL_CONFIRMED)
    return Reply("Подписка отменена. Спасибо, что были с нами — будем рады видеть вас снова.")


def press(telegram_id, data):
    """A button under a nudge: callback data is "n:<nudge id>:<button>"."""
    try:
        _, raw_id, code = data.split(":")
        nudge_id = int(raw_id)
    except ValueError:
        return Reply(STALE)
    # Callback data can be forged, so the nudge must belong to the sender.
    nudge = Nudge.objects.select_related("participant").filter(
        pk=nudge_id, participant__telegram_id=telegram_id
    ).first()
    if nudge is None:
        return Reply(STALE)
    if code == "continue":
        _record(nudge, Action.CLICKED_CONTINUE)
        return Reply("Отлично! Откройте следующий урок на платформе. /progress покажет, где вы сейчас.")
    if code == "help":
        _record(nudge, Action.ASKED_HELP)
        return Reply("Передали команде Sofia — с вами свяжутся.")
    if code == "cancel":
        return _offer_pause(nudge.participant, nudge)
    if code in ("pause", "confirm_cancel"):
        return _decide(nudge.pk, nudge.participant_id, code)
    return Reply(STALE)
