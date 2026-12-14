from django.core.management.base import BaseCommand

from apps.tenants.demo import DEMO_ORG_SLUG, reset_demo_workspace
from apps.tenants.models import Organization


class Command(BaseCommand):
    help = (
        "Seed or reset the Acme AI Corp demo workspace "
        "with usage, invoices, credits, and ledger rows."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--if-empty",
            action="store_true",
            help="Skip seeding if the demo organization already exists.",
        )

    def handle(self, *args, **options):
        if options["if_empty"] and Organization.objects.filter(slug=DEMO_ORG_SLUG).exists():
            self.stdout.write("Demo workspace already exists; skipping seed.")
            return

        result = reset_demo_workspace()
        org = result["organization"]
        self.stdout.write(
            f"Seeded workspace '{org.name}' ({org.slug}) | "
            f"Journal Entries: {result['journal_entries']} | "
            f"Balanced: {result['is_balanced']}"
        )
        if result["new_api_key"]:
            self.stdout.write(self.style.WARNING(f"DEMO_API_KEY: {result['new_api_key']}"))
        self.stdout.write(self.style.SUCCESS("Demo workspace ready."))