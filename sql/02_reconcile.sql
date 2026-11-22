-- sql/02_reconcile.sql
-- Pure ANSI-SQL CTE + Window Function 3-way reconciliation views.

-- 1. Identify duplicate captures per order_id using ROW_NUMBER() windowing
CREATE VIEW vw_duplicate_captures AS
WITH ranked_captures AS (
    SELECT
        event_id,
        gateway_txn_id,
        order_id,
        payment_method,
        gross_paise,
        fee_paise,
        tax_paise,
        net_paise,
        event_ts_utc,
        event_epoch,
        event_date_utc,
        ROW_NUMBER() OVER (
            PARTITION BY order_id
            ORDER BY event_epoch ASC, gateway_txn_id ASC
        ) AS capture_seq,
        COUNT(*) OVER (PARTITION BY order_id) AS total_captures_for_order
    FROM stg_gateway_events
    WHERE event_type = 'capture' AND status = 'captured'
)
SELECT
    order_id,
    gateway_txn_id,
    payment_method,
    gross_paise,
    net_paise,
    event_ts_utc,
    event_epoch,
    event_date_utc,
    capture_seq,
    total_captures_for_order,
    'DUPLICATE_CAPTURE' AS exception_category
FROM ranked_captures
WHERE capture_seq > 1;

-- 2. Primary 3-way reconciliation view joining Gateway Primary Captures <-> OMS <-> Aggregated Bank Payouts (+ Fuzzy Matches)
CREATE VIEW vw_three_way_recon AS
WITH primary_captures AS (
    SELECT
        event_id,
        gateway_txn_id,
        order_id,
        payment_method,
        gross_paise,
        fee_paise,
        tax_paise,
        net_paise,
        event_ts_utc,
        event_epoch,
        event_date_utc,
        ROW_NUMBER() OVER (
            PARTITION BY order_id
            ORDER BY event_epoch ASC, gateway_txn_id ASC
        ) AS capture_seq
    FROM stg_gateway_events
    WHERE event_type = 'capture' AND status = 'captured'
),
gw_primary AS (
    SELECT * FROM primary_captures WHERE capture_seq = 1
),
bank_by_txn AS (
    SELECT
        gateway_txn_id,
        COUNT(*) AS leg_count,
        SUM(settled_paise) AS txn_settled_paise,
        MAX(settled_epoch) AS txn_settled_epoch,
        MAX(settled_ts_utc) AS txn_settled_ts_utc
    FROM stg_bank_settlements
    WHERE gateway_txn_id IS NOT NULL AND TRIM(gateway_txn_id) != ''
    GROUP BY gateway_txn_id
),
bank_by_order AS (
    SELECT
        order_id,
        COUNT(*) AS leg_count,
        SUM(settled_paise) AS order_settled_paise,
        MAX(settled_epoch) AS order_settled_epoch,
        MAX(settled_ts_utc) AS order_settled_ts_utc
    FROM stg_bank_settlements
    GROUP BY order_id
),
resolved AS (
    SELECT
        g.gateway_txn_id,
        g.order_id,
        g.payment_method,
        g.event_date_utc,
        g.event_ts_utc,
        g.event_epoch,
        g.gross_paise AS gw_gross_paise,
        g.fee_paise AS gw_fee_paise,
        g.tax_paise AS gw_tax_paise,
        g.net_paise AS gw_net_paise,
        o.order_id AS oms_order_id,
        o.oms_status,
        o.gross_paise AS oms_gross_paise,
        COALESCE(
            f.matched_paise,
            bt.txn_settled_paise,
            bo.order_settled_paise,
            0
        ) AS settled_paise,
        COALESCE(
            f.settled_epoch,
            bt.txn_settled_epoch,
            bo.order_settled_epoch
        ) AS settled_epoch,
        COALESCE(
            f.settled_ts_utc,
            bt.txn_settled_ts_utc,
            bo.order_settled_ts_utc
        ) AS settled_ts_utc,
        CASE
            WHEN f.gateway_txn_id IS NOT NULL THEN 2
            WHEN bt.leg_count IS NOT NULL THEN bt.leg_count
            WHEN bo.leg_count IS NOT NULL THEN bo.leg_count
            ELSE 0
        END AS settlement_legs,
        CASE
            WHEN f.gateway_txn_id IS NOT NULL THEN 1
            ELSE 0
        END AS resolved_via_fuzzy
    FROM gw_primary g
    LEFT JOIN stg_oms_orders o ON o.order_id = g.order_id
    LEFT JOIN recon_fuzzy_matches f ON f.gateway_txn_id = g.gateway_txn_id
    LEFT JOIN bank_by_txn bt ON bt.gateway_txn_id = g.gateway_txn_id
    LEFT JOIN bank_by_order bo ON bo.order_id = g.order_id
)
SELECT
    gateway_txn_id,
    order_id,
    payment_method,
    event_date_utc,
    event_ts_utc,
    event_epoch,
    gw_gross_paise,
    gw_fee_paise,
    gw_tax_paise,
    gw_net_paise,
    oms_order_id,
    oms_status,
    oms_gross_paise,
    settled_paise,
    settled_epoch,
    settled_ts_utc,
    settlement_legs,
    resolved_via_fuzzy,
    CASE
        WHEN settled_epoch IS NOT NULL THEN ROUND((settled_epoch - event_epoch) / 3600.0, 2)
        ELSE NULL
    END AS settlement_lag_hours,
    CASE
        WHEN oms_order_id IS NULL OR oms_status IN ('cancelled', 'abandoned') THEN 'GHOST_CAPTURE'
        WHEN settled_paise = 0 THEN 'UNSETTLED_CAPTURE'
        WHEN ABS(settled_paise - gw_net_paise) > 100 THEN 'AMOUNT_MISMATCH'
        WHEN (settled_epoch - event_epoch) > 172800 THEN 'SLA_BREACH_T2'
        WHEN resolved_via_fuzzy = 1 OR settlement_legs > 1 THEN 'MATCHED_SPLIT'
        ELSE 'MATCHED'
    END AS recon_status,
    CASE
        WHEN oms_order_id IS NULL OR oms_status IN ('cancelled', 'abandoned') THEN gw_gross_paise
        WHEN settled_paise = 0 THEN gw_net_paise
        WHEN ABS(settled_paise - gw_net_paise) > 100 THEN ABS(gw_net_paise - settled_paise)
        ELSE 0
    END AS exposure_paise
FROM resolved;

-- 3. MDR Fee Slippage audit view (audits primary captures against contracted bps)
CREATE VIEW vw_fee_slippage AS
WITH gw_ranked AS (
    SELECT
        event_id,
        gateway_txn_id,
        order_id,
        payment_method,
        event_date_utc,
        gross_paise,
        fee_paise,
        tax_paise,
        ROW_NUMBER() OVER (
            PARTITION BY order_id
            ORDER BY event_epoch ASC, gateway_txn_id ASC
        ) AS capture_seq
    FROM stg_gateway_events
    WHERE event_type = 'capture' AND status = 'captured' AND gross_paise > 0
),
gw_fee_eval AS (
    SELECT
        g.gateway_txn_id,
        g.order_id,
        g.payment_method,
        g.event_date_utc,
        g.gross_paise,
        g.fee_paise AS actual_fee_paise,
        g.tax_paise AS actual_tax_paise,
        m.contracted_bps,
        CAST(ROUND(g.gross_paise * m.contracted_bps / 10000.0) AS INTEGER) AS expected_fee_paise,
        ROUND(g.fee_paise * 10000.0 / NULLIF(g.gross_paise, 0), 2) AS actual_fee_bps
    FROM gw_ranked g
    JOIN dim_contracted_mdr m ON m.payment_method = g.payment_method
    WHERE g.capture_seq = 1
)
SELECT
    gateway_txn_id,
    order_id,
    payment_method,
    event_date_utc,
    gross_paise,
    contracted_bps,
    actual_fee_bps,
    expected_fee_paise,
    actual_fee_paise,
    (actual_fee_paise - expected_fee_paise) AS fee_overcharge_paise,
    'FEE_SLIPPAGE' AS exception_category
FROM gw_fee_eval
WHERE (actual_fee_paise - expected_fee_paise) > 100;

-- 4. Orphan Refunds: OMS records refund_paise > 0 with no matching gateway refund event
CREATE VIEW vw_orphan_refunds AS
WITH gw_refunds AS (
    SELECT
        order_id,
        SUM(gross_paise) AS gw_refund_paise
    FROM stg_gateway_events
    WHERE event_type = 'refund' AND status = 'refunded'
    GROUP BY order_id
)
SELECT
    o.order_id,
    '' AS gateway_txn_id,
    o.payment_method,
    o.order_date_utc AS event_date_utc,
    o.refund_paise AS oms_refund_paise,
    COALESCE(r.gw_refund_paise, 0) AS gw_refund_paise,
    (o.refund_paise - COALESCE(r.gw_refund_paise, 0)) AS exposure_paise,
    'ORPHAN_REFUND' AS exception_category
FROM stg_oms_orders o
LEFT JOIN gw_refunds r ON r.order_id = o.order_id
WHERE o.refund_paise > 0
  AND (o.refund_paise - COALESCE(r.gw_refund_paise, 0)) > 100;
