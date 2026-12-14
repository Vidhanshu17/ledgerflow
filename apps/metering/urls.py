from django.urls import path

from .views import UsageEventBatchIngestView, UsageEventIngestView, UsageSummaryView

urlpatterns = [
    path("", UsageEventIngestView.as_view(), name="usage-event-ingest"),
    path("batch/", UsageEventBatchIngestView.as_view(), name="usage-event-batch"),
    path("summary/", UsageSummaryView.as_view(), name="usage-event-summary"),
]
