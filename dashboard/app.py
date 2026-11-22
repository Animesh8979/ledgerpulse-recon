"""Interactive Streamlit Executive Triage Cockpit for LedgerPulse."""
from __future__ import annotations

import os
from pathlib import Path
import sqlite3

import pandas as pd
import streamlit as st

from ledgerpulse.anomaly import detect_drift_alerts
from ledgerpulse.data_gen import generate_synthetic_feeds
from ledgerpulse.ingest import ingest_feeds
from ledgerpulse.matcher import run_reconciliation

st.set_page_config(page_title="LedgerPulse Reconciliation Cockpit", layout="wide")
st.title("LedgerPulse - 3-Way Financial Reconciliation Cockpit")

data_dir = Path(os.environ.get("LEDGERPULSE_DATA_DIR", "data_runtime/demo"))
db_path = Path(os.environ.get("LEDGERPULSE_DB_PATH", str(data_dir / "ledgerpulse.db")))

if st.sidebar.button("Generate & Reconcile 90-Day Sample (12,000 Orders)") or not db_path.exists():
    with st.spinner("Running SQL CTE warehouse load & Page-CUSUM scans..."):
        generate_synthetic_feeds(data_dir, num_orders=12000, days=90, seed=42)
        ingest_feeds(
            db_path,
            oms_csv_path=data_dir / "oms_orders.csv",
            gateway_jsonl_path=data_dir / "gateway_events.jsonl",
            bank_csv_path=data_dir / "bank_settlements.csv",
        )
        run_reconciliation(db_path)

recon = run_reconciliation(db_path)
alerts = detect_drift_alerts(db_path)

c1, c2, c3, c4 = st.columns(4)
c1.metric("Orders Reconciled", f"{recon['counts']['oms_orders']:,}")
c2.metric("Splits Auto-Resolved", f"{recon['counts']['split_resolved']:,}")
c3.metric("Open Exceptions", f"{recon['exceptions_total']:,}")
c4.metric("Quantified Leakage", f"INR {recon['total_leakage_inr']:,.2f}")

if alerts:
    st.subheader("Page-CUSUM & MAD Statistical Drift Alerts")
    for a in alerts:
        st.warning(f"[{a['severity']}] {a['summary']}")

conn = sqlite3.connect(str(db_path))
try:
    daily_df = pd.read_sql_query("SELECT * FROM mart_daily_recon_health", conn)
    method_df = pd.read_sql_query("SELECT * FROM mart_leakage_by_method", conn)
finally:
    conn.close()

st.subheader("Daily Exception Rate & Settlement Lag")
st.line_chart(daily_df.set_index("event_date_utc")[["exception_rate_pct", "avg_lag_hours"]])

st.subheader("Payment Method MDR & Exposure Summary")
st.dataframe(method_df, use_container_width=True)

st.subheader("Exception Triage Queue")
exc_df = pd.DataFrame(recon["exceptions"])
if not exc_df.empty:
    cat_filter = st.multiselect("Filter Category", sorted(exc_df["category"].unique()), default=sorted(exc_df["category"].unique()))
    filtered = exc_df[exc_df["category"].isin(cat_filter)]
    st.dataframe(filtered.head(500), use_container_width=True)
    st.download_button("Download Exceptions CSV", filtered.to_csv(index=False).encode("utf-8"), file_name="ledgerpulse_exceptions.csv", mime="text/csv")
