from rest_framework import serializers

from retention.demo import PREFIX
from retention.models import ActivityEvent, Participant, SubscriptionEvent


class ParticipantSerializer(serializers.ModelSerializer):
    """Upsert by external_id. Status is changed only by subscription events."""

    class Meta:
        model = Participant
        fields = [
            "external_id", "name", "telegram_id", "tariff", "joined_at", "subscription_month",
            "renewal_date", "report_summary",
        ]
        # The existing row is passed as `instance`, so uniqueness is checked against others.
        extra_kwargs = {"subscription_month": {"min_value": 1}}

    def validate_external_id(self, value):
        if value.startswith(PREFIX):
            raise serializers.ValidationError(f"The '{PREFIX}' prefix is reserved for demo data")
        return value


class _EventSerializer(serializers.Serializer):
    event_id = serializers.CharField(max_length=64)
    external_id = serializers.CharField(max_length=64)
    created_at = serializers.DateTimeField(required=False)


class ActivityEventSerializer(_EventSerializer):
    type = serializers.ChoiceField(choices=ActivityEvent.Type.choices)
    meta = serializers.DictField(required=False, default=dict)

    def validate(self, data):
        if data["type"] == ActivityEvent.Type.LESSON_COMPLETED:
            lesson = data["meta"].get("lesson")
            if type(lesson) is not int or lesson < 1:
                raise serializers.ValidationError(
                    {"meta": "lesson_completed needs a positive integer meta.lesson"}
                )
        return data


class SubscriptionEventSerializer(_EventSerializer):
    type = serializers.ChoiceField(choices=SubscriptionEvent.Type.choices)
