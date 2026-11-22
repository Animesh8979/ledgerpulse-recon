-- sql/01_staging.sql
-- Normalized 3-way financial reconciliation warehouse tables.
-- All monetary quantities are stored strictly as INTEGER minor units (paise = INR * 100)
-- to eliminate IEEE-754 floating-point drift across high-volume aggregates.

PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;

DROP VIEW IF EXISTS mart_leakage_by_method;
DROP VIEW IF EXISTS mart_daily_recon_health;
DROP VIEW IF EXISTS vw_fee_slippage;
DROP VIEW IF EXISTS vw_duplicate_captures;
DROP VIEW IF EXISTS vw_three_way_recon;
DROP VIEW IF EXISTS vw_orphan_refunds;

DROP TABLE IF EXISTS recon_fuzzy_matches;
DROP TABLE IF EXISTS stg_quarantine;
DROP TABLE IF EXISTS stg_bank_settlements;
DROP TABLE IF EXISTS stg_gateway_events;
DROP TABLE IF EXISTS stg_oms_orders;
DROP TABLE IF EXISTS dim_contracted_mdr;

CREATE TABLE dim_contracted_mdr (
    payment_method TEXT PRIMARY KEY,
    contracted_bps INTEGER NOT NULL,
    gst_rate_pct INTEGER NOT NULL DEFAULT 18
);

INSERT INTO dim_contracted_mdr (payment_method, contracted_bps, gst_rate_pct) VALUES
    ('upi', 50, 18),
    ('card_domestic', 200, 18),
    ('netbanking', 250, 18),
    ('wallet', 180, 18);

CREATE TABLE stg_oms_orders (
    order_id TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL,
    oms_status TEXT NOT NULL,
    payment_method TEXT NOT NULL,
    gross_paise INTEGER NOT NULL,
    refund_paise INTEGER NOT NULL DEFAULT 0,
    order_ts_utc TEXT NOT NULL,
    order_epoch INTEGER NOT NULL,
    order_date_utc TEXT NOT NULL
);

CREATE TABLE stg_gateway_events (
    event_id TEXT PRIMARY KEY,
    gateway_txn_id TEXT NOT NULL,
    order_id TEXT NOT NULL,
    event_type TEXT NOT NULL,      -- 'capture' | 'refund'
    status TEXT NOT NULL,          -- 'captured' | 'refunded' | 'failed'
    payment_method TEXT NOT NULL,
    gross_paise INTEGER NOT NULL,
    fee_paise INTEGER NOT NULL,
    tax_paise INTEGER NOT NULL,
    net_paise INTEGER NOT NULL,
    event_ts_utc TEXT NOT NULL,
    event_epoch INTEGER NOT NULL,
    event_date_utc TEXT NOT NULL
);

CREATE INDEX idx_gw_order ON stg_gateway_events(order_id);
CREATE INDEX idx_gw_txn ON stg_gateway_events(gateway_txn_id);
CREATE INDEX idx_gw_date ON stg_gateway_events(event_date_utc);

CREATE TABLE stg_bank_settlements (
    settlement_id TEXT PRIMARY KEY,
    utr TEXT NOT NULL,
    gateway_txn_id TEXT,
    order_id TEXT NOT NULL,
    settled_paise INTEGER NOT NULL,
    payout_leg_note TEXT,
    settled_ts_utc TEXT NOT NULL,
    settled_epoch INTEGER NOT NULL,
    settled_date_utc TEXT NOT NULL
);

CREATE INDEX idx_bank_txn ON stg_bank_settlements(gateway_txn_id);
CREATE INDEX idx_bank_order ON stg_bank_settlements(order_id);

CREATE TABLE stg_quarantine (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    feed_name TEXT NOT NULL,
    raw_record TEXT NOT NULL,
    reason TEXT NOT NULL
);

-- Stores multi-leg split settlements resolved via Python subset-sum fuzzy matcher
CREATE TABLE recon_fuzzy_matches (
    gateway_txn_id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL,
    matched_settlement_ids TEXT NOT NULL,
    matched_paise INTEGER NOT NULL,
    settled_epoch INTEGER NOT NULL,
    settled_ts_utc TEXT NOT NULL,
    match_rule TEXT NOT NULL
);
