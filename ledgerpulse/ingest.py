"""Dirty feed parser and SQLite WAL warehouse loader (`ledgerpulse/ingest.py`)."""
from __future__ import annotations

import csv
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import sqlite3
from typing import Any

from ledgerpulse.security import validate_safe_amount_paise

IST = timezone(timedelta(hours=5, minutes=30))
_SQL_DIR = Path(__file__).resolve().parents[1] / "sql"

_CURRENCY_CLEAN_RE = re.compile(r"(?:₹|Rs\.?|INR|\$|USD|,|\s)", re.I)


def parse_amount_to_paise(raw: Any) -> int:
    """Convert messy strings ('Rs. 1,499.00', '₹2,450.50', 1499.0) into integer minor units (paise)."""
    if raw is None or raw == "":
        return 0
    if isinstance(raw, int):
        # Heuristic: integer strings from CSV don't enter here; Python ints from tests/models represent rupees if float-free?
        # Keep API consistent: accept numeric rupees cleanly into paise.
        return int(raw * 100)
    if isinstance(raw, float):
        return int(round(raw * 100))
    txt = str(raw).strip()
    if not txt:
        return 0
    cleaned = _CURRENCY_CLEAN_RE.sub("", txt)
    val = float(cleaned)
    return int(round(val * 100))


def parse_timestamp_utc(raw: str) -> tuple[str, int, str]:
    """Normalize UTC ('Z'), IST ('+05:30'), or 'DD/MM/YYYY HH:MM:SS IST' into UTC ISO, epoch, and YYYY-MM-DD."""
    s = (raw or "").strip()
    if not s:
        raise ValueError("Empty timestamp")

    dt: datetime | None = None
    if s.endswith("Z"):
        dt = datetime.fromisoformat(s[:-1] + "+00:00")
    elif s.upper().endswith(" IST"):
        core = s[:-4].strip()
        for fmt in ("%d/%m/%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
            try:
                dt = datetime.strptime(core, fmt).replace(tzinfo=IST)
                break
            except ValueError:
                continue
    else:
        try:
            dt = datetime.fromisoformat(s)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
        except ValueError:
            for fmt in ("%Y-%m-%d %H:%M:%S", "%d-%m-%Y %H:%M:%S", "%d/%m/%Y %H:%M:%S"):
                try:
                    dt = datetime.strptime(s, fmt).replace(tzinfo=timezone.utc)
                    break
                except ValueError:
                    continue

    if dt is None:
        raise ValueError(f"Unparseable timestamp: {raw!r}")

    dt_utc = dt.astimezone(timezone.utc)
    return dt_utc.strftime("%Y-%m-%dT%H:%M:%SZ"), int(dt_utc.timestamp()), dt_utc.strftime("%Y-%m-%d")


def init_warehouse(conn: sqlite3.Connection) -> None:
    """Create staging tables and contracted MDR dimension."""
    sql_01 = (_SQL_DIR / "01_staging.sql").read_text(encoding="utf-8")
    conn.executescript(sql_01)


def ingest_feeds(
    db_path: str | Path,
    *,
    oms_records: list[dict[str, Any]] | None = None,
    gateway_records: list[dict[str, Any]] | None = None,
    bank_records: list[dict[str, Any]] | None = None,
    oms_csv_path: str | Path | None = None,
    gateway_jsonl_path: str | Path | None = None,
    bank_csv_path: str | Path | None = None,
) -> dict[str, int]:
    """Load OMS CSV, Gateway JSONL, and Bank CSV feeds into SQLite WAL with quarantine isolation."""
    dbp = Path(db_path)
    dbp.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(dbp))
    try:
        init_warehouse(conn)
        quarantined = 0

        if oms_csv_path is not None:
            with Path(oms_csv_path).open("r", encoding="utf-8") as fh:
                oms_records = list(csv.DictReader(fh))
        if gateway_jsonl_path is not None:
            with Path(gateway_jsonl_path).open("r", encoding="utf-8") as fh:
                gateway_records = [json.loads(line) for line in fh if line.strip()]
        if bank_csv_path is not None:
            with Path(bank_csv_path).open("r", encoding="utf-8") as fh:
                bank_records = list(csv.DictReader(fh))

        oms_rows_to_insert = []
        for row in (oms_records or []):
            try:
                ts_utc, ep, dt_str = parse_timestamp_utc(str(row["order_ts"]))
                gross_p = validate_safe_amount_paise(parse_amount_to_paise(row["gross_amount"]))
                refund_p = validate_safe_amount_paise(parse_amount_to_paise(row.get("refund_amount", 0)))
                oms_rows_to_insert.append((
                    str(row["order_id"]).strip(),
                    str(row["customer_id"]).strip(),
                    str(row["oms_status"]).strip().lower(),
                    str(row["payment_method"]).strip().lower(),
                    gross_p,
                    refund_p,
                    ts_utc,
                    ep,
                    dt_str,
                ))
            except Exception as exc:
                quarantined += 1
                conn.execute(
                    "INSERT INTO stg_quarantine (feed_name, raw_record, reason) VALUES (?, ?, ?)",
                    ("oms", json.dumps(row, default=str), str(exc)),
                )

        conn.executemany(
            """INSERT OR REPLACE INTO stg_oms_orders
            (order_id, customer_id, oms_status, payment_method, gross_paise, refund_paise, order_ts_utc, order_epoch, order_date_utc)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            oms_rows_to_insert,
        )

        gw_rows_to_insert = []
        for row in (gateway_records or []):
            try:
                ts_utc, ep, dt_str = parse_timestamp_utc(str(row["event_ts"]))
                gross_p = validate_safe_amount_paise(parse_amount_to_paise(row["gross_amount"]))
                fee_p = validate_safe_amount_paise(parse_amount_to_paise(row.get("fee_amount", 0)))
                tax_p = validate_safe_amount_paise(parse_amount_to_paise(row.get("tax_amount", 0)))
                net_p = validate_safe_amount_paise(parse_amount_to_paise(row["net_amount"]))
                gw_rows_to_insert.append((
                    str(row["event_id"]).strip(),
                    str(row["gateway_txn_id"]).strip(),
                    str(row["order_id"]).strip(),
                    str(row["event_type"]).strip().lower(),
                    str(row["status"]).strip().lower(),
                    str(row["payment_method"]).strip().lower(),
                    gross_p,
                    fee_p,
                    tax_p,
                    net_p,
                    ts_utc,
                    ep,
                    dt_str,
                ))
            except Exception as exc:
                quarantined += 1
                conn.execute(
                    "INSERT INTO stg_quarantine (feed_name, raw_record, reason) VALUES (?, ?, ?)",
                    ("gateway", json.dumps(row, default=str), str(exc)),
                )

        conn.executemany(
            """INSERT OR REPLACE INTO stg_gateway_events
            (event_id, gateway_txn_id, order_id, event_type, status, payment_method, gross_paise, fee_paise, tax_paise, net_paise, event_ts_utc, event_epoch, event_date_utc)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            gw_rows_to_insert,
        )

        bank_rows_to_insert = []
        for row in (bank_records or []):
            try:
                ts_utc, ep, dt_str = parse_timestamp_utc(str(row["settled_ts"]))
                settled_p = validate_safe_amount_paise(parse_amount_to_paise(row["settled_amount"]))
                bank_rows_to_insert.append((
                    str(row["settlement_id"]).strip(),
                    str(row["utr"]).strip(),
                    str(row.get("gateway_txn_id") or "").strip(),
                    str(row["order_id"]).strip(),
                    settled_p,
                    str(row.get("payout_leg_note") or "").strip(),
                    ts_utc,
                    ep,
                    dt_str,
                ))
            except Exception as exc:
                quarantined += 1
                conn.execute(
                    "INSERT INTO stg_quarantine (feed_name, raw_record, reason) VALUES (?, ?, ?)",
                    ("bank", json.dumps(row, default=str), str(exc)),
                )

        conn.executemany(
            """INSERT OR REPLACE INTO stg_bank_settlements
            (settlement_id, utr, gateway_txn_id, order_id, settled_paise, payout_leg_note, settled_ts_utc, settled_epoch, settled_date_utc)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            bank_rows_to_insert,
        )

        conn.commit()
        return {
            "oms_ingested": len(oms_rows_to_insert),
            "gateway_ingested": len(gw_rows_to_insert),
            "bank_ingested": len(bank_rows_to_insert),
            "quarantined": quarantined,
        }
    finally:
        conn.close()
