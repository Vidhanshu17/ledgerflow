# LedgerFlow â€” Usage-Based SaaS Billing & Double-Entry Ledger Engine

![CI](https://github.com/Vidhanshu17/ledgerflow/actions/workflows/ci.yml/badge.svg)
![Python](https://img.shields.io/badge/Python-3.13-blue)
![Django](https://img.shields.io/badge/Django-5.2_LTS-092E20)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-336791)

**Live Demo Console:** `https://ledgerflow-l7yv.onrender.com/console/` *(Free-tier cold start takes ~30s on first load)*
**Interactive OpenAPI Docs:** `https://ledgerflow-l7yv.onrender.com/api/docs/`

LedgerFlow is a multi-tenant SaaS metering, graduated pricing, and double-entry accounting engine built with **Django 5.2 LTS, Django REST Framework, PostgreSQL 16, Celery/Redis, HTMX, and Tailwind CSS**. Every financial eventâ€”prepaid credit grants, metered usage charges, invoice finalization, payment capture, and credit note reversalsâ€”is backed by ACID transactions, row-level locking, and an append-only ledger with zero mutable balance columns.

---

## Architecture Overview

```text
  API Client / Console Lab
           |  X-API-Key (SHA-256) + Idempotency-Key
           v
  +----------------------------------------------------------+
  |               Django 5.2 LTS + DRF API                   |
  |  apps.tenants  |  apps.metering  |  apps.billing         |
  |  apps.ledger   |  apps.console (HTMX + Alpine + Chart.js)|
  +--------+---------------------------------------+---------+
           | ACID / select_for_update()            | Async tasks
           v                                       v
  +-------------------------+             +------------------+
  |     PostgreSQL 16       |             |  Redis + Celery  |
  | - UniqueConstraints     |<------------| - Payment Retries|
  | - CheckConstraints      | SKIP LOCKED | - Cycle Closeout |
  | - Append-Only Ledger    |             | - Nightly Audit  |
  +-------------------------+             +------------------+
```

---

## Core Engineering Primitives

* **Immutable Double-Entry Ledger (`apps/ledger`):** `JournalEntry` and `LedgerLine` block instance `.save()`/`.delete()` and bulk QuerySet mutations. Account balances are derived live in a single PostgreSQL `Sum` aggregation queryâ€”never stored in a mutable `balance` column. Corrections post equal-and-opposite reversing entries.
* **Idempotent Usage Metering (`apps/metering`):** Enforces `UniqueConstraint(organization, idempotency_key)` with deterministic SHA-256 payload fingerprinting. Identical retries return `200 OK` (`X-Idempotent-Replay: true`) without inserting duplicate rows; reused keys with altered payloads fail with `409 Conflict`.
* **Graduated Pricing & Locked FIFO Credits (`apps/billing`):** Pure Decimal-precision tiered slab rater paired with `select_for_update()` row-locked credit consumption (earliest `expires_at` burned first) and PostgreSQL `CheckConstraint` preventing negative credit balances.
* **Automated Retries & Worker Concurrency:** Celery tasks process simulated gateway timeouts with exponential backoff (`2^attempt` seconds) and claim due subscriptions via `select_for_update(skip_locked=True)` so parallel workers never double-bill.
* **Interactive FinTech Console (`apps/console`):** Server-rendered Django templates with HTMX 2-second live polling for payment retries, Alpine.js expandable journal entries, Chart.js 14-day usage rollups, and a browser-based **25x parallel concurrency stress tester**.

---

## Verified Test Suite & Load Benchmarks

### Automated Verification (`pytest-django` + GitHub Actions CI)
* **18 / 18 tests passing** (`ruff check .`, `makemigrations --check --dry-run`, `pytest`)
* **50-thread parallel duplicate storm:** 50 concurrent threads sharing one `Idempotency-Key` produce exactly `1` inserted row and `49` replays.
* **10-thread concurrent FIFO credit burn:** 10 parallel threads competing for $5.00 each against a $20.00 grant burn exactly $20.00 with `$0.00` remaining and `$0.00` ledger drift.
* **Constant-query N+1 guards:** `GET /api/v1/billing/invoices/` executes the exact same SQL query count for 2 invoices and 8 invoices via `select_related` + `prefetch_related` and cursor pagination.

### Local Load Test (Locust â€” 20 concurrent users, 30s sustained)

| Endpoint | Requests | Failures | Median | p95 | Throughput |
|---|---:|---:|---:|---:|---:|
| `POST /api/v1/usage-events/ [unique]` | 1,785 | 0.00% | 98 ms | 170 ms | 60.26 req/s |
| `POST /api/v1/usage-events/ [idempotent_replay]` | 489 | 0.00% | 71 ms | 120 ms | 16.51 req/s |
| `GET /api/v1/billing/subscriptions/active/` | 256 | 0.00% | 120 ms | 200 ms | 8.64 req/s |
| **Aggregated** | **2,530** | **0.00%** | **93 ms** | **170 ms** | **85.41 req/s** |

Post-load reconciliation (`python manage.py verify_ledger`): **`Drift: 0c` (100% balanced)**.

---

## Key Architectural Trade-Offs

1. **Derived SQL balances vs. cached balance column:** Computing balances via indexed `Sum(amount_cents)` eliminates balance drift bugs entirely at SaaS-scale volumes; for ultra-high-frequency ledgers, periodic balance snapshots can be layered without changing the append-only schema.
2. **Pessimistic locking (`select_for_update`) vs. optimistic versioning:** Credit consumption and cycle closeouts hold short-lived row locks inside narrow transactions to guarantee zero double-spend under burst contention without retry storms.
3. **HTMX + Tailwind over an SPA:** Keeps business logic and formatting unified inside Django services and templates while still delivering live 2-second Celery retry polling and interactive concurrency testing.

---

## Local Quickstart (Docker)

```bash
git clone https://github.com/Vidhanshu17/ledgerflow.git
cd ledgerflow
cp .env.example .env
docker compose up --build -d
docker compose exec web python manage.py migrate
docker compose exec web python manage.py seed_demo
```

* **Console:** `http://localhost:8000/console/`
* **Swagger API Docs:** `http://localhost:8000/api/docs/`
* **Finance Ops Admin:** `http://localhost:8000/admin/`
* **Run Tests:** `docker compose exec web pytest`
* **Verify Ledger:** `docker compose exec web python manage.py verify_ledger`