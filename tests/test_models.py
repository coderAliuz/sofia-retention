import datetime

import pytest
from django.db import IntegrityError
from django.urls import reverse

from retention.models import ActivityEvent, Nudge, Participant

pytestmark = pytest.mark.django_db

CYCLE = datetime.date(2026, 1, 31)


@pytest.fixture
def participant():
    return Participant.objects.create(
        external_id="p1", name="Анна", tariff="profession", renewal_date=CYCLE
    )


@pytest.mark.parametrize("share, expected", [(0.0, False), (1.0, True)])
def test_holdout_follows_share(settings, share, expected):
    settings.HOLDOUT_SHARE = share
    p = Participant.objects.create(
        external_id="p2", name="Иван", tariff="self", renewal_date=CYCLE
    )
    assert p.is_holdout is expected


def test_event_id_is_unique(participant):
    ActivityEvent.objects.create(event_id="e1", participant=participant, type="login")
    with pytest.raises(IntegrityError):
        ActivityEvent.objects.create(event_id="e1", participant=participant, type="login")


def test_one_digest_per_cycle(participant):
    Nudge.objects.create(participant=participant, kind="digest", text="a", cycle=CYCLE)
    with pytest.raises(IntegrityError):
        Nudge.objects.create(participant=participant, kind="digest", text="b", cycle=CYCLE)


def test_winback_may_repeat_in_cycle(participant):
    for text in ("a", "b"):
        Nudge.objects.create(participant=participant, kind="winback", text=text, cycle=CYCLE)
    assert participant.nudges.count() == 2


@pytest.mark.parametrize(
    "model",
    [
        "participant", "activityevent", "subscriptionevent", "lesson",
        "riskscore", "nudge", "gamification", "llmusage",
    ],
)
def test_admin_pages_open(admin_client, model):
    assert admin_client.get(reverse(f"admin:retention_{model}_changelist")).status_code == 200
    assert admin_client.get(reverse(f"admin:retention_{model}_add")).status_code == 200
