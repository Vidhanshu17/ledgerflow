import uuid
from datetime import timedelta

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.billing.models import CreditGrant, Invoice, PaymentAttempt, Subscription
from apps.billing.services import (
    close_billing_cycle,
    get_available_credits_cents,
    get_live_usage_preview,
    grant_prepaid_credits,
    issue_credit_note,
)
from apps.billing.tasks import charge_invoice_with_retry
from apps.common.exceptions import DomainError
from apps.common.money import dollars_to_cents
from apps.ledger.models import JournalEntry, LedgerLine
from apps.ledger.selectors import get_account_balances, verify_ledger_integrity
from apps.metering.selectors import get_daily_usage_series
from apps.tenants.demo import DEMO_ORG_SLUG, reset_demo_workspace
from apps.tenants.models import APIKey, Organization
from apps.tenants.services import create_api_key, revoke_api_key


def _get_demo_org() -> Organization:
    org = Organization.objects.filter(slug=DEMO_ORG_SLUG).first()
    if org is None:
        result = reset_demo_workspace()
        org = result["organization"]
    return org


def _get_or_mint_session_key(request, org: Organization) -> str:
    """Keeps one live API key in the browser session so Playground hits real DRF endpoints."""
    session_key = request.session.get("console_api_key")
    if session_key and len(session_key) >= 16:
        prefix = session_key[:12]
        if APIKey.objects.filter(organization=org, prefix=prefix, revoked_at__isnull=True).exists():
            return session_key

    _, raw_key = create_api_key(organization=org, name="Interactive Console Session")
    request.session["console_api_key"] = raw_key
    return raw_key


def _base_context(org: Organization, active_nav: str) -> dict:
    integrity = verify_ledger_integrity(organization=org)
    return {
        "org": org,
        "active_nav": active_nav,
        "integrity": integrity,
    }


def overview_view(request):
    org = _get_demo_org()
    sub = (
        Subscription.objects.select_related("organization", "plan")
        .prefetch_related("plan__tiers")
        .filter(
            organization=org, status__in=[Subscription.Status.ACTIVE, Subscription.Status.PAST_DUE]
        )
        .first()
    )
    if sub is None:
        reset_demo_workspace()
        sub = (
            Subscription.objects.select_related("organization", "plan")
            .prefetch_related("plan__tiers")
            .filter(organization=org)
            .first()
        )

    preview = get_live_usage_preview(sub)
    daily_series = get_daily_usage_series(
        organization=org,
        metric_code=sub.plan.metric_code,
        days=14,
    )

    usage_tiers = []
    prev_bound = 0
    for item in preview["tiers"]:
        if item["line_type"] != "USAGE_TIER":
            continue
        upper = item["tier_upper_bound"]
        capacity = (upper - prev_bound) if upper is not None else max(item["quantity"], 200)
        fill_pct = min(100, int((item["quantity"] / capacity) * 100)) if capacity > 0 else 0
        usage_tiers.append(
            {
                **item,
                "capacity_label": f"{capacity:,} units" if upper is not None else "Unlimited",
                "fill_pct": fill_pct,
            }
        )
        if upper is not None:
            prev_bound = upper

    recent_invoices = Invoice.objects.filter(organization=org)[:5]

    ctx = {
        **_base_context(org, "overview"),
        "subscription": sub,
        "preview": preview,
        "usage_tiers": usage_tiers,
        "daily_series": daily_series,
        "recent_invoices": recent_invoices,
    }
    return render(request, "console/overview.html", ctx)


def playground_view(request):
    org = _get_demo_org()
    api_key = _get_or_mint_session_key(request, org)
    sub = (
        Subscription.objects.select_related("plan")
        .filter(organization=org, status=Subscription.Status.ACTIVE)
        .first()
    )
    ctx = {
        **_base_context(org, "playground"),
        "console_api_key": api_key,
        "default_metric": sub.plan.metric_code if sub else "api_request",
        "available_credits_cents": get_available_credits_cents(org),
    }
    return render(request, "console/playground.html", ctx)


def ledger_view(request):
    org = _get_demo_org()
    balances = get_account_balances(org)
    entries = list(
        JournalEntry.objects.filter(organization=org).prefetch_related("lines__account")[:40]
    )
    for entry in entries:
        entry.total_cents = sum(
            line.amount_cents
            for line in entry.lines.all()
            if line.direction == LedgerLine.Direction.DEBIT
        )

    ctx = {
        **_base_context(org, "ledger"),
        "balances": balances,
        "entries": entries,
    }
    return render(request, "console/ledger.html", ctx)


def billing_view(request):
    org = _get_demo_org()
    sub = (
        Subscription.objects.select_related("organization", "plan")
        .prefetch_related("plan__tiers")
        .filter(
            organization=org, status__in=[Subscription.Status.ACTIVE, Subscription.Status.PAST_DUE]
        )
        .first()
    )
    preview = get_live_usage_preview(sub) if sub else None
    invoices = Invoice.objects.filter(organization=org).prefetch_related(
        "line_items", "payment_attempts"
    )[:25]
    grants = list(CreditGrant.objects.filter(organization=org))
    now = timezone.now()
    for grant in grants:
        grant.is_expired = grant.expires_at <= now
        grant.remaining_pct = (
            int((grant.remaining_amount_cents / grant.initial_amount_cents) * 100)
            if grant.initial_amount_cents > 0
            else 0
        )

    ctx = {
        **_base_context(org, "billing"),
        "subscription": sub,
        "preview": preview,
        "invoices": invoices,
        "grants": grants,
        "available_credits_cents": get_available_credits_cents(org),
    }
    return render(request, "console/billing.html", ctx)


def settings_view(request):
    org = _get_demo_org()
    sub = (
        Subscription.objects.select_related("plan")
        .prefetch_related("plan__tiers")
        .filter(organization=org)
        .first()
    )
    keys = APIKey.objects.filter(organization=org)[:20]
    fresh_key = request.session.pop("newly_created_api_key", None)

    ctx = {
        **_base_context(org, "settings"),
        "subscription": sub,
        "api_keys": keys,
        "fresh_key": fresh_key,
    }
    return render(request, "console/settings.html", ctx)


def partial_invoice_table(request):
    org = _get_demo_org()
    invoices = Invoice.objects.filter(organization=org).prefetch_related(
        "line_items", "payment_attempts"
    )[:25]
    return render(
        request,
        "console/partials/invoice_table.html",
        {"org": org, "invoices": invoices},
    )


def partial_ledger_audit(request):
    org = _get_demo_org()
    report = verify_ledger_integrity(organization=org)
    return render(
        request,
        "console/partials/audit_banner.html",
        {"org": org, "report": report, "checked_at": timezone.now()},
    )


@require_POST
def action_reset_demo(request):
    reset_demo_workspace()
    messages.success(request, "Demo workspace reset to clean Acme AI Corp baseline.")
    return redirect(request.META.get("HTTP_REFERER") or "console-overview")


@require_POST
def action_close_cycle(request):
    org = _get_demo_org()
    sub = get_object_or_404(Subscription, organization=org, status=Subscription.Status.ACTIVE)
    simulate_mode = request.POST.get("simulate_mode", PaymentAttempt.SimulateMode.SUCCESS).upper()
    auto_charge = request.POST.get("auto_charge", "on") == "on"

    invoice, _ = close_billing_cycle(subscription_id=sub.id)
    if auto_charge and invoice.total_due_cents > 0:
        invoice.payment_status = Invoice.PaymentStatus.RETRYING
        invoice.save(update_fields=["payment_status", "updated_at"])
        charge_invoice_with_retry.delay(str(invoice.id), simulate_mode)
        messages.info(
            request,
            f"Generated {invoice.invoice_number} and queued Celery charge in {simulate_mode} mode.",
        )
    else:
        messages.success(request, f"Generated invoice {invoice.invoice_number} ({invoice.status}).")
    return redirect("console-billing")


@require_POST
def action_charge_invoice(request, pk):
    org = _get_demo_org()
    invoice = get_object_or_404(Invoice, pk=pk, organization=org)
    simulate_mode = request.POST.get("simulate_mode", PaymentAttempt.SimulateMode.SUCCESS).upper()
    if invoice.status == Invoice.Status.FINALIZED and invoice.total_due_cents > 0:
        invoice.payment_status = Invoice.PaymentStatus.RETRYING
        invoice.save(update_fields=["payment_status", "updated_at"])
        charge_invoice_with_retry.delay(str(invoice.id), simulate_mode)
        messages.info(
            request,
            f"Queued Celery payment retry for {invoice.invoice_number} ({simulate_mode} mode).",
        )
    return redirect("console-billing")


@require_POST
def action_credit_note(request, pk):
    org = _get_demo_org()
    invoice = get_object_or_404(Invoice, pk=pk, organization=org)
    reason = request.POST.get("reason", "Console Finance Ops reversal")
    try:
        issue_credit_note(invoice=invoice, reason=reason)
        messages.success(request, f"Posted reversing credit note for {invoice.invoice_number}.")
    except DomainError as exc:
        messages.error(request, exc.message)
    return redirect("console-billing")


@require_POST
def action_grant_credit(request):
    org = _get_demo_org()
    name = request.POST.get("name", "Prepaid Credit Pack").strip() or "Prepaid Credit Pack"
    try:
        amount_cents = dollars_to_cents(request.POST.get("amount_dollars", "25"))
        expires_days = max(1, min(365, int(request.POST.get("expires_days", "30"))))
        grant_prepaid_credits(
            organization=org,
            name=name,
            amount_cents=amount_cents,
            expires_at=timezone.now() + timedelta(days=expires_days),
            idempotency_key=f"console_grant_{uuid.uuid4().hex[:12]}",
        )
        messages.success(request, f"Issued prepaid credit grant '{name}'.")
    except (DomainError, ValueError) as exc:
        messages.error(request, str(exc))
    return redirect("console-billing")


@require_POST
def action_create_key(request):
    org = _get_demo_org()
    name = request.POST.get("name", "Console API Key").strip() or "Console API Key"
    _, raw_key = create_api_key(organization=org, name=name)
    request.session["newly_created_api_key"] = raw_key
    messages.success(request, "API key generated. Copy it now—only the SHA-256 hash is stored.")
    return redirect("console-settings")


@require_POST
def action_revoke_key(request, pk):
    org = _get_demo_org()
    key = get_object_or_404(APIKey, pk=pk, organization=org)
    revoke_api_key(api_key=key)
    messages.warning(request, f"Revoked API key {key.prefix}...")
    return redirect("console-settings")
