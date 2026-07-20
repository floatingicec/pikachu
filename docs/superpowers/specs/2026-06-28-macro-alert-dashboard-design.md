# Macro Alert & Trade Formulation Dashboard Design

## Overview
A new Streamlit dashboard tab dedicated to monitoring the 7-pillar macroeconomic regime composite. It alerts the user to significant market regime shifts and formulates actionable trading ideas based on the current macro context.

## Data Sources
- **Macro 7-Pillar Composite:** Derives from existing logic in `src/risk/macro_surprise_monitor.py`.
- **Underlying Pillars:**
  1. Chinese Macro
  2. Breakeven Inflation
  3. Yield Curve
  4. FX Sentiment
  5. Credit Risk Premium
  6. Financial Conditions
  7. Volatility / Risk Aversion
- **Database Tables:** `daily_prices` and `macro_data`.

## Architecture & Components

### 1. The Regime & Alert Header
- **Regime Badge (`render_regime_badge`)**: Displays the current composite regime ("Expansionary / Risk-On", "Contractionary / Risk-Off").
- **Alert Banner**: Evaluates the composite z-score. 
  - **Thresholds**: Alerts if the composite is > 1.5 or < -1.5, or if there is a rapid week-over-week velocity change in the score.

### 2. Pillar Breakdown & Anomaly Detection
- **Spider/Radar Chart**: A visual plot comparing the current z-scores of all 7 individual pillars to clearly illustrate the drivers of the regime.
- **Significant Movers Table**: Identifies which specific pillars or underlying assets have recorded the largest standard deviation moves over a 1-month and 3-month lookback period.

### 3. Trade Idea Formulation
- **Regime Playbook**: A hardcoded rules engine mapping the active regime and its dominant pillars to general macro principles (e.g., "Risk-Off driven by Volatility → Long USD, Long Duration").
- **Actionable Ideas Block**: Translates the playbook into 2-3 concrete trade expressions presented in Markdown format (e.g., "Receive US 2Y OIS", "Long USD/KRW").

## Integration
- Built as a new module in `src/dashboard/` (e.g., `src/dashboard/macro_alert_tab.py`).
- Will be integrated into the main `pikachu.py` Streamlit navigation under the macro/risk section.
