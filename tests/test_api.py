import datetime

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from retention.api.services import add_month
from retention.models import ActivityEvent, Participant, SubscriptionEvent

pytestmark = pytest.mark.django_db

TOKEN = "test-ingest-token"


@pytest.fixture
def api(settings):
    settings.INGEST_TOKEN = TOKEN
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {TOKEN}")
    return client


def participant(**changes):
    today = timezone.localdate()
    return {
        "external_id": "sofia-1",
        "name": "Иван",
        "tariff": "self",
        "joined_at": (timezone.now() - datetime.timedelta(days=30)).isoformat(),
        "renewal_date": str(today + datetime.timedelta(days=3)),
    } | changes


def create(api, **changes):
    return api.post("/api/participants/", participant(**changes), format="json")


def risk(api, external_id="sofia-1"):
    return api.get(f"/api/participants/{external_id}/risk/").json()


def event(event_id="e1", **changes):
    return {"event_id": event_id, "external_id": "sofia-1", "type": "login"} | changes


@pytest.mark.parametrize(
    "header, configured",
    [("", TOKEN), ("Bearer wrong", TOKEN), ("Bearer ", ""), ("Bearer change-me", "change-me")],
)
def test_token_is_required(settings, header, configured):
    settings.INGEST_TOKEN = configured
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=header)
    assert client.post("/api/events/", [], format="json").status_code == 401
    assert client.get("/api/participants/x/risk/").status_code == 401


def test_upsert(api):
    assert create(api).status_code == 201
    response = api.post(
        "/api/participants/", {"external_id": "sofia-1", "name": "Пётр"}, format="json"
    )
    assert response.status_code == 200
    person = Participant.objects.get()
    assert (person.name, person.tariff) == ("Пётр", "self")


@pytest.mark.parametrize(
    "changes", [{"tariff": "x"}, {"external_id": "demo-1"}, {"subscription_month": 0}]
)
def test_bad_participant(api, changes):
    assert create(api, **changes).status_code == 400
    assert not Participant.objects.exists()


def test_telegram_id_cannot_be_shared(api):
    create(api, telegram_id=5)
    assert create(api, external_id="sofia-2", telegram_id=5).status_code == 400


def test_event_changes_the_score_once(api):
    create(api)
    before = risk(api)
    response = api.post("/api/events/", event(), format="json")
    assert response.json() == {"created": 1, "duplicates": 0}
    after = risk(api)
    assert after["score"] < before["score"]
    assert api.post("/api/events/", [event()], format="json").json()["duplicates"] == 1
    assert ActivityEvent.objects.count() == 1


@pytest.mark.parametrize(
    "bad",
    [
        event("e2", external_id="nobody"),
        event("e2", type="dance"),
        event("e2", type="lesson_completed"),
        event("e2", type="lesson_completed", meta={"lesson": "one"}),
    ],
)
def test_bad_batch_saves_nothing(api, bad):
    create(api)
    response = api.post("/api/events/", {"events": [event(), bad]}, format="json")
    assert response.status_code == 400
    assert not ActivityEvent.objects.exists()


@pytest.mark.parametrize("body", [[], [event()] * 501, "text"])
def test_batch_size(api, body):
    assert api.post("/api/events/", body, format="json").status_code == 400


def test_subscription_events(api):
    create(api, renewal_date="2027-01-31", subscription_month=2)

    def send(event_id, kind):
        body = {"event_id": event_id, "external_id": "sofia-1", "type": kind}
        return api.post("/api/subscription-events/", body, format="json")

    assert send("s1", "renewed").status_code == 201
    assert send("s1", "renewed").json() == {"created": False}
    person = Participant.objects.get()
    assert (person.subscription_month, person.renewal_date) == (3, datetime.date(2027, 2, 28))

    send("s2", "paused")
    person.refresh_from_db()
    assert person.status == "paused" and person.renewal_date == datetime.date(2027, 3, 14)
    assert risk(api)["score"] is None

    send("s3", "resumed")
    send("s4", "cancelled")
    assert risk(api)["status"] == "churned"
    assert SubscriptionEvent.objects.count() == 4


def test_unknown_participant_risk(api):
    assert api.get("/api/participants/nobody/risk/").status_code == 404


def test_add_month_crosses_the_year():
    assert add_month(datetime.date(2026, 12, 15)) == datetime.date(2027, 1, 15)
