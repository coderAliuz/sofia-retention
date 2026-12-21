import datetime

import pytest
from django.core.management import call_command
from django.utils import timezone

from retention import demo, services
from retention.models import ActivityEvent, Participant, RiskScore, SubscriptionEvent

pytestmark = pytest.mark.django_db

PERSONA_LEVELS = {"persona_low": "low", "persona_medium": "medium", "persona_high": "high"}


@pytest.fixture(autouse=True)
def demo_mode(settings):
    settings.DEMO_MODE = True


def today():
    return services.local_date(timezone.now())


def persona_levels():
    return {
        profile: RiskScore.objects.filter(
            participant__external_id=f"demo-{profile}-001"
        ).latest().level
        for profile in PERSONA_LEVELS
    }


def snapshot():
    return (
        ActivityEvent.objects.count(),
        RiskScore.objects.count(),
        SubscriptionEvent.objects.count(),
    )


def test_seed_creates_the_planned_population():
    call_command("seed_demo")
    ids = list(Participant.objects.values_list("external_id", flat=True))
    by_profile = {name: sum(f"-{name}-" in i for i in ids) for name in demo.SHARES}
    assert len(ids) == 300
    assert by_profile == {"active": 149, "fading": 74, "stopped": 44, "new": 30}
    oldest = ActivityEvent.objects.filter(type="login").earliest("created_at")
    assert (today() - services.local_date(oldest.created_at)).days == demo.HISTORY_DAYS


def test_seed_is_repeatable_and_keeps_real_participants():
    real = Participant.objects.create(
        external_id="sofia-1", name="Real", tariff="self", renewal_date=today()
    )
    events = ActivityEvent.objects.values_list("event_id", "type", "created_at").order_by("event_id")
    demo.seed(today(), 40)
    first = list(events)
    demo.seed(today(), 40)
    assert list(events.all()) == first
    assert Participant.objects.filter(pk=real.pk).exists()


def test_personas_have_their_levels():
    demo.seed(today(), 40)
    services.recalculate()
    assert persona_levels() == PERSONA_LEVELS


def test_run_daily_twice_adds_nothing():
    demo.seed(today(), 40)
    call_command("run_daily")
    before = snapshot()
    call_command("run_daily")
    assert snapshot() == before


def test_demo_does_not_go_stale():
    demo.seed(today(), 100)
    later = timezone.now() + datetime.timedelta(days=45)
    assert demo.simulate_until(services.local_date(later)) > 0
    scores = services.recalculate(now=later)
    assert sum(score.level == "low" for score in scores) > len(scores) / 3
    assert persona_levels() == PERSONA_LEVELS
    assert SubscriptionEvent.objects.filter(type="renewed").exists()
    assert SubscriptionEvent.objects.filter(type="cancelled").exists()


def test_new_event_lowers_the_score():
    demo.seed(today(), 40)
    anna = Participant.objects.filter(external_id="demo-persona_high-001")
    services.recalculate(anna)
    before = RiskScore.objects.get().score
    ActivityEvent.objects.create(participant=anna.get(), type="login")
    services.recalculate(anna)
    assert RiskScore.objects.get().score < before


def test_paused_are_resumed_and_not_scored_before_that():
    person = Participant.objects.create(
        external_id="sofia-2", name="P", tariff="self", renewal_date=today(),
        status="paused", paused_until=today() + datetime.timedelta(days=3),
    )
    assert services.recalculate() == []
    assert services.resume_expired_pauses(today()) == 0
    assert services.resume_expired_pauses(today() + datetime.timedelta(days=3)) == 1
    person.refresh_from_db()
    assert person.status == "active"
