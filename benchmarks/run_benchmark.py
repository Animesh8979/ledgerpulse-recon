"""End-to-end 12,000-order precision, recall, F1, and changepoint latency benchmark."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from benchmarks.chart_generator import render_recon_summary_chart
from ledgerpulse.anomaly import detect_drift_alerts
from ledgerpulse.blind_matcher import evaluate_blind_subset_benchmark
from ledgerpulse.cli import write_outputs
from ledgerpulse.data_gen import generate_synthetic_feeds
from ledgerpulse.ingest import ingest_feeds
from ledgerpulse.matcher import run_reconciliation


def run_full_benchmark(out_dir: str | Path = "data_runtime/bench_run") -> dict:
    root = Path(__file__).resolve().parents[1]
    out = Path(out_dir)
    if not out.is_absolute():
        out = root / out
    out.mkdir(parents=True, exist_ok=True)
    db_path = out / "ledgerpulse.db"

    t0 = time.perf_counter()
    gen = generate_synthetic_feeds(out, num_orders=12000, days=90, seed=42)
    t_ingest_0 = time.perf_counter()
    ingest_stats = ingest_feeds(
        db_path,
        oms_csv_path=gen["oms_csv"],
        gateway_jsonl_path=gen["gateway_jsonl"],
        bank_csv_path=gen["bank_csv"],
    )
    recon = run_reconciliation(db_path)
    alerts = detect_drift_alerts(db_path)
    elapsed_sec = round(time.perf_counter() - t_ingest_0, 3)
    total_sec = round(time.perf_counter() - t0, 3)

    write_outputs(out, recon, alerts)

    manifest = json.loads(Path(gen["manifest_json"]).read_text(encoding="utf-8"))
    truth_keys = {(e["category"], e["order_id"], e.get("gateway_txn_id", "")) for e in manifest["exceptions"]}
    det_keys = {(e["category"], e["order_id"], e.get("gateway_txn_id", "")) for e in recon["exceptions"]}

    tp = len(truth_keys & det_keys)
    fp = len(det_keys - truth_keys)
    fn = len(truth_keys - det_keys)
    precision = round(tp / (tp + fp), 4) if (tp + fp) else 0.0
    recall = round(tp / (tp + fn), 4) if (tp + fn) else 0.0
    f1 = round(2 * precision * recall / (precision + recall), 4) if (precision + recall) else 0.0

    # Per-category breakdown
    all_cats = sorted({k[0] for k in truth_keys} | {k[0] for k in det_keys})
    per_category = {}
    for cat in all_cats:
        t_c = {k for k in truth_keys if k[0] == cat}
        d_c = {k for k in det_keys if k[0] == cat}
        tp_c = len(t_c & d_c)
        per_category[cat] = {
            "truth": len(t_c),
            "detected": len(d_c),
            "tp": tp_c,
            "fp": len(d_c - t_c),
            "fn": len(t_c - d_c),
            "precision": round(tp_c / len(d_c), 4) if d_c else 1.0,
            "recall": round(tp_c / len(t_c), 4) if t_c else 1.0,
        }

    mdr_alert = next((a for a in alerts if a["metric_name"] == "effective_mdr_bps" and a["payment_method"] == "card_domestic"), None)
    sla_alert = next((a for a in alerts if a["metric_name"] == "avg_settlement_lag_hours"), None)

    blind_eval = evaluate_blind_subset_benchmark(total_payouts=400, collision_rate=0.08, seed=42)

    results = {
        "orders_processed": recon["counts"]["oms_orders"],
        "distinct_orders_audited": recon["counts"].get("distinct_orders", recon["counts"]["oms_orders"]),
        "gateway_events_processed": recon["counts"]["gw_events"],
        "bank_settlements_processed": recon["counts"]["bank_legs"],
        "split_settlements_resolved": recon["counts"]["split_resolved"],
        "fuzzy_cross_midnight_resolved": recon["fuzzy_resolved"],
        "quarantined_rows": ingest_stats["quarantined"],
        "truth_exceptions": len(truth_keys),
        "detected_exceptions": len(det_keys),
        "true_positives": tp,
        "false_positives": fp,
        "false_negatives": fn,
        "precision": precision,
        "recall": recall,
        "f1_score": f1,
        "blind_subset_eval": blind_eval,
        "injected_leakage_inr": manifest["total_injected_leakage_inr"],
        "detected_leakage_inr": recon["total_leakage_inr"],
        "mdr_hike_expected_day": manifest["mdr_hike_start_day"],
        "mdr_hike_detected_day": mdr_alert["changepoint_day_index"] if mdr_alert else None,
        "sla_stall_expected_day": manifest["sla_stall_days"][0],
        "sla_stall_detected_day": sla_alert["changepoint_day_index"] if sla_alert else None,
        "ingest_reconcile_seconds": elapsed_sec,
        "end_to_end_seconds": total_sec,
        "per_category": per_category,
    }

    bench_dir = root / "benchmarks"
    (bench_dir / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")

    chart_path = render_recon_summary_chart(
        {
            "orders": results["distinct_orders_audited"],
            "leakage_inr": results["detected_leakage_inr"],
            "linked_precision": results["precision"],
            "linked_recall": results["recall"],
            "blind_precision": blind_eval["blind_precision"],
            "blind_recall": blind_eval["blind_recall"],
            "ambiguous_collisions": blind_eval["ambiguous_collisions"],
        },
        root / "docs" / "assets" / "ledgerpulse_benchmark.png",
    )
    results["chart_png"] = str(chart_path)

    md = [
        "# LedgerPulse Benchmark Results (90-Day Messy Multi-Feed Audit)",
        "",
        "| Metric | Measured Value |",
        "|---|---:|",
        f"| Distinct Orders Reconciled | {results['distinct_orders_audited']:,} |",
        f"| Gateway Webhook Events | {results['gateway_events_processed']:,} |",
        f"| Bank Settlement Rows | {results['bank_settlements_processed']:,} |",
        f"| Split Settlements Auto-Resolved | {results['split_settlements_resolved']:,} ({results['fuzzy_cross_midnight_resolved']:,} batch fuzzy splits) |",
        f"| Linked Recon Precision / Recall / F1 | {results['precision']:.4f} / {results['recall']:.4f} / {results['f1_score']:.4f} |",
        f"| Blind Subset-Sum (No ORD Ref) Precision / Recall | {blind_eval['blind_precision']:.4f} / {blind_eval['blind_recall']:.4f} ({blind_eval['ambiguous_collisions']} collisions quarantined) |",
        f"| Quantified Revenue Leakage | INR {results['detected_leakage_inr']:,.2f} |",
        f"| Silent +85 bps MDR Hike Pinpointed | Day {results['mdr_hike_detected_day']} (ground truth: Day {results['mdr_hike_expected_day']}) |",
        f"| T+5 Settlement Stall Pinpointed | Day {results['sla_stall_detected_day']} (ground truth: Day {results['sla_stall_expected_day']}) |",
        f"| Ingest + SQL + Drift Runtime | {results['ingest_reconcile_seconds']}s |",
        "",
        "## Per-Category Accuracy",
        "| Category | Truth | Detected | Precision | Recall |",
        "|---|---:|---:|---:|---:|",
    ]
    for cat, st in per_category.items():
        md.append(f"| {cat} | {st['truth']} | {st['detected']} | {st['precision']:.4f} | {st['recall']:.4f} |")
    (bench_dir / "report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", default="data_runtime/bench_run")
    args = parser.parse_args()
    res = run_full_benchmark(args.out_dir)
    print(json.dumps(res, indent=2))
