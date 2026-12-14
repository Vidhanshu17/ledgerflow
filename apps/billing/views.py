from django.shortcuts import get_object_or_404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.generics import ListAPIView, RetrieveAPIView
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.common.exceptions import MissingIdempotencyKeyAPIException
from apps.tenants.permissions import IsActiveTenant

from .models import CreditGrant, Invoice, Subscription
from .serializers import (
    ChargeInvoiceRequestSerializer,
    CloseCycleRequestSerializer,
    CreditGrantCreateSerializer,
    CreditGrantSerializer,
    CreditNoteRequestSerializer,
    InvoiceSerializer,
    SubscriptionSerializer,
)
from .services import (
    close_billing_cycle,
    execute_invoice_payment_attempt,
    get_available_credits_cents,
    get_live_usage_preview,
    grant_prepaid_credits,
    issue_credit_note,
)
from .tasks import charge_invoice_with_retry


class ActiveSubscriptionPreviewView(APIView):
    permission_classes = [IsActiveTenant]

    @extend_schema(
        summary="Get active subscription and live mid-cycle usage/tier bill preview",
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request):
        sub = get_object_or_404(
            Subscription.objects.select_related("organization", "plan").prefetch_related(
                "plan__tiers"
            ),
            organization=request.user.organization,
            status__in=[Subscription.Status.ACTIVE, Subscription.Status.PAST_DUE],
        )
        return Response(
            {
                "subscription": SubscriptionSerializer(sub).data,
                "preview": get_live_usage_preview(sub),
            }
        )


class CloseBillingCycleView(APIView):
    permission_classes = [IsActiveTenant]

    @extend_schema(
        summary="Close current billing cycle, apply FIFO credits, and optionally enqueue payment",
        request=CloseCycleRequestSerializer,
        responses={201: InvoiceSerializer, 200: InvoiceSerializer},
    )
    def post(self, request, subscription_id):
        sub = get_object_or_404(
            Subscription,
            pk=subscription_id,
            organization=request.user.organization,
        )
        req_serializer = CloseCycleRequestSerializer(data=request.data or {})
        req_serializer.is_valid(raise_exception=True)

        invoice, created = close_billing_cycle(subscription_id=sub.id)
        if req_serializer.validated_data["auto_charge"] and invoice.total_due_cents > 0:
            mode = req_serializer.validated_data["simulate_mode"]
            invoice.payment_status = Invoice.PaymentStatus.RETRYING
            invoice.save(update_fields=["payment_status", "updated_at"])
            charge_invoice_with_retry.delay(str(invoice.id), mode)
            invoice = Invoice.objects.prefetch_related("line_items", "payment_attempts").get(
                pk=invoice.pk
            )

        http_status = status.HTTP_201_CREATED if created else status.HTTP_200_OK
        return Response(InvoiceSerializer(invoice).data, status=http_status)


class InvoiceChargeView(APIView):
    permission_classes = [IsActiveTenant]

    @extend_schema(
        summary="Charge a finalized invoice via simulated gateway (sync or async Celery retry)",
        request=ChargeInvoiceRequestSerializer,
        responses={200: InvoiceSerializer, 202: InvoiceSerializer},
    )
    def post(self, request, pk):
        invoice = get_object_or_404(
            Invoice,
            pk=pk,
            organization=request.user.organization,
        )
        serializer = ChargeInvoiceRequestSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        mode = serializer.validated_data["simulate_mode"]

        if serializer.validated_data["async_worker"]:
            if invoice.status == Invoice.Status.FINALIZED and invoice.total_due_cents > 0:
                invoice.payment_status = Invoice.PaymentStatus.RETRYING
                invoice.save(update_fields=["payment_status", "updated_at"])
                charge_invoice_with_retry.delay(str(invoice.id), mode)
            refreshed = Invoice.objects.prefetch_related("line_items", "payment_attempts").get(
                pk=invoice.pk
            )
            return Response(InvoiceSerializer(refreshed).data, status=status.HTTP_202_ACCEPTED)

        updated, _, _ = execute_invoice_payment_attempt(invoice_id=invoice.id, simulate_mode=mode)
        return Response(InvoiceSerializer(updated).data, status=status.HTTP_200_OK)


class CreditGrantListCreateView(APIView):
    permission_classes = [IsActiveTenant]

    @extend_schema(
        summary="List prepaid credit grants and available balance",
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request):
        org = request.user.organization
        grants = CreditGrant.objects.select_related("organization").filter(organization=org)
        return Response(
            {
                "available_credits_cents": get_available_credits_cents(org),
                "grants": CreditGrantSerializer(grants, many=True).data,
            }
        )

    @extend_schema(
        summary="Grant expiring prepaid credits (idempotent)",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                type=OpenApiTypes.STR,
                location=OpenApiParameter.HEADER,
                required=True,
            ),
        ],
        request=CreditGrantCreateSerializer,
        responses={201: CreditGrantSerializer, 200: CreditGrantSerializer},
    )
    def post(self, request):
        idem_key = request.headers.get("Idempotency-Key", "").strip()
        if not idem_key:
            raise MissingIdempotencyKeyAPIException()

        serializer = CreditGrantCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        grant, created = grant_prepaid_credits(
            organization=request.user.organization,
            idempotency_key=idem_key,
            **serializer.validated_data,
        )
        http_status = status.HTTP_201_CREATED if created else status.HTTP_200_OK
        return Response(CreditGrantSerializer(grant).data, status=http_status)


class InvoiceListView(ListAPIView):
    permission_classes = [IsActiveTenant]
    serializer_class = InvoiceSerializer
    ordering = ["-period_end", "-created_at"]

    def get_queryset(self):
        qs = (
            Invoice.objects.select_related("organization")
            .prefetch_related("line_items", "payment_attempts")
            .filter(organization=self.request.user.organization)
        )
        status_filter = self.request.query_params.get("status")
        if status_filter:
            qs = qs.filter(status=status_filter.upper())
        return qs


class InvoiceDetailView(RetrieveAPIView):
    permission_classes = [IsActiveTenant]
    serializer_class = InvoiceSerializer
    lookup_field = "pk"

    def get_queryset(self):
        return (
            Invoice.objects.select_related("organization")
            .prefetch_related("line_items", "payment_attempts")
            .filter(organization=self.request.user.organization)
        )


class InvoiceCreditNoteView(APIView):
    permission_classes = [IsActiveTenant]

    @extend_schema(
        summary="Issue a credit note reversing a finalized invoice",
        request=CreditNoteRequestSerializer,
        responses={200: InvoiceSerializer},
    )
    def post(self, request, pk):
        invoice = get_object_or_404(
            Invoice,
            pk=pk,
            organization=request.user.organization,
        )
        serializer = CreditNoteRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        updated = issue_credit_note(invoice=invoice, reason=serializer.validated_data["reason"])
        return Response(InvoiceSerializer(updated).data)
