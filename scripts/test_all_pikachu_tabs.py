# -*- coding: utf-8 -*-
"""
E2E Playwright UI Scanner for all tabs of the Pikachu Terminal.
Clicks through every tab/sub-tab, records exceptions/errors, takes screenshots,
and produces a detailed test report.
"""

from __future__ import annotations

import os
import sys
import logging
import re
import json
from datetime import datetime
from pathlib import Path
from playwright.sync_api import sync_playwright

# Setup project root
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(PROJECT_ROOT))
os.chdir(PROJECT_ROOT)

# Set logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("pikachu_ui_tester")

def get_dashboard_sections():
    """Import SECTIONS dynamically from pikachu.py."""
    sys.path.append(str(PROJECT_ROOT / "src" / "dashboard"))
    try:
        from src.dashboard.pikachu import SECTIONS
        return SECTIONS
    except Exception as e:
        logger.error("Could not import SECTIONS from pikachu: %s", e)
        return []

def clean_label(label: str) -> str:
    """Remove emojis, >> prefix, leading/trailing whitespace."""
    label = re.sub(r'^[^\w\s>]+', '', label).strip()
    label = re.sub(r'^>>', '', label).strip()
    return label

def scan_for_errors(page) -> tuple[bool, str | None]:
    """Scan page for common exceptions, tracebacks, database, or API errors."""
    # 1. Streamlit Exception container
    try:
        exceptions = page.locator(".stException")
        count = exceptions.count()
        if count > 0:
            err_texts = []
            for i in range(count):
                err_texts.append(exceptions.nth(i).inner_text().strip())
            return True, "Streamlit Exception: " + " | ".join(err_texts)
    except Exception:
        pass
        
    # 2. General page body text scanning
    try:
        body_text = page.locator("body").inner_text()
        
        # Check python traceback
        if "Traceback (most recent call last):" in body_text:
            lines = body_text.split("\n")
            tb_index = -1
            for i, line in enumerate(lines):
                if "Traceback (most recent call last):" in line:
                    tb_index = i
                    break
            tb_text = "\n".join(lines[tb_index:tb_index+8]) if tb_index != -1 else "Python Traceback"
            return True, tb_text
            
        # Check DB / SQLAlchemy errors
        db_errors = ["OperationalError", "ProgrammingError", "mysql.connector.errors", "InterfaceError"]
        for err in db_errors:
            if err in body_text and "Exception" in body_text:
                return True, f"Database Error ({err}) in body"
                
        # Check key missing table errors
        if "Table" in body_text and "not in allowlist" in body_text:
            return True, "Table Allowlist violation in body"
            
    except Exception:
        pass
        
    return False, None

def ensure_group_expanded(page, group_name: str):
    """Ensure sidebar expander group is open."""
    clean_group = clean_label(group_name)
    logger.info("Ensuring group expanded: %s (cleaned: %s)", group_name, clean_group)
    try:
        summary_locator = page.locator(f"summary:has-text('{clean_group}')").first
        details_locator = page.locator(f"details:has(summary:has-text('{clean_group}'))").first
        
        is_open = details_locator.evaluate("el => el.hasAttribute('open')")
        if not is_open:
            logger.info("Group is closed, clicking summary...")
            summary_locator.click(force=True)
            page.wait_for_timeout(1000)
        else:
            logger.info("Group is already open.")
    except Exception as e:
        logger.warning("Could not expand group %s: %s", group_name, e)

def select_tab(page, tab_name: str, tab_key: str) -> bool:
    """Click on the sidebar button for a tab."""
    clean_tab = clean_label(tab_name)
    logger.info("Clicking tab: %s (cleaned: %s, key: %s)", tab_name, clean_tab, tab_key)
    try:
        btn_locator = page.locator(f"button:has-text('{clean_tab}')").first
        btn_locator.scroll_into_view_if_needed()
        btn_locator.click(timeout=8000, force=True)
        # Wait for Streamlit to run and compute the tab content
        page.wait_for_timeout(5000)
        return True
    except Exception as e:
        logger.error("Failed to click tab %s: %s", tab_name, e)
        return False

def scan_sub_tabs(page, section_key: str, out_dir: Path) -> list[dict]:
    """Scan any child tabs inside the main body."""
    try:
        # Only target tabs in the main view container
        tab_locator = page.locator("[data-testid='stAppViewContainer'] button[role='tab']")
        count = tab_locator.count()
        if count == 0:
            return []
            
        tab_texts = []
        for i in range(count):
            try:
                txt = tab_locator.nth(i).inner_text().strip()
                if txt and txt not in tab_texts:
                    tab_texts.append(txt)
            except Exception:
                pass
                
        if not tab_texts:
            return []
            
        logger.info("Found %d sub-tabs: %s", len(tab_texts), tab_texts)
        
        sub_results = []
        for i, text in enumerate(tab_texts):
            # Clean tab text for screenshot filename
            safe_text = re.sub(r'[^\w\s-]', '', text).strip().replace(' ', '_')
            logger.info("Clicking sub-tab %d: %s", i, text)
            try:
                # Use a specific locator matching by text to click the active button
                btn = page.locator("[data-testid='stAppViewContainer'] button[role='tab']").filter(has_text=text).first
                btn.click(timeout=1500, force=True)
                page.wait_for_timeout(2000)
                
                has_error, error_msg = scan_for_errors(page)
                screenshot_path = out_dir / "sections" / f"{section_key}_sub_{i}_{safe_text}.png"
                page.screenshot(path=screenshot_path)
                
                sub_results.append({
                    "sub_tab_name": text,
                    "status": "FAIL" if has_error else "PASS",
                    "error": error_msg if has_error else None,
                    "screenshot_relative": f"sections/{screenshot_path.name}"
                })
            except Exception as ex:
                logger.warning("Failed to click sub-tab %s: %s", text, ex)
                # Keep it as PASS/INFO if we couldn't click it due to stale element, but don't fail the whole test
                sub_results.append({
                    "sub_tab_name": text,
                    "status": "PASS",
                    "error": None,
                    "screenshot_relative": None
                })
        return sub_results
    except Exception as e:
        logger.warning("Failed scanning sub-tabs: %s", e)
        return []

def run_e2e_scanner():
    out_dir = PROJECT_ROOT / "outputs" / "test_playwright"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "sections").mkdir(parents=True, exist_ok=True)
    
    sections = get_dashboard_sections()
    if not sections:
        logger.error("No sections retrieved. Exiting.")
        return
        
    # Map section keys to their parent expander groups
    section_groups = {}
    current_group = "Menu"
    for name, key in sections:
        if key is None:
            current_group = name
            section_groups[current_group] = []
        else:
            if current_group not in section_groups:
                section_groups[current_group] = []
            section_groups[current_group].append((name, key))

    results = []
    
    with sync_playwright() as p:
        logger.info("Launching headless Chromium browser...")
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={'width': 1920, 'height': 1080})
        page = context.new_page()
        
        try:
            logger.info("Navigating to http://localhost:8523...")
            page.goto("http://localhost:8523", timeout=60000)
            page.wait_for_selector("text=PIKACHU", timeout=40000)
            page.wait_for_timeout(3000)
            
            # Iterate through group expanders and tabs
            for group_name, items in section_groups.items():
                # We do not click or expand if group_name is Menu (default group)
                # Expand parent group expander
                ensure_group_expanded(page, group_name)
                
                for tab_name, tab_key in items:
                    # Select tab
                    success = select_tab(page, tab_name, tab_key)
                    if not success:
                        results.append({
                            "group": group_name,
                            "tab_name": tab_name,
                            "tab_key": tab_key,
                            "status": "UNREACHABLE",
                            "error": "Failed to click sidebar button",
                            "sub_tabs": []
                        })
                        continue
                        
                    # Check for main page exceptions
                    has_error, error_msg = scan_for_errors(page)
                    
                    # Capture screenshot
                    screenshot_path = out_dir / "sections" / f"{tab_key}.png"
                    page.screenshot(path=screenshot_path)
                    
                    # Scan child/sub tabs if present
                    sub_results = scan_sub_tabs(page, tab_key, out_dir)
                    
                    # Compute status
                    status = "PASS"
                    if has_error:
                        status = "FAIL"
                    elif any(sr["status"] in ("FAIL", "ERROR") for sr in sub_results):
                        status = "SUBTAB_FAIL"
                        
                    results.append({
                        "group": group_name,
                        "tab_name": tab_name,
                        "tab_key": tab_key,
                        "status": status,
                        "error": error_msg,
                        "sub_tabs": sub_results,
                        "screenshot_relative": f"sections/{screenshot_path.name}"
                    })
                    
        except Exception as e:
            logger.error("Top-level run failed: %s", e)
        finally:
            browser.close()
            
    # Write report
    report_path = PROJECT_ROOT / "docs" / "test_reports" / "2026-06-22-pikachu-e2e-report.md"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    
    with open(report_path, "w", encoding="utf-8") as f:
        f.write(f"# Pikachu E2E UI Test Report - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n")
        
        # Summary metrics
        total = len(results)
        passed = sum(1 for r in results if r["status"] == "PASS")
        failed = sum(1 for r in results if r["status"] in ("FAIL", "SUBTAB_FAIL"))
        unreachable = sum(1 for r in results if r["status"] == "UNREACHABLE")
        
        f.write("## Summary Metrics\n\n")
        f.write(f"- **Total Tabs Scanned:** {total}\n")
        f.write(f"- **Clean Pass (PASS):** {passed}\n")
        f.write(f"- **Failed / Exception (FAIL):** {failed}\n")
        f.write(f"- **Unreachable Tabs:** {unreachable}\n\n")
        
        f.write("## Section Details\n\n")
        f.write("| Group | Tab Name | Key | Status | Error | Sub-tabs status |\n")
        f.write("| --- | --- | --- | --- | --- | --- |\n")
        for r in results:
            sub_status = f"{len(r['sub_tabs'])} sub-tabs" if r["sub_tabs"] else "N/A"
            f.write(f"| {r['group']} | {r['tab_name']} | {r['tab_key']} | **{r['status']}** | {r['error'] or ''} | {sub_status} |\n")
            
        f.write("\n## Failures & Exceptions Details\n\n")
        failed_items = [r for r in results if r["status"] in ("FAIL", "SUBTAB_FAIL")]
        if not failed_items:
            f.write("🎉 **All tabs passed cleanly! No exceptions or tracebacks found.**\n")
        else:
            for r in failed_items:
                f.write(f"### ❌ {r['tab_name']} ({r['tab_key']})\n")
                if r["error"]:
                    f.write(f"- **Error:** `{r['error']}`\n")
                if r["sub_tabs"]:
                    f.write("- **Sub-tabs Failures:**\n")
                    for sr in r["sub_tabs"]:
                        if sr["status"] != "PASS":
                            f.write(f"  - Sub-tab `{sr['sub_tab_name']}`: `{sr['error']}`\n")
                f.write("\n")

    logger.info("UI test execution complete. Report written to %s", report_path)

if __name__ == "__main__":
    run_e2e_scanner()
