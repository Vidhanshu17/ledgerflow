from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.billing.models import (
    CreditGrant,
    Invoice,
    InvoiceLineItem,
    PaymentAttempt,
    Plan,
    PricingTier,
    Subscription,
)
from apps.billing.services import (
    close_billing_cycle,
    execute_invoice_payment_attempt,
    grant_prepaid_credits,
)
from apps.ledger.models import JournalEntry, LedgerLine
from apps.ledger.selectors import verify_ledger_integrity
from apps.ledger.services import ensure_default_accounts
from apps.metering.models import UsageEvent
from apps.metering.services import ingest_usage_event

from .models import APIKey, Organization
from .services import create_api_key

DEMO_ORG_SLUG = "acme-ai"


def reset_demo_workspace() -> dict:
    """
    Resets the Acme AI Corp demo workspace to a clean, realistic state:
      - 3-tier graduated plan ('pro-api-tiered')
      - 1 prior closed & PAID invoice with balanced ledger entries
      - 14 days of active-cycle usage (420 units)
      - 2 expiring prepaid credit grants ($15 + $25)
    """
    now = timezone.now()

    with transaction.atomic():
        org, _ = Organization.objects.get_or_create(
            slug=DEMO_ORG_SLUG,
            defaults={
                "name": "Acme AI Corp",
                "currency": Organization.Currency.USD,
                "billing_email": "finance@acme-ai.demo",
                "is_active": True,
            },
        )
        ensure_default_accounts(org)

        # Clean existing demo transactional records (using _raw_delete for immutable ledger reset)
        PaymentAttempt.objects.filter(invoice__organization=org).delete()
        InvoiceLineItem.objects.filter(invoice__organization=org).delete()
        Invoice.objects.filter(organization=org).delete()
        CreditGrant.objects.filter(organization=org).delete()
        Subscription.objects.filter(organization=org).delete()
        UsageEvent.objects.filter(organization=org).delete()
        LedgerLine.objects.filter(journal_entry__organization=org)._raw_delete(using="default")
        JournalEntry.objects.filter(organization=org)._raw_delete(using="default")

        raw_key: str | None = None
        if not APIKey.objects.filter(organization=org, revoked_at__isnull=True).exists():
            _, raw_key = create_api_key(organization=org, name="Demo Console Key")

        plan, _ = Plan.objects.get_or_create(
            code="pro-api-tiered",
            defaults={
                "name": "Pro API Graduated",
                "metric_code": "api_request",
                "base_fee_cents": 2000,
                "currency": Organization.Currency.USD,
            },
        )
        if not plan.tiers.exists():
            PricingTier.objects.bulk_create(
                [
                    PricingTier(
                        plan=plan,
                        tier_order=1,
                        up_to_units=100,
                        unit_price_cents=Decimal("0.0000"),
                    ),
                    PricingTier(
                        plan=plan,
                        tier_order=2,
                        up_to_units=500,
                        unit_price_cents=Decimal("5.0000"),
                    ),
                    PricingTier(
                        plan=plan,
                        tier_order=3,
                        up_to_units=None,
                        unit_price_cents=Decimal("2.0000"),
                    ),
                ]
            )

        # 1. Seed a historical 30-day cycle and close + pay it
        past_start = now - timedelta(days=44)
        past_end = now - timedelta(days=14)
        sub = Subscription.objects.create(
            organization=org,
            plan=plan,
            status=Subscription.Status.ACTIVE,
            current_period_start=past_start,
            current_period_end=past_end,
        )

        ingest_usage_event(
            organization=org,
            idempotency_key="demo_hist_cycle_usage",
            metric_code="api_request",
            quantity=380,
            occurred_at=past_start + timedelta(days=12),
            metadata={"source": "seed_demo", "region": "ap-south-1"},
        )
        past_invoice, _ = close_billing_cycle(subscription_id=sub.id, as_of=past_end)
        execute_invoice_payment_attempt(
            invoice_id=past_invoice.id,
            simulate_mode=PaymentAttempt.SimulateMode.SUCCESS,
        )

        # 2. Seed 14 days of usage in the current active cycle (420 units total)
        daily_volumes = [18, 24, 30, 22, 35, 28, 40, 32, 27, 36, 29, 34, 25, 40]
        for idx, qty in enumerate(daily_volumes):
            day_offset = 13 - idx
            ingest_usage_event(
                organization=org,
                idempotency_key=f"demo_curr_day_{idx:02d}",
                metric_code="api_request",
                quantity=qty,
                occurred_at=now - timedelta(days=day_offset, hours=2),
                metadata={"source": "seed_demo", "endpoint": "/v1/completions"},
            )

        # 3. Grant two expiring prepaid credit batches for FIFO demo
        grant_prepaid_credits(
            organization=org,
            name="Early-Adopter Promo (Expiring Soon)",
            amount_cents=1500,
            expires_at=now + timedelta(days=5),
            idempotency_key="demo_grant_expiring_soon",
            priority=10,
        )
        grant_prepaid_credits(
            organization=org,
            name="Q4 Scale Credit Pack",
            amount_cents=2500,
            expires_at=now + timedelta(days=25),
            idempotency_key="demo_grant_scale_pack",
            priority=100,
        )

    integrity = verify_ledger_integrity(organization=org)
    return {
        "organization": org,
        "new_api_key": raw_key,
        "is_balanced": integrity["is_balanced"],
        "journal_entries": integrity["journal_entry_count"],
    }
