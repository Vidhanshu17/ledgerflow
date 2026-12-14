from datetime import timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.billing.models import PaymentAttempt
from apps.billing.services import close_billing_cycle, execute_invoice_payment_attempt
from apps.metering.services import ingest_usage_event


def _generate_paid_cycles(org, subscription, count: int) -> None:
    for idx in range(count):
        subscription.refresh_from_db()
        ingest_usage_event(
            organization=org,
            idempotency_key=f"qguard_evt_{subscription.current_period_start.isoformat()}_{idx}",
            metric_code=subscription.plan.metric_code,
            quantity=150,
            occurred_at=subscription.current_period_start + timedelta(days=1),
        )
        invoice, _ = close_billing_cycle(subscription_id=subscription.id)
        execute_invoice_payment_attempt(
            invoice_id=invoice.id,
            simulate_mode=PaymentAttempt.SimulateMode.SUCCESS,
        )


@pytest.mark.django_db
def test_invoice_list_has_zero_n_plus_one_queries(
    api_client,
    org,
    subscription,
    django_assert_max_num_queries,
):
    _generate_paid_cycles(org, subscription, count=2)
    with CaptureQueriesContext(connection) as ctx_small:
        resp_small = api_client.get("/api/v1/billing/invoices/")
    assert resp_small.status_code == 200
    assert len(resp_small.json()["results"]) == 2

    _generate_paid_cycles(org, subscription, count=6)
    with django_assert_max_num_queries(6), CaptureQueriesContext(connection) as ctx_large:
        resp_large = api_client.get("/api/v1/billing/invoices/")
    assert resp_large.status_code == 200
    assert len(resp_large.json()["results"]) == 8

    # Query count must remain identical whether returning 2 invoices or 8 invoices
    assert len(ctx_large) == len(ctx_small)


@pytest.mark.django_db
def test_ledger_account_balances_uses_constant_queries(
    api_client,
    org,
    subscription,
    django_assert_max_num_queries,
):
    _generate_paid_cycles(org, subscription, count=3)
    with django_assert_max_num_queries(5):
        resp = api_client.get("/api/v1/ledger/accounts/")
    assert resp.status_code == 200
    assert len(resp.json()) == 5
