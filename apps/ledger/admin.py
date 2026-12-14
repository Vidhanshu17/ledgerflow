from django.contrib import admin, messages
from unfold.admin import ModelAdmin, TabularInline

from .models import JournalEntry, LedgerAccount, LedgerLine
from .selectors import verify_ledger_integrity


class LedgerLineInline(TabularInline):
    model = LedgerLine
    extra = 0
    can_delete = False
    readonly_fields = ("account", "direction", "amount_cents", "created_at")

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(LedgerAccount)
class LedgerAccountAdmin(ModelAdmin):
    list_display = ("code", "name", "organization", "normal_balance", "created_at")
    list_filter = ("code", "normal_balance", "organization")
    search_fields = ("code", "name", "organization__name")


@admin.register(JournalEntry)
class JournalEntryAdmin(ModelAdmin):
    list_display = (
        "posted_at",
        "organization",
        "reference_type",
        "reference_id",
        "idempotency_key",
        "description",
    )
    list_filter = ("reference_type", "organization")
    search_fields = ("reference_id", "idempotency_key", "description")
    readonly_fields = (
        "organization",
        "reference_type",
        "reference_id",
        "idempotency_key",
        "description",
        "posted_at",
        "reverses_entry",
        "created_at",
    )
    inlines = [LedgerLineInline]
    actions = ["run_ledger_audit"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.action(description="Run double-entry ledger verification audit")
    def run_ledger_audit(self, request, queryset):
        report = verify_ledger_integrity()
        if report["is_balanced"]:
            self.message_user(
                request,
                f"Audit Passed: {report['journal_entry_count']} entries balanced "
                f"({report['total_debits_cents']}c debits == "
                f"{report['total_credits_cents']}c credits).",
                level=messages.SUCCESS,
            )
        else:
            self.message_user(
                request,
                f"Audit Failed! Drift: {report['drift_cents']}c",
                level=messages.ERROR,
            )


@admin.register(LedgerLine)
class LedgerLineAdmin(ModelAdmin):
    list_display = ("created_at", "journal_entry", "account", "direction", "amount_cents")
    list_filter = ("direction", "account__code")
    readonly_fields = ("journal_entry", "account", "direction", "amount_cents", "created_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
