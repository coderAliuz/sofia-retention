"""Which message a participant should get, and creating it as a draft (TZ §6)."""
import datetime
import logging

from django.db import transaction
from django.utils import timezone

from . import prompts
from .llm import Writer
from .models import ActivityEvent, Lesson, Nudge, Participant, RiskScore
from .services import day_start, local_date

logger = logging.getLogger(__name__)

Kind = Nudge.Kind
DIGEST_DAYS_BEFORE = 5
WINBACK_EVERY_DAYS = 7
MILESTONE_LESSONS_LEFT = 3
STATS_DAYS = 30


def next_milestone(participant):
    """(name, lessons left) for the closest milestone not reached yet, or ("", 0)."""
    done = {
        meta.get("lesson")
        for meta in participant.events.filter(
            type=ActivityEvent.Type.LESSON_COMPLETED
        ).values_list("meta", flat=True)
    }
    lessons = list(Lesson.objects.filter(tariff=participant.tariff).order_by("number"))
    for target in (x for x in lessons if x.milestone and x.number not in done):
        left = sum(1 for x in lessons if x.number <= target.number and x.number not in done)
        return target.milestone, left
    return "", 0


def build_context(participant, today):
    events = list(
        participant.events.filter(
            created_at__gte=day_start(today - datetime.timedelta(days=STATS_DAYS - 1))
        ).values_list("type", "created_at")
    )
    risk = RiskScore.objects.filter(participant=participant).order_by("-computed_at").first()
    milestone, left = next_milestone(participant)
    return {
        # Synthetic names look like "Анна К."; personas like "Анна — высокий риск".
        "name": participant.name.split()[0],
        "tariff": participant.get_tariff_display(),
        "month": participant.subscription_month,
        "report_summary": participant.report_summary,
        "stats": {
            "active_days": len({local_date(at) for _, at in events}),
            "lessons": sum(1 for t, _ in events if t == ActivityEvent.Type.LESSON_COMPLETED),
            "homework": sum(1 for t, _ in events if t == ActivityEvent.Type.HOMEWORK_SUBMITTED),
        },
        "reasons": [reason["text_ru"] for reason in risk.reasons] if risk else [],
        "milestone": milestone,
        "lessons_left": left,
    }


def due_kind(participant, today):
    """The automatic message due today, or None. Order: digest, winback, milestone."""
    if participant.status != Participant.Status.ACTIVE or participant.is_holdout:
        return None
    nudges = participant.nudges.all()
    automatic = nudges.exclude(kind=Kind.PAUSE_OFFER)
    if automatic.filter(created_at__gte=day_start(today)).exists():
        return None
    drafts = set(nudges.filter(status=Nudge.Status.DRAFT).values_list("kind", flat=True))

    days_left = (participant.renewal_date - today).days
    if (
        0 <= days_left <= DIGEST_DAYS_BEFORE
        and Kind.DIGEST not in drafts
        and not nudges.filter(kind=Kind.DIGEST, cycle=participant.renewal_date).exists()
    ):
        return Kind.DIGEST

    risk = RiskScore.objects.filter(participant=participant).order_by("-computed_at").first()
    since = day_start(today - datetime.timedelta(days=WINBACK_EVERY_DAYS - 1))
    if (
        risk
        and risk.level == RiskScore.Level.HIGH
        and Kind.WINBACK not in drafts
        and not nudges.filter(kind=Kind.WINBACK, created_at__gte=since).exists()
    ):
        return Kind.WINBACK

    milestone, left = next_milestone(participant)
    if (
        milestone
        and left <= MILESTONE_LESSONS_LEFT
        and Kind.MILESTONE not in drafts
        and not nudges.filter(kind=Kind.MILESTONE, milestone=milestone).exists()
    ):
        return Kind.MILESTONE
    return None


def compose(kind, participant, today, writer):
    """Unsaved draft with LLM text, or the template when the LLM cannot provide one."""
    context = build_context(participant, today)
    text = writer.write(prompts.SYSTEM, prompts.user_prompt(kind, context))
    source = Nudge.Source.LLM
    if text and len(text) > prompts.LIMITS[kind]:
        logger.warning("LLM text for %s is too long (%s chars)", kind, len(text))
        text = None
    if not text:
        text, source = prompts.fallback_text(kind, context), Nudge.Source.TEMPLATE
    return Nudge(
        participant=participant,
        kind=kind,
        text=text,
        source=source,
        cycle=participant.renewal_date,
        milestone=context["milestone"] if kind == Kind.MILESTONE else "",
        created_at=timezone.now(),
    )


def _locked(participant):
    return Participant.objects.select_for_update().get(pk=participant.pk)


def generate_due(now=None, writer=None):
    """Create today's automatic drafts. Safe to run repeatedly."""
    today = local_date(now or timezone.now())
    writer = writer or Writer()
    created = []
    eligible = Participant.objects.filter(status=Participant.Status.ACTIVE, is_holdout=False)
    for participant in eligible:
        kind = due_kind(participant, today)
        if not kind:
            continue
        # The LLM call happens outside the transaction; the rules are checked again after it.
        nudge = compose(kind, participant, today, writer)
        with transaction.atomic():
            if due_kind(_locked(participant), today) == kind:
                nudge.save()
                created.append(nudge)
    return created


def pause_offer(participant, writer=None):
    """The pause offer for this subscription period; one per period."""
    today = local_date(timezone.now())
    existing = participant.nudges.filter(kind=Kind.PAUSE_OFFER, cycle=participant.renewal_date)
    if found := existing.first():
        return found
    nudge = compose(Kind.PAUSE_OFFER, participant, today, writer or Writer())
    with transaction.atomic():
        _locked(participant)
        if found := existing.first():
            return found
        nudge.save()
    return nudge


def create_manual(participant, writer=None):
    """The dashboard button: (draft, notice). The draft is None when none is allowed."""
    today = local_date(timezone.now())
    with transaction.atomic():
        participant = _locked(participant)
        if participant.status != Participant.Status.ACTIVE:
            return None, "Участник не активен, сообщения не отправляются"
        if participant.is_holdout:
            return None, "Участник в контрольной группе, сообщения не отправляются"
        own = participant.nudges.all()
        if draft := own.filter(status=Nudge.Status.DRAFT).exclude(kind=Kind.PAUSE_OFFER).first():
            return draft, "Есть неотправленный черновик, сначала отправьте его"
        days_left = (participant.renewal_date - today).days
        digest_done = own.filter(kind=Kind.DIGEST, cycle=participant.renewal_date).exists()
        kind = Kind.DIGEST if 0 <= days_left <= DIGEST_DAYS_BEFORE and not digest_done else Kind.WINBACK
        since = day_start(today - datetime.timedelta(days=WINBACK_EVERY_DAYS - 1))
        if kind == Kind.WINBACK and own.filter(kind=kind, created_at__gte=since).exists():
            return None, "Сообщение о возвращении уже создавалось за последние 7 дней"
    nudge = compose(kind, participant, today, writer or Writer())
    with transaction.atomic():
        _locked(participant)
        if draft := participant.nudges.filter(status=Nudge.Status.DRAFT, kind=kind).first():
            return draft, ""
        nudge.save()
    return nudge, ""
