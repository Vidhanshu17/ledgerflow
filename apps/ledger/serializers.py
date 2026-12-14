from rest_framework import serializers

from .models import JournalEntry, LedgerLine


class LedgerAccountBalanceSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    code = serializers.CharField()
    name = serializers.CharField()
    normal_balance = serializers.CharField()
    total_debits_cents = serializers.IntegerField()
    total_credits_cents = serializers.IntegerField()
    balance_cents = serializers.IntegerField()
    balance_display = serializers.CharField()


class LedgerLineSerializer(serializers.ModelSerializer):
    account_code = serializers.CharField(source="account.code", read_only=True)
    account_name = serializers.CharField(source="account.name", read_only=True)

    class Meta:
        model = LedgerLine
        fields = ["id", "account_code", "account_name", "direction", "amount_cents"]
        read_only_fields = fields


class JournalEntrySerializer(serializers.ModelSerializer):
    lines = LedgerLineSerializer(many=True, read_only=True)

    class Meta:
        model = JournalEntry
        fields = [
            "id",
            "reference_type",
            "reference_id",
            "idempotency_key",
            "description",
            "posted_at",
            "reverses_entry",
            "lines",
        ]
        read_only_fields = fields


class LedgerVerificationSerializer(serializers.Serializer):
    is_balanced = serializers.BooleanField()
    total_debits_cents = serializers.IntegerField()
    total_credits_cents = serializers.IntegerField()
    drift_cents = serializers.IntegerField()
    journal_entry_count = serializers.IntegerField()
    unbalanced_entry_ids = serializers.ListField(child=serializers.CharField())
