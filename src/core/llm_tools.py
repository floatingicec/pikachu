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


def _parse_symbol_list(raw: Any) -> List[str]:
    """Parse comma-separated strings or sequences into deduplicated non-empty symbols."""
    items: List[str] = []
    if isinstance(raw, str):
        items = [part.strip() for part in raw.split(",")]
    elif isinstance(raw, (list, tuple, set)):
        items = [str(part).strip() for part in raw]
    elif raw is not None:
        items = [str(raw).strip()]
    return list(dict.fromkeys(sym for sym in items if sym))


def _status_and_source(res: Any) -> tuple[str, str]:
    raw_status = getattr(res, "status", "UNKNOWN")
    status_name = str(getattr(raw_status, "value", raw_status)).upper()
    source = str(getattr(res, "source", None) or "unknown")
    return status_name, source


def _format_web_research_block(web_data: Dict[str, Any], source_tag: str, query: str) -> str:
    """Format a Perplexity web-intelligence payload with numbered clickable citations."""
    model_name = str(web_data.get("model") or "sonar-pro")
    answer = str(web_data.get("answer") or "").strip()
    citations = [str(u).strip() for u in (web_data.get("citations") or []) if str(u).strip()]
    cached_tag = " | cached" if web_data.get("cached") else ""
    lines = [
        f"### [Live Web / Perplexity ({model_name})]{cached_tag}",
        f"- **Query:** {query} | **Source:** `{source_tag}`",
        "",
        answer or "(empty response)",
    ]
    if citations:
        lines.append("")
        lines.append("**Citations:**")
        for idx, url in enumerate(citations, start=1):
            lines.append(f"[{idx}] {url}")
    return "\n".join(lines)


def _tool_load_series(args: Dict) -> str:
    ticker = str(args.get("ticker", "")).strip()
    days = max(1, int(args.get("days", 90)))
    if not ticker:
        return "Error: ticker is required"
    try:
        from src.data.access.frame_utils import pivoted_to_long

        end = date.today()
        start = end - timedelta(days=days)
        res = unified_dao.market.ensure_history(
            symbols=(ticker,),
            start=start,
            end=end,
            fields=("open_price", "high_price", "low_price", "close_price", "volume"),
            allow_ingest=True,
        )
        status_name, source = _status_and_source(res)
        if status_name == "UNAVAILABLE" or res.data is None or res.data.empty:
            return f"DataStatus.UNAVAILABLE: No series data found for {ticker} (last {days}d)."
        df = pivoted_to_long(res.data)
        tail_str = df.tail(10).to_string()
        return f"**{ticker} (last {days}d, {len(df)} rows | status=`{status_name}` | source=`{source}`):**\n`\n{tail_str}\n`"
    except Exception as exc:
        return f"DataStatus.UNAVAILABLE: Error loading {ticker}: {exc}"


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
    pair = str(args.get("pair", "CNH Curncy")).strip()
    days = max(1, int(args.get("days", 5)))
    try:
        from src.data.access.frame_utils import pivoted_to_long

        end = date.today()
        start = end - timedelta(days=days)
        res = unified_dao.market.ensure_history(
            symbols=(pair,),
            start=start,
            end=end,
            fields=("close_price",),
            allow_ingest=True,
        )
        status_name, source = _status_and_source(res)
        if status_name == "UNAVAILABLE" or res.data is None or res.data.empty:
            return f"DataStatus.UNAVAILABLE: No FX price data found for {pair}."
        df = pivoted_to_long(res.data, value_col="close_price")
        if df.empty or "close_price" not in df.columns:
            return f"DataStatus.UNAVAILABLE: No FX price data found for {pair}."
        df = df.dropna(subset=["close_price"]).sort_values("trade_date")
        if df.empty:
            return f"DataStatus.UNAVAILABLE: No FX price data found for {pair}."
        val = float(df.iloc[-1]["close_price"])
        tail_str = df.tail(5).to_string()
        return f"**{pair}** last {days}d — latest close: {val:.4f} (status=`{status_name}` | source=`{source}`)\n`\n{tail_str}\n`"
    except Exception as exc:
        return f"DataStatus.UNAVAILABLE: Error fetching {pair}: {exc}"


def _tool_get_latest_quotes(args: Dict) -> str:
    """Fetch latest closing quotes via UnifiedDAO (canonical-first + auto-ingest on miss)."""
    symbols = _parse_symbol_list(args.get("symbols"))
    if not symbols:
        return "Error: `symbols` is required (e.g. 'USDJPY Curncy, EURUSD Curncy')."
    lookback_days = max(1, int(args.get("lookback_days", 30)))
    try:
        res = unified_dao.market.latest_quotes(
            symbols,
            lookback_days=lookback_days,
            allow_ingest=True,
        )
        status_name, source = _status_and_source(res)
        quotes = res.data if isinstance(res.data, dict) else {}
        if status_name == "UNAVAILABLE" or not quotes:
            return f"DataStatus.UNAVAILABLE: No quotes available for {', '.join(symbols)}."
        as_of_s = str(getattr(res, "as_of", "") or "")[:10] or "N/A"
        lines = [
            f"### Latest Quotes (status=`{status_name}` | source=`{source}` | as_of=`{as_of_s}`)",
            "",
            "| Symbol | Latest Close |",
            "| :--- | :--- |",
        ]
        for sym, val in quotes.items():
            lines.append(f"| `{sym}` | `{float(val):.4f}` |")
        missing = list(getattr(res, "missing", ()) or ())
        if missing:
            lines.append(f"\n*Missing:* {', '.join(missing)}")
        return "\n".join(lines)
    except Exception as exc:
        return f"DataStatus.UNAVAILABLE: Latest quotes lookup failed: {exc}"


def _tool_get_reference_data(args: Dict) -> str:
    """Fetch governed reference snapshot, bulk table, or field history via UnifiedDAO."""
    symbols = _parse_symbol_list(args.get("symbols"))
    fields = _parse_symbol_list(args.get("fields"))
    mode = str(args.get("mode", "snapshot")).strip().lower()
    if not symbols or not fields:
        return "Error: both `symbols` and `fields` are required."
    try:
        if mode == "bulk":
            res = unified_dao.reference.bulk(symbols, fields[0], allow_ingest=True)
        elif mode == "history":
            days = max(1, int(args.get("days", 90)))
            end_d = date.today()
            start_d = end_d - timedelta(days=days)
            res = unified_dao.reference.fields_history(
                symbols, fields, start=start_d, end=end_d, allow_ingest=True
            )
        else:
            res = unified_dao.reference.snapshot(symbols, fields, allow_ingest=True)
        status_name, source = _status_and_source(res)
        df = getattr(res, "data", None)
        if status_name == "UNAVAILABLE" or df is None or getattr(df, "empty", True):
            warns = "; ".join(getattr(w, "message", str(w)) for w in (getattr(res, "warnings", ()) or ()))
            suffix = f" ({warns})" if warns else ""
            return f"DataStatus.UNAVAILABLE: Reference {mode} unavailable for {symbols}{suffix}."
        missing = list(getattr(res, "missing", ()) or ())
        miss_note = f" | missing={missing}" if missing else ""
        return (
            f"### Reference Data ({mode} | status=`{status_name}` | source=`{source}`{miss_note})\n"
            f"```\n{df.tail(20).to_string()}\n```"
        )
    except Exception as exc:
        return f"DataStatus.UNAVAILABLE: Reference {mode} query failed: {exc}"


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
    """Fetch macro/economic datasets strictly via UnifiedDAO (auto-fetches on DB miss)."""
    source = str(args.get("source", "fred")).strip().lower()
    series_id = str(args.get("series_id", "")).strip()
    if source == "fred" and not series_id:
        return "Error: `series_id` is required for FRED (e.g. 'GDP', 'UNRATE', 'CPIAUCSL')."
    try:
        if source == "fred":
            res = unified_dao.free.fred_history(
                series_id=series_id.upper(),
                start_date=date.today() - timedelta(days=365 * 3),
                limit=50,
            )
            label = f"FRED {series_id.upper()}"
        elif source == "us_treasury":
            res = unified_dao.free.us_treasury_history(
                tenor=series_id.upper() or None,
                limit=50,
            )
            label = f"US Treasury {series_id.upper() or 'Curve'}"
        elif source == "cftc_cot":
            res = unified_dao.free.cftc_cot_history(
                contract_code=series_id or None,
                limit=50,
            )
            label = f"CFTC COT {series_id or 'Latest'}"
        elif source == "sec_edgar":
            if not series_id:
                return "Error: `series_id` (ticker) is required for sec_edgar."
            res = unified_dao.free.sec_filings(ticker=series_id.upper(), limit=20)
            label = f"SEC Filings {series_id.upper()}"
        else:
            return f"Unsupported source '{source}'. Supported: fred, us_treasury, cftc_cot, sec_edgar."

        status_name, prov_source = _status_and_source(res)
        df = getattr(res, "data", None)
        if status_name == "UNAVAILABLE" or df is None or getattr(df, "empty", True):
            return f"DataStatus.UNAVAILABLE: {label} returned no observations from UnifiedDAO."
        return (
            f"### {label} (status=`{status_name}` | source=`{prov_source}` | rows={len(df)})\n"
            f"```\n{df.tail(10).to_string(index=False)}\n```"
        )
    except Exception as exc:
        return f"DataStatus.UNAVAILABLE: Economics fetch error ({source}): {exc}"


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
    scenario_name = str(args.get("scenario_name", "") or "").strip()
    try:
        from src.risk.scenario_engine import PREDEFINED_SCENARIOS

        if not PREDEFINED_SCENARIOS:
            return "DataStatus.UNAVAILABLE: No predefined macro scenarios configured."
        if not scenario_name or scenario_name.lower() in {"all", "list", "*"}:
            lines = ["**Predefined Macro Scenarios:**"]
            for scen in PREDEFINED_SCENARIOS:
                lines.append(f"- **{scen.name}** (prob={scen.probability:.0%})")
            return "\n".join(lines)
        match = next(
            (s for s in PREDEFINED_SCENARIOS if scenario_name.lower() in s.name.lower()),
            None,
        )
        if match is not None:
            lines = [
                f"**{match.name}**",
                f"- **Probability**: {match.probability:.2f} ({match.probability:.0%})",
                "- **Shocks**:",
            ]
            for factor, val in match.shocks.items():
                lines.append(f"  - `{factor}`: {val:+g}")
            return "\n".join(lines)
        names = [s.name for s in PREDEFINED_SCENARIOS]
        return f"Scenario '{scenario_name}' not found. Available: {', '.join(names)}"
    except Exception as e:
        return f"DataStatus.UNAVAILABLE: Scenario error — {e}"


def _tool_discover_capabilities(args: Dict[str, Any]) -> str:
    from src.core.capabilities import discover_capabilities

    return discover_capabilities(
        query=str(args.get("query", "") or ""),
        domain=args.get("domain"),
        limit=int(args.get("limit", 12)),
        read_only_only=True,
    )


def _tool_invoke_capability(args: Dict[str, Any]) -> str:
    from src.core.capabilities import invoke_capability

    cid = str(args.get("capability_id", "") or "").strip()
    if not cid:
        return "DataStatus.UNAVAILABLE: capability_id is required. Call discover_capabilities first."
    return invoke_capability(
        capability_id=cid,
        params=args.get("params"),
        read_only_only=True,
    )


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

    allow_web_fallback = bool(args.get("allow_web_fallback", True))

    try:
        res = unified_dao.research.search(
            query,
            top_sources=top_sources,
            region=region,
            topic=topic,
            strategist_id=strategist_id,
            half_life_days=half_life_days,
            synthesize_with_llm=False,
            allow_web_fallback=allow_web_fallback,
        )
    except TypeError:
        # Backward compatibility if a test stub lacks newer kwargs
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

    status_name, prov_source = _status_and_source(res)
    resp = getattr(res, "data", None)
    if status_name == "UNAVAILABLE" or resp is None:
        warn_msgs = [getattr(w, "message", str(w)) for w in (getattr(res, "warnings", ()) or ())]
        detail = "; ".join(warn_msgs) if warn_msgs else "RAG store unavailable."
        return f"DataStatus.UNAVAILABLE: {detail}"

    citations = list(getattr(resp, "citations", None) or [])
    if not citations:
        web_fb = getattr(resp, "web_fallback", None)
        if isinstance(web_fb, dict) and web_fb.get("answer"):
            header = (
                "No local Research RAG excerpts matched; used DAO live web fallback.\n\n"
                + _format_web_research_block(web_fb, prov_source, query)
            )
            return header
        return (
            f"DataStatus.UNAVAILABLE: No matching institutional research excerpts found in Research RAG "
            f"for query: '{query}'."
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


_PERPLEXITY_DEPTH_MAP: Dict[str, str] = {
    "fast": "sonar",
    "pro": "sonar-pro",
    "reasoning": "sonar-reasoning-pro",
}


def _tool_get_macro_themes(args: Dict[str, Any]) -> str:
    """Return rolling sell-side macro themes and emerging topical clusters via UnifiedDAO."""
    window_days = max(1, int(args.get("window_days", 10)))
    limit = max(1, min(50, int(args.get("limit", 10))))
    sections: List[str] = []
    try:
        themes_res = unified_dao.research.macro_themes(window_days=window_days, limit=limit)
        t_status, t_src = _status_and_source(themes_res)
        t_df = getattr(themes_res, "data", None)
        if t_status != "UNAVAILABLE" and t_df is not None and not getattr(t_df, "empty", True):
            sections.append(
                f"### Rolling Macro Themes ({window_days}d | status=`{t_status}` | source=`{t_src}`)\n"
                f"```\n{t_df.head(limit).to_string(index=False)}\n```"
            )
    except Exception as exc:
        logger.debug("macro_themes unavailable: %s", exc)

    try:
        digest_res = unified_dao.research.topical_digest(timeframe="1w")
        d_status, d_src = _status_and_source(digest_res)
        clusters = getattr(digest_res, "data", None)
        if d_status != "UNAVAILABLE" and isinstance(clusters, list) and clusters:
            lines = [f"### Topical Digest (1w | status=`{d_status}` | source=`{d_src}`)"]
            for c in clusters[:limit]:
                dealers = ", ".join(c.get("primary_dealers") or []) or "N/A"
                lines.append(f"- **{c.get('topic_label', 'Topic')}** — {c.get('document_count', 0)} docs (dealers: {dealers})")
            sections.append("\n".join(lines))
    except Exception as exc:
        logger.debug("topical_digest unavailable: %s", exc)

    if not sections:
        return f"DataStatus.UNAVAILABLE: No macro themes or topical clusters available for the last {window_days}d."
    return "\n\n".join(sections)


def _tool_web_research_perplexity(args: Dict[str, Any]) -> str:
    """Run live public web macro/news research via UnifiedDAO Perplexity Sonar provider."""
    query = str(args.get("query", "")).strip()
    if not query:
        return "Error: `query` is required."
    depth = str(args.get("depth", "pro")).strip().lower()
    model = _PERPLEXITY_DEPTH_MAP.get(depth, "sonar-pro")
    recency = str(args.get("recency", "week")).strip().lower() or "week"
    try:
        res = unified_dao.research.web_search(query, model=model, recency=recency, allow_live=True)
    except Exception as exc:
        return f"DataStatus.UNAVAILABLE: Perplexity web research failed: {exc}"
    status_name, prov_source = _status_and_source(res)
    if status_name == "UNAVAILABLE" or not isinstance(res.data, dict):
        warns = "; ".join(getattr(w, "message", str(w)) for w in (getattr(res, "warnings", ()) or ()))
        hint = warns or "Set PERPLEXITY_API_KEY in .env to enable live web research."
        return f"DataStatus.UNAVAILABLE: {hint}"
    return _format_web_research_block(res.data, prov_source, query)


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
        description="Load OHLCV price series through UnifiedDAO (canonical DB first, auto-ingests from governed providers on miss/stale)",
        parameters={
            "type": "object",
            "properties": {
                "ticker": {"type": "string", "description": "Ticker or alias e.g. 'USDJPY Curncy', 'CNH Curncy', 'USGG10YR Index'"},
                "days":   {"type": "integer", "description": "Number of calendar days to look back", "default": 90},
            },
            "required": ["ticker"],
        },
        handler=_tool_load_series,
        category="data",
    ))

    reg.register(ToolDefinition(
        name="get_latest_quotes",
        description="Get latest closing quotes for one or more symbols through UnifiedDAO (auto-ingests missing/stale symbols)",
        parameters={
            "type": "object",
            "properties": {
                "symbols": {"type": "string", "description": "Comma-separated symbols e.g. 'USDJPY Curncy, EURUSD Curncy, SPX Index'"},
                "lookback_days": {"type": "integer", "description": "Lookback window in calendar days", "default": 30},
            },
            "required": ["symbols"],
        },
        handler=_tool_get_latest_quotes,
        category="data",
    ))

    reg.register(ToolDefinition(
        name="get_reference_data",
        description="Fetch reference snapshots, bulk tables, or multi-field history strictly through UnifiedDAO (cached & quota-governed, auto-fetches on miss)",
        parameters={
            "type": "object",
            "properties": {
                "symbols": {"type": "string", "description": "Comma-separated tickers e.g. 'USDJPY Curncy, SPX Index'"},
                "fields": {"type": "string", "description": "Comma-separated field names e.g. 'PX_LAST, NAME' or 'DVD_HIST_ALL'"},
                "mode": {"type": "string", "description": "'snapshot' (default), 'bulk', or 'history'", "default": "snapshot"},
                "days": {"type": "integer", "description": "Lookback days when mode='history'", "default": 90},
            },
            "required": ["symbols", "fields"],
        },
        handler=_tool_get_reference_data,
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
        description="Get recent FX rate history for a currency pair through UnifiedDAO (canonical DB first, auto-ingests on miss/stale)",
        parameters={
            "type": "object",
            "properties": {
                "pair": {"type": "string", "description": "FX pair or ticker e.g. 'USDJPY', 'CNH Curncy', 'JPY Curncy'"},
                "days": {"type": "integer", "description": "Days of history", "default": 5},
            },
            "required": ["pair"],
        },
        handler=_tool_get_fx_rate,
        category="data",
    ))

    reg.register(ToolDefinition(
        name="fetch_economics",
        description="Fetch macroeconomic & public datasets strictly via UnifiedDAO (auto-fetches on miss): fred, us_treasury, cftc_cot, sec_edgar",
        parameters={
            "type": "object",
            "properties": {
                "source":    {"type": "string", "description": "DAO free dataset: fred, us_treasury, cftc_cot, or sec_edgar", "default": "fred"},
                "series_id": {"type": "string", "description": "Series/tenor/contract/ticker ID e.g. 'GDP', 'UNRATE', 'CPIAUCSL', '10Y', 'AAPL'"},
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
            "Search the institutional Research RAG vault via UnifiedDAO (dealer PDFs, Bloomberg commentary, "
            "and strategist notes) with recency decay. Automatically falls back to live Perplexity web "
            "research when allow_web_fallback=True and local vault has no matches."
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
                "allow_web_fallback": {"type": "boolean", "description": "Fall back to live Perplexity web search if local RAG has no hits", "default": True},
            },
            "required": ["query"],
        },
        handler=_tool_search_research_rag,
        category="research",
    ))

    reg.register(ToolDefinition(
        name="get_macro_themes",
        description="Get rolling sell-side macro themes and emerging 1-week topical clusters via UnifiedDAO",
        parameters={
            "type": "object",
            "properties": {
                "window_days": {"type": "integer", "description": "Rolling window in calendar days", "default": 10},
                "limit": {"type": "integer", "description": "Maximum themes/clusters to return", "default": 10},
            },
            "required": [],
        },
        handler=_tool_get_macro_themes,
        category="research",
    ))

    reg.register(ToolDefinition(
        name="web_research_perplexity",
        description="Run live public web macro/market/news research with citations via UnifiedDAO Perplexity Sonar. Never pass confidential portfolio holdings.",
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Sanitized public macro/market/news question"},
                "depth": {"type": "string", "description": "'fast' (sonar), 'pro' (sonar-pro), or 'reasoning' (sonar-reasoning-pro)", "default": "pro"},
                "recency": {"type": "string", "description": "Freshness window: hour, day, week, month, or year", "default": "week"},
            },
            "required": ["query"],
        },
        handler=_tool_web_research_perplexity,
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

    reg.register(ToolDefinition(
        name="discover_capabilities",
        description=(
            "Search and discover specialized Pikachu quant/pricing/risk/macro/portfolio/signal/backtest/agent "
            "capabilities across 9 domains (fx, vol, rates, macro, risk, portfolio, backtest, signals, agents). "
            "Use this before invoke_capability when no direct top-level tool matches the request."
        ),
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Keywords describing the engine or analysis (e.g. 'dnt barrier', 'taylor rule', 'xva', 'swap')"},
                "domain": {"type": "string", "description": "Optional domain filter: fx, vol, rates, macro, risk, portfolio, backtest, signals, agents"},
                "limit": {"type": "integer", "description": "Max capabilities to return", "default": 12},
            },
            "required": [],
        },
        handler=_tool_discover_capabilities,
        category="orchestration",
    ))

    reg.register(ToolDefinition(
        name="invoke_capability",
        description=(
            "Validate parameters and invoke any read-only specialized capability discovered via discover_capabilities "
            "(strictly DAO-first, zero-mock)."
        ),
        parameters={
            "type": "object",
            "properties": {
                "capability_id": {"type": "string", "description": "Exact capability_id returned by discover_capabilities (e.g. 'rates.price_swap')"},
                "params": {"type": "object", "description": "JSON object of capability parameters matching the discovered schema"},
            },
            "required": ["capability_id"],
        },
        handler=_tool_invoke_capability,
        category="orchestration",
    ))

    return reg


# Global singleton
_REGISTRY = _build_registry()


def get_registry() -> ToolRegistry:
    """Return the global tool registry."""
    return _REGISTRY

