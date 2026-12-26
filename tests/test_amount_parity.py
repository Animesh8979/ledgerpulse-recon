"""Protect both the feed boundary and monetary accuracy of the synthetic audit."""
from collections import Counter
import json
from unittest.mock import Mock
import pytest
from ledgerpulse.data_gen import _fmt_money_dirty, generate_synthetic_feeds
from ledgerpulse.ingest import ingest_feeds, parse_amount_to_paise
from ledgerpulse.matcher import run_reconciliation


@pytest.mark.parametrize("style", range(4))
def test_every_paisa_round_trips(style):
    rng = Mock()
    rng.randint.return_value = style
    for value in range(149900, 150000):
        assert parse_amount_to_paise(_fmt_money_dirty(value, rng)) == value


def keyed_amounts(rows):
    return Counter((r["category"], r["order_id"], r.get("gateway_txn_id", ""),
                    r["exposure_paise"]) for r in rows)


@pytest.mark.parametrize("seed", [42, 17])
def test_reconcile_each_amount(tmp_path, seed):
    feeds = generate_synthetic_feeds(tmp_path, num_orders=12000, days=90, seed=seed)
    db = tmp_path / "audit.db"
    ingest_feeds(db, oms_csv_path=feeds["oms_csv"],
                 gateway_jsonl_path=feeds["gateway_jsonl"], bank_csv_path=feeds["bank_csv"])
    result = run_reconciliation(db)
    with open(feeds["manifest_json"], encoding="utf8") as f:
        expected = json.load(f)
    assert keyed_amounts(result["exceptions"]) == keyed_amounts(expected["exceptions"])
    assert result["total_leakage_paise"] == expected["total_injected_leakage_paise"]

