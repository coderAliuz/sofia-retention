from collections import Counter

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from retention import demo, services


class Command(BaseCommand):
    help = "Daily calculation: resume pauses, extend demo data, score risk."

    def handle(self, *args, **options):
        now = timezone.now()
        today = services.local_date(now)
        resumed = services.resume_expired_pauses(today)
        added = demo.simulate_until(today) if settings.DEMO_MODE else 0
        levels = Counter(score.level for score in services.recalculate(now=now))
        self.stdout.write(
            f"Снято с паузы: {resumed}, новых демо-событий: {added}. "
            f"Риск: высокий {levels['high']}, средний {levels['medium']}, низкий {levels['low']}"
        )
