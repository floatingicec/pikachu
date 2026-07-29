"""Tests that all market consumers import only the public DAO entrypoint."""

from __future__ import annotations

import ast
from pathlib import Path
import pytest


FORBIDDEN_DATA_MODULES = frozenset({
    "src.data.data_loader",
    "src.data.s_data_load",
    "src.data.s_data_hub",
    "src.core.api_bloomberg",
    "src.data.windpy_wrapper",
    "src.data.windpy_worker",
    "src.core.db_pool",
    "src.core.dao",
    "src.core.dao.bak",
})

MARKET_CONSUMER_PATHS = [
    "src/backtest/c_ws.py",
    "src/backtest/event_study_engine.py",
    "src/backtest/gptbt.py",
    "src/backtest/portfolio_backtester.py",
    "src/dash_app/tabs/fxvol_tab.py",
    "src/dash_app/tabs/macro_monitor_tab.py",
    "src/dash_app/tabs/monte_carlo_tab.py",
    "src/dash_app/tabs/quantamental_tab.py",
    "src/dash_app/tabs/signal_radar_tab.py",
    "src/dash_app/tabs/variable_workshop_tab.py",
    "src/dash_app/tabs/vol_lab_tab.py",
    "src/dash_app/tabs/bond_issuance_tab.py",
    "src/dash_app/tabs/equity_tab.py",
    "src/dashboard/bond_issuance_tab.py",
    "src/dashboard/equity_tab.py",
    "src/dashboard/fxvol_tab.py",
    "src/dashboard/macro_monitor_tab.py",
    "src/dashboard/quantlib_tab.py",
    "src/dashboard/pikachu.py",
    "src/core/economic_calendar.py",
    "src/dashboard/engines/equity_engine.py",
    "src/dashboard/monte_carlo_tab.py",
    "src/dashboard/portfolio_tab.py",
    "src/dashboard/quantamental_tab.py",
    "src/dashboard/signal_radar_tab.py",
    "src/dashboard/variable_workshop_tab.py",
    "src/dashboard/vol_lab_tab.py",
    "src/dashboard/korea_flows_tab.py",
    "src/data/korea_flows/etf_swap_fetcher.py",
    "src/dashboard/engines/idea_engine.py",
    "src/dashboard/engines/macro_monitor_engine.py",
    "src/dashboard/engines/portfolio_engine.py",
    "src/dashboard/engines/quantlib_dash_engine.py",
    "src/dashboard/engines/relative_value_engine.py",
    "src/dashboard/engines/trade_expression_engine.py",
    "src/pricing/bfix_engine.py",
    "src/pricing/bond_rv.py",
    "src/pricing/c_vari.py",
    "src/pricing/commodity_spreads.py",
    "src/pricing/futures_curve.py",
    "src/pricing/fx_carry_data.py",
    "src/pricing/inflation_engine.py",
    "src/pricing/option_strategy_builder.py",
    "src/pricing/options_scanner.py",
    "src/pricing/precious_metals.py",
    "src/pricing/ql_opt.py",
    "src/pricing/ql_rates.py",
    "src/pricing/swap_pricer.py",
    "src/pricing/variance_swap.py",
    "src/risk/cta_momentum_engine.py",
    "src/risk/equity_vol_surface.py",
    "src/risk/fx_analytics_engine.py",
    "src/risk/market_driver_engine.py",
    "src/risk/positioning_engine.py",
    "src/risk/vol_analyzer.py",
    "src/risk/taylor_rule_engine.py",
    "src/strategies/CBBC.py",
    "src/strategies/macro_bt.py",
    "src/strategies/backtest_adapters.py",
    "src/strategies/CBBC_plt1.py",
    "src/strategies/CBBC_sql.py",
    "src/strategies/central_bank_nlp.py",
    "src/strategies/China_routine.py",
    "src/strategies/event_playbook.py",
    "src/strategies/financial_data.py",
    "src/strategies/fwdscanner.py",
    "src/strategies/implementations/carry.py",
    "src/strategies/implementations/demark_signal.py",
    "src/strategies/rate_decision.py",
    "src/strategies/Warrant_sql.py",
    "src/data/check_hsi_options.py",
    "src/data/check_options_prices.py",
    "src/data/check_vol_tickers.py",
    "src/data/discover_cbbc.py",
    "src/data/etf_flows.py",
    "src/data/example_bql_upsert.py",
    "src/data/fetch_hist_data.py",
    "src/data/final_option_check.py",
    "src/data/find_sofr_tickers.py",
    "src/data/fed_scraper.py",
    "src/data/fx_basket.py",
    "src/data/macro_data_fetcher.py",
    "src/data/Multi_dm.py",
    "src/models/kronos/examples/get_akshare_date_2024-2025_x.py",
    "src/models/kronos/examples/get_date_new.py",
    "src/models/kronos/examples/prediction_cn_markets_day.py",
    "src/models/kronos/examples/prediction_new.py",
    "src/models/kronos/examples/prediction_new_GUI.py",
    "src/vision_quant/scorer.py",
    "src/vision_quant/utils.py",
]


@pytest.mark.parametrize("rel_path", MARKET_CONSUMER_PATHS)
def test_consumer_imports_only_public_data_entrypoint(rel_path):
    path = Path(rel_path)
    if not path.exists():
        pytest.skip(f"{rel_path} does not exist in current workspace")
    tree = ast.parse(path.read_text(encoding="utf-8"))
    imported = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    } | {
        node.module or ""
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
    }
    forbidden_found = imported & FORBIDDEN_DATA_MODULES
    assert not forbidden_found, f"{rel_path} imports forbidden legacy module(s): {forbidden_found}"