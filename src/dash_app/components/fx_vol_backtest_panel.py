# -*- coding: utf-8 -*-
"""Reusable Institutional FX Options & Volatility Backtesting + Screener Panel (V2).

ID-prefixed Dash component shared by ``/fxvol`` (``prefix="fxvbt"``) and
``/vol-lab`` (``prefix="vlbt"``). Implements all 6 interactive sub-views:
  1. Mispricing, Pair RV & Triangle Correlation Screeners (with 1-click load/stage)
  2. Single-Pair & Multi-Pair Portfolio Backtest, Provenance Badges & Trade Replay
  3. Second-Order Garman-Kohlhagen / Vanna-Volga Greeks PnL Attribution
  4. Event Study & Causal HMM Vol Regimes
  5. IS/OOS Walk-Forward (incl. Nested IS-Reoptimized WF) & Clickable 2D Sweep
  6. Multi-Run Comparison Overlay (2-4 Pinned Runs)

Strict Zero-Mock Policy: renders honest empty states / ``DataStatus.UNAVAILABLE``
until live engines execute against Unified DAO market data. All per-analyst state
lives in client-scoped ``dcc.Store(storage_type="session")`` (no global state).
"""
from __future__ import annotations

import atexit
from concurrent.futures import Future
from dataclasses import asdict
import datetime as _dt
import itertools
import json
import logging
import math
import re
import threading
from typing import Any, Mapping, Sequence
import uuid

import dash
from dash import dcc, html
from dash.dependencies import Input, Output, State
import dash_bootstrap_components as dbc
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from src.core.economic_calendar import ASIA_CB_EVENT_TYPES, KNOWN_EVENT_TYPES
from src.core.trade_ticket import TradeTicket, merge_ticket_into_global_state
from src.dash_app.components.ag_grid import HAS_AG_GRID, create_ag_grid
from src.dash_app.components.param_hint import param_label, with_tooltip
from src.dash_app.utils import add_event_labels, apply_plotly_theme

logger = logging.getLogger(__name__)


class _DaemonBoundedExecutor:
    """Bounded concurrency pool backed by daemon threads (never blocks interpreter exit)."""

    def __init__(self, max_workers: int = 2, thread_name_prefix: str = "fxv-sweep") -> None:
        self._sem = threading.BoundedSemaphore(max(1, int(max_workers)))
        self._prefix = thread_name_prefix
        self._counter = itertools.count(1)
        self._shutdown = threading.Event()

    def submit(self, fn: Any, *args: Any, **kwargs: Any) -> Future:
        fut: Future = Future()
        if self._shutdown.is_set():
            fut.cancel()
            return fut

        def _worker() -> None:
            if not self._sem.acquire(blocking=True):
                fut.cancel()
                return
            try:
                if self._shutdown.is_set() or not fut.set_running_or_notify_cancel():
                    return
                res = fn(*args, **kwargs)
            except BaseException as exc:  # pragma: no cover - surfaced via Future
                fut.set_exception(exc)
            else:
                fut.set_result(res)
            finally:
                self._sem.release()

        t = threading.Thread(
            target=_worker,
            name=f"{self._prefix}-{next(self._counter)}",
            daemon=True,
        )
        t.start()
        return fut

    def shutdown(self, wait: bool = False, *, cancel_futures: bool = False) -> None:
        self._shutdown.set()


# Bounded daemon worker pool so Waitress's 8 WSGI threads never block on 2D sweeps
# and pytest / interpreter shutdown never stalls on concurrent.futures._python_exit.
_SWEEP_EXECUTOR = _DaemonBoundedExecutor(max_workers=2, thread_name_prefix="fxv-sweep")
atexit.register(_SWEEP_EXECUTOR.shutdown, wait=False, cancel_futures=True)
_REGISTERED_PREFIXES: set[str] = set()
_SWEEP_CACHE_TTL_SEC = 1800
_MAX_PINNED_RUNS = 4
_MAX_STORED_TRADE_PATHS = 60

DEFAULT_FX_VOL_UNIVERSE: tuple[str, ...] = (
    "USDJPY", "EURUSD", "USDCNH", "GBPUSD", "AUDUSD", "USDCHF", "USDCAD", "NZDUSD",
    "USDHKD", "USDSGD", "USDTHB", "USDKRW", "USDTWD", "USDINR", "USDIDR", "USDMYR",
    "USDPHP", "XAUUSD",
)

EXTENDED_FX_PAIRS: tuple[str, ...] = DEFAULT_FX_VOL_UNIVERSE + (
    "EURJPY", "EURGBP", "AUDJPY", "GBPJPY", "EURCHF", "CHFJPY", "EURAUD",
)

STRUCTURE_OPTIONS: tuple[str, ...] = (
    "ATM Straddle", "35D Strangle", "25D Strangle", "15D Strangle", "10D Strangle",
    "25D Risk Reversal", "10D Risk Reversal", "25D Butterfly",
    "Vanilla Call", "Vanilla Put", "Call Spread", "Put Spread",
    "Calendar Spread", "DNT Barrier", "Up-Out Call", "Down-Out Put", "Custom",
    "Seagull", "1x2 Ratio Call Spread", "1x2 Ratio Put Spread",
    "1x2 Call Backspread", "1x2 Put Backspread",
    "European Digital Call", "European Digital Put",
    "One-Touch", "No-Touch", "Double One-Touch",
    "RKO Call", "RKO Put", "RKI Call", "RKI Put", "KIKO", "Variance Swap",
)

PORTFOLIO_MODE_OPTIONS: tuple[tuple[str, str], ...] = (
    ("Single Pair", "single_pair"),
    ("Pair RV (Long vs Short)", "pair_rv"),
    ("Top-K VRP Basket", "vrp_basket"),
    ("Triangle Dispersion", "triangle_dispersion"),
    ("Custom Multi-Leg", "custom_book"),
)

TRIANGLE_CROSS_OPTIONS: tuple[str, ...] = (
    "AUDJPY", "EURJPY", "EURGBP", "GBPJPY", "EURCHF", "CHFJPY", "EURAUD",
)

VAL_CUT_OPTIONS: tuple[tuple[str, str], ...] = (
    ("BGN (Generic Close)", "BGN"),
    ("Tokyo 15:00 (T150)", "TKY_1500"),
    ("New York 10:00 (N100)", "NYC_1000"),
    ("Auto by Pair Hub", "AUTO"),
)

PRICING_MODE_OPTIONS: tuple[tuple[str, str], ...] = (
    ("Vanna-Volga (Survival)", "vanna_volga"),
    ("BS Flat ATM", "bs_flat"),
)

VV_ATTENUATION_OPTIONS: tuple[tuple[str, str], ...] = (
    ("Analytical Survival", "analytical"),
    ("Unattenuated (p=1.0)", "none"),
    ("Custom p = 0.75", "0.75"),
    ("Custom p = 0.50", "0.5"),
    ("Custom p = 0.25", "0.25"),
)

SMILE_DYNAMICS_OPTIONS: tuple[tuple[str, str], ...] = (
    ("Sticky Delta", "sticky_delta"),
    ("Sticky Strike", "sticky_strike"),
)

SIZING_MODE_OPTIONS: tuple[tuple[str, str], ...] = (
    ("Fixed Notional", "fixed_notional"),
    ("Constant Vega ($)", "constant_vega"),
    ("Constant Gamma/Theta", "constant_gamma_theta"),
    ("Premium at Risk ($)", "premium_at_risk"),
)

DELTA_HEDGE_OPTIONS: tuple[tuple[str, str], ...] = (
    ("Daily", "daily"),
    ("Band", "band"),
    ("Whalley-Wilmott", "whalley_wilmott"),
    ("None", "none"),
)

TENOR_OPTIONS: tuple[str, ...] = ("1W", "2W", "1M", "2M", "3M", "6M")

HOLD_MODE_OPTIONS: tuple[tuple[str, str], ...] = (
    ("Hold to Expiry", "expiry"),
    ("Fixed Days", "fixed_days"),
    ("Overlapping Daily", "overlapping"),
    ("Event Only", "event_only"),
    ("Ex-Event Only", "ex_event"),
)

SIGNAL_GATE_OPTIONS: tuple[tuple[str, str], ...] = (
    ("None (Always On)", "none"),
    ("VRP Spread (IV - HV)", "vrp_spread"),
    ("IV / HV Ratio", "iv_hv_ratio"),
    ("IV Z-Score", "iv_zscore"),
    ("25D RR Z-Score", "rr25_zscore"),
    ("25D BF Z-Score", "bf25_zscore"),
    ("HMM Vol Regime", "hmm_regime"),
)

SWEEP_AXIS_DEFAULTS: dict[str, str] = {
    "tenor": "1W,2W,1M,2M,3M",
    "structure": "ATM Straddle,25D Strangle,25D Risk Reversal,25D Butterfly,Seagull",
    "signal_threshold": "-1.5,-1.0,-0.5,0.0,0.5,1.0,1.5",
    "hold_days": "5,10,15,21,30,45",
    "hedge_band": "0.02,0.05,0.10,0.15,0.20",
    "delta_hedge": "none,daily,band,whalley_wilmott",
    "pricing_mode": "vanna_volga,bs_flat",
    "smile_dynamics": "sticky_delta,sticky_strike",
    "val_cut": "BGN,TKY_1500,NYC_1000",
    "sizing_mode": "fixed_notional,constant_vega,premium_at_risk",
    "event_pre_days": "1,2,3,5",
    "event_post_days": "0,1,2,3",
    "stop_loss_pct_prem": "25,50,75,100",
    "take_profit_pct_prem": "25,50,100,150",
    "hv_window": "10,14,21,30,60",
}

TENOR_DAYS_MAP: dict[str, int] = {
    "ON": 1, "1W": 7, "2W": 14, "1M": 30, "2M": 60, "3M": 91, "6M": 182, "1Y": 365,
}
_DEFAULT_EVENTS: tuple[str, ...] = ("FOMC", "NFP", "CPI", "BOJ", "ECB", "PBOC", "BOK", "MAS", "RBI")

_DESK_PRESETS: dict[str, dict[str, Any]] = {
    "pair-rv": {
        "port_mode": "pair_rv", "pair": "USDJPY", "short_pair": "EURUSD",
        "structure": "ATM Straddle", "direction": "long", "tenor": "1M",
        "sizing_mode": "constant_vega", "open_portfolio": True,
    },
    "vrp-basket": {
        "port_mode": "vrp_basket", "pair": "USDJPY",
        "structure": "ATM Straddle", "direction": "long", "tenor": "1M",
        "sizing_mode": "constant_vega", "open_portfolio": True,
    },
    "triangle": {
        "port_mode": "triangle_dispersion", "tri_cross": "AUDJPY", "pair": "AUDJPY",
        "structure": "ATM Straddle", "direction": "long", "tenor": "1M",
        "sizing_mode": "constant_vega", "open_portfolio": True,
    },
    "seagull": {
        "port_mode": "single_pair", "structure": "Seagull",
        "direction": "long", "tenor": "1M", "sizing_mode": "fixed_notional", "open_portfolio": False,
    },
    "ratio": {
        "port_mode": "single_pair", "structure": "1x2 Ratio Call Spread",
        "direction": "long", "tenor": "1M", "sizing_mode": "fixed_notional", "open_portfolio": False,
    },
    "dnt": {
        "port_mode": "single_pair", "structure": "DNT Barrier",
        "direction": "long", "tenor": "1M", "sizing_mode": "fixed_notional", "open_portfolio": False,
    },
    "rko": {
        "port_mode": "single_pair", "structure": "RKO Call",
        "direction": "long", "tenor": "1M", "sizing_mode": "fixed_notional", "open_portfolio": False,
    },
    "varswap": {
        "port_mode": "single_pair", "structure": "Variance Swap",
        "direction": "long", "tenor": "1M", "sizing_mode": "fixed_notional", "open_portfolio": False,
    },
}

_GREEK_PALETTE: tuple[tuple[str, str, str], ...] = (
    ("pnl_delta", "Delta", "#38bdf8"),
    ("pnl_gamma", "Gamma", "#00e676"),
    ("pnl_vega", "Vega", "#a78bfa"),
    ("pnl_theta", "Theta", "#ff6b6b"),
    ("pnl_vanna", "Vanna", "#ffbe0b"),
    ("pnl_volga", "Volga", "#f472b6"),
    ("pnl_hedge_carry", "Hedge/Carry", "#2dd4bf"),
    ("pnl_tc", "TC", "#fb923c"),
    ("pnl_residual", "Residual", "#94a3b8"),
)

_PIN_COLORS: tuple[str, ...] = ("#00d4ff", "#00e676", "#ffbe0b", "#f472b6")


def _get_sweep_cache():
    """Return shared diskcache instance (never module-global mutable analytics dict)."""
    from src.dash_app.background_manager import background_cache
    return background_cache


def _triggered_prop_id() -> str:
    """Safely return active Dash callback ``prop_id`` (``""`` outside live request context)."""
    try:
        trig = dash.callback_context.triggered
        return str(trig[0]["prop_id"]) if trig else ""
    except Exception:
        return ""


def _safe_float(val: Any) -> float | None:
    if val is None or val == "" or isinstance(val, bool):
        return None
    try:
        num = float(val)
        if not math.isfinite(num):
            return None
        return 0.0 if num == 0.0 else num
    except (TypeError, ValueError):
        return None


def _sanitize_json_obj(val: Any) -> Any:
    """Recursively convert any object into strict JSON-safe primitives (zero NaN/Inf/-0.0)."""
    if val is None or isinstance(val, bool):
        return val
    if isinstance(val, (int, np.integer)):
        return int(val)
    if isinstance(val, (float, np.floating)):
        fv = float(val)
        if not math.isfinite(fv):
            return None
        # Canonicalize IEEE -0.0 -> +0.0 so Dash dcc.Store (storage_type='session')
        # does not loop infinitely in componentDidUpdate when Ramda equals(-0, +0) is false
        # after JSON.stringify(-0) -> "0".
        return 0.0 if fv == 0.0 else fv
    if isinstance(val, (pd.Timestamp, _dt.datetime)):
        return None if pd.isna(val) else val.strftime("%Y-%m-%d")
    if isinstance(val, _dt.date):
        return val.isoformat()
    if isinstance(val, Mapping):
        return {str(k): _sanitize_json_obj(v) for k, v in val.items()}
    if isinstance(val, (list, tuple, set)):
        return [_sanitize_json_obj(x) for x in val]
    try:
        if pd.isna(val):
            return None
    except (TypeError, ValueError):
        pass
    return str(val)


def _pick(mapping: Mapping[str, Any] | None, *keys: str, default: Any = None) -> Any:
    if not isinstance(mapping, Mapping):
        return default
    for k in keys:
        if k in mapping and mapping[k] is not None:
            return mapping[k]
    return default


def _fmt_num(val: Any, suffix: str = "", digits: int = 2, signed: bool = False) -> str:
    num = _safe_float(val)
    if num is None:
        return "N/A"
    fmt = f"{{:{'+' if signed else ''}.{digits}f}}"
    return f"{fmt.format(num)}{suffix}"


def _clean_pair(pair: Any, fallback: str = "USDJPY") -> str:
    txt = str(pair or fallback).replace(" Curncy", "").strip().upper()
    return txt or fallback


def _parse_vv_attenuation(val: Any) -> str | float:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return float(min(1.0, max(0.0, float(val))))
    txt = str(val or "analytical").strip().lower()
    if txt in ("analytical", "custom", "none"):
        return txt
    fv = _safe_float(txt)
    if fv is not None:
        return float(min(1.0, max(0.0, fv)))
    return "analytical"


def _df_to_records(df: pd.DataFrame | None) -> list[dict[str, Any]]:
    if df is None or not isinstance(df, pd.DataFrame) or df.empty:
        return []
    out = df.copy()
    if isinstance(out.index, pd.DatetimeIndex) and "date" not in [str(c).lower() for c in out.columns]:
        out.insert(0, "date", out.index.strftime("%Y-%m-%d"))
    records: list[dict[str, Any]] = []
    cols = [str(c) for c in out.columns]
    for row in out.itertuples(index=False, name=None):
        rec: dict[str, Any] = {}
        for c, v in zip(cols, row):
            if isinstance(v, Mapping):
                rec[c] = ", ".join(f"{k}={_sanitize_json_obj(vv)}" for k, vv in v.items())
            elif isinstance(v, (list, tuple)):
                rec[c] = json.dumps(_sanitize_json_obj(v), allow_nan=False)
            else:
                rec[c] = _sanitize_json_obj(v)
        records.append(rec)
    return records


def _matrix_to_payload(mat: pd.DataFrame | None) -> dict[str, Any]:
    if mat is None or not isinstance(mat, pd.DataFrame) or mat.empty:
        return {"x": [], "y": [], "z": []}
    z_rows: list[list[Any]] = []
    for row in mat.values:
        z_row: list[Any] = []
        for v in row:
            if isinstance(v, (bool, np.bool_)):
                z_row.append(bool(v))
            else:
                z_row.append(_safe_float(v))
        z_rows.append(z_row)
    return {"x": [str(c) for c in mat.columns], "y": [str(i) for i in mat.index], "z": z_rows}


def _empty_figure(title: str, subtitle: str = "No live calculation yet — click Run to evaluate from Unified DAO.", height: int = 310) -> go.Figure:
    fig = go.Figure()
    apply_plotly_theme(fig)
    fig.update_layout(
        title=dict(text=title, font=dict(size=13, color="#e6edf3")),
        height=height,
        xaxis=dict(visible=False),
        yaxis=dict(visible=False),
        annotations=[dict(
            text=subtitle, x=0.5, y=0.5, xref="paper", yref="paper",
            showarrow=False, font=dict(size=12, color="#8b949e"),
        )],
    )
    return fig


def _status_alert(status: str, message: str, warnings: Sequence[str] = ()) -> dbc.Alert:
    st = str(status or "UNAVAILABLE").upper()
    if st in ("IDLE", "READY", "INFO"):
        color = "info"
        badge_text = "Ready"
    else:
        color = "success" if st == "VALID" else "warning" if st == "DEGRADED" else "danger"
        badge_text = f"DataStatus.{st}"
    items: list[Any] = [
        dbc.Badge(badge_text, color=color, className="me-2"),
        html.Span(message, className="small"),
    ]
    warn_list = [str(w) for w in (warnings or ()) if w]
    if warn_list:
        items.append(html.Ul([html.Li(w, className="small mb-0") for w in warn_list[:6]], className="mt-1 mb-0 ps-3"))
    return dbc.Alert(items, color="dark", className=f"py-2 px-3 mb-2 border border-{color}")


def _parse_axis_values(param: str, raw: str | None) -> list[Any]:
    txt = (raw or "").strip() or SWEEP_AXIS_DEFAULTS.get(param, "")
    tokens = [t.strip() for t in txt.split(",") if t.strip()]
    if param == "val_cut":
        return [t.upper() for t in tokens]
    if param in ("tenor", "structure", "delta_hedge", "pricing_mode", "smile_dynamics", "sizing_mode"):
        return tokens
    if param in ("hold_days", "event_pre_days", "event_post_days", "hv_window"):
        return [int(float(t)) for t in tokens]
    return [float(t) for t in tokens]


def _serialize_trade_paths(raw_paths: Mapping[Any, pd.DataFrame] | None, trades_rows: Sequence[Mapping[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    if not isinstance(raw_paths, Mapping) or not raw_paths:
        return {}
    ordered_ids: list[str] = []
    for r in reversed(list(trades_rows or [])):
        cid = r.get("cohort_id")
        if cid is not None:
            scid = str(cid)
            if scid not in ordered_ids:
                ordered_ids.append(scid)
    for k in sorted(raw_paths.keys(), key=lambda x: str(x), reverse=True):
        sk = str(k)
        if sk not in ordered_ids:
            ordered_ids.append(sk)
    keep = set(ordered_ids[:_MAX_STORED_TRADE_PATHS])
    out: dict[str, list[dict[str, Any]]] = {}
    for k, df_path in raw_paths.items():
        sk = str(k)
        if sk in keep and isinstance(df_path, pd.DataFrame) and not df_path.empty:
            out[sk] = _df_to_records(df_path)
    return out


def _serialize_backtest_result(
    res: Any,
    cfg_dict: dict[str, Any],
    *,
    nested_wf: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    trades_rows = _df_to_records(getattr(res, "trades_df", None))
    wf_raw = getattr(res, "wf_folds_df", None)
    if nested_wf and isinstance(nested_wf.get("folds_df"), pd.DataFrame) and not nested_wf["folds_df"].empty:
        wf_raw = nested_wf["folds_df"]
    warns = [str(w) for w in (getattr(res, "warnings", None) or [])]
    if nested_wf:
        for nw in (nested_wf.get("warnings") or []):
            if str(nw) not in warns:
                warns.append(str(nw))

    payload = {
        "config": _sanitize_json_obj(cfg_dict),
        "data_status": str(getattr(res, "data_status", "UNAVAILABLE") or "UNAVAILABLE").upper(),
        "warnings": warns,
        "provenance": _sanitize_json_obj(getattr(res, "provenance", None) or {}),
        "metrics_full": _sanitize_json_obj(getattr(res, "metrics_full", None) or {}),
        "metrics_is": _sanitize_json_obj(getattr(res, "metrics_is", None) or {}),
        "metrics_oos": _sanitize_json_obj(getattr(res, "metrics_oos", None) or {}),
        "nested_oos_metrics": _sanitize_json_obj((nested_wf or {}).get("oos_metrics") or {}),
        "daily": _df_to_records(getattr(res, "daily_df", None)),
        "trades": trades_rows,
        "trade_paths": _serialize_trade_paths(getattr(res, "trade_paths", None), trades_rows),
        "wf_folds": _df_to_records(wf_raw),
        "event_breakdown": _df_to_records(getattr(res, "event_breakdown_df", None)),
        "regime_breakdown": _df_to_records(getattr(res, "regime_breakdown_df", None)),
        "ccy_exposures": _df_to_records(getattr(res, "ccy_exposures_df", None)),
        "leg_attribution": _df_to_records(getattr(res, "leg_attribution_df", None)),
    }
    return payload


def _serialize_sweep_result(res: Any, cfg_dict: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "config": _sanitize_json_obj(cfg_dict or {}),
        "data_status": str(getattr(res, "data_status", "UNAVAILABLE") or "UNAVAILABLE").upper(),
        "warnings": [str(w) for w in (getattr(res, "warnings", None) or [])],
        "x_param": str(getattr(res, "x_param", "")),
        "y_param": str(getattr(res, "y_param", "")),
        "metric": str(getattr(res, "metric", "sharpe")),
        "n_trials": int(getattr(res, "n_trials", 0) or 0),
        "is_matrix": _matrix_to_payload(getattr(res, "is_matrix", None)),
        "oos_matrix": _matrix_to_payload(getattr(res, "oos_matrix", None)),
        "p_value_matrix": _matrix_to_payload(getattr(res, "p_value_matrix", None)),
        "q_value_matrix": _matrix_to_payload(getattr(res, "q_value_matrix", None)),
        "sig_mask_matrix": _matrix_to_payload(getattr(res, "sig_mask_matrix", None)),
        "cells": _sanitize_json_obj(list(getattr(res, "cells", None) or [])),
        "best_is_cell": _sanitize_json_obj(dict(getattr(res, "best_is_cell", None) or {})),
        "best_is_oos_metric": _safe_float(getattr(res, "best_is_oos_metric", None)),
        "dsr_best_oos": _safe_float(getattr(res, "dsr_best_oos", None)),
    }


def _build_config_kwargs(
    pair: str, structure: str, direction: str, tenor: str, hold_mode: str, hold_days: Any,
    delta_hedge: str, hedge_band: Any, signal_gate: str, signal_thr: Any,
    hv_win: Any, hv_est: str, ev_types: Sequence[str] | None, ev_pre: Any, ev_post: Any,
    sl: Any, tp: Any, vol_tc: Any, spot_tc: Any, notional: Any, is_ratio: Any,
    wf_mode: str, wf_folds: Any, use_bfix: bool, bfix_cut: str | None,
    lookback_days: Any, custom_legs: list[dict[str, Any]] | None = None,
    *,
    val_cut: str = "BGN",
    strict_cut: bool = False,
    use_variance_calendar: bool = False,
    weekend_weight: Any = 0.25,
    smile_dynamics: str = "sticky_delta",
    pricing_mode: str = "vanna_volga",
    vv_attenuation: Any = "analytical",
    sizing_mode: str = "fixed_notional",
    target_vega_usd: Any = 25_000.0,
    ww_risk_aversion: Any = 1.0,
    use_bfix_tn_funding: bool = False,
    dynamic_tc_regime: bool = False,
) -> dict[str, Any]:
    lb = max(60, int(lookback_days or 365))
    end_d = _dt.date.today()
    start_d = end_d - _dt.timedelta(days=lb)
    cut_clean = str(bfix_cut or "").strip().upper() or None
    return {
        "pair": _clean_pair(pair),
        "structure": structure or "ATM Straddle",
        "custom_legs": custom_legs if (structure == "Custom" and custom_legs) else None,
        "direction": direction or "long",
        "tenor": tenor or "1M",
        "hold_mode": hold_mode or "expiry",
        "hold_days": max(1, int(hold_days or 21)),
        "delta_hedge": delta_hedge or "daily",
        "hedge_band": max(0.005, float(hedge_band if hedge_band is not None else 0.05)),
        "signal_gate": signal_gate or "none",
        "signal_threshold": float(signal_thr if signal_thr is not None else 0.0),
        "hv_window": max(5, int(hv_win or 21)),
        "hv_estimator": hv_est or "close_to_close",
        "event_types": list(ev_types) if ev_types else list(_DEFAULT_EVENTS),
        "event_pre_days": max(0, int(ev_pre if ev_pre is not None else 2)),
        "event_post_days": max(0, int(ev_post if ev_post is not None else 1)),
        "stop_loss_pct_prem": _safe_float(sl),
        "take_profit_pct_prem": _safe_float(tp),
        "vol_tc_pts": max(0.0, float(vol_tc if vol_tc is not None else 0.15)),
        "spot_tc_bps": max(0.0, float(spot_tc if spot_tc is not None else 1.0)),
        "notional_usd": max(100_000.0, float(notional if notional is not None else 10_000_000.0)),
        "is_ratio": min(0.9, max(0.3, float(is_ratio if is_ratio is not None else 0.70))),
        "wf_mode": wf_mode or "expanding",
        "wf_folds": min(10, max(2, int(wf_folds or 4))),
        "use_asia_bfix": bool(use_bfix),
        "bfix_cut": cut_clean,
        "start_date": start_d.isoformat(),
        "end_date": end_d.isoformat(),
        "val_cut": str(val_cut or "BGN").strip().upper(),
        "strict_cut": bool(strict_cut),
        "use_variance_calendar": bool(use_variance_calendar),
        "weekend_weight": min(1.0, max(0.0, float(weekend_weight if weekend_weight is not None else 0.25))),
        "smile_dynamics": str(smile_dynamics or "sticky_delta").strip().lower(),
        "pricing_mode": str(pricing_mode or "vanna_volga").strip().lower(),
        "vv_attenuation": _parse_vv_attenuation(vv_attenuation),
        "sizing_mode": str(sizing_mode or "fixed_notional").strip().lower(),
        "target_vega_usd": max(1000.0, float(target_vega_usd if target_vega_usd is not None else 25_000.0)),
        "ww_risk_aversion": max(0.05, float(ww_risk_aversion if ww_risk_aversion is not None else 1.0)),
        "use_bfix_tn_funding": bool(use_bfix_tn_funding),
        "dynamic_tc_regime": bool(dynamic_tc_regime),
    }


def _build_portfolio_config(
    cfg_dict: Mapping[str, Any],
    *,
    port_mode: str = "single_pair",
    short_pair: str = "EURUSD",
    tri_cross: str = "AUDJPY",
    tri_corr_dir: str = "long",
    basket_pairs: Sequence[str] | None = None,
    basket_topk: int = 3,
    use_net_hedge: bool = True,
    max_net_vega_usd: float | None = None,
    target_ann_vol_pct: float | None = None,
    max_drawdown_stop_pct: float | None = None,
    book_legs: Sequence[Mapping[str, Any]] | None = None,
    bundles: Mapping[str, Any] | None = None,
) -> Any:
    """Build an ``FXVolPortfolioConfig`` using exact backend preset constructors."""
    from src.backtest.fx_vol_portfolio_engine import (
        FXVolPortfolioConfig,
        FXVolPortfolioLeg,
        build_pair_rv_config,
        build_triangle_dispersion_config,
        build_vrp_basket_config,
    )
    from src.analytics.engines.fx_vol_screener_engine import DEFAULT_FX_TRIANGLES

    mode = str(port_mode or "single_pair").strip().lower()
    common_kw: dict[str, Any] = {
        "notional_usd": float(cfg_dict.get("notional_usd", 10_000_000.0)),
        "hold_mode": str(cfg_dict.get("hold_mode", "expiry")),
        "hold_days": int(cfg_dict.get("hold_days", 21)),
        "hedge_band": float(cfg_dict.get("hedge_band", 0.05)),
        "ww_risk_aversion": float(cfg_dict.get("ww_risk_aversion", 1.0)),
        "vol_tc_pts": float(cfg_dict.get("vol_tc_pts", 0.15)),
        "spot_tc_bps": float(cfg_dict.get("spot_tc_bps", 1.0)),
        "strict_cut": bool(cfg_dict.get("strict_cut", False)),
        "use_asia_bfix": bool(cfg_dict.get("use_asia_bfix", False)),
        "bfix_cut": cfg_dict.get("bfix_cut"),
        "use_bfix_tn_funding": bool(cfg_dict.get("use_bfix_tn_funding", False)),
        "dynamic_tc_regime": bool(cfg_dict.get("dynamic_tc_regime", False)),
        "use_variance_calendar": bool(cfg_dict.get("use_variance_calendar", False)),
        "weekend_weight": float(cfg_dict.get("weekend_weight", 0.25)),
        "pricing_mode": str(cfg_dict.get("pricing_mode", "vanna_volga")),
        "vv_attenuation": cfg_dict.get("vv_attenuation", "analytical"),
        "smile_dynamics": str(cfg_dict.get("smile_dynamics", "sticky_delta")),
        "hv_window": int(cfg_dict.get("hv_window", 21)),
        "hv_estimator": str(cfg_dict.get("hv_estimator", "close_to_close")),
        "signal_gate": str(cfg_dict.get("signal_gate", "none")),
        "signal_threshold": float(cfg_dict.get("signal_threshold", 0.0)),
        "max_net_vega_usd": _safe_float(max_net_vega_usd),
        "target_ann_vol_pct": _safe_float(target_ann_vol_pct),
        "max_drawdown_stop_pct": _safe_float(max_drawdown_stop_pct),
        "use_portfolio_net_hedging": bool(use_net_hedge),
        "start_date": cfg_dict.get("start_date"),
        "end_date": cfg_dict.get("end_date"),
        "is_ratio": float(cfg_dict.get("is_ratio", 0.70)),
        "wf_folds": int(cfg_dict.get("wf_folds", 4)),
        "wf_mode": str(cfg_dict.get("wf_mode", "expanding")),
    }
    pair = _clean_pair(cfg_dict.get("pair"))
    struct = str(cfg_dict.get("structure") or "ATM Straddle")
    tenor = str(cfg_dict.get("tenor") or "1M")
    delta_hedge = str(cfg_dict.get("delta_hedge") or "daily")
    val_cut = str(cfg_dict.get("val_cut") or "BGN")
    target_vega = float(cfg_dict.get("target_vega_usd", 25_000.0))
    sz_mode = str(cfg_dict.get("sizing_mode") or "constant_vega")
    if mode != "single_pair" and sz_mode == "fixed_notional":
        sz_mode = "constant_vega"

    if mode == "pair_rv":
        sp = _clean_pair(short_pair, "EURUSD")
        if sp == pair:
            sp = "EURUSD" if pair != "EURUSD" else "USDJPY"
        return build_pair_rv_config(
            pair, sp, structure=struct, tenor=tenor, sizing_mode=sz_mode,
            target_vega_usd=target_vega, delta_hedge=delta_hedge, val_cut=val_cut, **common_kw,
        )

    if mode == "vrp_basket":
        pairs_clean = list(dict.fromkeys([_clean_pair(x) for x in (basket_pairs or ()) if x]))
        if len(pairs_clean) < 2:
            pairs_clean = ["EURUSD", "USDJPY", "USDCNH", "AUDUSD", "GBPUSD", "USDKRW"]
        k_val = max(1, int(basket_topk or 3))
        return build_vrp_basket_config(
            pairs_clean, bundles=bundles, top_k=k_val, bottom_k=k_val,
            tenor=tenor, structure=struct, sizing_mode=sz_mode,
            target_vega_usd=target_vega, delta_hedge=delta_hedge, val_cut=val_cut, **common_kw,
        )

    if mode == "triangle_dispersion":
        tri_lookup = {c: (l1, l2) for c, l1, l2 in DEFAULT_FX_TRIANGLES}
        cross = _clean_pair(tri_cross, "AUDJPY")
        leg1, leg2 = tri_lookup.get(cross, ("AUDUSD", "USDJPY"))
        c_dir = "short" if str(tri_corr_dir or "long").lower() == "short" else "long"
        return build_triangle_dispersion_config(
            cross=cross, leg1=leg1, leg2=leg2, structure=struct, tenor=tenor,
            sizing_mode=sz_mode, target_vega_usd=target_vega, cross_direction=c_dir,
            delta_hedge=delta_hedge, val_cut=val_cut, **common_kw,
        )

    if mode == "custom_book":
        legs_obj: list[FXVolPortfolioLeg] = []
        if book_legs:
            for idx, item in enumerate(book_legs, 1):
                legs_obj.append(FXVolPortfolioLeg(
                    pair=_clean_pair(item.get("pair") or pair),
                    structure=str(item.get("structure") or struct),
                    direction=str(item.get("direction") or cfg_dict.get("direction", "long")),
                    tenor=str(item.get("tenor") or tenor),
                    weight=float(item.get("weight") or 1.0),
                    custom_legs=item.get("custom_legs"),
                    leg_id=str(item.get("leg_id") or f"BOOK_{idx}_{_clean_pair(item.get('pair') or pair)}"),
                ))
        elif cfg_dict.get("custom_legs"):
            legs_obj.append(FXVolPortfolioLeg(
                pair=pair, structure="Custom", custom_legs=cfg_dict.get("custom_legs"),
                direction=str(cfg_dict.get("direction", "long")), tenor=tenor, weight=1.0,
                leg_id=f"CUSTOM_{pair}",
            ))
        else:
            pairs_clean = list(dict.fromkeys([_clean_pair(x) for x in (basket_pairs or (pair,)) if x]))[:4]
            for idx, px in enumerate(pairs_clean, 1):
                legs_obj.append(FXVolPortfolioLeg(
                    pair=px, structure=struct, direction=str(cfg_dict.get("direction", "long")),
                    tenor=tenor, weight=1.0 / max(1, len(pairs_clean)), leg_id=f"LEG{idx}_{px}",
                ))
        return FXVolPortfolioConfig(
            legs=legs_obj, mode="custom_book", sizing_mode=sz_mode,
            target_vega_usd=target_vega, delta_hedge=delta_hedge, val_cut=val_cut, **common_kw,
        )

    # Default: single_pair wrapped cleanly as 1-leg portfolio config (e.g. for nested WF)
    return FXVolPortfolioConfig(
        legs=[FXVolPortfolioLeg(
            pair=pair, structure=struct, custom_legs=cfg_dict.get("custom_legs"),
            direction=str(cfg_dict.get("direction", "long")), tenor=tenor, weight=1.0,
        )],
        mode="single_pair", sizing_mode=str(cfg_dict.get("sizing_mode") or "fixed_notional"),
        target_vega_usd=target_vega, delta_hedge=delta_hedge, val_cut=val_cut, **common_kw,
    )


def _load_portfolio_bundles(
    pairs: Sequence[str], cfg_dict: Mapping[str, Any],
) -> dict[str, Any]:
    from src.data.fx_vol_surface_loader import load_fx_vol_surface_history

    out: dict[str, Any] = {}
    for raw_p in dict.fromkeys(_clean_pair(p) for p in pairs if p):
        out[raw_p] = load_fx_vol_surface_history(
            pair=raw_p,
            start_date=cfg_dict.get("start_date"),
            end_date=cfg_dict.get("end_date"),
            use_asia_bfix=bool(cfg_dict.get("use_asia_bfix", False)),
            bfix_cut=cfg_dict.get("bfix_cut"),
            val_cut=str(cfg_dict.get("val_cut", "BGN")),
            strict_cut=bool(cfg_dict.get("strict_cut", False)),
        )
    return out


def _run_panel_backtest(
    cfg_dict: dict[str, Any],
    *,
    port_mode: str = "single_pair",
    short_pair: str = "EURUSD",
    tri_cross: str = "AUDJPY",
    tri_corr_dir: str = "long",
    basket_pairs: Sequence[str] | None = None,
    basket_topk: int = 3,
    use_net_hedge: bool = True,
    max_net_vega_usd: float | None = None,
    target_ann_vol_pct: float | None = None,
    max_drawdown_stop_pct: float | None = None,
    use_nested_wf: bool = False,
    book_legs: Sequence[Mapping[str, Any]] | None = None,
    bundles: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Execute single-pair or portfolio backtest (+ optional nested WF) and serialize strictly."""
    from src.backtest.fx_vol_backtest_engine import FXVolBacktestConfig, run_fx_vol_backtest
    from src.backtest.fx_vol_portfolio_engine import run_fx_vol_portfolio_backtest, run_nested_walk_forward

    mode = str(port_mode or "single_pair").strip().lower()
    cfg_meta = dict(cfg_dict)
    cfg_meta.update({
        "port_mode": mode,
        "short_pair": short_pair,
        "tri_cross": tri_cross,
        "use_net_hedge": bool(use_net_hedge),
        "use_nested_wf": bool(use_nested_wf),
    })

    if mode == "single_pair" and not any(_safe_float(x) is not None for x in (max_net_vega_usd, target_ann_vol_pct, max_drawdown_stop_pct)):
        sp_bundle = bundles.get(_clean_pair(cfg_dict.get("pair"))) if isinstance(bundles, Mapping) else None
        sp_res = run_fx_vol_backtest(FXVolBacktestConfig(**cfg_dict), bundle=sp_bundle)
        nested_wf = None
        if use_nested_wf and sp_res.data_status != "UNAVAILABLE":
            p_cfg = _build_portfolio_config(cfg_dict, port_mode="single_pair", use_net_hedge=use_net_hedge)
            b_map = bundles or _load_portfolio_bundles([cfg_dict["pair"]], cfg_dict)
            grid = (
                [{"signal_threshold": thr} for thr in (-1.0, -0.5, 0.0, 0.5, 1.0)]
                if cfg_dict.get("signal_gate", "none") != "none"
                else [{"tenor": cfg_dict.get("tenor", "1M"), "hedge_band": hb} for hb in (0.02, 0.05, 0.10)]
            )
            nested_wf = run_nested_walk_forward(p_cfg, b_map, grid, wf_folds=int(cfg_dict.get("wf_folds", 4)), wf_mode=str(cfg_dict.get("wf_mode", "expanding")))
        return _serialize_backtest_result(sp_res, cfg_meta, nested_wf=nested_wf)

    # Multi-pair / overlay portfolio path
    pre_bundles = dict(bundles) if isinstance(bundles, Mapping) else None
    if mode == "vrp_basket" and pre_bundles is None:
        seed_pairs = list(dict.fromkeys([_clean_pair(x) for x in (basket_pairs or ()) if x])) or [
            "EURUSD", "USDJPY", "USDCNH", "AUDUSD", "GBPUSD", "USDKRW",
        ]
        pre_bundles = _load_portfolio_bundles(seed_pairs, cfg_dict)

    p_cfg = _build_portfolio_config(
        cfg_dict, port_mode=mode, short_pair=short_pair, tri_cross=tri_cross,
        tri_corr_dir=tri_corr_dir, basket_pairs=basket_pairs, basket_topk=basket_topk,
        use_net_hedge=use_net_hedge, max_net_vega_usd=max_net_vega_usd,
        target_ann_vol_pct=target_ann_vol_pct, max_drawdown_stop_pct=max_drawdown_stop_pct,
        book_legs=book_legs, bundles=pre_bundles,
    )
    leg_pairs = list(dict.fromkeys(l.pair for l in p_cfg.legs))
    if pre_bundles is None:
        pre_bundles = _load_portfolio_bundles(leg_pairs, cfg_dict)
    else:
        missing = [lp for lp in leg_pairs if lp not in pre_bundles]
        if missing:
            pre_bundles.update(_load_portfolio_bundles(missing, cfg_dict))

    p_res = run_fx_vol_portfolio_backtest(p_cfg, bundles=pre_bundles)
    nested_wf = None
    if use_nested_wf and p_res.data_status != "UNAVAILABLE":
        grid = (
            [{"signal_threshold": thr} for thr in (-1.0, -0.5, 0.0, 0.5, 1.0)]
            if p_cfg.signal_gate != "none"
            else [{"hedge_band": hb} for hb in (0.02, 0.05, 0.10)]
        )
        nested_wf = run_nested_walk_forward(p_cfg, pre_bundles, grid, wf_folds=p_cfg.wf_folds, wf_mode=p_cfg.wf_mode)
    return _serialize_backtest_result(p_res, cfg_meta, nested_wf=nested_wf)


def _execute_sweep_payload(cfg_dict: dict[str, Any], x_param: str, x_vals: list[Any], y_param: str, y_vals: list[Any], metric: str) -> dict[str, Any]:
    """Pure synchronous sweep helper invoked inside background worker or unit tests."""
    from src.backtest.fx_vol_backtest_engine import FXVolBacktestConfig
    from src.backtest.fx_vol_sweep import run_fx_vol_param_sweep
    from src.data.fx_vol_surface_loader import load_fx_vol_surface_history

    bt_fields = {k for k in FXVolBacktestConfig.__dataclass_fields__}
    clean_cfg = {k: v for k, v in cfg_dict.items() if k in bt_fields}
    cfg = FXVolBacktestConfig(**clean_cfg)
    bundle = load_fx_vol_surface_history(
        cfg.pair, start_date=cfg.start_date, end_date=cfg.end_date,
        use_asia_bfix=cfg.use_asia_bfix, bfix_cut=cfg.bfix_cut,
        val_cut=cfg.val_cut, strict_cut=cfg.strict_cut,
    )
    res = run_fx_vol_param_sweep(
        cfg, bundle, x_param=x_param, x_values=x_vals,
        y_param=y_param, y_values=y_vals, metric=metric or "sharpe", n_jobs=1,
    )
    return _serialize_sweep_result(res, clean_cfg)


def _run_sweep_worker(job_id: str, cfg_dict: dict[str, Any], x_param: str, x_vals: list[Any], y_param: str, y_vals: list[Any], metric: str) -> None:
    cache = _get_sweep_cache()
    key = f"fxv_sweep:{job_id}"
    try:
        payload = _execute_sweep_payload(cfg_dict, x_param, x_vals, y_param, y_vals, metric)
        cache.set(key, {"state": "done", "payload": payload}, expire=_SWEEP_CACHE_TTL_SEC)
    except Exception as exc:
        logger.warning("FX vol 2D sweep job %s failed: %s", job_id, exc)
        cache.set(key, {"state": "error", "error": str(exc)}, expire=_SWEEP_CACHE_TTL_SEC)


# ---------------------------------------------------------------------------
# Upgrade 2 / 3 / 4 Pure Helpers (JSON-Safe, Tested Directly & via Callbacks)
# ---------------------------------------------------------------------------

def _build_pinned_run_entry(bt_payload: Mapping[str, Any]) -> dict[str, Any] | None:
    daily = bt_payload.get("daily") or []
    if not daily:
        return None
    cfg = bt_payload.get("config") or {}
    mf = bt_payload.get("metrics_full") or {}
    mo = bt_payload.get("metrics_oos") or {}
    mode = str(cfg.get("port_mode") or (bt_payload.get("provenance") or {}).get("mode") or "single_pair")
    if mode == "pair_rv":
        tag = f"PairRV:{cfg.get('pair','')}/{cfg.get('short_pair','')}"
    elif mode == "vrp_basket":
        tag = f"VRPBasket:{cfg.get('tenor','1M')}"
    elif mode == "triangle_dispersion":
        tag = f"TriDisp:{cfg.get('tri_cross','AUDJPY')}"
    elif mode == "custom_book":
        tag = f"CustomBook:{cfg.get('tenor','1M')}"
    else:
        tag = f"{cfg.get('pair','FX')} {cfg.get('direction','long')} {cfg.get('tenor','1M')} {cfg.get('structure','Straddle')}"
    cut = str(cfg.get("val_cut") or "BGN")
    pmode = "BS" if str(cfg.get("pricing_mode")) == "bs_flat" else "VV"
    label = f"{tag} [{cut}/{pmode}]"

    dates: list[str] = []
    eq_pct: list[float | None] = []
    dd_pct: list[float | None] = []
    for row in daily:
        dates.append(str(row.get("date") or ""))
        eq_pct.append(_safe_float(_pick(row, "equity_pct", "equity_curve")))
        dd_pct.append(_safe_float(row.get("drawdown_pct")))

    # Normalize starting equity_pct cleanly to 0.0%
    first_valid = next((v for v in eq_pct if v is not None), 0.0)
    norm_eq = [round(v - first_valid, 4) if v is not None else None for v in eq_pct]

    metrics = {
        "ann_return_pct": _safe_float(_pick(mf, "ann_return_pct", "ann_return")),
        "ann_vol_pct": _safe_float(_pick(mf, "ann_vol_pct", "ann_vol")),
        "sharpe": _safe_float(mf.get("sharpe")),
        "sortino": _safe_float(mf.get("sortino")),
        "calmar": _safe_float(mf.get("calmar")),
        "max_dd_pct": _safe_float(_pick(mf, "max_dd_pct", "max_drawdown_pct", "max_dd")),
        "be_beat_rate_pct": _safe_float(mf.get("be_beat_rate_pct")),
        "oos_sharpe": _safe_float(mo.get("sharpe")),
        "netting_tc_saved_usd": _safe_float(mf.get("netting_tc_saved_usd")),
    }
    return _sanitize_json_obj({
        "run_id": uuid.uuid4().hex[:10],
        "label": label,
        "dates": dates,
        "equity_pct": norm_eq,
        "drawdown_pct": dd_pct,
        "metrics": metrics,
    })


def pin_run_to_history(
    current_pins: Sequence[Mapping[str, Any]] | None,
    bt_payload: Mapping[str, Any] | None,
    *,
    max_pins: int = _MAX_PINNED_RUNS,
) -> list[dict[str, Any]]:
    """Append a normalized run summary into pinned session store (max 4, strict JSON)."""
    pins = [dict(x) for x in (current_pins or []) if isinstance(x, Mapping)]
    if not bt_payload:
        return pins[-max_pins:]
    entry = _build_pinned_run_entry(bt_payload)
    if entry is None:
        return pins[-max_pins:]
    pins.append(entry)
    return pins[-max(1, int(max_pins)):]


def build_comparison_overlay(pinned_runs: Sequence[Mapping[str, Any]] | None, prefix: str) -> html.Div:
    """Render normalized multi-run overlay chart + comparison KPI table."""
    pins = [dict(x) for x in (pinned_runs or []) if isinstance(x, Mapping)]
    if not pins:
        return html.Div([
            _status_alert("READY", "No pinned runs yet. Run a strategy/portfolio and click 'Pin Current Run' (up to 4 runs)."),
            dcc.Graph(figure=_empty_figure("Multi-Run Normalized Return & Drawdown Overlay", height=380)),
        ])

    fig = make_subplots(
        rows=2, cols=1, shared_xaxes=True, row_heights=[0.68, 0.32], vertical_spacing=0.07,
        subplot_titles=("Pinned Runs — Normalized Cumulative Return (%)", "Drawdown Comparison (%)"),
    )
    table_rows: list[dict[str, Any]] = []
    for idx, run in enumerate(pins[:_MAX_PINNED_RUNS]):
        clr = _PIN_COLORS[idx % len(_PIN_COLORS)]
        lbl = str(run.get("label") or f"Run {idx + 1}")
        dates = pd.to_datetime(run.get("dates") or [], errors="coerce")
        eq = run.get("equity_pct") or []
        dd = run.get("drawdown_pct") or []
        fig.add_trace(go.Scatter(x=dates, y=eq, name=lbl, line=dict(color=clr, width=2.0)), row=1, col=1)
        if dd:
            fig.add_trace(go.Scatter(x=dates, y=dd, name=f"{lbl} DD", line=dict(color=clr, width=1.3, dash="dot"), showlegend=False), row=2, col=1)
        m = run.get("metrics") or {}
        table_rows.append({
            "Run": lbl,
            "Ann Ret (%)": _safe_float(m.get("ann_return_pct")),
            "Vol (%)": _safe_float(m.get("ann_vol_pct")),
            "Sharpe": _safe_float(m.get("sharpe")),
            "Sortino": _safe_float(m.get("sortino")),
            "Calmar": _safe_float(m.get("calmar")),
            "Max DD (%)": _safe_float(m.get("max_dd_pct")),
            "BE Beat (%)": _safe_float(m.get("be_beat_rate_pct")),
            "OOS Sharpe": _safe_float(m.get("oos_sharpe")),
            "TC Saved ($)": _safe_float(m.get("netting_tc_saved_usd")),
        })

    apply_plotly_theme(fig)
    fig.update_layout(height=440, legend=dict(orientation="h", y=1.10, x=0), margin=dict(l=48, r=20, t=55, b=30))
    comp_df = pd.DataFrame(table_rows)
    grid = create_ag_grid(
        comp_df, id=f"{prefix}-compare-grid", title=f"Pinned Strategy Comparison ({len(pins)}/{_MAX_PINNED_RUNS})",
        auto_height=True, pagination=False, floating_filter=False, pin_left=("Run",),
        csv_filename="fx_vol_pinned_comparison.csv",
    )
    return html.Div([
        _status_alert("VALID" if len(pins) >= 2 else "DEGRADED", f"Comparing {len(pins)}/{_MAX_PINNED_RUNS} pinned runs."),
        dcc.Graph(figure=fig, className="mb-3"),
        grid,
    ])


def build_sweep_cell_drilldown(
    sweep_payload: Mapping[str, Any] | None,
    x_val: Any,
    y_val: Any,
    prefix: str,
    *,
    source_graph: str = "IS Heatmap",
    precomputed_res: Any | None = None,
    bundle: Any | None = None,
) -> tuple[html.Div, dict[str, Any] | None]:
    """Reconstruct full single-cell result via ``reconstruct_cell_result`` & render drilldown."""
    if not isinstance(sweep_payload, Mapping) or not sweep_payload:
        return html.Div(), None
    xp = str(sweep_payload.get("x_param") or "")
    yp = str(sweep_payload.get("y_param") or "")
    xv_s, yv_s = str(x_val), str(y_val)
    cell = next(
        (c for c in (sweep_payload.get("cells") or []) if str(c.get("x")) == xv_s and str(c.get("y")) == yv_s),
        None,
    )
    if not xp or not yp:
        return html.Div(f"Clicked cell: {xv_s}, {yv_s}"), None

    from src.backtest.fx_vol_backtest_engine import FXVolBacktestConfig
    from src.backtest.fx_vol_sweep import reconstruct_cell_result

    raw_cfg = dict(sweep_payload.get("config") or {})
    bt_fields = set(FXVolBacktestConfig.__dataclass_fields__.keys())
    clean_cfg = {k: v for k, v in raw_cfg.items() if k in bt_fields}
    base_cfg = FXVolBacktestConfig(**clean_cfg) if clean_cfg else FXVolBacktestConfig()

    if precomputed_res is not None:
        cell_res = precomputed_res
    else:
        cell_res = reconstruct_cell_result(base_cfg, bundle, xp, x_val, yp, y_val, run_wf=True)

    cell_cfg_dict = _sanitize_json_obj(asdict(base_cfg))
    cell_cfg_dict[xp] = _sanitize_json_obj(x_val)
    cell_cfg_dict[yp] = _sanitize_json_obj(y_val)
    cell_payload = _serialize_backtest_result(cell_res, cell_cfg_dict)

    banner_txt = f"Showing Sweep Cell: {xp}={xv_s}, {yp}={yv_s} ({source_graph})"
    if cell:
        banner_txt += (
            f" | IS={_fmt_num(_pick(cell, 'is_metric', 'is_sharpe'))}"
            f" | OOS={_fmt_num(_pick(cell, 'oos_metric', 'oos_sharpe'))}"
            f" | p={_fmt_num(cell.get('p_value'), '', 4)}"
            f" | BH-FDR q={_fmt_num(cell.get('q_value'), '', 4)}"
        )
    header = dbc.Alert(banner_txt, color="info", className="py-2 px-3 mb-2 fw-bold small")
    kpis = _render_kpi_cards(cell_payload.get("metrics_full") or {}, cell_payload.get("metrics_is") or {}, cell_payload.get("metrics_oos") or {})

    ddf = pd.DataFrame(cell_payload.get("daily") or [])
    tdf = pd.DataFrame(cell_payload.get("trades") or [])
    fig_eq = _build_equity_dd_fig(ddf, clean_cfg.get("event_types")) if not ddf.empty else _empty_figure("Sweep Cell Equity", "No daily rows for selected cell.")

    fig_grk = _empty_figure("Sweep Cell Greeks Attribution Summary", "No daily Greeks rows.", 250)
    if not ddf.empty:
        g_names, g_vals, g_clrs = [], [], []
        for col, lbl, clr in _GREEK_PALETTE:
            if col in ddf.columns:
                g_names.append(lbl)
                g_vals.append(float(pd.to_numeric(ddf[col], errors="coerce").fillna(0.0).sum()))
                g_clrs.append(clr)
        if g_names:
            fig_grk = go.Figure(go.Bar(x=g_names, y=g_vals, marker_color=g_clrs))
            apply_plotly_theme(fig_grk)
            fig_grk.update_layout(title="Cell Cumulative Greeks Attribution (USD)", yaxis_title="USD", height=250)

    blotter = create_ag_grid(
        tdf, id=f"{prefix}-sweep-cell-trades-grid",
        title=f"Sweep Cell Blotter ({xp}={xv_s}, {yp}={yv_s})",
        height=260, page_size=10, pnl_cols=("net_pnl_pct", "net_pnl_usd"),
        csv_filename=f"sweep_cell_{xp}_{xv_s}_{yp}_{yv_s}.csv",
    )
    detail = html.Div([
        header, kpis,
        dbc.Row([dbc.Col(dcc.Graph(figure=fig_eq), md=7), dbc.Col(dcc.Graph(figure=fig_grk), md=5)], className="g-2 mb-2"),
        blotter,
    ], className="mt-2 p-2 border border-info rounded")
    return detail, cell_payload


def _parse_strike_barrier_levels(trade_meta: Mapping[str, Any] | None, spot_ref: float) -> list[tuple[str, float, str, str]]:
    """Extract plottable strike / barrier horizontal levels from trade blotter metadata."""
    if not isinstance(trade_meta, Mapping):
        return []
    levels: list[tuple[str, float, str, str]] = []
    seen_vals: list[float] = []

    def _add(label: str, val: float | None, color: str, dash: str) -> None:
        if val is None or not math.isfinite(val) or val <= 0.0:
            return
        if spot_ref > 0.0 and not (0.25 * spot_ref <= val <= 4.0 * spot_ref):
            return
        if any(abs(val - s) <= max(1e-6, 1e-4 * val) for s in seen_vals):
            return
        seen_vals.append(val)
        levels.append((label, float(val), color, dash))

    raw = str(trade_meta.get("strikes") or "").strip()
    if raw:
        # Double barrier bracket e.g. DNT[147.00..153.00]
        m_br = re.search(r"\[([0-9]+(?:\.[0-9]+)?)\.\.([0-9]+(?:\.[0-9]+)?)\]", raw)
        if m_br:
            _add(f"Lower Barrier {m_br.group(1)}", float(m_br.group(1)), "#ff6b6b", "dash")
            _add(f"Upper Barrier {m_br.group(2)}", float(m_br.group(2)), "#ff6b6b", "dash")
        for m_ki in re.finditer(r"KI=([0-9]+(?:\.[0-9]+)?)", raw):
            _add(f"KI Barrier {m_ki.group(1)}", float(m_ki.group(1)), "#ffbe0b", "dash")
        for m_ko in re.finditer(r"KO=([0-9]+(?:\.[0-9]+)?)", raw):
            _add(f"KO Barrier {m_ko.group(1)}", float(m_ko.group(1)), "#ff5252", "dash")
        for tok in raw.split():
            if "/" in tok and "KI=" not in tok:
                parts = tok.split("/")
                if ":" in parts[0]:
                    s_num = _safe_float(parts[0].split(":")[-1])
                    _add(f"Strike {parts[0]}", s_num, "#00e676", "dot")
                b_num = _safe_float(parts[-1])
                _add(f"Barrier {parts[-1]}", b_num, "#ff5252", "dash")
            elif ":" in tok:
                pfx, val_s = tok.split(":", 1)
                num = _safe_float(val_s)
                if pfx.upper() in ("OT", "NT"):
                    _add(f"{pfx.upper()} Barrier {val_s}", num, "#ff5252", "dash")
                elif pfx.upper() in ("C", "P", "FWD"):
                    _add(f"Strike {tok}", num, "#00e676", "dot")

    atm_k = _safe_float(trade_meta.get("atm_strike"))
    if atm_k is not None:
        _add(f"ATM Strike {atm_k:.4f}", atm_k, "#00e676", "dot")
    return levels


def _build_trade_replay_figure(path_rows: Sequence[Mapping[str, Any]], trade_meta: Mapping[str, Any] | None = None) -> go.Figure:
    """Render 3-panel Single-Trade Lifecycle Replay figure from ``result.trade_paths``."""
    pdf = pd.DataFrame(list(path_rows or []))
    if pdf.empty or "date" not in pdf.columns:
        return _empty_figure("Single-Trade Lifecycle Replay", "Select a trade row from the blotter to replay spot, survival & Greeks.", 540)

    dates = pd.to_datetime(pdf["date"], errors="coerce")
    spot = pd.to_numeric(pdf.get("spot"), errors="coerce")
    high = pd.to_numeric(pdf.get("high"), errors="coerce") if "high" in pdf.columns else pd.Series(np.nan, index=pdf.index)
    low = pd.to_numeric(pdf.get("low"), errors="coerce") if "low" in pdf.columns else pd.Series(np.nan, index=pdf.index)
    surv = pd.to_numeric(pdf.get("survival_weight"), errors="coerce") if "survival_weight" in pdf.columns else pd.Series(1.0, index=pdf.index)
    iv_pct = pd.to_numeric(pdf.get("iv_atm"), errors="coerce") * 100.0

    fig = make_subplots(
        rows=3, cols=1, shared_xaxes=True,
        row_heights=[0.38, 0.28, 0.34], vertical_spacing=0.07,
        specs=[[{"secondary_y": False}], [{"secondary_y": True}], [{"secondary_y": True}]],
        subplot_titles=(
            "1. Spot Trajectory, Strikes / Barriers & Entry/Exit",
            "2. Cumulative Brownian-Bridge / OHLC Survival Weight & ATM IV (%)",
            "3. Per-Bar Greeks Attribution & Cumulative Trade PnL (USD)",
        ),
    )

    # Panel 1: OHLC band (when available) + Spot + Strikes/Barriers + Entry/Exit markers
    has_band = bool(((high - low) > 1e-12).any())
    if has_band:
        fig.add_trace(go.Scatter(x=dates, y=high, mode="lines", line=dict(width=0), showlegend=False, hoverinfo="skip"), row=1, col=1)
        fig.add_trace(go.Scatter(x=dates, y=low, mode="lines", line=dict(width=0), fill="tonexty", fillcolor="rgba(56,189,248,0.14)", name="Bar High/Low"), row=1, col=1)
    fig.add_trace(go.Scatter(x=dates, y=spot, name="Spot", line=dict(color="#00d4ff", width=2.2)), row=1, col=1)

    valid_spot = spot.dropna()
    spot_ref = float(valid_spot.iloc[0]) if not valid_spot.empty else 0.0
    for lbl, lvl, clr, dash in _parse_strike_barrier_levels(trade_meta, spot_ref):
        fig.add_hline(y=lvl, line_dash=dash, line_color=clr, annotation_text=lbl, annotation_position="top right", row=1, col=1)

    if not valid_spot.empty:
        fig.add_trace(go.Scatter(
            x=[dates.iloc[0]], y=[float(valid_spot.iloc[0])], mode="markers+text", text=["ENTRY"], textposition="top center",
            marker=dict(symbol="triangle-up", size=11, color="#00e676"), name="Entry",
        ), row=1, col=1)
        fig.add_trace(go.Scatter(
            x=[dates.iloc[-1]], y=[float(valid_spot.iloc[-1])], mode="markers+text", text=["EXIT"], textposition="bottom center",
            marker=dict(symbol="triangle-down", size=11, color="#ff6b6b"), name="Exit",
        ), row=1, col=1)

    # Panel 2: Survival weight + IV ATM
    fig.add_trace(go.Scatter(
        x=dates, y=surv, name="Survival Weight", fill="tozeroy",
        fillcolor="rgba(0,230,118,0.18)", line=dict(color="#00e676", width=2.0),
    ), row=2, col=1, secondary_y=False)
    if iv_pct.notna().any():
        fig.add_trace(go.Scatter(
            x=dates, y=iv_pct, name="ATM IV (%)", line=dict(color="#a78bfa", width=1.8, dash="dot"),
        ), row=2, col=1, secondary_y=True)
    fig.update_yaxes(range=[0.0, 1.08], title_text="Survival", row=2, col=1, secondary_y=False)
    fig.update_yaxes(title_text="ATM IV (%)", row=2, col=1, secondary_y=True)

    # Panel 3: Per-bar Greeks attribution + Cum PnL USD
    for col, lbl, clr in _GREEK_PALETTE:
        if col in pdf.columns:
            fig.add_trace(go.Bar(
                x=dates, y=pd.to_numeric(pdf[col], errors="coerce").fillna(0.0),
                name=lbl, marker_color=clr,
            ), row=3, col=1, secondary_y=False)
    if "cum_pnl_usd" in pdf.columns:
        fig.add_trace(go.Scatter(
            x=dates, y=pd.to_numeric(pdf["cum_pnl_usd"], errors="coerce"),
            name="Cum PnL (USD)", line=dict(color="#00f5d4", width=2.4),
        ), row=3, col=1, secondary_y=True)

    meta_pair = (trade_meta or {}).get("pair", "")
    meta_struct = (trade_meta or {}).get("structure", "")
    meta_cid = (trade_meta or {}).get("cohort_id", "")
    meta_pnl = _fmt_num((trade_meta or {}).get("net_pnl_usd"), " USD", 0, True)
    apply_plotly_theme(fig)
    fig.update_layout(
        title=f"Trade Replay #{meta_cid}: {meta_pair} {meta_struct} (Net PnL: {meta_pnl})",
        barmode="relative", height=620,
        legend=dict(orientation="h", y=1.06, x=0),
        margin=dict(l=52, r=52, t=72, b=32),
    )
    return fig


def _build_trade_replay_view(bt_payload: Mapping[str, Any] | None, selected_cid: Any) -> html.Div:
    if not isinstance(bt_payload, Mapping) or not (bt_payload.get("trade_paths") or {}):
        return html.Div([
            _status_alert("READY", "Run a backtest with trades to inspect bar-by-bar spot, barrier survival, and Greeks attribution."),
            dcc.Graph(figure=_empty_figure("Single-Trade Lifecycle Replay", "No trade paths available.", 460)),
        ])
    paths = bt_payload.get("trade_paths") or {}
    trades = bt_payload.get("trades") or []
    cid_str = str(selected_cid) if selected_cid not in (None, "") else next(iter(paths.keys()))
    if cid_str not in paths:
        cid_str = next(iter(paths.keys()))
    trade_meta = next((t for t in trades if str(t.get("cohort_id")) == cid_str), {"cohort_id": cid_str})
    fig = _build_trade_replay_figure(paths.get(cid_str) or [], trade_meta)
    summary = (
        f"Trade #{cid_str} | {trade_meta.get('pair', 'FX')} {str(trade_meta.get('direction', '')).upper()} "
        f"{trade_meta.get('tenor', '')} {trade_meta.get('structure', '')} | "
        f"{trade_meta.get('entry_date', '')} → {trade_meta.get('exit_date', '')} | "
        f"Survival: {_fmt_num(trade_meta.get('survival_weight'), '', 3)} | "
        f"Net PnL: {_fmt_num(trade_meta.get('net_pnl_usd'), ' USD', 0, True)}"
    )
    return html.Div([
        _status_alert(bt_payload.get("data_status", "VALID"), summary),
        dcc.Graph(figure=fig),
    ])


# ---------------------------------------------------------------------------
# Sub-View Renderers (strictly zero-mock, modular)
# ---------------------------------------------------------------------------

def _render_kpi_cards(mf: Mapping[str, Any], mi: Mapping[str, Any], mo: Mapping[str, Any]) -> dbc.Row:
    cards = [
        ("Sharpe (Full | IS | OOS)", f"{_fmt_num(_pick(mf, 'sharpe'))} | {_fmt_num(_pick(mi, 'sharpe'))} | {_fmt_num(_pick(mo, 'sharpe'))}", "#00d4ff"),
        ("Ann. Return / Vol", f"{_fmt_num(_pick(mf, 'ann_return_pct', 'ann_return'), '%', 2, True)} / {_fmt_num(_pick(mf, 'ann_vol_pct', 'ann_vol'), '%', 2)}", "#00f5d4"),
        ("Sortino / Calmar", f"{_fmt_num(_pick(mf, 'sortino'))} / {_fmt_num(_pick(mf, 'calmar'))}", "#6ea8fe"),
        ("Max DD (Full / OOS)", f"{_fmt_num(_pick(mf, 'max_dd_pct', 'max_drawdown_pct', 'max_dd'), '%')} / {_fmt_num(_pick(mo, 'max_dd_pct', 'max_drawdown_pct', 'max_dd'), '%')}", "#ff6b6b"),
        ("BE Beat % / Rz÷BE", f"{_fmt_num(_pick(mf, 'be_beat_rate_pct'), '%', 1)} / {_fmt_num(_pick(mf, 'avg_realized_to_be', 'avg_realized_to_be_ratio', 'avg_realized_be_ratio'), 'x')}", "#ffbe0b"),
        ("TC Drag / Trades", f"{_fmt_num(_pick(mf, 'tc_drag_pct', 'tc_drag_usd', 'tc_drag'), '%', 2)} / {int(_pick(mf, 'trade_count', 'n_trades', default=0) or 0)}", "#c9d1d9"),
        ("OOS/IS Decay / DSR", f"{_fmt_num(_pick(mf, 'oos_is_sharpe_decay', 'oos_is_decay'), 'x')} / {_fmt_num(_pick(mf, 'dsr', 'deflated_sharpe'))}", "#a78bfa"),
    ]
    cols = [
        dbc.Col(
            dbc.Card(dbc.CardBody([
                html.Div(lbl, className="text-muted", style={"fontSize": "10px", "textTransform": "uppercase"}),
                html.Div(val, className="fw-bold", style={"fontSize": "13px", "color": col, "fontFamily": "var(--font-data, monospace)"}),
            ], className="py-2 px-2"), className="h-100 border-secondary"),
            xs=6, md=True,
        )
        for lbl, val, col in cards
    ]
    return dbc.Row(cols, className="g-2 mb-3")


def _build_screener_scatter(df: pd.DataFrame) -> go.Figure:
    color_map = {
        "CHEAP VOL": "#00e676", "RICH VOL": "#ff5252", "EVENT GAMMA": "#ffbe0b",
        "SKEW EXTREME": "#a78bfa", "NEUTRAL": "#8b949e",
    }
    fig = go.Figure()
    plot_df = df.copy()
    plot_df["x_z"] = pd.to_numeric(plot_df.get("iv_zscore_1y"), errors="coerce")
    plot_df["y_vrp"] = pd.to_numeric(plot_df.get("vrp_pts"), errors="coerce")
    plot_df = plot_df.dropna(subset=["x_z", "y_vrp"])
    if plot_df.empty:
        return _empty_figure("FX Vol Mispricing Map", "No finite IV Z-score / VRP pairs to plot.")
    for label, grp in plot_df.groupby(plot_df.get("signal_label", "NEUTRAL").fillna("NEUTRAL")):
        scores = pd.to_numeric(grp.get("opportunity_score", 1.0), errors="coerce").fillna(1.0).abs()
        sizes = np.clip(10 + scores * 0.25, 10, 32)
        hover = [
            f"<b>{r.get('pair','')}</b> ({r.get('tenor','')})<br>"
            f"IV: {_fmt_num(r.get('iv_pct'),'%')} | HV21: {_fmt_num(r.get('hv21_pct'),'%')}<br>"
            f"VRP: {_fmt_num(r.get('vrp_pts'),' pts',2,True)} | IV Z: {_fmt_num(r.get('iv_zscore_1y'),'',2,True)}<br>"
            f"Straddle BE: {_fmt_num(r.get('straddle_be_pct'),'%')} | Beat: {_fmt_num(r.get('be_beat_rate_pct'),'%',1)}<br>"
            f"Next Event: {r.get('next_event') or 'None'} ({r.get('days_to_event') if r.get('days_to_event') is not None else '—'}d) | Ev IV: {_fmt_num(r.get('event_implied_vol_pct'),'%')}<br>"
            f"Idea: {r.get('suggested_structure') or '—'}"
            for r in grp.to_dict("records")
        ]
        fig.add_trace(go.Scatter(
            x=grp["x_z"], y=grp["y_vrp"], mode="markers+text", name=str(label),
            text=grp.get("pair"), textposition="top center", hovertext=hover, hoverinfo="text",
            marker=dict(size=sizes, color=color_map.get(str(label), "#00d4ff"), line=dict(width=1, color="#0d1117")),
        ))
    fig.add_hline(y=0, line_dash="dot", line_color="#484f58")
    fig.add_vline(x=0, line_dash="dot", line_color="#484f58")
    apply_plotly_theme(fig)
    fig.update_layout(
        title="FX Vol Mispricing Map: VRP (IV − HV21, vol pts) vs 1Y IV Z-Score",
        xaxis_title="1Y IV Z-Score (σ)", yaxis_title="VRP = IV − HV21 (vol pts)",
        height=380, legend=dict(orientation="h", y=1.06, x=0),
    )
    return fig


def _build_screener_view(payload: dict[str, Any] | None, prefix: str) -> html.Div:
    if not payload:
        return html.Div([
            _status_alert("READY", "Click 'Run Screener' to rank FX pairs & XAUUSD by VRP, IV Z-score, skew, breakevens, and next macro catalyst."),
            dcc.Graph(figure=_empty_figure("FX Vol Mispricing Map: VRP (IV − HV21) vs IV 1Y Z-Score")),
        ])
    status = payload.get("data_status", "UNAVAILABLE")
    rows = payload.get("rows") or []
    as_of = payload.get("as_of_date") or "N/A"
    banner = _status_alert(status, f"As-of: {as_of} | Pairs evaluated: {len(rows)}", payload.get("warnings") or [])
    if not rows:
        return html.Div([banner, dcc.Graph(figure=_empty_figure("No Screener Rows Available", "Unified DAO returned insufficient ATM vol / spot history."))])
    df = pd.DataFrame(rows)
    fig = _build_screener_scatter(df)
    table = create_ag_grid(
        df, id=f"{prefix}-screener-grid", title="FX Vol Mispricing & Catalyst Screener",
        height=340, page_size=20, pin_left=("pair",), status_cols=("signal_label", "data_status"),
        pnl_cols=("vrp_pts",), csv_filename="fx_vol_mispricing_screener.csv",
    )
    return html.Div([banner, dcc.Graph(figure=fig, className="mb-3"), table])


def _build_rv_screeners_view(rv_payload: Mapping[str, Any] | None, prefix: str) -> html.Div:
    if not rv_payload:
        return html.Div([_status_alert("READY", "Click 'Run Pair RV' or 'Run Triangle Corr' to screen cross-pair RV & FX correlation dispersion.")])
    pair_rows = rv_payload.get("pair_rv_rows") or []
    tri_rows = rv_payload.get("tri_rv_rows") or []
    blocks: list[Any] = [
        _status_alert(rv_payload.get("data_status", "DEGRADED"), f"RV Screeners ({rv_payload.get('val_cut', 'BGN')}) | Pair RV: {len(pair_rows)} | Triangles: {len(tri_rows)}", rv_payload.get("warnings") or []),
    ]
    if pair_rows:
        blocks.append(create_ag_grid(
            pd.DataFrame(pair_rows), id=f"{prefix}-pair-rv-grid", title="Pair RV VRP Screener (Long Cheap vs Short Rich)",
            height=280, page_size=12, pin_left=("long_pair", "short_pair"), status_cols=("signal_label", "data_status"),
            pnl_cols=("vrp_spread_diff",), csv_filename="fx_vol_pair_rv_screener.csv",
        ))
        blocks.append(html.Div(className="mb-3"))
    if tri_rows:
        blocks.append(create_ag_grid(
            pd.DataFrame(tri_rows), id=f"{prefix}-tri-rv-grid", title="FX Triangle Correlation RV Screener (Implied vs 21D Realized Corr)",
            height=280, page_size=12, pin_left=("triangle",), status_cols=("signal_label", "data_status"),
            pnl_cols=("corr_spread",), csv_filename="fx_vol_triangle_corr_screener.csv",
        ))
    return html.Div(blocks)


def _build_equity_dd_fig(ddf: pd.DataFrame, ev_types: Sequence[str] | None, show_usd: bool = False) -> go.Figure:
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.70, 0.30], vertical_spacing=0.06,
                        subplot_titles=("Cumulative Strategy Equity (IS vs OOS Shaded)", "Drawdown (%)"))
    dates = pd.to_datetime(ddf["date"], errors="coerce")
    eq_col = "equity_usd" if (show_usd and "equity_usd" in ddf.columns) else (
        "equity_pct" if "equity_pct" in ddf.columns else ("equity_curve" if "equity_curve" in ddf.columns else None)
    )
    if eq_col is None:
        return _empty_figure("Equity Curve", "Backtest returned no equity column.")
    eq = pd.to_numeric(ddf[eq_col], errors="coerce")
    fig.add_trace(go.Scatter(x=dates, y=eq, name=eq_col, line=dict(color="#00d4ff", width=2)), row=1, col=1)
    if "is_oos_flag" in ddf.columns:
        flags = ddf["is_oos_flag"].astype(str).str.upper()
        oos_mask = flags.eq("OOS")
        if oos_mask.any() and (~oos_mask).any():
            split_dt = dates[oos_mask].iloc[0]
            fig.add_vrect(x0=dates.iloc[0], x1=split_dt, fillcolor="rgba(67,97,238,0.08)", line_width=0,
                          annotation_text="IS", annotation_position="top left", row=1, col=1)
            fig.add_vrect(x0=split_dt, x1=dates.iloc[-1], fillcolor="rgba(0,245,212,0.08)", line_width=0,
                          annotation_text="OOS", annotation_position="top left", row=1, col=1)
    if "drawdown_pct" in ddf.columns:
        dd = pd.to_numeric(ddf["drawdown_pct"], errors="coerce")
    else:
        eq_pct = pd.to_numeric(ddf.get("equity_pct", eq), errors="coerce")
        dd = eq_pct - eq_pct.cummax()
    fig.add_trace(go.Scatter(x=dates, y=dd, name="Drawdown", fill="tozeroy",
                             fillcolor="rgba(255,107,107,0.25)", line=dict(color="#ff6b6b", width=1.4)), row=2, col=1)
    if ev_types:
        try:
            add_event_labels(fig, start_date=dates.min().date(), end_date=dates.max().date(),
                             event_types=list(ev_types)[:4], opacity=0.35, show_labels=False)
        except Exception:
            pass
    apply_plotly_theme(fig)
    fig.update_layout(height=420, showlegend=False, margin=dict(l=48, r=20, t=42, b=30))
    return fig


def _build_breakeven_figs(tdf: pd.DataFrame) -> tuple[go.Figure, go.Figure]:
    if tdf.empty or "realized_move_pct" not in tdf.columns:
        return (
            _empty_figure("Realized Move vs 21D HV vs Breakeven", "Single-pair breakeven series unavailable or no completed trades.", 300),
            _empty_figure("Realized / Breakeven Ratio Distribution", "No completed breakeven ratio observations.", 300),
        )
    x_col = "entry_date" if "entry_date" in tdf.columns else tdf.columns[0]
    fig_be = go.Figure()
    for col, name, color, mode in [
        ("realized_move_pct", "Realized Move (%)", "#00d4ff", "markers+lines"),
        ("hv21_implied_move_pct", "21D HV Implied Move (%)", "#ffbe0b", "lines"),
        ("be_pre_cost_pct", "Pre-Cost BE (%)", "#00e676", "lines"),
        ("be_post_cost_pct", "Post-Cost BE (%)", "#ff6b6b", "lines"),
    ]:
        if col in tdf.columns:
            fig_be.add_trace(go.Scatter(
                x=tdf[x_col], y=pd.to_numeric(tdf[col], errors="coerce"),
                name=name, mode=mode, line=dict(color=color, width=1.8, dash="dot" if "be_" in col else "solid"),
            ))
    apply_plotly_theme(fig_be)
    fig_be.update_layout(title="Realized Move vs 21D Causal HV vs Pre/Post-Cost Breakeven",
                         yaxis_title="% of Spot", height=310, legend=dict(orientation="h", y=1.10, x=0))

    fig_hist = go.Figure()
    if "realized_to_be_ratio" in tdf.columns:
        ratios = pd.to_numeric(tdf["realized_to_be_ratio"], errors="coerce").dropna()
        if not ratios.empty:
            fig_hist.add_trace(go.Histogram(x=ratios, nbinsx=24, marker_color="#4361ee", name="Realized / BE"))
            fig_hist.add_vline(x=1.0, line_dash="dash", line_color="#ffbe0b", annotation_text="BE = 1.0x")
    apply_plotly_theme(fig_hist)
    fig_hist.update_layout(title="Realized Move / Breakeven Ratio Distribution",
                           xaxis_title="Realized ÷ Post-Cost BE", yaxis_title="Trades", height=310)
    return fig_be, fig_hist


def _provenance_badges(payload: Mapping[str, Any]) -> html.Div:
    cfg = payload.get("config") or {}
    prov = payload.get("provenance") or {}
    bprov = prov.get("bundle_provenance") if isinstance(prov.get("bundle_provenance"), Mapping) else {}
    mf = payload.get("metrics_full") or {}

    cut_used = bprov.get("cut_used") or prov.get("val_cut") or cfg.get("val_cut") or "BGN"
    ts_matched = bprov.get("timestamp_matched")
    ts_txt = "YES" if ts_matched is True else ("NO (FALLBACK)" if ts_matched is False else "N/A")
    ts_clr = "success" if ts_matched is True else ("warning" if ts_matched is False else "secondary")

    ohlc_pct = _safe_float(_pick(mf, "ohlc_bars_pct") or prov.get("ohlc_bars_pct"))
    bridge_pct = _safe_float(_pick(mf, "bridge_bars_pct") or prov.get("bridge_bars_pct"))
    avg_surv = _safe_float(mf.get("avg_survival_weight"))

    badges: list[Any] = [
        dbc.Badge(f"Cut: {cut_used} | Timestamp Matched: {ts_txt}", color=ts_clr, className="me-2 p-2"),
        dbc.Badge(f"Pricing: {cfg.get('pricing_mode', 'vanna_volga')} | Smile: {cfg.get('smile_dynamics', 'sticky_delta')} | Sizing: {prov.get('sizing_mode', cfg.get('sizing_mode', 'fixed_notional'))}", color="info", className="me-2 p-2"),
    ]
    if ohlc_pct is not None or bridge_pct is not None:
        badges.append(dbc.Badge(
            f"OHLC Exact: {_fmt_num(ohlc_pct, '%', 1)} | Bridge Survival: {_fmt_num(bridge_pct, '%', 1)} | Avg Surv: {_fmt_num(avg_surv, '', 3)}",
            color="primary", className="me-2 p-2",
        ))
    saved = _safe_float(mf.get("netting_tc_saved_usd"))
    standalone = _safe_float(mf.get("standalone_spot_tc_usd"))
    netted = _safe_float(mf.get("netted_spot_tc_usd"))
    if saved is not None and standalone is not None and netted is not None:
        badges.append(dbc.Badge(
            f"Portfolio Netting Saved: ${saved:,.0f} (Netted ${netted:,.0f} vs Standalone ${standalone:,.0f})",
            color="success" if saved > 0 else "secondary", className="me-2 p-2",
        ))
    return html.Div(badges, className="d-flex flex-wrap gap-1 mb-2")


def _build_replay_options(payload: Mapping[str, Any] | None) -> tuple[list[dict[str, str]], str | None]:
    if not isinstance(payload, Mapping):
        return [], None
    paths = payload.get("trade_paths") or {}
    trades = payload.get("trades") or []
    opts: list[dict[str, str]] = []
    seen: set[str] = set()
    for t in trades:
        cid = str(t.get("cohort_id"))
        if cid in paths and cid not in seen:
            seen.add(cid)
            opts.append({
                "label": f"#{cid} {t.get('pair', '')} {t.get('structure', '')} ({t.get('entry_date', '')}→{t.get('exit_date', '')}) | {_fmt_num(t.get('net_pnl_usd'), ' USD', 0, True)}",
                "value": cid,
            })
    for cid in paths:
        scid = str(cid)
        if scid not in seen:
            seen.add(scid)
            opts.append({"label": f"#{scid} Open / Active Cohort", "value": scid})
    default_val = opts[-1]["value"] if opts else None
    return opts, default_val


def _build_backtest_view(payload: dict[str, Any] | None, prefix: str, ev_types: Sequence[str] | None) -> html.Div:
    empty_blotter = create_ag_grid(
        pd.DataFrame(), id=f"{prefix}-trades-grid", title="Option Cohort Trade Blotter",
        height=300, page_size=15, row_selection="single",
    )
    empty_replay = dbc.Card([
        dbc.CardHeader("Single-Trade Lifecycle Replay (Spot + Strikes/Barriers + Brownian-Bridge Survival + Greeks)"),
        dbc.CardBody([
            dcc.Dropdown(id=f"{prefix}-replay-trade-select", options=[], value=None, placeholder="Select or click a blotter trade to replay...", className="mb-2"),
            html.Div(id=f"{prefix}-trade-replay-container", children=_build_trade_replay_view(None, None)),
        ], className="py-2"),
    ], className="mt-3 border-secondary")

    if not payload:
        return html.Div([
            _status_alert("READY", "Configure pair / portfolio mode, structure, tenor, hedging & V2 model options above, then click 'Run Backtest'."),
            dcc.Graph(figure=_empty_figure("Cumulative Strategy Equity (IS vs OOS)")),
            empty_blotter,
            empty_replay,
        ])

    status = payload.get("data_status", "UNAVAILABLE")
    cfg = payload.get("config") or {}
    prov = payload.get("provenance") or {}
    mode_lbl = cfg.get("port_mode") or prov.get("mode") or "single_pair"
    msg = (f"[{mode_lbl}] {cfg.get('pair','')} {cfg.get('direction','').upper()} {cfg.get('tenor','')} {cfg.get('structure','')} | "
           f"Hedge: {cfg.get('delta_hedge','')} | Gate: {cfg.get('signal_gate','')} | "
           f"Span: {prov.get('start_date', cfg.get('start_date',''))} → {prov.get('end_date', cfg.get('end_date',''))}")
    banner = _status_alert(status, msg, payload.get("warnings") or [])
    ddf = pd.DataFrame(payload.get("daily") or [])
    tdf = pd.DataFrame(payload.get("trades") or [])
    if ddf.empty:
        return html.Div([banner, dcc.Graph(figure=_empty_figure("No Backtest Equity Data", "Surface unavailable or zero eligible dates.")), empty_blotter, empty_replay])

    prov_bar = _provenance_badges(payload)
    kpis = _render_kpi_cards(payload.get("metrics_full") or {}, payload.get("metrics_is") or {}, payload.get("metrics_oos") or {})
    fig_eq = _build_equity_dd_fig(ddf, ev_types)
    fig_be, fig_hist = _build_breakeven_figs(tdf)

    pnl_cands = tuple(c for c in ("net_pnl_pct", "net_pnl_usd") if c in tdf.columns) or ("net_pnl_usd",)
    blotter = create_ag_grid(
        tdf, id=f"{prefix}-trades-grid", title="Option Cohort Trade Blotter (Click or select row for Trade Replay)",
        height=320, page_size=15, row_selection="single", pnl_cols=pnl_cands,
        csv_filename=f"{cfg.get('pair','fx')}_vol_backtest_trades.csv",
    )

    extra_port_blocks: list[Any] = []
    leg_df = pd.DataFrame(payload.get("leg_attribution") or [])
    ccy_df = pd.DataFrame(payload.get("ccy_exposures") or [])
    if not leg_df.empty:
        extra_port_blocks.append(create_ag_grid(
            leg_df, id=f"{prefix}-leg-attr-grid", title="Portfolio Leg Attribution",
            height=220, pagination=False, floating_filter=False, pnl_cols=("total_net_usd",),
        ))
    if not ccy_df.empty:
        extra_port_blocks.append(create_ag_grid(
            ccy_df.tail(30), id=f"{prefix}-ccy-exp-grid", title="Daily Currency Net Delta Exposures & Spot Hedging Turnover (Last 30 Bars)",
            height=240, page_size=10, floating_filter=False,
        ))

    replay_opts, default_cid = _build_replay_options(payload)
    replay_card = dbc.Card([
        dbc.CardHeader("Single-Trade Lifecycle Replay (Spot + Strikes/Barriers + Brownian-Bridge Survival + Greeks)"),
        dbc.CardBody([
            dcc.Dropdown(id=f"{prefix}-replay-trade-select", options=replay_opts, value=default_cid, placeholder="Select or click a blotter trade to replay...", className="mb-2"),
            html.Div(id=f"{prefix}-trade-replay-container", children=_build_trade_replay_view(payload, default_cid)),
        ], className="py-2"),
    ], className="mt-3 border-secondary")

    return html.Div([
        banner, prov_bar, kpis, dcc.Graph(figure=fig_eq, className="mb-3"),
        dbc.Row([dbc.Col(dcc.Graph(figure=fig_be), md=7), dbc.Col(dcc.Graph(figure=fig_hist), md=5)], className="g-2 mb-3"),
        *([html.Div(extra_port_blocks, className="mb-3 d-flex flex-column gap-2")] if extra_port_blocks else []),
        blotter,
        replay_card,
    ])


def _build_greeks_view(payload: dict[str, Any] | None) -> html.Div:
    if not payload or not payload.get("daily"):
        return html.Div([
            _status_alert("READY", "Run a backtest first to view 2nd-order Garman-Kohlhagen Greeks PnL attribution."),
            dcc.Graph(figure=_empty_figure("Cumulative Greeks PnL Attribution")),
        ])
    ddf = pd.DataFrame(payload["daily"])
    dates = pd.to_datetime(ddf["date"], errors="coerce")
    present = [(c, n, clr) for c, n, clr in _GREEK_PALETTE if c in ddf.columns]
    if not present:
        return html.Div([_status_alert("DEGRADED", "Backtest daily frame has no Greeks attribution columns.")])

    mf_ratio = _safe_float((payload.get("metrics_full") or {}).get("residual_ratio"))
    res_sum = float(pd.to_numeric(ddf.get("pnl_residual", 0.0), errors="coerce").abs().sum())
    tot_sum = float(sum(pd.to_numeric(ddf[c], errors="coerce").abs().sum() for c, _, _ in present if c != "pnl_residual"))
    ratio = mf_ratio if mf_ratio is not None else ((res_sum / tot_sum) if tot_sum > 1e-12 else 0.0)
    badge_clr = "success" if ratio < 0.02 else "warning" if ratio < 0.10 else "danger"
    badge = html.Div([
        html.Span("2nd-Order Reconciliation: ", className="small text-muted me-2"),
        dbc.Badge(f"Σ|Residual| / Σ|ΔV| = {ratio * 100:.2f}%", color=badge_clr, className="p-2"),
    ], className="mb-2")

    fig_cum = go.Figure()
    for col, name, clr in present:
        s = pd.to_numeric(ddf[col], errors="coerce").fillna(0.0).cumsum()
        fig_cum.add_trace(go.Scatter(x=dates, y=s, name=name, mode="lines", line=dict(color=clr, width=1.8), stackgroup="g" if col != "pnl_residual" else None))
    apply_plotly_theme(fig_cum)
    fig_cum.update_layout(title="Cumulative Greeks PnL Attribution (USD)", yaxis_title="Cumulative PnL (USD)", height=360, legend=dict(orientation="h", y=1.08, x=0))

    tail = ddf.tail(60)
    tdates = pd.to_datetime(tail["date"], errors="coerce")
    fig_bar = go.Figure()
    for col, name, clr in present:
        fig_bar.add_trace(go.Bar(x=tdates, y=pd.to_numeric(tail[col], errors="coerce").fillna(0.0), name=name, marker_color=clr))
    apply_plotly_theme(fig_bar)
    fig_bar.update_layout(title="Daily Greeks PnL Attribution (Last 60 Trading Days)", barmode="relative", height=300, legend=dict(orientation="h", y=1.12, x=0))

    fig_exp = make_subplots(specs=[[{"secondary_y": True}]])
    if "net_delta" in ddf.columns:
        fig_exp.add_trace(go.Scatter(x=dates, y=pd.to_numeric(ddf["net_delta"], errors="coerce"), name="Net Delta", line=dict(color="#38bdf8")), secondary_y=False)
    vega_col = "net_vega_usd" if "net_vega_usd" in ddf.columns else ("net_vega" if "net_vega" in ddf.columns else None)
    if vega_col:
        fig_exp.add_trace(go.Scatter(x=dates, y=pd.to_numeric(ddf[vega_col], errors="coerce"), name="Net Vega", line=dict(color="#a78bfa", dash="dot")), secondary_y=True)
    apply_plotly_theme(fig_exp)
    fig_exp.update_layout(title="Portfolio Net Delta & Net Vega Exposure", height=260, legend=dict(orientation="h", y=1.12, x=0))
    return html.Div([badge, dcc.Graph(figure=fig_cum, className="mb-3"), dcc.Graph(figure=fig_bar, className="mb-3"), dcc.Graph(figure=fig_exp)])


def _build_event_regime_view(payload: dict[str, Any] | None, prefix: str) -> html.Div:
    if not payload:
        return html.Div([_status_alert("READY", "Run a backtest first to view Event vs Ex-Event IV crush and HMM vol-regime attribution.")])
    edf = pd.DataFrame(payload.get("event_breakdown") or [])
    rdf = pd.DataFrame(payload.get("regime_breakdown") or [])

    ev_fig = _empty_figure("Event vs Ex-Event Mean PnL & IV Crush", "No event breakdown rows available (single-pair mode only).", 300)
    if not edf.empty:
        x_col = "event_type" if "event_type" in edf.columns else edf.columns[0]
        pnl_col = next((c for c in ("mean_pnl_pct", "mean_pnl", "avg_pnl_pct", "total_pnl_pct") if c in edf.columns), None)
        iv_col = next((c for c in ("mean_iv_crush_pts", "mean_iv_change_pts", "iv_crush_pts") if c in edf.columns), None)
        ev_fig = make_subplots(specs=[[{"secondary_y": True}]])
        if pnl_col:
            ev_fig.add_trace(go.Bar(x=edf[x_col], y=pd.to_numeric(edf[pnl_col], errors="coerce"), name="Mean PnL (%)", marker_color="#00d4ff"), secondary_y=False)
        if iv_col:
            ev_fig.add_trace(go.Scatter(x=edf[x_col], y=pd.to_numeric(edf[iv_col], errors="coerce"), name="Mean ΔIV (pts)", mode="markers+lines", line=dict(color="#ffbe0b")), secondary_y=True)
        apply_plotly_theme(ev_fig)
        ev_fig.update_layout(title="Macro Event vs Ex-Event Performance & IV Crush", height=310)

    reg_fig = _empty_figure("Vol Regime Performance Breakdown", "No regime breakdown rows available.", 300)
    if not rdf.empty:
        rx_col = "regime" if "regime" in rdf.columns else rdf.columns[0]
        rp_col = next((c for c in ("sharpe", "mean_pnl_pct", "ann_return_pct", "total_pnl_pct") if c in rdf.columns), None)
        reg_fig = go.Figure()
        if rp_col:
            vals = pd.to_numeric(rdf[rp_col], errors="coerce")
            reg_fig.add_trace(go.Bar(x=rdf[rx_col], y=vals, marker_color=["#00e676" if (v or 0) >= 0 else "#ff6b6b" for v in vals.fillna(0)]))
        apply_plotly_theme(reg_fig)
        reg_fig.update_layout(title=f"Performance by Causal Vol Regime ({rp_col or 'Metric'})", height=310)

    return html.Div([
        dbc.Row([dbc.Col(dcc.Graph(figure=ev_fig), md=7), dbc.Col(dcc.Graph(figure=reg_fig), md=5)], className="g-2 mb-3"),
        create_ag_grid(edf, id=f"{prefix}-ev-grid", title="Event vs Ex-Event Breakdown", height=240, pagination=False, floating_filter=False),
        html.Div(className="mt-3"),
        create_ag_grid(rdf, id=f"{prefix}-reg-grid", title="Vol Regime Breakdown (Low / Mid / High)", height=220, pagination=False, floating_filter=False),
    ])


def _build_heatmap_fig(mat: dict[str, Any], sig_mat: dict[str, Any] | None, title: str, x_label: str, y_label: str) -> go.Figure:
    xs, ys, zs = mat.get("x") or [], mat.get("y") or [], mat.get("z") or []
    if not xs or not ys or not zs:
        return _empty_figure(title, "Click 'Run Sweep' to generate IS/OOS heatmaps.", 330)
    sig_z = (sig_mat or {}).get("z") or []
    text: list[list[str]] = []
    for r_i, row in enumerate(zs):
        t_row: list[str] = []
        for c_i, val in enumerate(row):
            is_sig = bool(sig_z[r_i][c_i]) if (r_i < len(sig_z) and c_i < len(sig_z[r_i])) else False
            t_row.append("—" if val is None else f"{val:.2f}{'*' if is_sig else ''}")
        text.append(t_row)
    fig = go.Figure(data=go.Heatmap(
        x=xs, y=ys, z=zs, colorscale="RdYlGn", zmid=0,
        text=text, texttemplate="%{text}", hovertemplate=f"{x_label}=%{{x}}<br>{y_label}=%{{y}}<br>Value=%{{z:.3f}}<extra></extra>",
    ))
    apply_plotly_theme(fig)
    fig.update_layout(title=title, xaxis_title=x_label, yaxis_title=y_label, height=340, margin=dict(l=55, r=20, t=42, b=45))
    return fig


def _build_wf_section(bt_payload: dict[str, Any] | None, prefix: str) -> html.Div:
    wdf = pd.DataFrame((bt_payload or {}).get("wf_folds") or [])
    if wdf.empty:
        return html.Div([dcc.Graph(figure=_empty_figure("Walk-Forward IS vs OOS Folds", "Run a backtest (or toggle Nested IS-WF) to populate walk-forward folds.", 260))])
    f_col = "fold" if "fold" in wdf.columns else wdf.columns[0]
    fig = go.Figure()
    if "is_sharpe" in wdf.columns:
        fig.add_trace(go.Bar(x=wdf[f_col].astype(str), y=pd.to_numeric(wdf["is_sharpe"], errors="coerce"), name="IS Sharpe", marker_color="#4361ee"))
    if "oos_sharpe" in wdf.columns:
        fig.add_trace(go.Bar(x=wdf[f_col].astype(str), y=pd.to_numeric(wdf["oos_sharpe"], errors="coerce"), name="OOS Sharpe", marker_color="#00f5d4"))
    apply_plotly_theme(fig)
    title_wf = "Nested IS-Reoptimized Walk-Forward Stability" if "chosen_params" in wdf.columns else "Walk-Forward Fold Stability (IS vs OOS Sharpe, Causal Warm-Up)"
    fig.update_layout(title=title_wf, barmode="group", height=270)
    return html.Div([
        dcc.Graph(figure=fig, className="mb-2"),
        create_ag_grid(wdf, id=f"{prefix}-wf-grid", title="Walk-Forward Folds", height=240, pagination=False, floating_filter=False),
    ])


# ---------------------------------------------------------------------------
# Parameter Tooltips & Modular Folded Control Builders
# ---------------------------------------------------------------------------

_FXVBT_HINTS: dict[str, str] = {
    "port-mode": "Single Pair trades one currency pair; multi-leg modes trade Pair RV spreads, Top-K VRP Baskets, Triangle Correlation Dispersion, or a Custom Book.",
    "pair": "Primary FX currency pair (or XAUUSD) whose canonical spot and implied volatility surface are loaded from Unified DAO.",
    "structure": "Option payoff structure priced daily on the full smile (vanilla straddles/strangles/RR/BF, Seagull, 1x2 ratios, barriers, digitals, or variance swap).",
    "direction": "Long buys volatility/gamma; Short sells volatility/harvests theta; Signal lets the chosen Signal Gate decide direction.",
    "tenor": "Initial option maturity at cohort entry (e.g. 1W, 1M, 3M), interpolated from the DAO volatility surface.",
    "lookback": "Historical calendar days loaded from Unified DAO ending at the latest available market date.",
    "notional": "Base option notional per trade leg in USD when Sizing Mode is Fixed Notional.",
    "hold-mode": "Expiry holds each option cohort to maturity; Fixed Days rolls after Hold Days; Event Window trades around scheduled macro events.",
    "hold-days": "Holding period in trading days before rolling when Hold Mode is Fixed Days.",
    "delta-hedge": "Spot delta-hedging policy: None (unhedged), Daily close, Delta-Band threshold, or Whalley-Wilmott optimal TC-aware band.",
    "hedge-band": "Absolute portfolio delta threshold that triggers a spot rebalance when Delta Hedge uses Delta Band.",
    "sl-tp": "Optional cohort Stop-Loss and Take-Profit thresholds expressed as % of initial option premium paid/received.",
    "signal-gate": "Entry filter gating cohorts on VRP, IV rank/percentile, carry/RV ratios, or None to stay always invested.",
    "signal-thr": "Minimum numeric threshold required by the active Signal Gate before opening a cohort (units match selected gate).",
    "hv-win": "Trailing trading-day window used to compute realized volatility (HV) for VRP, breakeven, and screener metrics.",
    "hv-est": "Realized volatility estimator: C2C (close-to-close), GK (Garman-Klass OHLC), or Park (Parkinson high-low).",
    "vol-tc": "Implied volatility bid-ask transaction cost in vol points (e.g. 0.15 = 0.15 vol pts) applied on option entry/exit.",
    "spot-tc": "Spot FX execution cost in basis points (1 bp = 0.01%) applied to every delta-hedge rebalance.",
    "is-ratio": "Fraction of the lookback sample allocated to In-Sample (IS); the remaining tail is strictly held out as Out-of-Sample (OOS).",
    "wf-mode": "Walk-forward split scheme (Expanding, Rolling, or Fixed window) and number of cross-validation folds.",
    "use-bfix": "Overlay Bloomberg Asia BFIX intraday fixing snapshots (e.g. T090 = 09:00 Tokyo) when available in DAO.",
    "ev-window": "Pre-event entry lead days and post-event exit lag days for Event Window holding and Event Study attribution.",
    "events": "Macro & central bank calendar events tracked in Event Study IV-crush analysis and vol screeners.",
    "short-pair": "Second (short vol) leg currency pair used in Pair RV mode against the primary long pair.",
    "tri-cross": "Cross FX pair (e.g. AUDJPY) decomposed against its two USD legs in Triangle Dispersion mode.",
    "tri-corr-dir": "Long Cross buys implied correlation (long cross vol vs short legs); Short Cross sells implied correlation.",
    "basket-pairs": "Universe of FX pairs scanned and ranked for Top-K VRP Basket or Custom Multi-Leg books.",
    "basket-topk": "Number of top-ranked (long) and bottom-ranked (short) pairs selected in VRP Basket mode.",
    "use-net-hedge": "Net offsetting currency delta across portfolio legs before hedging in spot to save bid-ask turnover.",
    "val-cut": "FX volatility surface fixing cut: BGN (generic close), Tokyo 15:00 (T150), NY 10:00 (N100), or Auto by pair hub.",
    "strict-cut": "Fail-closed guard: refuse fallback to generic BGN surface if the requested regional cut is missing.",
    "pricing-mode": "Vanna-Volga (Survival) prices full smile + barrier survival adjustment; BS Flat ATM prices at flat ATM vol.",
    "vv-atten": "Vanna-Volga overhedge attenuation factor for barrier options (Analytical survival probability, Unattenuated, or fixed p).",
    "smile-dyn": "How the smile moves with spot for hedge ratios: Sticky Delta (market convention), Sticky Strike, or Minimum Variance.",
    "use-var-cal": "Use causal business-day variance weights (down-weighting weekends/holidays) for theta decay and time-to-expiry.",
    "weekend-wt": "Relative variance weight assigned to each weekend day (0.0 = ignore weekends, 0.25 = typical FX desk weight, 1.0 = flat).",
    "sizing-mode": "Fixed Notional keeps constant USD notional; Constant Vega scales notional to hit Target Vega ($ per +1 vol pt).",
    "target-vega": "Target portfolio vega in USD per 1.0 vol point move when Sizing Mode is Constant Vega.",
    "ww-ra": "Whalley-Wilmott risk aversion parameter (higher = tighter delta-hedge band, more frequent spot rebalances).",
    "use-bfix-tn": "Accrue realized BFIX Tom/Next forward-points funding carry on delta-hedge cash balances instead of curve rates.",
    "dyn-tc": "Scale transaction costs dynamically by option wing delta (OTM wings cost more) and realized vol regime.",
    "max-vega-cap": "Optional hard cap on net portfolio vega exposure in USD (leave blank for uncapped).",
    "target-vol": "Optional annualized portfolio volatility target (%) that scales position sizing dynamically.",
    "max-dd-stop": "Optional portfolio drawdown circuit-breaker (%) that de-risks exposure if cumulative drawdown exceeds the limit.",
    "nested-wf": "Run nested in-sample re-optimization inside each walk-forward fold to guard against parameter overfitting.",
    "sw-x-param": "Backtest parameter swept along the horizontal (X) axis of the 2D IS/OOS heatmaps.",
    "sw-x-vals": "Comma-separated grid values evaluated along the X-axis (total X * Y cells capped at 64).",
    "sw-y-param": "Backtest parameter swept along the vertical (Y) axis of the 2D IS/OOS heatmaps.",
    "sw-y-vals": "Comma-separated grid values evaluated along the Y-axis (click any rendered cell to drill down).",
    "sw-metric": "Performance metric colored across the 2D parameter sweep heatmaps (BH-FDR q < 0.10 cells marked *).",
}

_PRESET_HINTS: dict[str, str] = {
    "pair-rv": "Pair RV: Long USDJPY vs Short EURUSD 1M ATM Straddle, constant-vega sized.",
    "vrp-basket": "Top-K VRP Basket: Ranks multi-pair vol risk premium across the basket universe.",
    "triangle": "Triangle Dispersion: AUDJPY cross vs AUDUSD & USDJPY legs to trade implied correlation.",
    "seagull": "Seagull: 3-leg directional/vol combo (long call/put + short OTM spread) on USDJPY.",
    "ratio": "1x2 Ratio Call Spread: Long 1 ATM/25D call vs short 2 further-OTM calls.",
    "dnt": "Double No-Touch Barrier: Range-bound exotic payoff with Brownian-bridge survival monitoring.",
    "rko": "Reverse Knock-Out Call: Cheaper directional call with an upper knock-out barrier.",
    "varswap": "Variance Swap: Pure realized-vs-implied variance exposure without path-dependent gamma strikes.",
}


def _lbl(p: str, key: str, text: str, *, bold: bool = False, block: bool = False) -> html.Span:
    return param_label(text, _FXVBT_HINTS[key], f"{p}-tip-{key}", bold=bold, block=block)


def _format_config_summary(
    hold_mode: Any, delta_hedge: Any, signal_gate: Any,
    vol_tc: Any, spot_tc: Any, pricing_mode: Any, val_cut: Any, sizing_mode: Any,
) -> str:
    hm = str(hold_mode or "expiry").replace("_", " ").title()
    dh = str(delta_hedge or "daily").replace("_", " ").title()
    sg = str(signal_gate or "none").replace("_", " ").title()
    pm = "VV" if str(pricing_mode or "vanna_volga") == "vanna_volga" else "BS-Flat"
    vc = str(val_cut or "BGN").upper()
    sz = "Const-Vega" if str(sizing_mode or "fixed_notional") == "constant_vega" else "Fixed-Notl"
    vtc = _fmt_num(vol_tc if vol_tc is not None else 0.15, "v", 2)
    stc = _fmt_num(spot_tc if spot_tc is not None else 1.0, "bp", 1)
    return f"Active folded defaults: Hold {hm} · Hedge {dh} · Gate {sg} · TC {vtc}/{stc} · {pm} ({vc}) · {sz}"


def _build_primary_trade_row(
    p: str, pair_list: list[str], init_pair: str, init_struct: str, init_dir: str, init_tenor: str, initial_lookback: int,
) -> dbc.Row:
    return dbc.Row([
        dbc.Col([_lbl(p, "port-mode", "Portfolio Mode", bold=True),
                 dcc.Dropdown(id=f"{p}-port-mode", options=[{"label": l, "value": v} for l, v in PORTFOLIO_MODE_OPTIONS], value="single_pair", clearable=False)], md=2),
        dbc.Col([_lbl(p, "pair", "Pair", bold=True),
                 dcc.Dropdown(id=f"{p}-pair", options=[{"label": x, "value": x} for x in pair_list], value=init_pair, clearable=False)], md=2),
        dbc.Col([_lbl(p, "structure", "Structure", bold=True),
                 dcc.Dropdown(id=f"{p}-structure", options=[{"label": s, "value": s} for s in STRUCTURE_OPTIONS], value=init_struct, clearable=False)], md=2),
        dbc.Col([_lbl(p, "direction", "Direction", bold=True),
                 dcc.Dropdown(id=f"{p}-direction", options=[{"label": d.title(), "value": d} for d in ("long", "short", "signal")], value=init_dir, clearable=False)], md=1),
        dbc.Col([_lbl(p, "tenor", "Tenor", bold=True),
                 dcc.Dropdown(id=f"{p}-tenor", options=[{"label": t, "value": t} for t in TENOR_OPTIONS], value=init_tenor, clearable=False)], md=1),
        dbc.Col([_lbl(p, "lookback", "Lookback (d)", bold=True),
                 dbc.Input(id=f"{p}-lookback", type="number", value=int(initial_lookback or 365), min=90, max=3650, size="sm")], md=2),
        dbc.Col([_lbl(p, "notional", "Notional (USD)", bold=True),
                 dbc.Input(id=f"{p}-notional", type="number", value=10_000_000, step=1_000_000, size="sm")], md=2),
    ], className="g-2 mb-2")


def _build_drawer_toggle_bar(p: str) -> html.Div:
    summary = _format_config_summary("expiry", "daily", "none", 0.15, 1.0, "vanna_volga", "BGN", "fixed_notional")
    return html.Div([
        html.Div([
            dbc.Button("⚡ Desk Presets ▾", id=f"{p}-presets-toggle-btn", size="sm", color="info", outline=True),
            dbc.Button("⚙ Hedging & Signal ▾", id=f"{p}-hedge-toggle-btn", size="sm", color="secondary", outline=True),
            dbc.Button("💰 Costs, WF & Events ▾", id=f"{p}-cost-toggle-btn", size="sm", color="secondary", outline=True),
            dbc.Button("📦 Portfolio Book ▾", id=f"{p}-port-toggle-btn", size="sm", color="secondary", outline=True),
            dbc.Button("🔬 V2 Model & Risk ▾", id=f"{p}-v2-toggle-btn", size="sm", color="secondary", outline=True),
        ], className="d-flex flex-wrap align-items-center gap-1"),
        html.Span(summary, id=f"{p}-config-summary", className="small text-muted"),
    ], className="d-flex flex-wrap align-items-center justify-content-between gap-2 mb-2 px-2 py-1 rounded bg-dark border border-secondary")


def _build_presets_drawer(p: str) -> dbc.Collapse:
    btn_specs = [
        ("pair-rv", "Pair RV", "outline-info"), ("vrp-basket", "VRP Basket", "outline-info"),
        ("triangle", "Triangle Disp.", "outline-info"), ("seagull", "Seagull", "outline-secondary"),
        ("ratio", "1x2 Ratio", "outline-secondary"), ("dnt", "DNT Barrier", "outline-secondary"),
        ("rko", "RKO", "outline-secondary"), ("varswap", "Var Swap", "outline-secondary"),
    ]
    buttons = [
        with_tooltip(dbc.Button(lbl, id=f"{p}-preset-{k}-btn", size="sm", color=clr), _PRESET_HINTS[k], f"{p}-preset-{k}-btn")
        for k, lbl, clr in btn_specs
    ]
    return dbc.Collapse(
        dbc.Card(dbc.CardBody([
            html.Div([html.Span("One-Click Desk Presets", className="small fw-bold text-info me-2"),
                      html.Div(buttons, className="d-flex flex-wrap gap-1")], className="d-flex flex-wrap align-items-center gap-1"),
        ], className="py-2"), className="mb-2 border-info bg-dark"),
        id=f"{p}-presets-collapse", is_open=False,
    )


def _build_hedge_drawer(p: str) -> dbc.Collapse:
    return dbc.Collapse(
        dbc.Card(dbc.CardBody([
            dbc.Row([
                dbc.Col([_lbl(p, "hold-mode", "Hold Mode"),
                         dcc.Dropdown(id=f"{p}-hold-mode", options=[{"label": l, "value": v} for l, v in HOLD_MODE_OPTIONS], value="expiry", clearable=False)], md=2),
                dbc.Col([_lbl(p, "hold-days", "Hold Days"),
                         dbc.Input(id=f"{p}-hold-days", type="number", value=21, min=1, max=365, size="sm")], md=2),
                dbc.Col([_lbl(p, "delta-hedge", "Delta Hedge"),
                         dcc.Dropdown(id=f"{p}-delta-hedge", options=[{"label": l, "value": v} for l, v in DELTA_HEDGE_OPTIONS], value="daily", clearable=False)], md=3),
                dbc.Col([_lbl(p, "hedge-band", "Hedge Band"),
                         dbc.Input(id=f"{p}-hedge-band", type="number", value=0.05, min=0.01, max=0.5, step=0.01, size="sm")], md=2),
                dbc.Col([_lbl(p, "sl-tp", "SL / TP (%Prem)"),
                         dbc.InputGroup([dbc.Input(id=f"{p}-sl", type="number", placeholder="SL %", min=1, step=5, size="sm"),
                                         dbc.Input(id=f"{p}-tp", type="number", placeholder="TP %", min=1, step=5, size="sm")], size="sm")], md=3),
            ], className="g-2 mb-2"),
            dbc.Row([
                dbc.Col([_lbl(p, "signal-gate", "Signal Gate"),
                         dcc.Dropdown(id=f"{p}-signal-gate", options=[{"label": l, "value": v} for l, v in SIGNAL_GATE_OPTIONS], value="none", clearable=False)], md=4),
                dbc.Col([_lbl(p, "signal-thr", "Gate Threshold"),
                         dbc.Input(id=f"{p}-signal-thr", type="number", value=0.0, step=0.1, size="sm")], md=2),
                dbc.Col([_lbl(p, "hv-win", "HV Window (d)"),
                         dbc.Input(id=f"{p}-hv-win", type="number", value=21, min=5, max=252, size="sm")], md=3),
                dbc.Col([_lbl(p, "hv-est", "HV Estimator"),
                         dcc.Dropdown(id=f"{p}-hv-est", options=[{"label": l, "value": v} for l, v in (("C2C", "close_to_close"), ("GK", "garman_klass"), ("Park", "parkinson"))], value="close_to_close", clearable=False)], md=3),
            ], className="g-2"),
        ], className="py-2"), className="mb-2 border-secondary bg-dark"),
        id=f"{p}-hedge-collapse", is_open=False,
    )


def _build_cost_drawer(p: str, ev_opts: list[str], ev_default: list[str]) -> dbc.Collapse:
    return dbc.Collapse(
        dbc.Card(dbc.CardBody([
            dbc.Row([
                dbc.Col([_lbl(p, "vol-tc", "Vol TC (pts)"), dbc.Input(id=f"{p}-vol-tc", type="number", value=0.15, min=0, step=0.05, size="sm")], md=2),
                dbc.Col([_lbl(p, "spot-tc", "Spot TC (bp)"), dbc.Input(id=f"{p}-spot-tc", type="number", value=1.0, min=0, step=0.25, size="sm")], md=2),
                dbc.Col([_lbl(p, "is-ratio", "IS Ratio"), dbc.Input(id=f"{p}-is-ratio", type="number", value=0.70, min=0.3, max=0.9, step=0.05, size="sm")], md=2),
                dbc.Col([_lbl(p, "wf-mode", "WF Mode / Folds"),
                         dbc.InputGroup([dbc.Select(id=f"{p}-wf-mode", options=[{"label": m.title(), "value": m} for m in ("expanding", "rolling", "fixed")], value="expanding", size="sm"),
                                         dbc.Input(id=f"{p}-wf-folds", type="number", value=4, min=2, max=10, size="sm", style={"maxWidth": "64px"})], size="sm")], md=3),
                dbc.Col([_lbl(p, "use-bfix", "Asia BFIX", block=True),
                         html.Div([dbc.Switch(id=f"{p}-use-bfix", value=False, label="", className="d-inline-block me-1"),
                                   dbc.Input(id=f"{p}-bfix-cut", placeholder="T090", size="sm", style={"width": "72px", "display": "inline-block"})])], md=3),
            ], className="g-2 mb-2"),
            dbc.Row([
                dbc.Col([_lbl(p, "ev-window", "Ev Pre / Post (d)"),
                         dbc.InputGroup([dbc.Input(id=f"{p}-ev-pre", type="number", value=2, min=0, max=10, size="sm"),
                                         dbc.Input(id=f"{p}-ev-post", type="number", value=1, min=0, max=10, size="sm")], size="sm")], md=3),
                dbc.Col([_lbl(p, "events", "Events (for Study / Screener)"),
                         dcc.Dropdown(id=f"{p}-events", options=[{"label": t, "value": t} for t in ev_opts], value=ev_default, multi=True)], md=9),
            ], className="g-2"),
        ], className="py-2"), className="mb-2 border-secondary bg-dark"),
        id=f"{p}-cost-collapse", is_open=False,
    )


def _build_port_drawer(p: str, pair_list: list[str], init_pair: str) -> dbc.Collapse:
    return dbc.Collapse(
        dbc.Card(dbc.CardBody([
            dbc.Row([
                dbc.Col([_lbl(p, "short-pair", "Short RV Pair"),
                         dcc.Dropdown(id=f"{p}-short-pair", options=[{"label": x, "value": x} for x in pair_list], value="EURUSD" if init_pair != "EURUSD" else "USDJPY", clearable=False)], md=2),
                dbc.Col([_lbl(p, "tri-cross", "Triangle Cross"),
                         dcc.Dropdown(id=f"{p}-tri-cross", options=[{"label": x, "value": x} for x in TRIANGLE_CROSS_OPTIONS], value="AUDJPY", clearable=False)], md=2),
                dbc.Col([_lbl(p, "tri-corr-dir", "Tri Cross Dir"),
                         dcc.Dropdown(id=f"{p}-tri-corr-dir", options=[{"label": "Long Cross (Buy Corr)", "value": "long"}, {"label": "Short Cross (Sell Corr)", "value": "short"}], value="long", clearable=False)], md=2),
                dbc.Col([_lbl(p, "basket-pairs", "Basket / Book Pairs"),
                         dcc.Dropdown(id=f"{p}-basket-pairs", options=[{"label": x, "value": x} for x in pair_list], value=["EURUSD", "USDJPY", "USDCNH", "AUDUSD", "GBPUSD", "USDKRW"], multi=True)], md=3),
                dbc.Col([_lbl(p, "basket-topk", "Top/Bot K"),
                         dbc.Input(id=f"{p}-basket-topk", type="number", value=3, min=1, max=6, size="sm")], md=1),
                dbc.Col([_lbl(p, "use-net-hedge", "Ccy Netting", block=True),
                         dbc.Switch(id=f"{p}-use-net-hedge", value=True, label="Net Ccy")], md=2),
            ], className="g-2"),
        ], className="py-2"), className="mb-2 border-info bg-dark"),
        id=f"{p}-port-collapse", is_open=False,
    )


def _build_v2_drawer(p: str) -> dbc.Collapse:
    return dbc.Collapse(
        dbc.Card(dbc.CardBody([
            dbc.Row([
                dbc.Col([_lbl(p, "val-cut", "Valuation Cut"),
                         dcc.Dropdown(id=f"{p}-val-cut", options=[{"label": l, "value": v} for l, v in VAL_CUT_OPTIONS], value="BGN", clearable=False)], md=2),
                dbc.Col([_lbl(p, "strict-cut", "Strict Cut", block=True),
                         dbc.Switch(id=f"{p}-strict-cut", value=False, label="Fail-Closed")], md=1),
                dbc.Col([_lbl(p, "pricing-mode", "Pricing Model"),
                         dcc.Dropdown(id=f"{p}-pricing-mode", options=[{"label": l, "value": v} for l, v in PRICING_MODE_OPTIONS], value="vanna_volga", clearable=False)], md=2),
                dbc.Col([_lbl(p, "vv-atten", "VV Attenuation"),
                         dcc.Dropdown(id=f"{p}-vv-atten", options=[{"label": l, "value": v} for l, v in VV_ATTENUATION_OPTIONS], value="analytical", clearable=False)], md=2),
                dbc.Col([_lbl(p, "smile-dyn", "Smile Dynamics"),
                         dcc.Dropdown(id=f"{p}-smile-dyn", options=[{"label": l, "value": v} for l, v in SMILE_DYNAMICS_OPTIONS], value="sticky_delta", clearable=False)], md=2),
                dbc.Col([_lbl(p, "use-var-cal", "Var Calendar", block=True),
                         dbc.Switch(id=f"{p}-use-var-cal", value=False, label="Causal Wts")], md=1),
                dbc.Col([_lbl(p, "weekend-wt", "Wknd Wt"),
                         dbc.Input(id=f"{p}-weekend-wt", type="number", value=0.25, min=0.0, max=1.0, step=0.05, size="sm")], md=2),
            ], className="g-2 mb-2"),
            dbc.Row([
                dbc.Col([_lbl(p, "sizing-mode", "Sizing Mode"),
                         dcc.Dropdown(id=f"{p}-sizing-mode", options=[{"label": l, "value": v} for l, v in SIZING_MODE_OPTIONS], value="fixed_notional", clearable=False)], md=2),
                dbc.Col([_lbl(p, "target-vega", "Target Vega ($)"),
                         dbc.Input(id=f"{p}-target-vega", type="number", value=25_000, min=1_000, step=5_000, size="sm")], md=2),
                dbc.Col([_lbl(p, "ww-ra", "WW Risk Av."),
                         dbc.Input(id=f"{p}-ww-ra", type="number", value=1.0, min=0.1, step=0.25, size="sm")], md=1),
                dbc.Col([_lbl(p, "use-bfix-tn", "BFIX T/N", block=True),
                         dbc.Switch(id=f"{p}-use-bfix-tn", value=False, label="Realized")], md=1),
                dbc.Col([_lbl(p, "dyn-tc", "Regime TC", block=True),
                         dbc.Switch(id=f"{p}-dyn-tc", value=False, label="Wing/Reg")], md=1),
                dbc.Col([_lbl(p, "max-vega-cap", "Max Net Vega ($)"),
                         dbc.Input(id=f"{p}-max-vega-cap", type="number", placeholder="Off", min=1000, step=5000, size="sm")], md=2),
                dbc.Col([_lbl(p, "target-vol", "Target Vol (%)"),
                         dbc.Input(id=f"{p}-target-vol", type="number", placeholder="Off", min=0.5, step=0.5, size="sm")], md=1),
                dbc.Col([_lbl(p, "max-dd-stop", "Max DD Stop (%)"),
                         dbc.Input(id=f"{p}-max-dd-stop", type="number", placeholder="Off", min=0.5, step=0.5, size="sm")], md=1),
                dbc.Col([_lbl(p, "nested-wf", "Nested WF", block=True),
                         dbc.Switch(id=f"{p}-nested-wf", value=False, label="IS Reopt")], md=1),
            ], className="g-2"),
        ], className="py-2"), className="mb-2 border-secondary bg-dark"),
        id=f"{p}-v2-collapse", is_open=False,
    )


def _build_sweep_controls(p: str, axis_opts: list[dict[str, str]]) -> dbc.Card:
    return dbc.Card(dbc.CardBody([
        dbc.Row([
            dbc.Col([_lbl(p, "sw-x-param", "X-Axis Param"), dcc.Dropdown(id=f"{p}-sw-x-param", options=axis_opts, value="tenor", clearable=False)], md=2),
            dbc.Col([_lbl(p, "sw-x-vals", "X Values (comma-sep)"), dbc.Input(id=f"{p}-sw-x-vals", value=SWEEP_AXIS_DEFAULTS["tenor"], size="sm")], md=3),
            dbc.Col([_lbl(p, "sw-y-param", "Y-Axis Param"), dcc.Dropdown(id=f"{p}-sw-y-param", options=axis_opts, value="structure", clearable=False)], md=2),
            dbc.Col([_lbl(p, "sw-y-vals", "Y Values (comma-sep)"), dbc.Input(id=f"{p}-sw-y-vals", value="ATM Straddle,25D Strangle,25D Risk Reversal,25D Butterfly", size="sm")], md=3),
            dbc.Col([_lbl(p, "sw-metric", "Metric"),
                     dbc.Select(id=f"{p}-sw-metric", options=[{"label": l, "value": v} for l, v in (("Sharpe", "sharpe"), ("Ann Ret %", "ann_return_pct"), ("BE Beat %", "be_beat_rate_pct"), ("Sortino", "sortino"))], value="sharpe", size="sm")], md=1),
            dbc.Col([html.Label(" ", className="small mb-0 d-block"),
                     dbc.Button("Run Sweep", id=f"{p}-run-sw-btn", color="warning", size="sm", className="w-100")], md=1),
        ], className="g-2"),
        html.Div(id=f"{p}-sweep-status", className="mt-2 small"),
    ], className="py-2"), className="mb-3 border-secondary")


def _build_action_row(p: str) -> dbc.Row:
    return dbc.Row([
        dbc.Col([
            dbc.Button("Run Backtest", id=f"{p}-run-bt-btn", color="primary", size="sm", className="me-1"),
            dbc.Button("Run Screener", id=f"{p}-run-scr-btn", color="info", outline=True, size="sm", className="me-2"),
            dbc.Button("Stage TradeTicket", id=f"{p}-stage-bt-btn", color="success", outline=True, size="sm", className="me-1"),
            dbc.Button("📌 Promote to Trade Tracker", id=f"{p}-promote-tracker-btn", color="success", size="sm", className="me-2"),
            dbc.Button("Pin Current Run", id=f"{p}-pin-run-btn", color="warning", outline=True, size="sm", className="me-1"),
            dbc.Button("Clear Pinned", id=f"{p}-clear-pins-btn", color="secondary", outline=True, size="sm", className="me-2"),
            html.Span(dbc.Badge(f"Pinned: 0/{_MAX_PINNED_RUNS}", color="dark"), id=f"{p}-pin-badge", className="me-2"),
            html.Span(id=f"{p}-stage-feedback", className="small"),
        ], className="d-flex align-items-center flex-wrap gap-1"),
    ])


def _build_screener_bars(p: str) -> tuple[dbc.Row, dbc.Card]:
    scr_bar = dbc.Row([
        dbc.Col([dcc.Dropdown(id=f"{p}-scr-select", options=[], placeholder="Select screened pair for 1-click handoff...")], md=4),
        dbc.Col([
            dbc.Button("Load into Backtest", id=f"{p}-scr-load-btn", color="primary", outline=True, size="sm", className="me-2"),
            dbc.Button("Stage TradeTicket", id=f"{p}-scr-stage-btn", color="success", outline=True, size="sm"),
        ], width="auto", className="d-flex align-items-center"),
    ], className="g-2 mb-2")
    rv_bar = dbc.Card(dbc.CardBody([
        dbc.Row([
            dbc.Col([
                dbc.Button("Run Pair RV", id=f"{p}-run-pair-rv-btn", color="info", outline=True, size="sm", className="me-1"),
                dbc.Button("Run Triangle Corr", id=f"{p}-run-tri-rv-btn", color="info", outline=True, size="sm"),
            ], md=3, className="d-flex align-items-center"),
            dbc.Col([dcc.Dropdown(id=f"{p}-pair-rv-select", options=[], placeholder="Select Pair RV...")], md=3),
            dbc.Col([dbc.Button("Load Pair RV into Book", id=f"{p}-load-pair-rv-btn", color="primary", outline=True, size="sm")], md=2),
            dbc.Col([dcc.Dropdown(id=f"{p}-tri-rv-select", options=[], placeholder="Select Triangle...")], md=2),
            dbc.Col([dbc.Button("Load Triangle into Book", id=f"{p}-load-tri-rv-btn", color="primary", outline=True, size="sm")], md=2),
        ], className="g-2"),
    ], className="py-2"), className="mt-3 mb-2 border-secondary")
    return scr_bar, rv_bar


def _build_subtabs(p: str, init_subtab: str, ev_default: list[str], axis_opts: list[dict[str, str]]) -> dbc.Tabs:
    scr_bar, rv_bar = _build_screener_bars(p)
    return dbc.Tabs([
        dbc.Tab(html.Div([
            scr_bar, html.Div(id=f"{p}-view-screener", children=_build_screener_view(None, p)),
            rv_bar, html.Div(id=f"{p}-view-rv-screeners", children=_build_rv_screeners_view(None, p)),
        ], className="pt-2"), label="1. Mispricing & RV Screeners", tab_id=f"{p}-sub-screener"),
        dbc.Tab(html.Div(id=f"{p}-view-backtest", children=_build_backtest_view(None, p, ev_default), className="pt-2"),
                label="2. Backtest & Breakevens", tab_id=f"{p}-sub-backtest"),
        dbc.Tab(html.Div(id=f"{p}-view-greeks", children=_build_greeks_view(None), className="pt-2"),
                label="3. Greeks PnL Attribution", tab_id=f"{p}-sub-greeks"),
        dbc.Tab(html.Div(id=f"{p}-view-events", children=_build_event_regime_view(None, p), className="pt-2"),
                label="4. Event Study & Regimes", tab_id=f"{p}-sub-events"),
        dbc.Tab(html.Div([
            html.Div(id=f"{p}-view-wf", children=_build_wf_section(None, p), className="mb-3"),
            html.H6("Async 2D Parameter Sweep (IS vs OOS + BH-FDR q < 0.10 marked * — Click Any Heatmap Cell to Drill Down)", className="mt-2"),
            _build_sweep_controls(p, axis_opts),
            html.Div(id=f"{p}-sweep-summary", className="mb-2"),
            dbc.Row([
                dbc.Col(dcc.Graph(id=f"{p}-sweep-is-graph", figure=_empty_figure("In-Sample (IS) Heatmap", "Click 'Run Sweep' to start async grid.", 330)), md=6),
                dbc.Col(dcc.Graph(id=f"{p}-sweep-oos-graph", figure=_empty_figure("Out-of-Sample (OOS) Heatmap (* BH-FDR q < 0.10)", "Click 'Run Sweep' to start async grid.", 330)), md=6),
            ], className="g-2 mb-2"),
            html.Div(id=f"{p}-sweep-cell-detail", className="small"),
        ], className="pt-2"), label="5. IS/OOS Walk-Forward & 2D Sweep", tab_id=f"{p}-sub-wfsweep"),
        dbc.Tab(html.Div(id=f"{p}-view-compare", children=build_comparison_overlay(None, p), className="pt-2"),
                label="6. Compare Pinned Runs", tab_id=f"{p}-sub-compare"),
    ], id=f"{p}-subtabs", active_tab=init_subtab)


# ---------------------------------------------------------------------------
# Layout Builder
# ---------------------------------------------------------------------------

def _build_panel_stores(p: str, prefill_custom_legs: list[dict[str, Any]] | None) -> list[Any]:
    return [
        dcc.Store(id=f"{p}-screener-store", storage_type="session"),
        dcc.Store(id=f"{p}-rv-screener-store", storage_type="session"),
        dcc.Store(id=f"{p}-bt-store", storage_type="session"),
        dcc.Store(id=f"{p}-sweep-store", storage_type="session"),
        dcc.Store(id=f"{p}-sweep-job-store", storage_type="session"),
        dcc.Store(id=f"{p}-sweep-cell-store", storage_type="session"),
        dcc.Store(id=f"{p}-pinned-runs-store", storage_type="session", data=[]),
        dcc.Store(id=f"{p}-custom-legs-local", storage_type="session", data=prefill_custom_legs),
        dcc.Store(id=f"{p}-custom-book-store", storage_type="session", data=None),
        dcc.Interval(id=f"{p}-sweep-poll", interval=800, disabled=True),
    ]


def build_fx_vol_backtest_panel(
    prefix: str,
    default_pair: str = "USDJPY",
    default_events: Sequence[str] | None = None,
    initial_pairs: Sequence[str] | None = None,
    initial_lookback: int = 365,
    prefill_custom_legs: list[dict[str, Any]] | None = None,
    prefill: Mapping[str, Any] | None = None,
) -> html.Div:
    """Build reusable, ID-prefixed FX Options & Vol Backtesting + Screener panel (V2)."""
    p = str(prefix).strip()
    pf = prefill if isinstance(prefill, Mapping) else {}
    pair_list = list(dict.fromkeys([_clean_pair(x) for x in (initial_pairs or ())] + list(EXTENDED_FX_PAIRS)))
    init_pair = _clean_pair(pf.get("pair") or default_pair)
    if init_pair not in pair_list:
        pair_list.insert(0, init_pair)
    init_struct = pf.get("structure") if pf.get("structure") in STRUCTURE_OPTIONS else "ATM Straddle"
    init_dir = pf.get("direction") if pf.get("direction") in ("long", "short", "signal") else "long"
    init_tenor = pf.get("tenor") if pf.get("tenor") in TENOR_OPTIONS else "1M"
    init_subtab = f"{p}-sub-backtest" if pf else f"{p}-sub-screener"
    ev_opts = [t for t in KNOWN_EVENT_TYPES if t != "CUSTOM"]
    ev_default = list(default_events) if default_events else [e for e in _DEFAULT_EVENTS if e in ev_opts]
    axis_opts = [{"label": k.replace("_", " ").title(), "value": k} for k in SWEEP_AXIS_DEFAULTS]

    controls = dbc.Card([
        dbc.CardHeader([
            html.Span("FX Options & Volatility Research Engine V2", className="fw-bold me-2"),
            dbc.Badge("GARMAN-KOHLHAGEN + VANNA-VOLGA", color="info", className="me-1"),
            dbc.Badge("STRICT ZERO-MOCK", color="secondary"),
            html.Span(id=f"{p}-custom-legs-badge", className="ms-2"),
            html.Span(id=f"{p}-book-badge", className="ms-2"),
        ]),
        dbc.CardBody([
            _build_primary_trade_row(p, pair_list, init_pair, init_struct, init_dir, init_tenor, initial_lookback),
            _build_drawer_toggle_bar(p),
            _build_presets_drawer(p), _build_hedge_drawer(p),
            _build_cost_drawer(p, ev_opts, ev_default), _build_port_drawer(p, pair_list, init_pair),
            _build_v2_drawer(p), _build_action_row(p),
        ], className="py-2"),
    ], className="mb-3 border-secondary")

    return html.Div([
        *_build_panel_stores(p, prefill_custom_legs),
        controls,
        _build_subtabs(p, init_subtab, ev_default, axis_opts),
    ], id=f"{p}-panel-root")


# ---------------------------------------------------------------------------
# Callback Registration (idempotent per prefix)
# ---------------------------------------------------------------------------

def register_fx_vol_backtest_callbacks(
    app: dash.Dash,
    prefix: str,
    *,
    pairs_source_id: str | None = None,
    lookback_source_id: str | None = None,
    events_source_id: str | None = None,
    handoff_store_id: str | None = None,
    custom_legs_store_id: str | None = None,
    source_tab_name: str = "fxvol",
) -> None:
    """Register all Dash callbacks for an ID-prefixed FX Vol Backtest panel."""
    p = str(prefix).strip()
    if p in _REGISTERED_PREFIXES:
        return
    _REGISTERED_PREFIXES.add(p)

    _register_drawer_and_preset_callbacks(app, p)
    _register_extra_drawer_callbacks(app, p)
    _register_screener_callbacks(app, p, pairs_source_id, events_source_id, source_tab_name)
    _register_backtest_callbacks(app, p, custom_legs_store_id, events_source_id, source_tab_name)
    _register_compare_and_replay_callbacks(app, p)
    _register_sweep_callbacks(app, p, custom_legs_store_id)
    _register_handoff_callbacks(app, p, handoff_store_id, custom_legs_store_id, lookback_source_id)


def _register_drawer_and_preset_callbacks(app: dash.Dash, p: str) -> None:
    @app.callback(
        Output(f"{p}-v2-collapse", "is_open"),
        Input(f"{p}-v2-toggle-btn", "n_clicks"),
        State(f"{p}-v2-collapse", "is_open"),
        prevent_initial_call=True,
    )
    def _toggle_v2_drawer(n, is_open):
        return (not bool(is_open)) if n else dash.no_update

    @app.callback(
        Output(f"{p}-port-collapse", "is_open", allow_duplicate=True),
        Input(f"{p}-port-toggle-btn", "n_clicks"),
        State(f"{p}-port-collapse", "is_open"),
        prevent_initial_call=True,
    )
    def _toggle_port_drawer(n, is_open):
        return (not bool(is_open)) if n else dash.no_update

    @app.callback(
        Output(f"{p}-port-collapse", "is_open", allow_duplicate=True),
        Input(f"{p}-port-mode", "value"),
        prevent_initial_call=True,
    )
    def _auto_open_port_drawer(mode_val):
        return bool(mode_val and str(mode_val) != "single_pair")

    preset_inputs = [Input(f"{p}-preset-{k}-btn", "n_clicks") for k in _DESK_PRESETS]

    @app.callback(
        [
            Output(f"{p}-port-mode", "value", allow_duplicate=True),
            Output(f"{p}-pair", "value", allow_duplicate=True),
            Output(f"{p}-short-pair", "value", allow_duplicate=True),
            Output(f"{p}-tri-cross", "value", allow_duplicate=True),
            Output(f"{p}-structure", "value", allow_duplicate=True),
            Output(f"{p}-direction", "value", allow_duplicate=True),
            Output(f"{p}-tenor", "value", allow_duplicate=True),
            Output(f"{p}-sizing-mode", "value", allow_duplicate=True),
            Output(f"{p}-port-collapse", "is_open", allow_duplicate=True),
            Output(f"{p}-book-badge", "children", allow_duplicate=True),
        ],
        preset_inputs,
        prevent_initial_call=True,
    )
    def _apply_desk_preset(*clicks):
        if not any(clicks):
            return (dash.no_update,) * 10
        trig_id = _triggered_prop_id().split(".")[0]
        key = next((k for k in _DESK_PRESETS if trig_id.endswith(f"-preset-{k}-btn")), None)
        if key is None:
            key = next((k for k, c in zip(_DESK_PRESETS, clicks) if c), None)
        if not key:
            return (dash.no_update,) * 10
        spec = _DESK_PRESETS[key]
        return (
            spec.get("port_mode", dash.no_update),
            spec.get("pair", dash.no_update),
            spec.get("short_pair", dash.no_update),
            spec.get("tri_cross", dash.no_update),
            spec.get("structure", dash.no_update),
            spec.get("direction", dash.no_update),
            spec.get("tenor", dash.no_update),
            spec.get("sizing_mode", dash.no_update),
            bool(spec.get("open_portfolio", False)),
            dbc.Badge(f"Preset: {key.upper()}", color="info"),
        )


def _register_extra_drawer_callbacks(app: dash.Dash, p: str) -> None:
    """Register collapse toggles for Presets, Hedging, Costs drawers + live summary pill."""
    for name in ("presets", "hedge", "cost"):
        @app.callback(
            Output(f"{p}-{name}-collapse", "is_open"),
            Input(f"{p}-{name}-toggle-btn", "n_clicks"),
            State(f"{p}-{name}-collapse", "is_open"),
            prevent_initial_call=True,
        )
        def _toggle_named_drawer(n, is_open):
            return (not bool(is_open)) if n else dash.no_update

    @app.callback(
        Output(f"{p}-config-summary", "children"),
        [
            Input(f"{p}-hold-mode", "value"), Input(f"{p}-delta-hedge", "value"),
            Input(f"{p}-signal-gate", "value"), Input(f"{p}-vol-tc", "value"),
            Input(f"{p}-spot-tc", "value"), Input(f"{p}-pricing-mode", "value"),
            Input(f"{p}-val-cut", "value"), Input(f"{p}-sizing-mode", "value"),
        ],
        prevent_initial_call=True,
    )
    def _update_config_summary(hm, dh, sg, vtc, stc, pm, vc, sz):
        return _format_config_summary(hm, dh, sg, vtc, stc, pm, vc, sz)


def _register_screener_callbacks(
    app: dash.Dash, p: str, pairs_source_id: str | None, events_source_id: str | None, source_tab_name: str,
) -> None:
    scr_states = [
        State(f"{p}-tenor", "value"), State(f"{p}-hv-win", "value"),
        State(f"{p}-use-bfix", "value"), State(f"{p}-bfix-cut", "value"), State(f"{p}-events", "value"),
        State(f"{p}-val-cut", "value"), State(f"{p}-strict-cut", "value"),
    ]
    if pairs_source_id:
        scr_states.append(State(pairs_source_id, "value"))
    if events_source_id:
        scr_states.append(State(events_source_id, "value"))

    @app.callback(
        [Output(f"{p}-screener-store", "data"), Output(f"{p}-view-screener", "children"),
         Output(f"{p}-scr-select", "options"), Output(f"{p}-scr-select", "value")],
        Input(f"{p}-run-scr-btn", "n_clicks"),
        scr_states,
        prevent_initial_call=True,
    )
    def _run_screener(n_clicks, tenor, hv_win, use_bfix, bfix_cut, local_events, val_cut, strict_cut, *extra):
        if not n_clicks:
            return dash.no_update, dash.no_update, dash.no_update, dash.no_update
        idx = 0
        src_pairs = extra[idx] if pairs_source_id else None
        if pairs_source_id:
            idx += 1
        src_events = extra[idx] if events_source_id else None
        pairs = [_clean_pair(x) for x in (src_pairs or [])] or list(DEFAULT_FX_VOL_UNIVERSE[:10]) + ["XAUUSD"]
        ev = list(local_events or src_events or _DEFAULT_EVENTS)
        cut_clean = str(bfix_cut or "").strip().upper() or None
        try:
            from src.analytics.engines.fx_vol_screener_engine import screen_fx_vol_mispricing
            res = screen_fx_vol_mispricing(
                pairs=pairs, tenor=tenor or "1M", lookback_days=252,
                event_types=ev, hv_window=max(5, int(hv_win or 21)),
                use_asia_bfix=bool(use_bfix), bfix_cut=cut_clean,
                val_cut=str(val_cut or "BGN"), strict_cut=bool(strict_cut),
            )
            df = res.get("df_screener") if isinstance(res, dict) else pd.DataFrame()
            rows = _df_to_records(df)
            payload = _sanitize_json_obj({
                "data_status": str((res or {}).get("status", "UNAVAILABLE")).upper(),
                "warnings": list((res or {}).get("warnings") or []),
                "as_of_date": (res or {}).get("as_of_date"),
                "rows": rows,
            })
        except Exception as exc:
            payload = {"data_status": "UNAVAILABLE", "warnings": [f"Screener failed: {exc}"], "as_of_date": None, "rows": []}
        opts = [
            {"label": f"{r.get('pair')} — {r.get('signal_label','NEUTRAL')} ({r.get('suggested_structure') or 'ATM Straddle'})", "value": r.get("pair")}
            for r in payload["rows"] if r.get("pair")
        ]
        top_val = opts[0]["value"] if opts else None
        return payload, _build_screener_view(payload, p), opts, top_val

    rv_states = [
        State(f"{p}-tenor", "value"), State(f"{p}-hv-win", "value"),
        State(f"{p}-val-cut", "value"), State(f"{p}-strict-cut", "value"),
        State(f"{p}-rv-screener-store", "data"),
    ]
    if pairs_source_id:
        rv_states.append(State(pairs_source_id, "value"))

    @app.callback(
        [
            Output(f"{p}-rv-screener-store", "data"),
            Output(f"{p}-view-rv-screeners", "children"),
            Output(f"{p}-pair-rv-select", "options"),
            Output(f"{p}-pair-rv-select", "value"),
            Output(f"{p}-tri-rv-select", "options"),
            Output(f"{p}-tri-rv-select", "value"),
        ],
        [Input(f"{p}-run-pair-rv-btn", "n_clicks"), Input(f"{p}-run-tri-rv-btn", "n_clicks")],
        rv_states,
        prevent_initial_call=True,
    )
    def _run_rv_screeners(n_pair, n_tri, tenor, hv_win, val_cut, strict_cut, prev_store, *extra):
        if not n_pair and not n_tri:
            return (dash.no_update,) * 6
        trig = _triggered_prop_id().split(".")[0]
        run_pair = ("pair-rv-btn" in trig) or (bool(n_pair) and not trig)
        run_tri = ("tri-rv-btn" in trig) or (bool(n_tri) and not trig)

        src_pairs = extra[0] if pairs_source_id else None
        pairs = [_clean_pair(x) for x in (src_pairs or [])] or ["EURUSD", "USDJPY", "GBPUSD", "AUDUSD", "USDCNH", "USDKRW"]
        prev = dict(prev_store or {})
        pair_rows = list(prev.get("pair_rv_rows") or [])
        tri_rows = list(prev.get("tri_rv_rows") or [])
        warns: list[str] = []
        status = "VALID"
        vcut = str(val_cut or "BGN")

        try:
            from src.analytics.engines.fx_vol_screener_engine import screen_pair_rv_vrp, screen_triangle_correlation_rv

            if run_pair:
                df_prv = screen_pair_rv_vrp(
                    pairs=pairs, tenor=tenor or "1M", lookback_days=252,
                    val_cut=vcut, strict_cut=bool(strict_cut), hv_window=max(5, int(hv_win or 21)),
                )
                pair_rows = _df_to_records(df_prv)
                status = str(df_prv.attrs.get("status", status))
                warns.extend(str(w) for w in (df_prv.attrs.get("warnings") or []))
            if run_tri:
                df_tri = screen_triangle_correlation_rv(
                    tenor=tenor or "1M", lookback_days=252,
                    val_cut=vcut, strict_cut=bool(strict_cut), hv_window=max(5, int(hv_win or 21)),
                )
                tri_rows = _df_to_records(df_tri)
                tri_st = str(df_tri.attrs.get("status", status))
                if tri_st == "UNAVAILABLE" and not pair_rows:
                    status = "UNAVAILABLE"
                elif tri_st == "DEGRADED" and status == "VALID":
                    status = "DEGRADED"
                warns.extend(str(w) for w in (df_tri.attrs.get("warnings") or []))
        except Exception as exc:
            status = "UNAVAILABLE"
            warns.append(f"RV screener failed: {exc}")

        payload = _sanitize_json_obj({
            "data_status": status.upper(),
            "val_cut": vcut,
            "warnings": list(dict.fromkeys(warns)),
            "pair_rv_rows": pair_rows,
            "tri_rv_rows": tri_rows,
        })
        prv_opts = [
            {"label": f"{r.get('long_pair')}/{r.get('short_pair')} — {r.get('signal_label')} (VRP Δ={_fmt_num(r.get('vrp_spread_diff'),'',2,True)})",
             "value": f"{r.get('long_pair')}|{r.get('short_pair')}"}
            for r in pair_rows if r.get("long_pair") and r.get("short_pair")
        ]
        tri_opts = [
            {"label": f"{r.get('cross_pair')} ({r.get('leg1_pair')}/{r.get('leg2_pair')}) — {r.get('signal_label')} (Δρ={_fmt_num(r.get('corr_spread'),'',2,True)})",
             "value": str(r.get("cross_pair"))}
            for r in tri_rows if r.get("cross_pair")
        ]
        return (
            payload, _build_rv_screeners_view(payload, p),
            prv_opts, (prv_opts[0]["value"] if prv_opts else None),
            tri_opts, (tri_opts[0]["value"] if tri_opts else None),
        )

    @app.callback(
        [
            Output(f"{p}-port-mode", "value", allow_duplicate=True),
            Output(f"{p}-pair", "value", allow_duplicate=True),
            Output(f"{p}-short-pair", "value", allow_duplicate=True),
            Output(f"{p}-tri-cross", "value", allow_duplicate=True),
            Output(f"{p}-tri-corr-dir", "value", allow_duplicate=True),
            Output(f"{p}-structure", "value", allow_duplicate=True),
            Output(f"{p}-direction", "value", allow_duplicate=True),
            Output(f"{p}-tenor", "value", allow_duplicate=True),
            Output(f"{p}-sizing-mode", "value", allow_duplicate=True),
            Output(f"{p}-custom-book-store", "data", allow_duplicate=True),
            Output(f"{p}-book-badge", "children", allow_duplicate=True),
            Output(f"{p}-subtabs", "active_tab", allow_duplicate=True),
        ],
        [
            Input(f"{p}-scr-load-btn", "n_clicks"),
            Input(f"{p}-load-pair-rv-btn", "n_clicks"),
            Input(f"{p}-load-tri-rv-btn", "n_clicks"),
        ],
        [
            State(f"{p}-scr-select", "value"), State(f"{p}-screener-store", "data"),
            State(f"{p}-pair-rv-select", "value"), State(f"{p}-tri-rv-select", "value"),
            State(f"{p}-rv-screener-store", "data"),
        ],
        prevent_initial_call=True,
    )
    def _load_screened_into_backtest(n_scr, n_prv, n_tri, sel_pair, scr_data, sel_prv, sel_tri, rv_data):
        if not any((n_scr, n_prv, n_tri)):
            return (dash.no_update,) * 12
        trig = _triggered_prop_id().split(".")[0]

        if "load-pair-rv-btn" in trig or (bool(n_prv) and not trig and sel_prv):
            if not sel_prv or "|" not in str(sel_prv):
                return (dash.no_update,) * 12
            lp, sp = str(sel_prv).split("|", 1)
            row = next((r for r in (rv_data or {}).get("pair_rv_rows", []) if r.get("long_pair") == lp and r.get("short_pair") == sp), {})
            tenor = row.get("tenor") if row.get("tenor") in TENOR_OPTIONS else "1M"
            return (
                "pair_rv", _clean_pair(lp), _clean_pair(sp), dash.no_update, dash.no_update,
                "ATM Straddle", "long", tenor, "constant_vega", None,
                dbc.Badge(f"Loaded Pair RV: +{lp}/-{sp}", color="success"), f"{p}-sub-backtest",
            )

        if "load-tri-rv-btn" in trig or (bool(n_tri) and not trig and sel_tri):
            if not sel_tri:
                return (dash.no_update,) * 12
            cross = _clean_pair(sel_tri)
            row = next((r for r in (rv_data or {}).get("tri_rv_rows", []) if _clean_pair(r.get("cross_pair")) == cross), {})
            tenor = row.get("tenor") if row.get("tenor") in TENOR_OPTIONS else "1M"
            sig = str(row.get("signal_label") or "").upper()
            c_dir = "short" if "SELL" in sig else "long"
            sug_legs_raw = row.get("suggested_legs")
            parsed_legs = None
            if isinstance(sug_legs_raw, str) and sug_legs_raw.startswith("["):
                try:
                    parsed_legs = json.loads(sug_legs_raw)
                except Exception:
                    parsed_legs = None
            elif isinstance(sug_legs_raw, list):
                parsed_legs = sug_legs_raw
            return (
                "triangle_dispersion", cross, dash.no_update, cross, c_dir,
                "ATM Straddle", c_dir, tenor, "constant_vega", parsed_legs,
                dbc.Badge(f"Loaded Triangle: {cross} ({c_dir.upper()})", color="success"), f"{p}-sub-backtest",
            )

        if not sel_pair:
            return (dash.no_update,) * 12
        row = next((r for r in (scr_data or {}).get("rows", []) if r.get("pair") == sel_pair), {})
        sug = str(row.get("suggested_structure") or "ATM Straddle")
        direction = "short" if ("SHORT" in sug.upper() or str(row.get("signal_label", "")).upper() == "RICH VOL") else "long"
        matched_struct = next((s for s in STRUCTURE_OPTIONS if s.lower() in sug.lower()), "ATM Straddle")
        return (
            "single_pair", _clean_pair(sel_pair), dash.no_update, dash.no_update, dash.no_update,
            matched_struct, direction, dash.no_update, dash.no_update, None,
            dbc.Badge(f"Single Pair: {_clean_pair(sel_pair)}", color="secondary"), f"{p}-sub-backtest",
        )

    @app.callback(
        [Output("global-state", "data", allow_duplicate=True), Output(f"{p}-stage-feedback", "children", allow_duplicate=True)],
        Input(f"{p}-scr-stage-btn", "n_clicks"),
        [State(f"{p}-scr-select", "value"), State(f"{p}-screener-store", "data"),
         State(f"{p}-notional", "value"), State("global-state", "data")],
        prevent_initial_call=True,
    )
    def _stage_screener_ticket(n_clicks, sel_pair, store_data, notional, global_state):
        if not n_clicks or not sel_pair:
            return dash.no_update, dash.no_update
        row = next((r for r in (store_data or {}).get("rows", []) if r.get("pair") == sel_pair), {})
        sig = str(row.get("signal_label") or "NEUTRAL").upper()
        direction = "SHORT" if sig == "RICH VOL" else "LONG"
        tenor = str(row.get("tenor") or "1M")
        ticket = TradeTicket(
            symbol=_clean_pair(sel_pair), asset_class="commodity" if "XAU" in str(sel_pair).upper() else "fx",
            direction=direction, notional=float(notional or 10_000_000.0),
            entry_level=_safe_float(row.get("spot")), horizon_days=TENOR_DAYS_MAP.get(tenor, 30),
            strategy=str(row.get("suggested_structure") or f"fx_vol_{tenor}"),
            conviction=_safe_float(row.get("opportunity_score")),
            source_tab=f"{source_tab_name}_vol_screener",
            rationale=f"{sig}: IV={_fmt_num(row.get('iv_pct'),'%')}, HV21={_fmt_num(row.get('hv21_pct'),'%')}, VRP={_fmt_num(row.get('vrp_pts'),' pts',2,True)}, BE={_fmt_num(row.get('straddle_be_pct'),'%')}",
        )
        return merge_ticket_into_global_state(global_state, ticket), dbc.Badge(f"Staged {ticket.direction} {ticket.symbol} ({ticket.ticket_id})", color="success")

    @app.callback(
        [Output("global-state", "data", allow_duplicate=True), Output(f"{p}-stage-feedback", "children", allow_duplicate=True)],
        Input(f"{p}-promote-tracker-btn", "n_clicks"),
        [State(f"{p}-pair", "value"), State(f"{p}-structure", "value"), State(f"{p}-direction", "value"),
         State(f"{p}-tenor", "value"), State(f"{p}-notional", "value"), State(f"{p}-port-mode", "value"),
         State(f"{p}-short-pair", "value"), State(f"{p}-tri-cross", "value"),
         State(f"{p}-bt-store", "data"), State("global-state", "data")],
        prevent_initial_call=True,
    )
    def _promote_vol_backtest_to_tracker(n_clicks, pair, structure, direction, tenor, notional, port_mode, short_pair, tri_cross, bt_data, global_state):
        if not n_clicks or not pair:
            return dash.no_update, dash.no_update
        from src.data import unified_dao as _udao
        mode = str(port_mode or "single_pair")
        sym_raw = tri_cross if mode == "triangle_dispersion" else pair
        clean = _clean_pair(sym_raw)
        mf = (bt_data or {}).get("metrics_full") or {}
        mo = (bt_data or {}).get("metrics_oos") or {}
        strat_label = f"{mode}: {clean}" + (f" vs {_clean_pair(short_pair)}" if mode == "pair_rv" else f" {structure or 'ATM Straddle'}") + f" ({tenor or '1M'})"
        struct_l = str(structure or "ATM Straddle").lower()
        itype = "digital" if "digital" in struct_l else ("rko" if "rko" in struct_l else ("dnt" if "dnt" in struct_l else "vanilla_option"))
        bt_summary = {
            "sharpe": _safe_float(_pick(mf, "sharpe")),
            "oos_sharpe": _safe_float(_pick(mo, "sharpe")),
            "hit_rate_pct": _safe_float(_pick(mf, "be_beat_rate_pct", "win_rate_pct")),
            "max_dd_pct": _safe_float(_pick(mf, "max_drawdown_pct", "max_dd_pct")),
            "total_return_pct": _safe_float(_pick(mf, "total_return_pct")),
        }
        ticket = TradeTicket(
            symbol=f"{clean} Curncy" if "XAU" not in clean else f"{clean} Curncy",
            asset_class="commodity" if "XAU" in clean else "fx",
            instrument_type=itype,
            direction="SHORT" if str(direction).lower() == "short" else "LONG",
            notional=float(notional or 10_000_000.0),
            horizon_days=TENOR_DAYS_MAP.get(str(tenor or "1M"), 30),
            strategy=strat_label,
            source_tab=f"{source_tab_name}_vol_backtest",
            backtest_target="fx_vol",
            option_spec={"pair": clean, "structure": structure or "ATM Straddle", "tenor": str(tenor or "1M")},
            backtest_summary={k: v for k, v in bt_summary.items() if v is not None},
            tracker_status="Backtested",
            rationale=(
                f"FX Vol Backtest ({mode}): Full Sharpe={_fmt_num(_pick(mf,'sharpe'))}, "
                f"OOS Sharpe={_fmt_num(_pick(mo,'sharpe'))}, BE Beat={_fmt_num(_pick(mf,'be_beat_rate_pct'),'%',1)}"
            ),
        )
        try:
            _udao.trading.upsert_tracked_idea(ticket, status="Backtested")
            fb = html.Span([
                dbc.Badge(f"Tracked {ticket.symbol} ({ticket.ticket_id})", color="success", className="me-2"),
                dcc.Link("Open Tracker →", href="/funnel", className="small text-info fw-semibold"),
            ])
        except Exception as exc:
            fb = dbc.Badge(f"Tracker save failed: {exc}", color="danger")
        return merge_ticket_into_global_state(global_state, ticket), fb


def _register_backtest_callbacks(
    app: dash.Dash, p: str, custom_legs_store_id: str | None, events_source_id: str | None, source_tab_name: str,
) -> None:
    bt_states = [
        State(f"{p}-pair", "value"), State(f"{p}-structure", "value"), State(f"{p}-direction", "value"),
        State(f"{p}-tenor", "value"), State(f"{p}-hold-mode", "value"), State(f"{p}-hold-days", "value"),
        State(f"{p}-delta-hedge", "value"), State(f"{p}-hedge-band", "value"),
        State(f"{p}-signal-gate", "value"), State(f"{p}-signal-thr", "value"),
        State(f"{p}-hv-win", "value"), State(f"{p}-hv-est", "value"), State(f"{p}-events", "value"),
        State(f"{p}-ev-pre", "value"), State(f"{p}-ev-post", "value"),
        State(f"{p}-sl", "value"), State(f"{p}-tp", "value"),
        State(f"{p}-vol-tc", "value"), State(f"{p}-spot-tc", "value"),
        State(f"{p}-notional", "value"), State(f"{p}-is-ratio", "value"),
        State(f"{p}-wf-mode", "value"), State(f"{p}-wf-folds", "value"),
        State(f"{p}-use-bfix", "value"), State(f"{p}-bfix-cut", "value"),
        State(f"{p}-lookback", "value"), State(f"{p}-custom-legs-local", "data"),
        # V2 & Portfolio States
        State(f"{p}-port-mode", "value"), State(f"{p}-short-pair", "value"),
        State(f"{p}-tri-cross", "value"), State(f"{p}-tri-corr-dir", "value"),
        State(f"{p}-basket-pairs", "value"), State(f"{p}-basket-topk", "value"),
        State(f"{p}-use-net-hedge", "value"), State(f"{p}-val-cut", "value"),
        State(f"{p}-strict-cut", "value"), State(f"{p}-pricing-mode", "value"),
        State(f"{p}-vv-atten", "value"), State(f"{p}-smile-dyn", "value"),
        State(f"{p}-use-var-cal", "value"), State(f"{p}-weekend-wt", "value"),
        State(f"{p}-sizing-mode", "value"), State(f"{p}-target-vega", "value"),
        State(f"{p}-ww-ra", "value"), State(f"{p}-use-bfix-tn", "value"),
        State(f"{p}-dyn-tc", "value"), State(f"{p}-max-vega-cap", "value"),
        State(f"{p}-target-vol", "value"), State(f"{p}-max-dd-stop", "value"),
        State(f"{p}-nested-wf", "value"), State(f"{p}-custom-book-store", "data"),
    ]
    if custom_legs_store_id:
        bt_states.append(State(custom_legs_store_id, "data"))

    @app.callback(
        [Output(f"{p}-bt-store", "data"), Output(f"{p}-view-backtest", "children"),
         Output(f"{p}-view-greeks", "children"), Output(f"{p}-view-events", "children"),
         Output(f"{p}-view-wf", "children"), Output(f"{p}-subtabs", "active_tab", allow_duplicate=True)],
        Input(f"{p}-run-bt-btn", "n_clicks"),
        bt_states,
        prevent_initial_call=True,
    )
    def _run_backtest(
        n_clicks, pair, structure, direction, tenor, hold_mode, hold_days, delta_hedge, hedge_band,
        signal_gate, signal_thr, hv_win, hv_est, ev_types, ev_pre, ev_post, sl, tp,
        vol_tc, spot_tc, notional, is_ratio, wf_mode, wf_folds, use_bfix, bfix_cut,
        lookback, local_legs,
        port_mode, short_pair, tri_cross, tri_corr_dir, basket_pairs, basket_topk, use_net_hedge,
        val_cut, strict_cut, pricing_mode, vv_atten, smile_dyn, use_var_cal, weekend_wt,
        sizing_mode, target_vega, ww_ra, use_bfix_tn, dyn_tc, max_vega_cap, target_vol, max_dd_stop,
        nested_wf, book_legs, *extra,
    ):
        if not n_clicks:
            return (dash.no_update,) * 6
        ext_legs = extra[0] if custom_legs_store_id else None
        legs = ext_legs if (isinstance(ext_legs, list) and ext_legs) else local_legs
        cfg_dict = _build_config_kwargs(
            pair, structure, direction, tenor, hold_mode, hold_days, delta_hedge, hedge_band,
            signal_gate, signal_thr, hv_win, hv_est, ev_types, ev_pre, ev_post, sl, tp,
            vol_tc, spot_tc, notional, is_ratio, wf_mode, wf_folds, use_bfix, bfix_cut, lookback, legs,
            val_cut=val_cut, strict_cut=bool(strict_cut), use_variance_calendar=bool(use_var_cal),
            weekend_weight=weekend_wt, smile_dynamics=smile_dyn, pricing_mode=pricing_mode,
            vv_attenuation=vv_atten, sizing_mode=sizing_mode, target_vega_usd=target_vega,
            ww_risk_aversion=ww_ra, use_bfix_tn_funding=bool(use_bfix_tn), dynamic_tc_regime=bool(dyn_tc),
        )
        try:
            payload = _run_panel_backtest(
                cfg_dict,
                port_mode=port_mode or "single_pair",
                short_pair=short_pair or "EURUSD",
                tri_cross=tri_cross or "AUDJPY",
                tri_corr_dir=tri_corr_dir or "long",
                basket_pairs=basket_pairs,
                basket_topk=int(basket_topk or 3),
                use_net_hedge=bool(use_net_hedge),
                max_net_vega_usd=_safe_float(max_vega_cap),
                target_ann_vol_pct=_safe_float(target_vol),
                max_drawdown_stop_pct=_safe_float(max_dd_stop),
                use_nested_wf=bool(nested_wf),
                book_legs=book_legs if isinstance(book_legs, list) else None,
            )
        except Exception as exc:
            payload = {
                "config": _sanitize_json_obj(cfg_dict), "data_status": "UNAVAILABLE",
                "warnings": [f"Backtest failed: {exc}"], "provenance": {},
                "metrics_full": {}, "metrics_is": {}, "metrics_oos": {},
                "daily": [], "trades": [], "trade_paths": {}, "wf_folds": [],
                "event_breakdown": [], "regime_breakdown": [],
                "ccy_exposures": [], "leg_attribution": [],
            }
        return (
            payload,
            _build_backtest_view(payload, p, cfg_dict["event_types"]),
            _build_greeks_view(payload),
            _build_event_regime_view(payload, p),
            _build_wf_section(payload, p),
            f"{p}-sub-backtest",
        )

    @app.callback(
        [Output("global-state", "data", allow_duplicate=True), Output(f"{p}-stage-feedback", "children", allow_duplicate=True)],
        Input(f"{p}-stage-bt-btn", "n_clicks"),
        [State(f"{p}-pair", "value"), State(f"{p}-structure", "value"), State(f"{p}-direction", "value"),
         State(f"{p}-tenor", "value"), State(f"{p}-notional", "value"), State(f"{p}-port-mode", "value"),
         State(f"{p}-short-pair", "value"), State(f"{p}-tri-cross", "value"),
         State(f"{p}-bt-store", "data"), State("global-state", "data")],
        prevent_initial_call=True,
    )
    def _stage_backtest_ticket(n_clicks, pair, structure, direction, tenor, notional, port_mode, short_pair, tri_cross, bt_data, global_state):
        if not n_clicks or not pair:
            return dash.no_update, dash.no_update
        mode = str(port_mode or "single_pair")
        sym_raw = tri_cross if mode == "triangle_dispersion" else pair
        clean = _clean_pair(sym_raw)
        mf = (bt_data or {}).get("metrics_full") or {}
        mo = (bt_data or {}).get("metrics_oos") or {}
        strat_label = f"{mode}: {clean}" + (f" vs {_clean_pair(short_pair)}" if mode == "pair_rv" else f" {structure or 'ATM Straddle'}") + f" ({tenor or '1M'})"
        ticket = TradeTicket(
            symbol=clean, asset_class="commodity" if "XAU" in clean else "fx",
            direction="SHORT" if str(direction).lower() == "short" else "LONG",
            notional=float(notional or 10_000_000.0),
            horizon_days=TENOR_DAYS_MAP.get(str(tenor or "1M"), 30),
            strategy=strat_label,
            source_tab=f"{source_tab_name}_vol_backtest",
            rationale=(
                f"FX Vol Backtest ({mode}): Full Sharpe={_fmt_num(_pick(mf,'sharpe'))}, "
                f"OOS Sharpe={_fmt_num(_pick(mo,'sharpe'))}, BE Beat={_fmt_num(_pick(mf,'be_beat_rate_pct'),'%',1)}, "
                f"TC Saved=${_fmt_num(_pick(mf,'netting_tc_saved_usd'),'',0)}"
            ),
        )
        return merge_ticket_into_global_state(global_state, ticket), dbc.Badge(f"Staged {ticket.direction} {ticket.symbol} ({ticket.ticket_id})", color="success")

    @app.callback(
        [Output("global-state", "data", allow_duplicate=True), Output(f"{p}-stage-feedback", "children", allow_duplicate=True)],
        Input(f"{p}-promote-tracker-btn", "n_clicks"),
        [State(f"{p}-pair", "value"), State(f"{p}-structure", "value"), State(f"{p}-direction", "value"),
         State(f"{p}-tenor", "value"), State(f"{p}-notional", "value"), State(f"{p}-port-mode", "value"),
         State(f"{p}-short-pair", "value"), State(f"{p}-tri-cross", "value"),
         State(f"{p}-bt-store", "data"), State("global-state", "data")],
        prevent_initial_call=True,
    )
    def _promote_vol_backtest_to_tracker(n_clicks, pair, structure, direction, tenor, notional, port_mode, short_pair, tri_cross, bt_data, global_state):
        if not n_clicks or not pair:
            return dash.no_update, dash.no_update
        from src.data import unified_dao as _udao
        mode = str(port_mode or "single_pair")
        sym_raw = tri_cross if mode == "triangle_dispersion" else pair
        clean = _clean_pair(sym_raw)
        mf = (bt_data or {}).get("metrics_full") or {}
        mo = (bt_data or {}).get("metrics_oos") or {}
        strat_label = f"{mode}: {clean}" + (f" vs {_clean_pair(short_pair)}" if mode == "pair_rv" else f" {structure or 'ATM Straddle'}") + f" ({tenor or '1M'})"
        struct_l = str(structure or "ATM Straddle").lower()
        itype = "digital" if "digital" in struct_l else ("rko" if "rko" in struct_l else ("dnt" if "dnt" in struct_l else "vanilla_option"))
        bt_summary = {
            "sharpe": _safe_float(_pick(mf, "sharpe")),
            "oos_sharpe": _safe_float(_pick(mo, "sharpe")),
            "hit_rate_pct": _safe_float(_pick(mf, "be_beat_rate_pct", "win_rate_pct")),
            "max_dd_pct": _safe_float(_pick(mf, "max_drawdown_pct", "max_dd_pct")),
            "total_return_pct": _safe_float(_pick(mf, "total_return_pct")),
        }
        ticket = TradeTicket(
            symbol=f"{clean} Curncy" if "XAU" not in clean else f"{clean} Curncy",
            asset_class="commodity" if "XAU" in clean else "fx",
            instrument_type=itype,
            direction="SHORT" if str(direction).lower() == "short" else "LONG",
            notional=float(notional or 10_000_000.0),
            horizon_days=TENOR_DAYS_MAP.get(str(tenor or "1M"), 30),
            strategy=strat_label,
            source_tab=f"{source_tab_name}_vol_backtest",
            backtest_target="fx_vol",
            option_spec={"pair": clean, "structure": structure or "ATM Straddle", "tenor": str(tenor or "1M")},
            backtest_summary={k: v for k, v in bt_summary.items() if v is not None},
            tracker_status="Backtested",
            rationale=(
                f"FX Vol Backtest ({mode}): Full Sharpe={_fmt_num(_pick(mf,'sharpe'))}, "
                f"OOS Sharpe={_fmt_num(_pick(mo,'sharpe'))}, BE Beat={_fmt_num(_pick(mf,'be_beat_rate_pct'),'%',1)}"
            ),
        )
        try:
            _udao.trading.upsert_tracked_idea(ticket, status="Backtested")
            fb = html.Span([
                dbc.Badge(f"Tracked {ticket.symbol} ({ticket.ticket_id})", color="success", className="me-2"),
                dcc.Link("Open Tracker →", href="/funnel", className="small text-info fw-semibold"),
            ])
        except Exception as exc:
            fb = dbc.Badge(f"Tracker save failed: {exc}", color="danger")
        return merge_ticket_into_global_state(global_state, ticket), fb


def _register_compare_and_replay_callbacks(app: dash.Dash, p: str) -> None:
    @app.callback(
        [
            Output(f"{p}-pinned-runs-store", "data"),
            Output(f"{p}-view-compare", "children"),
            Output(f"{p}-pin-badge", "children"),
        ],
        [Input(f"{p}-pin-run-btn", "n_clicks"), Input(f"{p}-clear-pins-btn", "n_clicks")],
        [State(f"{p}-bt-store", "data"), State(f"{p}-pinned-runs-store", "data")],
        prevent_initial_call=True,
    )
    def _manage_pinned_runs(n_pin, n_clear, bt_data, current_pins):
        if not n_pin and not n_clear:
            return dash.no_update, dash.no_update, dash.no_update
        trig = _triggered_prop_id().split(".")[0]
        if "clear-pins-btn" in trig or (bool(n_clear) and not trig):
            return [], build_comparison_overlay([], p), dbc.Badge(f"Pinned: 0/{_MAX_PINNED_RUNS}", color="dark")
        pins = pin_run_to_history(current_pins, bt_data, max_pins=_MAX_PINNED_RUNS)
        return pins, build_comparison_overlay(pins, p), dbc.Badge(f"Pinned: {len(pins)}/{_MAX_PINNED_RUNS}", color="warning" if pins else "dark")

    grid_inputs = [
        Input(f"{p}-trades-grid", "selectedRows"),
        Input(f"{p}-trades-grid", "cellClicked"),
    ]
    if not HAS_AG_GRID:
        grid_inputs.extend([
            Input(f"{p}-trades-grid", "selected_rows"),
            Input(f"{p}-trades-grid", "active_cell"),
        ])

    @app.callback(
        Output(f"{p}-replay-trade-select", "value"),
        grid_inputs,
        [State(f"{p}-bt-store", "data"), State(f"{p}-trades-grid", "rowData"), State(f"{p}-replay-trade-select", "value")],
        prevent_initial_call=True,
    )
    def _sync_replay_select_from_grid(*args):
        """Acyclic Step 1: Blotter row click updates replay dropdown without self-cycle."""
        if HAS_AG_GRID:
            sel_rows_ag, cell_clicked, bt_data, grid_rows, cur_val = args
            sel_rows_dt, active_cell = None, None
        else:
            sel_rows_ag, cell_clicked, sel_rows_dt, active_cell, bt_data, grid_rows, cur_val = args
        if not isinstance(bt_data, Mapping) or not (bt_data.get("trade_paths") or {}):
            return dash.no_update
        rows_pool = list(grid_rows or bt_data.get("trades") or [])
        trig = _triggered_prop_id()

        def _cid_at_idx(idx_val: Any) -> str | None:
            try:
                ii = int(idx_val)
            except (TypeError, ValueError):
                return None
            if 0 <= ii < len(rows_pool) and isinstance(rows_pool[ii], Mapping):
                c = rows_pool[ii].get("cohort_id")
                return str(c) if c is not None else None
            return None

        chosen_cid: str | None = None
        if trig.endswith(".selectedRows") or (not trig and isinstance(sel_rows_ag, list) and sel_rows_ag):
            if isinstance(sel_rows_ag, list) and sel_rows_ag and isinstance(sel_rows_ag[0], Mapping):
                c = sel_rows_ag[0].get("cohort_id")
                chosen_cid = str(c) if c is not None else None
        if chosen_cid is None and (trig.endswith(".cellClicked") or (not trig and isinstance(cell_clicked, Mapping) and cell_clicked)):
            if isinstance(cell_clicked, Mapping):
                d = cell_clicked.get("data")
                if isinstance(d, Mapping) and d.get("cohort_id") is not None:
                    chosen_cid = str(d["cohort_id"])
                elif cell_clicked.get("rowIndex") is not None:
                    chosen_cid = _cid_at_idx(cell_clicked.get("rowIndex"))
        if chosen_cid is None and (trig.endswith(".selected_rows") or (not trig and isinstance(sel_rows_dt, list) and sel_rows_dt)):
            if isinstance(sel_rows_dt, list) and sel_rows_dt:
                chosen_cid = _cid_at_idx(sel_rows_dt[0])
        if chosen_cid is None and (trig.endswith(".active_cell") or (not trig and isinstance(active_cell, Mapping) and active_cell)):
            if isinstance(active_cell, Mapping) and active_cell.get("row") is not None:
                chosen_cid = _cid_at_idx(active_cell.get("row"))
        if chosen_cid is None or str(chosen_cid) == str(cur_val):
            return dash.no_update
        return chosen_cid

    @app.callback(
        Output(f"{p}-trade-replay-container", "children"),
        Input(f"{p}-replay-trade-select", "value"),
        State(f"{p}-bt-store", "data"),
        prevent_initial_call=True,
    )
    def _update_trade_replay(select_val, bt_data):
        """Acyclic Step 2: Replay dropdown renders lifecycle chart (no Output back to dropdown)."""
        if not isinstance(bt_data, Mapping) or not (bt_data.get("trade_paths") or {}):
            return _build_trade_replay_view(bt_data, None)
        if select_val in (None, ""):
            return dash.no_update
        return _build_trade_replay_view(bt_data, str(select_val))


def _register_sweep_callbacks(app: dash.Dash, p: str, custom_legs_store_id: str | None) -> None:
    @app.callback(Output(f"{p}-sw-x-vals", "value"), Input(f"{p}-sw-x-param", "value"), prevent_initial_call=True)
    def _default_x_vals(param):
        return SWEEP_AXIS_DEFAULTS.get(param or "", "")

    @app.callback(Output(f"{p}-sw-y-vals", "value"), Input(f"{p}-sw-y-param", "value"), prevent_initial_call=True)
    def _default_y_vals(param):
        return SWEEP_AXIS_DEFAULTS.get(param or "", "")

    sw_states = [
        State(f"{p}-sw-x-param", "value"), State(f"{p}-sw-x-vals", "value"),
        State(f"{p}-sw-y-param", "value"), State(f"{p}-sw-y-vals", "value"), State(f"{p}-sw-metric", "value"),
        State(f"{p}-pair", "value"), State(f"{p}-structure", "value"), State(f"{p}-direction", "value"),
        State(f"{p}-tenor", "value"), State(f"{p}-hold-mode", "value"), State(f"{p}-hold-days", "value"),
        State(f"{p}-delta-hedge", "value"), State(f"{p}-hedge-band", "value"),
        State(f"{p}-signal-gate", "value"), State(f"{p}-signal-thr", "value"),
        State(f"{p}-hv-win", "value"), State(f"{p}-hv-est", "value"), State(f"{p}-events", "value"),
        State(f"{p}-ev-pre", "value"), State(f"{p}-ev-post", "value"),
        State(f"{p}-sl", "value"), State(f"{p}-tp", "value"),
        State(f"{p}-vol-tc", "value"), State(f"{p}-spot-tc", "value"),
        State(f"{p}-notional", "value"), State(f"{p}-is-ratio", "value"),
        State(f"{p}-wf-mode", "value"), State(f"{p}-wf-folds", "value"),
        State(f"{p}-use-bfix", "value"), State(f"{p}-bfix-cut", "value"),
        State(f"{p}-lookback", "value"), State(f"{p}-custom-legs-local", "data"),
        State(f"{p}-val-cut", "value"), State(f"{p}-strict-cut", "value"),
        State(f"{p}-use-var-cal", "value"), State(f"{p}-weekend-wt", "value"),
        State(f"{p}-smile-dyn", "value"), State(f"{p}-pricing-mode", "value"),
        State(f"{p}-vv-atten", "value"), State(f"{p}-sizing-mode", "value"),
        State(f"{p}-target-vega", "value"), State(f"{p}-ww-ra", "value"),
        State(f"{p}-use-bfix-tn", "value"), State(f"{p}-dyn-tc", "value"),
    ]
    if custom_legs_store_id:
        sw_states.append(State(custom_legs_store_id, "data"))

    @app.callback(
        [Output(f"{p}-sweep-job-store", "data"), Output(f"{p}-sweep-poll", "disabled"), Output(f"{p}-sweep-status", "children")],
        Input(f"{p}-run-sw-btn", "n_clicks"),
        sw_states,
        prevent_initial_call=True,
    )
    def _launch_async_sweep(n_clicks, x_param, x_raw, y_param, y_raw, metric, *cfg_args):
        if not n_clicks:
            return dash.no_update, dash.no_update, dash.no_update
        if x_param == y_param:
            return None, True, dbc.Alert("X and Y sweep parameters must be different.", color="warning", className="py-1 px-2 mb-0")
        try:
            x_vals = _parse_axis_values(x_param, x_raw)
            y_vals = _parse_axis_values(y_param, y_raw)
            if not x_vals or not y_vals:
                raise ValueError("Provide at least one value per axis.")
            if len(x_vals) * len(y_vals) > 64:
                raise ValueError(f"Grid too large ({len(x_vals)*len(y_vals)} cells); cap at 64 cells.")
        except Exception as exc:
            return None, True, dbc.Alert(f"Invalid sweep grid: {exc}", color="danger", className="py-1 px-2 mb-0")
        legs_local = cfg_args[26]
        v2_args = cfg_args[27:39]
        ext_legs = cfg_args[39] if custom_legs_store_id and len(cfg_args) > 39 else None
        legs = ext_legs if (isinstance(ext_legs, list) and ext_legs) else legs_local
        cfg_dict = _build_config_kwargs(
            *cfg_args[:26], custom_legs=legs,
            val_cut=v2_args[0] or "BGN", strict_cut=bool(v2_args[1]),
            use_variance_calendar=bool(v2_args[2]), weekend_weight=v2_args[3],
            smile_dynamics=v2_args[4] or "sticky_delta", pricing_mode=v2_args[5] or "vanna_volga",
            vv_attenuation=v2_args[6], sizing_mode=v2_args[7] or "fixed_notional",
            target_vega_usd=v2_args[8], ww_risk_aversion=v2_args[9],
            use_bfix_tn_funding=bool(v2_args[10]), dynamic_tc_regime=bool(v2_args[11]),
        )
        job_id = uuid.uuid4().hex[:16]
        _get_sweep_cache().set(f"fxv_sweep:{job_id}", {"state": "running"}, expire=_SWEEP_CACHE_TTL_SEC)
        _SWEEP_EXECUTOR.submit(_run_sweep_worker, job_id, cfg_dict, x_param, x_vals, y_param, y_vals, metric or "sharpe")
        return (
            {"job_id": job_id, "n_cells": len(x_vals) * len(y_vals)},
            False,
            html.Span([dbc.Spinner(size="sm", color="warning", spinner_class_name="me-2"), f"Running {len(x_vals)}×{len(y_vals)} async 2D sweep (job {job_id[:8]})..."]),
        )

    @app.callback(
        [Output(f"{p}-sweep-store", "data"), Output(f"{p}-sweep-is-graph", "figure"),
         Output(f"{p}-sweep-oos-graph", "figure"), Output(f"{p}-sweep-summary", "children"),
         Output(f"{p}-sweep-poll", "disabled", allow_duplicate=True), Output(f"{p}-sweep-status", "children", allow_duplicate=True)],
        Input(f"{p}-sweep-poll", "n_intervals"),
        State(f"{p}-sweep-job-store", "data"),
        prevent_initial_call=True,
    )
    def _poll_async_sweep(_n, job_meta):
        if not job_meta or not job_meta.get("job_id"):
            return (dash.no_update, dash.no_update, dash.no_update, dash.no_update, True, dash.no_update)
        entry = _get_sweep_cache().get(f"fxv_sweep:{job_meta['job_id']}")
        if not entry or entry.get("state") == "running":
            return (dash.no_update,) * 6
        if entry.get("state") == "error":
            err = _status_alert("UNAVAILABLE", f"2D Sweep failed: {entry.get('error')}")
            return None, _empty_figure("In-Sample Heatmap", "Sweep failed.", 330), _empty_figure("Out-of-Sample Heatmap", "Sweep failed.", 330), err, True, ""
        pay = entry["payload"]
        xp, yp, met = pay.get("x_param", ""), pay.get("y_param", ""), pay.get("metric", "sharpe")
        fig_is = _build_heatmap_fig(pay.get("is_matrix") or {}, None, f"In-Sample ({met})", xp, yp)
        fig_oos = _build_heatmap_fig(pay.get("oos_matrix") or {}, pay.get("sig_mask_matrix"), f"Out-of-Sample ({met}) — * BH-FDR q < 0.10", xp, yp)
        best = pay.get("best_is_cell") or {}
        summary = _status_alert(
            pay.get("data_status", "VALID"),
            f"Trials: {pay.get('n_trials', 0)} | Best IS cell: {xp}={best.get('x', '—')}, {yp}={best.get('y', '—')} "
            f"(IS={_fmt_num(_pick(best, 'is_metric', 'is_value'))} → OOS={_fmt_num(pay.get('best_is_oos_metric'))}) | "
            f"Best OOS DSR={_fmt_num(pay.get('dsr_best_oos'))}",
            pay.get("warnings") or [],
        )
        return pay, fig_is, fig_oos, summary, True, dbc.Badge("Sweep complete", color="success")

    @app.callback(
        [Output(f"{p}-sweep-cell-detail", "children"), Output(f"{p}-sweep-cell-store", "data")],
        [Input(f"{p}-sweep-is-graph", "clickData"), Input(f"{p}-sweep-oos-graph", "clickData")],
        State(f"{p}-sweep-store", "data"),
        prevent_initial_call=True,
    )
    def _inspect_sweep_cell(is_click, oos_click, pay):
        if not pay:
            return dash.no_update, dash.no_update
        trig = _triggered_prop_id()
        if "oos-graph" in trig:
            click, src_lbl = oos_click, "OOS Heatmap"
        elif "is-graph" in trig:
            click, src_lbl = is_click, "IS Heatmap"
        else:
            click = oos_click if (isinstance(oos_click, Mapping) and oos_click.get("points")) else is_click
            src_lbl = "OOS Heatmap" if click is oos_click else "IS Heatmap"
        if not isinstance(click, Mapping) or not click.get("points"):
            return dash.no_update, dash.no_update
        pt = click["points"][0]
        if not isinstance(pt, Mapping) or pt.get("x") is None or pt.get("y") is None:
            return dash.no_update, dash.no_update
        try:
            return build_sweep_cell_drilldown(pay, pt.get("x"), pt.get("y"), p, source_graph=src_lbl)
        except Exception as exc:
            return _status_alert("UNAVAILABLE", f"Sweep cell drilldown failed: {exc}"), None


def _register_handoff_callbacks(
    app: dash.Dash, p: str, handoff_store_id: str | None, custom_legs_store_id: str | None, lookback_source_id: str | None,
) -> None:
    if handoff_store_id:
        @app.callback(
            [Output(f"{p}-pair", "value", allow_duplicate=True), Output(f"{p}-structure", "value", allow_duplicate=True),
             Output(f"{p}-tenor", "value", allow_duplicate=True), Output(f"{p}-direction", "value", allow_duplicate=True),
             Output(f"{p}-subtabs", "active_tab", allow_duplicate=True)],
            Input(handoff_store_id, "data"),
            prevent_initial_call=True,
        )
        def _apply_handoff(data):
            if not isinstance(data, dict) or not data:
                return (dash.no_update,) * 5
            pair = _clean_pair(data.get("pair")) if data.get("pair") else dash.no_update
            struct = data.get("structure") if data.get("structure") in STRUCTURE_OPTIONS else dash.no_update
            tenor = data.get("tenor") if data.get("tenor") in TENOR_OPTIONS else dash.no_update
            direction = data.get("direction") if data.get("direction") in ("long", "short", "signal") else dash.no_update
            return pair, struct, tenor, direction, f"{p}-sub-backtest"

    if custom_legs_store_id:
        @app.callback(
            Output(f"{p}-custom-legs-badge", "children"),
            Input(custom_legs_store_id, "data"),
        )
        def _show_custom_legs_badge(legs):
            if isinstance(legs, list) and legs:
                return dbc.Badge(f"Custom Legs Loaded: {len(legs)}", color="warning")
            return ""
