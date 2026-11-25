# LedgerPulse Benchmark Results (90-Day Messy Multi-Feed Audit)

| Metric | Measured Value |
|---|---:|
| Distinct Orders Reconciled | 12,000 |
| Gateway Webhook Events | 12,070 |
| Bank Settlement Rows | 12,232 |
| Split Settlements Auto-Resolved | 246 (128 batch fuzzy splits) |
| Linked Recon Precision / Recall / F1 | 1.0000 / 1.0000 / 1.0000 |
| Blind Subset-Sum (No ORD Ref) Precision / Recall | 1.0000 / 0.8350 (66 collisions quarantined) |
| Quantified Revenue Leakage | INR 1,592,482.21 |
| Silent +85 bps MDR Hike Pinpointed | Day 61 (ground truth: Day 61) |
| T+5 Settlement Stall Pinpointed | Day 74 (ground truth: Day 74) |
| Ingest + SQL + Drift Runtime | 5.581s |

## Per-Category Accuracy
| Category | Truth | Detected | Precision | Recall |
|---|---:|---:|---:|---:|
| AMOUNT_MISMATCH | 65 | 65 | 1.0000 | 1.0000 |
| DUPLICATE_CAPTURE | 70 | 70 | 1.0000 | 1.0000 |
| FEE_SLIPPAGE | 1841 | 1841 | 1.0000 | 1.0000 |
| GHOST_CAPTURE | 89 | 89 | 1.0000 | 1.0000 |
| ORPHAN_REFUND | 93 | 93 | 1.0000 | 1.0000 |
| SLA_BREACH_T2 | 392 | 392 | 1.0000 | 1.0000 |
| UNSETTLED_CAPTURE | 84 | 84 | 1.0000 | 1.0000 |
