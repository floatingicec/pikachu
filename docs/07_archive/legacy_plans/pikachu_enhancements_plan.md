# Pikachu Enhancement Plan: Fincept Ports (Updated June 2026)
**Order: Vision Quant (Done) → AI Quant Lab Backbone (Done) → Multi-LLM Personas (In Progress) → Free Data Connectors (Pending)**

---

## Phase 1 — Vision Quant (Chart Pattern Scorer) — ✅ COMPLETED & INTEGRATED

### Implementation Details
* **Source Modules (`src/vision_quant/`):**
  * `utils.py`: Configured to resolve local directories under `U:/PythonN/json/vision_quant/`. Implemented a custom **Bloomberg Fallback** into the `fetch_ohlcv` routine: if a ticker ends in a standard Bloomberg suffix (like `Curncy` or `Index`), it fetches pricing data via the local database/Bloomberg connector (`c_vari`) before falling back to `yfinance`.
  * `scorer.py`: Stripped command-line/JSON wrapper logic to expose Python-native scoring functions (`compute_scorecard`) directly to the Streamlit view.
* **Dashboard View (`src/dashboard/vision_quant_tab.py`):**
  * **Single Scorer Sub-tab:** Interactive inputs for symbol, analysis date, and pattern win rate. Displays a Plotly Gauge chart and detailed breakdown table for V (Vision), F (Fundamental), and Q (Technical) scores.
  * **Signal DB Integration:** Added a "Push to Signal DB" bridge that constructs a systematic `Signal` dataclass and saves it directly to the active `quant_signals` database.
  * **Batch Scanner Sub-tab:** Dropdown to select custom universes from local config and execute scorecard calculations for all assets to output a sortable recommendation leaderboard.
* **Navigation Integration:** Registered as **Tab 11 (`📸 Vision Quant`)** in `src/dashboard/pikachu.py` and the root `pikachu.py` under the `📐 ANALYSIS` group.

---

## Phase 2 — AI Quant Lab (ML-Driven Signal Generation) — ✅ BACKBONE COMPLETED

### Implementation Details
* **Environment Configuration:** Python packages `lightgbm` (v4.6.0) and `xgboost` (v3.2.0) installed into the active **`antig`** Conda environment (`C:\Users\carso\anaconda3\envs\antig`).
* **ML Service Engine (`src/ai_quant_lab/ml_service.py`):**
  * **`build_features`**: Takes a standard pricing DataFrame and constructs technical features (returns lags, moving average ratios, rolling volatility, RSI, and MACD histograms) and lines them up with a configurable target forward-return horizon.
  * **`train_model`**: Employs a time-series train/test split to prevent lookahead bias. Trains and saves LightGBM (`LGBMRegressor`), XGBoost (`XGBRegressor`), or Ridge Regression models alongside fit `StandardScaler` scalers to `U:/PythonN/json/quant_lab/models/`. Returns directional accuracy and validation RMSE.
  * **`predict_signal`**: Loads a saved model/scaler, computes live features on the latest price window, and outputs a directional trade call (`BUY`, `SELL`, or `WAIT`) with a confidence level.

### Next Step: UI Integration
* [ ] **Signal Radar Sub-tab Integration:** Add a `🧠 ML Models` sub-tab under `render_signal_radar_tab()` in the dashboard to:
  * Select a universe and model type.
  * Train and view out-of-sample directional accuracy + validation parameters.
  * Execute predictions on live pricing to push systematic machine learning trade signals straight to `signal_db.py`.

---

## Phase 3 — Multi-LLM AI Personas (Phase 4 Roadmap) — ⏳ IN PROGRESS

### What it does
Upgrades the LLM Assistant with specialized macro consensus agents:
* **Investor Personas:** Ray Dalio (debt cycles, macro cycles), George Soros (reflexivity theory), Warren Buffett (value/moats), Stanley Druckenmiller (macro momentum), Howard Marks (risk/market cycles), and generic analyst personas.
* **Multi-Provider Options:** Select between MiniMax, OpenAI, Anthropic, Groq, and Ollama (local running models).
* **Consensus Panel:** Pit multiple LLM personas against the same market context (e.g. CNH daily prices) to review and score active trade ideas.

### Todo items
* [ ] Write `PERSONA_PROMPTS` dict defining the cognitive frameworks for Dalio, Soros, and Buffett.
* [ ] Build a provider selector in `llm_providers.py` to route requests to custom API endpoints (e.g., the newly configured `oneapi` endpoint at `https://oneapi.rosematcha.cc/v1/chat/completions` using the `MiniMax-M3` model).
* [ ] Create an "Agent Consensus" view under the Scenario Planner tab to solicit critique on current trade proposals.

---

## Phase 4 — Free Data Connectors (yfinance + AKShare) — 📋 PENDING

* [ ] Create `connectors/` directory structure.
* [ ] Port `yfinance_data.py` and `akshare_data.py` from Fincept, stripping Qt stdout wrapper logic.
* [ ] Expose normalized dataframes (`datetime`, `open_price`, `high_price`, `low_price`, `close_price`, `volume`) to the Variable Workshop.
