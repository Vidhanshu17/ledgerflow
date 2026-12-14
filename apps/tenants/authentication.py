import hmac
from dataclasses import dataclass

from django.utils import timezone
from drf_spectacular.extensions import OpenApiAuthenticationExtension
from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed

from .models import APIKey, Organization
from .services import hash_raw_key


@dataclass(frozen=True)
class TenantPrincipal:
    """Lightweight authenticated principal attached to request.user."""

    organization: Organization
    api_key: APIKey

    @property
    def is_authenticated(self) -> bool:
        return True

    @property
    def is_anonymous(self) -> bool:
        return False


class APIKeyAuthentication(BaseAuthentication):
    keyword = "X-API-Key"

    def authenticate(self, request):
        raw_key = request.headers.get(self.keyword)
        if not raw_key:
            return None

        if len(raw_key) < 16:
            raise AuthenticationFailed("Malformed API key.")

        prefix = raw_key[:12]
        candidate = (
            APIKey.objects.select_related("organization")
            .filter(prefix=prefix, revoked_at__isnull=True, organization__is_active=True)
            .first()
        )
        if candidate is None:
            raise AuthenticationFailed("Invalid or revoked API key.")

        expected_hash = candidate.hashed_key
        provided_hash = hash_raw_key(raw_key)
        if not hmac.compare_digest(expected_hash, provided_hash):
            raise AuthenticationFailed("Invalid or revoked API key.")

        APIKey.objects.filter(pk=candidate.pk).update(last_used_at=timezone.now())
        principal = TenantPrincipal(organization=candidate.organization, api_key=candidate)
        return (principal, candidate)

    def authenticate_header(self, request) -> str:
        return self.keyword


class APIKeyAuthenticationScheme(OpenApiAuthenticationExtension):
    target_class = "apps.tenants.authentication.APIKeyAuthentication"
    name = "ApiKeyAuth"

    def get_security_definition(self, auto_schema):
        return {
            "type": "apiKey",
            "in": "header",
            "name": "X-API-Key",
        }
