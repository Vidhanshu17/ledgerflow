from django.urls import path

from .views import (
    ActiveSubscriptionPreviewView,
    CloseBillingCycleView,
    CreditGrantListCreateView,
    InvoiceChargeView,
    InvoiceCreditNoteView,
    InvoiceDetailView,
    InvoiceListView,
)

urlpatterns = [
    path(
        "subscriptions/active/", ActiveSubscriptionPreviewView.as_view(), name="subscription-active"
    ),
    path(
        "subscriptions/<uuid:subscription_id>/close-cycle/",
        CloseBillingCycleView.as_view(),
        name="subscription-close-cycle",
    ),
    path("credits/", CreditGrantListCreateView.as_view(), name="credit-grants"),
    path("invoices/", InvoiceListView.as_view(), name="invoice-list"),
    path("invoices/<uuid:pk>/", InvoiceDetailView.as_view(), name="invoice-detail"),
    path("invoices/<uuid:pk>/charge/", InvoiceChargeView.as_view(), name="invoice-charge"),
    path(
        "invoices/<uuid:pk>/credit-note/",
        InvoiceCreditNoteView.as_view(),
        name="invoice-credit-note",
    ),
]
