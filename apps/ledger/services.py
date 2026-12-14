from dataclasses import dataclass

from django.db import IntegrityError, transaction

from apps.common.exceptions import DomainError, LedgerImbalanceError
from apps.tenants.models import Organization

from .models import JournalEntry, LedgerAccount, LedgerLine

DEFAULT_CHART_OF_ACCOUNTS: list[tuple[str, str, str]] = [
    (
        LedgerAccount.AccountCode.ACCOUNTS_RECEIVABLE,
        "Accounts Receivable",
        LedgerAccount.NormalBalance.DEBIT,
    ),
    (
        LedgerAccount.AccountCode.PREPAID_CREDITS,
        "Prepaid Credits Liability",
        LedgerAccount.NormalBalance.CREDIT,
    ),
    (
        LedgerAccount.AccountCode.USAGE_REVENUE,
        "Usage Revenue",
        LedgerAccount.NormalBalance.CREDIT,
    ),
    (
        LedgerAccount.AccountCode.CASH_CLEARING,
        "Cash Clearing",
        LedgerAccount.NormalBalance.DEBIT,
    ),
    (
        LedgerAccount.AccountCode.REFUNDS,
        "Refunds & Credit Notes",
        LedgerAccount.NormalBalance.DEBIT,
    ),
]


@dataclass(frozen=True)
class LineSpec:
    account_code: str
    direction: str
    amount_cents: int


def ensure_default_accounts(organization: Organization) -> dict[str, LedgerAccount]:
    """Idempotently creates the standard 5-account chart of accounts for a tenant."""
    existing = {acct.code: acct for acct in LedgerAccount.objects.filter(organization=organization)}
    for code, name, normal_balance in DEFAULT_CHART_OF_ACCOUNTS:
        if code not in existing:
            acct, _ = LedgerAccount.objects.get_or_create(
                organization=organization,
                code=code,
                defaults={"name": name, "normal_balance": normal_balance},
            )
            existing[code] = acct
    return existing


def post_journal_entry(
    *,
    organization: Organization,
    reference_type: str,
    reference_id: str,
    idempotency_key: str,
    description: str,
    lines: list[LineSpec],
    reverses_entry: JournalEntry | None = None,
) -> tuple[JournalEntry, bool]:
    """
    Atomically posts a balanced double-entry JournalEntry and its LedgerLines.
    Returns (journal_entry, created). Safe under concurrent duplicate keys.
    """
    if len(lines) < 2:
        raise LedgerImbalanceError("A journal entry requires at least two ledger lines.")

    total_debits = 0
    total_credits = 0
    for spec in lines:
        if spec.amount_cents <= 0:
            raise LedgerImbalanceError("All ledger line amounts must be strictly positive.")
        if spec.direction == LedgerLine.Direction.DEBIT:
            total_debits += spec.amount_cents
        elif spec.direction == LedgerLine.Direction.CREDIT:
            total_credits += spec.amount_cents
        else:
            raise DomainError(f"Invalid ledger direction: {spec.direction}")

    if total_debits != total_credits:
        raise LedgerImbalanceError(
            f"Unbalanced journal entry: debits={total_debits}c != credits={total_credits}c."
        )

    existing = (
        JournalEntry.objects.prefetch_related("lines__account")
        .filter(organization=organization, idempotency_key=idempotency_key)
        .first()
    )
    if existing is not None:
        return existing, False

    try:
        with transaction.atomic():
            accounts = ensure_default_accounts(organization)
            entry = JournalEntry.objects.create(
                organization=organization,
                reference_type=reference_type,
                reference_id=reference_id,
                idempotency_key=idempotency_key,
                description=description,
                reverses_entry=reverses_entry,
            )
            ledger_lines = [
                LedgerLine(
                    journal_entry=entry,
                    account=accounts[spec.account_code],
                    direction=spec.direction,
                    amount_cents=spec.amount_cents,
                )
                for spec in lines
            ]
            LedgerLine.objects.bulk_create(ledger_lines)
    except IntegrityError:
        existing = JournalEntry.objects.prefetch_related("lines__account").get(
            organization=organization, idempotency_key=idempotency_key
        )
        return existing, False

    entry = JournalEntry.objects.prefetch_related("lines__account").get(pk=entry.pk)
    return entry, True


def create_reversing_entry(
    *,
    entry: JournalEntry,
    idempotency_key: str,
    reason: str,
) -> tuple[JournalEntry, bool]:
    """Posts an equal-and-opposite journal entry without mutating the original."""
    if hasattr(entry, "reversed_by"):
        raise DomainError("This journal entry has already been reversed.")

    reversed_specs = [
        LineSpec(
            account_code=line.account.code,
            direction=(
                LedgerLine.Direction.CREDIT
                if line.direction == LedgerLine.Direction.DEBIT
                else LedgerLine.Direction.DEBIT
            ),
            amount_cents=line.amount_cents,
        )
        for line in entry.lines.select_related("account").all()
    ]

    return post_journal_entry(
        organization=entry.organization,
        reference_type=JournalEntry.ReferenceType.CREDIT_NOTE,
        reference_id=entry.reference_id,
        idempotency_key=idempotency_key,
        description=f"Reversal of {entry.id}: {reason}",
        lines=reversed_specs,
        reverses_entry=entry,
    )
