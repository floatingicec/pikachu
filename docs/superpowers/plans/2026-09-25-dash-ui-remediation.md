# Dash UI Empty Viewport & Route Crashes Remediation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Resolve all root causes preventing the Dash-based dashboard from loading, eliminate the dual-instance empty viewport bug, restore missing exports in `app.py`, fix uncallable static layout crashes across 7 tabs, and ensure 100% of the 54 dashboard routes render without errors.

**Architecture:** 
1. Prevent dual-app instance split in `src/dash_app/app.py` by mapping `sys.modules['src.dash_app.app']` when executed as `__main__` and restoring exported dependencies (`cache`, `background_callback_manager`).
2. Restore tab pre-import discovery loop in `app.py` so all `@app.callback` endpoints register in `app.callback_map` before `/_dash-dependencies` is served.
3. Update `src/dash_app/router.py` to handle both callable and non-callable `layout` objects (`layout() if callable(layout) else layout`), remove the duplicate `sidebar-accordion.value` callback, and normalize route paths.
4. Verify all 54 tab routes end-to-end with automated test sweeps and Playwright DOM checks.

**Tech Stack:** Python 3.10/3.12, Dash 4.4 / 3.3, Dash Mantine Components (DMC), DiskcacheManager, Flask-Caching, Playwright.

## Global Constraints
- Preserve zero-mock policy on database and market data pipelines.
- Maintain existing architecture and contracts across all tabs.
- Ensure all 54 routes in `src/dash_app/router.py` load without returning errors or empty divs.

---

### Task 1: Fix Dual Dash App Instance & Restore Exports in `app.py`

**Files:**
- Modify: `src/dash_app/app.py`
- Test: `tests/dash_app/test_app_exports.py`

**Interfaces:**
- Produces: `app`, `server`, `cache`, `background_callback_manager`, `background_cache` from `src.dash_app.app`.
- Consumes: `diskcache.Cache`, `dash.DiskcacheManager`, `flask_caching.Cache`.

- [ ] **Step 1: Write unit test verifying exports and module aliasing**
  Create `tests/dash_app/test_app_exports.py` testing that importing `src.dash_app.app` exports `app`, `cache`, `background_callback_manager`, and that running as `__main__` does not create duplicate app instances.

- [ ] **Step 2: Add module aliasing and restore `cache` & `background_callback_manager`**
  In `src/dash_app/app.py`:
  - If `__name__ == "__main__"`, alias `sys.modules["src.dash_app.app"] = sys.modules["__main__"]`.
  - Re-instantiate `background_cache = diskcache.Cache(".dash_background_cache")` and `background_callback_manager = DiskcacheManager(background_cache)`.
  - Re-instantiate `cache = Cache(app.server, config={'CACHE_TYPE': 'SimpleCache', ...})`.
  - Restore the tab pre-import loop (`pkgutil.iter_modules(src.dash_app.tabs.__path__)`).

- [ ] **Step 3: Run the test to confirm all exports pass**
  Run `pytest tests/dash_app/test_app_exports.py`.

---

### Task 2: Fix Layout Dispatch & Remove Duplicate Callback in `router.py`

**Files:**
- Modify: `src/dash_app/router.py`
- Test: `tests/dash_app/test_router_dispatch.py`

**Interfaces:**
- Produces: `display_page(pathname: str)` returning a valid Dash component for all 54 routes.
- Consumes: `TAB_MAP`, tab modules in `src.dash_app.tabs.*`.

- [ ] **Step 1: Write test verifying callable and non-callable layouts**
  Create `tests/dash_app/test_router_dispatch.py` testing `display_page` with `/curve-hub` (static `html.Div`), `/rates` (module requiring `cache`), `/fxvol` (requiring `background_callback_manager`), and root `/`.

- [ ] **Step 2: Update `router.py` dispatch logic**
  - In `display_page(pathname)`:
    - Normalize path: `pathname = (pathname or "/").rstrip("/") or "/"` (with alias `/home` -> `/`).
    - Load layout safely: `return layout() if callable(layout) else layout`.
  - Delete duplicate `update_sidebar_active` callback (lines 84-90) since `src/dash_app/layout.py` already defines `expand_active_group`.

- [ ] **Step 3: Run router dispatch test**
  Run `pytest tests/dash_app/test_router_dispatch.py` and ensure all test cases pass.

---

### Task 3: Comprehensive 54-Route Full Fleet Verification

**Files:**
- Test: `tests/dash_app/test_all_routes.py`

- [ ] **Step 1: Write automated sweep test across all 54 routes**
  Sweep every route in `TAB_MAP` plus `/`, `/home`, `/rates/`, asserting that `display_page` returns a valid Dash component with 0 errors and 0 empty divs.

- [ ] **Step 2: Run sweep test and verify zero route failures**
  Execute `pytest tests/dash_app/test_all_routes.py -v`. Confirm 54/54 routes PASS.

- [ ] **Step 3: Playwright Live DOM Headless Inspection**
  Start `pikachu_dash.py` in the background and use Playwright to verify that navigating to `http://localhost:8050/` loads `/_dash-dependencies` with all tab callbacks and `#page-content` contains rendered DOM nodes.
