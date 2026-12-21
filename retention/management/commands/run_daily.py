from django.core.management.base import BaseCommand, CommandError

from retention import daily


class Command(BaseCommand):
    help = "Daily calculation: resume pauses, extend demo data, score risk, draft messages."

    def handle(self, *args, **options):
        log = daily.acquire()
        if log is None:
            raise CommandError("Расчёт уже выполняется")
        self.stdout.write(daily.execute(log))
