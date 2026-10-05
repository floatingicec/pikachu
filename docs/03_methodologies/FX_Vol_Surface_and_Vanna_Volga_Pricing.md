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

### Step 1: Garman-Kohlhagen Strike Solving
For each tenor $T$, the delta equation is inverted to find exact strike levels $K$:
$$\Delta_{\text{Call}} = e^{-r_{\text{for}} T} N(d_1), \quad \Delta_{\text{Put}} = -e^{-r_{\text{for}} T} N(-d_1)$$
where $d_1 = \frac{\ln(S/K) + (r_{\text{dom}} - r_{\text{for}} + \frac{1}{2}\sigma^2)T}{\sigma \sqrt{T}}$.

### Step 2: SABR Surface Fitting
At each pillar, SABR parameters $(\alpha, \beta, \rho, \nu)$ are fitted:
$$\sigma_{\text{SABR}}(K) = \frac{\alpha}{(FK)^{(1-\beta)/2} \left[1 + \frac{(1-\beta)^2}{24}\ln^2(F/K) + \dots\right]} \cdot \left(\frac{z}{\chi(z)}\right)$$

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
