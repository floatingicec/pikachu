# Institutional Specification: Singapore Rates, SORA Term Structure & S$NEER Basket Yield Engine

**Document ID**: SPEC-2026-SG-RATES-V2  
**Status**: Institutional Grade Approved Design  
**Classification**: Proprietary Trading & Analytics / Production  
**Target Modules**:
- Engine: `src/pricing/rates/singapore_rates_engine.py`
- Dash Tab: `src/dash_app/tabs/singapore_rates_tab.py`
- Layout & Router: `src/dash_app/layout.py`
- Test Suite: `tests/pricing/test_singapore_rates_engine.py`

---

## 1. Executive Summary & Trading Rationale

Singapore operates a unique monetary policy framework administered by the Monetary Authority of Singapore (MAS). Rather than steering domestic interest rates directly via a policy target rate, the MAS manages the Singapore Dollar Nominal Effective Exchange Rate (**S$NEER**) within an undisclosed policy band. 

Consequently, **Singapore domestic interest rates (SORA - Singapore Overnight Rate Average) are endogenously determined by**:
1. Global interest rate differentials (principally US SOFR and trade partner rates).
2. Expected appreciation/depreciation trajectory of the S$NEER basket.
3. Cross-Currency Basis (XCCY) and offshore USD/SGD funding liquidity conditions.

This institutional module delivers a hedge-fund grade rates analytics engine and visualization terminal that dissects **piecewise forward-sliced SORA OIS rates** against a **trade-weighted currency basket yield**, calculating exact **Cross-Currency Basis (XCCY)** dislocations, term structure steepness, and policy divergence carry spreads.

### Official MAS Reference Data Integration
To provide institutional provenance and regulatory alignment, the dashboard and pricing engine integrate direct reference links and contextual metadata to the **Monetary Authority of Singapore (MAS)** official data portal (`singapore_mas` in the Institutional Data Catalog):
- **MAS SORA Benchmark Publication**: Official fixing methodology, volume metrics, and compounded indices ([MAS SORA Portal](https://www.mas.gov.sg/bonds-and-bills/sora)).
- **MAS Monetary Policy Framework**: Official S$NEER policy statements, semi-annual policy reviews, and band mechanics ([MAS Monetary Policy](https://www.mas.gov.sg/monetary-policy/singapores-monetary-policy-framework)).
- **SGS Benchmark Yields & Issuance**: MAS Bills & Singapore Government Securities benchmark curve releases ([MAS Financial Statistics & SGS](https://eservices.mas.gov.sg/statistics/masapi.html)).
- **MAS Open Data API Linkage**: Direct lineage mapping to `singapore_mas` endpoints for automated data reconciliation.

---

## 2. Institutional Standards & 4-Gate Audit Compliance

To meet Pikachu's institutional standard (V2.1.0), this module enforces the **4 Mandatory Audit Gates**:

| Gate | Compliance Mechanism |
| :--- | :--- |
| **1. Mathematical Precision** | Dual-curve QuantLib discounting with exact ISDA day-count conventions (`Actual/365 Fixed` for SORA/SGD/GBP/AUD, `Actual/360` for USD/EUR/JPY/CHF). Piecewise forward-forward rates are derived from exact discount factor ratios, not linear par approximations. |
| **2. Economic Utility** | Decomposes SORA forward rate formation into **Covered Interest Parity (CIP)**, **Uncovered Interest Parity (UIP)** expectations, and **Offshore Funding Pressure (XCCY basis)**, directly serving macro RV, relative carry, and FX hedging desks. |
| **3. Parametric Robustness** | Dynamic weight re-normalization ($\sum w_i = 1.0$), handling missing partner series gracefully with explicit `DataStatus.DEGRADED` warnings, preventing divide-by-zero on matching forward slice dates ($T_1 \to T_2$). |
| **4. Financial Sanity & No-Arbitrage** | Positive forward discount factors ($P(T_2) \le P(T_1)$ in positive rate regimes), Monotonic tenor sequencing ($T_0 < T_1 < T_2$), and CIP boundary enforcement. |

---

## 3. Mathematical & Quantitative Framework

### 3.1 Market Conventions & Day-Count Standards
Let $t = 0$ be the trade evaluation date. For each currency $c \in \{\text{SGD}, \text{USD}, \text{EUR}, \text{JPY}, \text{CNH}, \dots\}$:
- **SGD (SORA)**: `Actual/365 Fixed`, Annual compounding for swap slices, OIS compound floating leg.
- **USD (SOFR)**: `Actual/360`, Annual compounding.
- **EUR (€STR)**: `Actual/360`, Annual compounding.
- **JPY (TONA)**: `Actual/365 Fixed`, Semi-Annual compounding.
- **GBP (SONIA)**: `Actual/365 Fixed`, Annual compounding.

### 3.2 Exact QuantLib Forward-Forward Slicing
Let $P_c(t, T)$ be the discount factor at evaluation date $t$ for cash flow at maturity $T$ for currency $c$, obtained from a bootstrapped `QuantLib.DiscountCurve` or `QuantLib.ZeroCurve` with log-linear interpolation:
$$\ln P_c(t, T) = \text{Interp}\left(\ln P_c(t, T_k)\right)$$

For any discrete forward-starting interval $[T_1, T_2]$ where $t \le T_1 < T_2$:
The forward discount factor is:
$$P_c(T_1, T_2) = \frac{P_c(t, T_2)}{P_c(t, T_1)}$$

The **exact annualized forward rate** $f_c(T_1, T_2)$ under ISDA convention with day count fraction $\tau_c(T_1, T_2)$ is:
$$f_c(T_1, T_2) = \frac{1}{\tau_c(T_1, T_2)} \left( \frac{P_c(t, T_1)}{P_c(t, T_2)} - 1 \right)$$

#### Standard Institutional Forward Slices:
1. **Short End**: `1m1m` ($[1\text{M}, 2\text{M}]$), `3m3m` ($[3\text{M}, 6\text{M}]$), `6m6m` ($[6\text{M}, 12\text{M}]$)
2. **Intermediate & Belly**: `1y1y` ($[1\text{Y}, 2\text{Y}]$), `2y1y` ($[2\text{Y}, 3\text{Y}]$), `3y2y` ($[3\text{Y}, 5\text{Y}]$)
3. **Long End**: `5y5y` ($[5\text{Y}, 10\text{Y}]$), `10y10y` ($[10\text{Y}, 20\text{Y}]$)

---

### 3.3 Basket Sliced Yield Regimes & Cross-Currency Basis (XCCY)

The user can evaluate the forward piecewise comparison under **3 distinct yield regimes**:

```
                       [ Singapore Forward Slices [T1, T2] ]
                                      │
           ┌──────────────────────────┼──────────────────────────┐
           ▼                          ▼                          ▼
 ┌───────────────────┐      ┌───────────────────┐      ┌───────────────────┐
 │ Mode 1: Swaps/OIS │      │ Mode 2: Implied FX│      │ Mode 3: Sovereign │
 │ Component Swaps   │      │ CIP XCCY Forwards │      │ Bills & Bonds     │
 └─────────┬─────────┘      └─────────┬─────────┘      └─────────┬─────────┘
           │                          │                          │
           └──────────────────────────┼──────────────────────────┘
                                      ▼
                   [ S$NEER Basket Sliced Yield: F_Basket ]
                                      │
                   [ SORA OIS Sliced Yield: F_SORA ]
                                      │
                                      ▼
                 ┌────────────────────────────────────────┐
                 │ 1. Spread (bps) = F_Basket - F_SORA    │
                 │ 2. USD/SGD XCCY Basis = CIP - SORA     │
                 │ 3. Basket XCCY Basis = F_CIP - F_Swaps │
                 └────────────────────────────────────────┘
```

#### Mode 1: Component Local Swap Rates (OIS / IRS)
Evaluates what the unhedged, sovereign policy rate environment implies across trade partners:
$$F_{\text{Basket}}^{\text{Swap}}(T_1, T_2) = \sum_{i=1}^{N} w_i \cdot f_i^{\text{Swap}}(T_1, T_2)$$
where $w_i$ are the S$NEER weights and $f_i^{\text{Swap}}(T_1, T_2)$ is the forward slice computed from currency $i$'s benchmark swap/OIS curve from `curve_objects`.

#### Mode 2: Implied FX Cross-Currency (XCCY) Rates (Covered Interest Parity)
Evaluates the offshore implied Singapore dollar funding rate from each currency pair via FX outright forward points:
By CIP against USD:
$$\frac{F_{\text{USD}/C_i}(T)}{S_{\text{USD}/C_i}} = \frac{1 + r_{C_i}(T) \cdot \tau_{C_i}(0, T)}{1 + r_{\text{USD}}(T) \cdot \tau_{\text{USD}}(0, T)}$$
Solving for the implied forward zero curve of each partner currency $C_i$ (or directly for USDSGD to extract offshore implied SGD rates):
$$1 + r_{\text{SGD}}^{\text{implied}}(T) = \left( 1 + r_{\text{USD}}^{\text{SOFR}}(T) \right) \cdot \frac{S_{\text{USDSGD}}}{F_{\text{USDSGD}}(T)}$$
The basket implied FX sliced rate aggregates partner cross-implied forward yields:
$$F_{\text{Basket}}^{\text{CIP}}(T_1, T_2) = \sum_{i=1}^{N} w_i \cdot f_i^{\text{CIP}}(T_1, T_2)$$

#### Mode 3: Sovereign Bills & Government Bond Yields
Interpolates forward yield slices from benchmark sovereign curves (MAS Bills & SGS Bonds vs US Treasuries, German Bunds, JGBs, CGBs).

---

### 3.4 Cross-Currency Basis (XCCY) Decomposition
Cross-Currency Basis represents the deviation from CIP and measures offshore USD balance sheet scarcity:
1. **USD/SGD XCCY Basis ($b_{\text{USDSGD}}$)**:
   $$b_{\text{USDSGD}}(T_1, T_2) = f_{\text{SGD}}^{\text{CIP}}(T_1, T_2) - f_{\text{SORA}}(T_1, T_2)$$
   *Negative basis ($b < 0$)* indicates a premium paid to borrow USD against SGD collateral.
2. **S$NEER Basket Cross-Currency Basis ($b_{\text{Basket}}$)**:
   $$b_{\text{Basket}}(T_1, T_2) = F_{\text{Basket}}^{\text{CIP}}(T_1, T_2) - F_{\text{Basket}}^{\text{Swap}}(T_1, T_2)$$
   Measures systemic global FX hedging strain across Singapore's entire trading partner complex.
3. **Macro Carry / Divergence Spread ($\Delta(T_1, T_2)$)**:
   $$\Delta(T_1, T_2) = \left( F_{\text{Basket}}(T_1, T_2) - f_{\text{SORA}}(T_1, T_2) \right) \times 10,000 \quad \text{[bps]}$$

---

### 3.5 SGD Liquidity Gauge Model (Structural Cash & Maturity Pipeline)

To provide macro traders and treasurers with actionable insight into domestic money-market tightness, the engine incorporates an institutional **Multi-Factor SGD Liquidity Stress & Structural Maturity Model**.

#### 3.5.1 Academic & Central Bank Literature Grounding
The formulation of Singapore's liquidity framework is rigorously grounded in central bank working papers and empirical finance literature:
1. **MAS Working Paper Series (Monetary Policy Operations & SORA Mechanics)**:
   - *Chow (2012), "The Singapore Dollar: A Target-Zone Model with Interventions" (MAS Staff Paper)*: Proves that domestic interest rates in Singapore under an exchange-rate operating target are driven by uncovered interest parity (UIP) adjusted for anticipated S$NEER band re-centering, plus an endogenous liquidity premium from commercial banks' clearing account balances at MAS.
   - *MAS Financial Stability Review (2020–2024)* & *SC-STS (Steering Committee for SOR to SORA Transition)*: Documents that SORA, being an unsecured overnight transaction-weighted rate anchored in Actual/365 commercial borrowing, experiences systemic sensitivity to quarter-end / month-end bank balance-sheet window dressing and primary dealer funding buffers.
2. **BIS Quarterly Review & Working Papers (Borio, McCauley, McGuire 2016, 2020)**:
   - *"FX Swaps and Forwards: Missing Global Debt and the Mechanics of Covered Interest Parity Violations"*: Explains that global non-bank financial institutions and corporate treasuries use short-dated FX swaps to synthesize USD funding. When global dollar liquidity tightens, the cross-currency basis widens, forcing local banks to bid aggressively for domestic liquidity in the domestic interbank market, spilling directly into higher overnight rates.
3. **Singapore Money Market & Bill Issuance Dynamics (MAS Monetary Operations, 2019–2024)**:
   - MAS conducts daily money market operations (direct borrowing/lending, FX swaps, and MAS Bills issuance) to sterilize net banking system liquidity.
   - MAS Bills (4W, 12W, 24W) constitute the primary instrument for absorbing structural excess reserves. Net bill issuance schedules directly influence the liquidity cushion available to domestic banks before tapping the MAS Standing Facility.

#### 3.5.2 Multi-Factor Model Formulation
The model synthesizes both price-based signals and structural cash-flow supply/demand schedules:

$$\text{SGD Liquidity Stress Score } (Z) = \sum_{k=1}^{6} \alpha_k \cdot Z_k$$

Where each factor $Z_k = \frac{x_k - \mu_k(180D)}{\sigma_k(180D)}$ is a standardized rolling Z-score:

#### Factor Matrix:
1. **Factor 1: Cash / OIS Front-End Spread ($Z_1$, weight $\alpha_1 = 0.20$)**:
   $$\Delta_{\text{Front}} = \text{SORA}_{\text{ON}} - \text{SORA}_{1\text{M}}$$
   *Literature Grounding (BIS / MAS SC-STS)*: When overnight cash trades significantly above the 1M OIS fixing, domestic commercial banks are hoarding reserves and liquidity is scarce.
2. **Factor 2: USD/SGD 1M FX Swap Implied Basis Dislocation ($Z_2$, weight $\alpha_2 = 0.20$)**:
   $$\text{Basis}_{1\text{M}} = f_{\text{SGD, 1M}}^{\text{CIP}} - f_{\text{SORA, 1M}}$$
   *Literature Grounding (Borio & McGuire, BIS)*: Measures offshore dollar funding pressure. Negative spikes indicate acute dollar shortages where foreign institutions dump SGD in the FX swap market.
3. **Factor 3: FX Swap Maturity Roll Wall ($Z_3$, weight $\alpha_3 = 0.20$)**:
   - Aggregates the volume of maturing USD/SGD forward and swap contracts rolling in the upcoming 7-day, 14-day, and 30-day windows.
   - Heavy maturity clustering forces primary dealers and multinational corporate treasuries to refinance funding simultaneously, driving temporary spikes in front-end SORA and widening cross-currency basis (consistent with Ivashina et al., 2015, *Journal of Financial Economics*).
4. **Factor 4: MAS Bill Issuance & Net Absorption Schedule ($Z_4$, weight $\alpha_4 = 0.15$)**:
   - Tracks the **Net Liquidity Injection / Drainage**:
     $$\text{Net Drainage} = \text{MAS Bills Issued} - \text{MAS Bills Maturing}$$
   - When MAS increases weekly 4-week, 12-week, or 24-week bill auction sizes without equivalent maturities, bank excess reserves are drained into government accounts, tightening domestic liquidity (MAS Money Market Operations Framework).
5. **Factor 5: SORA Term Premium Slope ($Z_5$, weight $\alpha_5 = 0.15$)**:
   $$\text{Slope} = \text{SORA}_{2\text{Y}} - \text{SORA}_{1\text{M}}$$
   *Economic Intuition*: Inverted or flattened slopes signal liquidity withdrawal and tight monetary conditions.
6. **Factor 6: MAS Bills vs SGS Benchmark Spread ($Z_4$, weight $\alpha_6 = 0.10$)**:
   $$\text{Bill Spread} = y_{\text{MAS 3M Bill}} - y_{\text{SGS 3M Benchmark}}$$
   *Economic Intuition*: Reflects bank demand for regulatory HQLA (High-Quality Liquid Assets) vs general sovereign collateral.

#### Liquidity Regime Classification:
| Composite Score ($Z$) | Liquidity State | Visual Badge | Macro Trading Implication |
| :--- | :--- | :--- | :--- |
| $Z < -1.0\sigma$ | **Ample Liquidity** | `🟢 AMPLE` | SORA trades soft; carry trades favored; downward pressure on short yields |
| $-1.0\sigma \le Z \le +0.5\sigma$ | **Neutral / Balanced** | `🔵 NEUTRAL` | Interbank market functioning normally; S$NEER moves drive forward points |
| $+0.5\sigma < Z \le +1.5\sigma$ | **Mild Tightening** | `🟡 TIGHTENING` | Front-end SORA elevated; FX swap implied yields diverge from OIS; bill absorption high |
| $Z > +1.5\sigma$ | **Acute Funding Stress**| `🔴 ACUTE STRESS`| Scarcity of SGD reserves; heavy roll walls; collateral squeeze; basis dislocates |

#### Dynamic Factor Attribution & Component Changes (Day-over-Day & Week-over-Week)
To pinpoint *which specific liquidity channel* is shifting the aggregate gauge, the model computes and presents the **first-difference attribution** across periods $\Delta t \in \{1\text{D}, 5\text{D}\}$:

$$\Delta Z = Z(t) - Z(t - \Delta t) = \sum_{k=1}^{6} \alpha_k \cdot \Delta Z_k$$

Each factor's contribution to the change in liquidity stress is explicitly displayed:
1. **$\Delta_{\text{Front}}$ Change**: Shifts in overnight SORA vs 1M OIS premium (in bps and $\sigma$-units).
2. **$1\text{M}$ CIP Basis Change**: Widening/narrowing of USD/SGD FX swap basis (bps and $\sigma$-units).
3. **FX Swap Roll Wall Pressure**: Net shift in upcoming 14-day FX swap refinancing volume.
4. **MAS Net Drainage Shift**: Net weekly MAS bill issuance change relative to historical median.
5. **Term Slope Change**: Flattening/steepening of the SORA curve ($2\text{Y}-1\text{M}$) indicating bank duration appetite.
6. **Bills Spread Change**: Evolution of MAS Bill vs SGS yield spread capturing MAS open-market absorption.

This component delta breakdown is rendered directly inside an interactive **"Liquidity Drivers & Component Changes"** breakdown drawer/card in the UI, highlighting which factor drove the latest liquidity tightening or loosening with green/red directional change badges.

---

## 4. Architecture & Module Design

### 4.1 Data Lineage & Database Contracts
All analytical data is sourced strictly through `src.data.dao` from MariaDB (`192.168.8.113:3307/pikachu_v2`):
- `curve_objects`:
  - `SGD-OIS` (`YCSW0527 Index`): SORA OIS Curve.
  - `USD-OIS` (`YCSW0490 Index`): US SOFR OIS Curve.
  - `EUR-OIS` (`YCSW0195 Index`): Euro €STR OIS Curve.
  - `JPY-OIS` (`YCSW0142 Index`): JPY TONA OIS Curve.
  - `CNY-OIS` / `CNY-ONSHORE` / `CNH-OFFSHORE`: Chinese Swap Curves.
  - `KRW-OFFSHORE` / `MYR-OFFSHORE` / `INR-OFFSHORE` / `THB-OFFSHORE` / `TWD-OFFSHORE`.
- `fx_forwards`:
  - `USDSGD`, `EURUSD`, `USDJPY`, `USDCNH`, `USDKRW`, `USDMYR`, `USDTHB`, `USDTWD`, `USDINR`.
- `daily_prices`:
  - `SDSOA2 Curncy`, `SDSOA5 Curncy`, `SDSOA10 Curncy` (Market XCCY Basis Swap quotes).

### 4.2 Class Structure: `SingaporeRatesEngine`
Located in `src/pricing/rates/singapore_rates_engine.py`:

```python
class SingaporeRatesEngine:
    """Institutional pricing engine for SORA curves, S$NEER basket yields, and XCCY basis."""

    @classmethod
    def get_latest_sora_curve(cls, as_of_date: Optional[date] = None) -> Dict[str, float]:
        """Fetch latest SORA OIS tenor rates from curve_objects."""
        ...

    @classmethod
    def build_quantlib_curve(
        cls, 
        tenor_rates: Dict[str, float], 
        as_of_date: date,
        day_counter: Optional[ql.DayCounter] = None,
    ) -> ql.YieldTermStructureHandle:
        """Construct QuantLib ZeroCurve with log-linear discount factors."""
        ...

    @classmethod
    def compute_forward_slice(
        cls, 
        curve: ql.YieldTermStructure, 
        start_tenor: str, 
        end_tenor: str,
        as_of_date: date,
    ) -> float:
        """Calculate exact forward-forward rate f(T1, T2) using QuantLib."""
        ...

    @classmethod
    def compute_piecewise_comparison(
        cls,
        as_of_date: Optional[date] = None,
        yield_mode: str = "swaps",  # 'swaps' | 'implied_xccy' | 'bonds'
        custom_weights: Optional[Dict[str, float]] = None,
    ) -> pd.DataFrame:
        """Generate full comparison table: Slices, SORA Yield, Basket Yield, Spread bps, XCCY Basis."""
        ...
```

---

## 5. UI Layout & Visual Interface (`singapore_rates_tab.py`)

### 5.1 Layout Blueprint
```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│  🇸🇬 Singapore Rates, SORA Term Structure & S$NEER Basket Analytics                     │
│  🏛️ Official Data Provenance: [MAS SORA Portal] | [MAS S$NEER Framework] | [MAS SGS]   │
├────────────────────────────────────────────────────────────────────────────────────────┤
│  [📅 As-Of Date: 2026-09-27]  [Mode: 🏛️ Swaps | 💱 Implied XCCY | 📜 Bills/Bonds]      │
│  [Preset: MAS S$NEER Default ▼]  [⚖️ Edit Basket Weights]  [🔄 Recalculate Engine]     │
├────────────────────────────────────────────────────────────────────────────────────────┤
│  KPI CARDS:                                                                            │
│  ┌──────────────┐ ┌──────────────┐ ┌──────────────┐ ┌──────────────┐ ┌──────────────┐ │
│  │ SORA Fixing  │ │ 1Y SORA Par  │ │ 1y1y SORA Fwd│ │ 1y1y Basket  │ │ 1y1y Spread  │ │
│  │    1.475%    │ │    1.812%    │ │    2.290%    │ │    2.845%    │ │   +55.5 bps  │ │
│  └──────────────┘ └──────────────┘ └──────────────┘ └──────────────┘ └──────────────┘ │
│  ┌──────────────────────────────────────────────────────────────────────────────────┐ │
│  │ 🌊 SGD LIQUIDITY GAUGE: [🟢 AMPLE LIQUIDITY (Z = -1.24σ)]  [Δ1D: -0.18σ 🟢 Loosening] │ │
│  │ • Front Spread: -12.4 bps (Δ1D: -1.2 bps) | 1M CIP Basis: -8.5 bps (Δ1D: +0.8 bps)│ │
│  │ • Term Slope (2Y-1M): +57.7 bps (Δ1D: -2.1 bps) | Bills Spread: +3.2 bps (0.0 bps)│ │
│  └──────────────────────────────────────────────────────────────────────────────────┘ │
├────────────────────────────────────────────────────────────────────────────────────────┤
│  CORE PIECEWISE COMPARISON TABLE (Dash DataTable with Green/Red Spreads & Badges)      │
│  • Columns: Forward Slice | SORA Yield | Basket Yield | Spread (bps) | USD/SGD XCCY    │
│             | Basket XCCY Basis | Net Imbalance | Key Constituent Contributors         │
├────────────────────────────────────────────────────────────────────────────────────────┤
│  CHART 1: Forward Curve Slices (Step Line)   │  CHART 2: Cross-Currency Basis (XCCY)   │
│  • SORA vs Basket Sliced Yields with Ribbon  │  • USDSGD Basis vs Basket Basis         │
├────────────────────────────────────────────────────────────────────────────────────────┤
│  CHART 3: Constituent Attribution Breakdown across Forward Horizons (Stacked Bar)      │
├────────────────────────────────────────────────────────────────────────────────────────┤
│  📊 CASH FLOW LIQUIDITY PIPELINE: FX SWAP MATURITY WALL & MAS BILL ISSUANCE (Waterfall)│
│  • Left: Upcoming FX Swap Maturity Schedule (7D / 14D / 30D / 90D gross roll volumes)  │
│  • Right: MAS Bill Issuance vs Maturity Net Drainage Timeline (4W / 12W / 24W auctions)│
├────────────────────────────────────────────────────────────────────────────────────────┤
│  🏛️ REGULATORY & CENTRAL BANK PROVENANCE (MAS Reference Drawer / Footnote)             │
│  • MAS Benchmark: SORA methodology per MAS Notice 637 / SORA Working Group             │
│  • Basket Lineage: Trade-weighted proxy matching MAS Macroeconomic Review weights       │
│  • External Feeds: Quick-launch links to MAS API & Data.gov.sg portals                 │
└────────────────────────────────────────────────────────────────────────────────────────┘
```

### 5.2 Interactive Weight Customizer Modal
- Provides a clean modal with Dash `DataTable`:
  - Columns: `Currency Code`, `Country / Entity`, `Weight (%)`, `Delete`.
  - Action buttons: `➕ Add Currency`, `⚖️ Normalize to 100%`, `🔄 Reset to MAS Default`.

---

## 6. Implementation Plan & Work Breakdown

1. **Step 1: Quant Engine (`src/pricing/rates/singapore_rates_engine.py`)**:
   - Implement QuantLib forward-forward rate slicing.
   - Implement Mode 1 (Swaps), Mode 2 (Implied XCCY CIP), Mode 3 (Sovereign).
   - Implement XCCY basis extraction and basket aggregation.
2. **Step 2: Test Suite (`tests/pricing/test_singapore_rates_engine.py`)**:
   - Verify QuantLib discounting against known closed-form formulas.
   - Verify weight normalization and zero-mock policy compliance.
3. **Step 3: Dash Tab (`src/dash_app/tabs/singapore_rates_tab.py`)**:
   - Build layout with responsive Bootstrap 5 theme matching Pikachu.
   - Register callbacks for date selection, mode toggles, weight customizer, and chart updates.
4. **Step 4: App Integration (`src/dash_app/layout.py` & `pikachu_dash.py`)**:
   - Register `/singapore-rates` route in Dash router and add to navigation sidebar under `Rates & Curves`.
5. **Step 5: E2E Verification**:
   - Run pytest suite, verify data queries on `192.168.8.113:3307`, and confirm zero frontend errors.

---

## 7. Approval Sign-Off

This document constitutes the authoritative institutional design for the Singapore Rates & SORA Basket module. Upon confirmation, implementation will proceed systematically.
