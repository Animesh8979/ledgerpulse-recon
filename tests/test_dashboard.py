from contextlib import closing
import csv
from io import StringIO
from pathlib import Path
import sqlite3

import streamlit as st
from streamlit.testing.v1 import AppTest

from ledgerpulse.ingest import ingest_feeds


APP = Path(__file__).resolve().parents[1] / "dashboard" / "app.py"


def test_configured_warehouse_triage_and_export(tmp_path, monkeypatch):
    source = tmp_path / "warehouse.db"
    reference = "  =demo"
    ingest_feeds(source, oms_records=[], gateway_records=[{
        "event_id": "EV-1", "gateway_txn_id": "TXN-1", "order_id": reference,
        "event_type": "capture", "status": "captured", "payment_method": "upi",
        "gross_amount": 50, "fee_amount": 0, "tax_amount": 0, "net_amount": 50,
        "event_ts": "2026-01-01T10:00:00Z",
    }], bank_records=[])
    monkeypatch.setenv("LEDGERPULSE_DB_PATH", str(source))
    downloads = []
    monkeypatch.setattr(st, "download_button", lambda label, data, **kw: downloads.append(data))
    app = AppTest.from_file(str(APP), default_timeout=30).run()
    assert not app.exception
    rows = list(csv.DictReader(StringIO(downloads[-1].decode())))
    assert len(rows) == 1 and rows[0]["order_id"].startswith("'")
    assert rows[0]["gateway_txn_id"] == "TXN-1"
    app.text_input[0].set_value("absent").run()
    assert any("No matches" in info.value for info in app.info)
    with closing(sqlite3.connect(source)) as conn:
        assert not conn.execute("SELECT name FROM sqlite_master WHERE name='mart_daily_recon_health'").fetchall()


def test_missing_configured_warehouse_stays_missing(tmp_path, monkeypatch):
    source = tmp_path / "missing.db"
    monkeypatch.setenv("LEDGERPULSE_DB_PATH", str(source))
    app = AppTest.from_file(str(APP), default_timeout=30).run()
    assert not app.exception and app.error
    assert not source.exists()
