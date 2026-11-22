"""CLI entrypoint for LedgerPulse (`python -m ledgerpulse generate|reconcile`)."""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ledgerpulse.anomaly import detect_drift_alerts
from ledgerpulse.data_gen import generate_synthetic_feeds
from ledgerpulse.ingest import ingest_feeds
from ledgerpulse.matcher import run_reconciliation
from ledgerpulse.security import sanitize_csv_cell


def write_outputs(out_dir: Path, recon: dict, alerts: list[dict]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    exc_csv = out_dir / "exceptions_queue.csv"
    fieldnames = ["category", "order_id", "gateway_txn_id", "payment_method", "event_date_utc", "exposure_paise", "exposure_inr", "details"]
    with exc_csv.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fieldnames)
        w.writeheader()
        for row in recon["exceptions"]:
            w.writerow({k: sanitize_csv_cell(row.get(k)) for k in fieldnames})

    summary_payload = {
        "counts": recon["counts"],
        "fuzzy_resolved": recon["fuzzy_resolved"],
        "exceptions_total": recon["exceptions_total"],
        "by_category": recon["by_category"],
        "total_leakage_inr": recon["total_leakage_inr"],
        "drift_alerts": alerts,
    }
    (out_dir / "summary.json").write_text(json.dumps(summary_payload, indent=2), encoding="utf-8")

    md_lines = [
        "# LedgerPulse Reconciliation Incident Brief",
        "",
        f"- **Orders Processed:** {recon['counts']['oms_orders']:,}",
        f"- **Split Settlements Auto-Resolved:** {recon['counts']['split_resolved']} (including {recon['fuzzy_resolved']} fuzzy batch splits)",
        f"- **Exceptions Flagged:** {recon['exceptions_total']:,}",
        f"- **Total Quantified Leakage:** INR {recon['total_leakage_inr']:,.2f}",
        "",
        "## Root-Cause Breakdown",
        "| Category | Count | Exposure (INR) |",
        "|---|---:|---:|",
    ]
    for cat, stats in sorted(recon["by_category"].items()):
        md_lines.append(f"| {cat} | {stats['count']:,} | {stats['exposure_inr']:,.2f} |")
    if alerts:
        md_lines.extend(["", "## Statistical Drift Alerts"])
        for a in alerts:
            md_lines.append(f"- **[{a['severity']}]** {a['summary']}")
    (out_dir / "executive_incident_brief.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="LedgerPulse 3-Way Reconciliation CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_gen = sub.add_parser("generate", help="Generate synthetic 90-day dirty CSV/JSONL feeds")
    p_gen.add_argument("--out-dir", default="data_runtime/demo")
    p_gen.add_argument("--orders", type=int, default=12000)
    p_gen.add_argument("--seed", type=int, default=42)

    p_rec = sub.add_parser("reconcile", help="Ingest feeds and execute 3-way SQL + fuzzy reconciliation")
    p_rec.add_argument("--data-dir", default="data_runtime/demo")
    p_rec.add_argument("--db", default="data_runtime/demo/ledgerpulse.db")

    args = parser.parse_args()
    if args.cmd == "generate":
        res = generate_synthetic_feeds(args.out_dir, num_orders=args.orders, seed=args.seed)
        print(json.dumps(res, indent=2))
        return 0

    data_dir = Path(args.data_dir)
    ingest_stats = ingest_feeds(
        args.db,
        oms_csv_path=data_dir / "oms_orders.csv",
        gateway_jsonl_path=data_dir / "gateway_events.jsonl",
        bank_csv_path=data_dir / "bank_settlements.csv",
    )
    recon = run_reconciliation(args.db)
    alerts = detect_drift_alerts(args.db)
    write_outputs(data_dir, recon, alerts)
    print(json.dumps({"ingest": ingest_stats, "exceptions_total": recon["exceptions_total"], "total_leakage_inr": recon["total_leakage_inr"], "alerts": len(alerts)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
