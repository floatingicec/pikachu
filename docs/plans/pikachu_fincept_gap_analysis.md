# Pikachu vs Fincept Terminal: Gap Analysis & Enhancement Plan

**Date:** 2026-04-25  
**Objective:** Compare [`pikachu.py`](u:/PythonN/pikachu.py) (Macro PM Dashboard) with [Fincept Terminal](u:/Fincept) (Open-Source Bloomberg Alternative) to identify portable features

---

## Executive Summary

**Pikachu** is a specialized Streamlit dashboard (4157 lines) for macro hedge fund PMs with Bloomberg/MariaDB integration, QuantLib pricing, and LLM-powered analytics.

**Fincept Terminal** is a C++20/Qt6 desktop app (v4.0.2) with 100+ Python data connectors, 16 broker integrations, AI trading agents, and institutional-grade features.

**Key Finding:** Fincept has **5 major feature categories** that would significantly enhance Pikachu without requiring C++ rewrites — all are pure Python scripts that can be adapted to Streamlit.

---

## Architecture Comparison

| Aspect | Pikachu | Fincept Terminal |
|--------|---------|------------------|
| **Framework** | Streamlit (Python) | Qt6 (C++20) + Embedded Python |
| **Lines of Code** | 4,157 (single file) | ~50K+ C++ + 100+ Python scripts |
| **Data Sources** | Bloomberg (blp), MariaDB | 100+ connectors (yfinance, akshare, polygon, kraken, FRED, IMF, World Bank, DBnomics) |
| **Trading** | None | 16 brokers (Zerodha, AngelOne, IBKR, Alpaca, Kraken, HyperLiquid) + paper trading |
| **AI/LLM** | MiniMax chat + tool execution | 37 AI agents (Buffett, Graham, Lynch, Munger) + multi-provider (OpenAI, Anthropic, Gemini, Groq, DeepSeek, Ollama) |
| **Quant Analytics** | QuantLib (IR curves, FX forwards, options), Monte Carlo, Signal Radar | QuantLib Suite (18 modules), AI Quant Lab (qlib ML models, HFT, RL trading), Vision Quant (chart pattern recognition) |
| **Target User** | Macro PM (single user) | Retail/Institutional traders + researchers |

---

## Feature Gap Analysis

### ✅ What Pikachu Has (Unique Strengths)

1. **Bloomberg Integration** — Native [`blp`](u:/PythonN/api_bloomberg.py) library with persistent session
2. **CFETS China Fixing Model** — 3-component CNY parity prediction with basket calculator
3. **Bond Issuance Monitor** — BQL-sourced bond data with seasonality analysis
4. **Scenario Planner** — Trade optimization with scenario Sharpe ranking
5. **Variable Workshop** — Universe manager + custom transforms (16 types) + chart explorer
6. **IR Curves** — Multi-currency (HKD/USD/CNH/EUR/SGD) with carry trade matrix
7. **Obsidian News Vault** — Article scraping + LLM summarization + JSONL storage

### 🔴 What Pikachu Lacks (Fincept Advantages)

#### 1. **Alternative Data Connectors** (100+ sources)
Pikachu relies solely on Bloomberg + MariaDB. Fincept has free/open data sources:

| Category | Fincept Scripts | Use Case |
|----------|----------------|----------|
| **Market Data** | [`yfinance_data.py`](u:/Fincept/fincept-qt/scripts/yfinance_data.py) (1147 lines) | US equities, ETFs, options chains |
| **China Data** | [`akshare_data.py`](u:/Fincept/fincept-qt/scripts/akshare_data.py) (485 lines) + 10 specialized modules | A-shares, bonds, futures, macro (1200+ endpoints, FREE) |
| **Crypto** | Kraken/HyperLiquid WebSocket, Polygon | Real-time BTC/ETH/altcoins |
| **Macro/Economics** | [`worldbank_data.py`](u:/Fincept/fincept-qt/scripts/worldbank_data.py), FRED, IMF, DBnomics | Global GDP, inflation, rates |
| **Alternative** | Maritime tracking (AIS), geopolitics, satellite data | Supply chain, conflict zones |

**Impact:** Pikachu PMs could backtest strategies on free data before committing Bloomberg capacity.

#### 2. **AI Quant Lab** (ML-Powered Trading)
Pikachu has basic signal generation (7 strategies). Fincept has full ML pipeline:

| Module | File | Capability |
|--------|------|------------|
| **Qlib Service** | [`qlib_service.py`](u:/Fincept/fincept-qt/scripts/ai_quant_lab/qlib_service.py) (1474 lines) | LightGBM, XGBoost, CatBoost, LSTM, GRU, Transformer models |
| **Feature Engineering** | [`qlib_feature_engineering.py`](u:/Fincept/fincept-qt/scripts/ai_quant_lab/qlib_feature_engineering.py) | Alpha101, Alpha158, custom factor discovery |
| **RL Trading** | [`qlib_rl.py`](u:/Fincept/fincept-qt/scripts/ai_quant_lab/qlib_rl.py) | Reinforcement learning agents (PPO, A2C, DQN) |
| **HFT** | [`qlib_high_frequency.py`](u:/Fincept/fincept-qt/scripts/ai_quant_lab/qlib_high_frequency.py) | Tick-level microstructure analysis |
| **Meta-Learning** | [`qlib_meta_learning.py`](u:/Fincept/fincept-qt/scripts/ai_quant_lab/qlib_meta_learning.py) | Model ensembles, transfer learning |

**Impact:** Pikachu Signal Radar (Tab 10) could evolve from rule-based to ML-driven alpha generation.

#### 3. **Vision Quant** (Chart Pattern Recognition)
Pikachu has no visual analysis. Fincept has:

| Module | File | Capability |
|--------|------|------------|
| **Pattern Scorer** | [`vision_quant/scorer.py`](u:/Fincept/fincept-qt/scripts/vision_quant/scorer.py) (333 lines) | Multi-factor scoring: Vision (pattern win rate) + Fundamental (P/E, ROE) + Technical (MA, RSI, MACD) → BUY/WAIT/SELL |
| **Setup Index** | [`vision_quant/setup_index.py`](u:/Fincept/fincept-qt/scripts/vision_quant/setup_index.py) | FAISS vector DB for chart similarity search |

**Impact:** Add a "Chart Pattern" tab to Pikachu — upload chart image → get similar historical patterns + win rate.

#### 4. **Live Trading Execution** (16 Brokers)
Pikachu is analysis-only. Fincept has full order management:

| Broker Category | Supported | API Type |
|----------------|-----------|----------|
| **India** | Zerodha, AngelOne, Upstox, Fyers, Dhan, Groww, Kotak, IIFL, 5paisa, AliceBlue, Shoonya, Motilal | REST + WebSocket |
| **Global** | IBKR, Alpaca, Tradier, Saxo | REST + WebSocket |
| **Crypto** | Kraken, HyperLiquid | WebSocket tick feeds |

**Impact:** Pikachu Scenario Planner (Tab 6) could auto-execute top-ranked trades via broker API.

#### 5. **Multi-LLM AI Agents** (37 Personas)
Pikachu has 1 generic LLM assistant. Fincept has specialized agents:

| Category | Agents | Prompt Engineering |
|----------|--------|-------------------|
| **Investor Personas** | Buffett, Graham, Lynch, Munger, Klarman, Marks, Dalio, Soros, Druckenmiller | Value investing, contrarian, macro |
| **Economic** | Keynesian, Austrian, MMT, Supply-Side | Policy analysis |
| **Geopolitics** | Realist, Liberal, Constructivist | Risk assessment |

Plus [`agno_trading_service.py`](u:/Fincept/fincept-qt/scripts/agno_trading_service.py) (547 lines) — multi-LLM trading competition with leaderboard.

**Impact:** Pikachu LLM tab (Tab 7) could offer "Ask Buffett" / "Ask Soros" modes for strategy validation.

---

## Recommended Enhancements (Priority Order)

### 🥇 **Priority 1: Alternative Data Connectors** (High Impact, Low Effort)

**Goal:** Reduce Bloomberg dependency, enable free data backtesting

**Implementation:**
1. Copy [`yfinance_data.py`](u:/Fincept/fincept-qt/scripts/yfinance_data.py) → adapt to Pikachu's [`s_data_load.py`](u:/PythonN/s_data_load.py)
2. Copy [`akshare_data.py`](u:/Fincept/fincept-qt/scripts/akshare_data.py) + specialized modules → new `akshare_loader.py`
3. Add "Data Source" selector to Variable Workshop (Tab 3): Bloomberg | YFinance | AKShare
4. Update [`c_vari.py`](u:/PythonN/c_vari.py) to support multi-source fallback

**Files to Port:**
- [`yfinance_data.py`](u:/Fincept/fincept-qt/scripts/yfinance_data.py) (1147 lines)
- [`akshare_data.py`](u:/Fincept/fincept-qt/scripts/akshare_data.py) (485 lines)
- [`akshare_economics_china.py`](u:/Fincept/fincept-qt/scripts/akshare_economics_china.py)
- [`akshare_economics_global.py`](u:/Fincept/fincept-qt/scripts/akshare_economics_global.py)

**Effort:** 2-3 days  
**Value:** Unlock free data for 90% of use cases

---

### 🥈 **Priority 2: Vision Quant (Chart Pattern Recognition)** (Medium Impact, Medium Effort)

**Goal:** Add visual analysis to Pikachu's quant toolkit

**Implementation:**
1. New tab: "📸 Chart Pattern Analyzer"
2. Upload chart image → extract OHLCV via OCR or manual input
3. Run [`vision_quant/scorer.py`](u:/Fincept/fincept-qt/scripts/vision_quant/scorer.py) → get V+F+Q score
4. Optional: Build FAISS index from historical Pikachu data for similarity search

**Files to Port:**
- [`vision_quant/scorer.py`](u:/Fincept/fincept-qt/scripts/vision_quant/scorer.py) (333 lines)
- [`vision_quant/utils.py`](u:/Fincept/fincept-qt/scripts/vision_quant/utils.py)
- [`vision_quant/setup_index.py`](u:/Fincept/fincept-qt/scripts/vision_quant/setup_index.py) (optional)

**Effort:** 3-4 days  
**Value:** Unique feature — no other PM dashboard has this

---

### 🥉 **Priority 3: AI Quant Lab (ML Models)** (High Impact, High Effort)

**Goal:** Upgrade Signal Radar (Tab 10) from rule-based to ML-driven

**Implementation:**
1. Install `qlib` in Pikachu's conda env
2. Copy [`qlib_service.py`](u:/Fincept/fincept-qt/scripts/ai_quant_lab/qlib_service.py) → adapt to Streamlit
3. Add "ML Models" sub-tab to Signal Radar:
   - Train LightGBM/XGBoost on historical signals
   - Backtest with walk-forward validation
   - Deploy best model for live signal generation
4. Integrate with existing [`signal_engine.py`](u:/PythonN/signal_engine.py)

**Files to Port:**
- [`qlib_service.py`](u:/Fincept/fincept-qt/scripts/ai_quant_lab/qlib_service.py) (1474 lines)
- [`qlib_feature_engineering.py`](u:/Fincept/fincept-qt/scripts/ai_quant_lab/qlib_feature_engineering.py)
- [`qlib_advanced_backtest.py`](u:/Fincept/fincept-qt/scripts/ai_quant_lab/qlib_advanced_backtest.py)
- [`qlib_evaluation.py`](u:/Fincept/fincept-qt/scripts/ai_quant_lab/qlib_evaluation.py)

**Effort:** 1-2 weeks  
**Value:** Transform Pikachu into ML-powered alpha research platform

---

### 🏅 **Priority 4: Multi-LLM AI Agents** (Medium Impact, Low Effort)

**Goal:** Add persona-based LLM modes to Tab 7

**Implementation:**
1. Extract agent prompts from Fincept's C++ source (likely in [`LlmService.cpp`](u:/Fincept/fincept-qt/src/ai_chat/LlmService.cpp))
2. Add dropdown to LLM Assistant tab: "Select Persona" → Buffett | Graham | Lynch | Soros | Generic
3. Prepend persona-specific system prompt to chat context
4. Optional: Add [`agno_trading_service.py`](u:/Fincept/fincept-qt/scripts/agno_trading_service.py) as "LLM Trading Competition" sub-tab

**Files to Port:**
- [`agno_trading_service.py`](u:/Fincept/fincept-qt/scripts/agno_trading_service.py) (547 lines)
- [`agno_trading/framework.py`](u:/Fincept/fincept-qt/scripts/agno_trading/framework.py)
- Agent prompts (extract from C++ or reverse-engineer)

**Effort:** 2-3 days  
**Value:** Fun feature, good for strategy validation

---

### 🎖️ **Priority 5: Live Trading Execution** (Low Priority for Macro PM)

**Goal:** Connect Scenario Planner to broker APIs

**Rationale:** Macro PMs typically execute via prime brokers, not retail APIs. This is more relevant for retail traders.

**Implementation (if needed):**
1. Copy Fincept's broker integration layer (C++ → Python wrapper)
2. Add "Execute Trade" button to Scenario Planner Results tab
3. Route to IBKR or Alpaca API

**Effort:** 1 week  
**Value:** Low for institutional users, high for retail

---

## Technical Feasibility

### ✅ **Easy Ports** (Pure Python, No Dependencies)
- YFinance connector
- AKShare connector
- Vision Quant scorer
- Multi-LLM agent prompts

### ⚠️ **Medium Complexity** (New Dependencies)
- AI Quant Lab (requires `qlib`, `pytorch`, `lightgbm`)
- Vision Quant FAISS index (requires `faiss-cpu`)

### ❌ **Hard Ports** (C++ Required)
- DataHub pub/sub architecture (C++20 template metaprogramming)
- Real-time WebSocket tick feeds (C++ performance critical)
- Qt6 UI components (not applicable to Streamlit)

---

## Recommended Roadmap

### Phase 1: Data Liberation (Week 1-2)
- [ ] Port YFinance connector
- [ ] Port AKShare connector
- [ ] Update Variable Workshop to support multi-source
- [ ] Test with free data backtest

### Phase 2: Visual Intelligence (Week 3)
- [ ] Port Vision Quant scorer
- [ ] Add Chart Pattern Analyzer tab
- [ ] Integrate with Signal Radar

### Phase 3: ML Upgrade (Week 4-5)
- [ ] Install qlib + dependencies
- [ ] Port qlib_service.py
- [ ] Add ML Models sub-tab to Signal Radar
- [ ] Train first model on historical signals

### Phase 4: AI Personas (Week 6)
- [ ] Extract agent prompts from Fincept
- [ ] Add persona selector to LLM tab
- [ ] Optional: Port agno_trading_service

---

## Files to Copy (Detailed List)

### Data Connectors
```
u:/Fincept/fincept-qt/scripts/yfinance_data.py              → u:/PythonN/connectors/yfinance_loader.py
u:/Fincept/fincept-qt/scripts/akshare_data.py              → u:/PythonN/connectors/akshare_loader.py
u:/Fincept/fincept-qt/scripts/akshare_economics_china.py   → u:/PythonN/connectors/akshare_china.py
u:/Fincept/fincept-qt/scripts/akshare_economics_global.py  → u:/PythonN/connectors/akshare_global.py
```

### Vision Quant
```
u:/Fincept/fincept-qt/scripts/vision_quant/scorer.py       → u:/PythonN/vision_quant/scorer.py
u:/Fincept/fincept-qt/scripts/vision_quant/utils.py        → u:/PythonN/vision_quant/utils.py
u:/Fincept/fincept-qt/scripts/vision_quant/setup_index.py  → u:/PythonN/vision_quant/setup_index.py
```

### AI Quant Lab
```
u:/Fincept/fincept-qt/scripts/ai_quant_lab/qlib_service.py              → u:/PythonN/ai_quant_lab/qlib_service.py
u:/Fincept/fincept-qt/scripts/ai_quant_lab/qlib_feature_engineering.py  → u:/PythonN/ai_quant_lab/qlib_features.py
u:/Fincept/fincept-qt/scripts/ai_quant_lab/qlib_advanced_backtest.py    → u:/PythonN/ai_quant_lab/qlib_backtest.py
u:/Fincept/fincept-qt/scripts/ai_quant_lab/qlib_evaluation.py           → u:/PythonN/ai_quant_lab/qlib_eval.py
```

### AI Trading
```
u:/Fincept/fincept-qt/scripts/agno_trading_service.py      → u:/PythonN/agno_trading/service.py
u:/Fincept/fincept-qt/scripts/agno_trading/framework.py    → u:/PythonN/agno_trading/framework.py
u:/Fincept/fincept-qt/scripts/agno_trading/utils/          → u:/PythonN/agno_trading/utils/
```

---

## Conclusion

**Fincept Terminal** is a treasure trove of production-ready Python scripts that can dramatically enhance **Pikachu** without requiring C++ expertise.

**Top 3 Wins:**
1. **Free Data** — Break Bloomberg lock-in with yfinance + akshare
2. **Visual Analysis** — Add chart pattern recognition (unique differentiator)
3. **ML Alpha** — Upgrade from rule-based to ML-driven signal generation

**Estimated Total Effort:** 4-6 weeks for all priorities  
**Risk:** Low — all ports are pure Python, no C++ required

**Next Step:** User approval on priority order → begin Phase 1 (Data Liberation)
