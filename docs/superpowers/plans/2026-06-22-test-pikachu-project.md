# Pikachu Project E2E Playwright UI Test Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Test every single sidebar section and sub-tab in the Pikachu dashboard using Playwright, checking for Streamlit Exceptions (`.stException`), runtime tracebacks, database connection failures, empty dataframes, or page crashes, and output a detailed status report with screenshots.

**Architecture:** A comprehensive Playwright script that iterates over all 39+ configured sections in the dashboard sidebar menu. It will dynamically expand each collapsible group section, click each tab button, wait for the Streamlit loading container/status spinners to clear, and scan the page body for errors. If a tab contains child tabs, it will click each child tab sequentially to test sub-views.

**Tech Stack:** Python 3.10.20, Playwright, BeautifulSoup/Regex (for checking page source for hidden errors/warnings).

---

### Task 1: Scrape Sidebar Sections & Map Collapsible Groups

**Files:**
- Create: `scripts/test_all_pikachu_tabs.py`
- Test: Run script using the python environment in conda.

- [ ] **Step 1: Create the skeleton file structure**
Create `scripts/test_all_pikachu_tabs.py` imports and boilerplate setup for sync Playwright with chromium headless.

- [ ] **Step 2: Read `SECTIONS` from `src/dashboard/pikachu.py` programmatically**
Include a block to dynamically import `SECTIONS` so we don't have to maintain a hardcoded list of section labels and keys.

- [ ] **Step 3: Define Collapsible Group mapping**
Determine the mapping from a section key to its sidebar group (e.g. `DATA HUB` contains `db_viewer`, `curve_browser`, `curve_cache`, `worksheet`, `var_workshop`).

- [ ] **Step 4: Implement robust expander clicking**
Write helper functions in Python to locate the Streamlit expander container and click its summary element to open the group if it's closed.

- [ ] **Step 5: Verify section mapping execution**
Add a dry run block to print out all sections and their parent groups to verify the mapping works correctly.

---

### Task 2: Implement Comprehensive Page Scanner and Screen Capture

**Files:**
- Modify: `scripts/test_all_pikachu_tabs.py`

- [ ] **Step 1: Implement error scanners**
Add functions to check page contents for:
  - `.stException` css selector (explicit streamlit exceptions)
  - Common traceback phrases like `Traceback (most recent call last):`
  - SQLAlchemy / Database errors like `OperationalError`, `ProgrammingError`
  - Bloomberg / Wind connection failures like `pdblp.pdblp.BloombergError`, `api_bloomberg` warnings
  - Unhandled value errors or `KeyError`

- [ ] **Step 2: Implement empty table scanners**
Add functions to check if dataframes are rendering empty headers or warnings like "No data available" or "Table not in allowlist".

- [ ] **Step 3: Implement screenshot capture and logging**
For each tab, save a high-resolution screenshot to `outputs/test_playwright/sections/<section_key>.png` and keep an execution log in a markdown report.

- [ ] **Step 4: Implement sub-tab detection**
Since many tabs use sub-tabs (e.g., `st.tabs(["Vol Monitor", "Vol-Carry", "Correlation"])`), write code to locate `[data-baseweb="tab"]` buttons or sub-tab elements and click each one, scanning for errors on each click.

---

### Task 3: Execute Playwright UI Suite & Generate Final Report

**Files:**
- Modify: `scripts/test_all_pikachu_tabs.py`
- Create: `docs/test_reports/2026-06-22-pikachu-e2e-report.md`

- [ ] **Step 1: Execute the full scan**
Run the script to visit every tab, capture screenshots, and scan for errors.

- [ ] **Step 2: Collect results and exceptions**
Summarize the pass/fail state of each section, listing any specific stack traces or missing tables.

- [ ] **Step 3: Auto-generate the markdown test report**
The script should write out a full report indicating:
  - Total tabs scanned
  - Tabs passing (clean load)
  - Tabs with warnings (e.g., Bloomberg not connected but handled nicely with placeholders)
  - Tabs with critical exceptions (e.g. TypeError, KeyError, DB failures)

---

### Task 4: Fix Critical Dashboard UI Bugs Identified During Testing

**Files:**
- Modify: Any files in `src/dashboard/` or `src/strategies/` that throw critical exceptions or tracebacks.

- [ ] **Step 1: Inspect generated report**
Look at the generated report for any critical exceptions.

- [ ] **Step 2: Apply fixes to the codebase**
Use the systematic-debugging skill for any encountered bug. Perform exact string replacements/edits.

- [ ] **Step 3: Re-run Playwright suite to verify fixes**
Run `scripts/test_all_pikachu_tabs.py` again to confirm all fixed tabs load cleanly.
