from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.common.models import TimeStampedUUIDModel
from apps.tenants.models import Organization


class UsageEvent(TimeStampedUUIDModel):
    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="usage_events",
    )
    metric_code = models.CharField(max_length=64, db_index=True)
    quantity = models.PositiveBigIntegerField()
    idempotency_key = models.CharField(max_length=128)
    payload_hash = models.CharField(max_length=64)
    occurred_at = models.DateTimeField(default=timezone.now, db_index=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-occurred_at", "-created_at"]
        indexes = [
            models.Index(
                fields=["organization", "metric_code", "occurred_at"],
                name="idx_usage_org_metric_time",
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "idempotency_key"],
                name="uq_usage_event_org_idempotency",
            ),
            models.CheckConstraint(
                condition=Q(quantity__gt=0),
                name="ck_usage_event_quantity_positive",
            ),
        ]

    def __str__(self) -> str:
        return (
            f"{self.organization.slug} | {self.metric_code} "
            f"+{self.quantity} ({self.idempotency_key})"
        )
