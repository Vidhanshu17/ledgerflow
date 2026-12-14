from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.common.exceptions import MissingIdempotencyKeyAPIException
from apps.tenants.permissions import IsActiveTenant

from .selectors import get_daily_usage_series, get_usage_summary_by_metric
from .serializers import (
    BatchUsageIngestSerializer,
    UsageEventInputSerializer,
    UsageEventOutputSerializer,
)
from .services import ingest_usage_batch, ingest_usage_event


class UsageEventIngestView(APIView):
    permission_classes = [IsActiveTenant]

    @extend_schema(
        summary="Ingest a single metered usage event (idempotent)",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                type=OpenApiTypes.STR,
                location=OpenApiParameter.HEADER,
                required=True,
                description="Unique client key preventing duplicate charges on retry.",
            ),
        ],
        request=UsageEventInputSerializer,
        responses={
            201: OpenApiResponse(response=UsageEventOutputSerializer, description="Event recorded"),
            200: OpenApiResponse(
                response=UsageEventOutputSerializer, description="Idempotent replay"
            ),
            409: OpenApiResponse(description="Idempotency-Key reused with different payload"),
        },
    )
    def post(self, request):
        idempotency_key = request.headers.get("Idempotency-Key", "").strip()
        if not idempotency_key:
            raise MissingIdempotencyKeyAPIException()

        serializer = UsageEventInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        event, created = ingest_usage_event(
            organization=request.user.organization,
            idempotency_key=idempotency_key,
            **serializer.validated_data,
        )
        http_status = status.HTTP_201_CREATED if created else status.HTTP_200_OK
        headers = {"X-Idempotent-Replay": "false" if created else "true"}
        return Response(UsageEventOutputSerializer(event).data, status=http_status, headers=headers)


class UsageEventBatchIngestView(APIView):
    permission_classes = [IsActiveTenant]

    @extend_schema(
        summary="Ingest a batch of usage events (up to 500 per request)",
        request=BatchUsageIngestSerializer,
        responses={200: OpenApiTypes.OBJECT},
    )
    def post(self, request):
        serializer = BatchUsageIngestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        outcomes = ingest_usage_batch(
            organization=request.user.organization,
            events=serializer.validated_data["events"],
        )
        created_count = sum(1 for _, created in outcomes if created)
        replayed_count = len(outcomes) - created_count

        return Response(
            {
                "created_count": created_count,
                "replayed_count": replayed_count,
                "results": [
                    {
                        "status": "created" if created else "replayed",
                        "event": UsageEventOutputSerializer(event).data,
                    }
                    for event, created in outcomes
                ],
            }
        )


class UsageSummaryView(APIView):
    permission_classes = [IsActiveTenant]

    @extend_schema(
        summary="Get SQL usage totals by metric and 14-day daily time series",
        parameters=[
            OpenApiParameter(name="metric_code", type=OpenApiTypes.STR, required=False),
            OpenApiParameter(name="days", type=OpenApiTypes.INT, required=False),
        ],
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request):
        metric_code = request.query_params.get("metric_code") or None
        try:
            days = max(1, min(90, int(request.query_params.get("days", 14))))
        except ValueError:
            days = 14

        org = request.user.organization
        return Response(
            {
                "by_metric": get_usage_summary_by_metric(organization=org),
                "daily_series": get_daily_usage_series(
                    organization=org,
                    metric_code=metric_code,
                    days=days,
                ),
            }
        )
