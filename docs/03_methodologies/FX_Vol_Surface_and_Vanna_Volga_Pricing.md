# FX Volatility Surface Construction & Vanna-Volga Exotic Option Pricing Methodology

## Overview
This document details the quantitative methodology used in the platform to construct 2D FX volatility surfaces from 5-point market quotes per tenor pillar (Bloomberg/Database) and price exotic FX options (such as Reverse Knock-Outs, Double Knock-Outs, and European Knock-Outs) using QuantLib and Vanna-Volga smile adjustments.

---

## 1. 5-Point Volatility Market Structure (Per Tenor Pillar)
In FX volatility markets (Bloomberg `VOLD` / `BVOL`), options quotes for each tenor pillar $T$ (1M, 2M, 3M, 6M, 1Y) consist of 5 benchmark market inputs:
- $\sigma_{\text{ATM}}$: At-The-Money Volatility (50-Delta / Forward ATM)
- $RR_{25}$: 25-Delta Risk Reversal ($\sigma_{25C} - \sigma_{25P}$)
- $BF_{25}$: 25-Delta Butterfly / Strangle ($\frac{\sigma_{25C} + \sigma_{25P}}{2} - \sigma_{\text{ATM}}$)
- $RR_{10}$: 10-Delta Risk Reversal ($\sigma_{10C} - \sigma_{10P}$)
- $BF_{10}$: 10-Delta Butterfly / Strangle ($\frac{\sigma_{10C} + \sigma_{10P}}{2} - \sigma_{\text{ATM}}$)

### Conversions to Delta Implied Volatilities
$$\begin{aligned}
\sigma_{10P} &= \sigma_{\text{ATM}} + BF_{10} - 0.5 \times RR_{10} \\
\sigma_{25P} &= \sigma_{\text{ATM}} + BF_{25} - 0.5 \times RR_{25} \\
\sigma_{\text{ATM}} &= \sigma_{\text{ATM}} \\
\sigma_{25C} &= \sigma_{\text{ATM}} + BF_{25} + 0.5 \times RR_{25} \\
\sigma_{10C} &= \sigma_{\text{ATM}} + BF_{10} + 0.5 \times RR_{10}
\end{aligned}$$

---

## 2. Mathematical Pipeline: 2D Volatility Surface Calculation

```
Market Quotes (Bloomberg / Database)
  ├── Tickers: [PAIR]V[TENOR], [PAIR]25R[TENOR], [PAIR]25B[TENOR], [PAIR]10R[TENOR], [PAIR]10B[TENOR]
  │
  ▼
Step 1: Garman-Kohlhagen Delta Strike Inversion
  ├── Solves Delta(K, σ, T) = d ==> Strikes [K_10P, K_25P, K_ATM, K_25C, K_10C]
  │
  ▼
Step 2: Cross-Sectional Fitting per Tenor
  ├── SABR / SVI / Bicubic Spline across the 5 strikes per pillar
  │
  ▼
Step 3: Term Structure & Calendar Arbitrage Prevention
  ├── Interpolates total variance w(K, T) = σ²(K, T) × T across expiries
  │
  ▼
Step 4: QuantLib 2D BlackVarianceSurface
  └── Enables VannaVolgaBarrierEngine evaluation
```

### Step 1: Garman-Kohlhagen Strike Solving & Delta Conventions (`src/pricing/ql_opt.py`)
For each tenor $T$ with forward $F = S e^{(r_d - r_f) T}$, `ql_opt.solve_strike_for_delta(..., delta_type=...)` supports all four FX market delta conventions:
- **Unadjusted Spot (`'spot'`)**: $\Delta_C = e^{-r_f T} N(d_1)$, $\Delta_P = -e^{-r_f T} N(-d_1)$
- **Unadjusted Forward (`'forward'`)**: $\Delta_C = N(d_1)$, $\Delta_P = -N(-d_1)$
- **Premium-Adjusted Spot (`'pa_spot'`)**: $\Delta_C = \frac{K}{S} e^{-r_d T} N(d_2)$, $\Delta_P = -\frac{K}{S} e^{-r_d T} N(-d_2)$ *(upper monotone branch bracketed for unimodal calls)*
- **Premium-Adjusted Forward (`'pa_forward'`)**: $\Delta_C = \frac{K}{F} N(d_2)$, $\Delta_P = -\frac{K}{F} N(-d_2)$

The ATM Delta-Neutral Straddle (DNS) strike is $K_{\text{ATM}} = F \exp(\pm \frac{1}{2}\sigma_{\text{ATM}}^2 T)$ (`+` for unadjusted, `-` for premium-adjusted).

### Smile Conventions: Malz vs. Garman-Kohlhagen Market Strangle
- **`convention='malz'`** *(legacy default)*: $\sigma_{25C} = \sigma_{\text{ATM}} + BF_{25} + \frac{1}{2}RR_{25}$, $\sigma_{25P} = \sigma_{\text{ATM}} + BF_{25} - \frac{1}{2}RR_{25}$.
- **`convention='gk_straddle'`** (`ql_opt.calibrate_gk_smile`): solves for wing vols $(\sigma_{25C}, \sigma_{25P})$ with $\sigma_{25C} - \sigma_{25P} = RR_{25}$ that exactly reproduce the broker market-strangle price $V_{\text{GK}}(K_{\text{MS},C}, \sigma_{\text{MS}}) + V_{\text{GK}}(K_{\text{MS},P}, \sigma_{\text{MS}})$ ($\sigma_{\text{MS}} = \sigma_{\text{ATM}} + BF_{25}$) via Brent root-finding (`strangle_price_error < 1e-6`).

### Step 2: SABR / SVI Fitting & Arbitrage Auditing (`src/risk/vol_surface_fitting.py`)
At each pillar, SABR $(\alpha, \beta, \rho, \nu)$ or Gatheral-constrained SVI $(a, b, \rho, m, \sigma)$ parameters are fitted. Before local-volatility extraction, `check_surface_arbitrage` audits:
1. **Calendar Arbitrage**: total variance $w(k, T) = \sigma^2(k, T) \cdot T$ non-decreasing in $T$ at fixed log-moneyness $k = \ln(K / F(T))$.
2. **Butterfly Arbitrage**: discrete undiscounted Black-76 call convexity $C''(K) \ge 0$ and Gatheral density factor $g(k) = (1 - \frac{k w'}{2w})^2 - \frac{(w')^2}{4}(\frac{1}{w} + \frac{1}{4}) + \frac{w''}{2} \ge 0$.
3. **Dupire Diagnostics**: `compute_local_vol_with_diagnostics` explicitly reports negative Dupire denominator or negative $\partial w/\partial T$ fallback points instead of masking them silently.

### Step 3: QuantLib Integration
Constructs a `BlackVarianceSurface(ql_val_date, calendar, dates, strikes, vol_matrix, day_counter)` with bicubic spline extrapolation.

---

## 3. Vanna-Volga Exotic Option Pricing Engine

### Theory
The Vanna-Volga method prices exotic options by adjusting the Black-Scholes price using a hedging portfolio of three liquid European options ($K_1 = 25\text{P}, K_2 = \text{ATM}, K_3 = 25\text{C}$):
$$x_{\text{VV}} = x_{\text{BS}} + w_1 (x_1^{\text{Mkt}} - x_1^{\text{BS}}) + w_2 (x_2^{\text{Mkt}} - x_2^{\text{BS}}) + w_3 (x_3^{\text{Mkt}} - x_3^{\text{BS}})$$

where weights $w_1, w_2, w_3$ match the exotic option's Vega, Vanna, and Volga risks:
$$\begin{pmatrix} \text{Vega}_1 & \text{Vega}_2 & \text{Vega}_3 \\ \text{Vanna}_1 & \text{Vanna}_2 & \text{Vanna}_3 \\ \text{Volga}_1 & \text{Volga}_2 & \text{Volga}_3 \end{pmatrix} \begin{pmatrix} w_1 \\ w_2 \\ w_3 \end{pmatrix} = \begin{pmatrix} \text{Vega}_{\text{Exotic}} \\ \text{Vanna}_{\text{Exotic}} \\ \text{Volga}_{\text{Exotic}} \end{pmatrix}$$

### Code Implementation Reference
- `src/pricing/ql_opt.py`: `create_vol_curve`, `create_vol_surface_from_market`, `vv_barrier_opt`, `rko_opt`, `erko_opt`.
- `src/dash_app/tabs/vol_lab_tab.py`: Strategy builder integrating QuantLib Vanna Volga engines for 5 UBS sample strategies.

---

## 4. Replicating Pricing Results
To verify or replicate option pricing in Python:
```python
import datetime as dt
from src.pricing.ql_opt import ql_opt

spot = 6.7732
strike = 6.7299
barrier = 6.8780
exp_date = dt.date(2026, 10, 20)
val_date = dt.date(2026, 7, 22)
rf_rate = -0.025 # USD/CNH rate differential

# Build 5-point volatility surface from Bloomberg/Database
surf = ql_opt.create_vol_surface_from_market('USDCNH', '3M', spot, exp_date, val_date, rf_rate, 0.0, include_10d=True)

# Price Reverse Knock-Out via Vanna Volga Barrier Engine
res = ql_opt.vv_barrier_opt(spot, strike, exp_date, val_date, 'call', rf_rate, surf, barrier, 'UpOut', 0.0)

print(f"RKO Premium (% Spot): {(res['price'] / spot) * 100:.4f}%")
print(f"RKO Premium (CNH): {res['price']:.6f} CNH")
```
