# -*- coding: utf-8 -*-
"""
copilot_ui_tools.py — UI Mutation & Interactive Plotting Tools for Pikachu AI Copilot

Defines LangChain-compatible @tool functions with strict Pydantic v2 schemas.
Tools emit structured UI action payloads consumed by the Dash Action Bus (`dcc.Store`).
"""

from __future__ import annotations

import json
import time
from datetime import date, timedelta
from typing import Any, Dict, List, Literal, Optional, Union

import pandas as pd
import plotly.graph_objects as go
from langchain_core.tools import tool
from pydantic import BaseModel, Field

from src.core.copilot_commands import (
    CopilotPageCommand,
    DESK_COMMAND_SPECS,
    build_desk_page_command,
    build_matrix_cache_key,
    build_synced_valid_routes,
    match_matrix_row_index,
    normalize_backtest_horizon,
    normalize_bloomberg_symbol,
    normalize_fx_pair_code,
)

# Curated dashboard route labels merged dynamically with router.TAB_MAP
_BASE_ROUTE_LABELS: Dict[str, str] = {
    "/": "Home",
    "/database": "Database Viewer",
    "/curve-hub": "Curve Hub",
    "/curve-monitor": "Curve Cache Monitor",
    "/variable-workshop": "Variable & Universe Workshop",
    "/data-ingestion": "Data Ingestion Pipeline",
    "/equity": "Equities Monitor",
    "/korea-flows": "Korea Market Flows",
    "/rates": "Rates Analytics",
    "/rates-rv": "RiskV Pre-Trade Analytics",
    "/singapore-rates": "Singapore Rates & SORA",
    "/fxvol": "FX Volatility",
    "/vol-lab": "Volatility Lab",
    "/cfets": "CFETS Model",
    "/bfix": "BFIX Prediction",
    "/macro-monitor": "Macro Monitor Board",
    "/macro-surprise": "Macro Surprise",
    "/nfp-nowcast": "US NFP Nowcast",
    "/cb-policy": "CB Policy Tracker",
    "/macro-scoring": "9-Angle Macro Scoring",
    "/macro-alert": "Macro Alerts",
    "/data-analysis": "Data Analysis",
    "/modelling": "Financial Modelling",
    "/cross-asset": "Cross-Asset Correlation",
    "/event-study": "Event Study Analyzer",
    "/bond-issuance": "Bond Issuance Monitor",
    "/seasonality": "Seasonality Scanner",
    "/vision-quant": "Vision Quant Scorer",
    "/trade-scanner": "FX Trade Scanner",
    "/signal-radar": "Signal Radar",
    "/pretrade": "Event Playbook",
    "/funnel": "Trade Idea Funnel",
    "/trade-expression": "Trade Expression Optimizer",
    "/quantlib": "QuantLib Pricer",
    "/scenario": "Scenario Planner",
    "/monte-carlo": "Monte Carlo",
    "/backtest": "Strategy Backtester",
    "/commodity": "Commodity Monitor",
    "/tagents": "T-Agents (Quant Mind)",
    "/ai-command": "AI Command Center",
    "/llm-profiles": "LLM Profile Manager",
    "/llm": "LLM Macro Assistant",
    "/research-rag": "Research Portal RAG",
    "/ai-reference": "Reference Library",
    "/quantamental": "Quantamental Engine",
    "/kronos": "Kronos AI Forecast",
    "/obsidian": "Obsidian News Vault",
    "/fx-carry": "FX Carry Model",
    "/demark": "DeMark",
    "/pdf-parser": "PDF Parser",
    "/portfolio": "Portfolio Manager",
    "/cta": "CTA Strategy Analysis",
    "/xva": "XVA Pricer & Sensitivities",
    "/logs": "System Audit Logs",
}

VALID_ROUTES: Dict[str, str] = build_synced_valid_routes(_BASE_ROUTE_LABELS)


# ---------------------------------------------------------------------------
# Pydantic v2 Models for UI Actions and Tool Inputs
# ---------------------------------------------------------------------------

class UIAction(BaseModel):
    """Structured UI Mutation Event dispatched to the Dash Action Bus."""
    action_type: str = Field(
        ...,
        description="Type of UI action: 'navigate', 'filter', 'chart', 'alert', 'page_command', or 'custom'",
    )
    payload: Dict[str, Any] = Field(
        default_factory=dict,
        description="Payload parameters consumed by Dash callbacks",
    )
    description: str = Field(
        default="",
        description="Human-readable description of the UI mutation",
    )
    timestamp: float = Field(
        default_factory=time.time,
        description="Timestamp when the action was generated",
    )


class NavigateToTabInput(BaseModel):
    route: str = Field(
        ...,
        description=(
            "The target route to navigate to. Supported routes include: "
            "'/rates-rv', '/portfolio', '/backtest', '/curve-hub', '/demark', "
            "'/macro-monitor', '/signal-radar', '/quantlib', '/scenario', "
            "'/fx-carry', '/fxvol', '/equity', '/cfets', '/llm-profiles', etc."
        ),
    )


class ApplyDashboardFilterInput(BaseModel):
    component_id: str = Field(
        ...,
        description="ID of the target Dash component to update (e.g. 'master-ticker', 'theme-selector', 'backtest-pair-select')",
    )
    value: Any = Field(
        ...,
        description="The new value to apply to the target component property",
    )
    component_prop: str = Field(
        default="value",
        description="Component property to update (defaults to 'value')",
    )


class PlotQuickChartInput(BaseModel):
    symbol: str = Field(
        ...,
        description="Ticker or pair symbol to plot, e.g. 'USDJPY', 'EURUSD', 'SPX', 'CNH Curncy', 'USGG10YR Index'",
    )
    chart_type: Literal["line", "bar", "candlestick", "area"] = Field(
        default="line",
        description="Plotly chart style: 'line', 'bar', 'candlestick', or 'area'",
    )
    days: int = Field(
        default=90,
        description="Historical lookback window in calendar days (default: 90)",
    )


class TriggerAlertModalInput(BaseModel):
    title: str = Field(
        ...,
        description="Title of the alert toast or modal dialog",
    )
    message: str = Field(
        ...,
        description="Main message body or alert text",
    )
    level: Literal["info", "success", "warning", "danger", "error"] = Field(
        default="info",
        description="Severity level of the notification",
    )


class ConfigureBacktestPageInput(BaseModel):
    """Parameters to navigate to /backtest, populate UI controls, and optionally auto-run."""

    subtab: Literal["matrix", "single"] = Field(
        default="matrix",
        description="Target /backtest sub-tab: 'matrix' (Cross-Asset 1W-3M incl. FX carry) or 'single' (Single Strategy).",
    )
    start_date: Optional[str] = Field(default=None, description="Start date YYYY-MM-DD (e.g. '2022-01-01').")
    end_date: Optional[str] = Field(default=None, description="End date YYYY-MM-DD (e.g. '2026-09-28').")
    auto_run: bool = Field(default=True, description="Whether to immediately execute the backtest on the page.")
    # Matrix (bt-tab-matrix) parameters
    asset_classes: Optional[List[str]] = Field(default=None, description="Subset of ['FX Spot', 'FX Options', 'Rates'].")
    fx_pairs: Optional[List[str]] = Field(default=None, description="FX pairs e.g. ['USDJPY'] or ['USD/JPY', 'EURUSD'].")
    rates_curves: Optional[List[str]] = Field(default=None, description="Rates curves e.g. ['USD_SOFR'].")
    windows: Optional[List[str]] = Field(default=None, description="Holding horizons e.g. ['3M'] ('1W','2W','1M','3M').")
    strategy_focus: Optional[str] = Field(
        default=None,
        description="Matrix row to highlight e.g. 'Long Spot+Carry', 'Short Spot+Carry', 'Carry Direction', 'TSMOM'.",
    )
    entry_mode: Optional[Literal["unconditional", "signal"]] = Field(default=None, description="Entry gating mode.")
    signal_name: Optional[Literal["tsmom", "carry", "zscore", "skew_25d", "fly_25d", "fly_z"]] = Field(
        default=None, description="Signal filter for Matrix runs (use 'carry' for carry gating).",
    )
    sampling_mode: Optional[Literal["non_overlapping", "overlapping"]] = Field(default=None, description="Cohort sampling.")
    strike_mode: Optional[Literal["fixed", "floating"]] = Field(default=None, description="Option strike mode.")
    floating_roll_days: Optional[int] = Field(default=None, description="Floating roll cadence in days (1,5,10,21).")
    moneyness_mode: Optional[Literal["delta", "pct_otm"]] = Field(default=None, description="Option moneyness axis.")
    hedge_mode: Optional[Literal["both", "unhedged", "delta_hedged"]] = Field(default=None, description="Option hedge mode.")
    fly_weight_mode: Optional[Literal["duration_neutral", "equal_50_50"]] = Field(default=None, description="Rates fly weights.")
    spot_tc_bps: Optional[float] = Field(default=None, description="G10 FX spot one-way transaction cost in bps.")
    em_spot_tc_bps: Optional[float] = Field(default=None, description="EM FX spot one-way transaction cost in bps.")
    target_vol: Optional[float] = Field(default=None, description="Annualized target volatility decimal e.g. 0.10.")
    # Single Strategy (bt-tab-single) parameters
    symbol: Optional[str] = Field(default=None, description="Single-strategy ticker e.g. 'USDJPY' or 'USDJPY Curncy'.")
    strategy: Optional[str] = Field(
        default=None,
        description="Single strategy key: momentum, vol_risk, mean_reversion, breakout, sma_crossover, rsi_oscillator, cross_fx_vecm, global_rates_pca, krw_flow.",
    )
    mode: Optional[Literal["vectorized", "event"]] = Field(default=None, description="Engine execution mode.")
    initial_capital: Optional[float] = Field(default=None, description="Starting capital in USD.")
    commission_bps: Optional[float] = Field(default=None, description="Transaction commission in bps.")
    roll_mode: Optional[Literal["none", "canonical_annualized_bps", "manual_annualized_bps", "manual_daily_bps"]] = Field(
        default=None, description="Roll treatment on single-strategy backtest.",
    )
    roll_value_bps: Optional[float] = Field(default=None, description="Manual roll bps when roll_mode is manual_*.")
    strategy_params: Optional[Dict[str, Any]] = Field(default=None, description="Optional strategy-specific param overrides.")


class PlotBacktestAttributionInput(BaseModel):
    strategy: str = Field(
        default="carry",
        description="Strategy identifier (e.g. 'carry', 'long_spot_carry', 'carry_direction', 'momentum', 'mean_reversion', 'breakout', 'rsi')",
    )
    symbol: str = Field(
        default="USDJPY",
        description="Ticker or pair symbol (e.g. 'USDJPY', 'USDKRW', 'EURUSD', 'SPX', 'US10Y')",
    )
    days: int = Field(
        default=365,
        description="Lookback window in calendar days (default: 365)",
    )
    horizon: str = Field(
        default="3M",
        description="Holding horizon for FX carry matrix attribution ('1W', '2W', '1M', '3M')",
    )


class PlotBacktestEquityInput(BaseModel):
    strategy: str = Field(
        default="carry",
        description="Strategy identifier (e.g. 'carry', 'long_spot_carry', 'carry_direction', 'momentum', 'mean_reversion', 'breakout', 'rsi')",
    )
    symbol: str = Field(
        default="USDJPY",
        description="Ticker or pair symbol (e.g. 'USDJPY', 'USDKRW', 'EURUSD', 'SPX', 'US10Y')",
    )
    days: int = Field(
        default=365,
        description="Lookback window in calendar days (default: 365)",
    )
    horizon: str = Field(
        default="3M",
        description="Holding horizon for FX carry matrix curve ('1W', '2W', '1M', '3M')",
    )


# ---------------------------------------------------------------------------
# Helper function to serialize UI action responses
# ---------------------------------------------------------------------------

def _format_action_result(action: UIAction, message: str) -> str:
    """Format action and response text into JSON string for tool execution return."""
    return json.dumps({
        "__ui_action__": action.model_dump(),
        "message": message,
    })


def _format_actions_result(actions: List[UIAction], message: str) -> str:
    """Format multiple UI actions into JSON string for tool execution return."""
    return json.dumps({
        "__ui_actions__": [a.model_dump() for a in actions],
        "message": message,
    })


def _unavailable_alert(title: str, message: str, desc: str) -> str:
    """Emit a zero-mock DataStatus.UNAVAILABLE alert action."""
    action = UIAction(
        action_type="alert",
        payload={"title": title, "message": message, "level": "warning"},
        description=desc,
    )
    return _format_action_result(action, f"⚠️ DataStatus.UNAVAILABLE — {message}")


# ---------------------------------------------------------------------------
# UI Mutation Tools
# ---------------------------------------------------------------------------

@tool("navigate_to_tab", args_schema=NavigateToTabInput)
def navigate_to_tab(route: str) -> str:
    """Emits a route change event to navigate the Dash frontend to a specific tab or dashboard view."""
    clean_route = route.strip()
    if not clean_route.startswith("/"):
        clean_route = "/" + clean_route

    # Fuzzy match or fallback
    matched_route = clean_route
    if matched_route not in VALID_ROUTES:
        # Check case-insensitive match
        for r in VALID_ROUTES:
            if r.lower() == clean_route.lower() or r.strip("/").lower() == clean_route.strip("/").lower():
                matched_route = r
                break

    view_name = VALID_ROUTES.get(matched_route, matched_route)
    action = UIAction(
        action_type="navigate",
        payload={"route": matched_route, "title": view_name},
        description=f"Navigated to {view_name} ({matched_route})",
    )
    msg = f"Navigating to **{view_name}** (`{matched_route}`)."
    return _format_action_result(action, msg)


@tool("apply_dashboard_filter", args_schema=ApplyDashboardFilterInput)
def apply_dashboard_filter(component_id: str, value: Any, component_prop: str = "value") -> str:
    """Sets dropdowns, date pickers, search fields, or inputs dynamically on the active Dash page."""
    action = UIAction(
        action_type="filter",
        payload={
            "component_id": component_id.strip(),
            "component_prop": component_prop.strip(),
            "value": value,
        },
        description=f"Updated component `{component_id}.{component_prop}` to `{value}`",
    )
    msg = f"Applied filter update: `{component_id}.{component_prop}` = `{value}`."
    return _format_action_result(action, msg)


@tool("plot_quick_chart", args_schema=PlotQuickChartInput)
def plot_quick_chart(symbol: str, chart_type: str = "line", days: int = 90) -> str:
    """Queries time-series data from DAO and generates an interactive Plotly figure JSON for rendering inside the chat."""
    clean_sym = symbol.strip().upper()
    end_dt = date.today()
    start_dt = end_dt - timedelta(days=max(5, days))

    # Attempt query from DAO
    df = None
    try:
        from src.data import dao, unified_dao
        # Try history call
        candidate_symbols = [clean_sym]
        if " " not in clean_sym and len(clean_sym) == 6:
            candidate_symbols.append(f"{clean_sym} Curncy")

        for sym in candidate_symbols:
            try:
                hist = unified_dao.market.history(
                    symbols=(sym,),
                    start=start_dt,
                    end=end_dt,
                ).require_usable()
                if not hist.empty:
                    df = hist
                    clean_sym = sym
                    break
            except Exception:
                continue
    except Exception:
        df = None

    # Guard against unmapped / missing symbols: return typed alert rather than synthetic mock ticks
    if df is None or df.empty:
        action = UIAction(
            action_type="alert",
            payload={
                "color": "yellow",
                "message": f"Historical market observations for {clean_sym} are unavailable in storage across the requested {days}D window.",
            },
            description=f"Market history unavailable for {clean_sym}",
        )
        msg = f"⚠️ Canonical market observations for **{clean_sym}** are unavailable in storage."
        return _format_action_result(action, msg)

    # Build Plotly Figure
    fig = go.Figure()
    date_col = "trade_date" if "trade_date" in df.columns else df.columns[0]
    price_col = "close_price" if "close_price" in df.columns else ("close" if "close" in df.columns else (df.columns[1] if len(df.columns) > 1 else df.columns[0]))

    if chart_type == "bar":
        fig.add_trace(go.Bar(
            x=df[date_col],
            y=df[price_col],
            name=clean_sym,
            marker_color="#20c997",
        ))
    elif chart_type == "area":
        fig.add_trace(go.Scatter(
            x=df[date_col],
            y=df[price_col],
            name=clean_sym,
            fill="tozeroy",
            line=dict(color="#00bcd4", width=2),
        ))
    else:
        fig.add_trace(go.Scatter(
            x=df[date_col],
            y=df[price_col],
            mode="lines",
            name=clean_sym,
            line=dict(color="#fcc419", width=2),
        ))

    fig.update_layout(
        title=f"{clean_sym} — {chart_type.upper()} ({days}D History)",
        template="plotly_dark",
        paper_bgcolor="#1a1b1e",
        plot_bgcolor="#1a1b1e",
        margin=dict(l=30, r=20, t=40, b=30),
        height=320,
        font=dict(family="sans-serif", size=11, color="#C1C2C5"),
        xaxis=dict(gridcolor="#2C2E33", showgrid=True),
        yaxis=dict(gridcolor="#2C2E33", showgrid=True),
    )

    fig_dict = json.loads(fig.to_json())

    action = UIAction(
        action_type="chart",
        payload={
            "symbol": clean_sym,
            "chart_type": chart_type,
            "days": days,
            "figure": fig_dict,
        },
        description=f"Generated quick {chart_type} chart for {clean_sym}",
    )
    msg = f"Rendered interactive {chart_type} chart for **{clean_sym}** over the last {days} days."
    return _format_action_result(action, msg)


@tool("trigger_alert_modal", args_schema=TriggerAlertModalInput)
def trigger_alert_modal(title: str, message: str, level: str = "info") -> str:
    """Triggers an in-app notification toast or modal dialog across the Dash user interface."""
    action = UIAction(
        action_type="alert",
        payload={
            "title": title.strip(),
            "message": message.strip(),
            "level": level.lower().strip(),
        },
        description=f"Triggered {level.upper()} notification: {title}",
    )
    msg = f"**Alert ({level.upper()})**: {title} — {message}"
    return _format_action_result(action, msg)


_CARRY_STRATEGY_KEYS = {"carry", "fx_carry", "carry_direction", "long_spot_carry", "short_spot_carry"}


def _build_matrix_params(kwargs: Dict[str, Any]) -> Dict[str, Any]:
    params: Dict[str, Any] = {}
    if kwargs.get("fx_pairs"):
        params["fx_pairs"] = [normalize_fx_pair_code(p) for p in kwargs["fx_pairs"]]
    elif kwargs.get("symbol"):
        params["fx_pairs"] = [normalize_fx_pair_code(kwargs["symbol"])]
    if kwargs.get("windows"):
        params["windows"] = [normalize_backtest_horizon(w) for w in kwargs["windows"]]
    direct_keys = (
        "start_date", "end_date", "asset_classes", "rates_curves", "strategy_focus",
        "entry_mode", "signal_name", "sampling_mode", "strike_mode", "floating_roll_days",
        "moneyness_mode", "hedge_mode", "fly_weight_mode", "spot_tc_bps", "em_spot_tc_bps",
        "target_vol",
    )
    for key in direct_keys:
        if kwargs.get(key) is not None:
            params[key] = kwargs[key]
    return params


def _build_single_params(kwargs: Dict[str, Any]) -> Dict[str, Any]:
    params: Dict[str, Any] = {}
    if kwargs.get("symbol"):
        params["symbol"] = normalize_bloomberg_symbol(kwargs["symbol"])
    direct_keys = (
        "start_date", "end_date", "strategy", "mode", "initial_capital",
        "commission_bps", "roll_mode", "roll_value_bps", "strategy_params",
    )
    for key in direct_keys:
        if kwargs.get(key) is not None:
            params[key] = kwargs[key]
    return params


@tool("configure_backtest_page", args_schema=ConfigureBacktestPageInput)
def configure_backtest_page(**kwargs: Any) -> str:
    """Navigate to /backtest, switch to the Matrix or Single sub-tab, populate controls, and optionally auto-run."""
    subtab_key = str(kwargs.get("subtab", "matrix")).strip().lower()
    is_matrix = subtab_key == "matrix"
    auto_run = bool(kwargs.get("auto_run", True))
    params = _build_matrix_params(kwargs) if is_matrix else _build_single_params(kwargs)
    subtab_id = "bt-tab-matrix" if is_matrix else "bt-tab-single"
    action_name = "configure_matrix_backtest" if is_matrix else "configure_single_backtest"

    cmd = CopilotPageCommand(
        target_route="/backtest",
        subtab=subtab_id,
        action=action_name,
        params=params,
        auto_run=auto_run,
    )
    nav_action = UIAction(
        action_type="navigate",
        payload={"route": "/backtest", "title": VALID_ROUTES.get("/backtest", "Strategy Backtester")},
        description="Navigated to Strategy Backtester (/backtest)",
    )
    cmd_action = UIAction(
        action_type="page_command",
        payload=cmd.model_dump(),
        description=f"Dispatched {action_name} to /backtest ({subtab_id}, auto_run={auto_run})",
    )
    mode_label = "Cross-Asset Matrix (1W–3M)" if is_matrix else "Single Strategy Backtester"
    status_verb = "launching" if auto_run else "prefilling"
    summary_bits = ", ".join(f"{k}={v}" for k, v in params.items()) or "default parameters"
    msg = (
        f"Opening **[Strategy Backtester](/backtest)** → **{mode_label}** and {status_verb} with: "
        f"`{summary_bits}`."
    )
    return _format_actions_result([nav_action, cmd_action], msg)


def _fetch_carry_matrix_detail(symbol: str, strategy: str, days: int, horizon: str):
    """Run/load canonical FX Spot+Carry matrix slice and select matching (row, detail)."""
    from src.backtest.matrix import orchestrator as mtx_orch
    from src.backtest.matrix.types import MatrixConfig

    pair = normalize_fx_pair_code(symbol)
    win = normalize_backtest_horizon(horizon, default="3M")
    end_dt = date.today()
    start_dt = end_dt - timedelta(days=max(120, days))
    cfg = MatrixConfig(
        start_date=start_dt,
        end_date=end_dt,
        asset_classes=("FX Spot",),
        fx_pairs=(pair,),
        rates_curves=(),
        windows=(win,),
    )
    res = mtx_orch.run_strategy_matrix(cfg, use_cache=True, cache_key=build_matrix_cache_key(cfg))
    valid_rows = [r for r in res.rows if str(r.data_status).upper() != "UNAVAILABLE" and (r.n_trades or 0) > 0]
    if not valid_rows or res.data_status == "UNAVAILABLE":
        return pair, win, None, None, res.warnings
    idx = match_matrix_row_index([r.to_dict() for r in valid_rows], pair=pair, window=win, strategy_focus=strategy)
    chosen = valid_rows[idx]
    return pair, win, chosen, res.details.get(chosen.row_id), res.warnings


def _extract_ledger_attribution(ledger: pd.DataFrame) -> Optional[tuple[float, float, float, float]]:
    if ledger is None or ledger.empty:
        return None
    spot_col = "gross_pnl" if "gross_pnl" in ledger.columns else ("spot_pnl" if "spot_pnl" in ledger.columns else None)
    carry_col = "carry_theta_pnl" if "carry_theta_pnl" in ledger.columns else ("carry_pnl" if "carry_pnl" in ledger.columns else None)
    if spot_col is None or carry_col is None:
        return None
    spot_v = float(pd.to_numeric(ledger[spot_col], errors="coerce").fillna(0.0).sum())
    carry_v = float(pd.to_numeric(ledger[carry_col], errors="coerce").fillna(0.0).sum())
    tc_raw = float(pd.to_numeric(ledger["tc_cost"], errors="coerce").fillna(0.0).sum()) if "tc_cost" in ledger.columns else 0.0
    tc_v = -abs(tc_raw)
    net_col = "net_pnl" if "net_pnl" in ledger.columns else ("total_pnl" if "total_pnl" in ledger.columns else None)
    net_v = float(pd.to_numeric(ledger[net_col], errors="coerce").fillna(0.0).sum()) if net_col else (spot_v + carry_v + tc_v)
    return spot_v, carry_v, tc_v, net_v


def _build_waterfall_figure(title: str, labels: List[str], values: List[float], unit: str) -> go.Figure:
    fmt = (lambda v: f"{v:+.2f}%") if unit == "%" else (lambda v: f"${v:+,.0f}")
    total_val = sum(values)
    fig = go.Figure(go.Waterfall(
        name="PnL Attribution",
        orientation="v",
        measure=["relative"] * len(values) + ["total"],
        x=labels + ["Net Total PnL"],
        textposition="outside",
        text=[fmt(v) for v in values] + [fmt(total_val)],
        y=values + [None],
        connector={"line": {"color": "rgba(255, 255, 255, 0.3)"}},
        decreasing={"marker": {"color": "#fa5252"}},
        increasing={"marker": {"color": "#40c057"}},
        totals={"marker": {"color": "#228be6"}},
    ))
    fig.update_layout(
        title=title, template="plotly_dark", paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)", margin=dict(l=20, r=20, t=40, b=20),
        height=320, font=dict(size=11),
    )
    return fig


@tool("plot_backtest_attribution", args_schema=PlotBacktestAttributionInput)
def plot_backtest_attribution(
    strategy: str = "carry", symbol: str = "USDJPY", days: int = 365, horizon: str = "3M"
) -> str:
    """Generate a real PnL attribution waterfall chart inside the chat drawer (fails closed if data unavailable)."""
    strat_key = strategy.strip().lower()
    clean_sym = symbol.strip().upper()

    if strat_key in _CARRY_STRATEGY_KEYS:
        pair, win, row, detail, warnings = _fetch_carry_matrix_detail(clean_sym, strat_key, days, horizon)
        ledger_vals = _extract_ledger_attribution(detail.trade_ledger) if detail is not None else None
        if row is None or ledger_vals is None:
            hint = f" ({'; '.join(warnings[:2])})" if warnings else ""
            return _unavailable_alert(
                "Attribution Unavailable",
                f"Canonical FX carry matrix history for {pair} ({win}) is unavailable{hint}.",
                f"Attribution unavailable for {pair} {win}",
            )
        spot_v, carry_v, tc_v, _ = ledger_vals
        fig = _build_waterfall_figure(
            f"Realized PnL Attribution: {row.strategy} on {pair} ({win}, {days}d)",
            ["Spot Movement", "Carry Yield", "Transaction Costs"],
            [spot_v, carry_v, tc_v],
            unit="%",
        )
        action = UIAction(action_type="chart", payload={"symbol": pair, "figure": fig.to_dict()}, description=f"PnL attribution for {row.strategy} on {pair} ({win})")
        return _format_action_result(action, f"Generated realized PnL attribution waterfall for **{row.strategy}** on **{pair}** (`{win}`).")

    try:
        from src.backtest.data import BacktestData
        from src.backtest.engine import BacktestEngine
        from src.backtest.strategy import create_strategy
        from src.data import dao, unified_dao

        end_d = date.today()
        start_d = end_d - timedelta(days=max(30, days))
        canonical = unified_dao.reference.resolve_canonical(clean_sym) or normalize_bloomberg_symbol(clean_sym)
        bt_data = BacktestData(symbols=[canonical], data_access=dao)
        bt_data.load_from_dao([canonical], start_date=start_d, end_date=end_d, period="D")
        res = BacktestEngine(data=bt_data, strategy=create_strategy(strat_key), initial_capital=1_000_000.0).run(
            start_date=start_d, end_date=end_d, verbose=False
        )
        pv = getattr(res, "pnl_vector", None)
        if pv is None or pv.empty or "daily_spot_pnl" not in pv.columns:
            raise ValueError("Missing canonical pnl_vector columns")
        vals = [
            float(pv["daily_spot_pnl"].sum()),
            float(pv["daily_carry_pnl"].sum()) if "daily_carry_pnl" in pv.columns else 0.0,
            float(pv["daily_roll_pnl"].sum()) if "daily_roll_pnl" in pv.columns else 0.0,
            -abs(float(pv["daily_transaction_cost"].sum())) if "daily_transaction_cost" in pv.columns else 0.0,
        ]
    except Exception as exc:
        return _unavailable_alert(
            "Attribution Unavailable",
            f"Canonical backtest attribution for {strat_key.upper()} on {clean_sym} is unavailable ({exc}).",
            f"Attribution unavailable for {clean_sym}",
        )

    fig = _build_waterfall_figure(
        f"4-Way Realized PnL Attribution: {strat_key.upper()} on {clean_sym} ({days}d)",
        ["Spot Movement", "Carry Yield", "Curve Roll", "Transaction Costs"],
        vals,
        unit="$",
    )
    action = UIAction(action_type="chart", payload={"symbol": clean_sym, "figure": fig.to_dict()}, description=f"PnL attribution for {strat_key} on {clean_sym}")
    return _format_action_result(action, f"Generated 4-way realized PnL attribution waterfall for **{strat_key.upper()}** on **{clean_sym}**.")


def _build_equity_figure(title: str, dates: List[str], equity: List[float], drawdown: List[float]) -> go.Figure:
    min_dd = min(drawdown) if drawdown else -5.0
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=dates, y=equity, name="Cumulative Equity", line=dict(color="#228be6", width=2)))
    fig.add_trace(go.Scatter(x=dates, y=drawdown, name="Drawdown (%)", fill="tozeroy", line=dict(color="#fa5252", width=1), yaxis="y2"))
    fig.update_layout(
        title=title, template="plotly_dark", paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)", margin=dict(l=20, r=20, t=40, b=20), height=320,
        font=dict(size=11),
        yaxis=dict(title="Equity Index", side="left"),
        yaxis2=dict(title="Drawdown %", side="right", overlaying="y", range=[min(-2.0, min_dd * 1.15), 2.0]),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
    )
    return fig


@tool("plot_backtest_equity_curve", args_schema=PlotBacktestEquityInput)
def plot_backtest_equity_curve(
    strategy: str = "carry", symbol: str = "USDJPY", days: int = 365, horizon: str = "3M"
) -> str:
    """Generate a dual-axis Cumulative Equity & Drawdown curve from real engine output (fails closed if unavailable)."""
    clean_sym = symbol.strip().upper()
    strat_key = strategy.strip().lower()

    if strat_key in _CARRY_STRATEGY_KEYS:
        pair, win, row, detail, warnings = _fetch_carry_matrix_detail(clean_sym, strat_key, days, horizon)
        if row is None or detail is None or not detail.dates:
            hint = f" ({'; '.join(warnings[:2])})" if warnings else ""
            return _unavailable_alert(
                "Backtest Curve Unavailable",
                f"Canonical FX carry equity history for {pair} ({win}) is unavailable{hint}.",
                f"Carry curve unavailable for {pair} {win}",
            )
        eq_vals = [float(v) for v in (detail.vol_target_equity or detail.native_equity)]
        dd_vals = [float(v) for v in detail.drawdown_pct] if detail.drawdown_pct else [0.0] * len(eq_vals)
        fig = _build_equity_figure(f"Equity & Drawdown: {row.strategy} on {pair} ({win})", list(detail.dates), eq_vals, dd_vals)
        action = UIAction(action_type="chart", payload={"symbol": pair, "figure": fig.to_dict()}, description=f"Equity curve for {row.strategy} on {pair} ({win})")
        return _format_action_result(action, f"Generated equity & drawdown curve for **{row.strategy}** on **{pair}** (`{win}`, Sharpe `{row.sharpe}`).")

    try:
        from src.data import unified_dao

        end_dt = date.today()
        start_dt = end_dt - timedelta(days=max(30, days))
        canonical = unified_dao.reference.resolve_canonical(clean_sym) or normalize_bloomberg_symbol(clean_sym)
        res = unified_dao.market.history(symbols=(canonical,), start=start_dt, end=end_dt, fields=("close_price",))
        df_m = res.require_usable() if hasattr(res, "require_usable") else getattr(res, "data", None)
        prices_s = None
        if df_m is not None and not df_m.empty:
            if "close_price" in df_m.columns:
                prices_s = pd.to_numeric(df_m.set_index("trade_date")["close_price"], errors="coerce").dropna()
            elif canonical in df_m.columns:
                prices_s = pd.to_numeric(df_m[canonical], errors="coerce").dropna()
    except Exception:
        prices_s = None

    if prices_s is None or len(prices_s) < 5:
        return _unavailable_alert(
            "Backtest Curve Unavailable",
            f"Canonical market history for {clean_sym} ({strat_key}) is unavailable in storage.",
            f"Backtest data unavailable for {clean_sym}",
        )

    daily_rets = prices_s.pct_change().dropna()
    if strat_key in ("short", "inverse"):
        daily_rets = -daily_rets
    cum_equity = (1.0 + daily_rets).cumprod() * 100.0
    drawdown = (cum_equity - cum_equity.cummax()) / cum_equity.cummax() * 100.0
    fig = _build_equity_figure(
        f"Cumulative Spot Return & Drawdown: {strat_key.upper()} on {clean_sym}",
        [str(d)[:10] for d in cum_equity.index],
        [float(v) for v in cum_equity],
        [float(v) for v in drawdown],
    )
    action = UIAction(action_type="chart", payload={"symbol": clean_sym, "figure": fig.to_dict()}, description=f"Equity curve for {strat_key} on {clean_sym}")
    return _format_action_result(action, f"Generated cumulative spot equity & drawdown curve for **{strat_key.upper()}** on **{clean_sym}**.")


# ---------------------------------------------------------------------------
# Multi-Desk Page Command Relay Schemas & Tools
# ---------------------------------------------------------------------------

class ConfigureRatesPageInput(BaseModel):
    currency: str = Field(default="USD", description="Rates curve currency code, e.g. 'USD', 'EUR', 'JPY', 'KRW'.")
    subtab: str = Field(default="tab-rolldown", description="Target /rates subtab id (e.g. 'tab-rolldown', 'tab-pca-rv', 'tab-butterflies', 'tab-irs').")


class ConfigureRatesRvPageInput(BaseModel):
    currency: str = Field(default="USD", description="Primary rates RV currency code, e.g. 'USD', 'EUR', 'JPY'.")
    model: str = Field(default="pca_3f", description="Relative-value model identifier, e.g. 'pca_3f', 'nelson_siegel'.")
    xccy_pair: str = Field(default="USDKRW", description="Cross-currency basis pair, e.g. 'USDKRW', 'EURUSD', 'USDJPY'.")


class ConfigureCurveHubPageInput(BaseModel):
    curve_key: str = Field(default="USD_SOFR", description="Canonical curve key, e.g. 'USD_SOFR', 'EUR_ESTR', 'KRW_CRS'.")
    subtab: str = Field(
        default="curve-hub-tab-explorer",
        description="Target /curve-hub subtab id ('curve-hub-tab-explorer', 'curve-hub-tab-spreads', 'curve-hub-tab-ops'; aliases 'ch-tab-*' accepted).",
    )
    view_mode: str = Field(default="par", description="Curve quote view mode: 'par', 'zero', or 'forward'.")


class ConfigureCbPolicyPageInput(BaseModel):
    country: str = Field(default="US", description="Central bank country/jurisdiction code, e.g. 'US', 'EU', 'JP', 'UK', 'KR'.")
    subtab: str = Field(default="cb-tab-market", description="Target /cb-policy subtab id: 'cb-tab-market', 'cb-tab-hawk-dove', or 'cb-tab-taylor'.")


class ConfigureFxVolPageInput(BaseModel):
    pair: str = Field(default="USDJPY", description="FX currency pair, e.g. 'USDJPY', 'EURUSD', 'USDKRW'.")
    tenor: str = Field(default="3M", description="Option volatility tenor, e.g. '1M', '3M', '6M', '1Y'.")
    subtab: Optional[str] = Field(default=None, description="Optional /fxvol subtab id (e.g. 'tab-vol-mon', 'tab-vol-carry', 'tab-rv-mon').")


class ConfigureFxCarryPageInput(BaseModel):
    pair: str = Field(default="USDJPY", description="FX carry pair, e.g. 'USDJPY', 'AUDJPY', 'USDMXN'.")
    lookback_days: int = Field(default=252, description="Historical lookback window in trading days (default: 252).")
    subtab: Optional[str] = Field(default=None, description="Optional /fx-carry subtab id: 'fx-carry-overview-tab' or 'fx-carry-lab-tab'.")


class ConfigurePortfolioPageInput(BaseModel):
    portfolio_name: Optional[str] = Field(default=None, description="Optional portfolio/book name to focus.")
    optimizer: str = Field(default="erc", description="Portfolio optimizer method, e.g. 'erc', 'hrp', 'mvo', 'min_var'.")
    subtab: Optional[str] = Field(default=None, description="Optional /portfolio subtab id (e.g. 'tab-blotter', 'tab-pnl', 'tab-risk', 'tab-opt').")


def _emit_desk_relay(
    route: str,
    params: Dict[str, Any],
    subtab: Optional[str],
    summary: str,
    action: str = "configure",
    auto_run: bool = True,
) -> str:
    """Emit paired navigate + page_command UIActions for any registered DESK_COMMAND_SPECS route."""
    cmd = build_desk_page_command(
        target_route=route,
        params=params,
        subtab=subtab,
        action=action,
        auto_run=auto_run,
    )
    label = DESK_COMMAND_SPECS[route]["label"]
    nav_action = UIAction(
        action_type="navigate",
        payload={"route": route, "title": label},
        description=f"Navigated to {label} ({route})",
    )
    cmd_action = UIAction(
        action_type="page_command",
        payload=cmd.model_dump(),
        description=f"Dispatched {cmd.action} to {route} (subtab={cmd.subtab})",
    )
    return _format_actions_result([nav_action, cmd_action], summary)


@tool("configure_rates_page", args_schema=ConfigureRatesPageInput)
def configure_rates_page(currency: str = "USD", subtab: str = "tab-rolldown") -> str:
    """Navigate to /rates, select the requested subtab, and prefill the currency."""
    params = {"currency": currency}
    return _emit_desk_relay(
        "/rates",
        params,
        subtab,
        f"Opening **[Rates Analytics](/rates)** (`{subtab}`) for currency `{currency.upper()}`.",
    )


@tool("configure_rates_rv_page", args_schema=ConfigureRatesRvPageInput)
def configure_rates_rv_page(currency: str = "USD", model: str = "pca_3f", xccy_pair: str = "USDKRW") -> str:
    """Navigate to /rates-rv and configure currency, RV model, and cross-currency basis pair."""
    params = {"currency": currency, "model": model, "xccy_pair": xccy_pair}
    pair_norm = normalize_fx_pair_code(xccy_pair)
    return _emit_desk_relay(
        "/rates-rv",
        params,
        None,
        f"Opening **[RiskV Pre-Trade Analytics](/rates-rv)** (`{currency.upper()}`, model `{model.lower()}`, xccy `{pair_norm}`).",
    )


@tool("configure_curve_hub_page", args_schema=ConfigureCurveHubPageInput)
def configure_curve_hub_page(
    curve_key: str = "USD_SOFR",
    subtab: str = "curve-hub-tab-explorer",
    view_mode: str = "par",
) -> str:
    """Navigate to /curve-hub, switch subtab, and select curve key and quote view mode."""
    params = {"curve_key": curve_key, "view_mode": view_mode}
    return _emit_desk_relay(
        "/curve-hub",
        params,
        subtab,
        f"Opening **[Curve Hub](/curve-hub)** (`{curve_key.upper()}`, mode `{view_mode.lower()}`).",
    )


@tool("configure_cb_policy_page", args_schema=ConfigureCbPolicyPageInput)
def configure_cb_policy_page(country: str = "US", subtab: str = "cb-tab-market") -> str:
    """Navigate to /cb-policy, switch subtab, and select central bank country."""
    params = {"country": country}
    return _emit_desk_relay(
        "/cb-policy",
        params,
        subtab,
        f"Opening **[CB Policy Tracker](/cb-policy)** (`{subtab}`) for `{country.upper()}`.",
    )


@tool("configure_fxvol_page", args_schema=ConfigureFxVolPageInput)
def configure_fxvol_page(pair: str = "USDJPY", tenor: str = "3M", subtab: Optional[str] = None) -> str:
    """Navigate to /fxvol and configure FX pair, tenor, and optional subtab."""
    params = {"pair": pair, "tenor": tenor}
    pair_norm = normalize_fx_pair_code(pair)
    return _emit_desk_relay(
        "/fxvol",
        params,
        subtab,
        f"Opening **[FX Volatility](/fxvol)** for `{pair_norm}` `{tenor.upper()}`.",
    )


@tool("configure_fx_carry_page", args_schema=ConfigureFxCarryPageInput)
def configure_fx_carry_page(pair: str = "USDJPY", lookback_days: int = 252, subtab: Optional[str] = None) -> str:
    """Navigate to /fx-carry and configure FX pair, lookback window, and optional subtab."""
    params = {"pair": pair, "lookback_days": lookback_days}
    pair_norm = normalize_fx_pair_code(pair)
    return _emit_desk_relay(
        "/fx-carry",
        params,
        subtab,
        f"Opening **[FX Carry Model](/fx-carry)** for `{pair_norm}` (`{int(lookback_days)}d`).",
    )


@tool("configure_portfolio_page", args_schema=ConfigurePortfolioPageInput)
def configure_portfolio_page(
    portfolio_name: Optional[str] = None,
    optimizer: str = "erc",
    subtab: Optional[str] = None,
) -> str:
    """Navigate to /portfolio and configure target portfolio, optimizer method, and optional subtab."""
    params: Dict[str, Any] = {"optimizer": optimizer}
    if portfolio_name is not None:
        params["portfolio_name"] = portfolio_name
    label = f" (`{portfolio_name}`)" if portfolio_name else ""
    return _emit_desk_relay(
        "/portfolio",
        params,
        subtab,
        f"Opening **[Portfolio Manager](/portfolio)**{label} with optimizer `{optimizer.lower()}`.",
    )


# List of all UI tools
COPILOT_UI_TOOLS = [
    navigate_to_tab,
    configure_backtest_page,
    configure_rates_page,
    configure_rates_rv_page,
    configure_curve_hub_page,
    configure_cb_policy_page,
    configure_fxvol_page,
    configure_fx_carry_page,
    configure_portfolio_page,
    apply_dashboard_filter,
    plot_quick_chart,
    trigger_alert_modal,
    plot_backtest_attribution,
    plot_backtest_equity_curve,
]


def _append_validated_action(actions: List[UIAction], raw: Any) -> None:
    try:
        actions.append(UIAction.model_validate(raw))
    except Exception:
        pass


def extract_ui_actions_from_tool_results(tool_outputs: List[Any]) -> List[UIAction]:
    """Parse single (__ui_action__) and multi (__ui_actions__) UI actions from tool outputs."""
    actions: List[UIAction] = []
    for out in tool_outputs:
        if isinstance(out, UIAction):
            actions.append(out)
            continue
        data = out
        if isinstance(out, str):
            try:
                data = json.loads(out)
            except Exception:
                continue
        if not isinstance(data, dict):
            continue
        if isinstance(data.get("__ui_actions__"), list):
            for item in data["__ui_actions__"]:
                _append_validated_action(actions, item)
        elif "__ui_action__" in data:
            _append_validated_action(actions, data["__ui_action__"])
        elif "action_type" in data and "payload" in data:
            _append_validated_action(actions, data)
    return actions

