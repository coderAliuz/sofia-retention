from django.conf import settings
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Create or update the demo dashboard login from .env."

    def handle(self, *args, **options):
        if not settings.DEMO_USER or not settings.DEMO_PASSWORD:
            self.stdout.write("DEMO_USER / DEMO_PASSWORD не заданы, пропускаю")
            return
        user, _ = User.objects.get_or_create(username=settings.DEMO_USER)
        if user.is_staff:
            self.stdout.write("Пользователь с правами администратора не изменяется")
            return
        user.set_password(settings.DEMO_PASSWORD)
        user.save()
