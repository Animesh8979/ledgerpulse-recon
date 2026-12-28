"""Exercise the local statement interface through real files and stdout."""
import csv
import io
import json
from pathlib import Path
import shutil
import subprocess

import pytest


NODE = shutil.which("node")
ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(NODE is None, reason="Node.js 20+ required for the settlement desk")


def run_node(*args):
    return subprocess.run(
        [NODE, *args], cwd=ROOT, capture_output=True, encoding="utf-8", timeout=30, check=False
    )


def test_settlement_engine():
    result = run_node("--test", "tests/settlement.test.mjs")
    assert result.returncode == 0, result.stdout + result.stderr


def test_local_statements_and_evidence(tmp_path):
    header = "order_id,reference,amount_inr"
    for source, rows in {
        "orders": "A,O1,18,1.00\nB,O2,120,2.40",
        "gateway": "A,G1,18.04,1.04\nB,G2,120,2.40",
        "bank": 'A,P1,17\nB,P2,"100.00"\nB,P3,17.59',
    }.items():
        fields = header if source == "bank" else header + ",fee_inr"
        (tmp_path / f"{source}.csv").write_text(f"{fields}\n{rows}\n", encoding="utf-8")

    command = ("workbench/settlement.mjs", str(tmp_path))
    result = run_node(*command)
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["source"] == "local" and report["unit"] == "paise"
    assert report["orderIds"] == report["flagged"] == 2
    assert report["net"] == report["balancedFlags"] == 1
    assert [b["net"] for b in report["buckets"]] == [-4, 4, 1, 0]

    result = run_node(*command, "--csv")
    assert result.returncode == 0, result.stderr
    evidence = {row["order_id"]: row for row in csv.DictReader(io.StringIO(result.stdout))}
    assert evidence["B"]["bank_refs"] == "P2 | P3"
    assert evidence["B"]["payout_gap_inr"] == "0.01"
    assert evidence["A"]["capture_gap_inr"] == "-0.04"
    assert evidence["A"]["fee_gap_inr"] == "0.04"
    assert evidence["A"]["gap_inr"] == "0.00"
    assert all(r["unresolved_gap_inr"] == "" for r in evidence.values())

    (tmp_path / "bank.csv").write_text(f"{header}\nB,P3,17.59\nB,P3,17.59", encoding="utf-8")
    result = run_node(*command, "--csv")
    assert result.returncode != 0 and not result.stdout
    assert "Repeated bank reference" in result.stderr
