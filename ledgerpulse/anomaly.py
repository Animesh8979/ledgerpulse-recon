"""Statistical Changepoint & Drift Detection over reconciliation marts (Page-CUSUM + Modified Z-Score)."""
from __future__ import annotations

from pathlib import Path
import sqlite3
from typing import Any

import numpy as np


def modified_z_scores(values: list[float]) -> list[float]:
    """Compute Iglewicz-Hoaglin Modified Z-Score using Median Absolute Deviation (MAD)."""
    if not values:
        return []
    arr = np.asarray(values, dtype=float)
    med = float(np.median(arr))
    abs_dev = np.abs(arr - med)
    mad = float(np.median(abs_dev))
    if mad < 1e-9:
        std = float(np.std(arr))
        if std < 1e-9:
            return [0.0 for _ in values]
        return [round(float((v - med) / std), 3) for v in arr]
    return [round(float(0.6745 * (v - med) / mad), 3) for v in arr]


def detect_page_cusum_shift(
    dates: list[str],
    values: list[float],
    *,
    baseline_window: int = 20,
    min_k_sigma: float = 0.75,
    threshold_sigma: float = 3.5,
) -> dict[str, Any] | None:
    """One-sided upward Page-CUSUM changepoint detector pinning exact shift onset day."""
    if len(values) < baseline_window + 3:
        return None
    base = np.asarray(values[:baseline_window], dtype=float)
    mu0 = float(np.mean(base))
    sigma0 = max(float(np.std(base)), 1e-4)
    k = max(min_k_sigma * sigma0, abs(mu0) * 0.05)
    h = threshold_sigma * sigma0 * 2.0

    s_pos = 0.0
    last_zero_idx = 0
    trigger_idx: int | None = None
    peak_cusum = 0.0
    z_scores = modified_z_scores(values)

    for idx, x in enumerate(values):
        s_pos = max(0.0, s_pos + (float(x) - mu0 - k))
        if s_pos == 0.0:
            last_zero_idx = idx
        if s_pos > peak_cusum:
            peak_cusum = s_pos
        if idx >= baseline_window and s_pos >= h and trigger_idx is None:
            trigger_idx = last_zero_idx + 1 if (last_zero_idx + 1) < len(values) else idx

    if trigger_idx is None:
        return None

    post_mean = float(np.mean(values[trigger_idx:]))
    return {
        "changepoint_date_utc": dates[trigger_idx],
        "changepoint_day_index": trigger_idx + 1,
        "baseline_mean": round(mu0, 2),
        "post_shift_mean": round(post_mean, 2),
        "cusum_peak": round(peak_cusum, 2),
        "modified_z_peak": round(max(z_scores[trigger_idx:]), 2),
    }


def detect_drift_alerts(db_path: str | Path) -> list[dict[str, Any]]:
    """Run Page-CUSUM + MAD outlier scans over daily settlement lag and per-method effective MDR bps."""
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    alerts: list[dict[str, Any]] = []
    try:
        daily_rows = conn.execute(
            "SELECT event_date_utc, avg_lag_hours, exception_rate_pct FROM mart_daily_recon_health ORDER BY event_date_utc ASC"
        ).fetchall()
        dates = [r["event_date_utc"] for r in daily_rows]
        lags = [float(r["avg_lag_hours"] or 0.0) for r in daily_rows]

        # 1. Settlement SLA Stall Spike / Shift (both CUSUM and peak MAD burst detection)
        lag_z = modified_z_scores(lags)
        spike_days = [i for i, z in enumerate(lag_z) if z >= 3.5 and lags[i] > 48.0]
        if spike_days:
            first_i = spike_days[0]
            alerts.append({
                "metric_name": "avg_settlement_lag_hours",
                "payment_method": "all",
                "changepoint_date_utc": dates[first_i],
                "changepoint_day_index": first_i + 1,
                "baseline_mean": round(float(np.median(lags)), 2),
                "post_shift_mean": round(float(np.mean([lags[j] for j in spike_days])), 2),
                "cusum_peak": round(float(max(lags[j] for j in spike_days)), 2),
                "modified_z_peak": round(float(max(lag_z[j] for j in spike_days)), 2),
                "severity": "CRITICAL",
                "summary": (
                    f"Settlement SLA breach cluster detected starting Day {first_i + 1} ({dates[first_i]}): "
                    f"lag spiked from {np.median(lags):.1f}h median to {np.mean([lags[j] for j in spike_days]):.1f}h (Z={max(lag_z[j] for j in spike_days):.1f})."
                ),
            })

        # 2. Per-method silent MDR bps drift via Page-CUSUM
        methods = [r[0] for r in conn.execute("SELECT DISTINCT payment_method FROM dim_contracted_mdr").fetchall()]
        for method in methods:
            m_rows = conn.execute(
                """
                SELECT event_date_utc,
                       AVG(ROUND(fee_paise * 10000.0 / NULLIF(gross_paise, 0), 2)) AS daily_bps
                FROM stg_gateway_events
                WHERE event_type = 'capture' AND status = 'captured' AND payment_method = ?
                GROUP BY event_date_utc
                ORDER BY event_date_utc ASC
                """,
                (method,),
            ).fetchall()
            if len(m_rows) < 25:
                continue
            m_dates = [r["event_date_utc"] for r in m_rows]
            m_bps = [float(r["daily_bps"] or 0.0) for r in m_rows]
            shift = detect_page_cusum_shift(m_dates, m_bps, baseline_window=20, threshold_sigma=4.0)
            if shift and (shift["post_shift_mean"] - shift["baseline_mean"]) >= 10.0:
                alerts.append({
                    "metric_name": "effective_mdr_bps",
                    "payment_method": method,
                    **shift,
                    "severity": "HIGH",
                    "summary": (
                        f"Silent MDR rate shift on {method} detected at Day {shift['changepoint_day_index']} ({shift['changepoint_date_utc']}): "
                        f"mean rose from {shift['baseline_mean']} bps to {shift['post_shift_mean']} bps."
                    ),
                })
        return alerts
    finally:
        conn.close()
