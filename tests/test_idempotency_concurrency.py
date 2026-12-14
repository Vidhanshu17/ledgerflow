from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from django.db import close_old_connections, connection
from django.utils import timezone

from apps.billing.services import apply_fifo_credits, grant_prepaid_credits
from apps.common.exceptions import IdempotencyConflictError
from apps.ledger.selectors import verify_ledger_integrity
from apps.metering.models import UsageEvent
from apps.metering.services import ingest_usage_event


@pytest.mark.django_db
def test_usage_idempotency_replay_and_conflict(org):
    ts = timezone.now()
    event_1, created_1 = ingest_usage_event(
        organization=org,
        idempotency_key="evt_same_key",
        metric_code="api_request",
        quantity=100,
        occurred_at=ts,
    )
    event_2, created_2 = ingest_usage_event(
        organization=org,
        idempotency_key="evt_same_key",
        metric_code="api_request",
        quantity=100,
        occurred_at=ts,
    )
    assert created_1 is True
    assert created_2 is False
    assert event_1.id == event_2.id

    with pytest.raises(IdempotencyConflictError):
        ingest_usage_event(
            organization=org,
            idempotency_key="evt_same_key",
            metric_code="api_request",
            quantity=999,
            occurred_at=ts,
        )


@pytest.mark.django_db(transaction=True)
def test_50_parallel_duplicate_usage_events_insert_only_once(org):
    """
    Fires 50 concurrent threads sharing one Idempotency-Key against PostgreSQL.
    Proves UniqueConstraint + atomic IntegrityError handling prevents double-billing.
    """
    fixed_time = timezone.now()
    shared_key = "race_evt_50_duplicates"

    def worker(_idx: int) -> bool:
        close_old_connections()
        try:
            _, created = ingest_usage_event(
                organization=org,
                idempotency_key=shared_key,
                metric_code="api_request",
                quantity=75,
                occurred_at=fixed_time,
                metadata={"source": "thread_race_test"},
            )
            return created
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=16) as pool:
        outcomes = list(pool.map(worker, range(50)))

    assert sum(1 for created in outcomes if created) == 1
    assert sum(1 for created in outcomes if not created) == 49
    assert UsageEvent.objects.filter(organization=org, idempotency_key=shared_key).count() == 1


@pytest.mark.django_db(transaction=True)
def test_concurrent_fifo_credit_burn_never_overdraws_or_drifts(org):
    """
    10 parallel threads each attempt to consume $5.00 (500c) from a $20.00 (2000c) grant.
    Row-level select_for_update() must serialize access so exactly 2000c is burned,
    remaining balance stops at 0c, and the double-entry ledger remains 100% balanced.
    """
    grant, _ = grant_prepaid_credits(
        organization=org,
        name="Concurrency Test Grant",
        amount_cents=2000,
        expires_at=timezone.now() + timedelta(days=30),
        idempotency_key="grant_race_2000",
    )

    def burn_worker(idx: int) -> int:
        close_old_connections()
        try:
            return apply_fifo_credits(
                organization=org,
                max_amount_cents=500,
                reference_id=f"race_inv_{idx}",
                idempotency_key=f"race_credit_burn_{idx}",
            )
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=10) as pool:
        consumed_per_thread = list(pool.map(burn_worker, range(10)))

    grant.refresh_from_db()
    assert sum(consumed_per_thread) == 2000
    assert sorted(consumed_per_thread, reverse=True)[:4] == [500, 500, 500, 500]
    assert sum(consumed_per_thread[4:]) + sum(consumed_per_thread[:4]) == 2000
    assert grant.remaining_amount_cents == 0

    report = verify_ledger_integrity(organization=org)
    assert report["is_balanced"] is True
    assert report["drift_cents"] == 0
