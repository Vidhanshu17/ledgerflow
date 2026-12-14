from decimal import Decimal

from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.common.exceptions import DomainError
from apps.common.models import TimeStampedUUIDModel
from apps.ledger.models import JournalEntry
from apps.tenants.models import Organization


class Plan(TimeStampedUUIDModel):
    code = models.SlugField(max_length=64, unique=True)
    name = models.CharField(max_length=120)
    metric_code = models.CharField(max_length=64, default="api_request")
    base_fee_cents = models.PositiveBigIntegerField(default=0)
    currency = models.CharField(max_length=3, default="USD")
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["base_fee_cents", "name"]

    def __str__(self) -> str:
        return f"{self.name} ({self.code})"


class PricingTier(TimeStampedUUIDModel):
    plan = models.ForeignKey(Plan, on_delete=models.CASCADE, related_name="tiers")
    tier_order = models.PositiveSmallIntegerField()
    up_to_units = models.PositiveBigIntegerField(
        null=True,
        blank=True,
        help_text="Cumulative upper unit bound for this slab. Leave blank for infinity.",
    )
    unit_price_cents = models.DecimalField(
        max_digits=12,
        decimal_places=4,
        default=Decimal("0.0000"),
        help_text="Price per unit in cents (supports fractional cents like 0.5000).",
    )
    flat_fee_cents = models.PositiveBigIntegerField(default=0)

    class Meta:
        ordering = ["plan", "tier_order"]
        constraints = [
            models.UniqueConstraint(
                fields=["plan", "tier_order"],
                name="uq_pricing_tier_plan_order",
            ),
        ]

    def __str__(self) -> str:
        bound = f"up to {self.up_to_units:,}" if self.up_to_units is not None else "unlimited"
        return f"{self.plan.code} Tier {self.tier_order} ({bound} @ {self.unit_price_cents}c)"


class Subscription(TimeStampedUUIDModel):
    class Status(models.TextChoices):
        ACTIVE = "ACTIVE", "Active"
        PAST_DUE = "PAST_DUE", "Past Due"
        CANCELED = "CANCELED", "Canceled"

    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="subscriptions",
    )
    plan = models.ForeignKey(Plan, on_delete=models.PROTECT, related_name="subscriptions")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ACTIVE)
    current_period_start = models.DateTimeField()
    current_period_end = models.DateTimeField(db_index=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization"],
                condition=Q(status__in=["ACTIVE", "PAST_DUE"]),
                name="uq_one_live_subscription_per_org",
            ),
            models.CheckConstraint(
                condition=Q(current_period_end__gt=F("current_period_start")),
                name="ck_subscription_period_valid",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.organization.slug} -> {self.plan.code} ({self.status})"


class CreditGrant(TimeStampedUUIDModel):
    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="credit_grants",
    )
    name = models.CharField(max_length=120)
    initial_amount_cents = models.PositiveBigIntegerField()
    remaining_amount_cents = models.PositiveBigIntegerField()
    expires_at = models.DateTimeField(db_index=True)
    priority = models.PositiveSmallIntegerField(
        default=100,
        help_text="Tie-breaker when two grants expire at the same timestamp (lower burns first).",
    )
    journal_entry = models.OneToOneField(
        JournalEntry,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="credit_grant",
    )

    class Meta:
        ordering = ["expires_at", "priority", "created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(initial_amount_cents__gt=0),
                name="ck_credit_grant_initial_positive",
            ),
            models.CheckConstraint(
                condition=(
                    Q(remaining_amount_cents__gte=0)
                    & Q(remaining_amount_cents__lte=F("initial_amount_cents"))
                ),
                name="ck_credit_grant_remaining_bounds",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.organization.slug} | {self.name} ({self.remaining_amount_cents}c left)"


class Invoice(TimeStampedUUIDModel):
    class Status(models.TextChoices):
        DRAFT = "DRAFT", "Draft"
        FINALIZED = "FINALIZED", "Finalized"
        PAID = "PAID", "Paid"
        VOID = "VOID", "Void"

    class PaymentStatus(models.TextChoices):
        UNPAID = "UNPAID", "Unpaid"
        RETRYING = "RETRYING", "Retrying"
        PAID = "PAID", "Paid"
        FAILED = "FAILED", "Failed"

    VALID_TRANSITIONS: dict[str, set[str]] = {
        Status.DRAFT: {Status.FINALIZED, Status.VOID},
        Status.FINALIZED: {Status.PAID, Status.VOID},
        Status.PAID: set(),
        Status.VOID: set(),
    }

    organization = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        related_name="invoices",
    )
    subscription = models.ForeignKey(
        Subscription,
        on_delete=models.PROTECT,
        related_name="invoices",
    )
    invoice_number = models.CharField(max_length=40, unique=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.DRAFT)
    payment_status = models.CharField(
        max_length=16,
        choices=PaymentStatus.choices,
        default=PaymentStatus.UNPAID,
    )
    period_start = models.DateTimeField()
    period_end = models.DateTimeField()
    total_usage_units = models.PositiveBigIntegerField(default=0)
    subtotal_cents = models.PositiveBigIntegerField(default=0)
    credits_applied_cents = models.PositiveBigIntegerField(default=0)
    total_due_cents = models.PositiveBigIntegerField(default=0)
    finalized_at = models.DateTimeField(null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    journal_entry = models.OneToOneField(
        JournalEntry,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="invoice",
    )
    credit_note_entry = models.OneToOneField(
        JournalEntry,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="credit_note_invoice",
    )

    class Meta:
        ordering = ["-period_end", "-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["subscription", "period_start", "period_end"],
                name="uq_invoice_subscription_period",
            ),
            models.CheckConstraint(
                condition=Q(total_due_cents=F("subtotal_cents") - F("credits_applied_cents")),
                name="ck_invoice_totals_consistent",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.invoice_number} ({self.status})"

    def transition_to(self, new_status: str) -> None:
        if new_status == self.status:
            return
        allowed = self.VALID_TRANSITIONS.get(self.status, set())
        if new_status not in allowed:
            raise DomainError(
                f"Illegal invoice transition from {self.status} to {new_status}.",
                code="invalid_invoice_transition",
            )
        self.status = new_status
        now = timezone.now()
        if new_status == self.Status.FINALIZED and self.finalized_at is None:
            self.finalized_at = now
        elif new_status == self.Status.PAID:
            if self.paid_at is None:
                self.paid_at = now
            self.payment_status = self.PaymentStatus.PAID
        elif new_status == self.Status.VOID:
            self.payment_status = self.PaymentStatus.UNPAID


class InvoiceLineItem(TimeStampedUUIDModel):
    class LineType(models.TextChoices):
        BASE_FEE = "BASE_FEE", "Subscription Base Fee"
        USAGE_TIER = "USAGE_TIER", "Graduated Usage Tier"
        CREDIT_APPLIED = "CREDIT_APPLIED", "Prepaid Credit Applied"

    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name="line_items")
    line_type = models.CharField(max_length=20, choices=LineType.choices)
    description = models.CharField(max_length=255)
    quantity = models.PositiveBigIntegerField(default=1)
    unit_price_cents = models.DecimalField(
        max_digits=12,
        decimal_places=4,
        default=Decimal("0.0000"),
    )
    amount_cents = models.BigIntegerField()

    class Meta:
        ordering = ["created_at", "id"]

    def __str__(self) -> str:
        return f"{self.invoice.invoice_number} | {self.line_type}: {self.amount_cents}c"


class PaymentAttempt(TimeStampedUUIDModel):
    class Status(models.TextChoices):
        SUCCEEDED = "SUCCEEDED", "Succeeded"
        TIMEOUT = "TIMEOUT", "Timeout (Retrying)"
        FAILED = "FAILED", "Failed"

    class SimulateMode(models.TextChoices):
        SUCCESS = "SUCCESS", "Always Succeed"
        TIMEOUT = "TIMEOUT", "Timeout -> Auto-Retry"
        FAIL = "FAIL", "Hard Decline"

    invoice = models.ForeignKey(
        Invoice,
        on_delete=models.CASCADE,
        related_name="payment_attempts",
    )
    attempt_number = models.PositiveSmallIntegerField()
    simulate_mode = models.CharField(
        max_length=16,
        choices=SimulateMode.choices,
        default=SimulateMode.SUCCESS,
    )
    status = models.CharField(max_length=16, choices=Status.choices)
    gateway_reference = models.CharField(max_length=64, blank=True)
    error_message = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["attempt_number", "created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["invoice", "attempt_number"],
                name="uq_payment_attempt_invoice_num",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.invoice.invoice_number} Attempt #{self.attempt_number} ({self.status})"
