import asyncio
import socket
from types import SimpleNamespace

import pytest
from asgiref.sync import sync_to_async
from django.db import connections
from django.utils import timezone

from retention import botflow, demo, llm, services
from retention.models import Nudge, NudgeAction, Participant, SubscriptionEvent

pytestmark = pytest.mark.django_db

ME = 1001


@pytest.fixture(autouse=True)
def seeded():
    demo.seed(timezone.localdate(), 40)
    services.recalculate()


def persona(kind="high"):
    return Participant.objects.get(external_id=f"demo-persona_{kind}-001")


def bound_nudge():
    botflow.choose(ME, persona().pk)
    owner = persona()
    return Nudge.objects.create(
        participant=owner, kind="winback", text="t", cycle=owner.renewal_date, status="sent"
    )


def buttons(reply):
    return [row[0]["callback_data"] for row in reply.keyboard["inline_keyboard"]]


def test_start_offers_three_personas():
    assert len(buttons(botflow.start())) == 3


def test_one_account_holds_one_persona():
    botflow.choose(ME, persona("low").pk)
    botflow.choose(ME, persona("high").pk)
    assert persona("high").telegram_id == ME and persona("low").telegram_id is None
    botflow.choose(2002, persona("high").pk)
    assert persona("high").telegram_id == 2002


def test_only_personas_can_be_chosen():
    other = Participant.objects.filter(external_id__contains="-active-").first()
    botflow.choose(ME, other.pk)
    other.refresh_from_db()
    assert other.telegram_id is None


def test_progress():
    assert botflow.progress(ME).text == botflow.NEED_START
    botflow.choose(ME, persona("low").pk)
    text = botflow.progress(ME).text
    assert "Баллы" in text and "из 24 уроков" in text


def test_buttons_are_recorded_once():
    nudge = bound_nudge()
    for code in ("continue", "continue", "help"):
        botflow.press(ME, f"n:{nudge.pk}:{code}")
    assert sorted(a.action for a in nudge.actions.all()) == ["asked_help", "clicked_continue"]


@pytest.mark.parametrize("sender, data", [(999, "continue"), (ME, "junk")])
def test_foreign_or_bad_button_does_nothing(sender, data):
    nudge = bound_nudge()
    assert botflow.press(sender, f"n:{nudge.pk}:{data}").text == botflow.STALE
    assert not NudgeAction.objects.exists()


def test_cancel_offers_pause_and_pause_shifts_renewal():
    nudge = bound_nudge()
    renewal = persona().renewal_date
    offer = botflow.press(ME, f"n:{nudge.pk}:cancel")
    again = botflow.press(ME, f"n:{nudge.pk}:cancel")
    assert buttons(offer) == buttons(again)
    pause = buttons(offer)[0]
    botflow.press(ME, pause)
    owner = persona()
    assert owner.status == "paused" and (owner.renewal_date - renewal).days == 14
    assert botflow.press(ME, pause).text == botflow.STALE
    assert SubscriptionEvent.objects.filter(participant=owner, type="paused").count() == 1
    actions = set(NudgeAction.objects.values_list("action", flat=True))
    assert actions == {"cancel_requested", "paused"}


def test_confirmed_cancel_and_new_demo():
    nudge = bound_nudge()
    offer = botflow.press(ME, f"n:{nudge.pk}:cancel")
    botflow.press(ME, buttons(offer)[1])
    assert persona().status == "churned"
    botflow.choose(ME, persona().pk)
    assert persona().status == "active"


@pytest.mark.django_db(transaction=True)
def test_handlers_answer():
    from bot import handlers

    sent = []

    async def answer(text, reply_markup=None):
        sent.append((text, reply_markup))

    message = SimpleNamespace(answer=answer, from_user=SimpleNamespace(id=ME))

    async def scenario():
        await handlers.on_start(message)
        await handlers.on_progress(message)
        # The ORM thread has its own connection; close it so the test database can be dropped.
        await sync_to_async(connections.close_all)()

    asyncio.run(scenario())
    assert len(sent[0][1].inline_keyboard) == 3
    assert sent[1][0] == botflow.NEED_START


@pytest.mark.parametrize(
    "message, calls_expected",
    [("ClientConnectorError: no route", 2), ("Request timeout error", 1)],
)
def test_only_failed_connects_are_retried(monkeypatch, message, calls_expected):
    from aiogram.exceptions import TelegramNetworkError

    from bot import network

    monkeypatch.setattr(network, "PAUSE_SECONDS", 0)
    calls = []

    async def make_request(bot, method):
        calls.append(1)
        if len(calls) == 1:
            raise TelegramNetworkError(method=None, message=message)
        return "sent"

    async def scenario():
        return await network.retry_connect(make_request, None, None)

    if calls_expected == 1:
        with pytest.raises(TelegramNetworkError):
            asyncio.run(scenario())
    else:
        assert asyncio.run(scenario()) == "sent"
    assert len(calls) == calls_expected


def test_session_uses_ipv4():
    from bot.network import make_session

    assert make_session()._connector_init["family"] == socket.AF_INET


@pytest.mark.parametrize("who, kind", [("high", "winback"), ("medium", "digest"), ("low", "milestone")])
def test_message_fits_the_risk_level(who, kind):
    botflow.choose(ME, persona(who).pk)
    assert botflow.auto_kind(ME) == kind
    reply = botflow.persona_message(ME, kind)
    assert len(reply.keyboard["inline_keyboard"]) == 3
    assert Nudge.objects.get(pk=reply.nudge_id).kind == kind


def test_persona_message_is_reused_and_rewritten_by_the_llm():
    botflow.choose(ME, persona().pk)
    first = botflow.persona_message(ME, "digest")

    class Provider:
        def complete(self, system, prompt):
            return "Текст от AI"

    second = botflow.persona_message(ME, "digest", llm.Writer(Provider()))
    assert second.nudge_id == first.nudge_id and second.text == "Текст от AI"
    assert botflow.persona_message(ME, "digest").text == "Текст от AI"


def test_no_demo_without_an_active_persona():
    assert botflow.demo_refusal(ME).text == botflow.NEED_START
    botflow.choose(ME, persona().pk)
    assert botflow.demo_refusal(ME) is None
    Participant.objects.filter(telegram_id=ME).update(status="churned")
    assert botflow.demo_refusal(ME) and botflow.persona_message(ME, "winback") is None


@pytest.mark.django_db(transaction=True)
def test_choosing_and_demo_send_messages(monkeypatch):
    from bot import handlers

    monkeypatch.setattr(handlers, "AUTO_DELAY_SECONDS", 0)
    monkeypatch.setattr(handlers, "DEMO_DELAY_SECONDS", 0)
    sent = []

    async def answer(text, reply_markup=None):
        sent.append((text, reply_markup))

    async def acknowledge():
        pass

    user = SimpleNamespace(id=ME)
    message = SimpleNamespace(answer=answer, from_user=user)
    anna = persona().pk
    callback = SimpleNamespace(
        answer=acknowledge, message=message, from_user=user, data=f"p:{anna}"
    )

    async def scenario():
        await handlers.on_persona(callback)
        chosen = len(sent)
        await handlers.on_demo(message)
        await sync_to_async(connections.close_all)()
        return chosen

    assert asyncio.run(scenario()) == 2  # confirmation and the winback
    assert len(sent) == 2 + len(botflow.DEMO_KINDS)
    assert all(markup for _, markup in sent[1:])
    kinds = set(Nudge.objects.filter(participant_id=anna, status="sent").values_list("kind", flat=True))
    assert kinds == {"digest", "milestone", "winback", "pause_offer"}
