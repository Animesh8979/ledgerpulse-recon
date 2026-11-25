"""Tests for Razorpay/Stripe wire adapters and blind integer-paise subset-sum matching."""
from __future__ import annotations

from pathlib import Path

from ledgerpulse.adapters import load_gateway_export
from ledgerpulse.blind_matcher import evaluate_blind_subset_benchmark, match_blind_payout_batches

FIXTURES = Path(__file__).resolve().parent.parent / "benchmarks" / "fixtures"


def test_razorpay_adapter_parses_wire_csv_paise() -> None:
    rows = load_gateway_export(FIXTURES / "razorpay_sample.csv", provider="razorpay")
    assert len(rows) == 3
    p1 = rows[0]
    assert p1["gateway_txn_id"] == "pay_P1001"
    assert p1["gross_paise"] == 249900
    assert p1["fee_paise"] == 5898  # fee 4998 + GST tax 900
    assert p1["net_paise"] == 249900  # credit column explicitly populated
    assert p1["order_ref"] == "ORD-9001"
    refund = rows[2]
    assert refund["net_paise"] == -150000


def test_stripe_adapter_parses_balance_transactions_csv() -> None:
    rows = load_gateway_export(FIXTURES / "stripe_sample.csv", provider="stripe")
    assert len(rows) == 2
    assert rows[0]["gateway_txn_id"] == "txn_1Qx001"
    assert rows[0]["currency"] == "USD"
    assert rows[0]["net_paise"] == 4728
    assert rows[1]["order_ref"] == "Monthly invoice payment"
    assert rows[1]["has_explicit_order_ref"] is False


def test_blind_subset_matcher_isolates_ambiguous_collisions() -> None:
    captures = [
        {"order_id": "ORD-1", "net_paise": 50000, "created_at": "2026-11-20T10:00:00+00:00"},
        {"order_id": "ORD-2", "net_paise": 75000, "created_at": "2026-11-20T11:00:00+00:00"},
        # Two separate captures with identical amount in same time window -> ambiguous if matched solo
        {"order_id": "ORD-3", "net_paise": 99000, "created_at": "2026-11-20T12:00:00+00:00"},
        {"order_id": "ORD-4", "net_paise": 99000, "created_at": "2026-11-20T13:00:00+00:00"},
    ]
    payouts = [
        {"payout_id": "SET-UNIQ", "net_paise": 125000, "settled_at": "2026-11-21T08:00:00+00:00"},
        {"payout_id": "SET-COLL", "net_paise": 99000, "settled_at": "2026-11-21T08:00:00+00:00"},
    ]
    res = match_blind_payout_batches(captures, payouts)
    assert len(res["matched_links"]) == 1
    assert res["matched_links"][0]["order_ids"] == ["ORD-1", "ORD-2"]
    assert len(res["collisions"]) == 1
    assert res["collisions"][0]["status"] == "AMBIGUOUS_SUBSET_COLLISION"


def test_blind_benchmark_reports_honest_sub_100_recall_under_collisions() -> None:
    bench = evaluate_blind_subset_benchmark(total_payouts=120, collision_rate=0.10, seed=7)
    assert bench["ambiguous_collisions"] >= 1
    assert 0.50 <= bench["blind_recall"] < 1.0
    assert bench["blind_precision"] >= 0.90
