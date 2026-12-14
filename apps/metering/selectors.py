from datetime import datetime, timedelta

from django.db.models import BigIntegerField, Count, Sum
from django.db.models.functions import Coalesce, TruncDate
from django.utils import timezone

from apps.tenants.models import Organization

from .models import UsageEvent


def get_period_usage_total(
    *,
    organization: Organization,
    metric_code: str,
    period_start: datetime,
    period_end: datetime,
) -> int:
    """Computes total metered units for a billing window in a single SQL query."""
    result = UsageEvent.objects.filter(
        organization=organization,
        metric_code=metric_code,
        occurred_at__gte=period_start,
        occurred_at__lt=period_end,
    ).aggregate(
        total=Coalesce(Sum("quantity"), 0, output_field=BigIntegerField()),
    )
    return int(result["total"])


def get_usage_summary_by_metric(
    *,
    organization: Organization,
    period_start: datetime | None = None,
    period_end: datetime | None = None,
) -> list[dict]:
    """Aggregates usage volume and event counts grouped by metric_code."""
    qs = UsageEvent.objects.filter(organization=organization)
    if period_start is not None:
        qs = qs.filter(occurred_at__gte=period_start)
    if period_end is not None:
        qs = qs.filter(occurred_at__lt=period_end)

    rows = (
        qs.values("metric_code")
        .annotate(
            total_quantity=Coalesce(Sum("quantity"), 0, output_field=BigIntegerField()),
            event_count=Count("id"),
        )
        .order_by("metric_code")
    )
    return [
        {
            "metric_code": row["metric_code"],
            "total_quantity": int(row["total_quantity"]),
            "event_count": int(row["event_count"]),
        }
        for row in rows
    ]


def get_daily_usage_series(
    *,
    organization: Organization,
    metric_code: str | None = None,
    days: int = 14,
) -> list[dict]:
    """Returns a continuous zero-filled daily time series for dashboard charts."""
    today = timezone.now().date()
    start_date = today - timedelta(days=days - 1)

    qs = UsageEvent.objects.filter(
        organization=organization,
        occurred_at__date__gte=start_date,
        occurred_at__date__lte=today,
    )
    if metric_code:
        qs = qs.filter(metric_code=metric_code)

    grouped = (
        qs.annotate(day=TruncDate("occurred_at"))
        .values("day")
        .annotate(
            total_quantity=Coalesce(Sum("quantity"), 0, output_field=BigIntegerField()),
            event_count=Count("id"),
        )
        .order_by("day")
    )
    by_day = {
        row["day"]: {
            "total_quantity": int(row["total_quantity"]),
            "event_count": int(row["event_count"]),
        }
        for row in grouped
    }

    series: list[dict] = []
    for offset in range(days):
        current_day = start_date + timedelta(days=offset)
        metrics = by_day.get(current_day, {"total_quantity": 0, "event_count": 0})
        series.append(
            {
                "date": current_day.isoformat(),
                "total_quantity": metrics["total_quantity"],
                "event_count": metrics["event_count"],
            }
        )
    return series
