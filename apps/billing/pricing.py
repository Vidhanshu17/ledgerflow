from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from apps.common.exceptions import DomainError

from .models import InvoiceLineItem, Subscription


@dataclass(frozen=True)
class TierSpec:
    tier_order: int
    up_to_units: int | None
    unit_price_cents: Decimal
    flat_fee_cents: int = 0


@dataclass(frozen=True)
class RatedLineItem:
    line_type: str
    description: str
    quantity: int
    unit_price_cents: Decimal
    amount_cents: int
    tier_order: int | None = None
    tier_upper_bound: int | None = None


@dataclass(frozen=True)
class RatingBreakdown:
    metric_code: str
    total_units: int
    base_fee_cents: int
    usage_subtotal_cents: int
    subtotal_cents: int
    line_items: list[RatedLineItem]


def calculate_graduated_bill(
    *,
    base_fee_cents: int,
    metric_code: str,
    total_units: int,
    tiers: list[TierSpec],
) -> RatingBreakdown:
    """
    Pure graduated pricing calculator.
    Slices `total_units` across cumulative tier bounds with exact Decimal rounding.
    """
    if total_units < 0:
        raise DomainError("Total usage units cannot be negative.")
    if not tiers:
        raise DomainError("Plan must define at least one pricing tier.")

    ordered_tiers = sorted(tiers, key=lambda t: t.tier_order)
    lines: list[RatedLineItem] = []

    if base_fee_cents > 0:
        lines.append(
            RatedLineItem(
                line_type=InvoiceLineItem.LineType.BASE_FEE,
                description="Monthly platform base fee",
                quantity=1,
                unit_price_cents=Decimal(base_fee_cents),
                amount_cents=base_fee_cents,
            )
        )

    prev_upper = 0
    usage_subtotal = 0

    for idx, tier in enumerate(ordered_tiers):
        if tier.up_to_units is None and idx != len(ordered_tiers) - 1:
            raise DomainError("Only the final pricing tier may have an unlimited upper bound.")
        if tier.up_to_units is not None and tier.up_to_units <= prev_upper:
            raise DomainError("Pricing tier upper bounds must strictly increase.")

        if total_units <= prev_upper:
            units_in_tier = 0
        elif tier.up_to_units is None:
            units_in_tier = total_units - prev_upper
        else:
            units_in_tier = min(total_units, tier.up_to_units) - prev_upper

        raw_usage_cost = Decimal(units_in_tier) * Decimal(str(tier.unit_price_cents))
        tier_usage_cents = int(raw_usage_cost.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        tier_flat_cents = tier.flat_fee_cents if units_in_tier > 0 else 0
        line_total_cents = tier_usage_cents + tier_flat_cents
        usage_subtotal += line_total_cents

        range_start = prev_upper + 1
        range_end = f"{tier.up_to_units:,}" if tier.up_to_units is not None else "+"
        lines.append(
            RatedLineItem(
                line_type=InvoiceLineItem.LineType.USAGE_TIER,
                description=f"{metric_code} tier {tier.tier_order} ({range_start:,}..{range_end})",
                quantity=units_in_tier,
                unit_price_cents=Decimal(str(tier.unit_price_cents)),
                amount_cents=line_total_cents,
                tier_order=tier.tier_order,
                tier_upper_bound=tier.up_to_units,
            )
        )

        if tier.up_to_units is not None:
            prev_upper = tier.up_to_units

    return RatingBreakdown(
        metric_code=metric_code,
        total_units=total_units,
        base_fee_cents=base_fee_cents,
        usage_subtotal_cents=usage_subtotal,
        subtotal_cents=base_fee_cents + usage_subtotal,
        line_items=lines,
    )


def rate_subscription_usage(subscription: Subscription, total_units: int) -> RatingBreakdown:
    plan = subscription.plan
    tier_specs = [
        TierSpec(
            tier_order=t.tier_order,
            up_to_units=t.up_to_units,
            unit_price_cents=t.unit_price_cents,
            flat_fee_cents=t.flat_fee_cents,
        )
        for t in plan.tiers.all().order_by("tier_order")
    ]
    return calculate_graduated_bill(
        base_fee_cents=plan.base_fee_cents,
        metric_code=plan.metric_code,
        total_units=total_units,
        tiers=tier_specs,
    )
