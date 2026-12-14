import logging

from celery import shared_task
from django.db import transaction
from django.utils import timezone

from .models import PaymentAttempt, Subscription
from .services import close_billing_cycle, execute_invoice_payment_attempt

logger = logging.getLogger(__name__)


@shared_task(bind=True, max_retries=4)
def charge_invoice_with_retry(
    self,
    invoice_id: str,
    simulate_mode: str = PaymentAttempt.SimulateMode.SUCCESS,
) -> dict:
    """
    Processes an invoice charge asynchronously with exponential backoff (2s, 4s, 8s...)
    when the payment gateway returns a transient timeout.
    """
    invoice, attempt, should_retry = execute_invoice_payment_attempt(
        invoice_id=invoice_id,
        simulate_mode=simulate_mode,
    )

    if should_retry and attempt is not None:
        backoff_seconds = 2**attempt.attempt_number
        logger.warning(
            "Transient gateway timeout for invoice %s (attempt %s); retrying in %ss.",
            invoice.invoice_number,
            attempt.attempt_number,
            backoff_seconds,
        )
        raise self.retry(countdown=backoff_seconds)

    return {
        "invoice_number": invoice.invoice_number,
        "status": invoice.status,
        "payment_status": invoice.payment_status,
        "attempts": invoice.payment_attempts.count(),
    }


@shared_task
def close_due_subscriptions() -> dict:
    """
    Periodic Celery Beat task that claims due subscriptions with SKIP LOCKED
    so parallel workers never double-close the same billing period.
    """
    now = timezone.now()
    due_ids = list(
        Subscription.objects.filter(
            status=Subscription.Status.ACTIVE,
            current_period_end__lte=now,
        ).values_list("id", flat=True)
    )

    closed_count = 0
    for sub_id in due_ids:
        with transaction.atomic():
            locked = (
                Subscription.objects.select_for_update(skip_locked=True)
                .filter(pk=sub_id, status=Subscription.Status.ACTIVE, current_period_end__lte=now)
                .first()
            )
            if locked is None:
                continue
            invoice, created = close_billing_cycle(subscription_id=locked.id, as_of=now)

        if created:
            closed_count += 1
            if invoice.total_due_cents > 0:
                charge_invoice_with_retry.delay(
                    str(invoice.id), PaymentAttempt.SimulateMode.SUCCESS
                )

    logger.info("close_due_subscriptions completed: closed %s subscription(s).", closed_count)
    return {"closed_subscriptions": closed_count}
