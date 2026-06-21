"""
Migration: Create curve_objects table in pikachu_v2.

Stores complete curve snapshots (tenor→rate mappings) as JSON blobs per date,
bridging the Pricer V5.xlsm curve registry with SQL analytics.

Each row = one curve at one date from one source.
The JSON `tenor_rates` dict enables instant QuantLib curve construction.
Normalized rows also feed into `ir_curves` when applicable.
"""
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import create_engine, text
from src.core.cfg_base import sql_string


CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS curve_objects (
    id          BIGINT AUTO_INCREMENT PRIMARY KEY,
    curve_id    INT          NOT NULL COMMENT 'FK to curve_registry.json numeric curve_id',
    curve_key   VARCHAR(30)  NOT NULL COMMENT 'Human-readable key e.g. SGD-OIS, CNH-CCS',
    currency    VARCHAR(5)   NOT NULL,
    curve_type  VARCHAR(12)  NOT NULL COMMENT 'IRS, OIS, CCS, 3m, 6m, etc.',
    as_of_date  DATE         NOT NULL COMMENT 'Observation date for this curve snapshot',
    source      VARCHAR(20)  NOT NULL DEFAULT 'bloomberg'
                             COMMENT 'Data origin: bloomberg, pricer_sheet, daily_prices',
    bbg_ticker  VARCHAR(30)  DEFAULT NULL COMMENT 'Bloomberg YCSW ticker used to fetch',
    tenor_rates JSON         NOT NULL COMMENT 'Map {tenor_label: rate_value}',
    created_at  TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at  TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,

    UNIQUE KEY uq_curve_asof (curve_id, as_of_date, source),
    INDEX idx_currency (currency, curve_type),
    INDEX idx_asof (as_of_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='Complete curve snapshots (tenor->rate JSON) per date per source';
"""


def main():
    engine = create_engine(f"{sql_string}pikachu_v2", echo=False)
    with engine.begin() as conn:
        conn.execute(text(CREATE_TABLE_SQL))
        # Verify
        result = conn.execute(text("SHOW TABLES LIKE 'curve_objects'")).fetchone()
        if result:
            print("OK - curve_objects table created/verified successfully")
        else:
            print("FAIL - curve_objects table NOT found after creation")
    engine.dispose()


if __name__ == '__main__':
    main()
