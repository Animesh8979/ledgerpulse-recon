"""Build a triage report on a private snapshot of a warehouse or a simulated feed."""
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

import pandas as pd

from ledgerpulse.anomaly import detect_drift_alerts
from ledgerpulse.data_gen import generate_synthetic_feeds
from ledgerpulse.ingest import ingest_feeds
from ledgerpulse.matcher import run_reconciliation


def load_report(source: Path | None):
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        snapshot = work / "triage.db"
        if source is None:
            generate_synthetic_feeds(work, num_orders=12000, days=90, seed=42)
            ingest_feeds(snapshot, oms_csv_path=work / "oms_orders.csv",
                         gateway_jsonl_path=work / "gateway_events.jsonl",
                         bank_csv_path=work / "bank_settlements.csv")
        else:
            uri = source.resolve().as_uri() + "?mode=ro"
            with closing(sqlite3.connect(uri, uri=True)) as src, closing(sqlite3.connect(snapshot)) as dst:
                src.backup(dst)

        recon = run_reconciliation(snapshot)
        alerts = detect_drift_alerts(snapshot)
        with closing(sqlite3.connect(snapshot)) as conn:
            daily = pd.read_sql_query("SELECT * FROM mart_daily_recon_health ORDER BY event_date_utc", conn)
            methods = pd.read_sql_query("SELECT * FROM mart_leakage_by_method", conn)
        return recon, alerts, daily, methods
