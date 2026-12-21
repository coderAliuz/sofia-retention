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
    path("login/", views.LoginView.as_view(), name="login"),
    path("login/demo/", views.demo_login, name="demo_login"),
    path("logout/", auth_views.LogoutView.as_view(next_page="login"), name="logout"),
]
