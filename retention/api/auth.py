import hmac

from django.conf import settings
from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed


class IngestTokenAuthentication(BaseAuthentication):
    """`Authorization: Bearer <INGEST_TOKEN>`. An unset or example token rejects everything."""

    def authenticate(self, request):
        token = settings.INGEST_TOKEN
        header = request.headers.get("Authorization", "")
        if token in ("", "change-me") or not hmac.compare_digest(
            header.encode(), f"Bearer {token}".encode()
        ):
            raise AuthenticationFailed("Invalid token")
        return None

    def authenticate_header(self, request):
        return "Bearer"
