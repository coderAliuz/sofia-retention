"""The daily calculation, shared by `run_daily` and the dashboard button."""
import datetime
import logging
import threading
from collections import Counter

from django.conf import settings
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from . import demo, nudges, sending, services
from .models import RunLog

logger = logging.getLogger(__name__)

STALE_AFTER = datetime.timedelta(minutes=30)


def acquire():
    """A RunLog for a new run, or None while another run is in progress."""
    RunLog.objects.filter(running=True, started_at__lt=timezone.now() - STALE_AFTER).update(
        running=False, ok=False, summary="Расчёт прерван", finished_at=timezone.now()
    )
    try:
        with transaction.atomic():
            return RunLog.objects.create()
    except IntegrityError:
        return None


def _calculate():
    now = timezone.now()
    today = services.local_date(now)
    resumed = services.resume_expired_pauses(today)
    added = demo.simulate_until(today) if settings.DEMO_MODE else 0
    levels = Counter(score.level for score in services.recalculate(now=now))
    created = nudges.generate_due(now=now)
    drafts = Counter(nudge.source for nudge in created)
    sent = 0
    if settings.AUTO_SEND:
        sent = sum(sending.send(n.pk).status in ("sent", "simulated") for n in created)
    return (
        f"Снято с паузы: {resumed}, новых демо-событий: {added}. "
        f"Риск: высокий {levels['high']}, средний {levels['medium']}, низкий {levels['low']}. "
        f"Черновиков: AI {drafts['llm']}, шаблон {drafts['template']}. Отправлено: {sent}"
    )


def execute(log):
    try:
        log.summary, log.ok = _calculate(), True
    except Exception:
        log.summary, log.ok = "Ошибка расчёта, подробности в журнале сервера", False
        raise
    finally:
        log.running, log.finished_at = False, timezone.now()
        log.save()
    return log.summary


def _in_thread(log):
    try:
        execute(log)
    except Exception:
        logger.exception("Daily calculation failed")
    finally:
        connection.close()


def start_in_background():
    """False if a run is already in progress."""
    log = acquire()
    if log is None:
        return False
    threading.Thread(target=_in_thread, args=(log,), daemon=True).start()
    return True
