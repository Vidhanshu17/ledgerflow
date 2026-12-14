import hashlib
import secrets

from django.utils import timezone

from .models import APIKey, Organization

KEY_PREFIX = "lf_live_"


def hash_raw_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def create_api_key(*, organization: Organization, name: str) -> tuple[APIKey, str]:
    """
    Creates a new tenant API key.
    Returns (APIKey instance, plaintext_key). Plaintext key is never persisted.
    """
    raw_key = f"{KEY_PREFIX}{secrets.token_urlsafe(32)}"
    prefix = raw_key[:12]
    hashed = hash_raw_key(raw_key)

    api_key = APIKey.objects.create(
        organization=organization,
        name=name,
        prefix=prefix,
        hashed_key=hashed,
    )
    return api_key, raw_key


def revoke_api_key(*, api_key: APIKey) -> APIKey:
    if api_key.revoked_at is None:
        api_key.revoked_at = timezone.now()
        api_key.save(update_fields=["revoked_at", "updated_at"])
    return api_key
