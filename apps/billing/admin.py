from django.contrib import admin, messages
from unfold.admin import ModelAdmin, TabularInline

from .models import (
    CreditGrant,
    Invoice,
    InvoiceLineItem,
    PaymentAttempt,
    Plan,
    PricingTier,
    Subscription,
)
from .services import close_billing_cycle, issue_credit_note
from .tasks import charge_invoice_with_retry


class PricingTierInline(TabularInline):
    model = PricingTier
    extra = 1


@admin.register(Plan)
class PlanAdmin(ModelAdmin):
    list_display = ("code", "name", "metric_code", "base_fee_cents", "currency", "is_active")
    list_filter = ("currency", "is_active")
    search_fields = ("code", "name", "metric_code")
    inlines = [PricingTierInline]


@admin.register(Subscription)
class SubscriptionAdmin(ModelAdmin):
    list_display = (
        "organization",
        "plan",
        "status",
        "current_period_start",
        "current_period_end",
    )
    list_filter = ("status", "plan")
    search_fields = ("organization__name", "organization__slug")
    actions = ["close_selected_billing_cycles"]

    @admin.action(description="Close current billing cycle & generate invoice")
    def close_selected_billing_cycles(self, request, queryset):
        created_count = 0
        for sub in queryset:
            _, created = close_billing_cycle(subscription_id=sub.id)
            if created:
                created_count += 1
        self.message_user(
            request,
            f"Generated {created_count} new invoice(s).",
            level=messages.SUCCESS,
        )


@admin.register(CreditGrant)
class CreditGrantAdmin(ModelAdmin):
    list_display = (
        "organization",
        "name",
        "initial_amount_cents",
        "remaining_amount_cents",
        "expires_at",
        "priority",
    )
    list_filter = ("organization",)
    search_fields = ("name", "organization__name")


class InvoiceLineItemInline(TabularInline):
    model = InvoiceLineItem
    extra = 0
    can_delete = False
    readonly_fields = ("line_type", "description", "quantity", "unit_price_cents", "amount_cents")

    def has_add_permission(self, request, obj=None):
        return False


class PaymentAttemptInline(TabularInline):
    model = PaymentAttempt
    extra = 0
    can_delete = False
    readonly_fields = (
        "attempt_number",
        "simulate_mode",
        "status",
        "gateway_reference",
        "error_message",
        "created_at",
    )

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Invoice)
class InvoiceAdmin(ModelAdmin):
    list_display = (
        "invoice_number",
        "organization",
        "status",
        "payment_status",
        "total_usage_units",
        "subtotal_cents",
        "credits_applied_cents",
        "total_due_cents",
        "period_end",
    )
    list_filter = ("status", "payment_status", "organization")
    search_fields = ("invoice_number", "organization__name")
    readonly_fields = (
        "organization",
        "subscription",
        "invoice_number",
        "status",
        "payment_status",
        "period_start",
        "period_end",
        "total_usage_units",
        "subtotal_cents",
        "credits_applied_cents",
        "total_due_cents",
        "finalized_at",
        "paid_at",
        "journal_entry",
        "credit_note_entry",
    )
    inlines = [InvoiceLineItemInline, PaymentAttemptInline]
    actions = ["retry_payment_worker_action", "issue_credit_notes_action"]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.action(description="Charge / retry payment via Celery worker")
    def retry_payment_worker_action(self, request, queryset):
        queued = 0
        for inv in queryset.filter(status=Invoice.Status.FINALIZED, total_due_cents__gt=0):
            charge_invoice_with_retry.delay(str(inv.id), PaymentAttempt.SimulateMode.SUCCESS)
            queued += 1
        self.message_user(
            request,
            f"Queued {queued} invoice payment task(s) on Celery.",
            level=messages.SUCCESS,
        )

    @admin.action(description="Issue credit note (void finalized invoice)")
    def issue_credit_notes_action(self, request, queryset):
        count = 0
        for inv in queryset.filter(status=Invoice.Status.FINALIZED, credit_note_entry__isnull=True):
            issue_credit_note(invoice=inv, reason="Voided via Finance Ops Admin")
            count += 1
        self.message_user(request, f"Issued {count} credit note(s).", level=messages.SUCCESS)
