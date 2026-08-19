"""
Direct DOM Playwright Discovery & Diagnostic Audit Script for /backtest
Executes all 6 UAT inspection journeys and records DOM state, metrics, errors, and traces.
"""
import sys
import os
import json
import time
import traceback
from datetime import datetime, date, timedelta

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stderr.reconfigure(encoding='utf-8')
    except Exception:
        pass

from playwright.sync_api import sync_playwright

BASE_URL = "http://localhost:8050/backtest"
OUTPUT_JSON = "audit_backtest.json"
OUTPUT_REPORT = "docs/backtest_issue_audit.md"
STDERR_LOG = "dash_stderr.log"

def get_recent_stderr_lines(n=50):
    if os.path.exists(STDERR_LOG):
        try:
            with open(STDERR_LOG, 'r', encoding='utf-8', errors='ignore') as f:
                lines = f.readlines()
                return "".join(lines[-n:])
        except Exception:
            return ""
    return ""

def execute_dom_audit():
    print(f"🚀 Starting Direct DOM Playwright Audit on {BASE_URL}...")
    
    audit_results = []
    total_checks = 0
    passed_checks = 0
    failed_checks = 0
    
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        page = context.new_page()
        
        console_logs = []
        page.on("console", lambda msg: console_logs.append({"type": msg.type, "text": msg.text, "time": datetime.now().isoformat()}))
        page.on("pageerror", lambda err: console_logs.append({"type": "pageerror", "text": str(err), "time": datetime.now().isoformat()}))
        
        # 1. Initial Page Load
        print("--> Navigating to /backtest...")
        try:
            page.goto(BASE_URL, wait_until="networkidle", timeout=30000)
            time.sleep(2.0)
        except Exception as e:
            print(f"❌ Failed to load {BASE_URL}: {e}")
            audit_results.append({
                "id": "INIT-001",
                "journey": "Initialization",
                "test": "Page Load",
                "status": "FAIL",
                "error_type": "PAGE_LOAD_FAILED",
                "symptom": str(e),
                "dom_state": {},
                "stack_trace": get_recent_stderr_lines(30),
                "severity": "CRITICAL",
                "independent": True
            })
            browser.close()
            return audit_results

        # Helper function to extract DOM state
        def extract_dom_state(step_name):
            fe_errors = page.locator(".dash-fe-error").count()
            alerts = []
            for a in page.locator(".alert").all():
                try:
                    txt = a.inner_text().strip()
                    cls = a.get_attribute("class") or ""
                    if txt:
                        alerts.append({"text": txt, "class": cls})
                except Exception:
                    pass
                    
            plots = []
            for plot in page.locator(".js-plotly-plot").all():
                try:
                    box = plot.bounding_box()
                    svg_count = plot.locator("svg.main-svg").count()
                    plots.append({
                        "id": plot.get_attribute("id") or "unknown",
                        "width": box["width"] if box else 0,
                        "height": box["height"] if box else 0,
                        "has_svg": svg_count > 0
                    })
                except Exception:
                    pass
                    
            tables = []
            for tbl in page.locator(".dash-table-container").all():
                try:
                    rows = tbl.locator("tbody tr").count()
                    cols = tbl.locator("thead th").count()
                    tables.append({"rows": rows, "cols": cols})
                except Exception:
                    pass
                    
            cards = []
            for c in page.locator("#bt-main-content .card").all():
                try:
                    cards.append(c.inner_text().strip().replace("\n", " | "))
                except Exception:
                    pass
                    
            return {
                "step": step_name,
                "fe_error_count": fe_errors,
                "alerts": alerts,
                "plots": plots,
                "tables": tables,
                "metric_cards": cards,
                "console_errors": [c for c in console_logs[-10:] if c["type"] in ("error", "pageerror")]
            }

        # Helper to set dropdown value
        def select_dropdown(selector, value):
            try:
                # Try clicking Dash React-Select dropdown
                dropdown = page.locator(selector).first
                dropdown.click(timeout=3000)
                time.sleep(0.3)
                # Type or find option
                option = page.locator(f".Select-option:has-text('{value}'), .Select-menu-outer div:has-text('{value}')").first
                if option.is_visible():
                    option.click(timeout=3000)
                else:
                    page.keyboard.type(str(value))
                    page.keyboard.press("Enter")
                time.sleep(0.5)
                return True
            except Exception as ex:
                return False

        # Helper to run test step
        def run_test_step(journey_name, test_name, action_fn, check_fn, severity="HIGH"):
            nonlocal total_checks, passed_checks, failed_checks
            total_checks += 1
            print(f"  [{journey_name}] Testing: {test_name}...")
            
            t0 = time.time()
            stderr_before = get_recent_stderr_lines(10)
            try:
                action_fn()
                time.sleep(1.5) # Wait for callback
                t_elapsed = int((time.time() - t0) * 1000)
                dom_state = extract_dom_state(test_name)
                
                success, issue_desc, error_type = check_fn(dom_state, t_elapsed)
                stderr_after = get_recent_stderr_lines(20)
                new_stderr = stderr_after if stderr_after != stderr_before else ""
                
                if success:
                    passed_checks += 1
                    print(f"    ✅ PASS in {t_elapsed}ms")
                    audit_results.append({
                        "id": f"BT-{total_checks:03d}",
                        "journey": journey_name,
                        "test": test_name,
                        "status": "PASS",
                        "latency_ms": t_elapsed,
                        "dom_state": dom_state
                    })
                else:
                    failed_checks += 1
                    print(f"    ❌ FAIL ({error_type}): {issue_desc}")
                    audit_results.append({
                        "id": f"BT-{total_checks:03d}",
                        "journey": journey_name,
                        "test": test_name,
                        "status": "FAIL",
                        "latency_ms": t_elapsed,
                        "error_type": error_type,
                        "symptom": issue_desc,
                        "dom_state": dom_state,
                        "stack_trace": new_stderr,
                        "severity": severity,
                        "independent": True if "UNCAUGHT" in error_type or "DATA_EMPTY" in error_type else False
                    })
            except Exception as e:
                failed_checks += 1
                t_elapsed = int((time.time() - t0) * 1000)
                print(f"    💥 CRASH EXCEPTION: {e}")
                audit_results.append({
                    "id": f"BT-{total_checks:03d}",
                    "journey": journey_name,
                    "test": test_name,
                    "status": "FAIL",
                    "latency_ms": t_elapsed,
                    "error_type": "ACTION_EXECUTION_EXCEPTION",
                    "symptom": str(e),
                    "dom_state": extract_dom_state(test_name),
                    "stack_trace": traceback.format_exc() + "\n" + get_recent_stderr_lines(20),
                    "severity": severity,
                    "independent": True
                })

        # =========================================================================
        # JOURNEY 1: FX Gamma Single Backtest & Parameter Variations
        # =========================================================================
        print("\n=== Journey 1: FX Gamma Straddle Single Strategy Traversal ===")
        
        # J1.1 Baseline USDKRW 1W Short Straddle Tokyo Fix
        def j1_1_act():
            select_dropdown("#bt-symbol", "USDKRW Curncy")
            select_dropdown("#bt-strategy", "⚡ FX Gamma Straddle")
            page.locator("#bt-run-btn").click(timeout=5000)
            
        def j1_1_chk(dom, ms):
            if dom["fe_error_count"] > 0:
                return False, "Dash frontend error modal (.dash-fe-error) displayed", "CRASH_UNCAUGHT_EXCEPTION"
            valid_plots = [p for p in dom["plots"] if p["height"] > 100]
            if not valid_plots:
                return False, "No active Plotly chart rendered in results viewport", "BLANK_PLOT"
            if not dom["metric_cards"]:
                return False, "Metric summary cards are missing", "MISSING_METRICS"
            return True, "Success", ""
            
        run_test_step("Journey 1: FX Gamma", "Baseline USDKRW 1W Tokyo Fix", j1_1_act, j1_1_chk)

        # J1.2 Tenor Variations (1M, 3M, 1Y)
        for tenor_val in ["1M", "3M", "1Y"]:
            def j1_tenor_act(t=tenor_val):
                select_dropdown("#bt-dynamic-params .Select", t)
                page.locator("#bt-run-btn").click(timeout=5000)
            def j1_tenor_chk(dom, ms, t=tenor_val):
                if dom["fe_error_count"] > 0:
                    return False, f"Crash modal on tenor {t}", "CRASH_UNCAUGHT_EXCEPTION"
                if not any(p["height"] > 100 for p in dom["plots"]):
                    return False, f"Plotly chart failed on tenor {t}", "BLANK_PLOT"
                return True, "Success", ""
            run_test_step("Journey 1: FX Gamma", f"Tenor Variation: {tenor_val}", j1_tenor_act, j1_tenor_chk)

        # J1.3 Hedging Frequencies (London Fix, NY Close, 4h Intraday, No Hedge)
        for freq_label in ["Daily at London Fix", "Daily at NY Close", "4-Hourly Intraday", "No Delta Hedge"]:
            def j1_freq_act(f=freq_label):
                select_dropdown("#bt-dynamic-params", f)
                page.locator("#bt-run-btn").click(timeout=5000)
            def j1_freq_chk(dom, ms, f=freq_label):
                if dom["fe_error_count"] > 0:
                    return False, f"Crash modal on hedging freq {f}", "CRASH_UNCAUGHT_EXCEPTION"
                if not any(p["height"] > 100 for p in dom["plots"]):
                    return False, f"Plotly chart failed on hedging freq {f}", "BLANK_PLOT"
                return True, "Success", ""
            run_test_step("Journey 1: FX Gamma", f"Hedging Frequency: {freq_label}", j1_freq_act, j1_freq_chk)

        # J1.4 Long Straddle vs Short Straddle
        def j1_dir_act():
            page.locator("label:has-text('Long Straddle')").click(timeout=3000)
            page.locator("#bt-run-btn").click(timeout=5000)
        def j1_dir_chk(dom, ms):
            if dom["fe_error_count"] > 0:
                return False, "Crash modal on Long Straddle toggle", "CRASH_UNCAUGHT_EXCEPTION"
            return True, "Success", ""
        run_test_step("Journey 1: FX Gamma", "Direction: Long Straddle", j1_dir_act, j1_dir_chk)

        # =========================================================================
        # JOURNEY 2: Cross-Asset Strategy Template Matrix
        # =========================================================================
        print("\n=== Journey 2: Cross-Asset Strategy Templates ===")
        
        strategies = [
            ("cross_fx_vecm", "G10 Policy Decoupling"),
            ("global_rates_pca", "US Treasury Curve Steepener"),
            ("krw_flow", "Asian EM FX Carry"),
            ("momentum", "Real Assets"),
            ("breakout", "Commodity Backwardation"),
            ("vol_risk", "Equity Tail-Risk & Vol Skew"),
            ("mean_reversion", "Macro Regime"),
            ("sma_crossover", "Asian Microstructure SMA"),
            ("rsi_oscillator", "RSI Trend Oscillator")
        ]
        
        for strat_key, strat_label in strategies:
            def j2_act(s_label=strat_label):
                select_dropdown("#bt-strategy", s_label)
                time.sleep(0.5)
                page.locator("#bt-run-btn").click(timeout=5000)
            def j2_chk(dom, ms, s_label=strat_label):
                if dom["fe_error_count"] > 0:
                    return False, f"Dash callback crashed with error modal on {s_label}", "CRASH_UNCAUGHT_EXCEPTION"
                alerts = [a["text"] for a in dom["alerts"] if "danger" in a["class"] or "failed" in a["text"].lower()]
                if alerts:
                    return False, f"Error alert on {s_label}: {alerts[0]}", "STRATEGY_EXECUTION_FAILURE"
                if not any(p["height"] > 100 for p in dom["plots"]):
                    return False, f"Plotly chart not rendered for {s_label}", "BLANK_PLOT"
                return True, "Success", ""
            run_test_step("Journey 2: Cross-Asset", f"Template: {strat_label}", j2_act, j2_chk)

        # =========================================================================
        # JOURNEY 3: Quick Frequency Matrix Comparison
        # =========================================================================
        print("\n=== Journey 3: Quick Frequency Matrix Comparison ===")
        
        def j3_act():
            select_dropdown("#bt-strategy", "⚡ FX Gamma Straddle")
            time.sleep(0.5)
            page.locator("#bt-quick-freq-compare-btn").click(timeout=5000)
            time.sleep(1.0)
            page.locator("#bt-run-compare-btn").click(timeout=8000)
            
        def j3_chk(dom, ms):
            if dom["fe_error_count"] > 0:
                return False, "Crash modal on Quick Frequency Comparison execution", "CRASH_UNCAUGHT_EXCEPTION"
            valid_plots = [p for p in dom["plots"] if p["height"] > 100]
            if len(valid_plots) < 2:
                return False, f"Expected 2 comparative charts (Cumulative Returns & Drawdowns), found {len(valid_plots)}", "MISSING_COMPARATIVE_CHARTS"
            if not dom["tables"] or dom["tables"][0]["rows"] < 5:
                return False, f"Comparative Scorecard table missing or has < 5 rows: {dom['tables']}", "INCOMPLETE_SCORECARD"
            return True, "Success", ""
            
        run_test_step("Journey 3: Quick Freq Matrix", "Compare All 7 Hedging Frequencies", j3_act, j3_chk)

        # =========================================================================
        # JOURNEY 4: Custom Multi-Strategy Basket Management
        # =========================================================================
        print("\n=== Journey 4: Custom Multi-Strategy Basket Management ===")
        
        def j4_act():
            # 1. Clear basket
            page.locator("#bt-clear-basket-btn").click(timeout=5000)
            time.sleep(0.5)
            # 2. Add Strategy 1: Momentum
            select_dropdown("#bt-strategy", "Real Assets & Inflation Hedge")
            time.sleep(0.5)
            page.locator("#bt-add-basket-btn").click(timeout=5000)
            time.sleep(0.5)
            # 3. Add Strategy 2: Mean Reversion
            select_dropdown("#bt-strategy", "Macro Regime & Political Cycles")
            time.sleep(0.5)
            page.locator("#bt-add-basket-btn").click(timeout=5000)
            time.sleep(0.5)
            # 4. Add Strategy 3: Vol Risk
            select_dropdown("#bt-strategy", "Equity Tail-Risk & Volatility Skew")
            time.sleep(0.5)
            page.locator("#bt-add-basket-btn").click(timeout=5000)
            time.sleep(0.5)
            # 5. Run Comparison
            page.locator("#bt-run-compare-btn").click(timeout=8000)
            
        def j4_chk(dom, ms):
            if dom["fe_error_count"] > 0:
                return False, "Crash modal on Custom Multi-Strategy comparison", "CRASH_UNCAUGHT_EXCEPTION"
            if not dom["tables"] or dom["tables"][0]["rows"] < 3:
                return False, f"Comparative Scorecard table expected 3 rows, found: {dom['tables']}", "INCOMPLETE_SCORECARD"
            return True, "Success", ""
            
        run_test_step("Journey 4: Custom Basket", "Add 3 Custom Strategies & Run Comparison", j4_act, j4_chk)

        # =========================================================================
        # JOURNEY 5: Vectorized vs Event-Driven Mode Comparison
        # =========================================================================
        print("\n=== Journey 5: Vectorized vs Event-Driven Mode Fidelity ===")
        
        # J5.1 Vectorized Mode
        def j5_vec_act():
            select_dropdown("#bt-strategy", "Asian Microstructure & Foreign Flow")
            page.locator("label:has-text('Vectorized')").click(timeout=3000)
            page.locator("#bt-run-btn").click(timeout=5000)
        def j5_vec_chk(dom, ms):
            if dom["fe_error_count"] > 0:
                return False, "Vectorized mode crashed", "CRASH_UNCAUGHT_EXCEPTION"
            return True, "Success", ""
        run_test_step("Journey 5: Mode Comparison", "Vectorized Mode Execution", j5_vec_act, j5_vec_chk)

        # J5.2 Event-Driven Mode
        def j5_evt_act():
            page.locator("label:has-text('Event-Driven')").click(timeout=3000)
            page.locator("#bt-run-btn").click(timeout=5000)
        def j5_evt_chk(dom, ms):
            if dom["fe_error_count"] > 0:
                return False, "Event-Driven mode crashed with error modal", "CRASH_UNCAUGHT_EXCEPTION"
            if not dom["tables"] or dom["tables"][0]["rows"] == 0:
                return False, "Event-driven mode failed to produce Trade Execution Ledger rows", "EMPTY_TRADE_LEDGER"
            return True, "Success", ""
        run_test_step("Journey 5: Mode Comparison", "Event-Driven Mode Execution", j5_evt_act, j5_evt_chk)

        # =========================================================================
        # JOURNEY 6: Boundary, Negative & Stress Edge Cases
        # =========================================================================
        print("\n=== Journey 6: Boundary, Negative & Edge Cases ===")
        
        # J6.1 Inverted Dates (Start Date > End Date)
        def j6_1_act():
            page.locator("#bt-start").fill(date.today().isoformat())
            page.locator("#bt-end").fill((date.today() - timedelta(days=90)).isoformat())
            page.locator("#bt-run-btn").click(timeout=5000)
        def j6_1_chk(dom, ms):
            if dom["fe_error_count"] > 0:
                return False, "Inverted date range caused Dash backend crash modal", "CRASH_UNCAUGHT_EXCEPTION"
            # Should show warning or empty clean state
            return True, "Success", ""
        run_test_step("Journey 6: Edge Cases", "Inverted Date Range (Start > End)", j6_1_act, j6_1_chk, severity="MEDIUM")

        # J6.2 Zero Initial Capital
        def j6_2_act():
            page.locator("#bt-start").fill((date.today() - timedelta(days=90)).isoformat())
            page.locator("#bt-end").fill(date.today().isoformat())
            page.locator("#bt-capital").fill("0")
            page.locator("#bt-run-btn").click(timeout=5000)
        def j6_2_chk(dom, ms):
            if dom["fe_error_count"] > 0:
                return False, "Zero initial capital caused unhandled DivideByZero error modal", "CRASH_DIVIDE_BY_ZERO"
            return True, "Success", ""
        run_test_step("Journey 6: Edge Cases", "Zero Initial Capital ($0)", j6_2_act, j6_2_chk, severity="HIGH")

        # J6.3 Extreme Commission (1000 bps)
        def j6_3_act():
            page.locator("#bt-capital").fill("100000")
            page.locator("#bt-comm").fill("1000")
            page.locator("#bt-run-btn").click(timeout=5000)
        def j6_3_chk(dom, ms):
            if dom["fe_error_count"] > 0:
                return False, "1000 bps commission caused unhandled callback error", "CRASH_UNCAUGHT_EXCEPTION"
            return True, "Success", ""
        run_test_step("Journey 6: Edge Cases", "Extreme Commission (1000 bps)", j6_3_act, j6_3_chk, severity="LOW")

        # J6.4 Empty Comparison Basket Run Click
        def j6_4_act():
            page.locator("#bt-clear-basket-btn").click(timeout=5000)
            time.sleep(0.5)
            page.locator("#bt-run-compare-btn").click(timeout=5000)
        def j6_4_chk(dom, ms):
            if dom["fe_error_count"] > 0:
                return False, "Running empty comparison basket caused unhandled crash", "CRASH_UNCAUGHT_EXCEPTION"
            # Should have alert saying basket is empty
            alerts = [a["text"] for a in dom["alerts"] if "empty" in a["text"].lower()]
            if not alerts:
                return False, "Expected diagnostic alert 'Comparison basket is empty!', but none rendered", "MISSING_DIAGNOSTIC_ALERT"
            return True, "Success", ""
        run_test_step("Journey 6: Edge Cases", "Run Empty Comparison Basket", j6_4_act, j6_4_chk, severity="LOW")

        browser.close()

    # Save JSON report
    print(f"\n📊 Consolidating results: Total: {total_checks} | Passed: {passed_checks} | Failed: {failed_checks}")
    with open(OUTPUT_JSON, "w", encoding="utf-8") as f:
        json.dump(audit_results, f, indent=2)
    print(f"✅ Saved machine-readable audit to {OUTPUT_JSON}")

    # Generate Markdown Report
    generate_markdown_report(audit_results, total_checks, passed_checks, failed_checks)

def generate_markdown_report(audit, total, passed, failed):
    health_score = (passed / total * 100.0) if total > 0 else 0.0
    failed_items = [x for x in audit if x["status"] == "FAIL"]
    
    report_lines = [
        "# 📊 Comprehensive Direct DOM Bug & Vulnerability Diagnostic Report: `/backtest`",
        "",
        f"**Audit Execution Timestamp:** `{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}`  ",
        f"**Environment:** Dash Framework at `http://localhost:8050/backtest` via Playwright Headless Chromium  ",
        f"**Health Score:** `{health_score:.1f}%` ({passed}/{total} Checks Passed)  ",
        "",
        "---",
        "",
        "## 🎯 Executive Health Summary",
        "",
        "| Metric | Value | Status |",
        "| :--- | :--- | :--- |",
        f"| **Total DOM Checks Executed** | `{total}` | 🏁 Completed |",
        f"| **Checks Passed** | `{passed}` | ✅ Green |",
        f"| **Checks Failed / Anomalies** | `{failed}` | ❌ Action Required |",
        f"| **Platform Stability Rating** | `{health_score:.1f}%` | {'🟢 STABLE' if health_score > 90 else '🟡 VULNERABLE' if health_score > 70 else '🔴 CRITICAL'} |",
        "",
        "---",
        "",
        "## 🚨 Defect & Vulnerability Inventory",
        ""
    ]
    
    if not failed_items:
        report_lines.append("🎉 **Zero Defects Found!** All 6 user journeys completed flawlessly through direct DOM control.")
    else:
        report_lines.append("| ID | Journey | Test Name | Error Type | Severity | Independent Root Cause | Symptom |")
        report_lines.append("| :--- | :--- | :--- | :--- | :--- | :--- | :--- |")
        for it in failed_items:
            report_lines.append(f"| `{it['id']}` | {it['journey']} | **{it['test']}** | `{it.get('error_type', 'UNKNOWN')}` | **{it.get('severity', 'HIGH')}** | `{'YES' if it.get('independent') else 'NO'}` | {it.get('symptom', '')} |")
            
        report_lines.extend([
            "",
            "---",
            "",
            "## 🔍 Deep-Dive Root Cause & DOM Diagnostic Analysis",
            ""
        ])
        
        for it in failed_items:
            report_lines.extend([
                f"### ❌ Defect `{it['id']}`: {it['test']} ({it['journey']})",
                f"- **Severity:** `{it.get('severity', 'HIGH')}`",
                f"- **Error Type:** `{it.get('error_type', 'UNKNOWN')}`",
                f"- **Symptom:** {it.get('symptom', '')}",
                f"- **Latency:** `{it.get('latency_ms', 0)}ms`",
                f"- **DOM Alerts Present:** `{json.dumps(it.get('dom_state', {}).get('alerts', []))}`",
                f"- **Frontend Modal Count:** `{it.get('dom_state', {}).get('fe_error_count', 0)}`",
                ""
            ])
            if it.get('stack_trace'):
                report_lines.extend([
                    "**Backend Stack Trace excerpt:**",
                    "```text",
                    it['stack_trace'].strip(),
                    "```",
                    ""
                ])
                
    report_lines.extend([
        "",
        "---",
        "",
        "## 🛠️ Prioritized Remediation Roadmap (For Subsequent TDD Pass)",
        "",
        "1. **Eliminate Uncaught Exception Modals**: Wrap callback logic in defensive error boundaries returning `dbc.Alert(..., color='warning')` on edge inputs (e.g. inverted dates, zero capital).",
        "2. **Ensure Trade Ledger Consistency**: Guarantee all strategies in Event-Driven mode generate valid round-trip trade fill tables.",
        "3. **Multi-Strategy Comparative Alignment**: Verify all comparative basket traces align properly on shared datetime indices.",
        "",
        "*(Report generated automatically via Playwright Direct DOM Browser Automation)*"
    ])
    
    os.makedirs(os.path.dirname(OUTPUT_REPORT), exist_ok=True)
    with open(OUTPUT_REPORT, "w", encoding="utf-8") as f:
        f.write("\n".join(report_lines))
    print(f"✅ Generated comprehensive Markdown audit report at {OUTPUT_REPORT}")

if __name__ == "__main__":
    execute_dom_audit()
