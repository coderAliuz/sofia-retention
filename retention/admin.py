from django.contrib import admin

from .models import (
    ActivityEvent,
    Gamification,
    Lesson,
    LLMUsage,
    Nudge,
    NudgeAction,
    Participant,
    RiskScore,
    SubscriptionEvent,
)


@admin.register(Participant)
class ParticipantAdmin(admin.ModelAdmin):
    list_display = (
        "name", "external_id", "tariff", "subscription_month", "renewal_date", "status",
        "is_holdout",
    )
    list_filter = ("tariff", "status", "is_holdout")
    search_fields = ("name", "external_id")


@admin.register(ActivityEvent)
class ActivityEventAdmin(admin.ModelAdmin):
    list_display = ("participant", "type", "created_at")
    list_filter = ("type",)
    list_select_related = ("participant",)
    raw_id_fields = ("participant",)


@admin.register(SubscriptionEvent)
class SubscriptionEventAdmin(admin.ModelAdmin):
    list_display = ("participant", "type", "created_at")
    list_filter = ("type",)
    list_select_related = ("participant",)
    raw_id_fields = ("participant",)


@admin.register(Lesson)
class LessonAdmin(admin.ModelAdmin):
    list_display = ("tariff", "number", "title", "due_day", "milestone")
    list_filter = ("tariff",)


@admin.register(RiskScore)
class RiskScoreAdmin(admin.ModelAdmin):
    list_display = ("participant", "score", "level", "computed_at")
    list_filter = ("level",)
    list_select_related = ("participant",)
    raw_id_fields = ("participant",)


class NudgeActionInline(admin.TabularInline):
    model = NudgeAction
    extra = 0


@admin.register(Nudge)
class NudgeAdmin(admin.ModelAdmin):
    list_display = ("participant", "kind", "status", "source", "cycle", "sent_at")
    list_filter = ("kind", "status")
    list_select_related = ("participant",)
    raw_id_fields = ("participant",)
    inlines = [NudgeActionInline]


@admin.register(Gamification)
class GamificationAdmin(admin.ModelAdmin):
    list_display = ("participant", "points", "streak_days", "last_active_date")
    list_select_related = ("participant",)
    raw_id_fields = ("participant",)


@admin.register(LLMUsage)
class LLMUsageAdmin(admin.ModelAdmin):
    list_display = ("date", "requests")
