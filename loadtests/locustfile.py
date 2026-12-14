import os
import random
import uuid
from datetime import UTC, datetime

from locust import HttpUser, between, task


class MeteringTenantUser(HttpUser):
    """
    Simulates real SaaS tenant traffic:
      - 70% unique metered usage events (201 Created)
      - 20% duplicate retry storms sharing an Idempotency-Key (200 Replay)
      - 10% live billing preview reads (200 OK)
    """

    wait_time = between(0.05, 0.2)

    def on_start(self):
        self.api_key = os.environ.get("DEMO_API_KEY", "")
        if not self.api_key:
            raise RuntimeError("Set DEMO_API_KEY environment variable before running Locust.")
        self.shared_retry_key = f"locust_retry_{uuid.uuid4().hex[:10]}"
        self.shared_timestamp = datetime.now(UTC).isoformat()

    @task(7)
    def ingest_unique_event(self):
        idem_key = f"locust_evt_{uuid.uuid4().hex}"
        self.client.post(
            "/api/v1/usage-events/",
            headers={
                "X-API-Key": self.api_key,
                "Idempotency-Key": idem_key,
            },
            json={
                "metric_code": "api_request",
                "quantity": random.randint(1, 50),
                "occurred_at": datetime.now(UTC).isoformat(),
                "metadata": {"source": "locust_unique"},
            },
            name="POST /api/v1/usage-events/ [unique]",
        )

    @task(2)
    def ingest_duplicate_retry(self):
        self.client.post(
            "/api/v1/usage-events/",
            headers={
                "X-API-Key": self.api_key,
                "Idempotency-Key": self.shared_retry_key,
            },
            json={
                "metric_code": "api_request",
                "quantity": 25,
                "occurred_at": self.shared_timestamp,
                "metadata": {"source": "locust_retry"},
            },
            name="POST /api/v1/usage-events/ [idempotent_replay]",
        )

    @task(1)
    def read_live_preview(self):
        self.client.get(
            "/api/v1/billing/subscriptions/active/",
            headers={"X-API-Key": self.api_key},
            name="GET /api/v1/billing/subscriptions/active/",
        )
