"""Read-only aggregates for the dashboard pages."""
import datetime
from collections import Counter

from django.conf import settings
from django.db.models import Count
from django.db.models.functions import TruncDate
from django.utils import timezone

from retention.models import (
    ActivityEvent,
    Nudge,
    NudgeAction,
    Participant,
    RiskScore,
    SubscriptionEvent,
)
from retention.services import day_start

ACTIVITY_DAYS = 30
DELIVERED = (Nudge.Status.SENT, Nudge.Status.SIMULATED)
Action = NudgeAction.Action


def latest_scores():
    """Newest score of every active participant, highest risk first."""
    scores = (
        RiskScore.objects.filter(participant__status=Participant.Status.ACTIVE)
        .order_by("participant_id", "-computed_at", "-pk")
        .distinct("participant_id")
        .select_related("participant")
    )
    return sorted(scores, key=lambda s: (-s.score, s.participant.renewal_date, s.participant_id))


def overview():
    today = timezone.localdate()
    active = Participant.objects.filter(status=Participant.Status.ACTIVE)
    total = active.count()
    levels = Counter(score.level for score in latest_scores())
    expected = sum(levels[level] * weight for level, weight in settings.CHURN_WEIGHTS.items())

    start = today - datetime.timedelta(days=ACTIVITY_DAYS)
    per_day = dict(
        ActivityEvent.objects.filter(created_at__gte=day_start(start), created_at__lt=day_start(today))
        .annotate(day=TruncDate("created_at"))
        .values("day")
        .annotate(people=Count("participant_id", distinct=True))
        .values_list("day", "people")
    )
    days = [start + datetime.timedelta(days=i) for i in range(ACTIVITY_DAYS)]
    return {
        "active": total,
        "high": levels["high"],
        "medium": levels["medium"],
        "low": levels["low"],
        "renewals": active.filter(
            renewal_date__gte=today, renewal_date__lte=today + datetime.timedelta(days=7)
        ).count(),
        "churn": round(100 * expected / total, 1) if total else 0,
        "activity": [{"day": f"{day:%d.%m}", "people": per_day.get(day, 0)} for day in days],
    }


def _renewed_after(nudges):
    """Nudges followed by a renewal within the same subscription period."""
    renewals = {}
    for participant_id, created_at in SubscriptionEvent.objects.filter(
        type=SubscriptionEvent.Type.RENEWED
    ).values_list("participant_id", "created_at"):
        renewals.setdefault(participant_id, []).append(timezone.localdate(created_at))
    grace = datetime.timedelta(days=3)
    return sum(
        any(timezone.localdate(sent) <= day <= cycle + grace for day in renewals.get(person, []))
        for person, sent, cycle in nudges.values_list("participant_id", "sent_at", "cycle")
    )


def effectiveness():
    rows = []
    for kind in Nudge.Kind:
        nudges = Nudge.objects.filter(kind=kind)
        delivered = nudges.filter(status__in=DELIVERED)
        acted = NudgeAction.objects.filter(nudge__kind=kind)

        def with_action(*actions, source=acted):
            return source.filter(action__in=actions).values("nudge_id").distinct().count()

        sent = delivered.count()
        clicked = with_action(Action.CLICKED_CONTINUE, Action.ASKED_HELP)
        rows.append(
            {
                "kind": kind.label,
                "drafts": nudges.filter(status=Nudge.Status.DRAFT).count(),
                "sent": sent,
                "clicked": clicked,
                "click_rate": round(100 * clicked / sent) if sent else None,
                "paused": with_action(Action.PAUSED),
                "renewed": _renewed_after(delivered),
            }
        )
    return rows


def control_groups():
    """Renewals and cancellations: participants who get messages vs the control group."""
    groups = []
    for label, holdout in (("Получают сообщения", False), ("Контрольная группа", True)):
        counts = Counter(
            SubscriptionEvent.objects.filter(
                participant__is_holdout=holdout, type__in=["renewed", "cancelled"]
            ).values_list("type", flat=True)
        )
        decided = counts["renewed"] + counts["cancelled"]
        groups.append(
            {
                "label": label,
                "people": Participant.objects.filter(is_holdout=holdout).count(),
                "renewed": counts["renewed"],
                "cancelled": counts["cancelled"],
                "churn": round(100 * counts["cancelled"] / decided, 1) if decided else None,
            }
        )
    return groups
