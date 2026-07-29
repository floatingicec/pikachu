# Project TODO List

## Core Engine & Architecture
- [ ] **Mock Data Mode**: Implement a USE_MOCK_DATA=True boot flag that injects generated pandas DataFrames to the UI, enabling instant UI testing without complex DB setup.

## Strategy & Backtesting
- [x] **Upgrade Backtesting Engine to QuantLib Standards**
  - *Context*: Replaced rough algebraic trade valuation approximations (PV01, linear forward interpolation) with exact QuantLib bootstrapping across FX, Swaps, Futures, and Options in src/backtest/portfolio_backtester.py.
- [ ] Add incremental return impact analysis workflows for complex multi-leg cross-asset strategies.

## Completed Milestones
- [x] **Unified Data Access Object (DAO)**: Removed raw SQL queries and hardcoded DB driver injections from UI components. Established single access entry rom src.data import dao with typed access policies, snapshot context, and structured data-quality alerts.
- [x] **Configuration Management**: Migrated credentials and path settings to AppSettings using pydantic-settings (src/core/settings.py).
- [x] **OMS Abstraction**: Refactored _initiate_trade() workflows to use an abstract execution interface (src/core/oms.py / TradeInitiationRequest) routing through dao.trading.initiate_trade.
- [x] **Korea Capital Market Flows Engine & Dashboard**: Built single-tab dashboard (korea_flows_tab.py) and modular data engine (src/data/korea_flows/) tracking participant positions and flow dynamics.

## Maintenance
- [ ] Address lingering global test failures in broader 	ests/risk and 	ests/dashboard suites (approx. 21 broken tests unrelated to FX/Rates quantitative engines).
