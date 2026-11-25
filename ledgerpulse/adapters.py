"""Authentic Razorpay Settlement & Stripe Balance Transaction normalizers for LedgerPulse.

Converts real payment gateway CSV/JSONL exports into canonical integer-paise
reconciliation records without floating-point rounding drift.
"""
from __future__ import annotations

import csv
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any


def _to_minor_units(value: Any) -> int:
    """Parse decimal currency string or integer minor units into exact integer paise/cents."""
    if value is None or value == "":
        return 0
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    s = str(value).strip().replace(",", "").replace("₹", "").replace("$", "")
    if not s:
        return 0
    if "." not in s and s.lstrip("+-").isdigit():
        return int(s)
    neg = s.startswith("-")
    s_abs = s.lstrip("+-")
    whole, _, frac = s_abs.partition(".")
    frac_padded = (frac + "00")[:2]
    total = int(whole or "0") * 100 + int(frac_padded)
    return -total if neg else total


def _iso_from_any(raw_ts: Any) -> str:
    if raw_ts is None or raw_ts == "":
        return datetime.now(timezone.utc).isoformat()
    if isinstance(raw_ts, (int, float)) or str(raw_ts).strip().isdigit():
        return datetime.fromtimestamp(int(float(raw_ts)), tz=timezone.utc).isoformat()
    s = str(raw_ts).strip()
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    except ValueError:
        return s


def normalize_razorpay_row(row: dict[str, Any]) -> dict[str, Any]:
    """Normalize one Razorpay settlement / transaction CSV or JSON record.

    Handles standard Razorpay Recon export headers:
    `entity_id`, `type`, `amount` (or decimal), `fee`, `tax`, `debit`, `credit`,
    `currency`, `settlement_id`, `order_id`, `order_receipt`, `method`, `created_at`, `settled_at`.
    """
    entity_id = str(row.get("entity_id") or row.get("id") or row.get("payment_id") or "").strip()
    credit = _to_minor_units(row.get("credit"))
    debit = _to_minor_units(row.get("debit"))
    gross = _to_minor_units(row.get("amount")) or credit or debit
    fee_paise = _to_minor_units(row.get("fee"))
    tax_paise = _to_minor_units(row.get("tax"))
    total_fee = fee_paise + tax_paise
    net_paise = (gross - total_fee) if gross > 0 and credit == 0 else (credit or max(0, gross - total_fee))
    order_ref = str(row.get("order_receipt") or row.get("order_id") or row.get("notes") or "").strip()
    return {
        "provider": "razorpay",
        "gateway_txn_id": entity_id,
        "settlement_id": str(row.get("settlement_id") or "").strip(),
        "order_ref": order_ref,
        "event_type": str(row.get("type") or "payment").strip().lower(),
        "currency": str(row.get("currency") or "INR").strip().upper(),
        "method": str(row.get("method") or "").strip().lower(),
        "gross_paise": abs(gross),
        "fee_paise": abs(total_fee),
        "net_paise": abs(net_paise) if debit == 0 else -abs(net_paise),
        "created_at": _iso_from_any(row.get("created_at")),
        "settled_at": _iso_from_any(row.get("settled_at") or row.get("created_at")),
        "has_explicit_order_ref": bool(order_ref),
    }


def normalize_stripe_balance_row(row: dict[str, Any]) -> dict[str, Any]:
    """Normalize one Stripe Balance Transactions CSV or JSON record.

    Handles authentic Stripe schema:
    `id` (`txn_...`), `source` (`ch_...`/`po_...`), `type`, `amount`, `fee`, `net`,
    `currency`, `created`, `available_on`, `description`, `reporting_category`.
    """
    txn_id = str(row.get("id") or "").strip()
    gross = _to_minor_units(row.get("amount"))
    fee = _to_minor_units(row.get("fee"))
    net = _to_minor_units(row.get("net")) if row.get("net") not in (None, "") else (gross - fee)
    desc = str(row.get("description") or "").strip()
    meta_ref = str(row.get("order_ref") or row.get("metadata.order_id") or "").strip()
    order_ref = meta_ref or desc
    return {
        "provider": "stripe",
        "gateway_txn_id": txn_id,
        "settlement_id": str(row.get("source") or "").strip(),
        "order_ref": order_ref,
        "event_type": str(row.get("type") or row.get("reporting_category") or "charge").strip().lower(),
        "currency": str(row.get("currency") or "USD").strip().upper(),
        "method": str(row.get("reporting_category") or row.get("type") or "card").strip().lower(),
        "gross_paise": abs(gross),
        "fee_paise": abs(fee),
        "net_paise": net,
        "created_at": _iso_from_any(row.get("created")),
        "settled_at": _iso_from_any(row.get("available_on") or row.get("created")),
        "has_explicit_order_ref": bool(meta_ref),
    }


def load_gateway_export(path: str | Path, *, provider: str) -> list[dict[str, Any]]:
    """Load Razorpay or Stripe CSV / JSONL export from disk."""
    p = Path(path)
    prov = provider.strip().lower()
    normalizer = normalize_razorpay_row if prov == "razorpay" else normalize_stripe_balance_row
    rows: list[dict[str, Any]] = []
    if p.suffix.lower() in {".jsonl", ".ndjson"}:
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                rows.append(normalizer(json.loads(line)))
    elif p.suffix.lower() == ".json":
        data = json.loads(p.read_text(encoding="utf-8"))
        items = data.get("items") or data.get("data") or (data if isinstance(data, list) else [])
        rows = [normalizer(r) for r in items if isinstance(r, dict)]
    else:
        with p.open("r", encoding="utf-8", newline="") as fh:
            for r in csv.DictReader(fh):
                rows.append(normalizer(r))
    return rows
