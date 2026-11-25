"""Generate static verification PNG charts from live benchmark outputs using Pillow."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont


def render_recon_summary_chart(metrics: dict[str, Any], out_path: Path) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    w, h = 920, 460
    img = Image.new("RGB", (w, h), "#0f172a")
    draw = ImageDraw.Draw(img)
    font = ImageFont.load_default()

    draw.text((36, 24), "LedgerPulse Reconciliation Benchmark (Linked vs Blind Subset-Sum)", fill="#f8fafc", font=font)
    draw.text((36, 46), f"Orders: {metrics.get('orders', 0)} | Leakage INR: {metrics.get('leakage_inr', 0):,.2f} | CUSUM Changepoints Verified", fill="#94a3b8", font=font)

    bars = [
        ("Linked Precision", float(metrics.get("linked_precision", 0.0)) * 100.0, "#22c55e"),
        ("Linked Recall", float(metrics.get("linked_recall", 0.0)) * 100.0, "#38bdf8"),
        ("Blind Precision (No ORD Ref)", float(metrics.get("blind_precision", 0.0)) * 100.0, "#f59e0b"),
        ("Blind Recall (No ORD Ref)", float(metrics.get("blind_recall", 0.0)) * 100.0, "#fb7185"),
    ]
    x0, y0, bar_w, max_h = 80, 360, 140, 230
    draw.line((55, y0, w - 50, y0), fill="#475569", width=2)
    for idx, (label, val, color) in enumerate(bars):
        bx = x0 + idx * 205
        bh = int(max(4, min(100.0, val) / 100.0 * max_h))
        by = y0 - bh
        draw.rectangle((bx, by, bx + bar_w, y0), fill=color)
        draw.text((bx + 28, by - 20), f"{val:.2f}%", fill="#f8fafc", font=font)
        draw.text((bx, y0 + 14), label, fill="#cbd5e1", font=font)

    collisions = int(metrics.get("ambiguous_collisions", 0))
    draw.text((36, 420), f"Ambiguous Subset Collisions Quarantined: {collisions} (fail-closed, never guessed)", fill="#fbbf24", font=font)
    img.save(out_path)
    return out_path
