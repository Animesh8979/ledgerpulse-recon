"""Comprehensive 18-test verification suite for LedgerPulse 3-way reconciliation engine."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

from fastapi.testclient import TestClient

from api.app import app
from benchmarks.run_benchmark import run_full_benchmark
from ledgerpulse.anomaly import detect_drift_alerts, detect_page_cusum_shift, modified_z_scores
from ledgerpulse.data_gen import generate_synthetic_feeds
from ledgerpulse.ingest import ingest_feeds, parse_amount_to_paise, parse_timestamp_utc
from ledgerpulse.matcher import run_reconciliation


def test_01_dirty_currency_parsing_integer_paise():
    assert parse_amount_to_paise("₹1,499.00") == 149900
    assert parse_amount_to_paise("Rs. 2,450.50") == 245050
    assert parse_amount_to_paise("INR 399.9") == 39990
    assert parse_amount_to_paise(1299.95) == 129995
    assert parse_amount_to_paise("") == 0


def test_02_ieee754_float_addition_immune_in_paise():
    # Classical 0.1 + 0.2 float bug yields 30.000000000000004 in naive float sums
    total = parse_amount_to_paise("0.10") + parse_amount_to_paise("0.20")
    assert total == 30
    assert isinstance(total, int)


def test_03_ist_and_utc_cross_midnight_normalization():
    iso_a, ep_a, d_a = parse_timestamp_utc("2026-09-16T00:45:00+05:30")
    iso_b, ep_b, d_b = parse_timestamp_utc("2026-09-15T19:15:00Z")
    iso_c, ep_c, d_c = parse_timestamp_utc("16/09/2026 00:45:00 IST")
    assert iso_a == iso_b == iso_c == "2026-09-15T19:15:00Z"
    assert ep_a == ep_b == ep_c
    assert d_a == d_b == d_c == "2026-09-15"


def test_04_quarantines_malformed_rows_across_all_three_feeds(tmp_path: Path):
    db_path = tmp_path / "quarantine.db"
    stats = ingest_feeds(
        db_path,
        oms_records=[
            {"order_id": "ORD-1", "customer_id": "C1", "oms_status": "paid", "payment_method": "upi", "gross_amount": "Rs. 500.00", "order_ts": "2026-09-01T10:00:00Z"},
            {"order_id": "ORD-BAD", "customer_id": "C2", "oms_status": "paid", "payment_method": "upi", "gross_amount": "BAD", "order_ts": "BAD_TS"},
        ],
        gateway_records=[
            {"event_id": "EBAD", "gateway_txn_id": "GWBAD", "order_id": "ORD-1", "event_type": "capture", "status": "captured", "payment_method": "upi", "gross_amount": "X", "net_amount": "X", "event_ts": "BAD_TS"},
        ],
        bank_records=[
            {"settlement_id": "SBAD", "utr": "UBAD", "order_id": "ORD-1", "settled_amount": "100", "settled_ts": "BAD_TS"},
        ],
    )
    assert stats["oms_ingested"] == 1
    assert stats["quarantined"] == 3


def test_05_ghost_capture_detection_missing_oms_and_cancelled_oms(tmp_path: Path):
    db_path = tmp_path / "ghost.db"
    ingest_feeds(
        db_path,
        oms_records=[
            {"order_id": "ORD-CANC", "customer_id": "C2", "oms_status": "cancelled", "payment_method": "upi", "gross_amount": 800, "order_ts": "2026-09-01T10:00:00Z"},
        ],
        gateway_records=[
            {"event_id": "E1", "gateway_txn_id": "GW1", "order_id": "ORD-MISS", "event_type": "capture", "status": "captured", "payment_method": "upi", "gross_amount": 1200, "fee_amount": 6, "tax_amount": 1.08, "net_amount": 1192.92, "event_ts": "2026-09-01T10:00:00Z"},
            {"event_id": "E2", "gateway_txn_id": "GW2", "order_id": "ORD-CANC", "event_type": "capture", "status": "captured", "payment_method": "upi", "gross_amount": 800, "fee_amount": 4, "tax_amount": 0.72, "net_amount": 795.28, "event_ts": "2026-09-01T10:00:00Z"},
        ],
        bank_records=[],
    )
    recon = run_reconciliation(db_path)
    cats = [(e["category"], e["order_id"], e["exposure_inr"]) for e in recon["exceptions"]]
    assert ("GHOST_CAPTURE", "ORD-MISS", 1200.0) in cats
    assert ("GHOST_CAPTURE", "ORD-CANC", 800.0) in cats


def test_06_duplicate_capture_row_number_window_detection(tmp_path: Path):
    db_path = tmp_path / "dup.db"
    ingest_feeds(
        db_path,
        oms_records=[{"order_id": "ORD-1", "customer_id": "C1", "oms_status": "paid", "payment_method": "upi", "gross_amount": 1000, "order_ts": "2026-09-01T10:00:00Z"}],
        gateway_records=[
            {"event_id": "E1", "gateway_txn_id": "GW-A", "order_id": "ORD-1", "event_type": "capture", "status": "captured", "payment_method": "upi", "gross_amount": 1000, "fee_amount": 5, "tax_amount": 0.9, "net_amount": 994.1, "event_ts": "2026-09-01T10:00:05Z"},
            {"event_id": "E2", "gateway_txn_id": "GW-B", "order_id": "ORD-1", "event_type": "capture", "status": "captured", "payment_method": "upi", "gross_amount": 1000, "fee_amount": 5, "tax_amount": 0.9, "net_amount": 994.1, "event_ts": "2026-09-01T10:00:40Z"},
        ],
        bank_records=[
            {"settlement_id": "S1", "utr": "U1", "gateway_txn_id": "GW-A", "order_id": "ORD-1", "settled_amount": 994.1, "settled_ts": "2026-09-02T10:00:00Z"},
            {"settlement_id": "S2", "utr": "U2", "gateway_txn_id": "GW-B", "order_id": "ORD-1", "settled_amount": 994.1, "settled_ts": "2026-09-02T10:00:00Z"},
        ],
    )
    recon = run_reconciliation(db_path)
    dups = [e for e in recon["exceptions"] if e["category"] == "DUPLICATE_CAPTURE"]
    assert len(dups) == 1
    assert dups[0]["gateway_txn_id"] == "GW-B"
    assert dups[0]["exposure_inr"] == 1000.0


def test_07_sql_cte_multi_leg_split_settlement_no_false_positive(tmp_path: Path):
    db_path = tmp_path / "split_sql.db"
    ingest_feeds(
        db_path,
        oms_records=[{"order_id": "ORD-1", "customer_id": "C1", "oms_status": "paid", "payment_method": "card_domestic", "gross_amount": 5000, "order_ts": "2026-09-01T10:00:00Z"}],
        gateway_records=[{"event_id": "E1", "gateway_txn_id": "GW-1", "order_id": "ORD-1", "event_type": "capture", "status": "captured", "payment_method": "card_domestic", "gross_amount": 5000, "fee_amount": 100, "tax_amount": 18, "net_amount": 4882, "event_ts": "2026-09-01T10:00:05Z"}],
        bank_records=[
            {"settlement_id": "S1", "utr": "U1", "gateway_txn_id": "GW-1", "order_id": "ORD-1", "settled_amount": 3000, "payout_leg_note": "LEG_1", "settled_ts": "2026-09-02T10:00:00Z"},
            {"settlement_id": "S2", "utr": "U2", "gateway_txn_id": "GW-1", "order_id": "ORD-1", "settled_amount": 1882, "payout_leg_note": "LEG_2", "settled_ts": "2026-09-02T14:00:00Z"},
        ],
    )
    recon = run_reconciliation(db_path)
    assert recon["exceptions_total"] == 0
    assert recon["counts"]["split_resolved"] == 1


def test_08_fuzzy_batch_split_settlement_omitting_txn_id_and_order_id(tmp_path: Path):
    db_path = tmp_path / "split_fuzzy.db"
    ingest_feeds(
        db_path,
        oms_records=[{"order_id": "ORD-4040", "customer_id": "C4", "oms_status": "paid", "payment_method": "card_domestic", "gross_amount": 2000, "order_ts": "2026-09-10T20:00:00Z"}],
        gateway_records=[{"event_id": "E4", "gateway_txn_id": "GW-4", "order_id": "ORD-4040", "event_type": "capture", "status": "captured", "payment_method": "card_domestic", "gross_amount": 2000, "fee_amount": 40, "tax_amount": 7.2, "net_amount": 1952.8, "event_ts": "2026-09-10T20:00:10Z"}],
        bank_records=[
            {"settlement_id": "S4A", "utr": "U4A", "gateway_txn_id": "", "order_id": "BATCH-4A", "settled_amount": 1171.68, "payout_leg_note": "SPLIT REF:ORD-4040", "settled_ts": "2026-09-12T03:00:00+05:30"},
            {"settlement_id": "S4B", "utr": "U4B", "gateway_txn_id": "", "order_id": "BATCH-4B", "settled_amount": 781.12, "payout_leg_note": "SPLIT REF:ORD-4040", "settled_ts": "2026-09-12T07:00:00+05:30"},
        ],
    )
    recon = run_reconciliation(db_path)
    assert recon["fuzzy_resolved"] == 1
    assert recon["exceptions_total"] == 0


def test_09_silent_mdr_fee_slippage_caught_despite_exact_payout_match(tmp_path: Path):
    db_path = tmp_path / "mdr.db"
    ingest_feeds(
        db_path,
        oms_records=[{"order_id": "ORD-5", "customer_id": "C5", "oms_status": "paid", "payment_method": "card_domestic", "gross_amount": 2000, "order_ts": "2026-09-01T10:00:00Z"}],
        gateway_records=[{"event_id": "E5", "gateway_txn_id": "GW-5", "order_id": "ORD-5", "event_type": "capture", "status": "captured", "payment_method": "card_domestic", "gross_amount": 2000, "fee_amount": 57, "tax_amount": 10.26, "net_amount": 1932.74, "event_ts": "2026-09-01T10:00:00Z"}],
        bank_records=[{"settlement_id": "S5", "utr": "U5", "gateway_txn_id": "GW-5", "order_id": "ORD-5", "settled_amount": 1932.74, "settled_ts": "2026-09-02T10:00:00Z"}],
    )
    recon = run_reconciliation(db_path)
    assert recon["exceptions_total"] == 1
    assert recon["exceptions"][0]["category"] == "FEE_SLIPPAGE"
    assert recon["exceptions"][0]["exposure_inr"] == 17.0


def test_10_unsettled_capture_and_amount_mismatch_detection(tmp_path: Path):
    db_path = tmp_path / "payout_gaps.db"
    ingest_feeds(
        db_path,
        oms_records=[
            {"order_id": "ORD-U", "customer_id": "C1", "oms_status": "paid", "payment_method": "upi", "gross_amount": 1000, "order_ts": "2026-09-01T10:00:00Z"},
            {"order_id": "ORD-M", "customer_id": "C2", "oms_status": "paid", "payment_method": "upi", "gross_amount": 1000, "order_ts": "2026-09-01T10:00:00Z"},
        ],
        gateway_records=[
            {"event_id": "EU", "gateway_txn_id": "GW-U", "order_id": "ORD-U", "event_type": "capture", "status": "captured", "payment_method": "upi", "gross_amount": 1000, "fee_amount": 5, "tax_amount": 0.9, "net_amount": 994.1, "event_ts": "2026-09-01T10:00:00Z"},
            {"event_id": "EM", "gateway_txn_id": "GW-M", "order_id": "ORD-M", "event_type": "capture", "status": "captured", "payment_method": "upi", "gross_amount": 1000, "fee_amount": 5, "tax_amount": 0.9, "net_amount": 994.1, "event_ts": "2026-09-01T10:00:00Z"},
        ],
        bank_records=[
            {"settlement_id": "SM", "utr": "UM", "gateway_txn_id": "GW-M", "order_id": "ORD-M", "settled_amount": 744.1, "settled_ts": "2026-09-02T10:00:00Z"},
        ],
    )
    recon = run_reconciliation(db_path)
    by_o = {e["order_id"]: e for e in recon["exceptions"]}
    assert by_o["ORD-U"]["category"] == "UNSETTLED_CAPTURE"
    assert by_o["ORD-M"]["category"] == "AMOUNT_MISMATCH"
    assert by_o["ORD-M"]["exposure_inr"] == 250.0


def test_11_orphan_refund_detection(tmp_path: Path):
    db_path = tmp_path / "refund.db"
    ingest_feeds(
        db_path,
        oms_records=[{"order_id": "ORD-R", "customer_id": "C1", "oms_status": "refunded", "payment_method": "upi", "gross_amount": 1200, "refund_amount": 1200, "order_ts": "2026-09-01T10:00:00Z"}],
        gateway_records=[{"event_id": "ER", "gateway_txn_id": "GW-R", "order_id": "ORD-R", "event_type": "capture", "status": "captured", "payment_method": "upi", "gross_amount": 1200, "fee_amount": 6, "tax_amount": 1.08, "net_amount": 1192.92, "event_ts": "2026-09-01T10:00:00Z"}],
        bank_records=[{"settlement_id": "SR", "utr": "UR", "gateway_txn_id": "GW-R", "order_id": "ORD-R", "settled_amount": 1192.92, "settled_ts": "2026-09-02T10:00:00Z"}],
    )
    recon = run_reconciliation(db_path)
    assert recon["exceptions_total"] == 1
    assert recon["exceptions"][0]["category"] == "ORPHAN_REFUND"
    assert recon["exceptions"][0]["exposure_inr"] == 1200.0


def test_12_sla_breach_t2_flagged_after_48_hours(tmp_path: Path):
    db_path = tmp_path / "sla.db"
    ingest_feeds(
        db_path,
        oms_records=[{"order_id": "ORD-SLA", "customer_id": "C1", "oms_status": "paid", "payment_method": "upi", "gross_amount": 1000, "order_ts": "2026-09-01T10:00:00Z"}],
        gateway_records=[{"event_id": "ES", "gateway_txn_id": "GW-SLA", "order_id": "ORD-SLA", "event_type": "capture", "status": "captured", "payment_method": "upi", "gross_amount": 1000, "fee_amount": 5, "tax_amount": 0.9, "net_amount": 994.1, "event_ts": "2026-09-01T10:00:00Z"}],
        bank_records=[{"settlement_id": "SS", "utr": "US", "gateway_txn_id": "GW-SLA", "order_id": "ORD-SLA", "settled_amount": 994.1, "settled_ts": "2026-09-04T15:00:00Z"}],
    )
    recon = run_reconciliation(db_path)
    assert recon["exceptions_total"] == 1
    assert recon["exceptions"][0]["category"] == "SLA_BREACH_T2"


def test_13_page_cusum_exact_changepoint_day():
    dates = [f"2026-07-{d:02d}" for d in range(1, 31)] + [f"2026-08-{d:02d}" for d in range(1, 31)]
    series = [200.0 + (0.2 if i % 2 else -0.2) for i in range(40)] + [285.0 for _ in range(20)]
    shift = detect_page_cusum_shift(dates, series, baseline_window=20)
    assert shift is not None
    assert shift["changepoint_day_index"] == 41


def test_14_mad_modified_z_score_flags_spike_without_mean_distortion():
    normal = [24.0 + (i % 3) * 0.8 for i in range(50)] + [120.0]
    z = modified_z_scores(normal)
    assert z[-1] > 20.0
    assert abs(z[0]) < 2.0


def test_15_mart_views_populate_daily_and_method_aggregates(tmp_path: Path):
    db_path = tmp_path / "marts.db"
    gen = generate_synthetic_feeds(tmp_path / "feeds", num_orders=400, days=30, seed=11)
    ingest_feeds(db_path, oms_csv_path=gen["oms_csv"], gateway_jsonl_path=gen["gateway_jsonl"], bank_csv_path=gen["bank_csv"])
    run_reconciliation(db_path)
    conn = sqlite3.connect(str(db_path))
    daily_rows = conn.execute("SELECT COUNT(*) FROM mart_daily_recon_health").fetchone()[0]
    method_rows = conn.execute("SELECT COUNT(*) FROM mart_leakage_by_method").fetchone()[0]
    conn.close()
    assert daily_rows >= 25
    assert method_rows == 3


def test_16_fastapi_health_summary_exceptions_and_upload(monkeypatch, tmp_path: Path):
    db_path = tmp_path / "api.db"
    gen = generate_synthetic_feeds(tmp_path / "feeds", num_orders=600, days=30, seed=7)
    ingest_feeds(db_path, oms_csv_path=gen["oms_csv"], gateway_jsonl_path=gen["gateway_jsonl"], bank_csv_path=gen["bank_csv"])
    run_reconciliation(db_path)
    monkeypatch.setenv("LEDGERPULSE_DB_PATH", str(db_path))

    client = TestClient(app)
    r_health = client.get("/health")
    assert r_health.status_code == 200
    assert r_health.json()["warehouse_exists"] is True

    r_sum = client.get("/api/v1/summary")
    assert r_sum.status_code == 200
    assert r_sum.json()["counts"]["gw_events"] >= 600

    r_exc = client.get("/api/v1/exceptions?limit=5")
    assert r_exc.status_code == 200
    assert len(r_exc.json()["items"]) <= 5

    r_up = client.post(
        "/api/v1/reconcile/upload",
        json={
            "oms_orders": [],
            "gateway_events": [
                {
                    "event_id": "E9",
                    "gateway_txn_id": "GW-9",
                    "order_id": "ORD-9999",
                    "event_type": "capture",
                    "status": "captured",
                    "payment_method": "upi",
                    "gross_amount": "Rs. 750.00",
                    "fee_amount": 3.75,
                    "tax_amount": 0.68,
                    "net_amount": 745.57,
                    "event_ts": "2026-09-20T12:00:00Z",
                }
            ],
            "bank_settlements": [],
        },
    )
    assert r_up.status_code == 200
    assert r_up.json()["by_category"]["GHOST_CAPTURE"]["count"] == 1


def test_17_cli_generate_and_reconcile_end_to_end(tmp_path: Path):
    root = Path(__file__).resolve().parents[1]
    demo_dir = tmp_path / "cli_demo"
    db_path = demo_dir / "cli.db"
    cli_py = str(root / "ledgerpulse" / "cli.py")
    subprocess.run([sys.executable, cli_py, "generate", "--out-dir", str(demo_dir), "--orders", "200"], cwd=str(root), check=True)
    subprocess.run([sys.executable, cli_py, "reconcile", "--data-dir", str(demo_dir), "--db", str(db_path)], cwd=str(root), check=True)
    assert (demo_dir / "exceptions_queue.csv").exists()
    assert (demo_dir / "executive_incident_brief.md").exists()
    summary = json.loads((demo_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["exceptions_total"] >= 1


def test_18_benchmark_12000_orders_precision_recall_and_changepoints(tmp_path: Path):
    res = run_full_benchmark(tmp_path / "bench")
    assert res["orders_processed"] >= 11900
    assert res["distinct_orders_audited"] == 12000
    assert res["precision"] >= 0.99
    assert res["recall"] >= 0.99
    assert res["mdr_hike_detected_day"] in (61, 62)
    assert res["sla_stall_detected_day"] in (74, 75)
    assert res["split_settlements_resolved"] >= 200
    assert res["fuzzy_cross_midnight_resolved"] >= 80
