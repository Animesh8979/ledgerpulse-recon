# LedgerPulse

**[Open the settlement desk](https://animesh-shukla.dampchicory512.chatgpt.site/ledgerpulse/)** · [Standalone demo](demo.html) · [Portfolio](https://animesh-shukla.dampchicory512.chatgpt.site/)

### Resume a review without storing a bank statement

Record a decision against a flagged order. Save up to 300 reviews, then reopen the same batch on another device. The restore step compares each order fingerprint and keeps existing decisions. Raw CSVs and control totals stay out of the account record. Only order IDs, review text, outcomes and fingerprints are saved. Avoid sensitive details in notes.

Open [Saved work](https://animesh-shukla.dampchicory512.chatgpt.site/ledgerpulse/#saved) on the hosted demo. Sign in with ChatGPT before starting. The public demo stays available to guests. Each signed-in visitor has one optional copy for this project. A stale edit from another tab cannot overwrite a newer save. You can download or delete your copy.

The hosted application uses a [project-specific validator](workbench/checkpoint.mjs) and stores account-scoped data in D1. The local workbench runs without access to hosted identities or user records. To check a downloaded file offline, run the following commands from this repository. They check consistency, not authorship.

```sh
node --test tests/checkpoint.test.mjs
node workbench/check-save.mjs ledgerpulse-save.json
```

### What if an order is missing from every file?

Delete the same transaction from all three exports. A row-by-row comparison can still balance. The [settlement desk](https://animesh-shukla.dampchicory512.chatgpt.site/ledgerpulse/#checks) lets you enter independent statement figures for each row count and gross amount, plus the expected and charged fees. Monetary comparisons use integer paise.

A difference stops the import and preserves the current queue. Missing control figures, unresolved investigations and escalations prevent a ready status. Download the control report separately from review notes. A ready status is a prompt for human sign-off. Equal totals alone cannot rule out offsetting omissions.

Run `node --test tests/controls.test.mjs` to check an omitted record, a one-paisa discrepancy and an unresolved review.

## Reconcile two published Treasury tables

[Inspect the latest 20 dates](https://animesh-shukla.dampchicory512.chatgpt.site/ledgerpulse/treasury.html) or [replay December 2026](https://animesh-shukla.dampchicory512.chatgpt.site/ledgerpulse/treasury.html?replay). Both use the US Treasury’s [Daily Treasury Statement](https://fiscaldata.treasury.gov/datasets/daily-treasury-statement/operating-cash-balance). The playback file contains public figures for 2–30 December. Merchant examples elsewhere in this repository use simulated records.

On 30 December, Table I shows opening cash of 913,945, deposits of 28,352 and withdrawals of 17,107, in millions of USD. The implied close is 925,190. The published close is 925,189. Table II agrees on both flows. Four rounded inputs can produce a residual of up to two units, so this difference alone gives no evidence of missing funds.

The [control logic](workbench/treasury.mjs) checks the closing equation, both Table II totals and the prior published close. It rejects a missing date on either side, duplicate fields and stale live data. A disagreement between tables needs review even if the closing equation ties. Both tables come from one publication, so the checks cannot authenticate an underlying transaction.

Run `node examples/verify-statement.mjs` with Node 22 or later to fetch both dated extracts and compare them to the committed rows. A revised source fails the comparison. Review changes before using the optional `--write` flag. Run `node --test tests/treasury.test.mjs` for offline tests.

## Seven credits, no order IDs

[Open the deposit check](https://animesh-shukla.dampchicory512.chatgpt.site/ledgerpulse/unlinked.html). In the simulated bank file, two orders have the same ₹485.10 net amount. A separate ₹171.50 credit appears twice. Either pattern makes a match by value unreliable.

| Outcome | Credits | Amount |
| --- | ---: | ---: |
| One candidate to verify | 2 | ₹343.00 |
| Held for investigation | 5 | ₹1,445.60 |
| Already linked | 1 | ₹343.00 |

The [matcher](workbench/unlinked.mjs) indexes outstanding balances, partial payments and conflicts in integer paise. A suggestion needs one unpaid order, one matching capture and one unassigned credit. Ambiguous rows stay in the export. A bank reference must still be verified before posting. This is a separate example from the Python benchmark below.

For a larger run, [review the 720-order simulation](https://animesh-shukla.dampchicory512.chatgpt.site/ledgerpulse/?batch=month). The shortest list covering 80% of outstanding shortfalls is recalculated as items are explained. Escalations stay open. A saved review contains order IDs, notes and transaction fingerprints. Keep it private. Reload the original statements before opening the review. Changed transactions never inherit the old note. Fingerprints check for changes, not authorship.

Run `node --test workbench/*.test.mjs` to exercise duplicate credits, the 20,000-row tie case and changes between review sessions.

## Which payouts need a second look?

[Audit USD payouts credited in INR](https://animesh-shukla.dampchicory512.chatgpt.site/ledgerpulse/fx.html). Compare the reference gross with the credited amount and the fee already deducted. The audit keeps shortfalls separate from surpluses, because a balanced total can hide two incorrect deposits. Each row records the rate date, the gap in rupees and basis points, and its review status. The example payments are simulated.

The [reference feed](workbench/forex.mjs) requests five weeks of ECB data through [Frankfurter](https://github.com/lineofflight/frankfurter). It rejects stale, duplicated or mismatched observations. The [matcher](workbench/settlement-fx.mjs) takes the most recent observation on or before settlement, up to four days earlier. Missing rates stay in the audit CSV and out of totals. No payment rows leave the browser. A flagged gap calls for checking the contract, conversion time and fees before attributing a loss.

Run `node workbench/server.mjs` and open [the local tool](http://127.0.0.1:8080/fx.html). Run `node --test tests/*.test.mjs` with Node 22 or newer. The tests use deterministic rate fixtures and require no network.

## When the bank total looks right

The bank deposited exactly **₹1,102.50** for order `SR-10026`. Why is it still flagged?

| Record | Gross | Fee | Net |
| --- | ---: | ---: | ---: |
| Store order O26 | ₹1,125.00 | ₹22.50 | ₹1,102.50 |
| Gateway capture G26 | ₹1,149.00 | ₹46.50 | ₹1,102.50 |
| Bank deposit P26 | | | ₹1,102.50 |

The gateway captured ₹24 more than the store recorded and charged an extra ₹24 in fees. Both differences cancel in the deposit. Check the customer invoice and gateway fee statement before closing the order. In the simulated daily batch, select **Flagged despite zero cash gap** to inspect this case, add a note and export the evidence.

The desk breaks each order’s gap into three signed amounts. Positive values reduce cash received.

| Component | Calculation |
| --- | --- |
| Capture value | Store gross minus captured gross |
| Gateway fees | Actual fee minus contracted fee |
| Bank payout | Gateway net minus the sum of all deposit legs |

If there is no deposit, or either the order or the capture is missing or repeated, the full recorded gap stays **unresolved**. Its component fields are blank. A missing row may mean an incomplete extract. The component counts can overlap, so only signed amounts should be added. Each order contributes once to the batch shortfall or excess.

## Reconcile three local statements

Use Node.js 20 or later. Run the demo first, then replace `./statements` with a folder containing the three CSV files below. No network or database connection is required.

```sh
node workbench/settlement.mjs --demo
node workbench/settlement.mjs ./statements
node workbench/settlement.mjs ./statements --csv > review.csv
node --test tests/settlement.test.mjs
```

| File | Header |
| --- | --- |
| orders.csv | `order_id,reference,amount_inr,fee_inr` |
| gateway.csv | `order_id,reference,amount_inr,fee_inr` |
| bank.csv | `order_id,reference,amount_inr` |

Each source must contain at least one record and a unique reference per row. Use positive INR amounts with up to two decimal places and nonnegative fees no larger than the transaction. The importer accepts plain or double-quoted fields, up to 20,000 rows and 2 MiB per file. Use the desk’s template downloads for working examples.

The JSON report uses integer **paise**. The daily simulation reports 48 order IDs, 12 flagged, ₹2,795.95 short, ₹2,401.00 excess and ₹394.95 net gap. The CSV lists every order in INR, including split references and component amounts. Invalid statements yield an error on stderr, a nonzero exit code and no partial report. The command never changes the source files.

## Reconcile a confirmed transaction sample

The [public ledger check](examples/chain.mjs) reads the latest Bitcoin block reported by mempool.space, with Blockstream as a fallback. It checks up to 24 transfers following the block reward. For each transfer it compares input value with outputs plus the reported miner fee in integer satoshis. Missing previous outputs, repeated IDs or inconsistent block references invalidate the sample.

Run with Node.js 20 or later from the repository root.

```sh
node examples/chain.mjs
```

Each JSON row includes its transaction ID and the unexplained difference. This is an arithmetic check within a public API response. Use the merchant workflow below for independent order, gateway and bank records.

## Run the interactive case study

An analyst at the fictional merchant Spice Route needs to trace missing deposits. Select a daily or monthly batch, inspect the order, capture and bank references, and export review decisions. The server generates linked examples. The same rules run locally for the three CSV templates. The standalone tool keeps imports and notes in memory until export or reload. On the hosted desk, you can also save a copy of your reviews. Only positive INR transactions with order IDs are supported in this view. The separate Python pipeline covers unlinked payouts and refunds.

From the repository root with Node.js 20 or later, run

```sh
node workbench/server.mjs
```

Open [localhost:8080](http://127.0.0.1:8080). The UI and API share the same origin.

## Project notes

In the benchmark view, select a category to inspect its share of flagged records. The seven categories come from [the benchmark output](benchmarks/results.json). The test found all 2,634 labeled exceptions. The original simulation was off by ₹0.16 across 14 short payouts. One INR export discarded the last decimal place. The generator now preserves every paisa, and [regression tests](tests/test_amount_parity.py) compare individual exception amounts, including duplicates, across two independent seeds. The main benchmark reconciles ₹15,92,482.05 exactly.

LedgerPulse checks whether the money a store expected to receive reached its bank account. It compares orders, gateway events and deposits using SQL and Python. Amounts are stored in paise and timestamps are converted to UTC so a payment crossing midnight can still match.

## What happens when an order reference is missing?

Consider a ₹900 deposit that could pay for one ₹900 order or two orders of ₹400 and ₹500. Both totals balance. Choosing either would hide a possible reconciliation error. The [matcher](ledgerpulse/blind_matcher.py) leaves such cases for review.

In a simulated test with 400 unreferenced payouts, **334 matched uniquely and 66 required review**. A separate 90-day test with order references covered 12,000 simulated orders, including 246 split settlements. All monetary figures below are simulated.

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

Generated by [`benchmarks/run_benchmark.py`](benchmarks/run_benchmark.py) over deterministic 90-day messy multi-feed data (`seed=42`, mixed currency strings `Rs. 1,499.00` / `₹2,450.50`, mixed IST `+05:30` / UTC `Z` timestamps):

![LedgerPulse Benchmark](docs/assets/ledgerpulse_benchmark.png)

| Metric | Measured Value |
|---|---:|
| Distinct Orders Audited (`oms_orders` UNION `gateway_events`) | **12,000** (`11,952` OMS rows + `48` missing-OMS ghost captures) |
| Gateway Webhook Events / Bank Settlement Rows | **12,070** / **12,232** |
| Split Settlements Auto-Resolved | **246** (`128` batch-tagged cross-midnight fuzzy splits) |
| Linked Recon Precision / Recall / F1 (`2,634` Exceptions) | **1.0000 / 1.0000 / 1.0000** (`0` FP, `0` FN) |
| Blind Subset-Sum (Zero `ORD-*` Ref, `400` Payouts) Precision / Recall | **1.0000 / 0.8350** (`334` matched, **`66` `AMBIGUOUS_SUBSET_COLLISION`s** quarantined) |
| Simulated discrepancies by value | **INR 1,592,482.05** |
| Silent `+85 bps` Card MDR Hike Pinpointed | **Day 61** (ground truth: Day `61`) |
| T+5 Settlement SLA Stall Pinpointed | **Day 74** (ground truth: Day `74`) |
| Ingest + SQL CTE + Drift Runtime | **3.633s** (`4.263s` end-to-end) |

---

## Gateway Wire Adapters & Blind Reconciliation

- **Authentic Payment Wire Schemas (`ledgerpulse/adapters.py`):** Native normalizers for **Razorpay** (`entity_id`, `fee`, `tax`, `settlement_id`, `order_receipt`) and **Stripe Balance Transactions** (`id="txn_..."`, `source`, `fee`, `net`, `reporting_category`) parsing CSV/JSONL into exact integer minor units (`paise`/`cents`).
- **Fail-Closed Blind Subset-Sum Solver (`ledgerpulse/blind_matcher.py`):** When bank payout descriptors omit order references (`ORD-*`), bounded-window exact subset-sum (`k=1..3`) reconciles unique matches while refusing ambiguous same-paise collisions (`AMBIGUOUS_SUBSET_COLLISION`, `83.50%` recall / `100.0%` precision across 400 payouts with synthetic same-amount duplicates).

---

## Security checks and historical backtests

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

# 2. Run core + security/red-team tests
pytest -v

# 3. Run 90-day / 12,000-order precision/recall benchmark
python benchmarks/run_benchmark.py

# 4. Run CLI pipeline directly
python -m ledgerpulse.cli generate --out-dir data_runtime/demo --orders 12000
python -m ledgerpulse.cli reconcile --data-dir data_runtime/demo --db data_runtime/demo/ledgerpulse.db

# 5. Launch FastAPI service and Streamlit cockpit
uvicorn api.app:app --reload
streamlit run dashboard/app.py
```
