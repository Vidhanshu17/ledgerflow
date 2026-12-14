from django.db.models import BigIntegerField, Count, F, Q, Sum
from django.db.models.functions import Coalesce

from apps.common.money import cents_to_display
from apps.tenants.models import Organization

from .models import JournalEntry, LedgerAccount, LedgerLine
from .services import ensure_default_accounts


def get_account_balances(organization: Organization) -> list[dict]:
    """Computes real-time balances across all tenant accounts in a single SQL query."""
    ensure_default_accounts(organization)

    accounts = LedgerAccount.objects.filter(organization=organization).annotate(
        total_debits_cents=Coalesce(
            Sum(
                "lines__amount_cents",
                filter=Q(lines__direction=LedgerLine.Direction.DEBIT),
            ),
            0,
            output_field=BigIntegerField(),
        ),
        total_credits_cents=Coalesce(
            Sum(
                "lines__amount_cents",
                filter=Q(lines__direction=LedgerLine.Direction.CREDIT),
            ),
            0,
            output_field=BigIntegerField(),
        ),
    )

    results: list[dict] = []
    for acct in accounts:
        if acct.normal_balance == LedgerAccount.NormalBalance.DEBIT:
            balance_cents = acct.total_debits_cents - acct.total_credits_cents
        else:
            balance_cents = acct.total_credits_cents - acct.total_debits_cents

        results.append(
            {
                "id": str(acct.id),
                "code": acct.code,
                "name": acct.name,
                "normal_balance": acct.normal_balance,
                "total_debits_cents": acct.total_debits_cents,
                "total_credits_cents": acct.total_credits_cents,
                "balance_cents": balance_cents,
                "balance_display": cents_to_display(balance_cents, organization.currency),
            }
        )
    return results


def verify_ledger_integrity(organization: Organization | None = None) -> dict:
    """Audits global debit/credit equality and per-entry balance across the database."""
    line_qs = LedgerLine.objects.all()
    entry_qs = JournalEntry.objects.all()

    if organization is not None:
        line_qs = line_qs.filter(journal_entry__organization=organization)
        entry_qs = entry_qs.filter(organization=organization)

    totals = line_qs.aggregate(
        total_debits=Coalesce(
            Sum("amount_cents", filter=Q(direction=LedgerLine.Direction.DEBIT)),
            0,
            output_field=BigIntegerField(),
        ),
        total_credits=Coalesce(
            Sum("amount_cents", filter=Q(direction=LedgerLine.Direction.CREDIT)),
            0,
            output_field=BigIntegerField(),
        ),
    )

    unbalanced_ids = list(
        entry_qs.annotate(
            debit_sum=Coalesce(
                Sum("lines__amount_cents", filter=Q(lines__direction=LedgerLine.Direction.DEBIT)),
                0,
                output_field=BigIntegerField(),
            ),
            credit_sum=Coalesce(
                Sum("lines__amount_cents", filter=Q(lines__direction=LedgerLine.Direction.CREDIT)),
                0,
                output_field=BigIntegerField(),
            ),
            line_count=Count("lines"),
        )
        .filter(~Q(debit_sum=F("credit_sum")) | Q(line_count__lt=2))
        .values_list("id", flat=True)
    )

    total_debits = totals["total_debits"]
    total_credits = totals["total_credits"]
    drift_cents = total_debits - total_credits
    is_balanced = drift_cents == 0 and len(unbalanced_ids) == 0

    return {
        "is_balanced": is_balanced,
        "total_debits_cents": total_debits,
        "total_credits_cents": total_credits,
        "drift_cents": drift_cents,
        "journal_entry_count": entry_qs.count(),
        "unbalanced_entry_ids": [str(uid) for uid in unbalanced_ids],
    }
