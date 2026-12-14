"""Live UI & XHR Calibration Inspector for Institutional Bank Research Portals.

Opens a portal with its saved Playwright session from the unified BROWSER_STATE_DIR,
captures authenticated JSON XHR/API endpoints, candidate report/PDF anchors, iframe
URLs, search inputs, and a screenshot under:
    <LOGS_DIR>/harvester_debug/<portal>_inspect_<timestamp>/

Redacts sensitive query params/headers so captured diagnostic artifacts are safe to
review and convert into deterministic harvester adapters & unit test fixtures.

Usage:
    python scripts/inspect_portal_ui.py --portal ms
    python scripts/inspect_portal_ui.py --portal bnp --headed --search "FOMC"
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from playwright.sync_api import sync_playwright  # noqa: E402

from src.core.config import BROWSER_STATE_DIR, LOGS_DIR  # noqa: E402
from src.rag.ingestion.harvesters import get_harvester  # noqa: E402
from src.rag.ingestion.portal_auth import PortalAuthManager  # noqa: E402
from src.rag.ingestion.rules_engine import HarvesterRulesEngine  # noqa: E402

_SENSITIVE_PARAM_RE = re.compile(r"(token|auth|secret|key|session|cookie|ticket|sig|pwd|pass)", re.IGNORECASE)
_NOISE_HOST_RE = re.compile(
    r"(google-analytics|googletagmanager|doubleclick|demdex|omtrdc|adobedtm|cookielaw|onetrust|glassbox|piwik|matomo|optimizely|marketo|quantummetric|newrelic|sentry)",
    re.IGNORECASE,
)


def sanitize_url(url: str) -> str:
    """Redact sensitive query parameters while preserving path & non-secret query keys."""
    if not url:
        return ""
    try:
        parts = urlsplit(url)
        if not parts.query:
            return url
        cleaned = [
            (k, "<REDACTED>" if _SENSITIVE_PARAM_RE.search(k) else v)
            for k, v in parse_qsl(parts.query, keep_blank_values=True)
        ]
        return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(cleaned), ""))
    except Exception:
        return url


def _summarize_json_shape(payload: Any, depth: int = 0) -> Any:
    """Produce a compact structural schema of a JSON payload without dumping huge blobs."""
    if depth > 3:
        return type(payload).__name__
    if isinstance(payload, dict):
        keys = list(payload.keys())[:25]
        out: Dict[str, Any] = {}
        for k in keys:
            v = payload[k]
            if isinstance(v, (dict, list)):
                out[k] = _summarize_json_shape(v, depth + 1)
            elif isinstance(v, str):
                out[k] = f"str(len={len(v)})"
            else:
                out[k] = type(v).__name__
        if len(payload) > 25:
            out["__more_keys__"] = len(payload) - 25
        return out
    if isinstance(payload, list):
        if not payload:
            return "list(len=0)"
        return {
            "__type__": f"list(len={len(payload)})",
            "__sample_0__": _summarize_json_shape(payload[0], depth + 1),
        }
    return type(payload).__name__


def inspect_portal(
    portal: str,
    *,
    headless: bool = True,
    browser_choice: str = "chrome",
    search_query: Optional[str] = None,
    wait_seconds: float = 5.0,
    out_root: Optional[Path] = None,
) -> Dict[str, Any]:
    """Run a read-only live UI & XHR inspection against a saved portal session."""
    rules = HarvesterRulesEngine()
    canon = rules.normalize_portal_name(portal)
    auth = PortalAuthManager(browser_state_dir=BROWSER_STATE_DIR, audit_logger=False)
    session_status = auth.check_session_status(canon)
    state_path = auth.get_storage_state_path(canon)

    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    debug_dir = (out_root or (LOGS_DIR / "harvester_debug")) / f"{canon}_inspect_{ts}"
    debug_dir.mkdir(parents=True, exist_ok=True)

    harv = get_harvester(
        canon,
        auth_manager=auth,
        rules_engine=rules,
        audit_logger=False,
    )
    target_url = (
        harv._effective_research_url()
        if hasattr(harv, "_effective_research_url")
        else harv.research_url
    )

    report: Dict[str, Any] = {
        "portal": canon,
        "portal_name": harv.portal_name,
        "inspected_at_utc": ts,
        "session_status": session_status,
        "target_url": target_url,
        "debug_dir": str(debug_dir),
        "nav_ok": False,
        "final_url": "",
        "page_title": "",
        "frames": [],
        "json_endpoints": [],
        "search_inputs": [],
        "sample_links": [],
        "discovered_count": 0,
        "discovered_sample": [],
        "error": None,
    }

    if not state_path.exists():
        report["error"] = f"No saved session state at {state_path}; run interactive login first."
        (debug_dir / "inspection_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        return report

    effective_headless = False if getattr(harv, "prefer_headed", False) else headless
    xhr_records: List[Dict[str, Any]] = []
    seen_xhr: set[str] = set()

    with sync_playwright() as p:
        browser = None
        try:
            channels = [browser_choice, "msedge" if browser_choice == "chrome" else "chrome", None]
            for ch in channels:
                try:
                    kwargs: Dict[str, Any] = {"headless": effective_headless}
                    if not effective_headless:
                        kwargs["args"] = ["--disable-blink-features=AutomationControlled"]
                    browser = p.chromium.launch(channel=ch, **kwargs) if ch else p.chromium.launch(**kwargs)
                    break
                except Exception:
                    continue
            if browser is None:
                raise RuntimeError("Could not launch Chrome/Edge/Chromium browser.")

            context = browser.new_context(storage_state=str(state_path))
            page = context.new_page()

            def _on_response(resp: Any) -> None:
                try:
                    r_url = getattr(resp, "url", "") or ""
                    if not r_url.startswith("http") or _NOISE_HOST_RE.search(r_url):
                        return
                    headers = getattr(resp, "headers", None) or {}
                    ctype = str(headers.get("content-type", "")).lower()
                    is_json = "json" in ctype or r_url.lower().endswith(".json")
                    is_pdf = "pdf" in ctype or ".pdf" in r_url.lower()
                    if not (is_json or is_pdf):
                        return
                    clean_u = sanitize_url(r_url)
                    if clean_u in seen_xhr:
                        return
                    seen_xhr.add(clean_u)
                    rec: Dict[str, Any] = {
                        "url": clean_u,
                        "status": getattr(resp, "status", 0),
                        "content_type": ctype[:60],
                        "method": getattr(getattr(resp, "request", None), "method", "GET"),
                    }
                    if is_json and rec["status"] == 200:
                        try:
                            data = resp.json()
                            rec["schema"] = _summarize_json_shape(data)
                        except Exception:
                            rec["schema"] = "(non-JSON body)"
                    xhr_records.append(rec)
                except Exception:
                    pass

            page.on("response", _on_response)

            nav_ok = harv.navigate_to_research(page)
            if wait_seconds > 0:
                page.wait_for_timeout(int(wait_seconds * 1000))

            report["nav_ok"] = bool(nav_ok)
            report["final_url"] = sanitize_url(page.url or "")
            try:
                report["page_title"] = page.title()
            except Exception:
                report["page_title"] = ""

            # Capture frames
            try:
                report["frames"] = [
                    {"name": f.name, "url": sanitize_url(f.url)}
                    for f in page.frames
                    if f.url and f.url != "about:blank"
                ]
            except Exception:
                pass

            # Capture visible search inputs across main page & content frames
            search_inputs: List[Dict[str, Any]] = []
            for fr in page.frames:
                try:
                    found = fr.evaluate(
                        """() => Array.from(document.querySelectorAll("input[type='search'], input[placeholder*='earch' i], input[aria-label*='earch' i], input[name*='search' i], input[name*='query' i], input[name='q']")).slice(0, 8).map(el => ({
                            id: el.id || '',
                            name: el.name || '',
                            placeholder: el.placeholder || '',
                            ariaLabel: el.getAttribute('aria-label') || '',
                            cls: (el.className || '').toString().slice(0, 80)
                        }))"""
                    )
                    if isinstance(found, list) and found:
                        for item in found:
                            item["frame"] = fr.name or "main"
                            search_inputs.append(item)
                except Exception:
                    continue
            report["search_inputs"] = search_inputs[:15]

            # Optional interactive search probe (capture search XHR endpoints!)
            if search_query and nav_ok and search_inputs:
                try:
                    for fr in page.frames:
                        inp = fr.query_selector(
                            "input[type='search'], input[placeholder*='earch' i], input[aria-label*='earch' i]"
                        )
                        if inp and inp.is_visible():
                            inp.click()
                            inp.fill(search_query)
                            inp.press("Enter")
                            page.wait_for_timeout(4500)
                            break
                except Exception as exc:
                    report["search_probe_note"] = str(exc)

            # Capture candidate report/PDF anchors across main page + frames
            sample_links: List[Dict[str, str]] = []
            for fr in page.frames:
                try:
                    links = fr.evaluate(
                        """() => Array.from(document.querySelectorAll("a[href]"))
                            .map(a => ({
                                href: a.href || a.getAttribute('href') || '',
                                text: (a.innerText || a.textContent || '').trim().replace(/\\s+/g, ' ').slice(0, 120)
                            }))
                            .filter(x => x.text.length >= 8 && x.href.startsWith('http'))
                            .slice(0, 30)"""
                    )
                    if isinstance(links, list):
                        for lk in links:
                            sample_links.append({
                                "frame": fr.name or "main",
                                "href": sanitize_url(lk.get("href", "")),
                                "text": lk.get("text", ""),
                            })
                except Exception:
                    continue
            report["sample_links"] = sample_links[:40]

            # Run existing discover_reports() to benchmark current coverage
            if nav_ok:
                try:
                    discovered = harv.discover_reports(page, limit=15)
                    report["discovered_count"] = len(discovered)
                    report["discovered_sample"] = [
                        {
                            "report_id": r.report_id,
                            "title": r.title[:100],
                            "authors": r.authors[:4],
                            "publication_date": r.publication_date,
                            "category": r.category,
                            "download_url": sanitize_url(r.download_url_or_selector),
                        }
                        for r in discovered[:10]
                    ]
                except Exception as exc:
                    report["discover_error"] = str(exc)

            # Capture screenshot
            try:
                shot_path = debug_dir / "page_snapshot.png"
                page.screenshot(path=str(shot_path), full_page=False)
                report["screenshot_path"] = str(shot_path)
            except Exception:
                pass

            report["json_endpoints"] = xhr_records[:60]
            context.close()
        except Exception as exc:
            report["error"] = str(exc)
        finally:
            if browser is not None:
                try:
                    browser.close()
                except Exception:
                    pass

    out_file = debug_dir / "inspection_report.json"
    out_file.write_text(json.dumps(report, indent=2), encoding="utf-8")
    report["report_path"] = str(out_file)
    return report


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Inspect live bank research portal UI & XHR endpoints.")
    parser.add_argument("--portal", required=True, choices=["jpmm", "citi", "gs", "bnp", "db", "ms"])
    parser.add_argument("--headed", action="store_true", help="Run visible browser instead of headless")
    parser.add_argument("--browser", choices=["chrome", "msedge"], default="chrome")
    parser.add_argument("--search", default=None, help="Optional search keyword to probe search XHR endpoints")
    parser.add_argument("--wait", type=float, default=4.0, help="Extra seconds to wait for XHR feeds")
    args = parser.parse_args(argv)

    res = inspect_portal(
        args.portal,
        headless=not args.headed,
        browser_choice=args.browser,
        search_query=args.search,
        wait_seconds=args.wait,
    )
    print(f"=== Portal Inspection: {res['portal']} ({res['portal_name']}) ===")
    print(f"Session: {res['session_status']['status']} | nav_ok={res['nav_ok']} | title={res['page_title']!r}")
    print(f"Final URL: {res['final_url']}")
    print(f"Frames: {len(res['frames'])} | JSON/PDF XHRs: {len(res['json_endpoints'])} | Search inputs: {len(res['search_inputs'])} | Discovered: {res['discovered_count']}")
    if res.get("error"):
        print(f"Error: {res['error']}")
    for ep in res["json_endpoints"][:15]:
        print(f"  [{ep['status']}] {ep['method']:4s} {ep['url'][:120]}")
    print(f"Saved full report: {res['report_path']}")
    return 0 if res["nav_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
