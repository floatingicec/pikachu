# Design Spec: Macro Monitor Dislocation Radar Expansion (8-Card Institutional Grid)

**Date**: 2026-10-08  
**Status**: Validated Design  
**Author**: Lead Quantitative Architect  
**Target Path**: `docs/superpowers/specs/2026-10-08-macro-radar-expansion-design.md`

---

## 1. Executive Summary & Objectives

The **Top Macro Dislocation & Relative Valuation Radar** on the `🌐 Macro Monitor` tab (`/macro-monitor`) provides real-time situational awareness across global macroeconomic regimes. Following the remediation of null-handling across disparate market holiday calendars, the radar is being expanded from 6 to 8 institutional cards arranged in a symmetrical two-tier grid ($2 \times 4$ layout on desktop):

- **Tier 1: Global Macro Fundamentals (Row 1)**:
  1. **Rates Curve**: US 2s10s Spread (`USGG2YR` / `USGG10YR`)
  2. **Inflation Expectations**: US 10Y Breakeven Inflation (`USGGBE10 Index`)
  3. **Global PMI Trends**: Market-Implied Global Manufacturing PMI Nowcast (Diffusion Scale, 50.0 inflection)
  4. **Physical Growth Barometer**: Copper / Gold Ratio (`HG1 Comdty` / `XAU Curncy`)

- **Tier 2: Cross-Asset Risk & Liquidity (Row 2)**:
  5. **Credit Risk Premium**: HY Corporate Credit (`HYG US Equity`)
  6. **Macro FX**: US Dollar Index (`DXY Curncy`)
  7. **Equity Volatility**: CBOE VIX Index (`VIX Index`)
  8. **Asian FX Relative Value**: Asian 6M Forward Basket (SGD / THB Top Dislocation)

---

## 2. Quantitative & Mathematical Specifications

### 2.1 US 10-Year Breakeven Inflation Rate (BEI)
- **Symbol**: `USGGBE10 Index`
- **Economic Role**: Measures expected average annual inflation over the next decade as priced by nominal Treasuries vs TIPS.
- **Formula**:
  $$\text{BEI}_{10\text{Y}, t} = \text{Yield}(\text{USGG10YR})_t - \text{Yield}(\text{TIPS 10Y})_t$$
- **Formatting**: `{curr_be:.2f}%` (e.g., `2.36%`)
- **Z-Score**: $z = \frac{\text{BEI}_t - \mu_{120}}{\sigma_{120}}$ (120-day rolling lookback, $\min(\text{periods}) = 30$)
- **Status Thresholds**:
  - $z \ge +1.5$: `"Inflation Unanchoring Risk"` (Color: `danger`)
  - $+0.8 \le z < +1.5$: `"Elevated Pricing Pressures"` (Color: `warning`)
  - $-1.5 < z \le -0.8$: `"Sub-Target Softening"` (Color: `warning`)
  - $z \le -1.5$: `"Deflationary Drag"` (Color: `danger`)
  - Else: `"Well-Anchored"` (Color: `info`)
- **Catalyst**: `"Fed 2% inflation target credibility, energy commodity pass-through, and fiscal term premium."`

---

### 2.2 Copper / Gold Ratio (Physical Growth Barometer)
- **Symbols**: COMEX High Grade Copper (`HG1 Comdty`) and Spot Gold (`XAU Curncy`)
- **Economic Role**: Cyclical industrial demand vs monetary safe-haven hedging.
- **Formula**:
  $$\text{Ratio}_t = \left(\frac{\text{HG1}_t}{\text{XAU}_t}\right) \times 1000$$
- **Formatting**: `{curr_cg:.2f}` (e.g., `157.34`)
- **Z-Score**: $z = \frac{\text{Ratio}_t - \mu_{120}}{\sigma_{120}}$ (120-day rolling lookback)
- **Status Thresholds**:
  - $z \ge +1.5$: `"Reflation Momentum"` (Color: `danger`)
  - $+0.8 \le z < +1.5$: `"Cyclical Expansion"` (Color: `warning`)
  - $-1.5 < z \le -0.8$: `"Defensive Rotation"` (Color: `warning`)
  - $z \le -1.5$: `"Growth Contraction Alert"` (Color: `danger`)
  - Else: `"Balanced Growth"` (Color: `info`)
- **Catalyst**: `"Global manufacturing PMIs and copper supply vs real-rate-driven gold positioning."`

---

### 2.3 Market-Implied Global Manufacturing PMI Nowcast
- **Economic Role**: High-frequency daily proxy for global factory orders, avoiding the 2–4 week lag of monthly survey releases.
- **Formula**:
  $$\text{PMI Nowcast}_t = 50.0 + 3.2 \times z_{\text{growth}}$$
  Where $z_{\text{growth}}$ is derived from the normalized 21-day and 63-day momentum of Copper/Gold, Cyclical Equities (`SPX Index`), and Corporate Credit (`HYG US Equity`).
- **Formatting**: `{curr_pmi:.1f}` (e.g., `52.8`)
- **Z-Score**: $z_{\text{growth}}$
- **Status Thresholds**:
  - $\text{PMI} \ge 53.0$ ($z \ge +1.2$): `"Accelerating Expansion"` (Color: `info` / `success`)
  - $50.0 \le \text{PMI} < 53.0$: `"Moderate Expansion"` (Color: `info`)
  - $47.0 \le \text{PMI} < 50.0$: `"Mild Contraction"` (Color: `warning`)
  - $\text{PMI} < 47.0$ ($z \le -1.2$): `"Industrial Recession Alert"` (Color: `danger`)
- **Catalyst**: `"Cyclical manufacturing new orders, global supply chain lead times, and industrial trade velocity."`

---

### 2.4 Existing 5 Indicators (Preserved)
- **US 2s10s Spread**: Curve slope in bps (`USGG10YR` - `USGG2YR`)
- **Credit Spread**: HY Corporate Credit (`HYG US Equity`)
- **Macro FX**: US Dollar Index (`DXY Curncy`)
- **Equity Volatility**: CBOE VIX Index (`VIX Index`)
- **Asian FX Baskets**: 6M Forward Baskets (`SGD`, `THB`)

---

## 3. Component Architecture & UI Grid

### 3.1 Backend Engine: `src/analytics/engines/macro_monitor_engine.py`
- Update `compute_cross_asset_dislocations()`:
  - Add `'HG1 Comdty'`, `'XAU Curncy'`, `'USGGBE10 Index'` to `symbols` tuple.
  - Implement calculations for `10Y Breakeven`, `Copper / Gold Ratio`, and `Global Manufacturing PMI Nowcast`.
  - Ensure individual series `.dropna()`, forward-fill alignment, adaptive `min_periods`, and division-by-zero protection.
  - Append all 8 items, filter non-finite/NaN candidates, and order fundamental macro pillars first followed by regional forward baskets.

### 3.2 Frontend Tab: `src/dash_app/tabs/macro_monitor_tab.py`
- Update `render_macro_monitor_content`:
  - Slice up to 8 cards: `for d in dislocations[:8]:`.
  - Column layout: `dbc.Col(..., xs=12, sm=6, md=3, className="mb-2")` within `dbc.Row(..., className="g-2 mb-4")`.
  - Generates exactly two rows of 4 cards on desktop screens.

---

## 4. Verification & Testing Plan

1. **Unit Testing (`tests/analytics/test_macro_dislocation_radar.py`)**:
   - Assert `len(dislocations) == 8`.
   - Assert that no `z_score` is `NaN` or non-finite.
   - Assert that no `current_val` contains `"nan"`.
   - Assert theme coverage includes:
     - `"Rates Curve"`
     - `"Inflation"`
     - `"Global PMI"`
     - `"Growth Proxy"`
     - `"Credit Spread"`
     - `"Macro FX"`
     - `"Equity Volatility"`
     - `"Asian Basket"`
   - Assert Global PMI falls within realistic bounds ($35.0 \le \text{PMI} \le 65.0$).

2. **Live Browser Playwright Verification (`tests/test_verify_radar_ui.py`)**:
   - Navigate to `http://127.0.0.1:8050/macro-monitor`.
   - Assert `.dash-fe-error` count is 0.
   - Locate and assert all 8 cards render with valid numbers, units (bps, %, $), and non-empty status badges.
