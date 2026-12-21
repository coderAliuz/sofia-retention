from django.contrib.auth import views as auth_views
from django.urls import path

from . import views

urlpatterns = [
    path("", views.overview, name="overview"),
    path("risk/", views.risk, name="risk"),
    path("participants/<int:pk>/", views.participant, name="participant"),
    path("participants/<int:pk>/generate/", views.generate, name="generate"),
    path("nudges/<int:pk>/send/", views.send, name="send"),
    path("effectiveness/", views.effectiveness, name="effectiveness"),
    path("run/", views.run, name="run"),
    path(
        "login/",
        auth_views.LoginView.as_view(template_name="dashboard/login.html"),
        name="login",
    ),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
]
