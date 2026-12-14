from django.db import models

from apps.common.models import TimeStampedUUIDModel


class Organization(TimeStampedUUIDModel):
    class Currency(models.TextChoices):
        USD = "USD", "US Dollar"
        INR = "INR", "Indian Rupee"
        EUR = "EUR", "Euro"

    name = models.CharField(max_length=120)
    slug = models.SlugField(max_length=120, unique=True)
    currency = models.CharField(max_length=3, choices=Currency.choices, default=Currency.USD)
    billing_email = models.EmailField()
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return f"{self.name} ({self.slug})"


class APIKey(TimeStampedUUIDModel):
    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="api_keys",
    )
    name = models.CharField(max_length=100, help_text="Label such as 'Production Ingestion'")
    prefix = models.CharField(max_length=12, db_index=True)
    hashed_key = models.CharField(max_length=64, unique=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        status_tag = "REVOKED" if self.revoked_at else "ACTIVE"
        return f"{self.organization.slug} | {self.prefix}... ({status_tag})"

    @property
    def is_valid(self) -> bool:
        return self.revoked_at is None and self.organization.is_active
