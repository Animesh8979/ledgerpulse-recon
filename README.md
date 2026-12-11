# LedgerPulse: Three-Way Payment Gateway, OMS, and Bank Settlement Reconciliation Engine

This portfolio project traces simulated orders from capture to bank settlement. The dashboard shows which transactions need review, how much exposure they represent, and whether settlement delays or gateway fees changed over time.

**LedgerPulse** ingests messy CSV and JSONL operational feeds into an integer-paise **SQLite WAL** warehouse, reconciles every transaction via **ANSI SQL CTE and window-function views** paired with a **Python split-settlement matcher**, and runs **Page-CUSUM and MAD outlier detectors** to pinpoint exact changepoint dates.

---

## Architecture

```mermaid
flowchart LR
    A[OMS CSV + Gateway JSONL + Bank CSV] --> B[Ingest Parser & Bounds Validator<br/>Integer Paise + UTC Normalization + Quarantine]
    B --> C[(SQLite WAL Staging + Quarantine)]
    C --> D[ANSI SQL CTEs & Window Views<br/>ROW_NUMBER Duplicate & Split Rollup]
    D --> E[Python Fuzzy Split Solver<br/>Cross-Midnight & Batch Ref Sum]
    E --> F[Executive Marts & Formula-Safe CSV Queue]
    F --> G[Page-CUSUM & MAD Drift Detector]
    F --> H[FastAPI Audit & HMAC Webhook API]
    F --> I[Streamlit Operations Cockpit]
```

---

## Verified Benchmark Results (90-Day / 12,000-Order Audit)

Generated cleanly by [`benchmarks/run_benchmark.py`](benchmarks/run_benchmark.py) over deterministic 90-day messy multi-feed data (`seed=42`, mixed currency strings `Rs. 1,499.00` / `₹2,450.50`, mixed IST `+05:30` / UTC `Z` timestamps):

![LedgerPulse Benchmark](docs/assets/ledgerpulse_benchmark.png)

| Metric | Measured Value |
|---|---:|
| Distinct Orders Audited (`oms_orders` UNION `gateway_events`) | **12,000** (`11,952` OMS rows + `48` missing-OMS ghost captures) |
| Gateway Webhook Events / Bank Settlement Rows | **12,070** / **12,232** |
| Split Settlements Auto-Resolved | **246** (`128` batch-tagged cross-midnight fuzzy splits) |
| Linked Recon Precision / Recall / F1 (`2,634` Exceptions) | **1.0000 / 1.0000 / 1.0000** (`0` FP, `0` FN) |
| Blind Subset-Sum (Zero `ORD-*` Ref, `400` Payouts) Precision / Recall | **1.0000 / 0.8350** (`334` matched, **`66` `AMBIGUOUS_SUBSET_COLLISION`s** quarantined) |
| Quantified Revenue Leakage Caught | **INR 1,592,482.21** |
| Silent `+85 bps` Card MDR Hike Pinpointed | **Day 61** (ground truth: Day `61`) |
| T+5 Settlement SLA Stall Pinpointed | **Day 74** (ground truth: Day `74`) |
| Ingest + SQL CTE + Drift Runtime | **4.228s** (`5.385s` end-to-end) |

---

## Gateway Wire Adapters & Blind Reconciliation

- **Authentic Payment Wire Schemas (`ledgerpulse/adapters.py`):** Native normalizers for **Razorpay** (`entity_id`, `fee`, `tax`, `settlement_id`, `order_receipt`) and **Stripe Balance Transactions** (`id="txn_..."`, `source`, `fee`, `net`, `reporting_category`) parsing CSV/JSONL into exact integer minor units (`paise`/`cents`).
- **Fail-Closed Blind Subset-Sum Solver (`ledgerpulse/blind_matcher.py`):** When bank payout descriptors omit order references (`ORD-*`), bounded-window exact subset-sum (`k=1..3`) reconciles unique matches while refusing ambiguous same-paise collisions (`AMBIGUOUS_SUBSET_COLLISION`, `83.50%` recall / `100.0%` precision across 400 payouts with synthetic same-amount duplicates).

---

## Security Hardening & Red-Team Backtest (`30/30` Pytest Pass)

Audited under [`tests/test_security_redteam.py`](tests/test_security_redteam.py):

- **Parameterized SQL & API Isolation:** SQL injection strings inside `order_id`, `customer_id`, and FastAPI query filters execute safely without altering SQLite schemas or tables.
- **CSV / DDE Formula-Injection Sanitization:** Leading `=`, `+`, `-`, `@`, tab, and CR prefixes on non-numeric strings are escaped (`'`) in [`sanitize_csv_cell`](ledgerpulse/security.py) before writing `exceptions_queue.csv`.
- **Monetary Bounds Quarantine:** Negative, `NaN`, `Inf`, and overflow (`> 10^13` paise) rows isolate into `stg_quarantine` cleanly without corrupting warehouse totals.
- **Constant-Time Auth & HMAC Webhooks:** `X-API-Key` validation, `POST /api/v1/webhooks/verify` HMAC-SHA256 `hmac.compare_digest`, and `MAX_UPLOAD_ROWS = 5000` (`HTTP 413` DoS cap).
- **Out-of-Sample & Zero-False-Positive Backtests:**
  - **Multi-Seed 9,000-Order Sweep (`seeds=[11, 29, 73]`):** `>= 0.99` Precision and Recall plus exact Day `61` MDR hike and Day `74` SLA stall detection across every seed.
  - **Clean 90-Day Baseline Sweep:** Verified `0` spurious drift alerts (`0%` false-positive alarm rate).

---

## Failure Modes & Engineering Trade-Offs

1. **Integer Minor Units Over Floating-Point Money:** Storing currency as `REAL` floats creates binary rounding drift across 10,000+ aggregations (`0.1 + 0.2 != 0.3`), triggering false penny-level `AMOUNT_MISMATCH` alerts. LedgerPulse converts every currency string into integer paise before touching SQL.
2. **Two-Stage SQL Aggregation + Fuzzy Split Solving:** A naive single-row SQL `LEFT JOIN` between orders and bank payouts double-counts gross order values whenever a bank settles one order across two payout legs, or fails when batch settlements omit `gateway_txn_id` across IST (`+05:30`) / UTC midnight boundaries. Grouping payouts in SQL CTEs plus Python batch-reference subset matching eliminates split-settlement false positives.
3. **Why Page-CUSUM Beats Static Blended Thresholds:** When card fees silently jump `+85 bps` mid-quarter, bank payouts still match gateway `net_amount` line-for-line, and blended multi-method averages hide small shifts behind UPI volume fluctuations. Auditing contracted vs billed bps per payment method with Page-CUSUM pins the exact changepoint day.

---

## Quickstart

```bash
# 1. Install editable package and dev dependencies
pip install -e ".[dev]"

# 2. Run all 26 core + security/red-team tests
pytest -v

# 3. Run 90-day / 12,000-order precision/recall benchmark
python benchmarks/run_benchmark.py

# 4. Run CLI pipeline directly
python ledgerpulse/cli.py generate --out-dir data_runtime/demo --orders 12000
python ledgerpulse/cli.py reconcile --data-dir data_runtime/demo --db data_runtime/demo/ledgerpulse.db

# 5. Launch FastAPI service and Streamlit cockpit
uvicorn api.app:app --reload
python -m streamlit run dashboard/app.py
```

The dashboard opens an existing warehouse as a read-only snapshot. Set `LEDGERPULSE_DB_PATH` to select a database, then use **Refresh snapshot** after new data arrives. With no configuration or default database, the dashboard generates a temporary simulated feed. Search the exception queue by order or transaction ID and download the full filtered selection. The CLI and dashboard share the same CSV cell protections.
