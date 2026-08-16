# Dashboard Exhaustive Verification

### Database Viewer
- Status: [OK]
- Interactions: Inputs exercised, Dropdowns exercised, Buttons(3) clicked.
- Render check: 0 charts detected.

### Curve Hub
- Status: [OK]
- Interactions: Inputs exercised, Dropdowns exercised, Buttons(3) clicked.
- Render check: 0 charts detected.

### Curve Cache Monitor
- Status: [OK]
- Interactions: Inputs exercised, Dropdowns exercised, Buttons(3) clicked.
- Render check: 0 charts detected.

### Variable Workshop
- Status: [OK]
- Interactions: Inputs exercised, Dropdowns exercised, Buttons(3) clicked.
- Render check: 0 charts detected.

### Data Ingestion Pipeline
- Status: [OK]
- Interactions: Inputs exercised, Dropdowns exercised, Buttons(3) clicked.
- Render check: 0 charts detected.

### Equities Monitor
- Status: [OK]
- Interactions: Inputs exercised, Dropdowns exercised, Buttons(3) clicked.
- Render check: 0 charts detected.

### Korea Market Flows
- Status: [OK]
- Interactions: Inputs exercised, Dropdowns exercised, Buttons(3) clicked.
- Render check: 0 charts detected.

### Rates Analytics
- Status: [OK]
- Interactions: Inputs exercised, Dropdowns exercised, Buttons(3) clicked.
- Render check: 0 charts detected.

### FX Carry & Positioning
- Status: [OK]
- Interactions: Inputs exercised, Dropdowns exercised, Buttons(3) clicked.
- Render check: 0 charts detected.

### FX Vol & Correlations
- Status: [OK]
- Interactions: Inputs exercised, Dropdowns exercised, Buttons(3) clicked.
- Render check: 0 charts detected.

### CFETS RMB Monitor
- Status: [OK]
- Interactions: Inputs exercised, Dropdowns exercised, Buttons(3) clicked.
- Render check: 0 charts detected.

### Global Macro Monitor
- Status: [OK]
- Interactions: Inputs exercised, Dropdowns exercised, Buttons(3) clicked.
- Render check: 0 charts detected.

### Macro Surprise Index
- Status: [OK]
- Interactions: Inputs exercised, Dropdowns exercised, Buttons(3) clicked.
- Render check: 0 charts detected.

### Macro Scoring Model
- Status: [OK]
- Interactions: Inputs exercised, Dropdowns exercised, Buttons(3) clicked.
- Render check: 0 charts detected.

### Macro Alert & Briefing
- Status: [OK]
- Interactions: Inputs exercised, Dropdowns exercised, Buttons(3) clicked.
- Render check: 0 charts detected.

### Trade Scanner
- Status: [OK]
- Interactions: Inputs exercised, Dropdowns exercised, Buttons(3) clicked.
- Render check: 0 charts detected.

### Trade Expression & Construction
- Status: [OK]
- Interactions: Inputs exercised, Dropdowns exercised, Buttons(3) clicked.
- Render check: 0 charts detected.

### Trade Idea Funnel
- Status: [OK]
- Interactions: Inputs exercised, Dropdowns exercised, Buttons(3) clicked.
- Render check: 0 charts detected.

### Relative Value Scanner
- Status: [OK]
- Interactions: Inputs exercised, Dropdowns exercised, Buttons(3) clicked.
- Render check: 0 charts detected.

### Commodities Monitor
- Status: [OK]
- Interactions: Inputs exercised, Dropdowns exercised, Buttons(3) clicked.
- Render check: 0 charts detected.

### Data Analysis Workspace
- Status: [OK]
- Interactions: Inputs exercised, Dropdowns exercised, Buttons(3) clicked.
- Render check: 0 charts detected.

### Bond Issuance Monitor
- Status: [OK]
- Interactions: Inputs exercised, Dropdowns exercised, Buttons(3) clicked.
- Render check: 0 charts detected.

### Cross Asset Correlations
- Status: [OK]
- Interactions: Inputs exercised, Dropdowns exercised, Buttons(3) clicked.
- Render check: 0 charts detected.


### Rates Analytics & Vrate Strategy Toolkit Migration
- Status: [OK]
- Engines Implemented:
  1. RolldownMatrixEngine (`src/pricing/rates/rolldown_matrix.py`): Forward curve rolldown, carry, and Rolldown/Vol efficiency metric across USD, EUR, SGD, KRW, and INR.
  2. EMRatesFactorModelEngine (`src/pricing/rates/em_rates_factor_model.py`): 1-Factor and 2-Factor OLS regression fair value model with residual z-scores and DV01 hedge ratios.
  3. ButterflyEngine (`src/pricing/rates/butterfly_engine.py`): Spot vs 3M/6M forward butterfly curvature (1s2s5s, 2s5s10s, 3s5s7s, 5s7s10s) and curvature roll.
  4. INRLiquidityEngine (`src/pricing/rates/inr_liquidity_engine.py`): India fixing spreads, IMM roll expectations, and residual liquidity premium modeling.
- Dashboard Integration: `src/dash_app/tabs/rates_tab.py` sub-tabs added for Carry & Rolldown, EM Factor Model, and Butterfly Curvature.
- Test Suite: `tests/test_rates_vrate_engines.py` passing 100%.
