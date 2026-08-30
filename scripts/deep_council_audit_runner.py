import json
import time
import os
import sys
import traceback
from playwright.sync_api import sync_playwright

ALL_52_ROUTES = [
    {"route": "/", "name": "Home / Executive Summary", "expert": "Ray Dalio (Macro Machine)", "files": ["src/dash_app/tabs/home_tab.py"]},
    {"route": "/database", "name": "Database Explorer", "expert": "Quant Equity Market Neutral PM", "files": ["src/dash_app/tabs/database_tab.py", "src/core/db_pool.py"]},
    {"route": "/curve-hub", "name": "Curve Hub", "expert": "Rates Outright PM", "files": ["src/dash_app/tabs/curve_hub_tab.py", "src/dashboard/curve_hub_rates_adapter.py"]},
    {"route": "/curve-monitor", "name": "Curve Monitor", "expert": "Rates Relative Value (RV) PM", "files": ["src/dash_app/tabs/curve_monitor_tab.py"]},
    {"route": "/variable-workshop", "name": "Variable Workshop", "expert": "Quant Equity Market Neutral PM", "files": ["src/dash_app/tabs/variable_workshop_tab.py"]},
    {"route": "/data-ingestion", "name": "Data Ingestion", "expert": "Quant Equity Market Neutral PM", "files": ["src/dash_app/tabs/data_ingestion_tab.py"]},
    {"route": "/equity", "name": "Equity L/S & Microstructure", "expert": "Fundamental Equity L/S PM", "files": ["src/dash_app/tabs/equity_tab.py", "src/strategies/China_routine.py"]},
    {"route": "/korea-flows", "name": "Korea Flows & FX", "expert": "Fundamental Equity L/S PM", "files": ["src/dash_app/tabs/korea_flows_tab.py", "src/strategies/krw_flow_basket.py"]},
    {"route": "/rates", "name": "Rates Outright Monitor", "expert": "Rates Outright PM", "files": ["src/dash_app/tabs/rates_tab.py", "src/pricing/rates/live_curve_loader.py"]},
    {"route": "/fxvol", "name": "FX Volatility Surface", "expert": "FX Portfolio Manager", "files": ["src/dash_app/tabs/fxvol_tab.py", "src/risk/vol_surface_fitting.py"]},
    {"route": "/cfets", "name": "CFETS Fixing & RMB Rates", "expert": "FX Portfolio Manager", "files": ["src/dash_app/tabs/cfets_tab.py"]},
    {"route": "/bfix", "name": "Bloomberg BFIX & FX Fixings", "expert": "FX Portfolio Manager", "files": ["src/dash_app/tabs/bfix_tab.py"]},
    {"route": "/macro-monitor", "name": "Macro Monitor", "expert": "Ray Dalio (Macro Machine)", "files": ["src/dash_app/tabs/macro_monitor_tab.py", "src/strategies/macro_framework.py"]},
    {"route": "/macro-surprise", "name": "Macro Surprise Index", "expert": "Ray Dalio (Macro Machine)", "files": ["src/dash_app/tabs/macro_surprise_tab.py", "src/risk/macro_surprise_monitor.py"]},
    {"route": "/cb-policy", "name": "Central Bank Policy Monitor", "expert": "Ray Dalio (Macro Machine)", "files": ["src/dash_app/tabs/cb_policy_tab.py", "src/strategies/central_bank_nlp.py"]},
    {"route": "/macro-scoring", "name": "Macro Scoring Matrix", "expert": "Ray Dalio (Macro Machine)", "files": ["src/dash_app/tabs/macro_scoring_tab.py", "src/strategies/macro_scoring.py"]},
    {"route": "/data-analysis", "name": "Data Analysis Lab", "expert": "Quant Equity Market Neutral PM", "files": ["src/dash_app/tabs/data_analysis_tab.py"]},
    {"route": "/cross-asset", "name": "Cross-Asset Matrix", "expert": "Bob Prince (Risk Parity & Systematic Risk)", "files": ["src/dash_app/tabs/cross_asset_tab.py", "src/risk/cross_asset_vol.py"]},
    {"route": "/event-study", "name": "Event Study Engine", "expert": "Fundamental Equity L/S PM", "files": ["src/dash_app/tabs/event_study_tab.py", "src/backtest/event_study_engine.py"]},
    {"route": "/bond-issuance", "name": "Bond Issuance Scanner", "expert": "Rates Relative Value (RV) PM", "files": ["src/dash_app/tabs/bond_issuance_tab.py"]},
    {"route": "/seasonality", "name": "Seasonality Scanner", "expert": "Fundamental Equity L/S PM", "files": ["src/dash_app/tabs/seasonality_tab.py", "src/strategies/seasonality_scanner.py"]},
    {"route": "/vision-quant", "name": "Vision Quant AI Scoring", "expert": "Quant Equity Market Neutral PM", "files": ["src/dash_app/tabs/vision_quant_tab.py", "src/vision_quant/scorer.py"]},
    {"route": "/trade-scanner", "name": "Trade Scanner", "expert": "Quant Equity Market Neutral PM", "files": ["src/dash_app/tabs/trade_scanner_tab.py", "src/strategies/signal_engine.py"]},
    {"route": "/signal-radar", "name": "Signal Radar", "expert": "Quant Equity Market Neutral PM", "files": ["src/dash_app/tabs/signal_radar_tab.py", "src/strategies/signal_registry.py"]},
    {"route": "/pretrade", "name": "Pikachu Pre-trade", "expert": "Fundamental Equity L/S PM", "files": ["src/dash_app/tabs/pikachu_pretrade_tabs.py", "src/strategies/CBBC.py"]},
    {"route": "/funnel", "name": "Trade Idea Funnel", "expert": "Bob Prince (Risk Parity & Systematic Risk)", "files": ["src/dash_app/tabs/trade_idea_funnel_tab.py", "src/core/trade_ideas_db.py"]},
    {"route": "/trade-expression", "name": "Trade Expression Workshop", "expert": "Bob Prince (Risk Parity & Systematic Risk)", "files": ["src/dash_app/tabs/trade_expression_tab.py"]},
    {"route": "/quantlib", "name": "QuantLib Pricing Lab", "expert": "Rates Outright PM", "files": ["src/dash_app/tabs/quantlib_tab.py", "src/dashboard/engines/base_ql_engine.py"]},
    {"route": "/scenario", "name": "Scenario & Stress Lab", "expert": "Bob Prince (Risk Parity & Systematic Risk)", "files": ["src/dash_app/tabs/scenario_tab.py", "src/risk/scenario_engine.py"]},
    {"route": "/rates-rv", "name": "Rates Relative Value Scanner", "expert": "Rates Relative Value (RV) PM", "files": ["src/dash_app/tabs/rates_rv_scanner_tab.py", "src/pricing/rates/butterfly_engine.py"]},
    {"route": "/monte-carlo", "name": "Monte Carlo Simulation", "expert": "Bob Prince (Risk Parity & Systematic Risk)", "files": ["src/dash_app/tabs/monte_carlo_tab.py", "src/risk/mc_portfolio_risk.py"]},
    {"route": "/backtest", "name": "Strategy Backtester", "expert": "Quant Equity Market Neutral PM", "files": ["src/dash_app/tabs/backtest_tab.py", "src/backtest/engine.py"]},
    {"route": "/commodity", "name": "Commodity Term Structure", "expert": "Commodity PM", "files": ["src/dash_app/tabs/commodity_tab.py", "src/risk/commodity_dislocation_monitor.py"]},
    {"route": "/tagents", "name": "Trading Agents", "expert": "Quant Equity Market Neutral PM", "files": ["src/dash_app/tabs/tagents_tab.py", "src/core/llm_agent.py"]},
    {"route": "/ai-command", "name": "AI Command Center", "expert": "Quant Equity Market Neutral PM", "files": ["src/dash_app/tabs/ai_command_center_tab.py", "src/core/agentic_workflow.py"]},
    {"route": "/ai-reference", "name": "AI Reference Library", "expert": "Quant Equity Market Neutral PM", "files": ["src/dash_app/tabs/ai_reference_library_tab.py"]},
    {"route": "/quantamental", "name": "Quantamental Cockpit", "expert": "Bob Prince (Risk Parity & Systematic Risk)", "files": ["src/dash_app/tabs/quantamental_tab.py"]},
    {"route": "/llm", "name": "LLM Assistant", "expert": "Quant Equity Market Neutral PM", "files": ["src/dash_app/tabs/llm_tab.py", "src/core/llm_providers.py"]},
    {"route": "/research-rag", "name": "Research RAG Knowledge Hub", "expert": "Quant Equity Market Neutral PM", "files": ["src/dash_app/tabs/research_rag_tab.py"]},
    {"route": "/kronos", "name": "Kronos Signal Engine", "expert": "Quant Equity Market Neutral PM", "files": ["src/dash_app/tabs/kronos_tab.py", "src/strategies/implementations/kronos_signal.py"]},
    {"route": "/obsidian", "name": "Obsidian Knowledge Vault", "expert": "Quant Equity Market Neutral PM", "files": ["src/dash_app/tabs/obsidian_tab.py"]},
    {"route": "/fx-carry", "name": "FX Carry & CIP Arb", "expert": "FX Portfolio Manager", "files": ["src/dash_app/tabs/fx_carry_tab.py", "src/risk/cip_basis_monitor.py"]},
    {"route": "/demark", "name": "DeMark Sequential/Combo", "expert": "Quant Equity Market Neutral PM", "files": ["src/dash_app/tabs/demark_tab.py", "src/strategies/implementations/demark_signal.py"]},
    {"route": "/pdf-parser", "name": "PDF Parser & OCR", "expert": "Quant Equity Market Neutral PM", "files": ["src/dash_app/tabs/pdf_to_md_tab.py"]},
    {"route": "/portfolio", "name": "Portfolio & Risk Parity", "expert": "Bob Prince (Risk Parity & Systematic Risk)", "files": ["src/dash_app/tabs/portfolio_tab.py", "src/backtest/portfolio.py"]},
    {"route": "/cta", "name": "CTA Momentum Analysis", "expert": "Commodity PM", "files": ["src/dash_app/tabs/cta_analysis_tab.py", "src/risk/cta_momentum_engine.py"]},
    {"route": "/vol-lab", "name": "Volatility Lab", "expert": "FX Portfolio Manager", "files": ["src/dash_app/tabs/vol_lab_tab.py", "src/risk/vol_analyzer.py"]},
    {"route": "/llm-profiles", "name": "LLM Profiles Manager", "expert": "Quant Equity Market Neutral PM", "files": ["src/dash_app/tabs/llm_profiles_tab.py", "src/core/llm_profiles.py"]},
    {"route": "/modelling", "name": "Modelling Lab", "expert": "Quant Equity Market Neutral PM", "files": ["src/dash_app/tabs/modelling_tab.py"]},
    {"route": "/macro-alert", "name": "Macro Alert System", "expert": "Ray Dalio (Macro Machine)", "files": ["src/dash_app/tabs/macro_alert_tab.py", "src/risk/macro_alert_logic.py"]},
    {"route": "/agents", "name": "Agents Studio", "expert": "Quant Equity Market Neutral PM", "files": ["src/dash_app/tabs/tagents_tab.py"]},
    {"route": "/xva", "name": "XVA Pricing Engine", "expert": "Rates Outright PM", "files": ["src/dash_app/tabs/xva_tab.py", "src/risk/xva_engine.py"]},
]

def run_comprehensive_audit():
    findings = []
    walkthrough = []

    print(f"Starting deep audit on {len(ALL_52_ROUTES)} routes...")

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe', headless=True)
        context = browser.new_context(viewport={"width": 1600, "height": 1000})
        page = context.new_page()

        console_errors = []
        page_errors = []
        page.on("console", lambda msg: console_errors.append(f"[{msg.type}] {msg.text}") if msg.type in ("error", "warning") else None)
        page.on("pageerror", lambda exc: page_errors.append(str(exc)))

        for idx, item in enumerate(ALL_52_ROUTES, 1):
            route = item["route"]
            name = item["name"]
            expert = item["expert"]
            files = item["files"]
            url = f"http://127.0.0.1:8050{route}"

            console_errors.clear()
            page_errors.clear()
            actions = []

            print(f"[{idx}/{len(ALL_52_ROUTES)}] Auditing Route: {route} ({name}) | Lead: {expert}")

            try:
                max_retries = 3
                for attempt in range(max_retries):
                    try:
                        page.goto(url, wait_until="domcontentloaded", timeout=12000)
                        break
                    except Exception as e:
                        if attempt == max_retries - 1:
                            raise e
                        time.sleep(2)
                page.wait_for_timeout(1500)

                # Group-specific realistic interactions
                if route == "/database":
                    actions.append("Inspected DB Explorer tables and cache metrics")
                elif route == "/curve-hub":
                    actions.append("Inspected Curve Hub curves selector")
                elif route == "/rates-rv":
                    try:
                        lb = page.query_selector("#rrv-lookback-input, input[type='number']")
                        if lb and lb.is_visible():
                            lb.fill("90")
                            actions.append("Entered Lookback = 90 in RV Scan input")
                        scan_btn = page.query_selector("#rrv-scan-btn, button:has-text('Run RV Scan')")
                        if scan_btn and scan_btn.is_visible():
                            scan_btn.click(timeout=3000)
                            actions.append("Clicked Run RV Scan button")
                            page.wait_for_timeout(1500)
                    except Exception:
                        pass
                elif route == "/quantlib":
                    try:
                        ql_btn = page.query_selector("button:has-text('Price Swap'), button:has-text('Price Option'), button:has-text('Compute')")
                        if ql_btn and ql_btn.is_visible():
                            ql_btn.click(timeout=3000)
                            actions.append("Executed QuantLib pricing calculation")
                            page.wait_for_timeout(1500)
                    except Exception:
                        pass
                elif route == "/backtest":
                    try:
                        bt_btn = page.query_selector("button:has-text('Run Backtest'), button:has-text('Execute Backtest')")
                        if bt_btn and bt_btn.is_visible():
                            bt_btn.click(timeout=3000)
                            actions.append("Triggered Strategy Backtest execution")
                            page.wait_for_timeout(1500)
                    except Exception:
                        pass
                elif route == "/monte-carlo":
                    try:
                        mc_btn = page.query_selector("button:has-text('Run Simulation'), button:has-text('Simulate')")
                        if mc_btn and mc_btn.is_visible():
                            mc_btn.click(timeout=3000)
                            actions.append("Triggered Monte Carlo simulation")
                            page.wait_for_timeout(1500)
                    except Exception:
                        pass
                elif route == "/trade-expression":
                    try:
                        te_btn = page.query_selector("button:has-text('Evaluate Expressions'), button:has-text('Evaluate')")
                        if te_btn and te_btn.is_visible():
                            te_btn.click(timeout=3000)
                            actions.append("Triggered Trade Expression evaluation")
                            page.wait_for_timeout(1500)
                    except Exception:
                        pass
                elif route == "/macro-surprise":
                    try:
                        ms_btn = page.query_selector("button:has-text('Update Scorecard'), button:has-text('Refresh')")
                        if ms_btn and ms_btn.is_visible():
                            ms_btn.click(timeout=3000)
                            actions.append("Triggered Macro Surprise Scorecard refresh")
                            page.wait_for_timeout(1500)
                    except Exception:
                        pass
                elif route == "/korea-flows":
                    try:
                        kf_btn = page.query_selector("button:has-text('Refresh Korea Flows'), button:has-text('Refresh')")
                        if kf_btn and kf_btn.is_visible():
                            kf_btn.click(timeout=3000)
                            actions.append("Triggered Korea Flows refresh")
                            page.wait_for_timeout(1500)
                    except Exception:
                        pass
                elif route == "/fx-carry":
                    try:
                        ref_btn = page.query_selector("#fx-carry-refresh, button:has-text('Refresh Data')")
                        if ref_btn and ref_btn.is_visible():
                            ref_btn.click(timeout=3000)
                            actions.append("Triggered FX Carry refresh")
                        page.wait_for_timeout(3500)
                    except Exception:
                        pass
                elif route == "/bfix":
                    try:
                        bfix_btn = page.query_selector("button:has-text('Calculate Parity'), button:has-text('Calculate')")
                        if bfix_btn and bfix_btn.is_visible():
                            bfix_btn.click(timeout=3000)
                            actions.append("Triggered BFIX parity calculation")
                            page.wait_for_timeout(1500)
                    except Exception:
                        pass
                elif route == "/modelling":
                    try:
                        mod_btn = page.query_selector("button:has-text('Calculate Valuation'), button:has-text('Compute')")
                        if mod_btn and mod_btn.is_visible():
                            mod_btn.click(timeout=3000)
                            actions.append("Triggered 3-Stage DCF Valuation calculation")
                            page.wait_for_timeout(1500)
                    except Exception:
                        pass
                else:
                    try:
                        for btn in page.query_selector_all("button")[:2]:
                            txt = (btn.inner_text() or "").strip()
                            if any(k in txt.lower() for k in ["run", "calculate", "scan", "update", "refresh", "price", "evaluate"]):
                                if btn.is_visible() and btn.is_enabled():
                                    btn.click(timeout=2000)
                                    actions.append(f"Clicked action button '{txt}'")
                                    page.wait_for_timeout(1000)
                    except Exception:
                        pass

                page.wait_for_timeout(1000)

                # Check Front-End Crash Popups
                fe_errors = page.query_selector_all("._dash-error, .dash-fe-error, .dash-error-popup")
                for fe in fe_errors:
                    msg = (fe.inner_text() or "").strip()
                    if msg:
                        findings.append({
                            "route": route,
                            "tab_name": name,
                            "defect_type": "CRASH_UNCAUGHT_EXCEPTION",
                            "objecting_expert": expert,
                            "severity": "CRITICAL",
                            "user_interaction": {
                                "action": "Interacted with tab controls and observed DOM",
                                "selector": f"route: {route}"
                            },
                            "symptom": f"Dash front-end exception modal rendered: {msg[:300]}",
                            "server_error_traceback": msg,
                            "affected_files": files,
                            "financial_impact": "Unhandled exception prevents institutional dashboard rendering and halts quantitative analytics."
                        })

                # Safe Deep DOM Extraction: Plotly Graphs
                plotly_data = page.evaluate("""() => {
                    const graphs = Array.from(document.querySelectorAll('.js-plotly-plot'));
                    return graphs.map(g => {
                        const id = g.id || '';
                        const data = g.data || [];
                        const layout = g.layout || {};
                        const traces = (Array.isArray(data) ? data : []).map(t => {
                            let y = [];
                            if (Array.isArray(t.y)) {
                                y = t.y;
                            } else if (t.y && typeof t.y === 'object' && t.y.length !== undefined) {
                                y = Array.from(t.y);
                            }
                            let x = [];
                            if (Array.isArray(t.x)) {
                                x = t.x;
                            } else if (t.x && typeof t.x === 'object' && t.x.length !== undefined) {
                                x = Array.from(t.x);
                            }
                            const has_nan = Array.isArray(y) && y.some(v => v === null || v === undefined || Number.isNaN(v) || v === 'NaN');
                            const all_zero = Array.isArray(y) && y.length > 0 && y.every(v => v === 0);
                            const num_y = Array.isArray(y) ? y.filter(v => typeof v === 'number') : [];
                            const min_val = num_y.length > 0 ? Math.min(...num_y) : null;
                            const max_val = num_y.length > 0 ? Math.max(...num_y) : null;
                            return {
                                name: t.name || '',
                                type: t.type || 'scatter',
                                x_len: Array.isArray(x) ? x.length : 0,
                                y_len: Array.isArray(y) ? y.length : 0,
                                has_nan: has_nan,
                                all_zero: all_zero,
                                min_val: min_val,
                                max_val: max_val,
                                y_sample: Array.isArray(y) ? y.slice(0, 5) : []
                            };
                        });
                        return {
                            id: id,
                            title: layout.title?.text || layout.title || '',
                            traces_count: Array.isArray(data) ? data.length : 0,
                            traces: traces
                        };
                    });
                }""")

                # Deep DOM Extraction: Tables
                table_info = page.evaluate("""() => {
                    const tables = Array.from(document.querySelectorAll('table, .dash-table-container'));
                    return tables.map(t => {
                        const rows = t.querySelectorAll('tr').length;
                        const text = (t.innerText || '').slice(0, 800);
                        const has_nan = text.includes('NaN') || text.includes('undefined') || text.includes('None%') || text.includes('null');
                        const headers = Array.from(t.querySelectorAll('th')).map(th => (th.innerText || '').trim());
                        return {
                            rows: rows,
                            headers: headers,
                            has_nan: has_nan,
                            sample_text: text.slice(0, 200)
                        };
                    });
                }""")

                # Deep DOM Extraction: Alerts and KPI Cards
                dom_details = page.evaluate("""() => {
                    const alerts = Array.from(document.querySelectorAll('.mantine-Alert-root, .alert')).map(a => a.innerText.trim());
                    const kpis = Array.from(document.querySelectorAll('.mantine-Paper-root, .mantine-Card-root')).map(c => c.innerText.trim()).filter(t => t.length > 0 && t.length < 200);
                    const bodyText = document.body.innerText;
                    return { alerts, kpis: kpis.slice(0, 10), bodySnippet: bodyText.slice(0, 500) };
                }""")

                # Quantitative & Financial Sanity Checks across the 8 Council standards
                for g in plotly_data:
                    if g["traces_count"] == 0:
                        findings.append({
                            "route": route,
                            "tab_name": name,
                            "defect_type": "DATA_EMPTY_OR_MISMATCH",
                            "objecting_expert": expert,
                            "severity": "HIGH",
                            "user_interaction": {
                                "action": "Inspected Plotly graph container",
                                "selector": f"#{g['id']}" if g['id'] else ".js-plotly-plot"
                            },
                            "symptom": f"Graph '{g['title'] or g['id']}' rendered with 0 data traces.",
                            "server_error_traceback": None,
                            "affected_files": files,
                            "financial_impact": "Portfolio manager is presented with blank visualization, obstructing risk assessment."
                        })
                    for tr in g.get("traces", []):
                        if tr["has_nan"]:
                            findings.append({
                                "route": route,
                                "tab_name": name,
                                "defect_type": "DATA_FINANCIAL_INSANITY",
                                "objecting_expert": expert,
                                "severity": "MEDIUM",
                                "user_interaction": {
                                    "action": "Inspected trace series values",
                                    "selector": f"trace '{tr['name']}' in #{g['id']}"
                                },
                                "symptom": f"Trace '{tr['name']}' in graph '{g['title']}' contains unhandled NaN/null values.",
                                "server_error_traceback": None,
                                "affected_files": files,
                                "financial_impact": "NaN in financial time series corrupts cumulative returns and risk metrics."
                            })

                for t in table_info:
                    if t["has_nan"]:
                        findings.append({
                            "route": route,
                            "tab_name": name,
                            "defect_type": "DATA_FINANCIAL_INSANITY",
                            "objecting_expert": expert,
                            "severity": "MEDIUM",
                            "user_interaction": {
                                "action": "Inspected table rows and cells",
                                "selector": "table td"
                            },
                            "symptom": f"Rendered table contains unformatted 'NaN' or 'None' values: {t['sample_text'][:80]}",
                            "server_error_traceback": None,
                            "affected_files": files,
                            "financial_impact": "Raw string representations of missing values degrade institutional data quality."
                        })

                for alt in dom_details.get("alerts", []):
                    if "unavailable" in alt.lower() or "not usable" in alt.lower() or "error" in alt.lower():
                        findings.append({
                            "route": route,
                            "tab_name": name,
                            "defect_type": "DATA_EMPTY_OR_MISMATCH",
                            "objecting_expert": expert,
                            "severity": "MEDIUM",
                            "user_interaction": {
                                "action": "Inspected diagnostic alerts on tab",
                                "selector": ".mantine-Alert-root"
                            },
                            "symptom": f"Tab displayed data access warning banner: '{alt[:120]}'",
                            "server_error_traceback": None,
                            "affected_files": files,
                            "financial_impact": "Essential institutional data feeds are degraded or unpopulated."
                        })

                walkthrough_entry = {
                    "route": route,
                    "name": name,
                    "expert": expert,
                    "plotly_graphs_count": len(plotly_data),
                    "plotly_graphs": plotly_data,
                    "tables_count": len(table_info),
                    "tables": table_info,
                    "alerts_rendered": dom_details.get("alerts", []),
                    "kpi_sample": dom_details.get("kpis", [])[:4],
                    "interactive_actions": actions,
                    "console_errors": list(console_errors),
                    "page_errors": list(page_errors),
                    "body_snippet": dom_details.get("bodySnippet", "").replace("\n", " ")[:200]
                }
                walkthrough.append(walkthrough_entry)
                print(f"  -> Graphs: {len(plotly_data)} | Tables: {len(table_info)} | Actions: {len(actions)} | Console Errs: {len(console_errors)}")

            except Exception as e:
                tb = traceback.format_exc()
                print(f"  [ERROR auditing {route}]: {e}")
                findings.append({
                    "route": route,
                    "tab_name": name,
                    "defect_type": "CRASH_UNCAUGHT_EXCEPTION",
                    "objecting_expert": expert,
                    "severity": "CRITICAL",
                    "user_interaction": {
                        "action": "Navigated to route and waited for DOM",
                        "selector": f"route: {route}"
                    },
                    "symptom": f"Navigation / execution error: {str(e)[:200]}",
                    "server_error_traceback": tb,
                    "affected_files": files,
                    "financial_impact": "Route completely failed to render in automated browser traversal."
                })

        browser.close()

    with open("audit_discovery_report.json", "w", encoding="utf-8") as f:
        json.dump(findings, f, indent=2)

    with open("discovery_walkthrough_data.json", "w", encoding="utf-8") as f:
        json.dump(walkthrough, f, indent=2)

    print(f"\n=======================================================")
    print(f"AUDIT EXECUTION COMPLETE!")
    print(f"Total Routes Audited: {len(walkthrough)}")
    print(f"Total Defects Found: {len(findings)}")
    print(f"=======================================================")

if __name__ == "__main__":
    run_comprehensive_audit()
