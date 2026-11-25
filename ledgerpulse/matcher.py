"""SQL CTE reconciliation execution + Python fuzzy split-settlement resolver."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
import re
import sqlite3
from typing import Any

from ledgerpulse.blind_matcher import match_blind_payout_batches

_SQL_DIR = Path(__file__).resolve().parents[1] / "sql"
_REF_ORDER_RE = re.compile(r"\bORD-\d{4,8}\b")


def apply_sql_views(conn: sqlite3.Connection) -> None:
    """Create CTE/window reconciliation views and executive KPI marts."""
    for fname in ("02_reconcile.sql", "03_marts.sql"):
        conn.executescript((_SQL_DIR / fname).read_text(encoding="utf-8"))


def resolve_fuzzy_splits(
    conn: sqlite3.Connection,
    blind_collisions_out: list[dict[str, Any]] | None = None,
) -> int:
    """Resolve split bank payout legs lacking gateway_txn_id and exact order_id links.

    1) Uses explicit ORD-xxxx batch note matching where present (`NOTE_REF_SPLIT_SUM`).
    2) Falls back to blind integer-paise subset-sum matching for orphan payouts lacking
       any order reference (`BLIND_SUBSET_SUM`), quarantining collisions safely.
    """
    unmatched_txns = conn.execute(
        """
        SELECT gateway_txn_id, order_id, gw_net_paise, event_epoch
        FROM vw_three_way_recon
        WHERE recon_status = 'UNSETTLED_CAPTURE'
        """
    ).fetchall()
    if not unmatched_txns:
        return 0

    orphan_bank_legs = conn.execute(
        """
        SELECT s.settlement_id, s.order_id, s.settled_paise, s.payout_leg_note, s.settled_epoch, s.settled_ts_utc
        FROM stg_bank_settlements s
        LEFT JOIN stg_gateway_events g1 ON g1.gateway_txn_id = s.gateway_txn_id
        LEFT JOIN stg_gateway_events g2 ON g2.order_id = s.order_id
        WHERE (s.gateway_txn_id IS NULL OR TRIM(s.gateway_txn_id) = '')
          AND g1.gateway_txn_id IS NULL
          AND g2.order_id IS NULL
        """
    ).fetchall()
    if not orphan_bank_legs:
        return 0

    by_ref: dict[str, list[tuple[str, str, int, str, int, str]]] = defaultdict(list)
    blind_legs: list[tuple[str, str, int, str, int, str]] = []
    for row in orphan_bank_legs:
        note = row[3] or ""
        m = _REF_ORDER_RE.search(note)
        if m:
            by_ref[m.group(0)].append(row)
        else:
            blind_legs.append(row)

    matched_inserts = []
    still_unmatched = []
    for gw_txn_id, order_id, net_paise, evt_epoch in unmatched_txns:
        legs = by_ref.get(order_id, [])
        if not legs:
            still_unmatched.append((gw_txn_id, order_id, net_paise, evt_epoch))
            continue
        valid_legs = [lg for lg in legs if (evt_epoch - 3600) <= lg[4] <= (evt_epoch + 10 * 86400)]
        if not valid_legs:
            still_unmatched.append((gw_txn_id, order_id, net_paise, evt_epoch))
            continue
        sum_paise = sum(lg[2] for lg in valid_legs)
        if abs(sum_paise - net_paise) <= 100:
            last_leg = max(valid_legs, key=lambda x: x[4])
            matched_inserts.append((
                gw_txn_id,
                order_id,
                ",".join(lg[0] for lg in valid_legs),
                sum_paise,
                last_leg[4],
                last_leg[5],
                "NOTE_REF_SPLIT_SUM",
            ))
        else:
            still_unmatched.append((gw_txn_id, order_id, net_paise, evt_epoch))

    # Stage 2b: blind integer-paise subset-sum fallback ONLY for orphan legs without ORD-* notes
    if blind_legs and still_unmatched:
        tx_by_oid = {
            order_id: (gw_txn_id, order_id, net_paise, evt_epoch)
            for gw_txn_id, order_id, net_paise, evt_epoch in still_unmatched
        }
        leg_by_id = {lg[0]: lg for lg in blind_legs}
        open_caps = [
            {
                "order_id": oid,
                "gateway_txn_id": gtid,
                "net_paise": int(npaise),
                "created_at": datetime.fromtimestamp(int(ep), tz=timezone.utc).isoformat(),
            }
            for gtid, oid, npaise, ep in still_unmatched
        ]
        blind_payouts = [
            {
                "payout_id": lg[0],
                "net_paise": int(lg[2]),
                "settled_at": datetime.fromtimestamp(int(lg[4]), tz=timezone.utc).isoformat(),
            }
            for lg in blind_legs
        ]
        blind_res = match_blind_payout_batches(open_caps, blind_payouts, window_hours=240.0, max_subset_size=3)
        for mlink in blind_res["matched_links"]:
            pid = mlink["payout_id"]
            lg = leg_by_id.get(pid)
            if not lg:
                continue
            for oid in mlink["order_ids"]:
                if oid in tx_by_oid:
                    gtid, _, npaise, _ = tx_by_oid[oid]
                    matched_inserts.append((
                        gtid,
                        oid,
                        pid,
                        int(npaise),
                        lg[4],
                        lg[5],
                        "BLIND_SUBSET_SUM",
                    ))
        if blind_collisions_out is not None:
            for col in blind_res["collisions"]:
                blind_collisions_out.append({
                    "category": "AMBIGUOUS_SUBSET_COLLISION",
                    "order_id": ",".join(col["candidate_subset_sets"][0]) if col.get("candidate_subset_sets") else col["payout_id"],
                    "gateway_txn_id": col["payout_id"],
                    "payment_method": "unknown_blind_payout",
                    "event_date_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                    "exposure_paise": int(col["target_paise"]),
                    "exposure_inr": round(int(col["target_paise"]) / 100.0, 2),
                    "details": f"ambiguous subsets={col.get('candidate_subset_sets')}",
                })

    if matched_inserts:
        conn.executemany(
            """INSERT OR REPLACE INTO recon_fuzzy_matches
            (gateway_txn_id, order_id, matched_settlement_ids, matched_paise, settled_epoch, settled_ts_utc, match_rule)
            VALUES (?, ?, ?, ?, ?, ?, ?)""",
            matched_inserts,
        )
        conn.commit()
    return len(matched_inserts)


def run_reconciliation(db_path: str | Path) -> dict[str, Any]:
    """Run full 2-stage reconciliation (SQL CTE views -> Fuzzy/Blind Split Solver -> Final Summary)."""
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        # Stage 1: build SQL views first (against empty recon_fuzzy_matches)
        for v in ("mart_leakage_by_method", "mart_daily_recon_health", "vw_fee_slippage", "vw_duplicate_captures", "vw_three_way_recon", "vw_orphan_refunds"):
            conn.execute(f"DROP VIEW IF EXISTS {v}")
        conn.execute("DELETE FROM recon_fuzzy_matches")
        apply_sql_views(conn)

        # Stage 2: resolve batch-tagged & blind subset split settlements in Python and commit
        blind_collisions: list[dict[str, Any]] = []
        fuzzy_resolved = resolve_fuzzy_splits(conn, blind_collisions_out=blind_collisions)

        # Collect unified exception list
        exceptions: list[dict[str, Any]] = list(blind_collisions)

        three_way_exc = conn.execute(
            """
            SELECT recon_status AS category, order_id, gateway_txn_id, payment_method,
                   event_date_utc, exposure_paise, settlement_lag_hours, settlement_legs
            FROM vw_three_way_recon
            WHERE recon_status NOT IN ('MATCHED', 'MATCHED_SPLIT')
            """
        ).fetchall()
        for r in three_way_exc:
            exceptions.append({
                "category": r["category"],
                "order_id": r["order_id"],
                "gateway_txn_id": r["gateway_txn_id"],
                "payment_method": r["payment_method"],
                "event_date_utc": r["event_date_utc"],
                "exposure_paise": int(r["exposure_paise"]),
                "exposure_inr": round(int(r["exposure_paise"]) / 100.0, 2),
                "details": f"lag_h={r['settlement_lag_hours']} legs={r['settlement_legs']}",
            })

        dup_exc = conn.execute(
            """
            SELECT exception_category AS category, order_id, gateway_txn_id, payment_method,
                   event_date_utc, gross_paise AS exposure_paise, capture_seq
            FROM vw_duplicate_captures
            """
        ).fetchall()
        for r in dup_exc:
            exceptions.append({
                "category": r["category"],
                "order_id": r["order_id"],
                "gateway_txn_id": r["gateway_txn_id"],
                "payment_method": r["payment_method"],
                "event_date_utc": r["event_date_utc"],
                "exposure_paise": int(r["exposure_paise"]),
                "exposure_inr": round(int(r["exposure_paise"]) / 100.0, 2),
                "details": f"duplicate capture seq #{r['capture_seq']}",
            })

        fee_exc = conn.execute(
            """
            SELECT exception_category AS category, order_id, gateway_txn_id, payment_method,
                   event_date_utc, fee_overcharge_paise AS exposure_paise,
                   contracted_bps, actual_fee_bps
            FROM vw_fee_slippage
            """
        ).fetchall()
        for r in fee_exc:
            exceptions.append({
                "category": r["category"],
                "order_id": r["order_id"],
                "gateway_txn_id": r["gateway_txn_id"],
                "payment_method": r["payment_method"],
                "event_date_utc": r["event_date_utc"],
                "exposure_paise": int(r["exposure_paise"]),
                "exposure_inr": round(int(r["exposure_paise"]) / 100.0, 2),
                "details": f"contracted={r['contracted_bps']}bps actual={r['actual_fee_bps']}bps",
            })

        ref_exc = conn.execute(
            """
            SELECT exception_category AS category, order_id, gateway_txn_id, payment_method,
                   event_date_utc, exposure_paise
            FROM vw_orphan_refunds
            """
        ).fetchall()
        for r in ref_exc:
            exceptions.append({
                "category": r["category"],
                "order_id": r["order_id"],
                "gateway_txn_id": r["gateway_txn_id"],
                "payment_method": r["payment_method"],
                "event_date_utc": r["event_date_utc"],
                "exposure_paise": int(r["exposure_paise"]),
                "exposure_inr": round(int(r["exposure_paise"]) / 100.0, 2),
                "details": "OMS refund without gateway refund event",
            })

        counts = conn.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM stg_oms_orders) AS oms_orders,
                (SELECT COUNT(*) FROM stg_gateway_events) AS gw_events,
                (SELECT COUNT(*) FROM stg_bank_settlements) AS bank_legs,
                (SELECT COUNT(*) FROM stg_quarantine) AS quarantined,
                (SELECT COUNT(*) FROM vw_three_way_recon WHERE recon_status = 'MATCHED_SPLIT') AS split_resolved,
                (SELECT COUNT(*) FROM (SELECT order_id FROM stg_oms_orders UNION SELECT order_id FROM stg_gateway_events)) AS distinct_orders,
                (SELECT COALESCE(SUM(gw_gross_paise), 0) FROM vw_three_way_recon) AS gross_paise
            """
        ).fetchone()

        by_cat: dict[str, dict[str, Any]] = {}
        total_leak_paise = 0
        for e in exceptions:
            c = e["category"]
            if c not in by_cat:
                by_cat[c] = {"count": 0, "exposure_paise": 0, "exposure_inr": 0.0}
            by_cat[c]["count"] += 1
            by_cat[c]["exposure_paise"] += e["exposure_paise"]
            by_cat[c]["exposure_inr"] = round(by_cat[c]["exposure_paise"] / 100.0, 2)
            total_leak_paise += e["exposure_paise"]

        return {
            "counts": dict(counts),
            "fuzzy_resolved": fuzzy_resolved,
            "exceptions_total": len(exceptions),
            "by_category": by_cat,
            "total_leakage_paise": total_leak_paise,
            "total_leakage_inr": round(total_leak_paise / 100.0, 2),
            "exceptions": exceptions,
        }
    finally:
        conn.close()
