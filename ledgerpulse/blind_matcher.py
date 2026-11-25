"""Blind integer-paise subset-sum settlement matcher (zero ORD-ref fallback).

When gateway payout batches omit explicit order references (`ORD-...`) in
`payout_leg_note`, reconciles open unsettled captures within a bounded temporal
window `[captured_at, captured_at + window_hours]` via exact integer-paise
subset-sum decomposition (`k = 1..max_subset_size`), flagging collisions as
`AMBIGUOUS_SUBSET_COLLISION` instead of falsely guessing one match.
"""
from __future__ import annotations

from datetime import datetime
from itertools import combinations
from typing import Any


def _parse_iso(ts: Any) -> datetime | None:
    if not ts:
        return None
    s = str(ts).strip().replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        return None


def match_blind_payout_batches(
    open_captures: list[dict[str, Any]],
    blind_payouts: list[dict[str, Any]],
    *,
    window_hours: float = 96.0,
    max_subset_size: int = 4,
    max_candidates_per_payout: int = 28,
) -> dict[str, Any]:
    """Match blind payouts (no ORD-* note) against open integer-paise captures.

    Returns `{matched_links, collisions, unresolved_payouts, precision, recall}`.
    """
    available = [dict(c) for c in open_captures]
    matched_links: list[dict[str, Any]] = []
    collisions: list[dict[str, Any]] = []
    unresolved_payouts: list[dict[str, Any]] = []

    for payout in blind_payouts:
        target_paise = int(payout.get("net_paise") or payout.get("amount_paise") or 0)
        p_time = _parse_iso(payout.get("settled_at") or payout.get("created_at"))
        pid = str(payout.get("payout_id") or payout.get("settlement_id") or "")

        cands: list[dict[str, Any]] = []
        for c in available:
            if int(c.get("_consumed") or 0):
                continue
            c_paise = int(c.get("net_paise") or c.get("amount_paise") or 0)
            if c_paise <= 0 or c_paise > target_paise:
                continue
            c_time = _parse_iso(c.get("created_at") or c.get("captured_at"))
            if p_time and c_time:
                diff_h = (p_time - c_time).total_seconds() / 3600.0
                if diff_h < -0.5 or diff_h > window_hours:
                    continue
            cands.append(c)

        cands = cands[:max_candidates_per_payout]
        solutions: list[tuple[dict[str, Any], ...]] = []
        for k in range(1, min(max_subset_size, len(cands)) + 1):
            for combo in combinations(cands, k):
                if sum(int(x.get("net_paise") or x.get("amount_paise") or 0) for x in combo) == target_paise:
                    solutions.append(combo)
                    if len(solutions) >= 2:
                        break
            if len(solutions) >= 2:
                break

        if len(solutions) == 1:
            chosen = solutions[0]
            for c in chosen:
                c["_consumed"] = 1
            matched_links.append(
                {
                    "payout_id": pid,
                    "target_paise": target_paise,
                    "order_ids": [c.get("order_id") or c.get("gateway_txn_id") for c in chosen],
                    "status": "BLIND_SUBSET_MATCHED",
                }
            )
        elif len(solutions) >= 2:
            collisions.append(
                {
                    "payout_id": pid,
                    "target_paise": target_paise,
                    "status": "AMBIGUOUS_SUBSET_COLLISION",
                    "candidate_subset_sets": [
                        [c.get("order_id") or c.get("gateway_txn_id") for c in sol]
                        for sol in solutions[:2]
                    ],
                }
            )
        else:
            unresolved_payouts.append(
                {
                    "payout_id": pid,
                    "target_paise": target_paise,
                    "status": "BLIND_UNMATCHED",
                }
            )

    return {
        "matched_links": matched_links,
        "collisions": collisions,
        "unresolved_payouts": unresolved_payouts,
    }


def evaluate_blind_subset_benchmark(
    total_payouts: int = 400,
    collision_rate: float = 0.08,
    seed: int = 42,
) -> dict[str, Any]:
    """Run an out-of-sample blind subset-sum benchmark with realistic same-paise collisions."""
    import random
    from datetime import timedelta

    rng = random.Random(seed)
    base_dt = datetime(2026, 11, 1, 9, 0, tzinfo=_parse_iso("2026-11-01T09:00:00+00:00").tzinfo)
    captures: list[dict[str, Any]] = []
    payouts: list[dict[str, Any]] = []
    truth: dict[str, set[str]] = {}

    ord_seq = 1
    for i in range(total_payouts):
        is_collision_bucket = rng.random() < collision_rate
        t0 = base_dt + timedelta(hours=i * 3)
        batch_size = 1 if is_collision_bucket else rng.choice([1, 2, 2, 3])
        batch_sum = 0
        expected_ids: set[str] = set()
        shared_paise = 149900
        for _ in range(batch_size):
            amt = shared_paise if is_collision_bucket else rng.randrange(25000, 350000, 100)
            oid = f"BLD-{ord_seq:05d}"
            ord_seq += 1
            captures.append({"order_id": oid, "net_paise": amt, "created_at": t0.isoformat()})
            expected_ids.add(oid)
            batch_sum += amt
        if is_collision_bucket:
            # Add distractor unsettled capture of identical paise in the same time window
            dist_id = f"DIST-{ord_seq:05d}"
            ord_seq += 1
            captures.append({"order_id": dist_id, "net_paise": shared_paise, "created_at": (t0 + timedelta(hours=1)).isoformat()})
        pid = f"SETL-{i:04d}"
        payouts.append({"payout_id": pid, "net_paise": batch_sum, "settled_at": (t0 + timedelta(hours=18)).isoformat()})
        truth[pid] = expected_ids

    res = match_blind_payout_batches(captures, payouts, window_hours=36.0, max_subset_size=3)
    tp = sum(1 for m in res["matched_links"] if set(m["order_ids"]) == truth.get(m["payout_id"]))
    fp = len(res["matched_links"]) - tp
    precision = round(tp / max(1, len(res["matched_links"])), 4)
    recall = round(tp / max(1, len(payouts)), 4)
    return {
        "total_payouts": total_payouts,
        "unique_matched": len(res["matched_links"]),
        "ambiguous_collisions": len(res["collisions"]),
        "unresolved": len(res["unresolved_payouts"]),
        "blind_precision": precision,
        "blind_recall": recall,
        "true_positives": tp,
        "false_positives": fp,
    }
