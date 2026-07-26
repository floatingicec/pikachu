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
