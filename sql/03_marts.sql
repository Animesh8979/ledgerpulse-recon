-- sql/03_marts.sql
-- Executive daily KPI and payment-method leakage summary marts.

CREATE VIEW mart_daily_recon_health AS
WITH daily_base AS (
    SELECT
        event_date_utc,
        COUNT(*) AS total_txns,
        SUM(gw_gross_paise) AS gross_paise,
        SUM(gw_net_paise) AS expected_net_paise,
        SUM(settled_paise) AS settled_paise,
        SUM(CASE WHEN recon_status NOT IN ('MATCHED', 'MATCHED_SPLIT') THEN 1 ELSE 0 END) AS exception_txns,
        SUM(CASE WHEN recon_status = 'SLA_BREACH_T2' THEN 1 ELSE 0 END) AS sla_breach_txns,
        SUM(exposure_paise) AS direct_exposure_paise,
        AVG(settlement_lag_hours) AS avg_lag_hours,
        MAX(settlement_lag_hours) AS max_lag_hours,
        AVG(ROUND(gw_fee_paise * 10000.0 / NULLIF(gw_gross_paise, 0), 2)) AS avg_effective_fee_bps
    FROM vw_three_way_recon
    GROUP BY event_date_utc
),
daily_slip AS (
    SELECT
        event_date_utc,
        COUNT(*) AS fee_slippage_txns,
        SUM(fee_overcharge_paise) AS fee_overcharge_paise
    FROM vw_fee_slippage
    GROUP BY event_date_utc
),
daily_dups AS (
    SELECT
        event_date_utc,
        COUNT(*) AS dup_txns,
        SUM(gross_paise) AS dup_exposure_paise
    FROM vw_duplicate_captures
    GROUP BY event_date_utc
),
daily_refunds AS (
    SELECT
        event_date_utc,
        COUNT(*) AS orphan_refund_txns,
        SUM(exposure_paise) AS orphan_refund_paise
    FROM vw_orphan_refunds
    GROUP BY event_date_utc
)
SELECT
    b.event_date_utc,
    b.total_txns,
    b.gross_paise,
    b.expected_net_paise,
    b.settled_paise,
    b.exception_txns,
    b.sla_breach_txns,
    COALESCE(s.fee_slippage_txns, 0) AS fee_slippage_txns,
    COALESCE(d.dup_txns, 0) AS dup_txns,
    COALESCE(r.orphan_refund_txns, 0) AS orphan_refund_txns,
    ROUND(100.0 * b.exception_txns / NULLIF(b.total_txns, 0), 2) AS exception_rate_pct,
    ROUND(COALESCE(b.avg_lag_hours, 0), 2) AS avg_lag_hours,
    ROUND(COALESCE(b.max_lag_hours, 0), 2) AS max_lag_hours,
    ROUND(COALESCE(b.avg_effective_fee_bps, 0), 2) AS avg_effective_fee_bps,
    (b.direct_exposure_paise + COALESCE(s.fee_overcharge_paise, 0) + COALESCE(d.dup_exposure_paise, 0) + COALESCE(r.orphan_refund_paise, 0)) AS total_leakage_paise
FROM daily_base b
LEFT JOIN daily_slip s ON s.event_date_utc = b.event_date_utc
LEFT JOIN daily_dups d ON d.event_date_utc = b.event_date_utc
LEFT JOIN daily_refunds r ON r.event_date_utc = b.event_date_utc
ORDER BY b.event_date_utc ASC;

CREATE VIEW mart_leakage_by_method AS
SELECT
    r.payment_method,
    COUNT(*) AS total_txns,
    SUM(r.gw_gross_paise) AS gross_paise,
    SUM(r.exposure_paise) AS three_way_exposure_paise,
    ROUND(AVG(r.settlement_lag_hours), 2) AS avg_settlement_hours,
    ROUND(AVG(r.gw_fee_paise * 10000.0 / NULLIF(r.gw_gross_paise, 0)), 2) AS avg_actual_bps,
    m.contracted_bps
FROM vw_three_way_recon r
LEFT JOIN dim_contracted_mdr m ON m.payment_method = r.payment_method
GROUP BY r.payment_method
ORDER BY three_way_exposure_paise DESC;
