# Project TODO List

## Core Engine & Architecture
- [ ] **Mock Data Mode**: Implement a USE_MOCK_DATA=True boot flag that injects generated pandas DataFrames to the UI, enabling instant UI testing without complex DB setup.

## Strategy & Backtesting
- [x] **Upgrade Backtesting Engine to QuantLib Standards**
  - *Context*: Replaced rough algebraic trade valuation approximations (PV01, linear forward interpolation) with exact QuantLib bootstrapping across FX, Swaps, Futures, and Options in src/backtest/portfolio_backtester.py.
- [x] **Consolidate Backtesting Framework**: Merged root `backtest/` into `src/backtest/` namespace to establish a single unified package structure, updating all dashboard tabs, adapters, and unit tests.
- [x] **Transaction Costs & Slippage Modeling**: Added bid-ask spread (`bid_ask_spread_bps`) and execution slippage (`slippage_bps`) to `PortfolioBacktester` for FX Outrights and Swaps.
- [x] **Amendable Roll Assumptions**: Extended `PortfolioBacktester` to support configurable `roll_policy` (`hold_to_expiry`, `auto_roll`, `constant_maturity`), custom roll triggers (`roll_days_before_expiry`), roll friction (`roll_cost_bps`), and interpolation methods (`linear`, `flat`, `cubic`).
- [ ] Add incremental return impact analysis workflows for complex multi-leg cross-asset strategies.

## Completed Milestones
- [x] **Backtest Architecture Consolidation & Roll Engine**: Unified all backtest engines into `src/backtest/` and implemented amendable roll assumptions & transaction cost models in `PortfolioBacktester`.
- [x] **Unified Data Access Object (DAO)**: Removed raw SQL queries and hardcoded DB driver injections from UI components. Established single access entry from src.data import dao with typed access policies, snapshot context, and structured data-quality alerts.
- [x] **Configuration Management**: Migrated credentials and path settings to AppSettings using pydantic-settings (src/core/settings.py).
- [x] **OMS Abstraction**: Refactored _initiate_trade() workflows to use an abstract execution interface (src/core/oms.py / TradeInitiationRequest) routing through dao.trading.initiate_trade.
- [x] **Korea Capital Market Flows Engine & Dashboard**: Built single-tab dashboard (korea_flows_tab.py) and modular data engine (src/data/korea_flows/) tracking participant positions and flow dynamics.

## Maintenance
- [ ] Address lingering global test failures in broader 	ests/risk and 	ests/dashboard suites (approx. 21 broken tests unrelated to FX/Rates quantitative engines).
