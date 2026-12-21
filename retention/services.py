"""Database side of the daily calculation: facts, risk scores, gamification, pauses."""
import datetime
from collections import Counter, defaultdict

from django.db import transaction
from django.utils import timezone

from .models import (
    ActivityEvent,
    Gamification,
    Lesson,
    Participant,
    RiskScore,
    SubscriptionEvent,
    Tariff,
)
from .scoring import Facts, score_risk

Type = ActivityEvent.Type

POINTS = {
    Type.LESSON_COMPLETED: 10,
    Type.HOMEWORK_SUBMITTED: 20,
    Type.CLIENT_TEST_CREATED: 10,
    Type.REPORT_OPENED: 5,
    Type.AI_ASSISTANT_USED: 3,
    Type.LOGIN: 2,
    Type.CHAT_MESSAGE: 1,
}
CHAT_DAILY_CAP = 5


def local_date(moment):
    return timezone.localtime(moment).date()


def day_start(day):
    return timezone.make_aware(datetime.datetime.combine(day, datetime.time.min))


def _load_events(participants, today):
    rows = ActivityEvent.objects.filter(
        participant__in=participants,
        created_at__lt=day_start(today + datetime.timedelta(days=1)),
    ).values_list("participant_id", "type", "created_at", "meta")
    events = defaultdict(list)
    for participant_id, kind, created_at, meta in rows.iterator():
        events[participant_id].append((kind, local_date(created_at), meta))
    return events


def _completed_lessons(events):
    return {
        meta.get("lesson") for kind, _, meta in events if kind == Type.LESSON_COMPLETED
    } - {None}


def build_facts(participant, events, lessons, today):
    joined = local_date(participant.joined_at)
    age = [(today - day).days for _, day, _ in events]
    due = {lesson.number for lesson in lessons if lesson.due_day < (today - joined).days}
    homework_days = [day for kind, day, _ in events if kind == Type.HOMEWORK_SUBMITTED]
    return Facts(
        today=today,
        joined=joined,
        last_active=max((day for _, day, _ in events), default=None),
        recent_events=sum(1 for a in age if a < 7),
        previous_events=sum(1 for a in age if 7 <= a < 14),
        lessons_done=len(_completed_lessons(events) & due),
        lessons_due=len(due),
        has_homework=participant.tariff == Tariff.PROFESSION,
        last_homework=max(homework_days, default=None),
        report_opened=any(kind == Type.REPORT_OPENED for kind, _, _ in events),
        renewal_date=participant.renewal_date,
        subscription_month=participant.subscription_month,
    )


def game_stats(events, lessons, today):
    points = 0
    chat_per_day = Counter()
    for kind, day, _ in events:
        if kind == Type.CHAT_MESSAGE:
            chat_per_day[day] += 1
            if chat_per_day[day] > CHAT_DAILY_CAP:
                continue
        points += POINTS[kind]

    days = {day for _, day, _ in events}
    # A streak is still alive if the last active day was yesterday.
    day = today if today in days else today - datetime.timedelta(days=1)
    streak = 0
    while day in days:
        streak += 1
        day -= datetime.timedelta(days=1)

    done = _completed_lessons(events)
    return {
        "points": points,
        "streak_days": streak,
        "last_active_date": max(days, default=None),
        "milestones": [x.milestone for x in lessons if x.milestone and x.number in done],
    }


@transaction.atomic
def recalculate(participants=None, now=None):
    """Recompute risk and gamification. Keeps one RiskScore per participant per day."""
    now = now or timezone.now()
    today = local_date(now)
    if participants is None:
        participants = Participant.objects.all()
    participants = list(participants.select_for_update())
    events = _load_events(participants, today)
    lessons = defaultdict(list)
    for lesson in Lesson.objects.all():
        lessons[lesson.tariff].append(lesson)

    scores = []
    for participant in participants:
        own = events[participant.pk]
        Gamification.objects.update_or_create(
            participant=participant,
            defaults=game_stats(own, lessons[participant.tariff], today),
        )
        if participant.status != Participant.Status.ACTIVE:
            continue
        result = score_risk(build_facts(participant, own, lessons[participant.tariff], today))
        scores.append(
            RiskScore(
                participant=participant,
                score=result.score,
                level=result.level,
                reasons=result.reasons,
                computed_at=now,
            )
        )

    RiskScore.objects.filter(
        participant__in=participants,
        computed_at__gte=day_start(today),
        computed_at__lt=day_start(today + datetime.timedelta(days=1)),
    ).delete()
    RiskScore.objects.bulk_create(scores)
    return scores


@transaction.atomic
def resume_expired_pauses(today):
    paused = Participant.objects.select_for_update().filter(
        status=Participant.Status.PAUSED, paused_until__lte=today
    )
    count = 0
    for participant in paused:
        participant.status = Participant.Status.ACTIVE
        participant.paused_until = None
        participant.save(update_fields=["status", "paused_until"])
        SubscriptionEvent.objects.create(
            participant=participant, type=SubscriptionEvent.Type.RESUMED
        )
        count += 1
    return count
