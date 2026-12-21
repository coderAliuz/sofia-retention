from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth import views as auth_views
from django.contrib.auth.models import User
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from retention import daily, nudges, sending
from retention.models import Gamification, Nudge, Participant, RiskScore

from . import queries

PAGE_SIZE = 50
EVENTS_SHOWN = 60


def demo_account():
    """The passwordless demo login, or None when it is not offered. Never a staff account."""
    if not settings.DEMO_MODE or not settings.DEMO_USER:
        return None
    return User.objects.filter(
        username=settings.DEMO_USER, is_active=True, is_staff=False, is_superuser=False
    ).first()


class LoginView(auth_views.LoginView):
    template_name = "dashboard/login.html"

    def get_context_data(self, **kwargs):
        return super().get_context_data(demo=demo_account() is not None, **kwargs)


@require_POST
def demo_login(request):
    user = demo_account()
    if user is None:
        raise Http404
    login(request, user)
    return redirect("overview")


@login_required
def overview(request):
    data = queries.overview()
    chart = {
        "levels": [data["high"], data["medium"], data["low"]],
        "activity": data["activity"],
    }
    return render(request, "dashboard/overview.html", {"data": data, "chart": chart})


@login_required
def risk(request):
    level = request.GET.get("level", "")
    scores = queries.latest_scores()
    if level in RiskScore.Level.values:
        scores = [s for s in scores if s.level == level]
    else:
        level = ""
    today = timezone.localdate()
    page = Paginator(scores, PAGE_SIZE).get_page(request.GET.get("page"))
    for score in page:
        score.days_left = (score.participant.renewal_date - today).days
    context = {"page": page, "level": level, "levels": RiskScore.Level.choices}
    return render(request, "dashboard/risk.html", context)


@login_required
def participant(request, pk):
    person = get_object_or_404(Participant, pk=pk)
    person_nudges = list(person.nudges.prefetch_related("actions"))
    for nudge in person_nudges:
        nudge.participant = person
        nudge.can_send = sending.can_send(nudge)
    context = {
        "person": person,
        "risk": person.risk_scores.order_by("-computed_at").first(),
        "game": Gamification.objects.filter(participant=person).first(),
        "nudges": person_nudges,
        "events": person.events.all()[:EVENTS_SHOWN],
    }
    return render(request, "dashboard/participant.html", context)


@login_required
@require_POST
def generate(request, pk):
    person = get_object_or_404(Participant, pk=pk)
    _, error = nudges.create_manual(person)
    if error:
        messages.warning(request, error)
    return redirect("participant", pk=person.pk)


@login_required
@require_POST
def send(request, pk):
    nudge = get_object_or_404(Nudge, pk=pk)
    result = sending.send(nudge.pk)
    if result.status == Nudge.Status.SENT:
        messages.success(request, "Сообщение отправлено в Telegram")
    elif result.status == Nudge.Status.SIMULATED:
        messages.success(request, "У участника нет Telegram: отправка сымитирована")
    else:
        messages.error(request, "Не удалось отправить сообщение")
    return redirect("participant", pk=nudge.participant_id)


@login_required
def effectiveness(request):
    context = {
        "rows": queries.effectiveness(),
        "groups": queries.control_groups(),
        "demo": settings.DEMO_MODE,
    }
    return render(request, "dashboard/effectiveness.html", context)


@login_required
@require_POST
def run(request):
    if daily.start_in_background():
        messages.success(request, "Расчёт запущен")
    else:
        messages.warning(request, "Расчёт уже выполняется")
    return redirect("overview")
