from __future__ import annotations

import uuid
import datetime as _dt
# -*- coding: utf-8 -*-
"""
llm_tools.py — Pikachu AI Agent Tool Registry

Extensible tool registry inspired by Fincept's MCP (Model Context Protocol).
Each tool has a name, description, JSON-schema parameters, and a handler function.
The registry formats tools for OpenAI/Anthropic native tool calling and also
builds a text catalog for injection into system prompts (fallback for models
without native tool support).
"""


import json
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Optional

from src.data import dao, unified_dao


# ---------------------------------------------------------------------------
# Core types
# ---------------------------------------------------------------------------

@dataclass
class ToolDefinition:
    name: str
    description: str
    parameters: Dict[str, Any]   # JSON Schema object
    handler: Callable[[Dict[str, Any]], str]
    category: str = "general"


@dataclass
class ToolCall:
    name: str
    args: Dict[str, Any]
    call_id: str = ""


@dataclass
class ToolResult:
    call_id: str
    name: str
    content: str
    is_error: bool = False


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

class ToolRegistry:
    """Central registry for all Pikachu agent tools."""

    def __init__(self):
        self._tools: Dict[str, ToolDefinition] = {}

    def register(self, tool: ToolDefinition) -> None:
        self._tools[tool.name] = tool

    def get_all(self) -> List[ToolDefinition]:
        return list(self._tools.values())

    def get(self, name: str) -> Optional[ToolDefinition]:
        return self._tools.get(name)

    def execute(self, name: str, args: Dict[str, Any]) -> ToolResult:
        tool = self._tools.get(name)
        if tool is None:
            return ToolResult(call_id="", name=name,
                              content=f"Unknown tool: {name}", is_error=True)
        try:
            result = tool.handler(args)
            return ToolResult(call_id="", name=name, content=str(result))
        except Exception as exc:
            return ToolResult(call_id="", name=name,
                              content=f"Tool error ({name}): {exc}", is_error=True)

    # ── Format for providers ────────────────────────────────────────────────

    def format_for_openai(self) -> List[Dict]:
        """OpenAI / Groq / DeepSeek / Ollama tool format."""
        return [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description,
                    "parameters": t.parameters,
                },
            }
            for t in self._tools.values()
        ]

    def format_for_anthropic(self) -> List[Dict]:
        """Anthropic tool format."""
        return [
            {
                "name": t.name,
                "description": t.description,
                "input_schema": t.parameters,
            }
            for t in self._tools.values()
        ]

    def build_catalog_prompt(self) -> str:
        """
        Text catalog injected into system prompt for models without native
        tool support (e.g. MiniMax). Mirrors Fincept's build_tool_catalog_for_prompt().
        """
        lines = ["## Available Tools\n",
                 "Call tools by writing a JSON block like:\n",
                 "```tool_call\n{\"name\": \"tool_name\", \"args\": {\"param\": \"value\"}}\n```\n"]
        by_cat: Dict[str, List[ToolDefinition]] = {}
        for t in self._tools.values():
            by_cat.setdefault(t.category, []).append(t)
        for cat, tools in sorted(by_cat.items()):
            lines.append(f"\n### {cat.title()}")
            for t in tools:
                props = t.parameters.get("properties", {})
                param_str = ", ".join(
                    f"{k}: {v.get('type', 'any')}" for k, v in props.items()
                )
                lines.append(f"- **{t.name}**({param_str}) — {t.description}")
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# Tool handlers
# ---------------------------------------------------------------------------

def _tool_list_tables(args: Dict) -> str:
    lines = ["**Databases & Tables:**"]
    for db in unified_dao.admin.databases().require_usable():
        tabs = unified_dao.admin.tables(db).require_usable()
        preview = ", ".join(tabs[:20])
        suffix = " ..." if len(tabs) > 20 else ""
        lines.append(f"- **{db}**: {preview}{suffix}")
    return "\n".join(lines)


def _tool_load_series(args: Dict) -> str:
    ticker = args.get("ticker", "").strip()
    days = int(args.get("days", 90))
    if not ticker:
        return "Error: ticker is required"
    try:
        from src.data.access.frame_utils import pivoted_to_long
        end = date.today()
        start = end - timedelta(days=days)
        df_raw = unified_dao.market.history(
            symbols=(ticker,),
            start=start,
            end=end,
            fields=("open_price", "high_price", "low_price", "close_price", "volume"),
        ).require_usable()
        df = pivoted_to_long(df_raw)
        tail_str = df.tail(10).to_string()
        res_head = f"**{ticker} (last {days}d, {len(df)} rows):**"
        return f"{res_head}\n`\n{tail_str}\n`"
    except Exception as e:
        return f"Error loading {ticker}: {e}"


def _tool_query_db(args: Dict) -> str:
    database = str(args.get("database", "")).strip()
    table = str(args.get("table", "")).strip()
    if not database or not table:
        return "Error: database and table are required"
    try:
        limit = int(args.get("limit", 20))
        filters = args.get("filters", {})
        if not isinstance(filters, dict):
            return "Error: filters must be an object"
        df = unified_dao.admin.browse(
            database=database,
            table=table,
            filters=filters,
            limit=limit,
        ).require_usable()
        return f"**Query result ({len(df)} rows):**\n```\n{df.head(20).to_string()}\n```"
    except Exception as e:
        return f"Data query error: {e}"


def _tool_navigate_to_tab(args: Dict) -> str:
    """Switch the active Pikachu tab via st.session_state."""
    tab_name = args.get("tab_name", "").lower().strip()
    TAB_MAP = {
        "database": 0, "db": 0,
        "worksheets": 1, "worksheet": 1,
        "variables": 2, "variable workshop": 2,
        "analysis": 3, "data analysis": 3,
        "quantlib": 4, "ql": 4,
        "scenario": 5, "scenario planner": 5,
        "llm": 6, "assistant": 6, "chat": 6,
        "cfets": 7,
        "bonds": 8, "bond issuance": 8,
        "signals": 9, "signal radar": 9,
        "monte carlo": 10, "mc": 10,
        "vol monitor": 11, "vol": 11, "volatility": 11,
        "riskv": 12, "risk": 12,
        "economics": 13, "macro": 13,
        "vision quant": 14, "vision": 14,
    }
    idx = TAB_MAP.get(tab_name, -1)
    if idx < 0:
        # fuzzy: find first key that contains the query
        for key, val in TAB_MAP.items():
            if tab_name in key or key in tab_name:
                idx = val
                break
    if idx >= 0:
        try:
            import streamlit as st
            st.session_state["active_tab"] = idx
        except Exception:
            pass
        return f"✅ Navigated to tab: {tab_name} (index {idx})"
    available = sorted(set(TAB_MAP.keys()))
    return f"Unknown tab '{tab_name}'. Available: {', '.join(available)}"


def _tool_list_tools(args: Dict) -> str:
    lines = ["**Available Pikachu Agent Tools:**\n"]
    for t in _REGISTRY.get_all():
        props = t.parameters.get("properties", {})
        param_str = ", ".join(f"{k}" for k in props)
        lines.append(f"- **{t.name}**({param_str}) — {t.description}")
    return "\n".join(lines)


def _tool_get_fx_rate(args: Dict) -> str:
    pair = args.get("pair", "CNH Curncy").strip()
    days = int(args.get("days", 5))
    try:
        from src.data.access.frame_utils import pivoted_to_long
        end = date.today()
        start = end - timedelta(days=days)
        df_raw = unified_dao.market.history(
            symbols=(pair,),
            start=start,
            end=end,
            fields=("close_price",),
        ).require_usable()
        df = pivoted_to_long(df_raw, value_col="close_price")
        if df.empty or "close_price" not in df.columns:
            return f"No price data found for {pair}"
        df = df.dropna(subset=["close_price"]).sort_values("trade_date")
        if df.empty:
            return f"No price data found for {pair}"
        last = df.iloc[-1]
        val = float(last["close_price"])
        tail_str = df.tail(5).to_string()
        res_head = f"**{pair}** last {days}d — latest close: {val:.4f}"
        return f"{res_head}\n`\n{tail_str}\n`"
    except Exception as e:
        return f"Error fetching {pair}: {e}"


def _tool_run_signal_radar(args: Dict) -> str:
    universe = args.get("universe", "FX")
    try:
        from src.strategies.signal_engine import SignalEngine, UNIVERSES
        if universe in UNIVERSES:
            universes = {universe: UNIVERSES[universe]}
        else:
            universes = UNIVERSES
        engine = SignalEngine()
        results = engine.run_all_strategies(universes=universes)
        if not results:
            return f"No signals generated for universe: {universe}"
        lines = [f"**Signal Radar — {universe}:**"]
        for sig in results[:20]:
            lines.append(f"- {sig.get('ticker','?')} | {sig.get('strategy','?')} | {sig.get('signal','?')}")
        return "\n".join(lines)
    except Exception as e:
        return f"Signal radar error: {e}"


def _tool_fetch_economics(args: Dict) -> str:
    source = args.get("source", "fred").lower()
    series_id = args.get("series_id", "")
    if not series_id:
        return "Error: series_id is required (e.g. 'GDP', 'UNRATE', 'CPIAUCSL')"
    try:
        if source == "fred":
            import os
            import sys
            fincept_dir = os.getenv("FINCEPT_SCRIPTS_DIR", "").strip()
            if fincept_dir and fincept_dir not in sys.path:
                sys.path.append(fincept_dir)
            from fred_data import get_series
            fred_key = os.getenv("FRED_API_KEY", "")
            if not fred_key:
                return "FRED_API_KEY not set in .env — add it to use FRED data"
            result = get_series(series_id, api_key=fred_key)
            if result.get("status") == "ok":
                obs = result.get("observations", [])[-10:]
                lines = [f"**FRED {series_id} (last {len(obs)} obs):**"]
                for o in obs:
                    lines.append(f"  {o.get('date','?')}: {o.get('value','?')}")
                return "\n".join(lines)
            return f"FRED error: {result.get('error', 'unknown')}"
        else:
            return f"Source '{source}' not yet supported. Use: fred"
    except Exception as e:
        return f"Economics fetch error: {e}"


def _tool_price_option(args: Dict) -> str:
    pair = args.get("pair", "EURUSD")
    spot = float(args.get("spot", 1.10))
    strike = float(args.get("strike", 1.10))
    expiry_days = int(args.get("expiry_days", 30))
    vol = float(args.get("vol", 0.08))
    rate_d = float(args.get("rate_d", 0.05))
    rate_f = float(args.get("rate_f", 0.03))
    opt_type = args.get("type", "call").lower()
    try:
        import QuantLib as ql
        today = ql.Date.todaysDate()
        expiry = today + expiry_days
        ql.Settings.instance().evaluationDate = today
        option_type = ql.Option.Call if opt_type == "call" else ql.Option.Put
        payoff = ql.PlainVanillaPayoff(option_type, strike)
        exercise = ql.EuropeanExercise(expiry)
        option = ql.VanillaOption(payoff, exercise)
        spot_h = ql.QuoteHandle(ql.SimpleQuote(spot))
        r_ts = ql.YieldTermStructureHandle(ql.FlatForward(today, rate_d, ql.Actual365Fixed()))
        q_ts = ql.YieldTermStructureHandle(ql.FlatForward(today, rate_f, ql.Actual365Fixed()))
        v_ts = ql.BlackVolTermStructureHandle(ql.BlackConstantVol(today, ql.NullCalendar(), vol, ql.Actual365Fixed()))
        process = ql.BlackScholesMertonProcess(spot_h, q_ts, r_ts, v_ts)
        engine = ql.AnalyticEuropeanEngine(process)
        option.setPricingEngine(engine)
        price = option.NPV()
        delta = option.delta()
        gamma = option.gamma()
        vega = option.vega()
        return (f"**{pair} {opt_type.upper()} Option:**\n"
                f"- Spot: {spot}, Strike: {strike}, Expiry: {expiry_days}d, Vol: {vol:.1%}\n"
                f"- Price: {price:.6f} | Delta: {delta:.4f} | Gamma: {gamma:.6f} | Vega: {vega:.6f}")
    except Exception as e:
        return f"Option pricing error: {e}"


def _tool_build_scenario(args: Dict) -> str:
    scenario_name = args.get("scenario_name", "")
    if not scenario_name:
        return "Error: scenario_name is required"
    try:
        from src.risk.scenario_engine import ScenarioShock
        # Return info about available scenarios from session state
        import streamlit as st
        scenarios = st.session_state.get("scenarios", [])
        if not scenarios:
            return "No scenarios defined yet. Go to the Scenario Planner tab to create scenarios."
        match = next((s for s in scenarios if scenario_name.lower() in str(s).lower()), None)
        if match:
            return f"**Scenario '{scenario_name}':**\n```\n{match}\n```"
        names = [str(s) for s in scenarios]
        return f"Scenario '{scenario_name}' not found. Available: {', '.join(names)}"
    except Exception as e:
        return f"Scenario error: {e}"


_CARRY_MATRIX_STRATEGIES = {
    "carry", "fx_carry", "carry_direction", "long_spot_carry", "short_spot_carry",
}


def _parse_backtest_window(args: Dict[str, Any]) -> tuple[date, date]:
    end_raw = args.get("end_date")
    start_raw = args.get("start_date")
    end_d = date.fromisoformat(str(end_raw)[:10]) if end_raw else date.today()
    if start_raw:
        start_d = date.fromisoformat(str(start_raw)[:10])
    else:
        days = int(args.get("days", 365))
        start_d = end_d - timedelta(days=max(30, days))
    return start_d, end_d


def _fmt_opt_num(val: Any, fmt: str) -> str:
    return format(float(val), fmt) if val is not None else "N/A"


def _run_carry_matrix_backtest(
    args: Dict[str, Any], strategy_key: str, symbol: str, start_d: date, end_d: date, tc_bps: float
) -> str:
    from src.backtest.matrix import orchestrator as mtx_orch
    from src.backtest.matrix.types import MatrixConfig
    from src.core.copilot_commands import (
        build_matrix_cache_key,
        normalize_backtest_horizon,
        normalize_fx_pair_code,
    )

    pair = normalize_fx_pair_code(symbol)
    horizon = normalize_backtest_horizon(args.get("horizon"), default="3M")
    sampling = str(args.get("sampling_mode", "non_overlapping")).strip().lower()
    if sampling not in {"non_overlapping", "overlapping"}:
        sampling = "non_overlapping"

    cfg = MatrixConfig(
        start_date=start_d,
        end_date=end_d,
        asset_classes=("FX Spot",),
        fx_pairs=(pair,),
        rates_curves=(),
        windows=(horizon,),
        sampling_mode=sampling,
        spot_tc_bps=tc_bps,
        em_spot_tc_bps=max(tc_bps, 5.0),
    )
    cache_key = build_matrix_cache_key(cfg)
    result = mtx_orch.run_strategy_matrix(cfg, use_cache=True, cache_key=cache_key)
    valid_rows = [
        r for r in result.rows
        if str(r.data_status).upper() != "UNAVAILABLE" and (r.n_trades or 0) > 0
    ]
    if not valid_rows or result.data_status == "UNAVAILABLE":
        warn_str = "; ".join(result.warnings[:3]) if result.warnings else "Missing canonical spot or rate differential history."
        return f"DataStatus.UNAVAILABLE: FX carry matrix backtest for {pair} ({horizon}, {start_d} to {end_d}) could not run — {warn_str}"

    lines = [
        f"### FX Carry Matrix Scorecard: {pair} ({horizon})",
        f"- **Period:** {start_d} to {end_d} | **Sampling:** `{sampling}` | **TC:** {tc_bps:.2f} bps | **Status:** `{result.data_status}` | **Cache:** `{cache_key}`",
        "",
        "| Strategy | Dir | Ann Ret % | Sharpe | Sortino | Max DD % | Carry Share % | Hit Rate % | DSR | Trades |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for r in valid_rows:
        lines.append(
            f"| **{r.strategy}** | {r.direction} | `{_fmt_opt_num(r.ann_return_pct, '+.2f')}%` | "
            f"`{_fmt_opt_num(r.sharpe, '.2f')}` | `{_fmt_opt_num(r.sortino, '.2f')}` | "
            f"`{_fmt_opt_num(r.max_dd_pct, '.2f')}%` | `{_fmt_opt_num(r.carry_theta_share_pct, '.1f')}%` | "
            f"`{_fmt_opt_num(r.hit_rate_pct, '.1f')}%` | `{_fmt_opt_num(r.dsr, '.2f')}` | `{r.n_trades}` |"
        )
    if result.warnings:
        lines.append(f"\n*Warnings:* {'; '.join(result.warnings[:3])}")
    return "\n".join(lines)


def _extract_pnl_vector_totals(pnl_vec: Any) -> Optional[tuple[float, float, float, float]]:
    if pnl_vec is None or getattr(pnl_vec, "empty", True):
        return None
    cols = set(pnl_vec.columns)
    if not {"daily_spot_pnl", "daily_roll_pnl", "daily_transaction_cost"}.intersection(cols):
        return None
    spot_pnl = float(pnl_vec["daily_spot_pnl"].sum()) if "daily_spot_pnl" in cols else 0.0
    carry_pnl = float(pnl_vec["daily_carry_pnl"].sum()) if "daily_carry_pnl" in cols else 0.0
    roll_pnl = float(pnl_vec["daily_roll_pnl"].sum()) if "daily_roll_pnl" in cols else 0.0
    slip_pnl = -abs(float(pnl_vec["daily_transaction_cost"].sum())) if "daily_transaction_cost" in cols else 0.0
    return spot_pnl, carry_pnl, roll_pnl, slip_pnl


def _tool_run_backtest(args: Dict) -> str:
    """Execute a zero-mock quantitative backtest (FX carry -> Matrix runner; others -> BacktestEngine)."""
    strategy_key = str(args.get("strategy", "carry")).lower().strip()
    symbol = str(args.get("symbol", "USDJPY")).strip()
    slippage_bps = float(args.get("slippage_bps", 2.0))
    initial_capital = float(args.get("initial_capital", 1_000_000.0))

    try:
        start_d, end_d = _parse_backtest_window(args)
        if strategy_key in _CARRY_MATRIX_STRATEGIES:
            return _run_carry_matrix_backtest(args, strategy_key, symbol, start_d, end_d, slippage_bps)

        from src.backtest.data import BacktestData
        from src.backtest.engine import BacktestEngine
        from src.backtest.strategy import create_strategy
        from src.core.copilot_commands import normalize_bloomberg_symbol

        try:
            canonical_symbol = unified_dao.reference.resolve_canonical(symbol)
        except Exception:
            canonical_symbol = None
        canonical_symbol = canonical_symbol or normalize_bloomberg_symbol(symbol)

        try:
            bt_data = BacktestData(symbols=[canonical_symbol], data_access=dao)
            bt_data.load_from_dao([canonical_symbol], start_date=start_d, end_date=end_d, period="D")
        except Exception as load_exc:
            return f"DataStatus.UNAVAILABLE: Could not load canonical history for {canonical_symbol} ({start_d} to {end_d}): {load_exc}"

        strat_map = {
            "momentum": "momentum",
            "rsi": "rsi",
            "mean_reversion": "mean_reversion",
            "breakout": "breakout",
            "sma": "sma_crossover",
            "sma_crossover": "sma_crossover",
        }
        actual_strat = strat_map.get(strategy_key)
        if not actual_strat:
            return f"Unsupported strategy '{strategy_key}'. Supported: {', '.join(sorted(_CARRY_MATRIX_STRATEGIES | set(strat_map)))}"

        engine = BacktestEngine(
            data=bt_data,
            strategy=create_strategy(actual_strat),
            initial_capital=initial_capital,
            slippage=slippage_bps * 1e-4,
        )
        result = engine.run(start_date=start_d, end_date=end_d, verbose=False)
        perf = getattr(result, "performance_metrics", None)
        if perf is None:
            return f"DataStatus.UNAVAILABLE: Backtest produced no performance metrics for {actual_strat} on {canonical_symbol}."

        lines = [
            f"### Backtest Scorecard: {actual_strat.upper()} on {canonical_symbol}",
            f"- **Period:** {start_d} to {end_d} | **Capital:** ${initial_capital:,.2f} | **Slippage:** {slippage_bps} bps",
            "",
            "| Metric | Value | Metric | Value |",
            "| :--- | :--- | :--- | :--- |",
            f"| **Total Return** | `{perf.total_return:+.2%}` | **Sharpe Ratio** | `{perf.sharpe_ratio:.2f}` |",
            f"| **Annualized Return** | `{perf.annualized_return:+.2%}` | **Sortino Ratio** | `{perf.sortino_ratio:.2f}` |",
            f"| **Max Drawdown** | `{perf.max_drawdown:.2%}` | **Calmar Ratio** | `{perf.calmar_ratio:.2f}` |",
            f"| **Win Rate** | `{perf.win_rate:.1%}` | **Profit Factor** | `{perf.profit_factor:.2f}` |",
        ]
        totals = _extract_pnl_vector_totals(getattr(result, "pnl_vector", None))
        if totals is not None:
            spot_pnl, carry_pnl, roll_pnl, slip_pnl = totals
            net_pnl = spot_pnl + carry_pnl + roll_pnl + slip_pnl
            denom = abs(net_pnl) + 1e-6
            lines.extend([
                "",
                "#### 4-Way Realized PnL Attribution",
                "| Component | Contribution ($) | Share % |",
                "| :--- | :--- | :--- |",
                f"| **Spot Movement** | `${spot_pnl:+,.2f}` | `{spot_pnl / denom:+.1%}` |",
                f"| **Carry Yield** | `${carry_pnl:+,.2f}` | `{carry_pnl / denom:+.1%}` |",
                f"| **Curve Roll** | `${roll_pnl:+,.2f}` | `{roll_pnl / denom:+.1%}` |",
                f"| **Transaction Costs** | `${slip_pnl:+,.2f}` | `{slip_pnl / denom:+.1%}` |",
                f"| **Net Total PnL** | `${net_pnl:+,.2f}` | `100.0%` |",
            ])
        return "\n".join(lines)
    except Exception as exc:
        return f"DataStatus.UNAVAILABLE: Backtest execution error for {strategy_key} on {symbol}: {exc}"


# ---------------------------------------------------------------------------
# Build the global registry
# ---------------------------------------------------------------------------


def _tool_run_event_study(kwargs: Dict[str, Any]) -> str:
    """Validate inputs and run real EventStudyEngine (no hardcoded fallback figures)."""
    ticker = str(kwargs.get("ticker", "")).strip()
    event_type = str(kwargs.get("event_type", "")).strip()
    trigger_dates = [d.strip() for d in event_type.split(",") if d.strip()]
    if not ticker or not trigger_dates:
        return (
            "DataStatus.UNAVAILABLE: run_event_study requires both `ticker` and explicit "
            "comma-separated ISO event dates in `event_type` (or open /event-study for preset macro calendars)."
        )
    try:
        from src.backtest.event_study_engine import EventStudyEngine

        direction = str(kwargs.get("direction", "long")).lower().strip()
        holding_months = int(kwargs.get("holding_months", 3))
        engine = EventStudyEngine()
        res = engine.run_event_study(
            ticker=ticker,
            event_dates=trigger_dates,
            direction=direction,
            holding_months=holding_months,
        )
        if not res:
            return f"DataStatus.UNAVAILABLE: Event study returned no observations for {ticker}."
        return f"**Event Study ({ticker}, {direction}, {holding_months}M):**\n{res}"
    except Exception as exc:
        return f"DataStatus.UNAVAILABLE: Event study could not execute for {ticker} ({exc}). Open /event-study to run interactively."


def _tool_search_research_rag(args: Dict) -> str:
    """Search the institutional Research RAG vault (PDFs, dealer notes, commentary) and return grounded citations."""
    query = str(args.get("query", "")).strip()
    if not query:
        return "Error: `query` is required for search_research_rag."

    try:
        top_sources = max(1, min(int(args.get("top_sources", 5)), 12))
    except (TypeError, ValueError):
        top_sources = 5

    raw_region = str(args.get("region") or "").strip()
    region = None if not raw_region or raw_region.lower() in {"all", "none"} else raw_region
    raw_topic = str(args.get("topic") or "").strip()
    topic = None if not raw_topic or raw_topic.lower() in {"all", "none"} else raw_topic
    raw_strat = str(args.get("strategist_id") or "").strip()
    strategist_id = None if not raw_strat or raw_strat.lower() in {"all", "none"} else raw_strat

    try:
        half_life_days = max(1.0, float(args.get("half_life_days", 90.0)))
    except (TypeError, ValueError):
        half_life_days = 90.0

    try:
        res = unified_dao.research.search(
            query,
            top_sources=top_sources,
            region=region,
            topic=topic,
            strategist_id=strategist_id,
            half_life_days=half_life_days,
            synthesize_with_llm=False,
        )
    except TypeError:
        # Backward compatibility if a test stub lacks synthesize_with_llm
        res = unified_dao.research.search(
            query,
            top_sources=top_sources,
            region=region,
            topic=topic,
            strategist_id=strategist_id,
            half_life_days=half_life_days,
        )
    except Exception as exc:
        return f"DataStatus.UNAVAILABLE: Research RAG search failed: {exc}"

    status_name = str(getattr(getattr(res, "status", None), "value", getattr(res, "status", ""))).upper()
    resp = getattr(res, "data", None)
    if status_name == "UNAVAILABLE" or resp is None:
        warn_msgs = [getattr(w, "message", str(w)) for w in (getattr(res, "warnings", ()) or ())]
        detail = "; ".join(warn_msgs) if warn_msgs else "RAG store unavailable."
        return f"DataStatus.UNAVAILABLE: {detail}"

    citations = list(getattr(resp, "citations", None) or [])
    if not citations:
        return (
            f"No matching institutional research excerpts found in Research RAG for query: '{query}'. "
            "Try broader keywords or remove region/topic filters."
        )

    plan = getattr(resp, "execution_plan", None) or {}
    latency = float(getattr(resp, "retrieval_latency_ms", 0.0) or 0.0)
    lines = [
        f"### Research RAG Retrieval ({len(citations)} citations | {latency:.1f} ms)",
        f"- **Query:** {query}",
        (
            f"- **Scope:** Region={plan.get('region') or 'Global'} | "
            f"Topic={plan.get('topic') or 'Macro'} | "
            f"Strategist={plan.get('strategist') or 'All Dealers (Consensus)'} | "
            f"Candidates={plan.get('candidate_pool_size', 0)}"
        ),
        "",
        "**Grounded Excerpts (cite inline as [1], [2], etc.):**",
    ]
    for cit in citations:
        cid = cit.get("citation_id", "?")
        src = cit.get("source") or "Unknown Source"
        pub_dt = cit.get("publication_date") or "N/A"
        reg_val = cit.get("region") or "Global"
        top_val = cit.get("topic") or "Macro"
        doc_id = cit.get("doc_id") or ""
        score = cit.get("final_score")
        score_s = f"{float(score):.4f}" if isinstance(score, (int, float)) else "N/A"
        excerpt = " ".join(str(cit.get("content") or "").split())
        if len(excerpt) > 700:
            excerpt = excerpt[:700].rstrip() + "..."
        lines.append(
            f"[{cid}] **{src}** ({pub_dt} | {reg_val} / {top_val} | doc=`{doc_id}` | score={score_s})\n"
            f"> {excerpt}"
        )
    return "\n\n".join(lines)


def _tool_initiate_paper_trade(kwargs: Dict[str, Any]) -> str:
    pair = str(kwargs.get("pair", "")).strip()
    if not pair:
        return "Error: `pair` is required to initiate a paper trade."
    direction = str(kwargs.get("direction", "LONG")).upper().strip()
    trade_id = f"PT-{uuid.uuid4().hex[:8].upper()}"
    try:
        from src.data.access.requests import TradeInitiationRequest

        if not hasattr(unified_dao, "trading") or not hasattr(unified_dao.trading, "initiate_trade"):
            return "DataStatus.UNAVAILABLE: Governed paper-trading ledger service is not mounted."
        req = TradeInitiationRequest(
            trade_id=trade_id,
            symbol=pair,
            direction=direction,
            asset_class="FX",
            status="Active",
        )
        unified_dao.trading.initiate_trade(req)
    except Exception as exc:
        return f"Error initiating paper trade for {pair}: {exc}"
    return (
        f"Trade Successfully Initiated & Tracked!\n"
        f"- Trade ID: {trade_id}\n"
        f"- Pair: {pair}\n"
        f"- Direction: {direction}\n"
        f"- Status: Active\n"
        f"- Timestamp: {_dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
    )

def _build_registry() -> ToolRegistry:
    reg = ToolRegistry()

    reg.register(ToolDefinition(
        name="list_tables",
        description="List all available databases and their tables in MariaDB",
        parameters={"type": "object", "properties": {}, "required": []},
        handler=_tool_list_tables,
        category="data",
    ))

    reg.register(ToolDefinition(
        name="load_series",
        description="Load OHLCV price series from MariaDB for a Bloomberg ticker",
        parameters={
            "type": "object",
            "properties": {
                "ticker": {"type": "string", "description": "Bloomberg ticker e.g. 'CNH Curncy', 'USGG10YR Index'"},
                "days":   {"type": "integer", "description": "Number of calendar days to look back", "default": 90},
            },
            "required": ["ticker"],
        },
        handler=_tool_load_series,
        category="data",
    ))

    reg.register(ToolDefinition(
        name="query_db",
        description="Browse a bounded, read-only table through the governed data-access layer",
        parameters={
            "type": "object",
            "properties": {
                "database": {"type": "string", "description": "Approved database name"},
                "table": {"type": "string", "description": "Approved table name"},
                "filters": {"type": "object", "description": "Exact-match column filters"},
                "limit": {"type": "integer", "description": "Maximum rows, up to 10,000", "default": 20},
            },
            "required": ["database", "table"],
        },
        handler=_tool_query_db,
        category="data",
    ))

    reg.register(ToolDefinition(
        name="get_fx_rate",
        description="Get recent FX rate history for a currency pair from MariaDB",
        parameters={
            "type": "object",
            "properties": {
                "pair": {"type": "string", "description": "Bloomberg FX ticker e.g. 'CNH Curncy', 'JPY Curncy'"},
                "days": {"type": "integer", "description": "Days of history", "default": 5},
            },
            "required": ["pair"],
        },
        handler=_tool_get_fx_rate,
        category="data",
    ))

    reg.register(ToolDefinition(
        name="fetch_economics",
        description="Fetch macroeconomic data series (FRED, World Bank, IMF)",
        parameters={
            "type": "object",
            "properties": {
                "source":    {"type": "string", "description": "Data source: fred", "default": "fred"},
                "series_id": {"type": "string", "description": "Series ID e.g. 'GDP', 'UNRATE', 'CPIAUCSL'"},
            },
            "required": ["series_id"],
        },
        handler=_tool_fetch_economics,
        category="data",
    ))

    reg.register(ToolDefinition(
        name="run_signal_radar",
        description="Run the 7-strategy quantitative signal scan across a ticker universe",
        parameters={
            "type": "object",
            "properties": {
                "universe": {"type": "string", "description": "Universe name e.g. 'FX', 'Rates', 'Equity'"},
            },
            "required": ["universe"],
        },
        handler=_tool_run_signal_radar,
        category="analysis",
    ))

    reg.register(ToolDefinition(
        name="price_option",
        description="Price a European FX option using QuantLib Black-Scholes-Merton",
        parameters={
            "type": "object",
            "properties": {
                "pair":        {"type": "string",  "description": "Currency pair e.g. EURUSD"},
                "spot":        {"type": "number",  "description": "Current spot rate"},
                "strike":      {"type": "number",  "description": "Option strike"},
                "expiry_days": {"type": "integer", "description": "Days to expiry"},
                "vol":         {"type": "number",  "description": "Implied vol e.g. 0.08 for 8%"},
                "rate_d":      {"type": "number",  "description": "Domestic risk-free rate", "default": 0.05},
                "rate_f":      {"type": "number",  "description": "Foreign risk-free rate",  "default": 0.03},
                "type":        {"type": "string",  "description": "call or put", "default": "call"},
            },
            "required": ["spot", "strike", "expiry_days", "vol"],
        },
        handler=_tool_price_option,
        category="analysis",
    ))

    reg.register(ToolDefinition(
        name="build_scenario",
        description="Look up a named scenario from the Scenario Planner",
        parameters={
            "type": "object",
            "properties": {
                "scenario_name": {"type": "string", "description": "Name of the scenario to retrieve"},
            },
            "required": ["scenario_name"],
        },
        handler=_tool_build_scenario,
        category="analysis",
    ))

    reg.register(ToolDefinition(
        name="navigate_to_tab",
        description="Switch the Pikachu dashboard to a different tab",
        parameters={
            "type": "object",
            "properties": {
                "tab_name": {
                    "type": "string",
                    "description": (
                        "Tab to navigate to. Options: database, worksheets, variables, "
                        "analysis, quantlib, scenario, llm, cfets, bonds, signals, "
                        "monte_carlo, vol_monitor, riskv, economics, vision_quant"
                    ),
                },
            },
            "required": ["tab_name"],
        },
        handler=_tool_navigate_to_tab,
        category="navigation",
    ))

    reg.register(ToolDefinition(
        name="run_backtest",
        description="Run a real zero-mock quantitative backtest in chat. Routes FX carry strategies to the Strategy Matrix FX Spot+Carry engine (1W/2W/1M/3M); other strategies run on BacktestEngine.",
        parameters={
            "type": "object",
            "properties": {
                "strategy": {
                    "type": "string",
                    "description": "Strategy key ('carry', 'long_spot_carry', 'short_spot_carry', 'carry_direction', 'momentum', 'mean_reversion', 'breakout', 'rsi', 'sma_crossover')",
                    "default": "carry",
                },
                "symbol": {
                    "type": "string",
                    "description": "Asset or pair symbol (e.g. 'USDJPY', 'USD/JPY', 'USDKRW', 'EURUSD', 'SPX Index')",
                    "default": "USDJPY",
                },
                "horizon": {
                    "type": "string",
                    "description": "Holding period horizon for FX carry matrix runs ('1W', '2W', '1M', '3M')",
                    "default": "3M",
                },
                "start_date": {
                    "type": "string",
                    "description": "Optional explicit start date YYYY-MM-DD (overrides days lookback)",
                },
                "end_date": {
                    "type": "string",
                    "description": "Optional explicit end date YYYY-MM-DD (defaults to today)",
                },
                "days": {
                    "type": "integer",
                    "description": "Historical lookback window in calendar days when start_date is omitted",
                    "default": 365,
                },
                "sampling_mode": {
                    "type": "string",
                    "description": "Cohort sampling for FX carry matrix ('non_overlapping' or 'overlapping')",
                    "default": "non_overlapping",
                },
                "slippage_bps": {
                    "type": "number",
                    "description": "One-way transaction cost / slippage in basis points",
                    "default": 2.0,
                },
                "initial_capital": {
                    "type": "number",
                    "description": "Initial starting capital in USD for single-strategy engine runs",
                    "default": 1000000.0,
                },
            },
            "required": ["strategy"],
        },
        handler=_tool_run_backtest,
        category="analysis",
    ))

    reg.register(ToolDefinition(
        name="list_tools",
        description="List all available agent tools and their parameters",
        parameters={"type": "object", "properties": {}, "required": []},
        handler=_tool_list_tools,
        category="system",
    ))

    
    reg.register(ToolDefinition(
        name="run_event_study",
        description="Run macro event study historical backtest and performance attribution",
        parameters={
            "type": "object",
            "properties": {
                "ticker": {"type": "string", "description": "Asset or currency pair ticker"},
                "direction": {"type": "string", "description": "Trade direction ('long' or 'short')", "default": "long"},
                "holding_months": {"type": "integer", "description": "Holding period in months", "default": 3},
                "event_type": {"type": "string", "description": "Comma-separated event dates or named event type"},
            },
            "required": ["ticker"],
        },
        handler=_tool_run_event_study,
        category="analysis",
    ))

    reg.register(ToolDefinition(
        name="search_research_rag",
        description=(
            "Search the institutional Research RAG vault (dealer PDFs, Bloomberg commentary, "
            "Google Trends narratives, and strategist notes) using 4-stage hybrid BM25 + vector "
            "retrieval with recency decay. Returns numbered citations [1]..[N] for grounded answers."
        ),
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Natural-language question or search keywords"},
                "top_sources": {"type": "integer", "description": "Number of citations to return (1-12)", "default": 5},
                "region": {"type": "string", "description": "Optional region filter (US, Euro, UK, Japan, China, Asia, Australia/NZ, LatAm, CEEMEA, EM, Global)"},
                "topic": {"type": "string", "description": "Optional topic filter (Inflation, Economics, Monetary Policy, Fiscal Policy, Rates, Relative Value, Money Markets, FX, Volatility, Positioning & Flows, Commodities, Credit, Equities, Cross-Asset, Geopolitics)"},
                "strategist_id": {"type": "string", "description": "Optional strategist lens (citi_kit, jpm_barry, ubs_detmeister, nomura_lu, bofa_qiao, or 'all')"},
                "half_life_days": {"type": "number", "description": "Recency decay half-life in days", "default": 90.0},
            },
            "required": ["query"],
        },
        handler=_tool_search_research_rag,
        category="research",
    ))

    reg.register(ToolDefinition(
        name="initiate_paper_trade",
        description="Initiate and track a paper trading position with governed trade ledger",
        parameters={
            "type": "object",
            "properties": {
                "pair": {"type": "string", "description": "Currency pair e.g. USDJPY"},
                "direction": {"type": "string", "description": "Direction LONG or SHORT", "default": "LONG"},
            },
            "required": ["pair"],
        },
        handler=_tool_initiate_paper_trade,
        category="trading",
    ))

    return reg


# Global singleton
_REGISTRY = _build_registry()


def get_registry() -> ToolRegistry:
    """Return the global tool registry."""
    return _REGISTRY

