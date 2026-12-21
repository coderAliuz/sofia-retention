from django.urls import path

from . import views

urlpatterns = [
    path("participants/", views.ParticipantUpsert.as_view()),
    path("events/", views.Events.as_view()),
    path("subscription-events/", views.SubscriptionEvents.as_view()),
    path("participants/<str:external_id>/risk/", views.Risk.as_view()),
]
