import logging

from celery import shared_task

from apps.common.exceptions import LedgerImbalanceError

from .selectors import verify_ledger_integrity

logger = logging.getLogger(__name__)


@shared_task
def run_nightly_ledger_reconciliation() -> dict:
    """Scheduled audit asserting global double-entry balance and zero drift."""
    report = verify_ledger_integrity()
    logger.info(
        "Ledger reconciliation: entries=%s debits=%sc credits=%sc drift=%sc balanced=%s",
        report["journal_entry_count"],
        report["total_debits_cents"],
        report["total_credits_cents"],
        report["drift_cents"],
        report["is_balanced"],
    )
    if not report["is_balanced"]:
        raise LedgerImbalanceError(
            f"Nightly reconciliation failed! Unbalanced entries: {report['unbalanced_entry_ids']}"
        )
    return report
