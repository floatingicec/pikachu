# RiskV: Pre-Trade Analytics Tab — pikachu_v2 Schema Plan

**Created:** April 25, 2026
**Updated:** May 16, 2026 (pikachu_v2 schema)
**Status:** pikachu_v2 Schema Created — Ready for Migration
**Branch:** `pikachu-v2-schema`

---

## 1. Overview

**RiskV** is a new tab (Tab 11) in the Pikachu Dashboard for pre-trade analytics, providing cross-asset relative value analysis, carry calculations, bucket risk, scenario what-if, and signal ensemble capabilities.

### Key Design Decisions (Updated for pikachu_v2)
| Item | pikachu_v1 (old) | pikachu_v2 (new) |
|------|-------------------|---------------------|
| **DB Name** | `riskv`, `quant_signals`, `daily_data` (3 DBs) | `pikachu_v2` (1 unified DB) |
| **Price columns** | `INTEGER` (loses decimals) | `NUMERIC(18,8)` (full precision) |
| **Timestamps** | `DATETIME` (no TZ) | `TIMESTAMPTZ` (timezone-aware) |
| **Indexes** | Basic, missing FK indexes | Composite indexes on all FK + query patterns |
| **Partitioning** | None | Monthly partitions on `daily_prices` |
| **Batch inserts** | Row-by-row | `INSERT ... ON DUPLICATE KEY UPDATE` |
| **Stored procs** | None | `upsert_daily_prices()`, `refresh_signal_performance()` |

---

## 2. pikachu_v2 Schema (MariaDB 10.6+)

**22 tables, 193 columns** — all with proper types and indexes.

### Core Tables
| Table | Purpose | Key Indexes |
|-------|---------|-------------|
| `daily_prices` | OHLCV bars (partitioned by month) | `uk_symbol_field_date`, `idx_symbol_date` |
| `minute_prices` | Minute bars | `uk_symbol_field_time`, `idx_symbol_time` |
| `signals` | Trading signals | `idx_asset_timestamp`, `idx_strategy_status` |
| `signal_outcomes` | Signal P&L | FK `signal_id` + index |
| `signal_performance` | Strategy stats | `sharpe_ratio`, `max_drawdown` |

### Risk Tables
| Table | Purpose | Key Indexes |
|-------|---------|-------------|
| `ir_deposits` | Deposit rates | `uk_ccy_tenor_date` |
| `ir_swaps` | Swap rates | `uk_ccy_tenor_date` |
| `ir_curves` | Zero/discount factors | `uk_ccy_curve_tenor` |
| `fx_forwards` | FX forward points | `uk_pair_tenor_date` |
| `fx_carry_analysis` | Carry z-scores | `uk_pair_date` |
| `scenarios` | Stress scenarios | `idx_name` |
| `scenario_shocks` | Scenario instruments | FK `scenario_id` + index |
| `trade_ideas` | Trade candidates | `idx_status`, `idx_asset_class` |
| `scenario_results` | Trade × Scenario P&L | FKs `trade_id`, `scenario_id` + indexes |
| `trade_scenario_summary` | Aggregated scenario stats | FK `trade_id` |
| `risk_metrics` | VaR/CVaR time-series | `uk_portfolio_date` |
| `vol_surfaces` | ATM/RR/BF vol surfaces | `uk_pair_tenor_date` |

### Macro Tables
| Table | Purpose | Key Indexes |
|-------|---------|-------------|
| `countries` | Country reference | PK |
| `macro_data` | Raw macro indicators | `uk_country_date_angle_indicator`, `idx_country_date` |
| `macro_scores` | Computed scores | `uk_country_date`, `idx_composite` |

### Supporting Tables
| Table | Purpose |
|-------|---------|
| `bfix_prices` | CFETS BFIX fixing rates |
| `cot_data` | Commitment of Traders |

---

## 3. Key Optimizations Over pikachu_v1

### 3.1 Price Precision
```sql
-- pikachu_v1: INTEGER (truncates 1.2345 → 1)
open_price = Column('open_price', Integer)

-- pikachu_v2: NUMERIC(18,8) (preserves 1.23456789)
open_price NUMERIC(18,8) SIGNED NULL
```

### 3.2 Timezone-Aware Timestamps
```sql
-- pikachu_v1: DATETIME (no timezone)
created_at DATETIME DEFAULT CURRENT_TIMESTAMP

-- pikachu_v2: TIMESTAMPTZ (timezone-aware)
created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
```

### 3.3 Foreign Key Indexes (Critical for JOIN Performance)
```sql
-- pikachu_v1: No index on FK
signal_id VARCHAR(36) NOT NULL  -- FK but no index

-- pikachu_v2: FK + index
FOREIGN KEY (signal_id) REFERENCES signals(signal_id) ON DELETE RESTRICT
CREATE INDEX idx_signal_outcomes_signal_id ON signal_outcomes(signal_id);
```

### 3.4 Composite Indexes for Time-Series Queries
```sql
-- Optimized for: SELECT * FROM daily_prices WHERE symbol = ? AND trade_date BETWEEN ? AND ?
INDEX idx_symbol_date (symbol, trade_date)

-- Optimized for: SELECT * FROM daily_prices WHERE trade_date BETWEEN ? AND ?
INDEX idx_date (trade_date)
```

### 3.5 Monthly Partitioning (daily_prices)
```sql
PARTITION BY RANGE (YEAR(trade_date) * 100 + MONTH(trade_date)) (
    PARTITION p2020 VALUES LESS THAN (202101),
    PARTITION p2021 VALUES LESS THAN (202201),
    ...
    PARTITION p_future VALUES LESS THAN MAXVALUE
)
-- Enables partition pruning for date-range queries
```

### 3.6 Batch Upsert Stored Procedure
```sql
CREATE PROCEDURE upsert_daily_prices(...)
BEGIN
    INSERT INTO daily_prices (...) VALUES (...)
    ON DUPLICATE KEY UPDATE open_price=VALUES(open_price), ...;
END
-- Replaces row-by-row inserts in s_sql.py
```

---

## 4. Migration Strategy

### 4.1 Parallel Run (Zero-Downtime)
```
pikachu_v1 (riskv, quant_signals, daily_data)  ←  stays online
pikachu_v2 (pikachu_v2)                      ←  new, being tested
```

### 4.2 Migration Phases
| Phase | Action | Status |
|-------|--------|--------|
| 1 | Create pikachu_v2 schema in MariaDB | ✅ Done |
| 2 | Update code to use pikachu_v2 connection | Pending |
| 3 | Backfill historical data from pikachu_v1 | Pending |
| 4 | Validate data integrity (row counts, checksums) | Pending |
| 5 | Switch pikachu.py dashboard to pikachu_v2 | Pending |
| 6 | Decommission pikachu_v1 tables (backup first) | Future |

### 4.3 Connection String Update
```python
# cfg_base.py — add pikachu_v2 connection
sql_pikachu_v2 = f'mariadb+mariadbconnector://{db_user}:{db_password}@{sql_server}:{db_port}/pikachu_v2'

# In riskv_db.py, signal_db.py, etc.
# After migration:
engine = create_engine(sql_pikachu_v2)  # instead of sql_maria
```

---

## 5. Files Needing pikachu_v2 Updates

| File | Change Needed |
|------|-------------|
| `src/core/cfg_base.py` | Add `sql_pikachu_v2` connection string |
| `src/data/s_sql.py` | Update `update_daily()` to use `upsert_daily_prices` proc |
| `src/strategies/signal_db.py` | Switch `DB_NAME` → `pikachu_v2` |
| `src/risk/riskv_db.py` | Switch `DB_NAME` → `pikachu_v2` |
| `src/data/macro_storage.py` | Update DuckDB sync to target `pikachu_v2` |
| `src/data/s_data_load.py` | Update DuckDB path to `pikachu_v2` |
| `src/dashboard/pikachu.py` | Switch dashboard queries to `pikachu_v2` |

---

## 6. pikachu_v2 vs pikachu_v1 Schema Comparison

| Aspect | pikachu_v1 | pikachu_v2 |
|--------|-------------|-------------|
| Databases | 3+ fragmented | 1 unified |
| Price precision | INTEGER (lost decimals) | NUMERIC(18,8) |
| Timestamps | DATETIME | TIMESTAMPTZ |
| FK indexes | Missing | All indexed |
| Partitioning | None | Monthly on daily_prices |
| Batch upsert | Row-by-row INSERT | Stored proc |
| Signal aggregation | Manual queries | `refresh_signal_performance()` proc |
| Decimal precision | DOUBLE (floating point error) | NUMERIC (exact) |

---

## 7. Next Steps

1. **Update `cfg_base.py`** — add `sql_pikachu_v2` connection
2. **Update `signal_db.py`** — point to `pikachu_v2`
3. **Update `riskv_db.py`** — point to `pikachu_v2`
4. **Validate** — compare row counts between v1 and v2
5. **Switch dashboard** — update pikachu.py connection
6. **PR** — merge pikachu-v2-schema branch when ready

---

*End of pikachu_v2 Schema Plan*
