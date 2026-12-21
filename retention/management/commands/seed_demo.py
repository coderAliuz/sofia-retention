from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from retention import demo, services


class Command(BaseCommand):
    help = "Recreate synthetic participants, the lesson program and 60 days of events."

    def add_arguments(self, parser):
        parser.add_argument("--count", type=int, default=300)

    def handle(self, *args, **options):
        try:
            people, events = demo.seed(services.local_date(timezone.now()), options["count"])
        except ValueError as error:
            raise CommandError(str(error)) from error
        self.stdout.write(f"Создано участников: {people}, событий: {events}")
