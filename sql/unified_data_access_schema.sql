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
    UNIQUE KEY uk_snapshot_dataset_version (dataset_id, dataset_version, content_hash),
    INDEX idx_snapshot_dataset_created (dataset_id, created_at)
);
