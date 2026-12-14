import uuid
from datetime import datetime, timedelta
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import BigIntegerField, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.common.exceptions import DomainError
from apps.common.money import cents_to_display
from apps.ledger.models import JournalEntry, LedgerAccount, LedgerLine
from apps.ledger.services import LineSpec, create_reversing_entry, post_journal_entry
from apps.metering.selectors import get_period_usage_total
from apps.tenants.models import Organization

from .gateway import charge_mock_gateway
from .models import CreditGrant, Invoice, InvoiceLineItem, PaymentAttempt, Subscription
from .pricing import rate_subscription_usage


def grant_prepaid_credits(
    *,
    organization: Organization,
    name: str,
    amount_cents: int,
    expires_at: datetime,
    idempotency_key: str,
    priority: int = 100,
) -> tuple[CreditGrant, bool]:
    clean_key = idempotency_key.strip()
    if not clean_key:
        raise DomainError("Idempotency-Key is required when granting credits.")
    if amount_cents <= 0:
        raise DomainError("Credit grant amount must be positive.")
    if expires_at <= timezone.now():
        raise DomainError("Credit grant expiration must be in the future.")

    ledger_idem_key = f"credit_grant:{clean_key}"
    existing_entry = JournalEntry.objects.filter(
        organization=organization,
        idempotency_key=ledger_idem_key,
    ).first()
    if existing_entry is not None and hasattr(existing_entry, "credit_grant"):
        return existing_entry.credit_grant, False

    with transaction.atomic():
        entry, created = post_journal_entry(
            organization=organization,
            reference_type=JournalEntry.ReferenceType.CREDIT_GRANTED,
            reference_id=clean_key,
            idempotency_key=ledger_idem_key,
            description=f"Prepaid credit grant: {name}",
            lines=[
                LineSpec(
                    account_code=LedgerAccount.AccountCode.CASH_CLEARING,
                    direction=LedgerLine.Direction.DEBIT,
                    amount_cents=amount_cents,
                ),
                LineSpec(
                    account_code=LedgerAccount.AccountCode.PREPAID_CREDITS,
                    direction=LedgerLine.Direction.CREDIT,
                    amount_cents=amount_cents,
                ),
            ],
        )
        if not created and hasattr(entry, "credit_grant"):
            return entry.credit_grant, False

        grant = CreditGrant.objects.create(
            organization=organization,
            name=name,
            initial_amount_cents=amount_cents,
            remaining_amount_cents=amount_cents,
            expires_at=expires_at,
            priority=priority,
            journal_entry=entry,
        )
        return grant, True


def apply_fifo_credits(
    *,
    organization: Organization,
    max_amount_cents: int,
    reference_id: str,
    idempotency_key: str,
    now: datetime | None = None,
) -> int:
    if max_amount_cents <= 0:
        return 0

    as_of = now or timezone.now()
    with transaction.atomic():
        grants = list(
            CreditGrant.objects.select_for_update()
            .filter(
                organization=organization,
                remaining_amount_cents__gt=0,
                expires_at__gt=as_of,
            )
            .order_by("expires_at", "priority", "created_at")
        )

        remaining_needed = max_amount_cents
        total_consumed = 0

        for grant in grants:
            if remaining_needed <= 0:
                break
            consume = min(grant.remaining_amount_cents, remaining_needed)
            grant.remaining_amount_cents -= consume
            grant.save(update_fields=["remaining_amount_cents", "updated_at"])
            remaining_needed -= consume
            total_consumed += consume

        if total_consumed > 0:
            post_journal_entry(
                organization=organization,
                reference_type=JournalEntry.ReferenceType.CREDIT_APPLIED,
                reference_id=reference_id,
                idempotency_key=idempotency_key,
                description=(
                    f"Applied {cents_to_display(total_consumed, organization.currency)} "
                    f"prepaid credits to {reference_id}"
                ),
                lines=[
                    LineSpec(
                        account_code=LedgerAccount.AccountCode.PREPAID_CREDITS,
                        direction=LedgerLine.Direction.DEBIT,
                        amount_cents=total_consumed,
                    ),
                    LineSpec(
                        account_code=LedgerAccount.AccountCode.ACCOUNTS_RECEIVABLE,
                        direction=LedgerLine.Direction.CREDIT,
                        amount_cents=total_consumed,
                    ),
                ],
            )

        return total_consumed


def get_available_credits_cents(organization: Organization, as_of: datetime | None = None) -> int:
    check_time = as_of or timezone.now()
    result = CreditGrant.objects.filter(
        organization=organization,
        remaining_amount_cents__gt=0,
        expires_at__gt=check_time,
    ).aggregate(
        total=Coalesce(Sum("remaining_amount_cents"), 0, output_field=BigIntegerField()),
    )
    return int(result["total"])


def get_live_usage_preview(subscription: Subscription, as_of: datetime | None = None) -> dict:
    check_time = as_of or timezone.now()
    total_units = get_period_usage_total(
        organization=subscription.organization,
        metric_code=subscription.plan.metric_code,
        period_start=subscription.current_period_start,
        period_end=subscription.current_period_end,
    )
    rating = rate_subscription_usage(subscription, total_units)
    available_credits = get_available_credits_cents(subscription.organization, as_of=check_time)
    credits_applicable = min(rating.subtotal_cents, available_credits)
    projected_due = rating.subtotal_cents - credits_applicable
    currency = subscription.organization.currency

    return {
        "subscription_id": str(subscription.id),
        "plan_code": subscription.plan.code,
        "plan_name": subscription.plan.name,
        "metric_code": rating.metric_code,
        "period_start": subscription.current_period_start.isoformat(),
        "period_end": subscription.current_period_end.isoformat(),
        "total_units": rating.total_units,
        "base_fee_cents": rating.base_fee_cents,
        "usage_subtotal_cents": rating.usage_subtotal_cents,
        "subtotal_cents": rating.subtotal_cents,
        "subtotal_display": cents_to_display(rating.subtotal_cents, currency),
        "available_credits_cents": available_credits,
        "available_credits_display": cents_to_display(available_credits, currency),
        "credits_applicable_cents": credits_applicable,
        "projected_total_due_cents": projected_due,
        "projected_total_due_display": cents_to_display(projected_due, currency),
        "tiers": [
            {
                "line_type": item.line_type,
                "description": item.description,
                "tier_order": item.tier_order,
                "tier_upper_bound": item.tier_upper_bound,
                "quantity": item.quantity,
                "unit_price_cents": str(item.unit_price_cents),
                "amount_cents": item.amount_cents,
                "amount_display": cents_to_display(item.amount_cents, currency),
            }
            for item in rating.line_items
        ],
    }


def _generate_invoice_number(period_end: datetime) -> str:
    suffix = uuid.uuid4().hex[:6].upper()
    return f"INV-{period_end.strftime('%Y%m')}-{suffix}"


def close_billing_cycle(
    *,
    subscription_id,
    as_of: datetime | None = None,
) -> tuple[Invoice, bool]:
    close_time = as_of or timezone.now()

    with transaction.atomic():
        sub = (
            Subscription.objects.select_for_update()
            .select_related("organization", "plan")
            .prefetch_related("plan__tiers")
            .get(pk=subscription_id)
        )

        existing = (
            Invoice.objects.prefetch_related("line_items", "payment_attempts")
            .filter(
                subscription=sub,
                period_start=sub.current_period_start,
                period_end=sub.current_period_end,
            )
            .first()
        )
        if existing is not None:
            return existing, False

        total_units = get_period_usage_total(
            organization=sub.organization,
            metric_code=sub.plan.metric_code,
            period_start=sub.current_period_start,
            period_end=sub.current_period_end,
        )
        rating = rate_subscription_usage(sub, total_units)
        invoice_number = _generate_invoice_number(sub.current_period_end)

        try:
            invoice = Invoice.objects.create(
                organization=sub.organization,
                subscription=sub,
                invoice_number=invoice_number,
                status=Invoice.Status.DRAFT,
                period_start=sub.current_period_start,
                period_end=sub.current_period_end,
                total_usage_units=total_units,
                subtotal_cents=rating.subtotal_cents,
                credits_applied_cents=0,
                total_due_cents=rating.subtotal_cents,
            )
        except IntegrityError:
            existing = Invoice.objects.prefetch_related("line_items", "payment_attempts").get(
                subscription=sub,
                period_start=sub.current_period_start,
                period_end=sub.current_period_end,
            )
            return existing, False

        line_objs = [
            InvoiceLineItem(
                invoice=invoice,
                line_type=item.line_type,
                description=item.description,
                quantity=item.quantity,
                unit_price_cents=item.unit_price_cents,
                amount_cents=item.amount_cents,
            )
            for item in rating.line_items
        ]
        InvoiceLineItem.objects.bulk_create(line_objs)

        if rating.subtotal_cents > 0:
            entry, _ = post_journal_entry(
                organization=sub.organization,
                reference_type=JournalEntry.ReferenceType.INVOICE_FINALIZED,
                reference_id=invoice.invoice_number,
                idempotency_key=f"invoice_finalized:{invoice.id}",
                description=f"Invoice {invoice.invoice_number} finalized ({total_units:,} units)",
                lines=[
                    LineSpec(
                        account_code=LedgerAccount.AccountCode.ACCOUNTS_RECEIVABLE,
                        direction=LedgerLine.Direction.DEBIT,
                        amount_cents=rating.subtotal_cents,
                    ),
                    LineSpec(
                        account_code=LedgerAccount.AccountCode.USAGE_REVENUE,
                        direction=LedgerLine.Direction.CREDIT,
                        amount_cents=rating.subtotal_cents,
                    ),
                ],
            )
            invoice.journal_entry = entry

            credits_used = apply_fifo_credits(
                organization=sub.organization,
                max_amount_cents=rating.subtotal_cents,
                reference_id=invoice.invoice_number,
                idempotency_key=f"invoice_credits:{invoice.id}",
                now=close_time,
            )
            if credits_used > 0:
                invoice.credits_applied_cents = credits_used
                invoice.total_due_cents = rating.subtotal_cents - credits_used
                InvoiceLineItem.objects.create(
                    invoice=invoice,
                    line_type=InvoiceLineItem.LineType.CREDIT_APPLIED,
                    description="Prepaid credit balance applied (FIFO)",
                    quantity=1,
                    unit_price_cents=Decimal(-credits_used),
                    amount_cents=-credits_used,
                )

        invoice.transition_to(Invoice.Status.FINALIZED)
        if invoice.total_due_cents == 0:
            invoice.transition_to(Invoice.Status.PAID)
        invoice.save()

        next_start = sub.current_period_end
        sub.current_period_start = next_start
        sub.current_period_end = next_start + timedelta(days=30)
        sub.save(update_fields=["current_period_start", "current_period_end", "updated_at"])

    return (
        Invoice.objects.prefetch_related("line_items", "payment_attempts").get(pk=invoice.pk),
        True,
    )


def execute_invoice_payment_attempt(
    *,
    invoice_id,
    simulate_mode: str = PaymentAttempt.SimulateMode.SUCCESS,
) -> tuple[Invoice, PaymentAttempt | None, bool]:
    """
    Executes one gateway payment attempt under row lock.
    Returns (invoice, attempt, should_retry).
    """
    with transaction.atomic():
        invoice = (
            Invoice.objects.select_for_update().select_related("organization").get(pk=invoice_id)
        )

        if invoice.status == Invoice.Status.PAID:
            return invoice, None, False
        if invoice.status != Invoice.Status.FINALIZED:
            raise DomainError(f"Cannot charge invoice in {invoice.status} status.")

        if invoice.total_due_cents == 0:
            invoice.transition_to(Invoice.Status.PAID)
            invoice.save(update_fields=["status", "payment_status", "paid_at", "updated_at"])
            return invoice, None, False

        attempt_number = invoice.payment_attempts.count() + 1
        result = charge_mock_gateway(
            invoice_number=invoice.invoice_number,
            amount_cents=invoice.total_due_cents,
            attempt_number=attempt_number,
            simulate_mode=simulate_mode,
        )

        attempt = PaymentAttempt.objects.create(
            invoice=invoice,
            attempt_number=attempt_number,
            simulate_mode=simulate_mode.upper(),
            status=result.status,
            gateway_reference=result.gateway_reference,
            error_message=result.error_message,
        )

        if result.succeeded:
            post_journal_entry(
                organization=invoice.organization,
                reference_type=JournalEntry.ReferenceType.PAYMENT_RECEIVED,
                reference_id=invoice.invoice_number,
                idempotency_key=f"invoice_paid:{invoice.id}",
                description=(
                    f"Payment captured for {invoice.invoice_number} ({result.gateway_reference})"
                ),
                lines=[
                    LineSpec(
                        account_code=LedgerAccount.AccountCode.CASH_CLEARING,
                        direction=LedgerLine.Direction.DEBIT,
                        amount_cents=invoice.total_due_cents,
                    ),
                    LineSpec(
                        account_code=LedgerAccount.AccountCode.ACCOUNTS_RECEIVABLE,
                        direction=LedgerLine.Direction.CREDIT,
                        amount_cents=invoice.total_due_cents,
                    ),
                ],
            )
            invoice.transition_to(Invoice.Status.PAID)
            invoice.save(update_fields=["status", "payment_status", "paid_at", "updated_at"])
            should_retry = False
        elif result.retryable:
            invoice.payment_status = Invoice.PaymentStatus.RETRYING
            invoice.save(update_fields=["payment_status", "updated_at"])
            should_retry = True
        else:
            invoice.payment_status = Invoice.PaymentStatus.FAILED
            invoice.save(update_fields=["payment_status", "updated_at"])
            should_retry = False

    hydrated = Invoice.objects.prefetch_related("line_items", "payment_attempts").get(pk=invoice.pk)
    return hydrated, attempt, should_retry


def issue_credit_note(*, invoice: Invoice, reason: str) -> Invoice:
    clean_reason = reason.strip() or "Customer billing adjustment"

    with transaction.atomic():
        locked_invoice = (
            Invoice.objects.select_for_update()
            .select_related("organization", "journal_entry")
            .get(pk=invoice.pk)
        )
        if locked_invoice.credit_note_entry is not None:
            raise DomainError("A credit note has already been issued for this invoice.")
        if locked_invoice.status not in {Invoice.Status.FINALIZED, Invoice.Status.PAID}:
            raise DomainError(
                f"Cannot issue a credit note for an invoice in {locked_invoice.status} status."
            )
        if locked_invoice.journal_entry is None or locked_invoice.subtotal_cents == 0:
            raise DomainError("Invoice has no posted revenue entry to reverse.")

        reversal, _ = create_reversing_entry(
            entry=locked_invoice.journal_entry,
            idempotency_key=f"credit_note:{locked_invoice.id}",
            reason=f"{locked_invoice.invoice_number}: {clean_reason}",
        )
        locked_invoice.credit_note_entry = reversal

        if locked_invoice.status == Invoice.Status.FINALIZED:
            locked_invoice.transition_to(Invoice.Status.VOID)

        locked_invoice.save(
            update_fields=["credit_note_entry", "status", "payment_status", "updated_at"]
        )

    return Invoice.objects.prefetch_related("line_items", "payment_attempts").get(
        pk=locked_invoice.pk
    )
