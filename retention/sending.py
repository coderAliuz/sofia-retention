"""Delivery of a nudge: Telegram Bot API, or simulation for synthetic participants."""
import json
import logging
import time
import urllib.error
import urllib.request

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import Nudge, Participant

logger = logging.getLogger(__name__)

# Callback data is "n:<nudge id>:<button>"; the bot handles it.
BUTTONS = [
    ("Продолжить обучение", "continue"),
    ("Нужна помощь", "help"),
    ("Хочу отменить подписку", "cancel"),
]
PAUSE_BUTTONS = [("Поставить на паузу", "pause"), ("Всё равно отменить", "confirm_cancel")]
SENDABLE = (Nudge.Status.DRAFT, Nudge.Status.FAILED)
TIMEOUT_SECONDS = 10
ATTEMPTS = 3


def keyboard(nudge):
    buttons = PAUSE_BUTTONS if nudge.kind == Nudge.Kind.PAUSE_OFFER else BUTTONS
    return {
        "inline_keyboard": [
            [{"text": label, "callback_data": f"n:{nudge.pk}:{code}"}] for label, code in buttons
        ]
    }


def _post_to_telegram(chat_id, text, reply_markup):
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{settings.TELEGRAM_BOT_TOKEN}/sendMessage",
        data=json.dumps(
            {"chat_id": chat_id, "text": text, "reply_markup": reply_markup}
        ).encode(),
        headers={"Content-Type": "application/json"},
    )
    with _open(request) as response:
        if not json.load(response).get("ok"):
            raise RuntimeError("Telegram rejected the message")


def _open(request):
    """Retry failures that happen before the request is delivered (flaky Docker networking)."""
    for attempt in range(1, ATTEMPTS + 1):
        try:
            return urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS)
        except urllib.error.HTTPError:
            raise  # Telegram answered
        except urllib.error.URLError:
            if attempt == ATTEMPTS:
                raise
            time.sleep(1)


def can_send(nudge):
    status = nudge.participant.status
    if nudge.status not in SENDABLE or status == Participant.Status.CHURNED:
        return False
    return status == Participant.Status.ACTIVE or nudge.kind == Nudge.Kind.PAUSE_OFFER


@transaction.atomic
def send(nudge_id):
    """Send once. The row lock keeps two clicks from delivering the same message twice."""
    nudge = Nudge.objects.select_for_update().get(pk=nudge_id)
    if not can_send(nudge):
        return nudge
    chat_id = nudge.participant.telegram_id
    if chat_id is None:
        nudge.status = Nudge.Status.SIMULATED
    elif not settings.TELEGRAM_BOT_TOKEN:
        logger.warning("TELEGRAM_BOT_TOKEN is empty, nudge %s not sent", nudge.pk)
        nudge.status = Nudge.Status.FAILED
    else:
        try:
            _post_to_telegram(chat_id, nudge.text, keyboard(nudge))
            nudge.status = Nudge.Status.SENT
        except Exception as error:
            # The request URL contains the token, so only the error itself is logged.
            logger.warning("Telegram send failed for nudge %s: %s", nudge.pk, type(error).__name__)
            nudge.status = Nudge.Status.FAILED
    if nudge.status != Nudge.Status.FAILED:
        nudge.sent_at = timezone.now()
    nudge.save(update_fields=["status", "sent_at"])
    return nudge
