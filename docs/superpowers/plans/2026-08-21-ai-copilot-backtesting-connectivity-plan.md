# AI Copilot Deep Connectivity with Backtesting Suite Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (- [ ]) syntax for tracking.

**Goal:** Provide full programmatic and interactive connectivity between the LangGraph AI Copilot and the event-driven Backtesting Suite with headless execution, in-chat Plotly attribution waterfall visuals, and dual-axis equity/drawdown curves.

**Architecture:** Implement a headless execution tool un_backtest in src/core/llm_tools.py executing BacktestEngine, in-chat Plotly visual tools plot_backtest_attribution and plot_backtest_equity_curve in src/core/copilot_ui_tools.py, integrate with LangGraph ReAct agent in src/core/copilot_graph.py, and register UI chips in src/dash_app/components/copilot_widget.py.

**Tech Stack:** Python 3.12/3.13, LangGraph, LangChain, Plotly, Pandas, QuantLib, Pytest.

## Global Constraints
- Governed Data Access via rom src.data import dao (no raw SQL).
- Canonical Symbology resolution via ReferenceService.
- 100% Defensive Error Boundaries (safe JSON serialization and diagnostic messages).
- All public functions type-annotated and covered by unit tests.

---

### Task 1: Write TDD Test Suite for Copilot Backtesting Tools

**Files:**
- Create: 	ests/core/test_copilot_backtest_integration.py

**Interfaces:**
- Consumes: _tool_run_backtest from src.core.llm_tools, plot_backtest_attribution and plot_backtest_equity_curve from src.core.copilot_ui_tools, uild_copilot_tools from src.core.copilot_graph.
- Produces: Test assertions for headless execution, JSON-serialized Plotly visual payloads, and tool registry bindings.

- [ ] **Step 1: Write the failing test suite**
- [ ] **Step 2: Run test suite to verify tests fail (RED)**
- [ ] **Step 3: Verify failure causes are missing tools / functions**

---

### Task 2: Implement Backend Headless Backtest Execution Tool

**Files:**
- Modify: src/core/llm_tools.py

**Interfaces:**
- Consumes: src.backtest.engine.BacktestEngine, src.strategies.backtest_adapters.create_backtest_adapter, src.data.dao.
- Produces: _tool_run_backtest registered in ToolRegistry under category nalysis.

- [ ] **Step 1: Implement _tool_run_backtest in src/core/llm_tools.py**
- [ ] **Step 2: Register tool in _build_registry()**
- [ ] **Step 3: Run Task 1 tests to verify _tool_run_backtest passes (GREEN)**

---

### Task 3: Implement In-Chat Plotly PnL Attribution & Equity Curve Visualizers

**Files:**
- Modify: src/core/copilot_ui_tools.py

**Interfaces:**
- Consumes: Plotly go.Waterfall, Plotly go.Scatter, src.backtest.engine.BacktestEngine, src.strategies.backtest_adapters.create_backtest_adapter.
- Produces: @tool("plot_backtest_attribution"), @tool("plot_backtest_equity_curve").

- [ ] **Step 1: Implement PlotBacktestAttributionInput and plot_backtest_attribution**
- [ ] **Step 2: Implement PlotBacktestEquityInput and plot_backtest_equity_curve**
- [ ] **Step 3: Register tools in COPILOT_UI_TOOLS**
- [ ] **Step 4: Run Task 1 tests to verify visualizer tools pass (GREEN)**

---

### Task 4: Enhance Copilot Widget Suggestion Chips & Action Bus Integration

**Files:**
- Modify: src/dash_app/components/copilot_widget.py

**Interfaces:**
- Consumes: SUGGESTION_CHIPS in src/dash_app/components/copilot_widget.py.
- Produces: Backtest suggestion chips and action routing.

- [ ] **Step 1: Add Backtest prompt chips to SUGGESTION_CHIPS**
- [ ] **Step 2: Verify uild_copilot_tools() in src/core/copilot_graph.py binds new tools without conflicts**

---

### Task 5: Update Master Specification & Architecture Documentation

**Files:**
- Modify: docs/MASTER_SPECIFICATION.md
- Modify: docs/ARCHITECTURE.md

**Interfaces:**
- Documents the Copilot $\longleftrightarrow$ Backtesting integration contracts and tools.

- [ ] **Step 1: Update docs/MASTER_SPECIFICATION.md with Copilot Backtesting Tool contracts**
- [ ] **Step 2: Run entire test suite pytest tests/core/test_copilot_backtest_integration.py to confirm 100% PASS**
