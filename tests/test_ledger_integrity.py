import pytest
from django.core.management import call_command

from apps.common.exceptions import ImmutableLedgerError, LedgerImbalanceError
from apps.ledger.models import JournalEntry, LedgerAccount, LedgerLine
from apps.ledger.selectors import get_account_balances, verify_ledger_integrity
from apps.ledger.services import LineSpec, create_reversing_entry, post_journal_entry


@pytest.mark.django_db
def test_unbalanced_entry_rejected_and_rolled_back(org):
    with pytest.raises(LedgerImbalanceError):
        post_journal_entry(
            organization=org,
            reference_type=JournalEntry.ReferenceType.INVOICE_FINALIZED,
            reference_id="inv_bad",
            idempotency_key="idem_unbalanced",
            description="Unbalanced attempt",
            lines=[
                LineSpec(
                    LedgerAccount.AccountCode.ACCOUNTS_RECEIVABLE, LedgerLine.Direction.DEBIT, 5000
                ),
                LineSpec(
                    LedgerAccount.AccountCode.USAGE_REVENUE, LedgerLine.Direction.CREDIT, 4500
                ),
            ],
        )

    assert JournalEntry.objects.filter(organization=org).count() == 0
    assert LedgerLine.objects.count() == 0


@pytest.mark.django_db
def test_posted_entries_and_lines_are_strictly_immutable(org):
    entry, created = post_journal_entry(
        organization=org,
        reference_type=JournalEntry.ReferenceType.CREDIT_GRANTED,
        reference_id="grant_1",
        idempotency_key="idem_immut_1",
        description="Immutability check",
        lines=[
            LineSpec(LedgerAccount.AccountCode.CASH_CLEARING, LedgerLine.Direction.DEBIT, 2500),
            LineSpec(LedgerAccount.AccountCode.PREPAID_CREDITS, LedgerLine.Direction.CREDIT, 2500),
        ],
    )
    assert created is True

    # Instance save & delete blocked
    entry.description = "Tampered"
    with pytest.raises(ImmutableLedgerError):
        entry.save()
    with pytest.raises(ImmutableLedgerError):
        entry.delete()

    line = entry.lines.first()
    line.amount_cents = 9999
    with pytest.raises(ImmutableLedgerError):
        line.save()
    with pytest.raises(ImmutableLedgerError):
        line.delete()

    # Bulk queryset update & delete blocked
    with pytest.raises(ImmutableLedgerError):
        JournalEntry.objects.filter(pk=entry.pk).update(description="Tampered")
    with pytest.raises(ImmutableLedgerError):
        LedgerLine.objects.filter(pk=line.pk).delete()


@pytest.mark.django_db
def test_reversing_entry_zeros_balances_and_passes_verify_command(org):
    entry, _ = post_journal_entry(
        organization=org,
        reference_type=JournalEntry.ReferenceType.INVOICE_FINALIZED,
        reference_id="inv_rev_1",
        idempotency_key="idem_rev_src",
        description="Original charge",
        lines=[
            LineSpec(
                LedgerAccount.AccountCode.ACCOUNTS_RECEIVABLE, LedgerLine.Direction.DEBIT, 4000
            ),
            LineSpec(LedgerAccount.AccountCode.USAGE_REVENUE, LedgerLine.Direction.CREDIT, 4000),
        ],
    )

    rev, rev_created = create_reversing_entry(
        entry=entry,
        idempotency_key="idem_rev_opp",
        reason="Credit note test",
    )
    assert rev_created is True
    assert rev.reverses_entry_id == entry.id

    balances = {row["code"]: row["balance_cents"] for row in get_account_balances(org)}
    assert balances[LedgerAccount.AccountCode.ACCOUNTS_RECEIVABLE] == 0
    assert balances[LedgerAccount.AccountCode.USAGE_REVENUE] == 0

    report = verify_ledger_integrity(organization=org)
    assert report["is_balanced"] is True
    assert report["drift_cents"] == 0

    call_command("verify_ledger", org_slug=org.slug)
