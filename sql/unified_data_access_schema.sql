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