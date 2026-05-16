-- pikachu_v2 Optimized Schema
-- Optimized for quant analytics: time-series market data, signals, risk, macro
-- MariaDB 10.6+ with InnoDB
-- Run: mysql -u root -p < pikachu_v2_schema.sql

CREATE DATABASE IF NOT EXISTS pikachu_v2
    DEFAULT CHARACTER SET utf8mb4
    DEFAULT COLLATE utf8mb4_unicode_ci;

USE pikachu_v2;

-- ============================================================================
-- MARKET DATA: Daily OHLCV (optimized for time-series queries)
-- ============================================================================
CREATE TABLE IF NOT EXISTS daily_prices (
    id            BIGINT UNSIGNED AUTO_INCREMENT,
    symbol       VARCHAR(20) NOT NULL,
    field        VARCHAR(20) NOT NULL DEFAULT 'OHLC',
    trade_date   DATE NOT NULL,
    open_price   NUMERIC(18,8) SIGNED NULL,
    high_price   NUMERIC(18,8) SIGNED NULL,
    low_price    NUMERIC(18,8) SIGNED NULL,
    close_price  NUMERIC(18,8) SIGNED NULL,
    sett_price   NUMERIC(18,8) SIGNED NULL,
    volume        BIGINT SIGNED NULL,
    open_interest BIGINT SIGNED NULL,
    created_at   TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,

    PRIMARY KEY (id),
    UNIQUE KEY     uk_symbol_field_date (symbol, field, trade_date),

    -- Optimized composite index for time-series queries:
    -- SELECT * FROM daily_prices WHERE symbol = ? AND trade_date BETWEEN ? AND ?
    INDEX idx_symbol_date (symbol, trade_date),

    -- Index for multi-symbol queries (batch load):
    INDEX idx_date (trade_date)
) ENGINE=InnoDB
  PARTITION BY RANGE (YEAR(trade_date) * 100 + MONTH(trade_date)) (
    PARTITION p2020 VALUES LESS THAN (202101),
    PARTITION p2021 VALUES LESS THAN (202201),
    PARTITION p2022 VALUES LESS THAN (202301),
    PARTITION p2023 VALUES LESS THAN (202401),
    PARTITION p2024 VALUES LESS THAN (202501),
    PARTITION p2025 VALUES LESS THAN (202601),
    PARTITION p2026 VALUES LESS THAN (202701),
    PARTITION p_future VALUES LESS THAN MAXVALUE
);

-- ============================================================================
-- MARKET DATA: Minute OHLCV
-- ============================================================================
CREATE TABLE IF NOT EXISTS minute_prices (
    id            BIGINT UNSIGNED AUTO_INCREMENT,
    symbol        VARCHAR(20) NOT NULL,
    field        VARCHAR(20) NOT NULL DEFAULT 'OHLC',
    trade_time   TIMESTAMPTZ NOT NULL,
    open_price   NUMERIC(18,8) SIGNED NULL,
    high_price   NUMERIC(18,8) SIGNED NULL,
    low_price    NUMERIC(18,8) SIGNED NULL,
    close_price  NUMERIC(18,8) SIGNED NULL,
    sett_price   NUMERIC(18,8) SIGNED NULL,
    volume        BIGINT SIGNED NULL,
    created_at   TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,

    PRIMARY KEY (id),
    UNIQUE KEY     uk_symbol_field_time (symbol, field, trade_time),

    -- Partition by symbol + time for fast lookups
    INDEX idx_symbol_time (symbol, trade_time),

    -- Partition pruning for date-range queries
    INDEX idx_time (trade_time)
) ENGINE=InnoDB;

-- ============================================================================
-- SIGNALS: Core signal tracking (quant trading signals)
-- ============================================================================
CREATE TABLE IF NOT EXISTS signals (
    signal_id     VARCHAR(36) PRIMARY KEY,
    timestamp     TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    asset        VARCHAR(20) NOT NULL,
    direction    VARCHAR(10) NOT NULL,           -- 'long' | 'short' | 'flat'
    strategy     VARCHAR(50) NOT NULL,
    confidence   NUMERIC(5,4) NOT NULL,       -- 0.0000 to 1.0000
    entry_price  NUMERIC(18,8) NOT NULL,
    target_price NUMERIC(18,8) SIGNED NULL,
    stop_price   NUMERIC(18,8) SIGNED NULL,
    rationale    TEXT,
    meta_json    TEXT,
    status       VARCHAR(20) NOT NULL DEFAULT 'active',  -- 'active' | 'closed' | 'cancelled'
    created_at   TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
    updated_at   TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,

    -- Indexes for common query patterns
    INDEX idx_asset_timestamp  (asset, timestamp),
    INDEX idx_strategy_status (strategy, status),
    INDEX idx_timestamp       (timestamp),
    INDEX idx_status          (status)
) ENGINE=InnoDB;

-- ============================================================================
-- SIGNAL OUTCOMES: Signal results and P&L
-- ============================================================================
CREATE TABLE IF NOT EXISTS signal_outcomes (
    outcome_id    VARCHAR(36) PRIMARY KEY,
    signal_id    VARCHAR(36) NOT NULL,
    exit_price   NUMERIC(18,8) SIGNED NULL,
    exit_reason  VARCHAR(30) SIGNED NULL,   -- 'target' | 'stop' | 'manual' | 'expired'
    pnl_bps      NUMERIC(10,4) SIGNED NULL,  -- profit/loss in basis points
    pnl_pct      NUMERIC(10,4) SIGNED NULL,  -- percentage return
    closed_at    TIMESTAMPTZ,

    -- FK to signals with index (critical for JOINs)
    FOREIGN KEY (signal_id) REFERENCES signals(signal_id)
        ON DELETE RESTRICT
) ENGINE=InnoDB;

-- Index on FK for JOIN performance
CREATE INDEX idx_signal_outcomes_signal_id ON signal_outcomes(signal_id);

-- ============================================================================
-- SIGNAL PERFORMANCE: Aggregated strategy stats
-- ============================================================================
CREATE TABLE IF NOT EXISTS signal_performance (
    strategy      VARCHAR(50) PRIMARY KEY,
    total_signals INT UNSIGNED NOT NULL DEFAULT 0,
    hit_rate      NUMERIC(5,4) SIGNED NULL,
    avg_pnl_bps  NUMERIC(10,4) SIGNED NULL,
    sharpe_ratio  NUMERIC(8,4) SIGNED NULL,
    max_drawdown  NUMERIC(10,4) SIGNED NULL,
    win_rate      NUMERIC(5,4) SIGNED NULL,
    avg_win_bps   NUMERIC(10,4) SIGNED NULL,
    avg_loss_bps  NUMERIC(10,4) SIGNED NULL,
    updated_at    TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
) ENGINE=InnoDB;

-- ============================================================================
-- RISK: Interest Rate Curves (optimized)
-- ============================================================================
CREATE TABLE IF NOT EXISTS ir_deposits (
    id          BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    ccy         VARCHAR(5) NOT NULL,
    tenor        VARCHAR(10) NOT NULL,         -- 'ON', '1M', '3M', '6M', '12M'
    quote_date   DATE NOT NULL,
    rate         NUMERIC(12,8) NOT NULL,     -- e.g. 5.25% stored as 5.25
    updated_at   TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,

    UNIQUE KEY uk_ccy_tenor_date (ccy, tenor, quote_date),
    INDEX idx_ccy_date (ccy, quote_date)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS ir_swaps (
    id          BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    ccy         VARCHAR(5) NOT NULL,
    tenor        VARCHAR(10) NOT NULL,
    quote_date   DATE NOT NULL,
    rate         NUMERIC(12,8) NOT NULL,
    updated_at   TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,

    UNIQUE KEY uk_ccy_tenor_date (ccy, tenor, quote_date),
    INDEX idx_ccy_date (ccy, quote_date)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS ir_curves (
    id          BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    ccy         VARCHAR(5) NOT NULL,
    curve_date   DATE NOT NULL,
    tenor        VARCHAR(10) NOT NULL,
    discount_factor NUMERIC(18,10) NOT NULL,
    forward_rate    NUMERIC(12,8),
    updated_at   TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,

    UNIQUE KEY uk_ccy_curve_tenor (ccy, curve_date, tenor),
    INDEX idx_ccy_date (ccy, curve_date)
) ENGINE=InnoDB;

-- ============================================================================
-- RISK: FX Forwards
-- ============================================================================
CREATE TABLE IF NOT EXISTS fx_forwards (
    id          BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    pair        VARCHAR(10) NOT NULL,
    tenor        VARCHAR(10) NOT NULL,
    quote_date   DATE NOT NULL,
    fwd_points  NUMERIC(18,8) NOT NULL,
    outright    NUMERIC(18,8) NOT NULL,
    updated_at   TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,

    UNIQUE KEY uk_pair_tenor_date (pair, tenor, quote_date),
    INDEX idx_pair_date (pair, quote_date)
) ENGINE=InnoDB;

-- ============================================================================
-- RISK: FX Carry Analysis
-- ============================================================================
CREATE TABLE IF NOT EXISTS fx_carry_analysis (
    id              BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    pair            VARCHAR(10) NOT NULL,
    analysis_date   DATE NOT NULL,
    carry_bps       NUMERIC(10,4) SIGNED NULL,
    carry_zscore    NUMERIC(8,4) SIGNED NULL,
    fwd_zscore      NUMERIC(8,4) SIGNED NULL,
    basis_zscore     NUMERIC(8,4) SIGNED NULL,
    updated_at       TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,

    UNIQUE KEY uk_pair_date (pair, analysis_date),
    INDEX idx_date (analysis_date)
) ENGINE=InnoDB;

-- ============================================================================
-- RISK: Scenarios (stress testing)
-- ============================================================================
CREATE TABLE IF NOT EXISTS scenarios (
    scenario_id   VARCHAR(36) PRIMARY KEY,
    name          VARCHAR(100) NOT NULL,
    description   TEXT,
    probability   NUMERIC(5,4) NOT NULL DEFAULT 0.25,
    created_by    VARCHAR(50),
    created_at    TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
    updated_at    TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,

    INDEX idx_name (name)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS scenario_shocks (
    id          BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    scenario_id VARCHAR(36) NOT NULL,
    instrument  VARCHAR(50) NOT NULL,
    shock_type  VARCHAR(20) NOT NULL,   -- 'parallel' | 'twist' | 'flatten' | 'steepen'
    shock_value NUMERIC(10,4) NOT NULL,
    created_at  TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (scenario_id) REFERENCES scenarios(scenario_id)
        ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE INDEX idx_shocks_scenario ON scenario_shocks(scenario_id);

-- ============================================================================
-- RISK: Trade Ideas
-- ============================================================================
CREATE TABLE IF NOT EXISTS trade_ideas (
    trade_id      VARCHAR(36) PRIMARY KEY,
    name          VARCHAR(200) NOT NULL,
    instrument    VARCHAR(50) NOT NULL,
    asset_class   VARCHAR(20) NOT NULL,   -- 'FX' | 'EQ' | 'FI' | 'COMMO'
    direction     NUMERIC(3,0) NOT NULL,  -- 1=long, -1=short
    notional      NUMERIC(18,4) NOT NULL,
    sensitivity   NUMERIC(10,6) DEFAULT 1.0,
    source        VARCHAR(50),
    source_id     VARCHAR(36),
    status        VARCHAR(20) NOT NULL DEFAULT 'active',
    created_at    TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
    updated_at    TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,

    INDEX idx_status     (status),
    INDEX idx_asset_class (asset_class)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS scenario_results (
    id          BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    trade_id    VARCHAR(36) NOT NULL,
    scenario_id VARCHAR(36) NOT NULL,
    pnl         NUMERIC(18,8) NOT NULL,
    created_at  TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (trade_id)    REFERENCES trade_ideas(trade_id) ON DELETE RESTRICT,
    FOREIGN KEY (scenario_id) REFERENCES scenarios(scenario_id) ON DELETE RESTRICT,

    UNIQUE KEY uk_trade_scenario (trade_id, scenario_id),
    INDEX idx_trade    (trade_id),
    INDEX idx_scenario (scenario_id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS trade_scenario_summary (
    trade_id      VARCHAR(36) PRIMARY KEY,
    expected_pnl   NUMERIC(18,8),
    pnl_std       NUMERIC(18,8),
    scenario_sharpe NUMERIC(8,4),
    best_scenario VARCHAR(100),
    analyzed_at   TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,

    FOREIGN KEY (trade_id) REFERENCES trade_ideas(trade_id) ON DELETE CASCADE
) ENGINE=InnoDB;

-- ============================================================================
-- RISK: Portfolio Risk Metrics
-- ============================================================================
CREATE TABLE IF NOT EXISTS risk_metrics (
    id          BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    portfolio_id VARCHAR(50) NOT NULL,
    metric_date  DATE NOT NULL,
    var_95      NUMERIC(18,8) SIGNED NULL,
    var_99      NUMERIC(18,8) SIGNED NULL,
    cvar_95     NUMERIC(18,8) SIGNED NULL,
    cvar_99     NUMERIC(18,8) SIGNED NULL,
    max_drawdown NUMERIC(18,8) SIGNED NULL,
    sharpe_ratio NUMERIC(8,4) SIGNED NULL,
    sortino_ratio NUMERIC(8,4) SIGNED NULL,
    tail_ratio   NUMERIC(8,4) SIGNED NULL,
    updated_at   TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,

    UNIQUE KEY uk_portfolio_date (portfolio_id, metric_date),
    INDEX idx_metric_date (metric_date)
) ENGINE=InnoDB;

-- ============================================================================
-- RISK: Volatility Surfaces
-- ============================================================================
CREATE TABLE IF NOT EXISTS vol_surfaces (
    id          BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    pair        VARCHAR(20) NOT NULL,
    tenor       VARCHAR(10) NOT NULL,
    surface_date DATE NOT NULL,
    atm_vol     NUMERIC(10,6) SIGNED NULL,
    rr_25_vol   NUMERIC(10,6) SIGNED NULL,   -- 25-delta risk reversal
    bf_25_vol   NUMERIC(10,6) SIGNED NULL,   -- 25-delta butterfly
    updated_at   TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,

    UNIQUE KEY uk_pair_tenor_date (pair, tenor, surface_date),
    INDEX idx_surface_date (surface_date)
) ENGINE=InnoDB;

-- ============================================================================
-- MACRO: Country Reference
-- ============================================================================
CREATE TABLE IF NOT EXISTS countries (
    country_code   VARCHAR(5) PRIMARY KEY,
    name           VARCHAR(100),
    currency       VARCHAR(5),
    bbg_ticker     VARCHAR(20),
    region          VARCHAR(30),
    world_bank_code VARCHAR(10),
    imf_code        VARCHAR(10),
    created_at      TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

-- ============================================================================
-- MACRO: Raw Macro Indicators (from Bloomberg/FRED/WorldBank)
-- ============================================================================
CREATE TABLE IF NOT EXISTS macro_data (
    id              BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    country_code    VARCHAR(5) NOT NULL,
    report_date     DATE NOT NULL,
    angle           VARCHAR(10) NOT NULL,      -- CA, CPI, GROWTH, FCI, MON, GFS, TOT, KA, WGI
    indicator_code   VARCHAR(30) NOT NULL,
    metric_name      VARCHAR(100),
    metric_value     NUMERIC(18,8) SIGNED NULL,
    source          VARCHAR(20),               -- BLOOMBERG, FRED, WB, IMF, EIKON
    created_at      TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,

    -- Composite primary key for upserts
    UNIQUE KEY uk_country_date_angle_indicator (country_code, report_date, angle, indicator_code),

    -- Optimized indexes for time-series queries
    INDEX idx_country_date    (country_code, report_date),
    INDEX idx_report_date     (report_date),
    INDEX idx_indicator       (indicator_code),

    FOREIGN KEY (country_code) REFERENCES countries(country_code)
        ON DELETE RESTRICT
) ENGINE=InnoDB;

-- ============================================================================
-- MACRO: Computed Macro Scores
-- ============================================================================
CREATE TABLE IF NOT EXISTS macro_scores (
    id              BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    country_code    VARCHAR(5) NOT NULL,
    report_date     DATE NOT NULL,
    ca_score        NUMERIC(6,2) SIGNED NULL,
    cpi_score       NUMERIC(6,2) SIGNED NULL,
    growth_score    NUMERIC(6,2) SIGNED NULL,
    fci_score       NUMERIC(6,2) SIGNED NULL,
    mon_score       NUMERIC(6,2) SIGNED NULL,
    gfs_score       NUMERIC(6,2) SIGNED NULL,
    tot_score       NUMERIC(6,2) SIGNED NULL,
    ka_score        NUMERIC(6,2) SIGNED NULL,
    wgi_score       NUMERIC(6,2) SIGNED NULL,
    composite_score NUMERIC(6,2) SIGNED NULL,
    overall_sentiment VARCHAR(20),
    created_at      TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,

    UNIQUE KEY uk_country_date (country_code, report_date),
    INDEX idx_report_date (report_date),
    INDEX idx_composite (composite_score),

    FOREIGN KEY (country_code) REFERENCES countries(country_code)
        ON DELETE CASCADE
) ENGINE=InnoDB;

-- ============================================================================
-- CFETS BFIX: Fixing rates
-- ============================================================================
CREATE TABLE IF NOT EXISTS bfix_prices (
    id              BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    currency       VARCHAR(5) NOT NULL,
    bfix_date       DATE NOT NULL,
    f043_base_price NUMERIC(18,8) NOT NULL,
    f193_curr_price NUMERIC(18,8) NOT NULL,
    is_ndf_fallback BOOLEAN NOT NULL DEFAULT FALSE,
    created_at      TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,

    UNIQUE KEY uk_currency_date (currency, bfix_date),
    INDEX idx_date (bfix_date)
) ENGINE=InnoDB;

-- ============================================================================
-- COT: Commitment of Traders
-- ============================================================================
CREATE TABLE IF NOT EXISTS cot_data (
    id              BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    ccy             VARCHAR(5) NOT NULL,
    report_date      DATE NOT NULL,
    net_contracts    BIGINT,
    total_oi         BIGINT,
    net_pct_oi       NUMERIC(8,4) SIGNED,
    weekly_change    BIGINT,
    zscore_1y        NUMERIC(8,4) SIGNED,
    zscore_3y        NUMERIC(8,4) SIGNED,
    created_at        TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,

    UNIQUE KEY uk_ccy_date (ccy, report_date),
    INDEX idx_report_date (report_date)
) ENGINE=InnoDB;

-- ============================================================================
-- HELPER: Update signal performance aggregates
-- Run periodically (e.g., daily cron)
-- ============================================================================
DELIMITER //

CREATE PROCEDURE refresh_signal_performance()
BEGIN
    INSERT INTO signal_performance (strategy, total_signals, hit_rate, avg_pnl_bps, sharpe_ratio, max_drawdown, win_rate, avg_win_bps, avg_loss_bps)
    SELECT
        s.strategy,
        COUNT(*) AS total_signals,
        AVG(CASE WHEN o.pnl_bps > 0 THEN 1.0 ELSE 0.0 END) AS hit_rate,
        AVG(o.pnl_bps) AS avg_pnl_bps,
        CASE WHEN STDDEV(o.pnl_bps) > 0
             THEN AVG(o.pnl_bps) / STDDEV(o.pnl_bps)
             ELSE 0 END AS sharpe_ratio,
        MIN(o.pnl_bps) AS max_drawdown,
        AVG(CASE WHEN o.pnl_bps > 0 THEN o.pnl_bps END) AS avg_win_bps,
        AVG(CASE WHEN o.pnl_bps < 0 THEN o.pnl_bps END) AS avg_loss_bps
    FROM signals s
    JOIN signal_outcomes o ON s.signal_id = o.signal_id
    WHERE s.status = 'closed'
    GROUP BY s.strategy
    ON DUPLICATE KEY UPDATE
        total_signals   = VALUES(total_signals),
        hit_rate        = VALUES(hit_rate),
        avg_pnl_bps     = VALUES(avg_pnl_bps),
        sharpe_ratio    = VALUES(sharpe_ratio),
        max_drawdown    = VALUES(max_drawdown),
        win_rate        = VALUES(win_rate),
        avg_win_bps     = VALUES(avg_win_bps),
        avg_loss_bps    = VALUES(avg_loss_bps),
        updated_at      = CURRENT_TIMESTAMP;
END //

DELIMITER ;

-- ============================================================================
-- EXAMPLE: Batch insert helper for daily prices
-- ============================================================================
DELIMITER //

CREATE PROCEDURE upsert_daily_prices(
    IN p_symbol    VARCHAR(20),
    IN p_field     VARCHAR(20),
    IN p_trade_date DATE,
    IN p_open      NUMERIC(18,8),
    IN p_high      NUMERIC(18,8),
    IN p_low       NUMERIC(18,8),
    IN p_close     NUMERIC(18,8),
    IN p_sett      NUMERIC(18,8),
    IN p_volume    BIGINT
)
BEGIN
    INSERT INTO daily_prices (symbol, field, trade_date, open_price, high_price, low_price, close_price, sett_price, volume)
    VALUES (p_symbol, p_field, p_trade_date, p_open, p_high, p_low, p_close, p_sett, p_volume)
    ON DUPLICATE KEY UPDATE
        open_price   = VALUES(open_price),
        high_price   = VALUES(high_price),
        low_price    = VALUES(low_price),
        close_price  = VALUES(close_price),
        sett_price   = VALUES(sett_price),
        volume        = VALUES(volume);
END //

DELIMITER ;
