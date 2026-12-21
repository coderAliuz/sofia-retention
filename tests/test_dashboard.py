import datetime

import pytest
from django.contrib.auth.models import User
from django.core.management import CommandError, call_command
from django.urls import reverse
from django.utils import timezone

from dashboard import queries
from retention import daily, demo, sending, services
from retention.models import Nudge, NudgeAction, Participant, RiskScore, RunLog, SubscriptionEvent

pytestmark = pytest.mark.django_db


@pytest.fixture
def seeded():
    demo.seed(timezone.localdate(), 40)
    services.recalculate()


@pytest.fixture
def viewer(client):
    client.force_login(User.objects.create_user("viewer"))
    return client


def person(**fields):
    defaults = {
        "external_id": "x1",
        "name": "Анна",
        "tariff": "self",
        "renewal_date": timezone.localdate() + datetime.timedelta(days=20),
        "is_holdout": False,
    }
    return Participant.objects.create(**defaults | fields)


def anna():
    return Participant.objects.get(external_id="demo-persona_high-001")


@pytest.mark.parametrize("name", ["overview", "risk", "effectiveness"])
def test_login_is_required(client, name):
    response = client.get(reverse(name))
    assert response.status_code == 302 and reverse("login") in response.url


def test_pages_render(viewer, seeded):
    for name in ("overview", "risk", "effectiveness"):
        assert viewer.get(reverse(name)).status_code == 200
    page = viewer.get(reverse("participant", args=[anna().pk]))
    assert "Анна — высокий риск" in page.content.decode()


def test_risk_filter(viewer, seeded):
    page = viewer.get(reverse("risk"), {"level": "high"}).context["page"]
    assert page and {s.level for s in page} == {"high"}
    scores = [s.score for s in viewer.get(reverse("risk")).context["page"]]
    assert scores == sorted(scores, reverse=True)


def test_overview_numbers(seeded):
    data = queries.overview()
    assert data["active"] == 40 == data["high"] + data["medium"] + data["low"]
    expected = data["high"] * 0.6 + data["medium"] * 0.25 + data["low"] * 0.08
    assert data["churn"] == round(100 * expected / 40, 1)
    assert len(data["activity"]) == 30 and data["activity"][-1]["people"] > 0


def test_generate_then_send(viewer, seeded):
    url = reverse("generate", args=[anna().pk])
    viewer.post(url)
    again = viewer.post(url, follow=True)
    assert "Есть неотправленный черновик" in again.content.decode()
    nudge = Nudge.objects.get()  # the second click shows the same draft
    assert (nudge.kind, nudge.status) == ("winback", "draft")
    assert nudge.text in viewer.get(reverse("participant", args=[anna().pk])).content.decode()

    viewer.post(reverse("send", args=[nudge.pk]))
    nudge.refresh_from_db()
    assert nudge.status == "simulated" and nudge.sent_at
    viewer.post(url)  # winback is limited to once a week
    assert Nudge.objects.count() == 1


@pytest.mark.parametrize("fields", [{"is_holdout": True}, {"status": "paused"}])
def test_no_manual_message_for_excluded(viewer, fields):
    viewer.post(reverse("generate", args=[person(**fields).pk]))
    assert not Nudge.objects.exists()


@pytest.mark.parametrize("name, args", [("generate", [1]), ("send", [1]), ("run", [])])
def test_actions_need_post(viewer, name, args):
    assert viewer.get(reverse(name, args=args)).status_code == 405


def draft(owner):
    return Nudge.objects.create(
        participant=owner, kind="winback", text="t", cycle=owner.renewal_date
    )


@pytest.mark.parametrize("fails, status", [(False, "sent"), (True, "failed")])
def test_telegram_delivery(monkeypatch, settings, fails, status):
    settings.TELEGRAM_BOT_TOKEN = "test-token"
    calls = []

    def post(chat_id, text, markup):
        calls.append((chat_id, markup))
        if fails:
            raise OSError("down")

    monkeypatch.setattr(sending, "_post_to_telegram", post)
    nudge = draft(person(telegram_id=555))
    assert sending.send(nudge.pk).status == status
    sending.send(nudge.pk)
    # A delivered message is never repeated; a failed one may be retried.
    assert len(calls) == (2 if fails else 1)
    assert calls[0][1]["inline_keyboard"][0][0]["callback_data"] == f"n:{nudge.pk}:continue"


def test_churned_participant_is_not_messaged():
    nudge = draft(person(status="churned"))
    assert sending.send(nudge.pk).status == "draft"


def test_effectiveness_numbers():
    owner = person()
    nudge = draft(owner)
    sending.send(nudge.pk)
    NudgeAction.objects.create(nudge=nudge, action="clicked_continue")
    NudgeAction.objects.create(nudge=nudge, action="asked_help")
    SubscriptionEvent.objects.create(participant=owner, type="renewed")
    row = next(r for r in queries.effectiveness() if r["kind"] == "Возвращение")
    assert (row["sent"], row["clicked"], row["click_rate"], row["renewed"]) == (1, 1, 100, 1)
    messaged, control = queries.control_groups()
    assert (messaged["churn"], control["churn"]) == (0.0, None)


def test_button_runs_the_calculation(viewer, seeded, monkeypatch, settings):
    settings.DEMO_MODE = True
    monkeypatch.setattr(daily.threading.Thread, "start", lambda self: self._target(*self._args))
    monkeypatch.setattr(daily.connection, "close", lambda: None)
    viewer.post(reverse("run"))
    log = RunLog.objects.get()
    assert log.ok and not log.running
    assert "Черновиков" in log.summary
    assert Nudge.objects.exists()


def test_only_one_run_at_a_time():
    log = daily.acquire()
    assert daily.acquire() is None
    with pytest.raises(CommandError):
        call_command("run_daily")
    RunLog.objects.filter(pk=log.pk).update(started_at=timezone.now() - daily.STALE_AFTER * 2)
    assert daily.acquire() is not None


def test_auto_send(settings):
    settings.AUTO_SEND = True
    person(renewal_date=timezone.localdate() + datetime.timedelta(days=3))
    call_command("run_daily")
    assert Nudge.objects.get().status == "simulated"
    assert RiskScore.objects.exists()


def test_demo_user(client, settings):
    settings.DEMO_USER, settings.DEMO_PASSWORD = "demo", "secret-pass"
    call_command("ensure_demo_user")
    call_command("ensure_demo_user")
    assert client.login(username="demo", password="secret-pass")
    assert not User.objects.get().is_staff


def test_demo_button_logs_in(client, settings):
    settings.DEMO_MODE, settings.DEMO_USER, settings.DEMO_PASSWORD = True, "demo", "secret-pass"
    call_command("ensure_demo_user")
    assert reverse("demo_login") in client.get(reverse("login")).content.decode()
    assert client.post(reverse("demo_login")).url == reverse("overview")
    assert client.get(reverse("overview")).status_code == 200


def test_logout_returns_to_login_page(viewer):
    response = viewer.post(reverse("logout"))
    assert response.status_code == 302 and response.url == reverse("login")


@pytest.mark.parametrize("demo_mode, is_staff", [(False, False), (True, True)])
def test_demo_button_is_refused(client, settings, demo_mode, is_staff):
    settings.DEMO_MODE, settings.DEMO_USER = demo_mode, "demo"
    User.objects.create_user("demo", is_staff=is_staff)
    assert reverse("demo_login") not in client.get(reverse("login")).content.decode()
    assert client.post(reverse("demo_login")).status_code == 404
