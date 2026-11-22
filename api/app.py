"""FastAPI REST service exposing 3-way reconciliation marts, exception triage queues, and live batch audit."""
from __future__ import annotations

import os
from pathlib import Path
import sqlite3
import tempfile
from typing import Any, Optional

from fastapi import FastAPI, Header, HTTPException, Query, Request

from ledgerpulse.anomaly import detect_drift_alerts
from ledgerpulse.ingest import ingest_feeds
from ledgerpulse.matcher import run_reconciliation
from ledgerpulse.models import ReconciliationBatchPayload
from ledgerpulse.security import MAX_UPLOAD_ROWS, verify_api_key, verify_webhook_hmac

app = FastAPI(
    title="LedgerPulse 3-Way Reconciliation API",
    version="0.1.0",
    description="Deterministic SQL + fuzzy reconciliation API for OMS, Payment Gateway, and Bank Payout feeds.",
)


def _enforce_api_key(x_api_key: Optional[str]) -> None:
    expected = os.environ.get("LEDGERPULSE_API_KEY")
    if expected and not verify_api_key(x_api_key, expected):
        raise HTTPException(status_code=401, detail="Invalid or missing X-API-Key.")


def _resolve_db_path() -> Path:
    return Path(os.environ.get("LEDGERPULSE_DB_PATH", "data_runtime/demo/ledgerpulse.db"))


@app.get("/health")
def health() -> dict[str, Any]:
    dbp = _resolve_db_path()
    return {"status": "ok", "warehouse_exists": dbp.exists(), "db_path": str(dbp)}


@app.get("/api/v1/summary")
def get_summary(x_api_key: Optional[str] = Header(default=None)) -> dict[str, Any]:
    _enforce_api_key(x_api_key)
    dbp = _resolve_db_path()
    if not dbp.exists():
        raise HTTPException(status_code=404, detail="Reconciliation warehouse not initialized yet.")
    recon = run_reconciliation(dbp)
    alerts = detect_drift_alerts(dbp)
    conn = sqlite3.connect(str(dbp))
    conn.row_factory = sqlite3.Row
    try:
        methods = [dict(r) for r in conn.execute("SELECT * FROM mart_leakage_by_method").fetchall()]
    finally:
        conn.close()
    return {
        "counts": recon["counts"],
        "fuzzy_resolved": recon["fuzzy_resolved"],
        "exceptions_total": recon["exceptions_total"],
        "by_category": recon["by_category"],
        "total_leakage_inr": recon["total_leakage_inr"],
        "by_payment_method": methods,
        "drift_alerts_count": len(alerts),
    }


@app.get("/api/v1/exceptions")
def get_exceptions(
    category: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=2000),
    x_api_key: Optional[str] = Header(default=None),
) -> dict[str, Any]:
    _enforce_api_key(x_api_key)
    dbp = _resolve_db_path()
    if not dbp.exists():
        raise HTTPException(status_code=404, detail="Reconciliation warehouse not initialized yet.")
    recon = run_reconciliation(dbp)
    items = recon["exceptions"]
    if category:
        cat_u = category.strip().upper()
        items = [e for e in items if e["category"] == cat_u]
    return {"total_matching": len(items), "items": items[:limit]}


@app.get("/api/v1/drift-alerts")
def get_drift_alerts(x_api_key: Optional[str] = Header(default=None)) -> dict[str, Any]:
    _enforce_api_key(x_api_key)
    dbp = _resolve_db_path()
    if not dbp.exists():
        raise HTTPException(status_code=404, detail="Reconciliation warehouse not initialized yet.")
    alerts = detect_drift_alerts(dbp)
    return {"count": len(alerts), "alerts": alerts}


@app.post("/api/v1/webhooks/verify")
async def verify_gateway_webhook(
    request: Request,
    x_webhook_signature: str = Header(default=""),
) -> dict[str, Any]:
    secret = os.environ.get("LEDGERPULSE_WEBHOOK_SECRET", "")
    raw_body = await request.body()
    if not verify_webhook_hmac(raw_body, x_webhook_signature, secret):
        raise HTTPException(status_code=401, detail="Invalid HMAC-SHA256 webhook signature.")
    return {"verified": True, "bytes": len(raw_body)}


@app.post("/api/v1/reconcile/upload")
def reconcile_uploaded_batch(
    payload: ReconciliationBatchPayload,
    x_api_key: Optional[str] = Header(default=None),
) -> dict[str, Any]:
    """Ingest and run full 3-way SQL + fuzzy reconciliation on an uploaded JSON batch."""
    _enforce_api_key(x_api_key)
    total_rows = len(payload.oms_orders) + len(payload.gateway_events) + len(payload.bank_settlements)
    if total_rows > MAX_UPLOAD_ROWS:
        raise HTTPException(status_code=413, detail=f"Batch exceeds MAX_UPLOAD_ROWS={MAX_UPLOAD_ROWS}.")
    with tempfile.TemporaryDirectory() as tmp:
        tmp_db = Path(tmp) / "batch.db"
        ingest_stats = ingest_feeds(
            tmp_db,
            oms_records=[r.model_dump() for r in payload.oms_orders],
            gateway_records=[r.model_dump() for r in payload.gateway_events],
            bank_records=[r.model_dump() for r in payload.bank_settlements],
        )
        recon = run_reconciliation(tmp_db)
        return {
            "ingest": ingest_stats,
            "exceptions_total": recon["exceptions_total"],
            "total_leakage_inr": recon["total_leakage_inr"],
            "by_category": recon["by_category"],
            "exceptions": recon["exceptions"],
        }
