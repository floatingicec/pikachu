# -*- coding: utf-8 -*-
"""
run_full_council_verification.py
================================
Council Lead Auditor: Full Canonical Route Playwright Browser Audit
and Verification for Institutional Remediation (Gate G7).

Features:
- Headless Chromium browser automation (single context, <= 2 context policy).
- Traversal of all canonical routes including ``/xva`` and ``/nfp-nowcast``.
- Captures previous ``#page-content`` DOM signature BEFORE SPA navigation and
  waits for actual route-specific DOM mutation + network idle (never resolves
  early on the previous route's stale ``#page-content > *``).
- Detects ``._dash-error`` / ``.dash-fe-error__title`` Dash error overlays,
  ``"Service Offline"`` boundaries, 404 responses, console errors, and uncaught
  JS ``pageerror`` exceptions — failing ``verdict`` whenever ANY error occurs.
- Project-relative output via ``PROJECT_ROOT`` (zero hardcoded drive/SMB paths).
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

PROJECT_ROOT = Path(__file__).resolve().parent
TARGET_URL = "http://127.0.0.1:8050"
SLA_MAX_LATENCY_MS = 2500.0
DOM_MUTATION_TIMEOUT_MS = 15000
NETWORK_IDLE_TIMEOUT_MS = 5000

BENIGN_CONSOLE_PATTERNS = (
    "Download the React DevTools",
    "dash_table.DataTable will be removed",
    "favicon.ico",
)

ROUTES: List[str] = [
    "/ai-command", "/ai-reference", "/backtest", "/bfix", "/bond-issuance",
    "/cb-policy", "/cfets", "/commodity", "/cross-asset", "/cta",
    "/curve-hub", "/curve-monitor", "/data-analysis", "/data-ingestion", "/database",
    "/demark", "/equity", "/event-study", "/funnel", "/fx-carry",
    "/fxvol", "/interbank-liquidity", "/korea-flows", "/kronos", "/llm",
    "/llm-profiles", "/macro-monitor", "/macro-surprise", "/macro-scoring", "/modelling",
    "/monte-carlo", "/nfp-nowcast", "/obsidian", "/page-editor", "/pdf-parser",
    "/portfolio", "/pretrade", "/quantamental", "/quantlib", "/rates",
    "/rates-rv", "/research-rag", "/scenario", "/seasonality", "/signal-radar",
    "/singapore-rates", "/tagents", "/trade-expression", "/trade-scanner",
    "/variable-workshop", "/vision-quant", "/vol-lab", "/xva",
]


def _read_page_signature(page: Any) -> str:
    """Return a compact signature of ``#page-content`` for DOM mutation detection."""
    return str(
        page.evaluate(
            """() => {
                const el = document.querySelector('#page-content');
                if (!el) return '';
                const txt = (el.innerText || '').trim().slice(0, 240);
                const firstId = el.firstElementChild ? (el.firstElementChild.id || el.firstElementChild.tagName) : '';
                return `${el.innerHTML.length}|${firstId}|${txt}`;
            }"""
        )
    )


def evaluate_route_verdict(
    *,
    sla_passed: bool,
    has_error_boundary: bool,
    has_dash_error: bool,
    is_404: bool,
    dom_changed: bool,
    active_route_errors: List[str],
    html_len: int,
) -> str:
    """Strict institutional adjudication: FAIL on any console, JS, Dash, DOM, or SLA defect."""
    if (
        sla_passed
        and dom_changed
        and html_len > 0
        and not has_error_boundary
        and not has_dash_error
        and not is_404
        and not active_route_errors
    ):
        return "PASS"
    return "FAIL"


def run_route_audit(
    target_url: str = TARGET_URL,
    routes: List[str] | None = None,
    sla_ms: float = SLA_MAX_LATENCY_MS,
) -> Dict[str, Any]:
    """Traverse all canonical Dash routes and verify DOM settlement + zero runtime errors."""
    route_list = list(routes if routes is not None else ROUTES)
    total = len(route_list)
    print("=" * 80)
    print(f"STARTING {total}-ROUTE ADVERSARIAL COUNCIL PLAYWRIGHT VERIFICATION AUDIT")
    print(f"Target URL: {target_url}")
    print(f"Gate G7 Settlement SLA Threshold: <= {sla_ms} ms")
    print("=" * 80)

    route_results: List[Dict[str, Any]] = []
    all_console_errors: List[tuple[str, str]] = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1600, "height": 1000})
        page = context.new_page()

        active_route_errors: List[str] = []

        def on_console(msg: Any) -> None:
            text = msg.text
            if msg.type == "error" and not any(b in text for b in BENIGN_CONSOLE_PATTERNS):
                active_route_errors.append(f"[console.error] {text}")

        def on_pageerror(err: Any) -> None:
            active_route_errors.append(f"[pageerror] {err}")

        def on_response(resp: Any) -> None:
            if resp.status >= 500 and "/_dash-update-component" in resp.url:
                active_route_errors.append(f"[http.{resp.status}] {resp.url}")

        page.on("console", on_console)
        page.on("pageerror", on_pageerror)
        page.on("response", on_response)

        # 1. Warm-up navigation to mount core Dash / Mantine JS bundles
        print("[Warmup] Navigating to / to initialize client application bundle...")
        t_warm_start = time.perf_counter()
        page.goto(f"{target_url}/", wait_until="networkidle", timeout=30000)
        page.wait_for_selector("#page-content > *", timeout=20000)
        t_warm_ms = (time.perf_counter() - t_warm_start) * 1000.0
        print(f"[Warmup] Ready in {t_warm_ms:.1f} ms.\n")

        # 2. Traverse every canonical route, waiting for genuine DOM replacement
        for idx, route in enumerate(route_list, start=1):
            active_route_errors.clear()
            prev_sig = _read_page_signature(page)
            t0 = time.perf_counter()

            page.evaluate(
                """(r) => {
                    window.history.pushState({}, '', r);
                    window.dispatchEvent(new Event('popstate'));
                }""",
                route,
            )

            dom_changed = True
            try:
                page.wait_for_function(
                    """([prev, targetPath]) => {
                        if (window.location.pathname !== targetPath) return false;
                        const el = document.querySelector('#page-content');
                        if (!el || el.children.length === 0) return false;
                        const txt = (el.innerText || '').trim().slice(0, 240);
                        const firstId = el.firstElementChild ? (el.firstElementChild.id || el.firstElementChild.tagName) : '';
                        const sig = `${el.innerHTML.length}|${firstId}|${txt}`;
                        return sig !== prev;
                    }""",
                    arg=[prev_sig, route],
                    timeout=DOM_MUTATION_TIMEOUT_MS,
                )
            except PlaywrightTimeoutError:
                dom_changed = False

            try:
                page.wait_for_load_state("networkidle", timeout=NETWORK_IDLE_TIMEOUT_MS)
            except PlaywrightTimeoutError:
                pass

            settlement_ms = (time.perf_counter() - t0) * 1000.0

            dom_state = page.evaluate(
                """() => {
                    const el = document.querySelector('#page-content');
                    const text = el ? (el.innerText || '') : '';
                    const htmlLen = el ? (el.innerHTML || '').length : 0;
                    const dashErrNodes = document.querySelectorAll(
                        '._dash-error, .dash-fe-error__title, .dash-error-card'
                    );
                    const dashErrTexts = Array.from(dashErrNodes).map(n => (n.innerText || '').trim()).filter(Boolean);
                    return {
                        text,
                        htmlLen,
                        hasDashError: dashErrNodes.length > 0,
                        dashErrTexts,
                    };
                }"""
            )

            page_text = dom_state["text"]
            html_len = int(dom_state["htmlLen"])
            has_dash_error = bool(dom_state["hasDashError"])
            has_error_boundary = (
                "Service Offline" in page_text
                or ("Tab '" in page_text and "encountered an error" in page_text)
            )
            is_404 = "404 - Page" in page_text
            sla_passed = settlement_ms <= sla_ms

            verdict = evaluate_route_verdict(
                sla_passed=sla_passed,
                has_error_boundary=has_error_boundary,
                has_dash_error=has_dash_error,
                is_404=is_404,
                dom_changed=dom_changed,
                active_route_errors=active_route_errors,
                html_len=html_len,
            )

            error_details: List[str] = []
            if not dom_changed:
                error_details.append("Stale DOM: #page-content did not mutate after SPA navigation")
            if html_len == 0:
                error_details.append("Empty #page-content HTML")
            if has_error_boundary:
                error_details.append("Service Offline / tab error boundary triggered")
            if has_dash_error:
                error_details.append(f"Dash error overlay (._dash-error): {dom_state['dashErrTexts'][:3]}")
            if is_404:
                error_details.append("Route returned 404 Not Found")
            if not sla_passed:
                error_details.append(f"Settlement latency {settlement_ms:.1f}ms breached {sla_ms}ms SLA")
            if active_route_errors:
                error_details.extend(active_route_errors)
                all_console_errors.extend([(route, err) for err in active_route_errors])

            route_results.append(
                {
                    "route_index": idx,
                    "route": route,
                    "verdict": verdict,
                    "settlement_latency_ms": round(settlement_ms, 2),
                    "gate_g7_sla_ms": sla_ms,
                    "sla_passed": sla_passed,
                    "dom_changed": dom_changed,
                    "html_length": html_len,
                    "dash_error_detected": has_dash_error,
                    "error_boundary_detected": has_error_boundary,
                    "is_404": is_404,
                    "errors": error_details,
                    "page_title_preview": page_text.splitlines()[0] if page_text.splitlines() else "",
                }
            )

            status_icon = "PASS" if verdict == "PASS" else "FAIL"
            print(
                f"[{idx:02d}/{total}] {status_icon} | {route:24} | {settlement_ms:6.1f} ms | "
                f"DOM:{'OK' if dom_changed else 'STALE'} | HTML:{html_len:6d} B | Errs:{len(error_details)}"
            )
            if error_details:
                print(f"        Errors: {error_details}")

        browser.close()

    latencies = [r["settlement_latency_ms"] for r in route_results]
    mean_lat = sum(latencies) / len(latencies) if latencies else 0.0
    min_lat = min(latencies) if latencies else 0.0
    max_lat = max(latencies) if latencies else 0.0
    all_passed = all(r["verdict"] == "PASS" for r in route_results)

    summary = {
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "total_routes_tested": len(route_results),
        "total_routes_passed": sum(1 for r in route_results if r["verdict"] == "PASS"),
        "overall_status": "APPROVED" if all_passed else "REJECTED",
        "mean_settlement_latency_ms": round(mean_lat, 2),
        "min_settlement_latency_ms": round(min_lat, 2),
        "max_settlement_latency_ms": round(max_lat, 2),
        "sla_threshold_ms": sla_ms,
        "total_uncaught_console_errors": len(all_console_errors),
        "route_results": route_results,
    }

    print("\n" + "=" * 80)
    print(f"{total}-ROUTE COUNCIL VERIFICATION SUMMARY")
    print(f"Routes Passed: {summary['total_routes_passed']}/{summary['total_routes_tested']}")
    print(f"Mean Latency: {mean_lat:.1f} ms | Min: {min_lat:.1f} ms | Max: {max_lat:.1f} ms")
    print(f"Uncaught Console / JS / HTTP-500 Errors: {len(all_console_errors)}")
    print(f"Audit Adjudication Status: {summary['overall_status']}")
    print("=" * 80)

    results_path = PROJECT_ROOT / "outputs" / "route_verification_results.json"
    results_path.parent.mkdir(parents=True, exist_ok=True)
    results_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"Saved route verification results to {results_path}")
    return summary


# Backward-compatible alias
run_51_route_audit = run_route_audit


if __name__ == "__main__":
    out = run_route_audit()
    if out["overall_status"] != "APPROVED":
        sys.exit(1)
