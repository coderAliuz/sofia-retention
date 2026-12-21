from django.db import IntegrityError
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from retention import services
from retention.models import Participant

from . import serializers
from .services import add_events, add_subscription_event

MAX_BATCH = 500


class ParticipantUpsert(APIView):
    def post(self, request):
        external_id = request.data.get("external_id") if isinstance(request.data, dict) else None
        existing = (
            Participant.objects.filter(external_id=external_id).first() if external_id else None
        )
        serializer = serializers.ParticipantSerializer(
            existing, data=request.data, partial=existing is not None
        )
        serializer.is_valid(raise_exception=True)
        try:
            person = serializer.save()
        except IntegrityError as error:
            raise ValidationError("Conflicting external_id or telegram_id, retry") from error
        services.recalculate(Participant.objects.filter(pk=person.pk))
        code = status.HTTP_200_OK if existing else status.HTTP_201_CREATED
        return Response({"external_id": person.external_id, "created": not existing}, status=code)


class Events(APIView):
    """One event, a list, or {"events": [...]}. The batch is applied all or nothing."""

    def post(self, request):
        body = request.data
        if isinstance(body, dict):
            body = body.get("events", [body])
        if not isinstance(body, list) or not 0 < len(body) <= MAX_BATCH:
            raise ValidationError(f"Send 1 to {MAX_BATCH} events")
        serializer = serializers.ActivityEventSerializer(data=body, many=True)
        serializer.is_valid(raise_exception=True)
        created, duplicates = add_events(serializer.validated_data)
        return Response(
            {"created": created, "duplicates": duplicates},
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class SubscriptionEvents(APIView):
    def post(self, request):
        serializer = serializers.SubscriptionEventSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        created = add_subscription_event(serializer.validated_data)
        return Response(
            {"created": created},
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class Risk(APIView):
    def get(self, request, external_id):
        person = get_object_or_404(Participant, external_id=external_id)
        score = None
        if person.status == Participant.Status.ACTIVE:
            score = person.risk_scores.order_by("-computed_at").first()
        return Response(
            {
                "external_id": person.external_id,
                "status": person.status,
                "score": score.score if score else None,
                "level": score.level if score else None,
                "reasons": score.reasons if score else [],
                "computed_at": score.computed_at if score else None,
            }
        )
