# -*- coding: utf-8 -*-
import importlib
import os
import sys

from dash import Input, Output, html
from src.dash_app.app import app


@app.callback(
    Output("page-content", "children"),
    Input("url", "pathname"),
    prevent_initial_call=False,
)
def display_page(pathname):
    if not pathname or pathname == "/":
        from src.dash_app.tabs.home_tab import layout
        return layout() if callable(layout) else layout

    # Simple router
    tab_map = {
        "/database": "database_tab",
        "/curve-hub": "curve_hub_tab",
        "/curve-monitor": "curve_monitor_tab",
        "/variable-workshop": "variable_workshop_tab",
        "/data-ingestion": "data_ingestion_tab",
        "/equity": "equity_tab",
        "/korea-flows": "korea_flows_tab",
        "/rates": "rates_tab",
        "/fxvol": "fxvol_tab",
        "/cfets": "cfets_tab",
        "/bfix": "bfix_tab",
        "/macro-monitor": "macro_monitor_tab",
        "/macro-surprise": "macro_surprise_tab",
        "/cb-policy": "cb_policy_tab",
        "/macro-scoring": "macro_scoring_tab",
        "/data-analysis": "data_analysis_tab",
        "/cross-asset": "cross_asset_tab",
        "/event-study": "event_study_tab",
        "/bond-issuance": "bond_issuance_tab",
        "/seasonality": "seasonality_tab",
        "/vision-quant": "vision_quant_tab",
        "/trade-scanner": "trade_scanner_tab",
        "/signal-radar": "signal_radar_tab",
        "/pretrade": "pikachu_pretrade_tabs",
        "/funnel": "trade_idea_funnel_tab",
        "/trade-expression": "trade_expression_tab",
        "/quantlib": "quantlib_tab",
        "/scenario": "scenario_tab",
        "/rates-rv": "rates_rv_scanner_tab",
        "/monte-carlo": "monte_carlo_tab",
        "/backtest": "backtest_tab",
        "/commodity": "commodity_tab",
        "/tagents": "tagents_tab",
        "/ai-command": "ai_command_center_tab",
        "/ai-reference": "ai_reference_library_tab",
        "/quantamental": "quantamental_tab",
        "/llm": "llm_tab",
        "/kronos": "kronos_tab",
        "/obsidian": "obsidian_tab",
        "/fx-carry": "fx_carry_tab",
        "/demark": "demark_tab",
        "/pdf-parser": "pdf_to_md_tab",
        "/portfolio": "portfolio_tab",
        "/cta": "cta_analysis_tab",
        "/vol-lab": "vol_lab_tab",
        "/llm-profiles": "llm_profiles_tab",
    }

    module_name = tab_map.get(pathname)
    if module_name:
        try:
            module = importlib.import_module(f"src.dash_app.tabs.{module_name}")
            layout = getattr(module, "layout", None)
            if layout is None:
                return html.Div(f"Error loading {module_name}: missing layout")
            return layout() if callable(layout) else layout
        except Exception as e:
            return html.Div(f"Error loading {module_name}: {e}")

    return html.Div(f"404 - Page {pathname} not found")
