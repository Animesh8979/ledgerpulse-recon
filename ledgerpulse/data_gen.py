"""Deterministic 90-day messy multi-feed synthetic generator with ground-truth leakage manifest.

Generates 12,000 OMS orders + gateway JSONL webhook logs + bank payout CSVs containing:
- Dirty currency formatting ("Rs. 1,499.00", "₹2,450.50", plain floats/ints)
- Mixed timezone stamps (UTC "Z", IST "+05:30", "DD/MM/YYYY HH:MM:SS IST")
- Split bank settlements (2-leg payouts & cross-midnight batch refs lacking gateway_txn_id)
- 5 real financial leakage classes + silent Day 61 MDR fee hike (+85 bps on cards)
  and Day 74-76 T+5 settlement SLA stall.
"""
from __future__ import annotations

import csv
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import random
from typing import Any

IST = timezone(timedelta(hours=5, minutes=30))

CONTRACTED_BPS = {
    "upi": 50,
    "card_domestic": 200,
    "netbanking": 250,
}


def _fmt_money_dirty(paise: int, rng: random.Random) -> str:
    rupees = paise / 100.0
    style = rng.randint(0, 3)
    if style == 0:
        return f"₹{rupees:,.2f}"
    if style == 1:
        return f"Rs. {rupees:,.2f}"
    if style == 2:
        return f"{rupees:.2f}"
    # Dropping a trailing zero is safe. Rounding to tenths would change the payment.
    whole, minor = divmod(abs(paise), 100)
    sign = "-" if paise < 0 else ""
    return f"INR {sign}{whole}.{minor:02d}".removesuffix("0")


def _fmt_ts_dirty(dt_utc: datetime, rng: random.Random) -> str:
    style = rng.randint(0, 2)
    if style == 0:
        return dt_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    dt_ist = dt_utc.astimezone(IST)
    if style == 1:
        return dt_ist.isoformat()
    return dt_ist.strftime("%d/%m/%Y %H:%M:%S IST")


def generate_synthetic_feeds(
    out_dir: str | Path,
    *,
    num_orders: int = 12000,
    days: int = 90,
    seed: int = 42,
    inject_mdr_hike: bool = True,
    inject_sla_stall: bool = True,
) -> dict[str, Any]:
    """Generate dirty CSV/JSONL feeds plus ground_truth_manifest.json."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)

    base_utc = datetime(2026, 7, 1, 0, 0, 0, tzinfo=timezone.utc)
    methods = ["upi", "card_domestic", "netbanking"]
    method_weights = [0.40, 0.45, 0.15]

    oms_rows: list[dict[str, Any]] = []
    gw_events: list[dict[str, Any]] = []
    bank_rows: list[dict[str, Any]] = []

    truth_exceptions: list[dict[str, Any]] = []
    split_orders_expected = 0
    fuzzy_cross_midnight_expected = 0
    total_injected_leakage_paise = 0

    for i in range(1, num_orders + 1):
        day_idx = (i - 1) * days // num_orders + 1  # 1 .. days
        day_dt = base_utc + timedelta(days=day_idx - 1)
        hour = rng.choice([2, 6, 11, 15, 18, 19, 20, 22])  # includes UTC evening (IST next day!)
        minute = rng.randint(0, 59)
        order_dt = day_dt + timedelta(hours=hour, minutes=minute, seconds=rng.randint(0, 59))

        order_id = f"ORD-{i:06d}"
        customer_id = f"CUST-{(i % 2400) + 1:05d}"
        method = rng.choices(methods, weights=method_weights, k=1)[0]

        gross_paise = rng.randint(350, 8500) * 100
        contracted_bps = CONTRACTED_BPS[method]

        # Day 61..90 regime shift: silent +85 bps MDR fee slippage on card_domestic
        fee_hike_active = inject_mdr_hike and (day_idx >= 61 and method == "card_domestic")
        actual_bps = contracted_bps + (85 if fee_hike_active else 0)
        fee_paise = round(gross_paise * actual_bps / 10000.0)
        expected_fee_paise = round(gross_paise * contracted_bps / 10000.0)
        tax_paise = round(fee_paise * 0.18)
        net_paise = gross_paise - fee_paise - tax_paise

        if fee_hike_active and (fee_paise - expected_fee_paise) > 100:
            diff_fee = fee_paise - expected_fee_paise
            truth_exceptions.append({
                "category": "FEE_SLIPPAGE",
                "order_id": order_id,
                "gateway_txn_id": f"GW-{i:07d}-1",
                "exposure_paise": diff_fee,
            })
            total_injected_leakage_paise += diff_fee

        # Inject specific structural/payout anomalies on deterministic sparse schedule
        # Avoid mixing multiple payout anomalies on the exact same order for clean ground truth
        roll = rng.random()
        txn_1 = f"GW-{i:07d}-1"
        evt_1 = f"EVT-{i:07d}-1"

        # Settlement SLA stall regime on Days 74-76 (~112h instead of ~26h)
        is_stall_window = inject_sla_stall and (74 <= day_idx <= 76)
        normal_lag_h = rng.uniform(14.0, 34.0) if not is_stall_window else rng.uniform(96.0, 132.0)

        if roll < 0.008:
            # 1. GHOST_CAPTURE: Gateway captured, OMS never recorded (or marked cancelled)
            if i % 2 == 0:
                oms_rows.append({
                    "order_id": order_id,
                    "customer_id": customer_id,
                    "oms_status": "cancelled",
                    "payment_method": method,
                    "gross_amount": _fmt_money_dirty(gross_paise, rng),
                    "refund_amount": "0",
                    "order_ts": _fmt_ts_dirty(order_dt, rng),
                })
            gw_events.append({
                "event_id": evt_1,
                "gateway_txn_id": txn_1,
                "order_id": order_id,
                "event_type": "capture",
                "status": "captured",
                "payment_method": method,
                "gross_amount": _fmt_money_dirty(gross_paise, rng),
                "fee_amount": fee_paise / 100.0,
                "tax_amount": tax_paise / 100.0,
                "net_amount": net_paise / 100.0,
                "event_ts": _fmt_ts_dirty(order_dt + timedelta(seconds=15), rng),
            })
            settle_dt = order_dt + timedelta(hours=24)
            bank_rows.append({
                "settlement_id": f"SET-{i:06d}-A",
                "utr": f"UTR{day_idx:02d}{i:06d}",
                "gateway_txn_id": txn_1,
                "order_id": order_id,
                "settled_amount": _fmt_money_dirty(net_paise, rng),
                "payout_leg_note": "REGULAR_SETTLEMENT",
                "settled_ts": _fmt_ts_dirty(settle_dt, rng),
            })
            truth_exceptions.append({
                "category": "GHOST_CAPTURE",
                "order_id": order_id,
                "gateway_txn_id": txn_1,
                "exposure_paise": gross_paise,
            })
            total_injected_leakage_paise += gross_paise
            continue

        # Normal/non-ghost OMS row exists
        oms_rows.append({
            "order_id": order_id,
            "customer_id": customer_id,
            "oms_status": "paid",
            "payment_method": method,
            "gross_amount": _fmt_money_dirty(gross_paise, rng),
            "refund_amount": "0",
            "order_ts": _fmt_ts_dirty(order_dt, rng),
        })

        gw_events.append({
            "event_id": evt_1,
            "gateway_txn_id": txn_1,
            "order_id": order_id,
            "event_type": "capture",
            "status": "captured",
            "payment_method": method,
            "gross_amount": _fmt_money_dirty(gross_paise, rng),
            "fee_amount": fee_paise / 100.0,
            "tax_amount": tax_paise / 100.0,
            "net_amount": net_paise / 100.0,
            "event_ts": _fmt_ts_dirty(order_dt + timedelta(seconds=12), rng),
        })

        if roll < 0.014:
            # 2. DUPLICATE_CAPTURE: customer charged a second time 45 seconds later
            txn_2 = f"GW-{i:07d}-2"
            gw_events.append({
                "event_id": f"EVT-{i:07d}-2",
                "gateway_txn_id": txn_2,
                "order_id": order_id,
                "event_type": "capture",
                "status": "captured",
                "payment_method": method,
                "gross_amount": _fmt_money_dirty(gross_paise, rng),
                "fee_amount": fee_paise / 100.0,
                "tax_amount": tax_paise / 100.0,
                "net_amount": net_paise / 100.0,
                "event_ts": _fmt_ts_dirty(order_dt + timedelta(seconds=57), rng),
            })
            settle_dt = order_dt + timedelta(hours=normal_lag_h)
            bank_rows.append({
                "settlement_id": f"SET-{i:06d}-A",
                "utr": f"UTR{day_idx:02d}{i:06d}",
                "gateway_txn_id": txn_1,
                "order_id": order_id,
                "settled_amount": _fmt_money_dirty(net_paise, rng),
                "payout_leg_note": "PRIMARY_LEG",
                "settled_ts": _fmt_ts_dirty(settle_dt, rng),
            })
            bank_rows.append({
                "settlement_id": f"SET-{i:06d}-DUP",
                "utr": f"UTRD{day_idx:02d}{i:06d}",
                "gateway_txn_id": txn_2,
                "order_id": order_id,
                "settled_amount": _fmt_money_dirty(net_paise, rng),
                "payout_leg_note": "DUPLICATE_LEG",
                "settled_ts": _fmt_ts_dirty(settle_dt, rng),
            })
            if is_stall_window:
                truth_exceptions.append({"category": "SLA_BREACH_T2", "order_id": order_id, "gateway_txn_id": txn_1, "exposure_paise": 0})
            truth_exceptions.append({
                "category": "DUPLICATE_CAPTURE",
                "order_id": order_id,
                "gateway_txn_id": txn_2,
                "exposure_paise": gross_paise,
            })
            total_injected_leakage_paise += gross_paise
        elif roll < 0.022 and not is_stall_window:
            # 3. UNSETTLED_CAPTURE: Gateway captured, bank payout never landed
            truth_exceptions.append({
                "category": "UNSETTLED_CAPTURE",
                "order_id": order_id,
                "gateway_txn_id": txn_1,
                "exposure_paise": net_paise,
            })
            total_injected_leakage_paise += net_paise
        elif roll < 0.028 and not is_stall_window:
            # 4. AMOUNT_MISMATCH: Bank shorted payout by 250-900 INR (25000-90000 paise)
            short_paise = rng.randint(250, min(900, gross_paise // 200 + 250)) * 100
            paid_paise = max(1000, net_paise - short_paise)
            actual_short = net_paise - paid_paise
            settle_dt = order_dt + timedelta(hours=normal_lag_h)
            bank_rows.append({
                "settlement_id": f"SET-{i:06d}-A",
                "utr": f"UTR{day_idx:02d}{i:06d}",
                "gateway_txn_id": txn_1,
                "order_id": order_id,
                "settled_amount": _fmt_money_dirty(paid_paise, rng),
                "payout_leg_note": "SHORT_PAYOUT",
                "settled_ts": _fmt_ts_dirty(settle_dt, rng),
            })
            truth_exceptions.append({
                "category": "AMOUNT_MISMATCH",
                "order_id": order_id,
                "gateway_txn_id": txn_1,
                "exposure_paise": actual_short,
            })
            total_injected_leakage_paise += actual_short
        elif roll < 0.034:
            # 5. ORPHAN_REFUND: OMS issued refund without corresponding gateway refund event + normal capture settled
            refund_paise = gross_paise
            oms_rows[-1]["refund_amount"] = _fmt_money_dirty(refund_paise, rng)
            settle_dt = order_dt + timedelta(hours=normal_lag_h)
            bank_rows.append({
                "settlement_id": f"SET-{i:06d}-A",
                "utr": f"UTR{day_idx:02d}{i:06d}",
                "gateway_txn_id": txn_1,
                "order_id": order_id,
                "settled_amount": _fmt_money_dirty(net_paise, rng),
                "payout_leg_note": "REGULAR_SETTLEMENT",
                "settled_ts": _fmt_ts_dirty(settle_dt, rng),
            })
            if is_stall_window:
                truth_exceptions.append({"category": "SLA_BREACH_T2", "order_id": order_id, "gateway_txn_id": txn_1, "exposure_paise": 0})
            truth_exceptions.append({
                "category": "ORPHAN_REFUND",
                "order_id": order_id,
                "gateway_txn_id": "",
                "exposure_paise": refund_paise,
            })
            total_injected_leakage_paise += refund_paise
        elif roll < 0.054:
            # Clean multi-leg split settlement (NOT an anomaly: naive SQL fails, LedgerPulse resolves cleanly!)
            leg1 = round(net_paise * 0.6)
            leg2 = net_paise - leg1
            settle_dt_1 = order_dt + timedelta(hours=min(36.0, normal_lag_h))
            settle_dt_2 = settle_dt_1 + timedelta(hours=4)
            if i % 2 == 0:
                # Type B fuzzy split: omits gateway_txn_id AND replaces order_id with batch tag!
                bank_rows.append({
                    "settlement_id": f"SET-{i:06d}-F1",
                    "utr": f"UTRF1_{i:06d}",
                    "gateway_txn_id": "",
                    "order_id": f"BATCH-SPLIT-{i:06d}-1",
                    "settled_amount": _fmt_money_dirty(leg1, rng),
                    "payout_leg_note": f"SPLIT_PART_1 REF:{order_id}",
                    "settled_ts": _fmt_ts_dirty(settle_dt_1, rng),
                })
                bank_rows.append({
                    "settlement_id": f"SET-{i:06d}-F2",
                    "utr": f"UTRF2_{i:06d}",
                    "gateway_txn_id": "",
                    "order_id": f"BATCH-SPLIT-{i:06d}-2",
                    "settled_amount": _fmt_money_dirty(leg2, rng),
                    "payout_leg_note": f"SPLIT_PART_2 REF:{order_id}",
                    "settled_ts": _fmt_ts_dirty(settle_dt_2, rng),
                })
                fuzzy_cross_midnight_expected += 1
            else:
                # Type A SQL CTE split: same order_id across 2 payout rows
                bank_rows.append({
                    "settlement_id": f"SET-{i:06d}-S1",
                    "utr": f"UTRS1_{i:06d}",
                    "gateway_txn_id": txn_1,
                    "order_id": order_id,
                    "settled_amount": _fmt_money_dirty(leg1, rng),
                    "payout_leg_note": "SPLIT_LEG_1",
                    "settled_ts": _fmt_ts_dirty(settle_dt_1, rng),
                })
                bank_rows.append({
                    "settlement_id": f"SET-{i:06d}-S2",
                    "utr": f"UTRS2_{i:06d}",
                    "gateway_txn_id": txn_1,
                    "order_id": order_id,
                    "settled_amount": _fmt_money_dirty(leg2, rng),
                    "payout_leg_note": "SPLIT_LEG_2",
                    "settled_ts": _fmt_ts_dirty(settle_dt_2, rng),
                })
            split_orders_expected += 1
            if is_stall_window and ((settle_dt_2 - order_dt).total_seconds() - 12 > 48 * 3600):
                truth_exceptions.append({"category": "SLA_BREACH_T2", "order_id": order_id, "gateway_txn_id": txn_1, "exposure_paise": 0})
        else:
            # Normal clean 1:1 settled order (triggers SLA_BREACH_T2 ONLY during Days 74-76 stall)
            settle_dt = order_dt + timedelta(hours=normal_lag_h)
            bank_rows.append({
                "settlement_id": f"SET-{i:06d}-A",
                "utr": f"UTR{day_idx:02d}{i:06d}",
                "gateway_txn_id": txn_1,
                "order_id": order_id,
                "settled_amount": _fmt_money_dirty(net_paise, rng),
                "payout_leg_note": "REGULAR_SETTLEMENT",
                "settled_ts": _fmt_ts_dirty(settle_dt, rng),
            })
            if is_stall_window:
                truth_exceptions.append({
                    "category": "SLA_BREACH_T2",
                    "order_id": order_id,
                    "gateway_txn_id": txn_1,
                    "exposure_paise": 0,
                })

    oms_csv = out / "oms_orders.csv"
    with oms_csv.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["order_id", "customer_id", "oms_status", "payment_method", "gross_amount", "refund_amount", "order_ts"])
        w.writeheader()
        w.writerows(oms_rows)

    gw_jsonl = out / "gateway_events.jsonl"
    with gw_jsonl.open("w", encoding="utf-8") as fh:
        for ev in gw_events:
            fh.write(json.dumps(ev) + "\n")

    bank_csv = out / "bank_settlements.csv"
    with bank_csv.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["settlement_id", "utr", "gateway_txn_id", "order_id", "settled_amount", "payout_leg_note", "settled_ts"])
        w.writeheader()
        w.writerows(bank_rows)

    manifest = {
        "seed": seed,
        "days": days,
        "orders_generated": len(oms_rows),
        "gateway_events_generated": len(gw_events),
        "bank_settlements_generated": len(bank_rows),
        "split_orders_expected": split_orders_expected,
        "fuzzy_splits_expected": fuzzy_cross_midnight_expected,
        "mdr_hike_start_day": 61,
        "sla_stall_days": [74, 75, 76],
        "total_injected_leakage_paise": total_injected_leakage_paise,
        "total_injected_leakage_inr": round(total_injected_leakage_paise / 100.0, 2),
        "exceptions": truth_exceptions,
    }
    manifest_path = out / "ground_truth_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return {
        "oms_csv": str(oms_csv),
        "gateway_jsonl": str(gw_jsonl),
        "bank_csv": str(bank_csv),
        "manifest_json": str(manifest_path),
        "orders_generated": len(oms_rows),
        "gateway_events_generated": len(gw_events),
        "bank_settlements_generated": len(bank_rows),
    }

