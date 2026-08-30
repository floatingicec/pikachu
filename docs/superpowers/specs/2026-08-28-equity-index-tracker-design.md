# 📈 Multi-Index Constituent Tracker, Return Attribution & Market Breadth Suite

---

## 🎯 Executive Overview & Goals

This specification defines the architecture, quantitative models, data contracts, and interactive UI for the **Global Equity Index Tracker & Attribution Suite** under the Equities section (`src/dash_app/tabs/equity_tab.py`).

The system enables institutional portfolio managers, macro quants, and equity derivative traders to:
1. **Track Any Equity Index**: Starting with the **Hang Seng Index (HSI)** (~82 constituents) and built to seamlessly ingest **KOSPI 200**, **FTSE China A50**, **CSI 300**, and **S&P 500**.
2. **Decompose Point & Return Contribution (Time A $\to$ Time B)**: Quantify exact index point movement ($\Delta \text{Pts}$) and percentage contribution ($\%$) per constituent, sector (HSICS / GICS), and custom category tags (`Tech`, `Old Economy`, `SOE`, `Private`).
3. **Analyze Market Breadth & Divergence Trends**: Monitor the Advance-Decline (A/D) line, % of stocks above 20D/50D/200D moving averages, and automatically detect **Bearish/Bullish Breadth Divergences**.
4. **Identify Volume Surge Heavyweights**: Detect abnormal volume spikes ($Z_V \ge +2.0\sigma$ or Volume $/ 20\text{D Avg} \ge 2.0\times$) on key index drivers that dictate headline index momentum.
5. **Overlay Flow & Microstructure Signals**: Integrate **Southbound Stock Connect** (港股通) net buying, **HKEX Short Selling Ratio (%)**, and **Index Concentration Risk** ($N_{\text{eff}}$, Top 5/10 Weight).
6. **Simulate Pre-Market "What-If" Scenarios**: Interactive sensitivity sliders to simulate point impact on the index from potential component price shocks.

---

## 🏛️ System Architecture

```
┌──────────────────────────────────────────────────────────────────────────────────────────────────┐
│                                1. GOVERNED INDEX UNIVERSE REGISTRY                               │
│  - config/indices/hsi.json (82 Constituents, HSICS 12 Sectors, SOE/Private/Tech Tags, Weights)  │
│  - config/indices/kospi200.json (200 Constituents, GICS Sectors, Chaebol Tags, Weights)         │
│  - config/indices/ftse_a50.json (50 Constituents, CSRC Sectors, SOE/POE Tags, Weights)           │
└─────────────────────────────────────────────────┬────────────────────────────────────────────────┘
                                                  │
                                                  ▼
┌──────────────────────────────────────────────────────────────────────────────────────────────────┐
│                           2. UNIFIED MARKET DATA ACCESS (DAO)                                    │
│  - dao.market.history(symbols, start=date_A, end=date_B, fields=('close_price', 'volume'))       │
│  - dao.datasets.load('equity.china.connect_flows') / Stock Connect Southbound Flows             │
└─────────────────────────────────────────────────┬────────────────────────────────────────────────┘
                                                  │
                                                  ▼
┌──────────────────────────────────────────────────────────────────────────────────────────────────┐
│                    3. QUANTITATIVE ANALYTICS ENGINE (src/pricing/equity_index_tracker.py)        │
│                                                                                                  │
│  ┌───────────────────────┐  ┌───────────────────────┐  ┌───────────────────────┐  ┌───────────┐ │
│  │ A. Return Attribution │  │ B. Breadth & Trend    │  │ C. Volume Surge & Flow│  │ D. What-If│ │
│  │ • Point Contribution  │  │ • A/D Ratio & Line    │  │ • Z-Score (>= +2.0σ)  │  │ • Shock   │ │
│  │ • Sector/Tag Rollup   │  │ • % Above 50D/200D MA │  │ • Southbound Flow /   │  │   Ladder  │ │
│  │ • Brinson/Laspeyres   │  │ • Divergence Detector │  │   Short Ratio (%)     │  │ • ΔIndex  │ │
│  └───────────────────────┘  └───────────────────────┘  └───────────────────────┘  └───────────┘ │
└─────────────────────────────────────────────────┬────────────────────────────────────────────────┘
                                                  │
                                                  ▼
┌──────────────────────────────────────────────────────────────────────────────────────────────────┐
│                         4. DASHBOARD UI SUITE (src/dash_app/tabs/equity_tab.py)                  │
│                                                                                                  │
│  ┌────────────────────────────────────────────────────────────────────────────────────────────┐  │
│  │ Top Controls: Index Selector | Date Range (A -> B) | Quick Presets | Sector/Tag Multi-Select│ │
│  └────────────────────────────────────────────────────────────────────────────────────────────┘  │
│  ┌────────────────────────────────────────────────────────────────────────────────────────────┐  │
│  │ KPI & Alert Ribbon: Net Index Pts | A/D Ratio | Divergence Warning | Volume Surge Alerts   │  │
│  └────────────────────────────────────────────────────────────────────────────────────────────┘  │
│  ┌──────────────────────────────────────────────────┐ ┌───────────────────────────────────────┐  │
│  │ Visual Chart 1: Top Movers Waterfall (Pts)       │ │ Visual Chart 2: Sector Treemap/Bar    │  │
│  └──────────────────────────────────────────────────┘ └───────────────────────────────────────┘  │
│  ┌──────────────────────────────────────────────────┐ ┌───────────────────────────────────────┐  │
│  │ Visual Chart 3: Cumulative Breadth vs Index Line │ │ Visual Chart 4: "What-If" Simulator   │  │
│  └──────────────────────────────────────────────────┘ └───────────────────────────────────────┘  │
│  ┌────────────────────────────────────────────────────────────────────────────────────────────┐  │
│  │ Interactive Constituent DataTable: Sortable, Searchable with Badges & Flow / Short Metrics  │  │
│  └────────────────────────────────────────────────────────────────────────────────────────────┘  │
└──────────────────────────────────────────────────────────────────────────────────────────────────┘
```

---

## 📐 Mathematical Formulation & Models

### 1. Index Return & Point Attribution (Time A $\to$ Time B)
Let:
* $P_{i, A}, P_{i, B}$ = Adjusted closing price of constituent $i$ at dates $A$ and $B$.
* $w_{i, A}$ = Free-float market capitalization weight of constituent $i$ at date $A$ ($\sum_{i=1}^N w_{i, A} = 1.0$).
* $I_A, I_B$ = Headline Index level at dates $A$ and $B$.

* **Constituent Return**:
  $$r_i = \frac{P_{i, B} - P_{i, A}}{P_{i, A}}$$
* **Index Percentage Contribution**:
  $$C_i = w_{i, A} \times r_i$$
* **Index Point Contribution**:
  $$\Delta I_i = C_i \times I_A = w_{i, A} \times \left(\frac{P_{i, B} - P_{i, A}}{P_{i, A}}\right) \times I_A$$
* **Sector / Custom Tag Aggregated Contribution**:
  $$\Delta I_{\text{Sector}} = \sum_{i \in \text{Sector}} \Delta I_i, \quad C_{\text{Sector}} = \sum_{i \in \text{Sector}} C_i$$
* **Attribution Identity Verification**:
  $$\sum_{i=1}^N \Delta I_i \approx I_B - I_A$$

---

### 2. Market Breadth & Anomaly Divergence Analytics

* **Advance / Decline Statistics**:
  $$\text{Advancers}_t = \sum_{i=1}^N \mathbb{I}(r_{i, t} > 0), \quad \text{Decliners}_t = \sum_{i=1}^N \mathbb{I}(r_{i, t} < 0)$$
  $$\text{A/D Ratio}_t = \frac{\text{Advancers}_t}{\max(\text{Decliners}_t, 1)}$$
* **Cumulative Advance-Decline Line**:
  $$\text{AD Line}_t = \text{AD Line}_{t-1} + (\text{Advancers}_t - \text{Decliners}_t)$$
* **Moving Average Breadth Coverage (% Above MA)**:
  $$\% \text{ Above } \text{MA}_{k, t} = \frac{1}{N} \sum_{i=1}^N \mathbb{I}(P_{i, t} > \text{SMA}_k(P_i, t)) \times 100\%, \quad k \in \{20, 50, 200\}$$
* **Breadth Divergence Detector**:
  * **🚨 Bearish Divergence**: $I_B > I_A$ (Index up) while $\% \text{ Above 50D MA}_B < \% \text{ Above 50D MA}_A - 10\%$ and $\text{Advancers} < \text{Decliners}$.
  * **🟢 Bullish Divergence**: $I_B < I_A$ (Index down) while $\text{Advancers} > \text{Decliners}$ and $\% \text{ Above 50D MA}_B > \% \text{ Above 50D MA}_A + 10\%$.

---

### 3. Volume Surge & Index Driver Detection

* **Constituent Rolling Volume Baseline (20-Day Lookback)**:
  $$\mu_{V, i} = \frac{1}{20} \sum_{k=1}^{20} V_{i, t-k}, \quad \sigma_{V, i} = \sqrt{\frac{1}{19} \sum_{k=1}^{20} (V_{i, t-k} - \mu_{V, i})^2}$$
* **Volume Z-Score**:
  $$Z_{V, i} = \frac{V_{i, B} - \mu_{V, i}}{\max(\sigma_{V, i}, 1.0)}$$
* **Key Driver Surge Alert Condition**:
  $$\text{Surge Flag}_i = \text{TRUE} \iff \left( Z_{V, i} \ge 2.0 \text{ or } \frac{V_{i, B}}{\mu_{V, i}} \ge 2.0 \right) \land \left( w_i \ge 1.5\% \text{ or } |\Delta I_i| \ge 15\text{ pts} \right)$$

---

### 4. Index Concentration & Microstructure Metrics

* **Effective Number of Constituents ($N_{\text{eff}}$)**:
  $$N_{\text{eff}} = \frac{1}{\sum_{i=1}^N w_i^2}$$
* **Top 5 & Top 10 Concentration Ratio**:
  $$\text{CR}_5 = \sum_{i=1}^5 w_{(i)}, \quad \text{CR}_{10} = \sum_{i=1}^{10} w_{(i)}$$
* **Index Masking Detector**:
  $$\text{Masking Alert} = \text{TRUE} \iff (I_B - I_A > 0) \land \left(\sum_{i \in \text{Top 3}} \Delta I_i > 0.80 \times (I_B - I_A)\right) \land (\text{Decliners} > 0.60 \times N)$$

---

### 5. "What-If" Sensitivity Simulator

For a user-selected vector of price shocks $(\delta_1, \delta_2, \dots, \delta_m)$ on key stocks / sectors:
$$\Delta I_{\text{simulated}} = I_B \times \sum_{k=1}^m w_k \cdot \delta_k$$

---

## 🗂️ Data Contracts & Directory Structure

### 1. New Files & Locations

```
config/
  indices/
    hsi.json                  # Hang Seng Index (~82 constituents, sectors, weights, tags)
    kospi200.json             # KOSPI 200 index constituents & metadata
    ftse_a50.json             # FTSE China A50 constituents & metadata

src/
  pricing/
    equity_index_tracker.py   # Pure calculation engine (Attribution, Breadth, Surge, What-If)
  dash_app/
    tabs/
      equity_tab.py           # Updated Equities Tab with Index Tracker sub-tab & callbacks

tests/
  pricing/
    test_equity_index_tracker.py # Unit tests for attribution math, breadth, and surge gates
  dashboard/
    test_equity_index_tracker_ui.py # UI callback & JSON serialization tests
```

---

## 🖥️ UI Layout & User Experience

### Tab Location: `Global Equities Analytics` $\to$ Sub-tab: `Index Tracker & Attribution`

1. **Control Toolbar (Row 1)**:
   * **Index Selector**: `Hang Seng Index (HSI)`, `KOSPI 200`, `FTSE China A50`.
   * **Date Range**: Date A (Start) to Date B (End) with quick buttons (`1D`, `5D`, `1M`, `3M`, `YTD`, `1Y`).
   * **Sector Filter Dropdown**: Multi-select (Financials, Tech, Consumer, Properties, etc.).
   * **Category Tag Filter**: Checkboxes (`Tech`, `Old Economy`, `SOE`, `Private`, `Large Cap`).
   * **Action Button**: `Calculate Attribution`.

2. **Top KPI & Macro Alert Banners (Row 2)**:
   * **Index Performance**: Total Return ($+1.85\%$), Point Change ($+342.5\text{ pts}$), Current Level ($18,850.2$).
   * **Market Breadth**: Advancers / Decliners (`56 / 26`), $\%$ Above 50D MA ($68.3\%$).
   * **Concentration**: Effective $N$ ($16.4$), Top 5 Weight ($38.2\%$).
   * **Divergence / Masking Badge**: Clean green badge or yellow warning: *"⚠️ Bearish Breadth Divergence Detected"* / *"🚨 Index Masking Active (Tencent + Meituan driving 84% of rally)"*.

3. **Analytics Visual Grid (Row 3 & 4)**:
   * **Card 1 (Left)**: **Top Index Contributors Waterfall Chart** (Top 10 positive & negative point contributors in green/red bars).
   * **Card 2 (Right)**: **Sector Breakdown Treemap & Bar Chart** (Size = Index Weight, Color = Point Contribution).
   * **Card 3 (Left Bottom)**: **Cumulative Advance-Decline Line vs Index Price Overlay** (Time-series trend).
   * **Card 4 (Right Bottom)**: **"What-If" Sensitivity Simulator** (Sliders on top 5 constituents with live point delta).

4. **Constituent Intelligence DataTable (Row 5)**:
   * Columns: `Ticker`, `Name`, `Sector`, `Tags`, `Weight (%)`, `Price A`, `Price B`, `Return (%)`, `Contribution (Pts)`, `Volume Z-Score`, `Surge (🔥)`, `Southbound Flow (HKD M)`, `Short Ratio (%)`.
   * Filterable, sortable, exportable to CSV.

---

## 🧪 Testing & Verification Strategy

Following the **Superpowers Iron Laws**:

1. **Unit & Mathematical Integrity (`pytest tests/pricing/test_equity_index_tracker.py`)**:
   * Verify attribution identity: $\sum \Delta I_i = I_B - I_A$ within $\pm 0.01\text{ pts}$.
   * Verify Breadth calculations (A/D ratio, % above MA boundaries $[0, 100\%]$).
   * Verify Volume Surge Z-score detection on known outlier test fixtures.
   * Verify JSON serialization of all Plotly figures (`json.dumps(fig.to_plotly_json())`).
2. **Defensive Callback Boundaries**:
   * If symbols have missing history, return clean `dbc.Alert(..., color="warning")` without raising unhandled `.dash-fe-error`.
3. **Dual-Verification (Live UI Proof)**:
   * Execute Playwright mouse & keyboard automation navigating to `/equity` $\to$ `Index Tracker` $\to$ selecting HSI $\to$ asserting 0 error modals, active Plotly canvases, and populated table cells (`td > 0`).

---

## 📝 Approval & Next Steps

Once this specification is reviewed and approved, we will transition to `superpowers:writing-plans` to create a step-by-step implementation plan.
