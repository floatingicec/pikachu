# Multi-Theme Suite & Unified Typography System Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add 4 distinct full-stack themes (`emerald`, `copper`, `swiss`, `ft_paper`) and align font sizes (`11px`–`12px` table/button/caption rhythm) and 5-slot per-theme font families (`heading`, `ui`, `caption`, `button`, `data`) across CSS, Mantine AppShell, FINOS Perspective grids, and Plotly charts.

**Architecture:** Centralize all 10 themes in `src/dash_app/utils/theme_manager.py` and `assets/obsidian_voltage_theme.css` using semantic surface, accent, geometry, and 5-slot typography CSS custom properties while preserving `stitch1` defaults. Replace hardcoded Obsidian dark hex values in `layout.py`, `obsidian_voltage_theme.css`, and `perspective_theme.css` with CSS variable references, and broadcast a `pikachu:themechange` DOM event from `assets/theme_switcher.js` so Mantine (`data-mantine-color-scheme`), `<perspective-viewer>` shadow roots (`Pro Dark` / `Pro Light`), and `.js-plotly-plot` charts (`Plotly.relayout`) update instantaneously client-side.

**Tech Stack:** Python 3.10+, Dash 4.x, Dash Mantine Components 2.8, Dash Bootstrap Components, FINOS Perspective 3.1.3 WebAssembly, Plotly.js, Pytest, Playwright.

## Global Constraints

- Exact 4 new theme IDs: `emerald` (🌲 Emerald Sovereign), `copper` (🏺 Copper Macro), `swiss` (🏔️ Swiss Daylight), `ft_paper` (📰 FT Research Paper).
- Light themes set: `dawn`, `swiss`, `ft_paper` (`--color-scheme: light`); all other 7 themes use `dark`.
- Shared size scale across all themes: `--fs-hero: 18px`, `--fs-section: 14px`, `--fs-body: 12.5px`, `--fs-table-cell: 12px`, `--fs-button: 11.5px`, `--fs-table-header: 11px`, `--fs-caption: 11px` (`11.5px` optical override on `ft_paper`), `--fs-kpi: 22px`.
- Every theme defines all 5 font slots: `--font-heading`, `--font-ui`, `--font-caption`, `--font-button`, `--font-data`.
- Preserve fallback hex values `#12161f` and `#263042` inside `var(..., #12161f)` / `var(..., #263042)` in `assets/perspective_theme.css` so existing `tests/dash_app/test_perspective_grid.py` assertions remain green.
- Synchronize all modified files and verification screenshots to `U:\PythonN`.

---

### Task 1: Theme Registry & 5-Slot Typography Metadata (`src/dash_app/utils/theme_manager.py`)

**Files:**
- Create: `tests/dash_app/test_theme_suite.py`
- Modify: `src/dash_app/utils/theme_manager.py`

**Interfaces:**
- Produces: `THEMES: Dict[str, Dict[str, str]]`, `LIGHT_THEMES: frozenset[str]`, `THEME_OPTIONS: List[Dict[str, str]]`, `REQUIRED_THEME_VARS: tuple[str, ...]`, `is_light_theme(theme_name: str) -> bool`, `get_theme_names() -> List[str]`, `build_theme_css(theme_name: str) -> str`.

- [ ] **Step 1: Write failing unit tests in `tests/dash_app/test_theme_suite.py`**
  Assert that `emerald`, `copper`, `swiss`, and `ft_paper` exist in `THEMES` and `THEME_OPTIONS`, that all 10 active themes contain every required surface/accent/geometry/5-slot font variable, that `is_light_theme` identifies `swiss`, `ft_paper`, and `dawn`, and that each of the 4 new themes defines distinct `--font-caption` and `--font-button` families.
- [ ] **Step 2: Run pytest to verify RED failure**
  Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/dash_app/test_theme_suite.py -v`
  Expected: FAIL (`ImportError` / missing keys `emerald`, `copper`, `swiss`, `ft_paper`).
- [ ] **Step 3: Implement `src/dash_app/utils/theme_manager.py`**
  Add `REQUIRED_THEME_VARS`, `LIGHT_THEMES`, `THEME_OPTIONS`, `is_light_theme()`, and complete 10-theme definitions with 5-slot font families, case/tracking modifiers, and surface/accent/geometry tokens.
- [ ] **Step 4: Run pytest to verify GREEN pass**
  Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/dash_app/test_theme_suite.py -v`
  Expected: PASS.

---

### Task 2: Unified CSS Scale, 10-Theme Blocks & Variable-Driven Components (`assets/obsidian_voltage_theme.css`)

**Files:**
- Modify: `tests/dash_app/test_theme_suite.py`
- Modify: `assets/obsidian_voltage_theme.css`

**Interfaces:**
- Consumes: Token names and values from `src/dash_app/utils/theme_manager.py`.
- Produces: Consolidated Google Fonts `@import`, `:root` modular size scale (`--fs-*`), `[data-theme="..."]` blocks for all 10 themes, and variable-driven rules for `.stitch-*`, `#app-sidebar`, `.mantine-*`, `.btn*`, `.table*`, `.card*`, and `.dash-table-container*`.

- [ ] **Step 1: Add failing CSS verification tests to `tests/dash_app/test_theme_suite.py`**
  Assert that `assets/obsidian_voltage_theme.css` defines `--fs-table-cell: 12px`, `--fs-button: 11.5px`, `--fs-table-header: 11px`, `--fs-caption: 11px`, `--font-caption`, `--font-button`, `[data-theme="emerald"]`, `[data-theme="copper"]`, `[data-theme="swiss"]`, `[data-theme="ft_paper"]`, and uses `var(--bg-sidebar` on `#app-sidebar` instead of hardcoded `#0e0e13 !important`.
- [ ] **Step 2: Run pytest to verify RED failure**
  Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/dash_app/test_theme_suite.py -v`
  Expected: FAIL.
- [ ] **Step 3: Update `assets/obsidian_voltage_theme.css`**
  Add consolidated Google Fonts import, `:root` typography scale, all 10 theme token blocks, aligned button/table/caption selectors, Mantine light-mode input/select overrides, and variable-driven `.stitch-*` & sidebar rules.
- [ ] **Step 4: Run pytest to verify GREEN pass**
  Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/dash_app/test_theme_suite.py -v`
  Expected: PASS.

---

### Task 3: AppShell Layout & Theme Selector Wiring (`src/dash_app/layout.py`)

**Files:**
- Modify: `tests/dash_app/test_theme_suite.py`
- Modify: `src/dash_app/layout.py`

**Interfaces:**
- Consumes: `THEME_OPTIONS` from `src/dash_app/utils/theme_manager.py`.
- Produces: Updated `#theme-selector` options (10 themes), `dmc.MantineProvider(defaultColorScheme="dark")`, and CSS-variable-styled header, sidebar, search bar, and status card.

- [ ] **Step 1: Add failing layout tests to `tests/dash_app/test_theme_suite.py`**
  Instantiate `get_layout()`, serialize component props, and assert `emerald`, `copper`, `swiss`, and `ft_paper` appear in `#theme-selector` data, `forceColorScheme` is not locked to `"dark"`, and `#app-sidebar` uses `var(--bg-sidebar`.
- [ ] **Step 2: Run pytest to verify RED failure**
  Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/dash_app/test_theme_suite.py -v`
  Expected: FAIL.
- [ ] **Step 3: Update `src/dash_app/layout.py`**
  Wire `THEME_OPTIONS` into `#theme-selector`, switch `MantineProvider` to `defaultColorScheme="dark"`, and replace hardcoded Obsidian hexes in `_build_hover_nav`, `_build_accordion`, `_build_expanded_nav`, `AppShellNavbar`, `AppShellHeader`, and `update_datafeed_status` with CSS variables.
- [ ] **Step 4: Run pytest to verify GREEN pass**
  Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/dash_app/test_theme_suite.py -v`
  Expected: PASS.

---

### Task 4: Client-Side Theme Bus, Plotly Relayout & Perspective Shadow-DOM Adapter (`assets/theme_switcher.js`, `assets/perspective_theme.css`, `assets/perspective_bridge.js`)

**Files:**
- Modify: `tests/dash_app/test_theme_suite.py`
- Modify: `assets/theme_switcher.js`
- Modify: `assets/perspective_theme.css`
- Modify: `assets/perspective_bridge.js`

**Interfaces:**
- Consumes: Computed CSS variables on `document.body` / `document.documentElement`.
- Produces: `pikachu:themechange` event, `data-mantine-color-scheme` sync, `window.PikachuTheme.restylePlots()`, and `applyPerspectiveTheme(viewer)` supporting both `Pro Dark` and `Pro Light` with aligned `--font-caption` (`th`) and `--font-data` (`td`).

- [ ] **Step 1: Add failing JS/CSS asset tests to `tests/dash_app/test_theme_suite.py`**
  Assert `theme_switcher.js` sets `data-mantine-color-scheme`, dispatches `pikachu:themechange`, and invokes `Plotly.relayout`; assert `perspective_theme.css` uses `--font-button`, `--fs-button`, `--font-caption`, `--fs-table-header`, `--font-data`, `--fs-table-cell` while keeping `#12161f` / `#263042` fallbacks; assert `perspective_bridge.js` listens to `pikachu:themechange` and switches between `Pro Light` and `Pro Dark`.
- [ ] **Step 2: Run pytest to verify RED failure**
  Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/dash_app/test_theme_suite.py -v`
  Expected: FAIL.
- [ ] **Step 3: Implement `assets/theme_switcher.js`, `assets/perspective_theme.css`, and `assets/perspective_bridge.js`**
  Implement light/dark Mantine sync, `pikachu:themechange` custom event, debounced Plotly `MutationObserver` + `Plotly.relayout`, and dynamic Perspective Shadow-DOM styling (`pro.css` + `pro-dark.css` + computed font/color injection).
- [ ] **Step 4: Run full Dash test suite to verify GREEN pass**
  Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/dash_app/test_theme_suite.py tests/dash_app/test_perspective_grid.py tests/dash_app/test_perspective_fleet_rollout.py -v`
  Expected: PASS (0 failures).

---

### Task 5: Live End-to-End Playwright Verification, Screenshots & `U:\PythonN` Sync

**Files:**
- Create (temporary verification script, removed after capture): `verify_four_themes.py`
- Output screenshots: `docs/stitch/theme_emerald.png`, `docs/stitch/theme_copper.png`, `docs/stitch/theme_swiss.png`, `docs/stitch/theme_ft_paper.png`, `docs/stitch/theme_ft_paper_macro_grids.png`

- [ ] **Step 1: Restart `pikachu_dash.py` daemon on port `8050`**
  Kill existing background task, restart `pikachu_dash.py`, and confirm port `8050` is listening.
- [ ] **Step 2: Run Playwright live computed-style & visual audit**
  Switch through `emerald`, `copper`, `swiss`, and `ft_paper` on `/` and `/macro-monitor`; assert computed `data-mantine-color-scheme`, background RGB, button `fontSize === "11.5px"`, table header / caption `fontSize` (`11px` / `11.5px`), table cell `fontSize === "12px"`, distinct computed `fontFamily` for captions and buttons per theme, Perspective shadow-DOM contrast, and Plotly relayout; save screenshots to `docs/stitch/`.
- [ ] **Step 3: Mirror all modified & created files to `U:\PythonN`**
  Copy `src/dash_app/utils/theme_manager.py`, `src/dash_app/layout.py`, `assets/obsidian_voltage_theme.css`, `assets/theme_switcher.js`, `assets/perspective_theme.css`, `assets/perspective_bridge.js`, `tests/dash_app/test_theme_suite.py`, `docs/superpowers/plans/2026-11-26-multi-theme-typography-plan.md`, and `docs/stitch/*` to `U:\PythonN`.
