from django.contrib import admin
from unfold.admin import ModelAdmin

from .models import UsageEvent


@admin.register(UsageEvent)
class UsageEventAdmin(ModelAdmin):
    list_display = (
        "occurred_at",
        "organization",
        "metric_code",
        "quantity",
        "idempotency_key",
        "created_at",
    )
    list_filter = ("metric_code", "organization")
    search_fields = ("idempotency_key", "metric_code", "organization__name")
    readonly_fields = (
        "organization",
        "metric_code",
        "quantity",
        "idempotency_key",
        "payload_hash",
        "occurred_at",
        "metadata",
        "created_at",
    )
