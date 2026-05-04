# Pikachu Enhancement Plan: Fincept Ports
**Order: Vision Quant → AI Quant Lab → Multi-LLM Personas → Free Data Connectors**

---

## Phase 1 — Vision Quant (Chart Pattern Scorer)

### What it does
Scores any ticker on 3 dimensions → composite BUY/WAIT/SELL signal:
- **V (Vision):** 0–3 pts — chart pattern win rate (from FAISS similarity search or manual input)
- **F (Fundamental):** 0–4 pts — P/E + ROE via yfinance
- **Q (Technical):** 0–3 pts — MA60 signal + RSI + MACD histogram

Total 0–10: BUY (≥7) / WAIT (≥5) / SELL (<5)

### Files to copy
```
u:/Fincept/fincept-qt/scripts/vision_quant/scorer.py   → u:/PythonN/vision_quant/scorer.py
u:/Fincept/fincept-qt/scripts/vision_quant/utils.py    → u:/PythonN/vision_quant/utils.py
```
`setup_index.py` (FAISS) is optional — skip for Phase 1, add later.

### Adaptation needed
- [`utils.py`](u:/Fincept/fincept-qt/scripts/vision_quant/utils.py): Remove `FINCEPT_DATA_DIR` env var → hardcode to `u:/PythonN/json/vision_quant/`
- [`scorer.py`](u:/Fincept/fincept-qt/scripts/vision_quant/scorer.py): `fetch_ohlcv()` uses yfinance — works as-is. For Bloomberg tickers, add fallback to `c_vari.py`
- Remove CLI `output_json()` wrapper — expose functions directly for Streamlit

### New Pikachu tab: `📸 Vision Quant`
Add as **Tab 11** in [`pikachu.py`](u:/PythonN/pikachu.py).

**Sub-tabs:**
1. **Single Scorer** — enter ticker → run V+F+Q → show gauge chart + breakdown table
2. **Batch Scan** — select universe → score all tickers → sortable leaderboard
3. **Signal Integration** — push top BUY signals to Signal Radar (Tab 10)

**UI layout (Single Scorer):**
```
[Ticker input]  [Date (optional)]  [▶ Score]

Metrics row:  V: 2.5/3  |  F: 3.0/4  |  Q: 2.0/3  |  TOTAL: 7.5/10  →  🟢 BUY

Gauge chart (plotly indicator)

Breakdown table:
  Component | Score | Max | Detail
  Vision    | 2.5   | 3   | Win rate: 72.5%
  Fundamental| 3.0  | 4   | P/E: 18.2, ROE: 24.1%
  Technical | 2.0   | 3   | MA60: above, RSI: 52, MACD: +0.12
```

### Dependencies
```
pip install yfinance  # already likely installed
```
No new heavy deps.

### Todo items
- [ ] Create `u:/PythonN/vision_quant/` directory
- [ ] Copy + adapt `scorer.py` (remove CLI wrapper, add BBG fallback)
- [ ] Copy + adapt `utils.py` (fix data dir path)
- [ ] Write `render_vision_quant_tab()` in `pikachu.py`
- [ ] Add tab to main navigation
- [ ] Test with 5 tickers (mix of yfinance + Bloomberg)

---

## Phase 2 — AI Quant Lab (ML-Driven Signal Generation)

### What it does
Upgrades Signal Radar (Tab 10) from 7 rule-based strategies to ML models:
- **LightGBM / XGBoost / CatBoost** — gradient boosting on alpha factors
- **LSTM / GRU / Transformer** — deep learning on price sequences
- **Feature Engineering** — Alpha101, Alpha158, custom factors
- **Walk-forward backtesting** — realistic out-of-sample evaluation
- **RL Trading** — PPO/A2C/DQN agents (optional, advanced)

### Files to copy
```
u:/Fincept/fincept-qt/scripts/ai_quant_lab/qlib_service.py             → u:/PythonN/ai_quant_lab/qlib_service.py
u:/Fincept/fincept-qt/scripts/ai_quant_lab/qlib_feature_engineering.py → u:/PythonN/ai_quant_lab/qlib_features.py
u:/Fincept/fincept-qt/scripts/ai_quant_lab/qlib_advanced_backtest.py   → u:/PythonN/ai_quant_lab/qlib_backtest.py
u:/Fincept/fincept-qt/scripts/ai_quant_lab/qlib_evaluation.py          → u:/PythonN/ai_quant_lab/qlib_eval.py
```

### Adaptation needed
- `qlib_service.py` is CLI-oriented (JSON stdout) — wrap in a `QuantLabService` class with Streamlit-friendly methods
- Data source: qlib expects its own data format. Bridge via `s_data_load.py` → convert to qlib-compatible DataFrame
- Model persistence: save trained models to `u:/PythonN/json/quant_lab/models/`

### New sub-tab in Signal Radar (Tab 10): `🧠 ML Models`
Add as 5th sub-tab alongside existing Signal Generator / Monitor / Performance / Scenario Planner.

**Sub-tabs within ML Models:**
1. **Train** — select universe + model type + feature set → train → show IC/ICIR metrics
2. **Backtest** — walk-forward backtest → equity curve + Sharpe/MaxDD table
3. **Live Predict** — run trained model on current data → ranked signal list → push to Signal DB
4. **Model Registry** — list saved models, load/delete

**UI layout (Train):**
```
[Universe selector]  [Model: LightGBM ▼]  [Features: Alpha158 ▼]
[Train period: 2020-01-01 → 2024-12-31]  [Val period: 2025-01-01 → today]

[▶ Train Model]

Results:
  IC: 0.042  |  ICIR: 0.61  |  Rank IC: 0.038  |  Rank ICIR: 0.55
  
  Feature Importance chart (top 20 factors)
  IC decay chart (1d, 5d, 10d, 20d)
```

### Dependencies
```
# In b1 conda env:
pip install qlib lightgbm xgboost catboost
# Optional deep learning:
pip install torch  # already in b1 for QuantLib env
```

### Integration with existing Signal Radar
- ML signals use same `Signal` dataclass from [`signal_engine.py`](u:/PythonN/signal_engine.py)
- Same `signal_db.py` storage — add `strategy = "ML_LightGBM"` etc.
- Same push-to-Scenario-Planner bridge via `signal_planner.py`

### Todo items
- [ ] Create `u:/PythonN/ai_quant_lab/` directory
- [ ] Copy + adapt `qlib_service.py` → `QuantLabService` class
- [ ] Copy + adapt `qlib_features.py`
- [ ] Copy + adapt `qlib_backtest.py`
- [ ] Copy + adapt `qlib_eval.py`
- [ ] Write `render_ml_models_subtab()` in `pikachu.py`
- [ ] Add as 5th sub-tab in `render_signal_radar_tab()`
- [ ] Test LightGBM train on G10 FX universe

---

## Phase 3 — Multi-LLM AI Personas

### What it does
Upgrades LLM Assistant (Tab 7) with:
- **Investor personas** — Buffett, Graham, Lynch, Munger, Soros, Druckenmiller, Dalio, Klarman, Marks
- **Multi-provider support** — OpenAI, Anthropic, Gemini, Groq, DeepSeek, Ollama (local)
- **Alpha Arena** — multi-LLM trading competition: pit models against each other on same market data

### Files to copy
```
u:/Fincept/fincept-qt/scripts/agno_trading_service.py          → u:/PythonN/agno_trading/service.py
u:/Fincept/fincept-qt/scripts/agno_trading/__init__.py         → u:/PythonN/agno_trading/__init__.py
u:/Fincept/fincept-qt/scripts/agno_trading/utils/confidence_scorer.py → u:/PythonN/agno_trading/confidence_scorer.py
u:/Fincept/fincept-qt/scripts/agno_trading/utils/tp_sl_calculator.py  → u:/PythonN/agno_trading/tp_sl_calculator.py
```

### Persona System Prompts (to write fresh — Fincept's are in C++)
Each persona gets a specialized system prompt prepended to the existing `LLM_SYSTEM_PROMPT`:

| Persona | Style | Focus |
|---------|-------|-------|
| **Warren Buffett** | Long-term value, moat analysis | Intrinsic value, competitive advantage |
| **George Soros** | Reflexivity theory, macro | Currency crises, regime changes |
| **Stanley Druckenmiller** | Macro momentum | Rate differentials, positioning |
| **Ray Dalio** | All-weather, debt cycles | Macro cycles, risk parity |
| **Howard Marks** | Risk-first, cycles | Market cycles, second-level thinking |
| **Seth Klarman** | Deep value, margin of safety | Distressed assets, downside protection |
| **Peter Lynch** | Growth at reasonable price | Earnings growth, sector rotation |
| **Benjamin Graham** | Quantitative value | P/B, P/E screens, net-nets |
| **Charlie Munger** | Mental models, quality | Business quality, management |

### Multi-provider support
Add to LLM settings panel:
```python
PROVIDERS = {
    "MiniMax": {"base_url": MINIMAX_BASE_URL, "models": ["MiniMax-Text-01"]},
    "OpenAI": {"base_url": "https://api.openai.com/v1", "models": ["gpt-4o", "gpt-4o-mini"]},
    "Anthropic": {"base_url": "https://api.anthropic.com/v1", "models": ["claude-opus-4-5", "claude-sonnet-4-5"]},
    "Groq": {"base_url": "https://api.groq.com/openai/v1", "models": ["llama-3.3-70b-versatile", "mixtral-8x7b"]},
    "DeepSeek": {"base_url": "https://api.deepseek.com/v1", "models": ["deepseek-chat", "deepseek-reasoner"]},
    "Ollama": {"base_url": "http://localhost:11434/v1", "models": ["llama3.2", "qwen2.5", "mistral"]},
}
```

### Alpha Arena sub-tab
Port [`agno_trading_service.py`](u:/Fincept/fincept-qt/scripts/agno_trading_service.py) to Streamlit:
- Configure 2–4 LLM models (different providers/personas)
- Feed same market context (from MariaDB / Bloomberg)
- Each model outputs: direction (long/short), confidence (0–1), TP/SL levels
- Leaderboard: ranked by cumulative P&L bps

**UI layout:**
```
[Model 1: GPT-4o / Buffett]  [Model 2: Claude / Soros]  [Model 3: Groq / Druckenmiller]

[Market Context: CNH Curncy 30d]  [▶ Run Competition Cycle]

Leaderboard:
  Rank | Model       | Persona      | Direction | Confidence | TP    | SL    | P&L bps
  1    | GPT-4o      | Buffett      | Long      | 0.82       | 7.35  | 7.18  | +42
  2    | Claude      | Soros        | Short     | 0.71       | 7.20  | 7.32  | +18
  3    | Groq/Llama  | Druckenmiller| Long      | 0.65       | 7.38  | 7.22  | -5
```

### Changes to existing LLM tab
- Add "Persona" dropdown above chat input (default: Generic Analyst)
- Add "Provider" + "Model" selectors (replace hardcoded MiniMax)
- Add "Alpha Arena" as 3rd sub-tab (alongside Chat + Obsidian News Vault)

### Dependencies
```
pip install openai anthropic  # openai already installed
# Groq/DeepSeek use openai-compatible API — no extra deps
```

### Todo items
- [ ] Write `PERSONA_PROMPTS` dict (9 personas)
- [ ] Add provider/model selector to LLM settings
- [ ] Add persona dropdown to chat UI
- [ ] Copy + adapt `agno_trading/` modules
- [ ] Write `render_alpha_arena_subtab()` in `pikachu.py`
- [ ] Add Alpha Arena as 3rd sub-tab in LLM tab
- [ ] Test with 2 providers on CNH Curncy context

---

## Phase 4 — Free Data Connectors (yfinance + AKShare)

### What it does
Adds free/open data sources as fallback/supplement to Bloomberg:
- **yfinance** — US equities, ETFs, options chains, global indices
- **AKShare** — 1200+ Chinese financial data endpoints (A-shares, bonds, futures, macro) — all FREE

### Files to copy
```
u:/Fincept/fincept-qt/scripts/yfinance_data.py              → u:/PythonN/connectors/yfinance_loader.py
u:/Fincept/fincept-qt/scripts/akshare_data.py              → u:/PythonN/connectors/akshare_loader.py
u:/Fincept/fincept-qt/scripts/akshare_economics_china.py   → u:/PythonN/connectors/akshare_china.py
u:/Fincept/fincept-qt/scripts/akshare_economics_global.py  → u:/PythonN/connectors/akshare_global.py
```

### Adaptation needed
- Strip Qt/C++ JSON stdout protocol — expose as Python functions returning DataFrames
- Normalize column names to Pikachu schema: `datetime`, `open_price`, `high_price`, `low_price`, `close_price`, `volume`
- Add to `s_data_load.py` as new source option: `load_yfinance()`, `load_akshare()`

### Integration points
1. **Variable Workshop (Tab 3)** — add "YFinance" and "AKShare" to data source selector
2. **Chart Explorer** — tickers can now be yfinance symbols (e.g. `AAPL`, `^HSI`, `BTC-USD`)
3. **Signal Radar (Tab 10)** — universes can include yfinance tickers
4. **Vision Quant (Phase 1)** — already uses yfinance internally

### New `connectors/` module structure
```
u:/PythonN/connectors/
    __init__.py
    yfinance_loader.py    # get_quote(), get_historical(), get_options_chain()
    akshare_loader.py     # get_stock_zh_a(), get_macro_china(), get_futures()
    akshare_china.py      # ChinaEconomicsWrapper
    akshare_global.py     # GlobalEconomicsWrapper
    base.py               # DataConnector ABC with normalize_df()
```

### New Pikachu tab: `🌐 Data Explorer` (Tab 12)
Browse and download data from any connector without Bloomberg:

**Sub-tabs:**
1. **YFinance** — search symbol → quote + historical chart + options chain
2. **AKShare China** — A-shares, bonds, futures, macro indicators
3. **AKShare Global** — World Bank, IMF, FRED-equivalent data
4. **Export** — download any dataset as CSV

### Dependencies
```
pip install yfinance akshare
```

### Todo items
- [ ] Create `u:/PythonN/connectors/` directory + `base.py` ABC
- [ ] Copy + adapt `yfinance_loader.py` (strip CLI, normalize schema)
- [ ] Copy + adapt `akshare_loader.py` (strip CLI, normalize schema)
- [ ] Copy + adapt `akshare_china.py`, `akshare_global.py`
- [ ] Update `s_data_load.py` with `load_yfinance()` + `load_akshare()`
- [ ] Update Variable Workshop data source selector
- [ ] Write `render_data_explorer_tab()` in `pikachu.py`
- [ ] Add tab to main navigation
- [ ] Test with 10 tickers across both connectors

---

## Summary: New Tabs Added to Pikachu

| Tab # | Name | Phase | New Deps |
|-------|------|-------|----------|
| 11 | 📸 Vision Quant | 1 | yfinance |
| 10 (sub) | 🧠 ML Models (in Signal Radar) | 2 | qlib, lightgbm, xgboost |
| 7 (sub) | 🏆 Alpha Arena (in LLM tab) | 3 | openai (already installed) |
| 12 | 🌐 Data Explorer | 4 | yfinance, akshare |

## Mermaid: Implementation Flow

```mermaid
flowchart TD
    A[Start] --> B[Phase 1: Vision Quant]
    B --> B1[Copy scorer.py + utils.py]
    B1 --> B2[Adapt: remove CLI, fix paths]
    B2 --> B3[Write render_vision_quant_tab]
    B3 --> B4[Add Tab 11 to pikachu.py]
    B4 --> C[Phase 2: AI Quant Lab]
    C --> C1[Copy qlib_service.py + 3 modules]
    C1 --> C2[Wrap as QuantLabService class]
    C2 --> C3[Write render_ml_models_subtab]
    C3 --> C4[Add as 5th sub-tab in Signal Radar]
    C4 --> D[Phase 3: Multi-LLM Personas]
    D --> D1[Write PERSONA_PROMPTS dict]
    D1 --> D2[Add provider/model selector]
    D2 --> D3[Copy agno_trading modules]
    D3 --> D4[Write render_alpha_arena_subtab]
    D4 --> D5[Add Alpha Arena to LLM tab]
    D5 --> E[Phase 4: Free Data Connectors]
    E --> E1[Create connectors/ module]
    E1 --> E2[Copy + adapt yfinance + akshare]
    E2 --> E3[Update s_data_load.py]
    E3 --> E4[Write render_data_explorer_tab]
    E4 --> E5[Add Tab 12 to pikachu.py]
    E5 --> F[Done]
```
