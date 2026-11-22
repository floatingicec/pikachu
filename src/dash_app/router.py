from src.dash_app.components.page_doc_banner import render_doc_banner
# -*- coding: utf-8 -*-
import os
import sys
import importlib
import logging
import time
from dash import Input, Output, html, callback


TAB_MAP = {
    "/database": "database_tab",
    "/curve-hub": "curve_hub_tab",
    "/curve-monitor": "curve_monitor_tab",
    "/variable-workshop": "variable_workshop_tab",
    "/data-ingestion": "data_ingestion_tab",
    "/curve-cache-monitor": "curve_monitor_tab",
    "/database-viewer": "database_tab",
    "/data-ingestion-pipeline": "data_ingestion_tab",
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
    "/trade-idea-funnel": "trade_idea_funnel_tab",
    "/riskv": "rates_rv_scanner_tab",
    "/trade-expression": "trade_expression_tab",
    "/quantlib": "quantlib_tab",
    "/scenario": "scenario_tab",
    "/rates-rv": "rates_rv_scanner_tab",
    "/monte-carlo": "monte_carlo_tab",
    "/backtest": "backtest_tab",
    "/commodity": "commodity_tab",
    "/cot-positioning": "commodity_tab",
    "/tagents": "tagents_tab",
    "/ai-command": "ai_command_center_tab",
    "/ai-command-center": "ai_command_center_tab",
    "/ai-reference": "ai_reference_library_tab",
    "/quantamental": "quantamental_tab",
    "/rates-fx-signals": "rates_fx_signals_tab",
    "/cross-asset-signals": "rates_fx_signals_tab",
    "/llm": "llm_tab",
    "/research-rag": "research_rag_tab",
    "/kronos": "kronos_tab",
    "/obsidian": "obsidian_tab",
    "/fx-carry": "fx_carry_tab",
    "/demark": "demark_tab",
    "/pdf-parser": "pdf_to_md_tab",
    "/pdf-to-md": "pdf_to_md_tab",
    "/cftc": "pikachu_pretrade_tabs",
    "/positioning": "pikachu_pretrade_tabs",
    "/portfolio": "portfolio_tab",
    "/cta": "cta_analysis_tab",
    "/vol-lab": "vol_lab_tab",
    "/llm-profiles": "llm_profiles_tab",
    "/modelling": "modelling_tab",
    "/macro-alert": "macro_alert_tab",
    "/agents": "tagents_tab",
    "/xva": "xva_tab",
    "/logs": "system_logs_tab",
    "/singapore-rates": "singapore_rates_tab",
    "/interbank-liquidity": "interbank_liquidity_tab",
    "/india-rates": "interbank_liquidity_tab",
    "/riskv": "rates_rv_scanner_tab",
    "/stock-connect": "pikachu_pretrade_tabs",
    "/earnings": "quantamental_tab",
    "/factor-beta": "vision_quant_tab",
    "/factor-lib": "vision_quant_tab",
    "/pit-audit": "system_logs_tab",
    # Cluster B/C/D/G/H Canonical Route Aliases & Direct Remediations
    "/correlations": "cross_asset_tab",
    "/nowcast": "quantamental_tab",
    "/macro-regime": "macro_monitor_tab",
    "/central-bank": "cb_policy_tab",
    "/basis": "rates_rv_scanner_tab",
    "/yield-curve": "curve_hub_tab",
    "/skfolio": "portfolio_tab",
    "/risk": "portfolio_tab",
    "/market-pulse": "macro_scoring_tab",
    "/recreate": "recreate_tab",
    "/page-editor": "page_editor_tab",
    "/swap-rates": "curve_hub_tab",
    "/ois": "curve_hub_tab",
    "/sofr-monitor": "rates_tab",
    "/estr-monitor": "rates_tab",
    "/treasury-basis": "rates_rv_scanner_tab",
    "/box-trades": "rates_rv_scanner_tab",
    "/futures-basis": "rates_rv_scanner_tab",
    "/curve-spreads": "curve_hub_tab",
    "/energy": "commodity_tab",
    "/metals": "commodity_tab",
    "/ags": "commodity_tab",
    "/term-structure": "commodity_tab",
    "/regime-map": "macro_monitor_tab",
    "/policy-gap": "cb_policy_tab",
    "/risk-parity": "portfolio_tab",
    "/cvar-tail": "portfolio_tab",
    "/stress-test": "scenario_tab",
    "/liquidity-drag": "portfolio_tab",
    "/margin-analysis": "xva_tab",
    "/frtb-standard": "xva_tab",
}


def _render_error_boundary(mod_name: str, error: Exception) -> html.Div:
    """Render a resilient error boundary fallback when a tab fails to load."""
    err_msg = f"Tab '{mod_name}' encountered an error during initialization: {error}"
    try:
        import dash_mantine_components as dmc
        alert = dmc.Alert(
            children=err_msg,
            title="Service Offline",
            color="yellow",
            withCloseButton=False,
        )
    except Exception:
        import dash_bootstrap_components as dbc
        alert = dbc.Alert(
            [
                html.H5("Service Offline", className="alert-heading"),
                html.P(err_msg),
            ],
            color="warning",
            className="m-3",
        )
    return html.Div([html.Div(alert, className="p-3")], className="container-fluid")


@callback(
    Output("page-content", "children"),
    Input("url", "pathname"),
    prevent_initial_call=False,
)
def display_page(pathname):
    if os.environ.get("DASH_HOT_RELOAD") == "1":
        for _mod in (
            "src.core.dao.registry",
            "src.strategies.seasonality_scanner",
            "src.strategies.fwdscanner",
            "src.analytics.engines.roll_monitor_engine",
            "src.analytics.engines.quantlib_dash_engine",
            "src.data.basket_manager",
            "src.pricing.fx_forward_pricer",
        ):
            if _mod in sys.modules:
                try:
                    importlib.reload(sys.modules[_mod])
                except Exception:
                    pass
        if "src.dash_app.tabs.seasonality_tab" in sys.modules and "src.strategies.seasonality_scanner" in sys.modules:
            try:
                sys.modules["src.dash_app.tabs.seasonality_tab"].SeasonalityScanner = sys.modules["src.strategies.seasonality_scanner"].SeasonalityScanner
                import src.dash_app.tabs.seasonality_tab as _stab
                _stab = importlib.reload(_stab)
                if "seas-briefing-output.children" in app.callback_map:
                    app.callback_map["seas-briefing-output.children"]["callback"] = _stab.run_briefing_scan
                if "seas-wb-output.children" in app.callback_map:
                    app.callback_map["seas-wb-output.children"]["callback"] = _stab.run_wb_scan
            except Exception:
                pass

        if "src.dash_app.tabs.data_analysis_tab" in sys.modules:
            try:
                import src.dash_app.tabs.data_analysis_tab as _dat
                _dat = importlib.reload(_dat)
                for _out_id, _fn in [
                    ("da-database.options", _dat.populate_databases),
                    ("da-table.options", _dat.populate_tables),
                    ("da-analysis-results.children", _dat.run_analysis),
                    ("da-data-store.data", _dat.load_data),
                ]:
                    for _k in list(app.callback_map.keys()):
                        if _out_id in _k:
                            app.callback_map[_k]["callback"] = _fn
            except Exception:
                pass

        if "src.dash_app.tabs.cta_analysis_tab" in sys.modules:
            try:
                import src.risk.cta_momentum_engine as _cta_eng
                _cta_eng = importlib.reload(_cta_eng)
                import src.dash_app.tabs.cta_analysis_tab as _cta_tab
                _cta_tab = importlib.reload(_cta_tab)
                for _k in list(app.callback_map.keys()):
                    if "cta-output-container.children" in _k:
                        app.callback_map[_k]["callback"] = _cta_tab.update_cta_analysis
            except Exception:
                pass

        if "src.dash_app.tabs.korea_flows_tab" in sys.modules:
            try:
                import src.data.korea_flows.sync as _kfsync
                importlib.reload(_kfsync)
                import src.dash_app.tabs.korea_flows_tab as _kftab
                _kftab = importlib.reload(_kftab)
                for _k in list(app.callback_map.keys()):
                    if "bop-kpi-banner-container.children" in _k:
                        app.callback_map[_k]["callback"] = _kftab.update_bop_kpi_banner
                    elif "household-flows-container.children" in _k:
                        app.callback_map[_k]["callback"] = _kftab.update_household_flows
            except Exception as e:
                logging.warning(f"Failed to reload korea_flows: {e}")

        if "src.dash_app.tabs.fx_carry_tab" in sys.modules:
            try:
                import src.analytics.engines.fx_carry_engine as _fxc_eng
                importlib.reload(_fxc_eng)
                import src.dash_app.tabs.fx_carry_tab as _fxc_tab
                _fxc_tab = importlib.reload(_fxc_tab)
                for _k in list(app.callback_map.keys()):
                    if "fx-carry-status-msg" in _k or "fx-carry-table-container" in _k:
                        app.callback_map[_k]["callback"] = _fxc_tab.update_fx_carry
            except Exception as e:
                logging.warning(f"Failed to reload fx_carry_tab: {e}")

        if "src.dash_app.tabs.scenario_tab" in sys.modules:
            try:
                import src.dash_app.tabs.scenario_tab as _sct
                _sct = importlib.reload(_sct)
                for _k in list(app.callback_map.keys()):
                    if "scen-results-metrics.children" in _k:
                        app.callback_map[_k]["callback"] = _sct.run_scenario_optimizer_wrapper
            except Exception as e:
                logging.warning(f"Failed to reload scenario_tab: {e}")

    pathname = (pathname or "/").strip().lower()
    if pathname != "/":
        pathname = pathname.rstrip("/")
    if pathname in ("/home", ""):
        pathname = "/"

    if pathname == "/":
        try:
            from src.dash_app.tabs.home_tab import layout
            return layout() if callable(layout) else layout
        except Exception as e:
            logging.error(f"Error loading home tab: {e}")
            return _render_error_boundary("home_tab", e)
    
    mod_name = TAB_MAP.get(pathname)
    if mod_name:
        try:
            t0 = time.perf_counter()
            full_mod_name = f"src.dash_app.tabs.{mod_name}"
            was_already_loaded = full_mod_name in sys.modules
            module = importlib.import_module(full_mod_name)
            if os.environ.get("DASH_HOT_RELOAD") == "1" and not was_already_loaded:
                try:
                    module = importlib.reload(module)
                except Exception:
                    pass
            layout_fn = getattr(module, "layout", None)
            if layout_fn is None:
                return html.Div(f"Error: {mod_name} layout missing.")
            result = layout_fn() if callable(layout_fn) else layout_fn
            elapsed = time.perf_counter() - t0
            if elapsed > 1.0:
                logging.warning("Slow cold-load layout for %s (%s): %.3fs", pathname, mod_name, elapsed)
            banner = render_doc_banner(pathname)
            if banner:
                return html.Div([banner, result])
            return result
        except Exception as e:
            logging.error(f"Error loading {mod_name}: {e}")
            return _render_error_boundary(mod_name, e)

    return html.Div(f"404 - Page {pathname} not found")
