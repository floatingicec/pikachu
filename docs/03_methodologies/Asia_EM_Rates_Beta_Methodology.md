# Asia EM Rates Beta Analytics: Econometric Methodology

## 1. Problem Definition: Non-Synchronous Trading in Global Rates

Calculating the sensitivity ($\text{Beta } \beta$) of Asian Emerging Market (EM) interest rates relative to Core Benchmark rates (e.g., US Treasuries, German Bunds) is complicated by non-synchronous market closing times across time zones.

```
Timeline (UTC):
06:00 UTC  ──► Tokyo / Seoul Close (KOSPI / KTB 10Y close for day t)
09:00 UTC  ──► Singapore / HK Close (SORA / HIBOR / CNH close for day t)
16:30 UTC  ──► London Close (Bunds / Gilts close for day t)
22:00 UTC  ──► New York Close (US 10Y UST close for day t)
```

A naive daily regression of closing yield changes:

$$\Delta \text{Asia}_t = \alpha + \beta_{\text{naive}} \Delta \text{Core}_t + \epsilon_t$$

results in **attenuation bias** (underestimation of true beta) and low $R^2$ because US rates on day $t$ close 16 hours after Asian markets have already closed for day $t$. The Asian market reaction to the US day $t$ move is deferred to Asian day $t+1$.

---

## 2. Econometric Solutions

### Method 1: Synchronized Timestamp Intraday Snapshot (Primary)

By sampling yield levels for both Core and Asia EM rates at a fixed, synchronized global timestamp (default: **15:00 SGT / 07:00 UTC**), the timezone offset is eliminated.

$$\Delta \text{Asia}_{\text{snap}, t} = \text{Asia}_{\text{snap}, t} - \text{Asia}_{\text{snap}, t-1}$$
$$\Delta \text{Core}_{\text{snap}, t} = \text{Core}_{\text{snap}, t} - \text{Core}_{\text{snap}, t-1}$$

$$\beta_{\text{Synchronized}} = \frac{\text{Cov}\left(\Delta \text{Asia}_{\text{snap}}, \Delta \text{Core}_{\text{snap}}\right)}{\text{Var}\left(\Delta \text{Core}_{\text{snap}}\right)}$$

---

### Method 2: Dimson (1979) Lead-Lag Summed Beta (Secondary / Fallback)

When intraday snapshot data is unavailable and daily closing prices are used, Dimson's (1979) lead-lag regression model recovers the true unbiased sensitivity by including lagged changes of the regressor:

$$\Delta \text{Asia}_t = \alpha + \beta_0 \Delta \text{Core}_t + \beta_1 \Delta \text{Core}_{t-1} + \epsilon_t$$

- $\beta_0$: Same-day intra-day trading overlap sensitivity.
- $\beta_1$: Next-morning Asian reaction to overnight US rate movements.

$$\text{True Unbiased Beta } (\beta_{\text{Dimson}}) = \beta_0 + \beta_1$$

---

## 3. Goodness of Fit & Tracking Error Indicators

- **$R^2$ (Goodness of Fit)**: Proportion of variance in Asia EM rate changes explained by Core rate movements.
- **Residual Volatility ($\sigma_\epsilon$)**: Annualized tracking error of the spread:
  $$\sigma_\epsilon = \sqrt{\frac{252}{N-2} \sum_{t=1}^N \epsilon_t^2} \quad \text{(in basis points)}$$
- **Rolling Beta**: Evaluates regime shifts and structural decoupling across 30D, 60D, and 90D rolling windows.
