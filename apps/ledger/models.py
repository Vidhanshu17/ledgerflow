from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.common.exceptions import ImmutableLedgerError
from apps.common.models import TimeStampedUUIDModel
from apps.tenants.models import Organization


class ImmutableLedgerQuerySet(models.QuerySet):
    """Prevents bulk ORM updates or deletes on posted accounting rows."""

    def update(self, **kwargs):
        raise ImmutableLedgerError("Bulk updates are forbidden on immutable ledger records.")

    def delete(self):
        raise ImmutableLedgerError("Bulk deletes are forbidden on immutable ledger records.")


class LedgerAccount(TimeStampedUUIDModel):
    class AccountCode(models.TextChoices):
        ACCOUNTS_RECEIVABLE = "ACCOUNTS_RECEIVABLE", "Accounts Receivable"
        PREPAID_CREDITS = "PREPAID_CREDITS", "Prepaid Credits Liability"
        USAGE_REVENUE = "USAGE_REVENUE", "Usage Revenue"
        CASH_CLEARING = "CASH_CLEARING", "Cash Clearing"
        REFUNDS = "REFUNDS", "Refunds & Credit Notes"

    class NormalBalance(models.TextChoices):
        DEBIT = "DEBIT", "Debit"
        CREDIT = "CREDIT", "Credit"

    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="ledger_accounts",
    )
    code = models.CharField(max_length=32, choices=AccountCode.choices)
    name = models.CharField(max_length=100)
    normal_balance = models.CharField(max_length=6, choices=NormalBalance.choices)

    class Meta:
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "code"],
                name="uq_ledger_account_org_code",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.organization.slug} | {self.code}"


class JournalEntry(TimeStampedUUIDModel):
    class ReferenceType(models.TextChoices):
        INVOICE_FINALIZED = "INVOICE_FINALIZED", "Invoice Finalized"
        PAYMENT_RECEIVED = "PAYMENT_RECEIVED", "Payment Received"
        CREDIT_GRANTED = "CREDIT_GRANTED", "Prepaid Credit Granted"
        CREDIT_APPLIED = "CREDIT_APPLIED", "Prepaid Credit Applied"
        CREDIT_NOTE = "CREDIT_NOTE", "Credit Note Issued"
        ADJUSTMENT = "ADJUSTMENT", "Manual Adjustment"

    organization = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        related_name="journal_entries",
    )
    reference_type = models.CharField(max_length=32, choices=ReferenceType.choices)
    reference_id = models.CharField(max_length=120, db_index=True)
    idempotency_key = models.CharField(max_length=120)
    description = models.CharField(max_length=255)
    posted_at = models.DateTimeField(default=timezone.now, db_index=True)
    reverses_entry = models.OneToOneField(
        "self",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="reversed_by",
    )

    objects = ImmutableLedgerQuerySet.as_manager()

    class Meta:
        ordering = ["-posted_at", "-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "idempotency_key"],
                name="uq_journal_entry_org_idempotency",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.reference_type} | {self.reference_id}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ImmutableLedgerError("Posted JournalEntry records cannot be modified.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ImmutableLedgerError("Posted JournalEntry records cannot be deleted.")


class LedgerLine(TimeStampedUUIDModel):
    class Direction(models.TextChoices):
        DEBIT = "DEBIT", "Debit"
        CREDIT = "CREDIT", "Credit"

    journal_entry = models.ForeignKey(
        JournalEntry,
        on_delete=models.PROTECT,
        related_name="lines",
    )
    account = models.ForeignKey(
        LedgerAccount,
        on_delete=models.PROTECT,
        related_name="lines",
    )
    direction = models.CharField(max_length=6, choices=Direction.choices)
    amount_cents = models.PositiveBigIntegerField()

    objects = ImmutableLedgerQuerySet.as_manager()

    class Meta:
        ordering = ["created_at", "id"]
        indexes = [
            models.Index(fields=["account", "direction"], name="idx_ledger_line_acct_dir"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(amount_cents__gt=0),
                name="ck_ledger_line_amount_positive",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.direction} {self.amount_cents}c -> {self.account.code}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ImmutableLedgerError("Posted LedgerLine records cannot be modified.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ImmutableLedgerError("Posted LedgerLine records cannot be deleted.")
