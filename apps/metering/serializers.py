from rest_framework import serializers

from .models import UsageEvent


class UsageEventInputSerializer(serializers.Serializer):
    metric_code = serializers.CharField(max_length=64)
    quantity = serializers.IntegerField(min_value=1)
    occurred_at = serializers.DateTimeField(required=False)
    metadata = serializers.JSONField(required=False, default=dict)


class BatchUsageEventItemSerializer(UsageEventInputSerializer):
    idempotency_key = serializers.CharField(max_length=128)


class BatchUsageIngestSerializer(serializers.Serializer):
    events = BatchUsageEventItemSerializer(many=True, min_length=1, max_length=500)


class UsageEventOutputSerializer(serializers.ModelSerializer):
    class Meta:
        model = UsageEvent
        fields = [
            "id",
            "metric_code",
            "quantity",
            "idempotency_key",
            "occurred_at",
            "created_at",
            "metadata",
        ]
        read_only_fields = fields
