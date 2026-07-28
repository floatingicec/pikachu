# Project TODO List

## Core Engine & Architecture
- [ ] **Dashboard Modularization (DAO Pattern & OMS Abstraction)**
  - *Context*: Prepare the Pikachu dashboard (`src/dashboard/pikachu.py` and tabs) to be portable for other top-tier hedge funds.
  - *Data Access Layer (DAO)*: Remove all raw SQL queries and hardcoded DB driver injections (`get_pooled_engine("pikachu_v2", "maria")`) from UI components. Build a unified DAO layer that the UI interfaces with, allowing clients to plug in their own DBs (Snowflake, Postgres) or REST APIs.
  - *Configuration Management*: Migrate credentials and environment settings from `src.core.cfg_base` to a standard `.env` / `config.yaml` architecture using `pydantic-settings`.
  - *OMS Abstracting*: Refactor `_initiate_trade()` workflows to use an execution interface rather than directly writing to SQL. Allows routing to proprietary OMS platforms (Charles River, Aladdin).
  - *Mock Data Mode*: Implement a `USE_MOCK_DATA=True` boot flag that injects generated `pandas` DataFrames to the UI, enabling instant UI testing without complex DB setup.

## Strategy & Backtesting
- [x] **Upgrade Backtesting Engine to QuantLib Standards**
  - *Context*: Replaced rough algebraic trade valuation approximations (PV01, linear forward interpolation) with exact `QuantLib` bootstrapping across FX, Swaps, Futures, and Options in `src/backtest/portfolio_backtester.py`.
- [ ] Add incremental return impact analysis workflows for complex multi-leg cross-asset strategies.

## Regional & Macro Flows
- [x] **Korea Capital Market Flows Engine & Dashboard (Stock & Flow Framework)**
  - *Context*: Single-tab dashboard (`korea_flows_tab.py`) and modular data engine (`src/data/korea_flows/`) tracking participant positions and flow dynamics.
  - *Inbound*: KRX net foreign equity & bond buying, investor type breakdown, short selling.
  - *Domestic Retail*: KOFIA FreeSIS margin loan balance, customer deposits (`고객예탁금`), CMA balance.
  - *Outbound*: SEIBRO (data.go.kr) Korean investors' overseas securities custody/settlement, lock-up release calendar.
  - *ETF & Swap Channel*: Implied swap notional and dealer rebalancing flows for offshore Korea ETFs (EWY, KORU 3X, 2033.T 2X, 3121.HK, 513310.SH).
  - *Macro Context*: Bank of Korea ECOS API integration for Balance of Payments (BoP `301Y013`), FX reserves (`732Y001`), IIP (`311Y001`), and money market rates (`817Y002`).

## Maintenance
- [ ] Address lingering global test failures in broader `tests/risk` and `tests/dashboard` suites (approx. 21 broken tests unrelated to FX/Rates quantitative engines).
