from django.urls import path

from . import views

urlpatterns = [
    path("", views.overview_view, name="console-overview"),
    path("playground/", views.playground_view, name="console-playground"),
    path("ledger/", views.ledger_view, name="console-ledger"),
    path("billing/", views.billing_view, name="console-billing"),
    path("settings/", views.settings_view, name="console-settings"),
    # HTMX live fragments
    path("partials/invoices/", views.partial_invoice_table, name="console-partial-invoices"),
    path("partials/audit/", views.partial_ledger_audit, name="console-partial-audit"),
    # Server-driven actions
    path("actions/reset-demo/", views.action_reset_demo, name="console-reset-demo"),
    path("actions/close-cycle/", views.action_close_cycle, name="console-close-cycle"),
    path(
        "actions/invoices/<uuid:pk>/charge/",
        views.action_charge_invoice,
        name="console-charge-invoice",
    ),
    path(
        "actions/invoices/<uuid:pk>/credit-note/",
        views.action_credit_note,
        name="console-credit-note",
    ),
    path("actions/credits/grant/", views.action_grant_credit, name="console-grant-credit"),
    path("actions/keys/create/", views.action_create_key, name="console-create-key"),
    path("actions/keys/<uuid:pk>/revoke/", views.action_revoke_key, name="console-revoke-key"),
]
