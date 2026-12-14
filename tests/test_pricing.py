from decimal import Decimal

import pytest

from apps.billing.pricing import TierSpec, calculate_graduated_bill
from apps.common.exceptions import DomainError

THREE_SLAB_TIERS = [
    TierSpec(tier_order=1, up_to_units=100, unit_price_cents=Decimal("0.0000")),
    TierSpec(tier_order=2, up_to_units=500, unit_price_cents=Decimal("5.0000")),
    TierSpec(tier_order=3, up_to_units=None, unit_price_cents=Decimal("2.0000")),
]


@pytest.mark.parametrize(
    ("total_units", "expected_usage_cents", "expected_subtotal_cents"),
    [
        (0, 0, 2000),  # Base fee only
        (100, 0, 2000),  # Exact top of free slab
        (101, 5, 2005),  # First billable unit in tier 2
        (250, 750, 2750),  # Mid tier 2 (150 * 5c)
        (500, 2000, 4000),  # Exact top of tier 2 (400 * 5c)
        (501, 2002, 4002),  # First unit spilling into tier 3 (2000 + 2)
        (1000, 3000, 5000),  # Deep overflow (400*5c + 500*2c = 3000c)
    ],
)
def test_graduated_pricing_boundaries(
    total_units: int,
    expected_usage_cents: int,
    expected_subtotal_cents: int,
):
    result = calculate_graduated_bill(
        base_fee_cents=2000,
        metric_code="api_request",
        total_units=total_units,
        tiers=THREE_SLAB_TIERS,
    )
    assert result.usage_subtotal_cents == expected_usage_cents
    assert result.subtotal_cents == expected_subtotal_cents


def test_fractional_cent_half_up_rounding():
    tiers = [TierSpec(tier_order=1, up_to_units=None, unit_price_cents=Decimal("0.5000"))]
    result = calculate_graduated_bill(
        base_fee_cents=0,
        metric_code="token_call",
        total_units=3,
        tiers=tiers,
    )
    # 3 * 0.5c = 1.5c -> ROUND_HALF_UP -> 2c
    assert result.usage_subtotal_cents == 2


def test_negative_units_rejected():
    with pytest.raises(DomainError):
        calculate_graduated_bill(
            base_fee_cents=0,
            metric_code="api_request",
            total_units=-1,
            tiers=THREE_SLAB_TIERS,
        )


def test_non_monotonic_tiers_rejected():
    bad_tiers = [
        TierSpec(tier_order=1, up_to_units=500, unit_price_cents=Decimal("5.0000")),
        TierSpec(tier_order=2, up_to_units=200, unit_price_cents=Decimal("2.0000")),
    ]
    with pytest.raises(DomainError):
        calculate_graduated_bill(
            base_fee_cents=0,
            metric_code="api_request",
            total_units=300,
            tiers=bad_tiers,
        )
