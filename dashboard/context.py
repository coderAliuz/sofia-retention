from retention.models import RunLog


def last_run(request):
    """Status of the latest calculation, shown in the header."""
    if not request.user.is_authenticated:
        return {}
    return {"last_run": RunLog.objects.order_by("-started_at", "-pk").first()}
