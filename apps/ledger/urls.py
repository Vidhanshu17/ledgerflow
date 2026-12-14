from django.urls import path

from .views import JournalEntryListView, LedgerAccountBalanceListView, LedgerVerifyView

urlpatterns = [
    path("accounts/", LedgerAccountBalanceListView.as_view(), name="ledger-accounts"),
    path("entries/", JournalEntryListView.as_view(), name="ledger-entries"),
    path("verify/", LedgerVerifyView.as_view(), name="ledger-verify"),
]
