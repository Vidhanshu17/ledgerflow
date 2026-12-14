from drf_spectacular.utils import extend_schema
from rest_framework.generics import ListAPIView
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.tenants.permissions import IsActiveTenant

from .models import JournalEntry
from .selectors import get_account_balances, verify_ledger_integrity
from .serializers import (
    JournalEntrySerializer,
    LedgerAccountBalanceSerializer,
    LedgerVerificationSerializer,
)


class LedgerAccountBalanceListView(APIView):
    permission_classes = [IsActiveTenant]

    @extend_schema(
        summary="Get real-time SQL balances for all tenant ledger accounts",
        responses={200: LedgerAccountBalanceSerializer(many=True)},
    )
    def get(self, request):
        balances = get_account_balances(request.user.organization)
        return Response(balances)


class JournalEntryListView(ListAPIView):
    permission_classes = [IsActiveTenant]
    serializer_class = JournalEntrySerializer
    ordering = ["-posted_at", "-created_at"]

    def get_queryset(self):
        return JournalEntry.objects.filter(
            organization=self.request.user.organization
        ).prefetch_related("lines__account")


class LedgerVerifyView(APIView):
    permission_classes = [IsActiveTenant]

    @extend_schema(
        summary="Run real-time double-entry reconciliation check",
        responses={200: LedgerVerificationSerializer},
    )
    def post(self, request):
        report = verify_ledger_integrity(organization=request.user.organization)
        return Response(report)
