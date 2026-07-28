# Asia EM Rates Beta Analytics — Design Specification

## Overview

The **Asia EM Rates Beta Analytics** module calculates the sensitivity (Beta $\beta$) of Asian Emerging Market interest rates (KTB, INR OIS, IDR, MYR, THB, SGD, CNH) against Core Benchmark rates (US Treasuries, Bunds, JGBs).

It solves the **non-synchronous trading timezone gap** (16-hour offset between Asia market close and NY close) by implementing a multi-tier model hierarchy:
1. **Tier 1 (Primary)**: Synchronized Timestamp Intraday Snapshot (15:00 SGT / 07:00 UTC).
2. **Tier 2 (Secondary / Fallback)**: Dimson (1979) Lead-Lag Summed Beta ($\beta_0 + \beta_1$) on daily close series.

---

## 1. Econometric Models

### Primary Model: Synchronized Timestamp Beta (Solution 3)
Calculates intraday yield changes at a fixed global timestamp (default: **15:00 SGT / 07:00 UTC**):

$$\Delta \text{Asia}_{\text{snap}, t} = \text{Asia}_{\text{snap}, t} - \text{Asia}_{\text{snap}, t-1}$$
$$\Delta \text{Core}_{\text{snap}, t} = \text{Core}_{\text{snap}, t} - \text{Core}_{\text{snap}, t-1}$$

$$\beta_{\text{Synchronized}} = \frac{\text{Cov}\left(\Delta \text{Asia}_{\text{snap}}, \Delta \text{Core}_{\text{snap}}\right)}{\text{Var}\left(\Delta \text{Core}_{\text{snap}}\right)}$$

### Secondary Model: Dimson Lead-Lag Summed Beta (Solution 1)
Runs a 2-lag OLS regression on daily closing rate changes to capture both intra-day overlap ($\beta_0$) and overnight/next-morning Asian reaction ($\beta_1$):

$$\Delta \text{Asia}_t = \alpha + \beta_0 \Delta \text{Core}_t + \beta_1 \Delta \text{Core}_{t-1} + \epsilon_t$$

$$\beta_{\text{Dimson}} = \beta_0 + \beta_1$$

---

## 2. Configuration & Instrument Universes

Tickers are stored in `config/data/rates_beta_tickers.json` for easy customization.

### Core Benchmarks (X):
- US 10Y Treasury Yield (`USGG10YR Index` / `GT10 Govt`)
- US 2Y Treasury Yield (`USGG2YR Index` / `GT2 Govt`)
- German Bunds 10Y Yield (`GDBR10 Index`)
- Japan JGB 10Y Yield (`GJGB10 Index`)

### Asia EM Rates (Y):
- **South Korea**: KTB 10Y (`GKRK10Y Index`), KRW 3Y IRS (`KWWS3 Curncy`)
- **India**: INR 10Y Sovereign (`GIDI10Y Index`), INR 5Y OIS (`INWS5 Curncy`)
- **Indonesia**: IDR 10Y Sovereign (`GIDN10Y Index`), IDR 5Y Swap (`IIDSW5 Curncy`)
- **Malaysia**: MYR 10Y MGS (`GMYM10Y Index`), MYR 5Y IRS (`MYWS5 Curncy`)
- **Thailand**: THB 10Y Sovereign (`GTHB10Y Index`), THB 5Y IRS (`THWS5 Curncy`)
- **Singapore**: SGD 10Y Sovereign (`GSGB10Y Index`), SORA 5Y Swap (`SDRSW5 Curncy`)
- **China**: CGB 10Y Onshore (`GCH10Y Index`), CNH 5Y OIS (`CCWS5 Curncy`)

---

## 3. Architecture & Code Structure

```
src/
├── pricing/
│   └── rates_beta_engine.py      # RatesBetaEngine: Synchronized & Dimson beta calculations
├── dashboard/
│   └── rates_tab.py              # Adds '🌏 Asia EM Rates Beta' section to Streamlit tab
config/
└── data/
    └── rates_beta_tickers.json   # Configurable ticker mappings & timezone metadata
```

### `RatesBetaEngine` Contract:

```python
class RatesBetaEngine:
    def compute_beta(
        self, 
        core_ticker: str, 
        asia_ticker: str, 
        method: str = 'sync', # 'sync' or 'dimson'
        lookback_days: int = 60,
        snapshot_time: str = '15:00'
    ) -> Dict[str, Any]:
        """
        Returns:
            - beta: calculated Beta
            - alpha: annualized intercept
            - r_squared: R2 goodness of fit
            - residual_vol_bps: annualized tracking error / residual vol
            - dimson_b0, dimson_b1: lag parameters if method='dimson'
            - method_used: actual method applied
        """
        pass

    def compute_rolling_beta(
        self,
        core_ticker: str,
        asia_ticker: str,
        windows: List[int] = [30, 60, 90]
    ) -> pd.DataFrame:
        """Returns historical rolling beta time series."""
        pass
```

---

## 4. UI Section in `src/dashboard/rates_tab.py`

Streamlit section: **"🌏 Asia EM Rates Beta Analytics"**:
- **Controls**: Core Benchmark dropdown, Asia EM Rate dropdown, Method selector (`Synchronized (15:00 SGT)` vs `Dimson Lead-Lag`), Lookback Window (`30D`, `60D`, `90D`, `1Y`).
- **Metric Cards**: Beta ($\beta$), $R^2$, Dimson $\beta_0/\beta_1$ breakdown, Residual Vol (bps).
- **Visuals**:
  1. Scatter Plot with OLS Regression Line ($\Delta \text{Asia}$ vs $\Delta \text{Core}$).
  2. Rolling Beta Time-Series (30D, 60D, 90D lines).
  3. Multi-Country Asia Beta Heatmap against US 10Y.
