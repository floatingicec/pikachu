CREATE TABLE IF NOT EXISTS dataset_versions (
    version_id VARCHAR(64) PRIMARY KEY,
    dataset_id VARCHAR(128) NOT NULL,
    contract_version INT NOT NULL,
    source VARCHAR(64) NOT NULL,
    provider_timestamp DATETIME NULL,
    available_at DATETIME NOT NULL,
    ingested_at DATETIME NOT NULL,
    quality_status VARCHAR(16) NOT NULL,
    coverage DOUBLE NOT NULL,
    raw_uri TEXT NOT NULL,
    content_hash VARCHAR(128) NOT NULL,
    published BOOLEAN NOT NULL DEFAULT FALSE,
    INDEX idx_dataset_published (dataset_id, published, ingested_at)
);

CREATE TABLE IF NOT EXISTS data_issues (
    issue_id VARCHAR(64) PRIMARY KEY,
    fingerprint VARCHAR(128) NOT NULL UNIQUE,
    dataset_id VARCHAR(128) NOT NULL,
    code VARCHAR(64) NOT NULL,
    severity VARCHAR(16) NOT NULL,
    payload_json JSON NOT NULL,
    first_seen DATETIME NOT NULL,
    last_seen DATETIME NOT NULL,
    acknowledged_by VARCHAR(128) NULL,
    acknowledged_at DATETIME NULL,
    resolved_at DATETIME NULL
);

CREATE TABLE IF NOT EXISTS dataset_snapshots (
    snapshot_id VARCHAR(64) PRIMARY KEY,
    dataset_id VARCHAR(128) NOT NULL,
    dataset_version VARCHAR(64) NOT NULL,
    contract_version INT NOT NULL,
    snapshot_uri TEXT NOT NULL,
    content_hash VARCHAR(128) NOT NULL,
    created_at DATETIME NOT NULL,
    row_count BIGINT NOT NULL,
    minimum_datetime DATETIME NOT NULL,
    maximum_datetime DATETIME NOT NULL,
    INDEX idx_snapshot_dataset_created (dataset_id, created_at)
);

CREATE TABLE IF NOT EXISTS data_corrections (
    audit_id VARCHAR(64) PRIMARY KEY,
    dataset_id VARCHAR(128) NOT NULL,
    natural_key_json JSON NOT NULL,
    changes_json JSON NOT NULL,
    previous_version VARCHAR(64) NULL,
    new_version VARCHAR(64) NOT NULL,
    edited_at DATETIME NOT NULL,
    actor VARCHAR(128) NOT NULL,
    reason TEXT NOT NULL,
    INDEX idx_corrections_dataset (dataset_id, edited_at)
);

CREATE TABLE IF NOT EXISTS refresh_jobs (
    job_id VARCHAR(64) PRIMARY KEY,
    dataset_id VARCHAR(128) NOT NULL,
    status VARCHAR(32) NOT NULL,
    started_at DATETIME NOT NULL,
    completed_at DATETIME NULL,
    records_updated INT NOT NULL DEFAULT 0,
    message TEXT NULL,
    INDEX idx_refresh_dataset (dataset_id, started_at)
);

CREATE TABLE IF NOT EXISTS central_bank_policy_snapshots (
    central_bank VARCHAR(32) NOT NULL,
    as_of_date DATE NOT NULL,
    current_rate DOUBLE NOT NULL,
    current_range VARCHAR(32) NULL,
    next_meeting DATE NULL,
    hold_prob DOUBLE NULL,
    cut_25bp_prob DOUBLE NULL,
    cut_50bp_prob DOUBLE NULL,
    hike_25bp_prob DOUBLE NULL,
    taylor_rule_estimate DOUBLE NULL,
    output_gap DOUBLE NULL,
    unemployment DOUBLE NULL,
    gdp_nowcast DOUBLE NULL,
    source VARCHAR(128) NOT NULL,
    provider_timestamp DATETIME NOT NULL,
    PRIMARY KEY (central_bank, as_of_date, provider_timestamp),
    INDEX idx_cb_policy_latest (central_bank, as_of_date, provider_timestamp)
);

-- Canonical tables for readiness-backed dashboard datasets.  The common
-- publication columns mirror daily_prices so the versioned publisher can
-- write them, while the domain columns satisfy the dataset read contracts.
CREATE TABLE IF NOT EXISTS bond_issuance_calendar (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    symbol VARCHAR(64) NOT NULL,
    field VARCHAR(32) NOT NULL DEFAULT 'issue_amount',
    trade_date DATE NOT NULL,
    issuer VARCHAR(128) NOT NULL,
    issue_date DATE NOT NULL,
    amount NUMERIC(24,8) NULL,
    currency VARCHAR(8) NULL,
    close_price NUMERIC(24,8) NULL,
    sett_price NUMERIC(24,8) NULL,
    volume BIGINT SIGNED NULL,
    dataset_version VARCHAR(64) NULL,
    provider_timestamp DATETIME NULL,
    available_at DATETIME NULL,
    ingested_at DATETIME NULL,
    is_manual_override BOOLEAN NOT NULL DEFAULT FALSE,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uk_bond_issuance_natural (issuer, issue_date),
    INDEX idx_bond_issuance_date (issue_date),
    INDEX idx_bond_issuance_version (dataset_version)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS commodity_supply_demand (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    symbol VARCHAR(64) NOT NULL,
    field VARCHAR(32) NOT NULL DEFAULT 'price',
    trade_date DATE NOT NULL,
    commodity VARCHAR(64) NOT NULL,
    report_year INT NOT NULL,
    supply NUMERIC(24,8) NULL,
    demand NUMERIC(24,8) NULL,
    balance NUMERIC(24,8) NULL,
    unit VARCHAR(32) NULL,
    price NUMERIC(24,8) NULL,
    close_price NUMERIC(24,8) NULL,
    volume BIGINT SIGNED NULL,
    dataset_version VARCHAR(64) NULL,
    provider_timestamp DATETIME NULL,
    available_at DATETIME NULL,
    ingested_at DATETIME NULL,
    is_manual_override BOOLEAN NOT NULL DEFAULT FALSE,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uk_commodity_supply_demand_natural (commodity, report_year),
    INDEX idx_commodity_supply_demand_date (trade_date),
    INDEX idx_commodity_supply_demand_version (dataset_version)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS positioning_gamma_history (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    symbol VARCHAR(64) NOT NULL,
    field VARCHAR(32) NOT NULL DEFAULT 'net_position',
    trade_date DATE NOT NULL,
    currency VARCHAR(16) NOT NULL,
    net_position NUMERIC(24,8) NULL,
    open_interest NUMERIC(24,8) NULL,
    spot_price NUMERIC(24,8) NULL,
    atm_vol NUMERIC(24,8) NULL,
    value NUMERIC(24,8) NULL,
    close_price NUMERIC(24,8) NULL,
    volume BIGINT SIGNED NULL,
    dataset_version VARCHAR(64) NULL,
    provider_timestamp DATETIME NULL,
    available_at DATETIME NULL,
    ingested_at DATETIME NULL,
    is_manual_override BOOLEAN NOT NULL DEFAULT FALSE,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uk_positioning_gamma_natural (currency, trade_date),
    INDEX idx_positioning_gamma_date (trade_date),
    INDEX idx_positioning_gamma_version (dataset_version)
) ENGINE=InnoDB;
