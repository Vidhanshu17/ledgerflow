from django.core.management.base import BaseCommand, CommandError

from apps.ledger.selectors import verify_ledger_integrity
from apps.tenants.models import Organization


class Command(BaseCommand):
    help = "Verify double-entry ledger invariants (total debits == total credits, zero drift)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--org-slug",
            type=str,
            default=None,
            help="Optional organization slug to scope verification to a single tenant.",
        )

    def handle(self, *args, **options):
        org = None
        org_slug = options.get("org_slug")
        if org_slug:
            org = Organization.objects.filter(slug=org_slug).first()
            if org is None:
                raise CommandError(f"Organization '{org_slug}' not found.")

        report = verify_ledger_integrity(organization=org)
        self.stdout.write(
            f"Journal Entries: {report['journal_entry_count']} | "
            f"Debits: {report['total_debits_cents']}c | "
            f"Credits: {report['total_credits_cents']}c | "
            f"Drift: {report['drift_cents']}c"
        )

        if not report["is_balanced"]:
            raise CommandError(
                f"LEDGER DRIFT DETECTED! Unbalanced entries: {report['unbalanced_entry_ids']}"
            )

        self.stdout.write(self.style.SUCCESS("OK: Ledger is 100% balanced with zero drift."))
