from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.billing.models import Plan, PricingTier, Subscription
from apps.ledger.services import ensure_default_accounts
from apps.tenants.models import Organization
from apps.tenants.services import create_api_key


@pytest.fixture
def org(db) -> Organization:
    organization = Organization.objects.create(
        name="Test Tenant Corp",
        slug="test-tenant",
        currency=Organization.Currency.USD,
        billing_email="billing@test-tenant.dev",
    )
    ensure_default_accounts(organization)
    return organization


@pytest.fixture
def raw_api_key(org: Organization) -> str:
    _, raw_key = create_api_key(organization=org, name="Pytest Key")
    return raw_key


@pytest.fixture
def api_client(raw_api_key: str) -> APIClient:
    client = APIClient()
    client.credentials(HTTP_X_API_KEY=raw_api_key)
    return client


@pytest.fixture
def tiered_plan(db) -> Plan:
    plan = Plan.objects.create(
        code="test-pro-tiered",
        name="Test Pro Graduated",
        metric_code="api_request",
        base_fee_cents=2000,
    )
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
    return plan


@pytest.fixture
def subscription(org: Organization, tiered_plan: Plan) -> Subscription:
    now = timezone.now()
    return Subscription.objects.create(
        organization=org,
        plan=tiered_plan,
        status=Subscription.Status.ACTIVE,
        current_period_start=now - timedelta(days=15),
        current_period_end=now + timedelta(days=15),
    )
