import random
import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone


def new_event_id():
    return uuid.uuid4().hex


def draw_holdout():
    return random.random() < settings.HOLDOUT_SHARE


class Tariff(models.TextChoices):
    PROFESSION = "profession", "Профессия"
    SELF = "self", "Для себя"


class Participant(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "Активен"
        PAUSED = "paused", "На паузе"
        CHURNED = "churned", "Отписался"

    external_id = models.CharField("ID в Sofia", max_length=64, unique=True)
    name = models.CharField("Имя", max_length=120)
    telegram_id = models.BigIntegerField("Telegram ID", null=True, blank=True, unique=True)
    tariff = models.CharField("Тариф", max_length=16, choices=Tariff.choices)
    joined_at = models.DateTimeField("Дата вступления", default=timezone.now)
    subscription_month = models.PositiveSmallIntegerField("Месяц подписки", default=1)
    renewal_date = models.DateField("Дата продления")
    status = models.CharField("Статус", max_length=8, choices=Status.choices, default=Status.ACTIVE)
    paused_until = models.DateField("Пауза до", null=True, blank=True)
    is_holdout = models.BooleanField("Контрольная группа", default=draw_holdout)
    report_summary = models.TextField("Выжимка из AI-отчёта", blank=True)
    # Set only for synthetic participants: the last day filled with demo events.
    simulated_until = models.DateField(null=True, blank=True, editable=False)

    class Meta:
        verbose_name = "участник"
        verbose_name_plural = "участники"
        ordering = ["name", "pk"]

    def __str__(self):
        return self.name


class ActivityEvent(models.Model):
    class Type(models.TextChoices):
        LOGIN = "login", "Вход"
        LESSON_COMPLETED = "lesson_completed", "Урок пройден"
        HOMEWORK_SUBMITTED = "homework_submitted", "Задание сдано"
        CHAT_MESSAGE = "chat_message", "Сообщение в чате"
        REPORT_OPENED = "report_opened", "Отчёт открыт"
        AI_ASSISTANT_USED = "ai_assistant_used", "AI-помощник"
        CLIENT_TEST_CREATED = "client_test_created", "Создан клиентский тест"

    event_id = models.CharField("ID события", max_length=64, unique=True, default=new_event_id)
    participant = models.ForeignKey(Participant, on_delete=models.CASCADE, related_name="events")
    type = models.CharField("Тип", max_length=32, choices=Type.choices)
    created_at = models.DateTimeField("Время", default=timezone.now)
    meta = models.JSONField("Данные", default=dict, blank=True)

    class Meta:
        verbose_name = "событие активности"
        verbose_name_plural = "события активности"
        ordering = ["-created_at", "-pk"]
        indexes = [models.Index(fields=["participant", "created_at"])]

    def __str__(self):
        return f"{self.participant}: {self.get_type_display()}"


class SubscriptionEvent(models.Model):
    class Type(models.TextChoices):
        RENEWED = "renewed", "Продление"
        CANCELLED = "cancelled", "Отмена"
        PAUSED = "paused", "Пауза"
        RESUMED = "resumed", "Возобновление"

    event_id = models.CharField("ID события", max_length=64, unique=True, default=new_event_id)
    participant = models.ForeignKey(
        Participant, on_delete=models.CASCADE, related_name="subscription_events"
    )
    type = models.CharField("Тип", max_length=16, choices=Type.choices)
    created_at = models.DateTimeField("Время", default=timezone.now)

    class Meta:
        verbose_name = "событие подписки"
        verbose_name_plural = "события подписки"
        ordering = ["-created_at", "-pk"]

    def __str__(self):
        return f"{self.participant}: {self.get_type_display()}"


class Lesson(models.Model):
    tariff = models.CharField("Тариф", max_length=16, choices=Tariff.choices)
    number = models.PositiveSmallIntegerField("Номер")
    title = models.CharField("Название", max_length=200)
    due_day = models.PositiveSmallIntegerField("Ожидается на день")
    milestone = models.CharField("Этап", max_length=100, blank=True)

    class Meta:
        verbose_name = "урок"
        verbose_name_plural = "уроки"
        ordering = ["tariff", "number"]
        constraints = [
            models.UniqueConstraint(fields=["tariff", "number"], name="unique_lesson_number")
        ]

    def __str__(self):
        return f"{self.get_tariff_display()} {self.number}. {self.title}"


class RiskScore(models.Model):
    class Level(models.TextChoices):
        LOW = "low", "Низкий"
        MEDIUM = "medium", "Средний"
        HIGH = "high", "Высокий"

    participant = models.ForeignKey(
        Participant, on_delete=models.CASCADE, related_name="risk_scores"
    )
    score = models.PositiveSmallIntegerField("Балл")
    level = models.CharField("Уровень", max_length=8, choices=Level.choices)
    reasons = models.JSONField("Причины", default=list, blank=True)
    computed_at = models.DateTimeField("Рассчитан", default=timezone.now)

    class Meta:
        verbose_name = "оценка риска"
        verbose_name_plural = "оценки риска"
        ordering = ["-computed_at", "-pk"]
        get_latest_by = ["computed_at", "pk"]
        indexes = [models.Index(fields=["participant", "computed_at"])]
        constraints = [
            models.CheckConstraint(condition=models.Q(score__lte=100), name="risk_score_max_100")
        ]

    def __str__(self):
        return f"{self.participant}: {self.score} ({self.get_level_display()})"


class Nudge(models.Model):
    class Kind(models.TextChoices):
        DIGEST = "digest", "Дайджест"
        WINBACK = "winback", "Возвращение"
        PAUSE_OFFER = "pause_offer", "Предложение паузы"
        MILESTONE = "milestone", "Этап"

    class Source(models.TextChoices):
        LLM = "llm", "AI"
        TEMPLATE = "template", "Шаблон"

    class Channel(models.TextChoices):
        TELEGRAM = "telegram", "Telegram"

    class Status(models.TextChoices):
        DRAFT = "draft", "Черновик"
        SENT = "sent", "Отправлено"
        SIMULATED = "simulated", "Симуляция"
        FAILED = "failed", "Ошибка"

    participant = models.ForeignKey(Participant, on_delete=models.CASCADE, related_name="nudges")
    kind = models.CharField("Тип", max_length=16, choices=Kind.choices)
    text = models.TextField("Текст")
    channel = models.CharField(
        "Канал", max_length=16, choices=Channel.choices, default=Channel.TELEGRAM
    )
    status = models.CharField("Статус", max_length=10, choices=Status.choices, default=Status.DRAFT)
    cycle = models.DateField("Период подписки (дата продления)")
    milestone = models.CharField("Этап", max_length=100, blank=True)
    source = models.CharField(
        "Автор текста", max_length=8, choices=Source.choices, default=Source.TEMPLATE
    )
    created_at = models.DateTimeField("Создано", default=timezone.now)
    sent_at = models.DateTimeField("Отправлено", null=True, blank=True)

    class Meta:
        verbose_name = "сообщение"
        verbose_name_plural = "сообщения"
        ordering = ["-created_at", "-pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["participant", "kind", "cycle"],
                condition=models.Q(kind__in=["digest", "pause_offer"]),
                name="unique_nudge_per_cycle",
            ),
            models.UniqueConstraint(
                fields=["participant", "milestone"],
                condition=models.Q(kind="milestone"),
                name="unique_nudge_per_milestone",
            ),
        ]

    def __str__(self):
        return f"{self.participant}: {self.get_kind_display()}"


class NudgeAction(models.Model):
    class Action(models.TextChoices):
        CLICKED_CONTINUE = "clicked_continue", "Продолжить обучение"
        ASKED_HELP = "asked_help", "Нужна помощь"
        CANCEL_REQUESTED = "cancel_requested", "Хочет отменить"
        PAUSED = "paused", "Поставил на паузу"
        CANCEL_CONFIRMED = "cancel_confirmed", "Подтвердил отмену"

    nudge = models.ForeignKey(Nudge, on_delete=models.CASCADE, related_name="actions")
    action = models.CharField("Действие", max_length=20, choices=Action.choices)
    created_at = models.DateTimeField("Время", default=timezone.now)

    class Meta:
        verbose_name = "реакция на сообщение"
        verbose_name_plural = "реакции на сообщения"
        ordering = ["-created_at", "-pk"]

    def __str__(self):
        return f"{self.nudge}: {self.get_action_display()}"


class Gamification(models.Model):
    participant = models.OneToOneField(
        Participant, on_delete=models.CASCADE, related_name="gamification"
    )
    points = models.PositiveIntegerField("Баллы", default=0)
    streak_days = models.PositiveIntegerField("Дней подряд", default=0)
    last_active_date = models.DateField("Последняя активность", null=True, blank=True)
    milestones = models.JSONField("Этапы", default=list, blank=True)

    class Meta:
        verbose_name = "геймификация"
        verbose_name_plural = "геймификация"

    def __str__(self):
        return f"{self.participant}: {self.points}"


class LLMUsage(models.Model):
    """Requests per day, for LLM_DAILY_LIMIT."""

    date = models.DateField("Дата", unique=True)
    requests = models.PositiveIntegerField("Запросов", default=0)

    class Meta:
        verbose_name = "расход LLM"
        verbose_name_plural = "расход LLM"
        ordering = ["-date"]

    def __str__(self):
        return f"{self.date}: {self.requests}"


class RunLog(models.Model):
    """One daily calculation; at most one can be running."""

    started_at = models.DateTimeField("Начат", default=timezone.now)
    finished_at = models.DateTimeField("Закончен", null=True, blank=True)
    running = models.BooleanField("Выполняется", default=True)
    ok = models.BooleanField("Успешно", default=False)
    summary = models.TextField("Итог", blank=True)

    class Meta:
        verbose_name = "расчёт"
        verbose_name_plural = "расчёты"
        ordering = ["-started_at", "-pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["running"], condition=models.Q(running=True), name="one_running_run"
            )
        ]

    def __str__(self):
        return f"{self.started_at:%d.%m %H:%M}"
