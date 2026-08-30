import sys, os, importlib, time
sys.path.insert(0, os.path.abspath("."))

tab_names = [
    "home_tab", "fx_carry_tab", "macro_surprise_tab", "macro_scoring_tab", "macro_monitor_tab",
    "commodity_tab", "macro_alert_tab", "portfolio_tab", "ai_command_center_tab", "llm_tab",
    "rates_tab", "curve_hub_tab", "curve_monitor_tab", "backtest_tab", "event_study_tab",
    "fxvol_tab", "vol_lab_tab", "ai_reference_library_tab", "trade_idea_funnel_tab", "tagents_tab",
    "quantlib_tab", "monte_carlo_tab", "scenario_tab", "cross_asset_tab", "signal_radar_tab",
    "kronos_tab", "cta_analysis_tab", "seasonality_tab", "cfets_tab", "quantamental_tab",
    "demark_tab", "rates_rv_scanner_tab", "equity_tab", "korea_flows_tab", "cb_policy_tab",
    "bond_issuance_tab", "trade_scanner_tab", "trade_expression_tab", "pikachu_pretrade_tabs",
    "xva_tab", "database_tab", "data_ingestion_tab", "variable_workshop_tab", "pdf_to_md_tab",
    "obsidian_tab", "vision_quant_tab", "bfix_tab", "data_analysis_tab"
]

passed = 0
failed = 0
for name in tab_names:
    t0 = time.time()
    print(f"Testing {name} ... ", end="", flush=True)
    try:
        mod = importlib.import_module(f"src.dash_app.tabs.{name}")
        l = mod.layout() if callable(getattr(mod, "layout", None)) else getattr(mod, "layout", None)
        print(f"PASS ({time.time()-t0:.2f}s)", flush=True)
        passed += 1
    except Exception as e:
        print(f"FAIL ({time.time()-t0:.2f}s): {e}", flush=True)
        failed += 1

print(f"\nAudit complete: {passed} PASSED, {failed} FAILED", flush=True)
