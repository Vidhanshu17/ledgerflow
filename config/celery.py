import os

from celery import Celery
from celery.schedules import crontab

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.local")

app = Celery("ledgerflow")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()

app.conf.beat_schedule = {
    "close-due-subscriptions-hourly": {
        "task": "apps.billing.tasks.close_due_subscriptions",
        "schedule": crontab(minute=0),
    },
    "nightly-ledger-reconciliation": {
        "task": "apps.ledger.tasks.run_nightly_ledger_reconciliation",
        "schedule": crontab(hour=2, minute=0),
    },
}
