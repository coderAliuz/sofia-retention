"""Synthetic participants and their behaviour.

Everything is derived from (external_id, day), so reruns give the same data.
The behaviour profile is part of the external id: demo-<profile>-<number>.
"""
import datetime
import random

from django.conf import settings
from django.db import transaction

from .models import ActivityEvent, Lesson, Participant, SubscriptionEvent, Tariff
from .services import day_start, local_date

SEED = 42
PREFIX = "demo-"
HISTORY_DAYS = 60
PERIOD = 30
DAY = datetime.timedelta(days=1)
Type = ActivityEvent.Type

SHARES = {"active": 0.50, "fading": 0.25, "stopped": 0.15, "new": 0.10}

# Telegram demo characters: (profile, name, tariff, joined days ago, replaces profile)
PERSONAS = [
    ("persona_low", "Мария — низкий риск", Tariff.PROFESSION, 45, "active"),
    ("persona_medium", "Олег — средний риск", Tariff.PROFESSION, 50, "fading"),
    ("persona_high", "Анна — высокий риск", Tariff.PROFESSION, 40, "stopped"),
]
PERSONA_HIGH_STOP_DAY = 30
PERSONA_MEDIUM_LAG_DAY = 24

FIRST_NAMES = [
    "Алина", "Борис", "Вера", "Глеб", "Дарья", "Егор", "Жанна", "Захар", "Инна", "Кирилл",
    "Лилия", "Максим", "Нина", "Павел", "Регина", "Семён", "Таисия", "Фёдор", "Эльвира", "Юрий",
]
LAST_INITIALS = "АБВГДЕЖЗИКЛМНОПРСТ"
STRENGTHS = [
    "эмпатия", "аналитическое мышление", "умение объяснять", "организованность",
    "креативность", "внимание к деталям", "инициативность",
]
GOALS = {
    Tariff.PROFESSION: [
        "сменить профессию и консультировать подростков",
        "получить первых платных клиентов",
        "запустить собственную практику профориентации",
    ],
    Tariff.SELF: [
        "понять, куда расти в карьере",
        "вернуть интерес к работе",
        "выстроить план развития на год",
    ],
}
TOPICS = [
    "Знакомство с программой", "Мои сильные стороны", "Ценности и мотивация", "Типы профессий",
    "Интересы и склонности", "Рынок труда", "Как ставить цели", "Навык слушать",
    "Интерпретация тестов", "Обратная связь", "Карьерные треки", "Практика консультации",
    "Работа с возражениями", "Портрет клиента", "План развития", "Личный бренд",
    "Упаковка услуг", "Ведение встречи", "Сложные случаи", "Этика консультанта",
    "Структура сайта", "Личный сайт", "Первые клиенты", "Итоги и следующий шаг",
]
MILESTONES = {
    Tariff.PROFESSION: {12: "Первый клиентский тест", 22: "Личный сайт"},
    Tariff.SELF: {12: "Карта сильных сторон", 22: "План развития"},
}


def _rng(*parts):
    return random.Random(":".join(str(p) for p in (SEED, *parts)))


def _profile(external_id):
    return external_id.split("-")[1]


def _traits(external_id):
    rng = _rng(external_id, "traits")
    profile = _profile(external_id)
    return {
        # Day after joining on which a fading or stopped participant changes behaviour.
        "change_day": PERSONA_HIGH_STOP_DAY if profile == "persona_high" else rng.randint(20, 90),
        "opens_report": profile in ("active", "persona_low")
        or (not profile.startswith("persona") and rng.random() < 0.6),
    }


def create_program():
    for tariff in Tariff:
        for number, title in enumerate(TOPICS, start=1):
            Lesson.objects.update_or_create(
                tariff=tariff,
                number=number,
                defaults={
                    "title": title,
                    "due_day": number * 4,
                    "milestone": MILESTONES[tariff].get(number, ""),
                },
            )


def day_events(participant, age, done, total_lessons):
    """Events of one day as [(type, meta)].

    `age` is days since joining. `done` holds progress and is updated in place:
    "lessons" (last completed number) and "report" (already opened).
    """
    profile = _profile(participant.external_id)
    persona = profile.startswith("persona")
    traits = _traits(participant.external_id)
    rng = _rng(participant.external_id, "day", age)

    if profile in ("stopped", "persona_high") and age >= traits["change_day"]:
        return []
    if profile in ("persona_low", "persona_high"):
        active = True
    elif profile == "persona_medium":
        active = age % 4 == 0
    else:
        chance = 0.75 if profile != "active" else 0.8
        if profile == "fading":
            chance *= max(0.0, 1 - max(0, age - traits["change_day"]) / 30)
        active = rng.random() < chance
    if not active:
        return []

    events = [(Type.LOGIN, {})]
    events += [(Type.CHAT_MESSAGE, {})] * (1 if persona else rng.randint(0, 3))
    if traits["opens_report"] and not done.get("report"):
        done["report"] = True
        events.append((Type.REPORT_OPENED, {}))

    lagging = (profile == "persona_medium" and age >= PERSONA_MEDIUM_LAG_DAY) or (
        profile == "persona_high" and age >= PERSONA_HIGH_STOP_DAY - 8
    )
    # Lessons whose due day has arrived or is about to.
    wanted = min(total_lessons, (age + 4) // 4)
    for _ in range(2):
        number = done.get("lessons", 0) + 1
        if lagging or number > wanted or (not persona and rng.random() > 0.9):
            break
        done["lessons"] = number
        events.append((Type.LESSON_COMPLETED, {"lesson": number}))

    if participant.tariff == Tariff.PROFESSION and profile != "persona_medium":
        if (profile == "persona_low" and age % 5 == 0) or rng.random() < 0.2:
            events.append((Type.HOMEWORK_SUBMITTED, {}))
        if age > 30 and rng.random() < 0.1:
            events.append((Type.CLIENT_TEST_CREATED, {}))
    if rng.random() < 0.3:
        events.append((Type.AI_ASSISTANT_USED, {}))
    return events


def _event_rows(participant, day, events):
    rng = _rng(participant.external_id, "time", day)
    start = day_start(day)
    return [
        ActivityEvent(
            event_id=f"{participant.external_id}:{day:%Y%m%d}:{index}",
            participant=participant,
            type=kind,
            meta=meta,
            created_at=start + datetime.timedelta(minutes=rng.randint(8 * 60, 23 * 60)),
        )
        for index, (kind, meta) in enumerate(events)
    ]


def _history(participant, today, total_lessons):
    """Activity up to yesterday: full for the last 60 days, only progress before that."""
    joined = local_date(participant.joined_at)
    rows, done = [], {}
    day = joined
    while day < today:
        events = day_events(participant, (day - joined).days, done, total_lessons)
        if (today - day).days > HISTORY_DAYS:
            events = [e for e in events if e[0] in (Type.LESSON_COMPLETED, Type.REPORT_OPENED)]
        rows += _event_rows(participant, day, events)
        day += DAY
    return rows


def _plan(total):
    """Profile for every participant except the personas."""
    counts = {name: round(total * share) for name, share in SHARES.items()}
    counts["active"] += total - sum(counts.values())
    for *_, replaced in PERSONAS:
        counts[replaced] -= 1
    return [name for name, count in counts.items() for _ in range(count)]


def _participant(external_id, name, tariff, joined_ago, today, holdout):
    month = joined_ago // PERIOD + 1
    joined = today - datetime.timedelta(days=joined_ago)
    rng = _rng(external_id, "report")
    return Participant(
        external_id=external_id,
        name=name,
        tariff=tariff,
        joined_at=day_start(joined) + datetime.timedelta(hours=8),
        subscription_month=month,
        renewal_date=joined + datetime.timedelta(days=PERIOD * month),
        is_holdout=holdout,
        report_summary=(
            f"Сильные стороны: {', '.join(rng.sample(STRENGTHS, 2))}. "
            f"Цель: {rng.choice(GOALS[tariff])}."
        ),
        simulated_until=today - DAY,
    )


@transaction.atomic
def seed(today, total=300):
    """Replace all synthetic participants. Real participants are not touched."""
    if total < 20:
        raise ValueError("total must be at least 20")
    create_program()
    Participant.objects.filter(external_id__startswith=PREFIX).delete()

    participants = []
    for number, profile in enumerate(_plan(total), start=1):
        external_id = f"{PREFIX}{profile}-{number:03}"
        rng = _rng(external_id, "person")
        change_day = _traits(external_id)["change_day"]
        if profile == "active":
            joined_ago = rng.randint(10, 150)
        elif profile == "fading":
            joined_ago = change_day + rng.randint(7, 35)
        elif profile == "stopped":
            joined_ago = change_day + rng.randint(8, 30)
        else:
            joined_ago = rng.randint(1, 25)
        participants.append(
            _participant(
                external_id,
                f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_INITIALS)}.",
                Tariff.PROFESSION if rng.random() < 0.7 else Tariff.SELF,
                joined_ago,
                today,
                rng.random() < settings.HOLDOUT_SHARE,
            )
        )
    for profile, name, tariff, joined_ago, _ in PERSONAS:
        participants.append(
            _participant(f"{PREFIX}{profile}-001", name, tariff, joined_ago, today, False)
        )

    Participant.objects.bulk_create(participants)
    rows = [row for p in participants for row in _history(p, today, len(TOPICS))]
    ActivityEvent.objects.bulk_create(rows, batch_size=2000)
    return len(participants), len(rows)


def _renew_or_cancel(participant, day, recent_days):
    keen = participant.external_id.startswith(f"{PREFIX}persona") or _rng(
        participant.external_id, "renew", day
    ).random() < (0.95 if recent_days >= 3 else 0.4)
    kind = SubscriptionEvent.Type.RENEWED if keen else SubscriptionEvent.Type.CANCELLED
    SubscriptionEvent.objects.get_or_create(
        event_id=f"{participant.external_id}:sub:{day:%Y%m%d}",
        defaults={"participant": participant, "type": kind, "created_at": day_start(day)},
    )
    if keen:
        participant.subscription_month += 1
        participant.renewal_date = day + datetime.timedelta(days=PERIOD)
    else:
        participant.status = Participant.Status.CHURNED


@transaction.atomic
def simulate_until(today):
    """Add events and renewals for the days since the last run, up to yesterday."""
    behind = Participant.objects.select_for_update().filter(simulated_until__lt=today - DAY)
    totals = {tariff: Lesson.objects.filter(tariff=tariff).count() for tariff in Tariff}
    added = 0
    for participant in behind:
        joined = local_date(participant.joined_at)
        history = list(participant.events.values_list("type", "meta", "created_at"))
        done = {
            "lessons": max(
                (m.get("lesson", 0) for t, m, _ in history if t == Type.LESSON_COMPLETED),
                default=0,
            ),
            "report": any(t == Type.REPORT_OPENED for t, _, _ in history),
        }
        active_days = {local_date(at) for _, _, at in history}

        rows = []
        day = participant.simulated_until + DAY
        while day < today:
            if participant.status == Participant.Status.ACTIVE:
                events = day_events(
                    participant, (day - joined).days, done, totals[participant.tariff]
                )
                if events:
                    active_days.add(day)
                    rows += _event_rows(participant, day, events)
                if participant.renewal_date <= day:
                    recent = sum(1 for d in active_days if 0 <= (day - d).days < 14)
                    _renew_or_cancel(participant, day, recent)
            day += DAY

        participant.simulated_until = today - DAY
        participant.save(
            update_fields=["simulated_until", "subscription_month", "renewal_date", "status"]
        )
        ActivityEvent.objects.bulk_create(rows, ignore_conflicts=True)
        added += len(rows)
    return added
