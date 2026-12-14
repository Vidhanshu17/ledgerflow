from rest_framework import serializers

from apps.common.money import cents_to_display

from .models import CreditGrant, Invoice, InvoiceLineItem, PaymentAttempt, Subscription


class CreditGrantCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=120)
    amount_cents = serializers.IntegerField(min_value=1)
    expires_at = serializers.DateTimeField()
    priority = serializers.IntegerField(min_value=1, max_value=1000, default=100)


class CreditGrantSerializer(serializers.ModelSerializer):
    initial_display = serializers.SerializerMethodField()
    remaining_display = serializers.SerializerMethodField()

    class Meta:
        model = CreditGrant
        fields = [
            "id",
            "name",
            "initial_amount_cents",
            "initial_display",
            "remaining_amount_cents",
            "remaining_display",
            "expires_at",
            "priority",
            "created_at",
        ]
        read_only_fields = fields

    def get_initial_display(self, obj: CreditGrant) -> str:
        return cents_to_display(obj.initial_amount_cents, obj.organization.currency)

    def get_remaining_display(self, obj: CreditGrant) -> str:
        return cents_to_display(obj.remaining_amount_cents, obj.organization.currency)


class InvoiceLineItemSerializer(serializers.ModelSerializer):
    amount_display = serializers.SerializerMethodField()

    class Meta:
        model = InvoiceLineItem
        fields = [
            "id",
            "line_type",
            "description",
            "quantity",
            "unit_price_cents",
            "amount_cents",
            "amount_display",
        ]
        read_only_fields = fields

    def get_amount_display(self, obj: InvoiceLineItem) -> str:
        return cents_to_display(obj.amount_cents, obj.invoice.organization.currency)


class PaymentAttemptSerializer(serializers.ModelSerializer):
    class Meta:
        model = PaymentAttempt
        fields = [
            "id",
            "attempt_number",
            "simulate_mode",
            "status",
            "gateway_reference",
            "error_message",
            "created_at",
        ]
        read_only_fields = fields


class InvoiceSerializer(serializers.ModelSerializer):
    line_items = InvoiceLineItemSerializer(many=True, read_only=True)
    payment_attempts = PaymentAttemptSerializer(many=True, read_only=True)
    subtotal_display = serializers.SerializerMethodField()
    credits_applied_display = serializers.SerializerMethodField()
    total_due_display = serializers.SerializerMethodField()
    has_credit_note = serializers.SerializerMethodField()

    class Meta:
        model = Invoice
        fields = [
            "id",
            "invoice_number",
            "status",
            "payment_status",
            "period_start",
            "period_end",
            "total_usage_units",
            "subtotal_cents",
            "subtotal_display",
            "credits_applied_cents",
            "credits_applied_display",
            "total_due_cents",
            "total_due_display",
            "finalized_at",
            "paid_at",
            "has_credit_note",
            "line_items",
            "payment_attempts",
            "created_at",
        ]
        read_only_fields = fields

    def get_subtotal_display(self, obj: Invoice) -> str:
        return cents_to_display(obj.subtotal_cents, obj.organization.currency)

    def get_credits_applied_display(self, obj: Invoice) -> str:
        return cents_to_display(obj.credits_applied_cents, obj.organization.currency)

    def get_total_due_display(self, obj: Invoice) -> str:
        return cents_to_display(obj.total_due_cents, obj.organization.currency)

    def get_has_credit_note(self, obj: Invoice) -> bool:
        return obj.credit_note_entry_id is not None


class CloseCycleRequestSerializer(serializers.Serializer):
    auto_charge = serializers.BooleanField(default=False)
    simulate_mode = serializers.ChoiceField(
        choices=PaymentAttempt.SimulateMode.choices,
        default=PaymentAttempt.SimulateMode.SUCCESS,
    )


class ChargeInvoiceRequestSerializer(serializers.Serializer):
    simulate_mode = serializers.ChoiceField(
        choices=PaymentAttempt.SimulateMode.choices,
        default=PaymentAttempt.SimulateMode.SUCCESS,
    )
    async_worker = serializers.BooleanField(default=True)


class CreditNoteRequestSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=255, default="Billing adjustment")


class SubscriptionSerializer(serializers.ModelSerializer):
    plan_code = serializers.CharField(source="plan.code", read_only=True)
    plan_name = serializers.CharField(source="plan.name", read_only=True)

    class Meta:
        model = Subscription
        fields = [
            "id",
            "plan_code",
            "plan_name",
            "status",
            "current_period_start",
            "current_period_end",
        ]
        read_only_fields = fields
