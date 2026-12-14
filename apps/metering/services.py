import hashlib
import json
from datetime import UTC, datetime

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.common.exceptions import DomainError, IdempotencyConflictError
from apps.tenants.models import Organization

from .models import UsageEvent


def compute_payload_hash(
    *,
    metric_code: str,
    quantity: int,
    occurred_at: datetime,
    metadata: dict,
) -> str:
    """Produces a deterministic SHA-256 fingerprint for idempotency comparison."""
    canonical = {
        "metric_code": metric_code,
        "quantity": quantity,
        "occurred_at": occurred_at.astimezone(UTC).isoformat(),
        "metadata": metadata,
    }
    serialized = json.dumps(canonical, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def ingest_usage_event(
    *,
    organization: Organization,
    idempotency_key: str,
    metric_code: str,
    quantity: int,
    occurred_at: datetime | None = None,
    metadata: dict | None = None,
) -> tuple[UsageEvent, bool]:
    """
    Idempotently records a single metered usage event.
    Returns (UsageEvent, created):
      - created=True  -> newly persisted event (HTTP 201)
      - created=False -> identical retry replay (HTTP 200)
    Raises IdempotencyConflictError (HTTP 409) if the key is reused with different data.
    """
    clean_key = idempotency_key.strip()
    if not clean_key:
        raise DomainError("Idempotency-Key cannot be blank.")
    if quantity <= 0:
        raise DomainError("Usage quantity must be a positive integer.")

    event_time = occurred_at or timezone.now()
    event_meta = metadata or {}
    payload_hash = compute_payload_hash(
        metric_code=metric_code,
        quantity=quantity,
        occurred_at=event_time,
        metadata=event_meta,
    )

    existing = UsageEvent.objects.filter(
        organization=organization,
        idempotency_key=clean_key,
    ).first()
    if existing is not None:
        if existing.payload_hash != payload_hash:
            raise IdempotencyConflictError(
                f"Idempotency-Key '{clean_key}' was already used with a different payload."
            ) from None
        return existing, False

    try:
        with transaction.atomic():
            event = UsageEvent.objects.create(
                organization=organization,
                metric_code=metric_code,
                quantity=quantity,
                idempotency_key=clean_key,
                payload_hash=payload_hash,
                occurred_at=event_time,
                metadata=event_meta,
            )
            return event, True
    except IntegrityError:
        existing = UsageEvent.objects.get(
            organization=organization,
            idempotency_key=clean_key,
        )
        if existing.payload_hash != payload_hash:
            raise IdempotencyConflictError(
                f"Idempotency-Key '{clean_key}' was already used with a different payload."
            ) from None
        return existing, False


def ingest_usage_batch(
    *,
    organization: Organization,
    events: list[dict],
) -> list[tuple[UsageEvent, bool]]:
    """Ingests a batch of usage events, preserving per-event idempotency semantics."""
    results: list[tuple[UsageEvent, bool]] = []
    for item in events:
        event, created = ingest_usage_event(
            organization=organization,
            idempotency_key=item["idempotency_key"],
            metric_code=item["metric_code"],
            quantity=item["quantity"],
            occurred_at=item.get("occurred_at"),
            metadata=item.get("metadata"),
        )
        results.append((event, created))
    return results
