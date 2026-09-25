# -*- coding: utf-8 -*-
import importlib
import logging
from dash import Input, Output, html, callback


TAB_MAP = {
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
    "/research-rag": "research_rag_tab",
    "/kronos": "kronos_tab",
    "/obsidian": "obsidian_tab",
    "/fx-carry": "fx_carry_tab",
    "/demark": "demark_tab",
    "/pdf-parser": "pdf_to_md_tab",
    "/portfolio": "portfolio_tab",
    "/cta": "cta_analysis_tab",
    "/vol-lab": "vol_lab_tab",
    "/llm-profiles": "llm_profiles_tab",
    "/modelling": "modelling_tab",
    "/macro-alert": "macro_alert_tab",
    "/agents": "tagents_tab",
    "/xva": "xva_tab",
}

@callback(
    Output("page-content", "children"),
    Input("url", "pathname"),
    prevent_initial_call=False,
)
def display_page(pathname):
    pathname = (pathname or "/").strip()
    if pathname != "/":
        pathname = pathname.rstrip("/")
    if pathname in ("/home", ""):
        pathname = "/"

    if pathname == "/":
        try:
            from src.dash_app.tabs.home_tab import layout
            return layout() if callable(layout) else layout
        except Exception as e:
            return html.Div(f"Error loading home tab: {e}")
    
    mod_name = TAB_MAP.get(pathname)
    if mod_name:
        try:
            module = importlib.import_module(f"src.dash_app.tabs.{mod_name}")
            layout = getattr(module, "layout", None)
            if layout is None:
                return html.Div(f"Error: {mod_name} layout missing.")
            return layout() if callable(layout) else layout
        except Exception as e:
            logging.error(f"Error loading {mod_name}: {e}")
            return html.Div(f"Error: {e}")

    return html.Div(f"404 - Page {pathname} not found")


@callback(
    Output("sidebar-accordion", "value"),
    Input("url", "pathname"),
    prevent_initial_call=False,
)
def update_sidebar_active(pathname):
    from src.dash_app.layout import PATH_TO_GROUP
    pathname = (pathname or "/").strip()
    if pathname != "/":
        pathname = pathname.rstrip("/")
    return PATH_TO_GROUP.get(pathname, "equities")


