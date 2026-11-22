"""Security hardening & out-of-sample red-team backtest suite for LedgerPulse."""
from __future__ import annotations

import csv
import hashlib
import hmac
import json
from pathlib import Path
import sqlite3

from fastapi.testclient import TestClient

from api.app import app
from ledgerpulse.anomaly import detect_drift_alerts
from ledgerpulse.cli import write_outputs
from ledgerpulse.data_gen import generate_synthetic_feeds
from ledgerpulse.ingest import ingest_feeds
from ledgerpulse.matcher import run_reconciliation
from ledgerpulse.security import MAX_UPLOAD_ROWS, sanitize_csv_cell


def test_sec_01_sql_injection_payloads_isolated_in_sqlite_and_api(monkeypatch, tmp_path: Path):
    db_path = tmp_path / "sqli.db"
    inj_order = "ORD-1'; DROP TABLE stg_oms_orders; --"
    ingest_feeds(
        db_path,
        oms_records=[
            {
                "order_id": inj_order,
                "customer_id": "C'; DELETE FROM dim_contracted_mdr; --",
                "oms_status": "paid",
                "payment_method": "upi",
                "gross_amount": 500,
                "order_ts": "2026-09-01T10:00:00Z",
            }
        ],
        gateway_records=[
            {
                "event_id": "E1",
                "gateway_txn_id": "GW-1",
                "order_id": inj_order,
                "event_type": "capture",
                "status": "captured",
                "payment_method": "upi",
                "gross_amount": 500,
                "fee_amount": 2.5,
                "tax_amount": 0.45,
                "net_amount": 497.05,
                "event_ts": "2026-09-01T10:00:05Z",
            }
        ],
        bank_records=[],
    )
    recon = run_reconciliation(db_path)
    assert recon["exceptions_total"] == 1
    assert recon["exceptions"][0]["order_id"] == inj_order

    conn = sqlite3.connect(str(db_path))
    mdr_count = conn.execute("SELECT COUNT(*) FROM dim_contracted_mdr").fetchone()[0]
    conn.close()
    assert mdr_count == 4

    monkeypatch.setenv("LEDGERPULSE_DB_PATH", str(db_path))
    client = TestClient(app)
    r = client.get("/api/v1/exceptions?category=' OR 1=1--")
    assert r.status_code == 200
    assert r.json()["total_matching"] == 0


def test_sec_02_csv_formula_injection_neutralized_on_export(tmp_path: Path):
    assert sanitize_csv_cell("=CMD|' /C calc'!A0").startswith("'")
    assert sanitize_csv_cell("@SUM(A1:A2)").startswith("'")
    assert sanitize_csv_cell("+1+1").startswith("'")
    assert sanitize_csv_cell("-42.50") == "-42.50"

    out_dir = tmp_path / "csv_sec"
    recon = {
        "counts": {"oms_orders": 1, "split_resolved": 0},
        "fuzzy_resolved": 0,
        "exceptions_total": 1,
        "by_category": {"GHOST_CAPTURE": {"count": 1, "exposure_inr": 100.0}},
        "total_leakage_inr": 100.0,
        "exceptions": [
            {
                "category": "GHOST_CAPTURE",
                "order_id": "=CMD|' /C calc'!A0",
                "gateway_txn_id": "+HYPERLINK(\"http://evil\",\"click\")",
                "payment_method": "@SUM(1+1)",
                "event_date_utc": "2026-09-01",
                "exposure_paise": 10000,
                "exposure_inr": 100.0,
                "details": "-cmd|exploit",
            }
        ],
    }
    write_outputs(out_dir, recon, [])
    with (out_dir / "exceptions_queue.csv").open("r", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert rows[0]["order_id"] == "'=CMD|' /C calc'!A0"
    assert rows[0]["gateway_txn_id"].startswith("'+")
    assert rows[0]["payment_method"].startswith("'@")
    assert rows[0]["details"].startswith("'-")


def test_sec_03_negative_nan_inf_and_overflow_amounts_quarantined(tmp_path: Path):
    db_path = tmp_path / "bounds.db"
    stats = ingest_feeds(
        db_path,
        oms_records=[
            {"order_id": "ORD-NEG", "customer_id": "C1", "oms_status": "paid", "payment_method": "upi", "gross_amount": "-500", "order_ts": "2026-09-01T10:00:00Z"},
            {"order_id": "ORD-INF", "customer_id": "C2", "oms_status": "paid", "payment_method": "upi", "gross_amount": "inf", "order_ts": "2026-09-01T10:00:00Z"},
            {"order_id": "ORD-NAN", "customer_id": "C3", "oms_status": "paid", "payment_method": "upi", "gross_amount": "nan", "order_ts": "2026-09-01T10:00:00Z"},
            {"order_id": "ORD-OVF", "customer_id": "C4", "oms_status": "paid", "payment_method": "upi", "gross_amount": 999_999_999_999, "order_ts": "2026-09-01T10:00:00Z"},
            {"order_id": "ORD-OK", "customer_id": "C5", "oms_status": "paid", "payment_method": "upi", "gross_amount": 1000, "order_ts": "2026-09-01T10:00:00Z"},
        ],
    )
    assert stats["oms_ingested"] == 1
    assert stats["quarantined"] == 4


def test_sec_04_hmac_sha256_webhook_signature_verification(monkeypatch):
    secret = "whsec_test_ledgerpulse_2026"
    monkeypatch.setenv("LEDGERPULSE_WEBHOOK_SECRET", secret)
    body = b'{"event":"payment.captured","order_id":"ORD-100","amount":149900}'
    sig = "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()

    client = TestClient(app)
    r_ok = client.post("/api/v1/webhooks/verify", content=body, headers={"X-Webhook-Signature": sig})
    assert r_ok.status_code == 200
    assert r_ok.json()["verified"] is True

    r_bad = client.post("/api/v1/webhooks/verify", content=body + b" ", headers={"X-Webhook-Signature": sig})
    assert r_bad.status_code == 401

    r_forged = client.post("/api/v1/webhooks/verify", content=body, headers={"X-Webhook-Signature": "deadbeef" * 8})
    assert r_forged.status_code == 401


def test_sec_05_api_key_enforcement_and_dos_batch_size_cap(monkeypatch, tmp_path: Path):
    db_path = tmp_path / "auth.db"
    gen = generate_synthetic_feeds(tmp_path / "feeds", num_orders=120, days=30, seed=5)
    ingest_feeds(db_path, oms_csv_path=gen["oms_csv"], gateway_jsonl_path=gen["gateway_jsonl"], bank_csv_path=gen["bank_csv"])
    run_reconciliation(db_path)

    monkeypatch.setenv("LEDGERPULSE_DB_PATH", str(db_path))
    monkeypatch.setenv("LEDGERPULSE_API_KEY", "lp_secret_key_99")
    client = TestClient(app)

    assert client.get("/api/v1/summary").status_code == 401
    assert client.get("/api/v1/summary", headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.get("/api/v1/summary", headers={"X-API-Key": "lp_secret_key_99"}).status_code == 200

    oversized = [
        {"order_id": f"O-{i}", "customer_id": "C", "oms_status": "paid", "payment_method": "upi", "gross_amount": 100, "order_ts": "2026-09-01T10:00:00Z"}
        for i in range(MAX_UPLOAD_ROWS + 1)
    ]
    r_dos = client.post("/api/v1/reconcile/upload", headers={"X-API-Key": "lp_secret_key_99"}, json={"oms_orders": oversized})
    assert r_dos.status_code == 413


def test_redteam_06_multi_seed_out_of_sample_backtest_across_3_random_worlds(tmp_path: Path):
    for seed in (11, 29, 73):
        wdir = tmp_path / f"world_{seed}"
        db_path = wdir / "ledgerpulse.db"
        gen = generate_synthetic_feeds(wdir, num_orders=3000, days=90, seed=seed)
        ingest_feeds(db_path, oms_csv_path=gen["oms_csv"], gateway_jsonl_path=gen["gateway_jsonl"], bank_csv_path=gen["bank_csv"])
        recon = run_reconciliation(db_path)
        alerts = detect_drift_alerts(db_path)

        manifest = json.loads(Path(gen["manifest_json"]).read_text(encoding="utf-8"))
        truth_keys = {(e["category"], e["order_id"], e.get("gateway_txn_id", "")) for e in manifest["exceptions"]}
        det_keys = {(e["category"], e["order_id"], e.get("gateway_txn_id", "")) for e in recon["exceptions"]}

        tp = len(truth_keys & det_keys)
        precision = tp / len(det_keys)
        recall = tp / len(truth_keys)
        assert precision >= 0.99, f"seed={seed} precision={precision}"
        assert recall >= 0.99, f"seed={seed} recall={recall}"

        mdr_alert = next((a for a in alerts if a["metric_name"] == "effective_mdr_bps" and a["payment_method"] == "card_domestic"), None)
        sla_alert = next((a for a in alerts if a["metric_name"] == "avg_settlement_lag_hours"), None)
        assert mdr_alert is not None and mdr_alert["changepoint_day_index"] in (61, 62), (seed, mdr_alert)
        assert sla_alert is not None and sla_alert["changepoint_day_index"] in (74, 75), (seed, sla_alert)


def test_redteam_07_clean_baseline_zero_false_positive_drift_alerts(tmp_path: Path):
    wdir = tmp_path / "clean_baseline"
    db_path = wdir / "ledgerpulse.db"
    gen = generate_synthetic_feeds(wdir, num_orders=3000, days=90, seed=101, inject_mdr_hike=False, inject_sla_stall=False)
    ingest_feeds(db_path, oms_csv_path=gen["oms_csv"], gateway_jsonl_path=gen["gateway_jsonl"], bank_csv_path=gen["bank_csv"])
    run_reconciliation(db_path)
    alerts = detect_drift_alerts(db_path)
    assert alerts == []


def test_redteam_08_reconcile_idempotent_across_repeated_runs(tmp_path: Path):
    wdir = tmp_path / "idem"
    db_path = wdir / "ledgerpulse.db"
    gen = generate_synthetic_feeds(wdir, num_orders=600, days=30, seed=19)
    ingest_feeds(db_path, oms_csv_path=gen["oms_csv"], gateway_jsonl_path=gen["gateway_jsonl"], bank_csv_path=gen["bank_csv"])
    r1 = run_reconciliation(db_path)
    r2 = run_reconciliation(db_path)
    assert r1["exceptions_total"] == r2["exceptions_total"]
    assert r1["total_leakage_paise"] == r2["total_leakage_paise"]
    assert r1["fuzzy_resolved"] == r2["fuzzy_resolved"]
