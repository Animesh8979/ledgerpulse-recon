"""Streamlit dashboard for reviewing a reconciliation snapshot."""
from __future__ import annotations

from io import StringIO
import os
from pathlib import Path
import sqlite3

import pandas as pd
import streamlit as st

from dashboard.report import load_report
from ledgerpulse.exports import write_exception_csv

st.set_page_config(page_title="LedgerPulse | Reconciliation", layout="wide")
heading, actions = st.columns([4, 1])
heading.title("Payment reconciliation")
refresh = actions.button("Refresh snapshot")
data_dir = Path(os.environ.get("LEDGERPULSE_DATA_DIR", "data_runtime/demo"))
db_path = Path(os.environ.get("LEDGERPULSE_DB_PATH", str(data_dir / "ledgerpulse.db")))
configured = bool(os.environ.get("LEDGERPULSE_DB_PATH") or os.environ.get("LEDGERPULSE_DATA_DIR"))
if configured and not db_path.is_file():
    st.error("The configured warehouse is missing. Check the database path or initialize it with the reconciliation CLI.")
    st.stop()

source = db_path.resolve() if db_path.is_file() else None
if source is None:
    st.caption("Simulated payments · 12,000 orders over 90 days")
else:
    st.caption(f"Warehouse snapshot · {source.name}")
if refresh or "report" not in st.session_state or st.session_state.get("source") != source:
    try:
        with st.spinner("Reconciling payments…"):
            st.session_state.report = load_report(source)
            st.session_state.source = source
    except (sqlite3.Error, OSError):
        st.error("Could not read the reconciliation warehouse. Check its permissions and run the CLI to initialize its tables.")
        st.stop()

recon, alerts, daily, methods = st.session_state.report
c1, c2, c3, c4 = st.columns(4)
c1.metric("Distinct orders", f"{recon['counts']['distinct_orders']:,}")
c2.metric("Resolved splits", f"{recon['counts']['split_resolved']:,}")
c3.metric("Open exceptions", f"{recon['exceptions_total']:,}")
exposure = recon["total_leakage_inr"]
amount = f"₹{exposure:,.2f}" if exposure < 100_000 else f"₹{exposure / 100_000:,.2f} lakh"
c4.metric("Flagged exposure", amount, help=f"Total exposure in this snapshot: ₹{exposure:,.2f}")

queue, trends = st.tabs(["Exception queue", "Settlement trends"])
with queue:
    rows = pd.DataFrame(recon["exceptions"])
    if rows.empty:
        st.success("No open exceptions in this snapshot.")
    else:
        categories = st.multiselect("Exception categories", sorted(rows["category"].unique()),
                                    help="Leave empty to include every category.")
        filtered = rows[rows["category"].isin(categories)] if categories else rows
        query = st.text_input("Order or gateway transaction ID").strip()
        if query:
            matches = (filtered["order_id"].astype(str).str.contains(query, case=False, regex=False) |
                       filtered["gateway_txn_id"].astype(str).str.contains(query, case=False, regex=False))
            filtered = filtered[matches]
        if filtered.empty:
            st.info("No matches. Clear the ID or change the categories.")
        else:
            filtered = filtered.sort_values("exposure_paise", ascending=False, kind="stable")
            st.caption(f"Showing {min(500, len(filtered)):,} of {len(filtered):,} matches, highest exposure first.")
            st.dataframe(
                filtered.head(500), use_container_width=True, hide_index=True,
                column_order=("category", "order_id", "exposure_inr", "gateway_txn_id",
                              "payment_method", "event_date_utc", "details"),
                column_config={"category": "Exception", "order_id": "Order ID",
                               "exposure_inr": st.column_config.NumberColumn("Exposure (₹)", format="%.2f"),
                               "gateway_txn_id": "Gateway transaction", "payment_method": "Payment method",
                               "event_date_utc": "Date (UTC)", "details": "Details"},
            )
            buffer = StringIO(newline="")
            write_exception_csv(buffer, filtered.to_dict("records"))
            st.download_button("Download all matching rows", buffer.getvalue().encode("utf-8"),
                               file_name="ledgerpulse_exceptions.csv", mime="text/csv")
with trends:
    for alert in alerts:
        st.warning(f"{alert['severity']} · {alert['summary']}")
    if daily.empty:
        st.info("No daily settlements in this snapshot.")
    else:
        by_day = daily.set_index("event_date_utc")
        rate, lag = st.columns(2)
        with rate:
            st.subheader("Daily exception rate (%)")
            st.line_chart(by_day["exception_rate_pct"])
        with lag:
            st.subheader("Average settlement lag (hours)")
            st.line_chart(by_day["avg_lag_hours"])
    st.subheader("Exposure by payment method")
    st.dataframe(methods, use_container_width=True, hide_index=True)
