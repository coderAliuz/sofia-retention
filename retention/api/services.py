"""Writes coming from Sofia."""
import calendar
import datetime

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from retention import services
from retention.models import ActivityEvent, Participant, SubscriptionEvent

PAUSE = datetime.timedelta(days=14)


def add_month(day):
    year, month = (day.year + 1, 1) if day.month == 12 else (day.year, day.month + 1)
    return day.replace(
        year=year, month=month, day=min(day.day, calendar.monthrange(year, month)[1])
    )


def _participants(external_ids):
    found = {
        p.external_id: p for p in Participant.objects.filter(external_id__in=external_ids)
    }
    if unknown := sorted(set(external_ids) - set(found)):
        raise ValidationError({"external_id": f"Unknown participants: {', '.join(unknown[:10])}"})
    return found


@transaction.atomic
def add_events(items):
    """Returns (created, duplicates) and rescores the affected participants."""
    people = _participants([item["external_id"] for item in items])
    unique = {item["event_id"]: item for item in items}
    existing = set(
        ActivityEvent.objects.filter(event_id__in=unique).values_list("event_id", flat=True)
    )
    new = [item for event_id, item in unique.items() if event_id not in existing]
    ActivityEvent.objects.bulk_create(
        [
            ActivityEvent(
                event_id=item["event_id"],
                participant=people[item["external_id"]],
                type=item["type"],
                meta=item["meta"],
                created_at=item.get("created_at") or timezone.now(),
            )
            for item in new
        ],
        ignore_conflicts=True,
    )
    if new:
        ids = {people[item["external_id"]].pk for item in new}
        services.recalculate(Participant.objects.filter(pk__in=ids))
    return len(new), len(items) - len(new)


@transaction.atomic
def add_subscription_event(data):
    """False if this event_id was already applied."""
    pk = _participants([data["external_id"]])[data["external_id"]].pk
    person = Participant.objects.select_for_update().get(pk=pk)
    moment = data.get("created_at") or timezone.now()
    _, created = SubscriptionEvent.objects.get_or_create(
        event_id=data["event_id"],
        defaults={"participant": person, "type": data["type"], "created_at": moment},
    )
    if not created:
        return False

    Type, Status = SubscriptionEvent.Type, Participant.Status
    if data["type"] == Type.RENEWED:
        person.status, person.paused_until = Status.ACTIVE, None
        person.subscription_month += 1
        person.renewal_date = add_month(person.renewal_date)
    elif data["type"] == Type.CANCELLED:
        person.status, person.paused_until = Status.CHURNED, None
    elif data["type"] == Type.PAUSED:
        if person.status != Status.PAUSED:
            person.status = Status.PAUSED
            person.paused_until = services.local_date(moment) + PAUSE
            person.renewal_date += PAUSE
    else:
        person.status, person.paused_until = Status.ACTIVE, None
    person.save()
    services.recalculate(Participant.objects.filter(pk=person.pk))
    return True
