# -*- coding: utf-8 -*-
"""Institutional Korea FX Flows & IMF BPM6 Balance of Payments Monitor Tab.

Restructured into an institutional macro FX desk architecture:
- Sticky Global Control Bar (Horizon, Aggregation, FX vs. BPM6 Sign Toggle, Interactive Pass-Through Sliders)
- Compact Live Market Tape (USDKRW, 1M/3M NDF + swap points, KTB 10Y/3Y, KOSPI, KOSDAQ, FX Reserves)
- 6 Institutional KPI Scorecards (Current Account, Basic Balance, Broad Basic Balance, Resident/Foreign PI, Spot FX Clearing)
- 5 Focused Sub-Tabs (lazy-rendered from DuckDB in <150ms):
  1. BoP Overview & Identity (Closed BPM6 waterfall, 12M rolling vs USDKRW, Spot Clearing model, 30-row BPM6 tree)
  2. Current Account & Trade (Goods/Services/Income + Apr dividend highlight, FY25/26 + KCS flash, Basis Gap, TOT)
  3. Capital & Financial Acct (Capital Acct, Sector Outflows, Foreign Inflows incl. KTB/MSB, FDI, Other Inv, NPS/HH)
  4. Live T+1 Nowcast Bridge (Post-BoP Lag: KCS Flash, KOSPI+KOSDAQ daily, SEIBRO + tracking, Onshore FX Deposits)
  5. Hedging, Reserves & IIP (Official Reserves 732Y001, External Debt 311Y004, Quarterly IIP 311Y001, FWD Matrix, Microstructure)
"""
from __future__ import annotations

import logging
import os
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple

import dash
import dash_bootstrap_components as dbc
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from dash import Input, Output, State, dash_table, dcc, html

from src.dash_app.components.korea_flows_pit import (
    build_as_of_options,
    compute_dynamic_freshness_badges,
    slice_as_of,
)
from src.dash_app.tabs.korea_flows_views import (
    _badge,
    _dark_layout,
    _styled_table,
    build_capital_financial_tab,
    build_current_account_tab,
    build_desk_brief_markdown,
    build_hedging_iip_tab,
    build_live_nowcast_tab,
    build_market_tape_and_kpis,
    build_overview_tab,
)
from src.data import dao, unified_dao
from src.data.access import AccessPolicy
from src.data.korea_flows.bop import (
    KOREA_LEVERAGED_ETF_SPEC,
    init_bop_tables,
    load_bop_bpm6_pivot,
    load_bop_current_account,
    load_customs_monthly_hist,
    load_customs_trade_flash,
    load_fx_deposits,
    load_fx_reserves,
    load_household_overseas_investment,
    load_iip_quarterly,
    load_kosdaq_flows,
    load_kospi_foreign_holdings,
    load_leveraged_etf_aums,
    load_nps_overseas_investment,
    load_terms_of_trade,
    load_usdkrw_monthly,
    sync_all_bop_data,
)
from src.data.korea_flows.chart import prepare_krx_flow_frame, prepare_seibro_flow_frame
from src.data.korea_flows.etf_dividend_outflow import (
    load_korea_etf_dividends,
    sync_korea_etf_dividends,
)
from src.data.korea_flows.fwd_hedge_model import (
    calculate_fwd_hedge_demand_matrix,
    calculate_net_bop_flow_pressure,
)
from src.data.korea_flows.sync import sync_korea_flows

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Flow Segmentation & Data Loaders (Preserves Existing Contracts)
# ---------------------------------------------------------------------------

def segment_krx_foreign_flows(total_foreign_net_buy: pd.Series, causal: bool = True) -> pd.DataFrame:
    """Segment foreign net buy into active hedge funds (fast money) vs. passive ETF trend (30D SMA).

    Defaults to ``causal=True`` (trailing window, zero look-ahead bias) for strict PIT compliance.
    """
    if total_foreign_net_buy is None or len(total_foreign_net_buy) == 0:
        return pd.DataFrame(columns=["Fast Money (Active Hedge Funds)", "Passive Index Trackers (ETFs)"])
    series = pd.to_numeric(total_foreign_net_buy, errors="coerce").fillna(0.0)
    passive = series.rolling(window=30, center=not causal, min_periods=1).mean()
    fast_money = series - passive
    return pd.DataFrame(
        {"Fast Money (Active Hedge Funds)": fast_money, "Passive Index Trackers (ETFs)": passive},
        index=series.index,
    )


def _safe_data(res: Any) -> pd.DataFrame:
    if hasattr(res, "data") and isinstance(res.data, pd.DataFrame):
        return res.data
    if hasattr(res, "require_usable"):
        try:
            return res.require_usable()
        except Exception:
            pass
    return res if isinstance(res, pd.DataFrame) else pd.DataFrame()


def _safe_flow_frame(result: Any) -> pd.DataFrame:
    if hasattr(result, "require_usable"):
        result = result.require_usable()
    if hasattr(result, "data"):
        result = result.data
    return result.copy() if isinstance(result, pd.DataFrame) else pd.DataFrame()


def _is_historical_window(end_str: str, lag_days: int = 14) -> bool:
    """Return True when end_str targets a strictly historical PIT window (avoid slow live HTTP fallbacks)."""
    try:
        end_dt = pd.Timestamp(end_str).date()
        return end_dt < (date.today() - timedelta(days=lag_days))
    except Exception:
        return False


def _load_krx_flow_frame(start_str: str, end_str: str) -> pd.DataFrame:
    """Load daily KOSPI foreign net buy flows from DuckDB cache (BOK ECOS 802Y001/0030000), live ECOS, or DAO."""
    from src.data.korea_flows.cache import read_data

    cached = pd.DataFrame()
    try:
        cached = read_data("krx", "investor_flows", start_str, end_str)
        if not cached.empty and "source" in cached.columns and len(cached) >= 5:
            return cached
    except Exception as exc:
        logger.info("KRX local cache read failed: %s", exc)

    if os.environ.get("PYTEST_CURRENT_TEST") is None and not _is_historical_window(end_str):
        try:
            from src.data.korea_flows.bok_fetcher import fetch_kospi_foreign_net_buy_daily
            ecos_df = fetch_kospi_foreign_net_buy_daily(start_str, end_str)
            if isinstance(ecos_df, pd.DataFrame) and not ecos_df.empty:
                return ecos_df
        except Exception as exc:
            logger.info("Live BOK ECOS 802Y001 foreign flow fetch skipped: %s", exc)

    active_dao = globals().get("dao", unified_dao)
    try:
        result = active_dao.datasets.load(
            "equity.korea.flows",
            filters={"start_date": start_str, "end_date": end_str, "limit": 200},
        )
        frame = _safe_flow_frame(result)
        if not frame.empty:
            return frame
    except Exception as exc:
        logger.info("Canonical Korea flow dataset unavailable; using cache: %s", exc)

    return cached if not cached.empty else pd.DataFrame()


def _load_retail_frame(start_str: str, end_str: str) -> Tuple[pd.DataFrame, str]:
    """Load official KOFIA credit loan margin balance via BOK ECOS 901Y056/S23E cache or live API."""
    try:
        from src.data.korea_flows.cache import read_data
        cached = read_data("kofia", "retail_flows", start_str, end_str)
        if isinstance(cached, pd.DataFrame) and not cached.empty and "source" in cached.columns:
            return cached, "BOK ECOS 901Y056/S23E — KOFIA 신용융자 잔고 (KRW Bn)"
    except Exception as exc:
        logger.info("KOFIA cache read failed: %s", exc)

    if os.environ.get("PYTEST_CURRENT_TEST") is None and not _is_historical_window(end_str):
        try:
            from src.data.korea_flows.kofia_fetcher import fetch_margin_balance_ecos
            ecos_margin = fetch_margin_balance_ecos(start_str, end_str)
            if isinstance(ecos_margin, pd.DataFrame) and not ecos_margin.empty:
                return ecos_margin, "BOK ECOS 901Y056/S23E — KOFIA 신용융자 잔고 (KRW Bn)"
        except Exception as exc:
            logger.info("BOK ECOS KOFIA margin fetch failed: %s", exc)

    active_dao = globals().get("dao", unified_dao)
    try:
        res = active_dao.datasets.load(
            "equity.korea.retail",
            filters={"start_date": start_str, "end_date": end_str, "limit": 100},
        )
        frame = getattr(res, "data", None)
        if isinstance(frame, pd.DataFrame) and not frame.empty:
            return frame, "KOFIA Governed Store (신용공여 잔고 추이)"
    except Exception as exc:
        logger.info("DAO retail load failed: %s", exc)

    if os.environ.get("ENABLE_PLAYWRIGHT_SCRAPING", "0") == "1" or os.environ.get("PYTEST_CURRENT_TEST") is not None:
        try:
            from src.data.korea_flows.kofia_fetcher import fetch_margin_balance_freesis
            margin = fetch_margin_balance_freesis(start_str, end_str)
            if isinstance(margin, pd.DataFrame) and not margin.empty:
                return margin, "KOFIA FreeSIS web table (신용공여 잔고 추이)"
        except Exception as exc:
            logger.warning("KOFIA fetch failed: %s", exc)

    return pd.DataFrame(), "official BOK ECOS 901Y056/S23E feed unavailable"


def _load_seibro_flow_frame(start_str: str, end_str: str) -> pd.DataFrame:
    """Load signed KSD SEIBRO outbound settlement flow from DuckDB cache, DAO, or live XML servlet."""
    try:
        from src.data.korea_flows.cache import read_data
        cached = read_data("seibro", "outbound_flows", start_str, end_str)
        if isinstance(cached, pd.DataFrame) and not cached.empty:
            return cached
    except Exception as exc:
        logger.info("SEIBRO local cache unavailable: %s", exc)

    active_dao = globals().get("dao", unified_dao)
    try:
        res = active_dao.datasets.load(
            "equity.korea.seibro",
            filters={"start_date": start_str, "end_date": end_str, "limit": 150},
        )
        frame = getattr(res, "data", None)
        if isinstance(frame, pd.DataFrame) and not frame.empty:
            return frame
    except Exception as exc:
        logger.info("DAO SEIBRO load failed: %s", exc)

    if _is_historical_window(end_str):
        return pd.DataFrame()

    if os.environ.get("PYTEST_CURRENT_TEST") is not None and os.environ.get("ENABLE_PLAYWRIGHT_SCRAPING", "0") != "1":
        return pd.DataFrame()

    try:
        from src.data.korea_flows.seibro_fetcher import _fetch_seibro_servlet, normalize_overseas_settlements
        raw_s, net_err = _fetch_seibro_servlet(start_str, end_str)
        if not net_err and isinstance(raw_s, pd.DataFrame) and not raw_s.empty:
            return normalize_overseas_settlements(raw_s)
    except Exception as exc:
        logger.warning("SEIBRO servlet fallback failed: %s", exc)
    return pd.DataFrame()


def _fetch_live_market_tape(
    usdkrw_m: Optional[pd.DataFrame] = None,
    allow_ingest: bool = False,
) -> Tuple[List[Dict[str, Any]], Optional[float], Optional[float]]:
    """Query canonical MariaDB daily_prices for live Korea FX, NDF, KTB & equity quotes.

    Defaults to ``allow_ingest=False`` so routine UI renders serve from canonical MariaDB
    in <50ms without blocking 20+ seconds when Bloomberg Terminal is offline.
    """
    tape_spec = (
        ("USDKRW Curncy", "USD/KRW", ""),
        ("KWN+1M Curncy", "1M NDF", ""),
        ("KWN+3M Curncy", "3M NDF", ""),
        ("GVSK10YR Index", "KTB 10Y", "%"),
        ("GVSK3YR Index", "KTB 3Y", "%"),
        ("KOSPI Index", "KOSPI", ""),
        ("KOSDAQ Index", "KOSDAQ", ""),
    )
    end_dt = date.today()
    start_dt = end_dt - timedelta(days=30)
    quotes: List[Dict[str, Any]] = []
    spot_vals: Dict[str, Optional[float]] = {}
    spot_dts: Dict[str, Optional[pd.Timestamp]] = {}
    df_all = pd.DataFrame()
    try:
        from src.data.access.live_helpers import load_live_history
        active_dao = globals().get("dao", unified_dao)
        res = load_live_history(
            active_dao,
            symbols=tuple(s[0] for s in tape_spec),
            start=start_dt,
            end=end_dt,
            fields=("close_price",),
            allow_ingest=allow_ingest,
        )
        df_all = _safe_data(res)
    except Exception as exc:
        logger.info("Market tape query failed: %s", exc)

    for sym, lbl, suffix in tape_spec:
        val, delta, q_dt = _latest_market_value_with_date(df_all, sym)
        spot_vals[sym] = val
        spot_dts[sym] = q_dt
        quotes.append({
            "symbol": sym,
            "label": lbl,
            "value": val,
            "delta": delta,
            "suffix": suffix,
            "note": "",
            "as_of_date": q_dt.strftime("%m/%d") if q_dt is not None else "",
            "as_of_iso": q_dt.strftime("%Y-%m-%d") if q_dt is not None else "",
            "is_stale": False,
        })

    # Flag quotes lagging >= 2 calendar days behind the freshest quote on the tape (or >= 4d behind today)
    valid_dts = [d for d in spot_dts.values() if d is not None]
    freshest_dt = max(valid_dts) if valid_dts else None
    today_ts = pd.Timestamp(end_dt).normalize()
    for q in quotes:
        q_dt = spot_dts.get(q["symbol"])
        if q_dt is not None:
            lag_vs_tape = (freshest_dt - q_dt).days if freshest_dt is not None else 0
            lag_vs_today = (today_ts - q_dt).days
            q["is_stale"] = bool(lag_vs_tape >= 2 or lag_vs_today >= 5)

    usdkrw = spot_vals.get("USDKRW Curncy")
    if usdkrw is None and usdkrw_m is not None and not usdkrw_m.empty and "usdkrw" in usdkrw_m.columns:
        vals = pd.to_numeric(usdkrw_m["usdkrw"], errors="coerce").dropna()
        usdkrw = float(vals.iloc[-1]) if not vals.empty else None
    kospi = spot_vals.get("KOSPI Index")
    # Attach NDF implied forward points relative to spot ONLY when dates align (guards against cut-mismatch distortion)
    spot_px = spot_vals.get("USDKRW Curncy")
    spot_dt = spot_dts.get("USDKRW Curncy")
    if spot_px is not None:
        for q in quotes:
            if q["symbol"] in ("KWN+1M Curncy", "KWN+3M Curncy") and q["value"] is not None:
                ndf_dt = spot_dts.get(q["symbol"])
                if spot_dt is not None and ndf_dt is not None and spot_dt != ndf_dt:
                    q["note"] = f"cut {ndf_dt.strftime('%m/%d')}"
                else:
                    pts = q["value"] - spot_px
                    q["note"] = f"{pts:+.2f} pts"

    return quotes, (float(usdkrw) if usdkrw is not None else None), (float(kospi) if kospi is not None else None)


def _parse_as_of(as_of_val: Any) -> Optional[pd.Timestamp]:
    """Convert dropdown value ('LATEST' or 'YYYY-MM-DD') to normalized Timestamp or None."""
    if as_of_val is None:
        return None
    if isinstance(as_of_val, str) and as_of_val.strip().upper() in ("", "LATEST"):
        return None
    return pd.Timestamp(as_of_val).normalize()


def _safe_load_df(loader: Any, *args: Any, **kwargs: Any) -> pd.DataFrame:
    try:
        res = loader(*args, **kwargs)
        if isinstance(res, tuple):
            res = res[0]
        return res if isinstance(res, pd.DataFrame) else pd.DataFrame()
    except Exception as exc:
        logger.debug("Korea flows loader %s skipped: %s", getattr(loader, "__name__", loader), exc)
        return pd.DataFrame()


def _load_daily_proxies(as_of_dt: Optional[pd.Timestamp] = None) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Load daily KOSPI, KOSDAQ, and SEIBRO frames strictly sliced <= as_of_dt."""
    end_dt = as_of_dt.date() if as_of_dt is not None else date.today()
    start_krx = (end_dt - timedelta(days=130)).strftime("%Y-%m-%d")
    end_str = end_dt.strftime("%Y-%m-%d")
    raw_krx = _safe_load_df(_load_krx_flow_frame, start_krx, end_str)
    krx_df = prepare_krx_flow_frame(raw_krx) if not raw_krx.empty else pd.DataFrame()
    kdq_df = _safe_load_df(load_kosdaq_flows, start_krx, end_str)
    raw_sei = _safe_load_df(_load_seibro_flow_frame, start_krx, end_str)
    sei_df = prepare_seibro_flow_frame(raw_sei) if not raw_sei.empty else pd.DataFrame()
    return slice_as_of(krx_df, as_of_dt), slice_as_of(kdq_df, as_of_dt), slice_as_of(sei_df, as_of_dt)


def _load_pit_datasets(as_of_dt: Optional[pd.Timestamp] = None) -> Dict[str, pd.DataFrame]:
    """Load and strictly PIT-slice all 11 Korea FX flow datasets."""
    krx_df, kdq_df, sei_df = _load_daily_proxies(as_of_dt)
    raw = {
        "bpm6": _safe_load_df(load_bop_bpm6_pivot, force=False),
        "customs_hist": _safe_load_df(load_customs_monthly_hist),
        "customs_flash": _safe_load_df(load_customs_trade_flash, force=False),
        "reserves": _safe_load_df(load_fx_reserves),
        "fx_deposits": _safe_load_df(load_fx_deposits),
        "iip": _safe_load_df(load_iip_quarterly),
        "tot": _safe_load_df(load_terms_of_trade),
        "usdkrw_m": _safe_load_df(load_usdkrw_monthly),
        "krx_kospi": krx_df,
        "krx_kosdaq": kdq_df,
        "seibro": sei_df,
    }
    return {k: slice_as_of(v, as_of_dt) for k, v in raw.items()}


def _resolve_usdkrw_for_cutoff(
    usdkrw_m_sliced: pd.DataFrame,
    as_of_dt: Optional[pd.Timestamp],
    live_spot: Optional[float] = None,
) -> Optional[float]:
    """Return PIT-safe USD/KRW rate without leaking future spot or hardcoded constants."""
    if as_of_dt is None and live_spot is not None and pd.notna(live_spot) and float(live_spot) > 0:
        return float(live_spot)
    if usdkrw_m_sliced is not None and not usdkrw_m_sliced.empty and "usdkrw" in usdkrw_m_sliced.columns:
        vals = pd.to_numeric(usdkrw_m_sliced["usdkrw"], errors="coerce").dropna()
        if not vals.empty and float(vals.iloc[-1]) > 0:
            return float(vals.iloc[-1])
    return None


def _build_header_pit_state(
    as_of_dt: Optional[pd.Timestamp] = None,
) -> Tuple[List[Any], List[Dict[str, str]]]:
    """Build dynamic freshness badge pills and reverse-chronological PIT cutoff options."""
    try:
        full_bpm6 = _safe_load_df(load_bop_bpm6_pivot, force=False)
        krx_all, _, sei_all = _load_daily_proxies(None)
        full_ds = {
            "bpm6": full_bpm6,
            "customs_hist": _safe_load_df(load_customs_monthly_hist),
            "customs_flash": _safe_load_df(load_customs_trade_flash, force=False),
            "reserves": _safe_load_df(load_fx_reserves),
            "iip": _safe_load_df(load_iip_quarterly),
            "krx_kospi": krx_all,
            "seibro": sei_all,
        }
        badge_pairs = compute_dynamic_freshness_badges(full_ds, as_of=as_of_dt)
        badges = [_badge(lbl, clr) for lbl, clr in badge_pairs]
        live_dts: List[pd.Timestamp] = []
        for k in ("customs_flash", "reserves", "krx_kospi", "seibro"):
            df_k = full_ds[k]
            if not df_k.empty:
                col = next((c for c in ("report_date", "trade_date", "date") if c in df_k.columns), None)
                if col is not None:
                    mx = pd.to_datetime(df_k[col], errors="coerce").max()
                    if pd.notna(mx):
                        live_dts.append(pd.Timestamp(mx).normalize())
        max_live = max(live_dts).date() if live_dts else date.today()
        options = build_as_of_options(full_bpm6, max_live_date=max_live)
        return badges, options
    except Exception as exc:
        logger.debug("Header PIT state fallback: %s", exc)
        return (
            [_badge("BoP: N/A", "secondary")],
            [{"label": "Latest Live (All Released)", "value": "LATEST"}],
        )


# ---------------------------------------------------------------------------
# Institutional Layout (Sticky Controls + Market Tape + KPIs + 5 Sub-Tabs)
# ---------------------------------------------------------------------------

def _slider_block(label: str, sid: str, default: int, caption: str) -> dbc.Col:
    return dbc.Col(
        [
            html.Div(
                [
                    html.Small(label, className="fw-semibold", style={"color": "#d6dce8", "fontSize": "11px"}),
                    html.Small(id=f"{sid}-lbl", children=f"{default}%", style={"color": "#ffd43b", "fontFamily": "JetBrains Mono, Consolas, monospace", "fontSize": "11px", "fontWeight": "700"}),
                ],
                className="d-flex justify-content-between mb-1",
            ),
            dcc.Slider(
                id=sid,
                min=0,
                max=100,
                step=5,
                value=default,
                marks={0: "0%", 50: "50%", 100: "100%"},
                tooltip={"placement": "bottom", "always_visible": False},
            ),
            html.Small(caption, style={"color": "#8d96a8", "fontSize": "10px"}),
        ],
        xs=12, md=6, lg=3,
    )


def layout():
    init_badges, init_as_of_options = _build_header_pit_state(as_of_dt=None)
    return dbc.Container(
        [
            # Serialized refresh nonce so header, KPI banner & active tab always read AFTER sync completes
            dcc.Store(id="kr-sync-nonce", data=0),

            # Unified Single-Row Institutional Command Bar (fits 100% cleanly even at 1366px!)
            html.Div(
                dbc.Row(
                    [
                        dbc.Col(
                            [
                                html.Small("HORIZON", className="me-1 fw-bold", style={"color": "#8d96a8", "fontSize": "9px"}),
                                dbc.RadioItems(
                                    id="kr-horizon",
                                    options=[
                                        {"label": "YTD", "value": "YTD"},
                                        {"label": "1Y", "value": "1Y"},
                                        {"label": "2Y", "value": "2Y"},
                                        {"label": "3Y+", "value": "3Y"},
                                    ],
                                    value="2Y",
                                    inline=True,
                                    input_class_name="btn-check",
                                    label_class_name="btn btn-outline-secondary btn-sm py-0 px-1",
                                    label_checked_class_name="active btn-success text-dark fw-bold",
                                    className="d-inline-flex gap-1",
                                    style={"fontSize": "10.5px"},
                                ),
                            ],
                            xs="auto",
                            className="d-flex align-items-center",
                        ),
                        dbc.Col(
                            [
                                html.Small("AGG", className="me-1 fw-bold", style={"color": "#8d96a8", "fontSize": "9px"}),
                                dbc.RadioItems(
                                    id="kr-agg",
                                    options=[
                                        {"label": "M", "value": "M"},
                                        {"label": "3M", "value": "3M"},
                                        {"label": "12M", "value": "12M"},
                                        {"label": "Z3Y", "value": "Z3Y"},
                                    ],
                                    value="M",
                                    inline=True,
                                    input_class_name="btn-check",
                                    label_class_name="btn btn-outline-secondary btn-sm py-0 px-1",
                                    label_checked_class_name="active btn-info text-dark fw-bold",
                                    className="d-inline-flex gap-1",
                                    style={"fontSize": "10.5px"},
                                ),
                            ],
                            xs="auto",
                            className="d-flex align-items-center",
                        ),
                        dbc.Col(
                            [
                                html.Small("SIGN", className="me-1 fw-bold", style={"color": "#8d96a8", "fontSize": "9px"}),
                                dbc.RadioItems(
                                    id="kr-sign",
                                    options=[
                                        {"label": "FX +KRW", "value": "fx"},
                                        {"label": "BPM6", "value": "bpm6"},
                                    ],
                                    value="fx",
                                    inline=True,
                                    input_class_name="btn-check",
                                    label_class_name="btn btn-outline-secondary btn-sm py-0 px-1",
                                    label_checked_class_name="active btn-warning text-dark fw-bold",
                                    className="d-inline-flex gap-1",
                                    style={"fontSize": "10.5px"},
                                ),
                            ],
                            xs="auto",
                            className="d-flex align-items-center",
                        ),
                        dbc.Col(
                            [
                                html.Small("PIT", className="me-1 fw-bold", style={"color": "#b197fc", "fontSize": "9px", "whiteSpace": "nowrap"}),
                                dcc.Dropdown(
                                    id="kr-as-of",
                                    options=init_as_of_options,
                                    value="LATEST",
                                    clearable=False,
                                    searchable=False,
                                    className="dash-bootstrap",
                                    style={"minWidth": "162px", "fontSize": "10.5px", "backgroundColor": "#111520", "color": "#e6eaf2"},
                                ),
                            ],
                            xs="auto",
                            className="d-flex align-items-center",
                        ),
                        dbc.Col(
                            html.Div(
                                [
                                    dbc.Button(
                                        "Vintage ▾",
                                        id="kr-vintage-btn",
                                        color="secondary",
                                        outline=True,
                                        size="sm",
                                        className="py-0 px-2",
                                        style={"fontSize": "10px"},
                                    ),
                                    dbc.Popover(
                                        [
                                            dbc.PopoverHeader("Point-in-Time Data Vintages (IMF BPM6 + T+1)", className="py-1 px-2 small fw-bold"),
                                            dbc.PopoverBody(
                                                [
                                                    html.Span(
                                                        id="kr-freshness-badges",
                                                        children=init_badges,
                                                        className="d-inline-flex flex-wrap gap-1 align-items-center",
                                                    ),
                                                    html.Small(
                                                        "Closed IMF BPM6 accounting identity (CA + KA − FA + E&O = 0) bridged to T+1 feeds.",
                                                        className="d-block mt-2 text-muted",
                                                        style={"fontSize": "10px"},
                                                    ),
                                                ],
                                                className="p-2",
                                            ),
                                        ],
                                        target="kr-vintage-btn",
                                        trigger="legacy",
                                        placement="bottom",
                                    ),
                                    dbc.Button(
                                        "Model ▾",
                                        id="kr-toggle-model-btn",
                                        color="secondary",
                                        outline=True,
                                        size="sm",
                                        className="py-0 px-2",
                                        style={"fontSize": "10px"},
                                    ),
                                    html.Span(
                                        [
                                            dcc.Clipboard(
                                                id="kr-copy-brief-btn",
                                                content="",
                                                title="Copy 5-bullet Markdown Desk Brief",
                                                className="btn btn-outline-info btn-sm py-0 px-2",
                                                style={"fontSize": "10px", "display": "inline-flex", "alignItems": "center", "gap": "4px"},
                                            ),
                                        ],
                                        title="Copy Desk Brief (Markdown)",
                                    ),
                                    dbc.Button(
                                        "Sync",
                                        id="kr-refresh-btn",
                                        color="primary",
                                        size="sm",
                                        className="py-0 px-2",
                                        style={"fontSize": "10px", "fontWeight": "700"},
                                    ),
                                ],
                                className="d-flex align-items-center gap-1 flex-nowrap",
                            ),
                            xs="auto",
                            className="ms-auto d-flex align-items-center",
                        ),
                    ],
                    className="g-1 align-items-center flex-nowrap overflow-auto",
                ),
                className="kr-command-bar mb-2",
            ),

            # Collapsible Interactive Pass-Through Assumptions Drawer + 1-Click Desk Presets
            dbc.Collapse(
                dbc.Card(
                    dbc.CardBody(
                        [
                            html.Div(
                                [
                                    html.Span(
                                        "Interactive Spot USD/KRW Pass-Through Parameters (updates Regime Strip, Spot Clearing KPI & Tab 1 Model)",
                                        className="small fw-semibold",
                                        style={"color": "#b197fc"},
                                    ),
                                    html.Div(
                                        [
                                            html.Small("DESK PRESETS:", className="me-1 fw-bold", style={"color": "#8d96a8", "fontSize": "9.5px"}),
                                            dbc.Button("Base 50/35", id="kr-preset-base", color="secondary", outline=True, size="sm", className="py-0 px-2", style={"fontSize": "10px"}),
                                            dbc.Button("Hoarding 30/20", id="kr-preset-hoard", color="warning", outline=True, size="sm", className="py-0 px-2", style={"fontSize": "10px"}),
                                            dbc.Button("KRW Squeeze 70/50", id="kr-preset-squeeze", color="success", outline=True, size="sm", className="py-0 px-2", style={"fontSize": "10px"}),
                                        ],
                                        className="d-flex align-items-center gap-1",
                                    ),
                                ],
                                className="d-flex flex-wrap justify-content-between align-items-center mb-2 gap-2",
                            ),
                            dbc.Row(
                                [
                                    _slider_block("Exporter CA Conversion", "kr-conv-slider", 50, "Share of CA surplus sold into KRW spot vs. retained in USD"),
                                    _slider_block("NPS FX-Swap Line Share", "kr-nps-swap-slider", 35, "Non-spot funded share via BOK–NPS FX swap facility"),
                                    _slider_block("Res. Debt FX Hedge Ratio", "kr-res-hedge-slider", 70, "Life insurers/banks hedging foreign bond purchases"),
                                    _slider_block("Fgn. Bond / KTB Hedge Ratio", "kr-fgn-hedge-slider", 85, "CRS / FX swap hedged share of foreign bond inflows"),
                                ],
                                className="g-3",
                            ),
                        ],
                        className="py-2 px-3",
                    ),
                    className="mb-2",
                    style={"backgroundColor": "#161b29", "border": "1px solid rgba(177,151,252,0.35)", "borderRadius": "7px"},
                ),
                id="kr-model-collapse",
                is_open=False,
            ),

            # Top Market Tape + Auto-Synthesized Regime Strip + 6 Sparkline KPI Scorecards
            dcc.Loading(type="circle", children=[html.Div(id="bop-kpi-banner-container", className="mb-2")]),

            # 5 Focused Institutional Sub-Tabs
            dbc.Tabs(
                [
                    dbc.Tab(label="1. BoP Overview & Identity", tab_id="tab-overview", label_style={"fontWeight": "600", "fontSize": "12px"}),
                    dbc.Tab(label="2. Current Account & Trade", tab_id="tab-current-account", label_style={"fontWeight": "600", "fontSize": "12px"}),
                    dbc.Tab(label="3. Capital & Financial Acct", tab_id="tab-capital-financial", label_style={"fontWeight": "600", "fontSize": "12px"}),
                    dbc.Tab(label="4. Live T+1 Nowcast", tab_id="tab-live-nowcast", label_style={"fontWeight": "600", "fontSize": "12px"}),
                    dbc.Tab(label="5. Hedging, Reserves & IIP", tab_id="tab-hedging-iip", label_style={"fontWeight": "600", "fontSize": "12px"}),
                ],
                id="korea-bop-tabs",
                active_tab="tab-overview",
                className="mb-2 nav-fill",
            ),

            # Active Tab Content Container
            dcc.Loading(type="circle", children=[html.Div(id="korea-bop-tab-content", className="pb-4")]),
        ],
        fluid=True,
        className="mt-1 kr-page-container",
    )


from src.dash_app.app import app


# ---------------------------------------------------------------------------
# Callbacks
# ---------------------------------------------------------------------------

def _is_force_refresh(n_clicks: Any, trigger_btn_id: str = "kr-refresh-btn") -> bool:
    if not n_clicks:
        return False
    try:
        triggered = getattr(dash.ctx, "triggered_id", None)
        return triggered == trigger_btn_id or (triggered is None and n_clicks > 0)
    except Exception:
        return bool(n_clicks and n_clicks > 0)


@app.callback(
    Output("kr-model-collapse", "is_open"),
    Input("kr-toggle-model-btn", "n_clicks"),
    State("kr-model-collapse", "is_open"),
    prevent_initial_call=True,
)
def toggle_model_drawer(n_clicks, is_open):
    return not bool(is_open)


@app.callback(
    Output("kr-conv-slider-lbl", "children"),
    Output("kr-nps-swap-slider-lbl", "children"),
    Output("kr-res-hedge-slider-lbl", "children"),
    Output("kr-fgn-hedge-slider-lbl", "children"),
    Input("kr-conv-slider", "value"),
    Input("kr-nps-swap-slider", "value"),
    Input("kr-res-hedge-slider", "value"),
    Input("kr-fgn-hedge-slider", "value"),
)
def update_slider_labels(conv, nps_sw, res_h, fgn_h):
    return f"{int(conv or 0)}%", f"{int(nps_sw or 0)}%", f"{int(res_h or 0)}%", f"{int(fgn_h or 0)}%"


@app.callback(
    Output("kr-sync-nonce", "data"),
    Input("kr-refresh-btn", "n_clicks"),
    State("kr-sync-nonce", "data"),
    prevent_initial_call=True,
)
def run_korea_flows_refresh(n_clicks, current_nonce):
    if not n_clicks:
        return int(current_nonce or 0)
    try:
        sync_all_bop_data(force=True)
        sync_korea_etf_dividends(force=True)
    except Exception as exc:
        logger.warning("Korea flows force refresh failed: %s", exc)
    return int(current_nonce or 0) + 1


@app.callback(
    Output("kr-freshness-badges", "children"),
    Output("kr-as-of", "options"),
    Input("kr-as-of", "value"),
    Input("kr-sync-nonce", "data"),
    prevent_initial_call=False,
)
def update_pit_freshness_header(as_of_val="LATEST", n_clicks=None):
    _ = n_clicks
    return _build_header_pit_state(as_of_dt=_parse_as_of(as_of_val))


def _safe_float_param(val: Any, default: float) -> float:
    """Coerce callback slider/input values safely (handles None, '', non-finite)."""
    if val is None or val == "":
        return float(default)
    try:
        num = float(val)
        return num if pd.notna(num) and np.isfinite(num) else float(default)
    except (TypeError, ValueError):
        return float(default)


@app.callback(
    Output("kr-conv-slider", "value"),
    Output("kr-nps-swap-slider", "value"),
    Output("kr-res-hedge-slider", "value"),
    Output("kr-fgn-hedge-slider", "value"),
    Input("kr-preset-base", "n_clicks"),
    Input("kr-preset-hoard", "n_clicks"),
    Input("kr-preset-squeeze", "n_clicks"),
    prevent_initial_call=True,
)
def apply_pass_through_preset(n_base, n_hoard, n_squeeze):
    _ = (n_base, n_hoard, n_squeeze)
    tid = getattr(dash.ctx, "triggered_id", None)
    if tid == "kr-preset-hoard":
        return 30, 20, 60, 80
    if tid == "kr-preset-squeeze":
        return 70, 50, 80, 90
    return 50, 35, 70, 85


_PIT_PILLAR_TO_TAB: Dict[str, str] = {
    "Current Account": "tab-current-account",
    "Customs Trade Balance": "tab-current-account",
    "Semiconductor Exports": "tab-current-account",
    "Basic Balance": "tab-capital-financial",
    "Broad Basic Balance": "tab-capital-financial",
    "Resident PI Outflow": "tab-capital-financial",
    "Foreign PI Inflow": "tab-capital-financial",
    "KRX Foreign Equity": "tab-live-nowcast",
    "KSD SEIBRO Outbound": "tab-live-nowcast",
    "Onshore FX Deposits": "tab-live-nowcast",
    "FX Reserves": "tab-hedging-iip",
}


@app.callback(
    Output("korea-bop-tabs", "active_tab"),
    Input("kr-pit-matrix-grid", "cellClicked"),
    State("korea-bop-tabs", "active_tab"),
    prevent_initial_call=True,
)
def jump_to_tab_from_pit_matrix(cell_clicked, current_tab):
    if not isinstance(cell_clicked, dict):
        return dash.no_update
    row_data = cell_clicked.get("data") or {}
    pillar = str(row_data.get("Flow Pillar") or cell_clicked.get("value") or "").strip()
    target = _PIT_PILLAR_TO_TAB.get(pillar)
    if target and target != current_tab:
        return target
    return dash.no_update


@app.callback(
    Output("kr-copy-brief-btn", "content"),
    Input("kr-sync-nonce", "data"),
    Input("kr-agg", "value"),
    Input("kr-conv-slider", "value"),
    Input("kr-nps-swap-slider", "value"),
    Input("kr-res-hedge-slider", "value"),
    Input("kr-fgn-hedge-slider", "value"),
    Input("kr-as-of", "value"),
    prevent_initial_call=False,
)
def update_desk_brief_clipboard(
    n_clicks,
    agg_mode="M",
    conv=50,
    nps_swap=35,
    res_hedge=70,
    fgn_hedge=85,
    as_of_val="LATEST",
):
    _ = n_clicks
    as_of_dt = _parse_as_of(as_of_val)
    usdkrw_m = slice_as_of(_safe_load_df(load_usdkrw_monthly), as_of_dt)
    bpm6_piv = slice_as_of(_safe_load_df(load_bop_bpm6_pivot, force=False), as_of_dt)
    reserves_df = slice_as_of(_safe_load_df(load_fx_reserves), as_of_dt)
    flash_df = slice_as_of(_safe_load_df(load_customs_trade_flash), as_of_dt)
    etf_div_df = _safe_load_df(load_korea_etf_dividends, as_of_dt)
    quotes = _fetch_live_market_tape(usdkrw_m=usdkrw_m)[0] if as_of_dt is None else []
    return build_desk_brief_markdown(
        market_quotes=quotes,
        bpm6_piv=bpm6_piv,
        reserves_df=reserves_df,
        customs_flash_df=flash_df,
        etf_div_df=etf_div_df,
        agg_mode=agg_mode or "M",
        exporter_conv=_safe_float_param(conv, 50.0),
        nps_swap=_safe_float_param(nps_swap, 35.0),
        res_hedge=_safe_float_param(res_hedge, 70.0),
        fgn_hedge=_safe_float_param(fgn_hedge, 85.0),
        as_of=as_of_dt,
    )


@app.callback(
    Output("kr-tab3-res-graph", "figure"),
    Output("kr-tab3-fgn-graph", "figure"),
    Input("kr-tab3-sync-y", "value"),
    State("kr-tab3-res-graph", "figure"),
    State("kr-tab3-fgn-graph", "figure"),
    State("kr-tab3-yrange-store", "data"),
    prevent_initial_call=True,
)
def toggle_tab3_sync_y(sync_on, fig_res, fig_fgn, yrange_store):
    if not isinstance(fig_res, dict) or not isinstance(fig_fgn, dict):
        return dash.no_update, dash.no_update
    f_res = go.Figure(fig_res)
    f_fgn = go.Figure(fig_fgn)
    shared = (yrange_store or {}).get("shared")
    if sync_on and isinstance(shared, list) and len(shared) == 2:
        f_res.update_yaxes(range=shared, autorange=False)
        f_fgn.update_yaxes(range=shared, autorange=False)
    else:
        f_res.update_yaxes(autorange=True, range=None)
        f_fgn.update_yaxes(autorange=True, range=None)
    return f_res, f_fgn


@app.callback(
    Output("bop-kpi-banner-container", "children"),
    Input("kr-sync-nonce", "data"),
    Input("kr-agg", "value"),
    Input("kr-conv-slider", "value"),
    Input("kr-nps-swap-slider", "value"),
    Input("kr-res-hedge-slider", "value"),
    Input("kr-fgn-hedge-slider", "value"),
    Input("kr-as-of", "value"),
    prevent_initial_call=False,
)
def update_bop_kpi_banner(
    n_clicks,
    agg_mode="M",
    conv=50,
    nps_swap=35,
    res_hedge=70,
    fgn_hedge=85,
    as_of_val="LATEST",
):
    _ = n_clicks
    as_of_dt = _parse_as_of(as_of_val)
    usdkrw_m = slice_as_of(_safe_load_df(load_usdkrw_monthly), as_of_dt)
    bpm6_piv = slice_as_of(load_bop_bpm6_pivot(force=False), as_of_dt)
    reserves_df = slice_as_of(load_fx_reserves(), as_of_dt)
    flash_df = slice_as_of(_safe_load_df(load_customs_trade_flash), as_of_dt)
    etf_div_df = _safe_load_df(load_korea_etf_dividends, as_of_dt)
    conv_val = _safe_float_param(conv, 50.0)

    if as_of_dt is None:
        quotes, _, _ = _fetch_live_market_tape(usdkrw_m=usdkrw_m)
        legacy_pressure: Optional[Dict[str, Any]] = calculate_net_bop_flow_pressure(conversion_ratio=conv_val / 100.0)
    else:
        pit_fx = _resolve_usdkrw_for_cutoff(usdkrw_m, as_of_dt)
        quotes = [{"symbol": "USDKRW Curncy", "label": f"USD/KRW (<= {as_of_dt.strftime('%Y-%m')})", "value": pit_fx, "delta": None, "suffix": "", "note": "PIT Close", "as_of_date": as_of_dt.strftime("%m/%d"), "is_stale": False}]
        legacy_pressure = None

    return build_market_tape_and_kpis(
        market_quotes=quotes,
        bpm6_piv=bpm6_piv,
        reserves_df=reserves_df,
        legacy_pressure=legacy_pressure,
        agg_mode=agg_mode or "M",
        exporter_conv=conv_val,
        nps_swap=_safe_float_param(nps_swap, 35.0),
        res_hedge=_safe_float_param(res_hedge, 70.0),
        fgn_hedge=_safe_float_param(fgn_hedge, 85.0),
        customs_flash_df=flash_df,
        etf_div_df=etf_div_df,
        as_of=as_of_dt,
    )


@app.callback(
    Output("korea-bop-tab-content", "children"),
    Input("korea-bop-tabs", "active_tab"),
    Input("kr-horizon", "value"),
    Input("kr-agg", "value"),
    Input("kr-sign", "value"),
    Input("kr-conv-slider", "value"),
    Input("kr-nps-swap-slider", "value"),
    Input("kr-res-hedge-slider", "value"),
    Input("kr-fgn-hedge-slider", "value"),
    Input("kr-sync-nonce", "data"),
    Input("kr-as-of", "value"),
    prevent_initial_call=False,
)
def render_active_bop_tab(
    active_tab,
    horizon,
    agg_mode,
    sign_mode,
    conv,
    nps_swap,
    res_hedge,
    fgn_hedge,
    n_clicks,
    as_of_val="LATEST",
):
    _ = n_clicks
    hz = horizon or "2Y"
    ag = agg_mode or "M"
    sg = sign_mode or "fx"
    conv_v = _safe_float_param(conv, 50.0)
    nps_v = _safe_float_param(nps_swap, 35.0)
    res_v = _safe_float_param(res_hedge, 70.0)
    fgn_v = _safe_float_param(fgn_hedge, 85.0)
    as_of_dt = _parse_as_of(as_of_val)

    etf_div_df = _safe_load_df(load_korea_etf_dividends, as_of_dt)

    if active_tab == "tab-current-account":
        return html.Div(
            id="current-account-container",
            children=build_current_account_tab(
                bpm6_piv=slice_as_of(load_bop_bpm6_pivot(), as_of_dt),
                ca_df=slice_as_of(load_bop_current_account(), as_of_dt),
                customs_flash_df=slice_as_of(load_customs_trade_flash(), as_of_dt),
                customs_hist_df=slice_as_of(load_customs_monthly_hist(), as_of_dt),
                tot_df=slice_as_of(load_terms_of_trade(), as_of_dt),
                horizon=hz,
                agg_mode=ag,
                etf_div_df=etf_div_df,
                as_of=as_of_dt,
            ),
        )

    if active_tab == "tab-capital-financial":
        return build_capital_financial_tab(
            bpm6_piv=slice_as_of(load_bop_bpm6_pivot(), as_of_dt),
            nps_df=slice_as_of(load_nps_overseas_investment(), as_of_dt),
            hh_df=slice_as_of(load_household_overseas_investment(), as_of_dt),
            horizon=hz,
            agg_mode=ag,
            sign_mode=sg,
        )

    if active_tab == "tab-live-nowcast":
        krx_df, kdq_df, sei_df = _load_daily_proxies(as_of_dt)
        usdkrw_m = slice_as_of(load_usdkrw_monthly(), as_of_dt)
        bpm6_s = slice_as_of(load_bop_bpm6_pivot(), as_of_dt)
        bop_cutoff = bpm6_s.index.max() if not bpm6_s.empty else None
        live_fx = _fetch_live_market_tape(usdkrw_m=usdkrw_m)[1] if as_of_dt is None else None
        usdkrw = _resolve_usdkrw_for_cutoff(usdkrw_m, as_of_dt, live_fx)
        return build_live_nowcast_tab(
            customs_flash_df=slice_as_of(load_customs_trade_flash(), as_of_dt),
            krx_kospi_df=krx_df,
            krx_kosdaq_df=kdq_df,
            seibro_df=sei_df,
            hh_bop_df=slice_as_of(load_household_overseas_investment(), as_of_dt),
            fx_dep_df=slice_as_of(load_fx_deposits(), as_of_dt),
            usdkrw_m=usdkrw_m,
            usdkrw_spot=usdkrw,
            segment_fn=segment_krx_foreign_flows,
            horizon=hz,
            bop_cutoff_date=bop_cutoff,
            as_of=as_of_dt,
            etf_div_df=etf_div_df,
        )

    if active_tab == "tab-hedging-iip":
        usdkrw_m = slice_as_of(load_usdkrw_monthly(), as_of_dt)
        live_fx, live_kospi = _fetch_live_market_tape(usdkrw_m=usdkrw_m)[1:] if as_of_dt is None else (None, None)
        usdkrw = _resolve_usdkrw_for_cutoff(usdkrw_m, as_of_dt, live_fx)
        return build_hedging_iip_tab(
            reserves_df=slice_as_of(load_fx_reserves(), as_of_dt),
            iip_df=slice_as_of(load_iip_quarterly(), as_of_dt),
            holdings_df=slice_as_of(load_kospi_foreign_holdings(), as_of_dt),
            base_kospi=live_kospi,
            usdkrw_spot=usdkrw,
            microstructure_node=update_microstructure(None, as_of_dt=as_of_dt),
            horizon=hz,
            usdkrw_m=usdkrw_m,
        )

    # Default: Tab 1 — BoP Overview & Identity (+ PIT Availability & Flow Trend Panel)
    pit_datasets = _load_pit_datasets(as_of_dt)
    usdkrw_m = pit_datasets["usdkrw_m"]
    live_fx = _fetch_live_market_tape(usdkrw_m=usdkrw_m)[1] if as_of_dt is None else None
    usdkrw = _resolve_usdkrw_for_cutoff(usdkrw_m, as_of_dt, live_fx)
    return html.Div(
        id="bop-summary-container",
        children=build_overview_tab(
            bpm6_piv=pit_datasets["bpm6"],
            usdkrw_m=usdkrw_m,
            horizon=hz,
            agg_mode=ag,
            sign_mode=sg,
            exporter_conv=conv_v,
            nps_swap=nps_v,
            res_hedge=res_v,
            fgn_hedge=fgn_v,
            pit_datasets=pit_datasets,
            as_of=as_of_dt,
            usdkrw_spot=usdkrw,
            etf_div_df=etf_div_df,
        ),
    )


# ---------------------------------------------------------------------------
# Backward-Compatible Helpers (Preserves Pytest & External Call Contracts)
# ---------------------------------------------------------------------------

def _compute_etf_convexity_rebalance_bn(aum_bn: float, leverage: float, move_pct: float = 1.0) -> float:
    """Leveraged/Inverse ETF end-of-day dealer rebalance for a +1% index move: AUM * L * (L - 1) * dS/S."""
    return round(float(aum_bn) * float(leverage) * (float(leverage) - 1.0) * (float(move_pct) / 100.0), 1)


def update_microstructure(n_clicks: Any = None, as_of_dt: Optional[pd.Timestamp] = None):
    aum_map: Dict[str, tuple[float, str]] = {}
    if as_of_dt is None:
        aum_df = _safe_load_df(load_leveraged_etf_aums)
        if not aum_df.empty and "ticker" in aum_df.columns and "aum_krw_bn" in aum_df.columns:
            for _, r in aum_df.iterrows():
                val = pd.to_numeric(r.get("aum_krw_bn"), errors="coerce")
                if pd.notna(val) and float(val) > 0:
                    aum_map[str(r["ticker"])] = (float(val), str(r.get("source") or "DAO Live"))

    etf_table_data = []
    for name, bbg_ticker, lev in KOREA_LEVERAGED_ETF_SPEC:
        short_tkr = bbg_ticker.replace(" Equity", "")
        if as_of_dt is not None:
            etf_table_data.append({
                "ETF Name": name,
                "Ticker": short_tkr,
                "AUM (KRW Bn)": "N/A (PIT)",
                "Multiplier": f"{lev:+.1f}x",
                "Rebalance / +1% KOSPI Move": "N/A (PIT)",
                "Formula": "AUM × L × (L − 1) × +1%",
                "Status": "PIT Cutoff",
            })
            continue
        live_entry = aum_map.get(bbg_ticker)
        if live_entry is not None:
            aum_val, src_lbl = live_entry
            reb_bn = _compute_etf_convexity_rebalance_bn(aum_val, lev, 1.0)
            side = "Buy Futures" if reb_bn >= 0 else "Sell Futures"
            etf_table_data.append({
                "ETF Name": name,
                "Ticker": short_tkr,
                "AUM (KRW Bn)": f"{aum_val:,.1f}",
                "Multiplier": f"{lev:+.1f}x",
                "Rebalance / +1% KOSPI Move": f"{reb_bn:+.1f} Bn KRW ({side})",
                "Formula": "AUM × L × (L − 1) × +1%",
                "Status": "DAO Live" if "DAO" in src_lbl else src_lbl,
            })
        else:
            etf_table_data.append({
                "ETF Name": name,
                "Ticker": short_tkr,
                "AUM (KRW Bn)": "N/A",
                "Multiplier": f"{lev:+.1f}x",
                "Rebalance / +1% KOSPI Move": "Pending DAO Sync",
                "Formula": "AUM × L × (L − 1) × +1%",
                "Status": "Pending Sync",
            })

    table = _styled_table(
        etf_table_data,
        [{"name": k, "id": k} for k in etf_table_data[0].keys()],
        left_cols=["ETF Name", "Ticker", "Formula", "Status"],
        compact=True,
        show_toolbar=False,
        col_widths={
            "ETF Name": "215px",
            "Ticker": "100px",
            "AUM (KRW Bn)": "115px",
            "Multiplier": "96px",
            "Rebalance / +1% KOSPI Move": "215px",
            "Formula": "185px",
            "Status": "125px",
        },
    )
    retail_margin_chart = update_retail_flows(n_clicks, as_of_dt=as_of_dt)
    return html.Div([
        dbc.Alert(
            "Leveraged (+2x) & Inverse (−2x) ETFs exhibit positive convexity in EOD dealer rebalancing: Rebalance = AUM × L × (L − 1) × ΔS/S (both buy futures on rallies). Live AUMs sourced via Unified DAO (Zero-Mock).",
            color="info",
            className="py-2 mb-3 small",
        ),
        html.Small("Leveraged & Inverse ETF Dealer Hedging Matrix", className="text-muted fw-bold d-block mb-1"),
        table,
        html.Hr(className="border-secondary my-3"),
        html.Small("Domestic Retail Investor Margin Balance (KOFIA 신용융자 잔고)", className="text-muted fw-bold d-block mb-1"),
        retail_margin_chart,
    ])


def _prepare_retail_frame(frame: pd.DataFrame) -> pd.DataFrame:
    if frame.empty:
        return frame
    result = frame.copy()
    date_column = next((column for column in ("date", "trade_date", "TIME") if column in result.columns), None)
    value_column = next((column for column in ("value", "amount", "DATA_VALUE") if column in result.columns), None)
    if date_column is None or value_column is None:
        return pd.DataFrame()
    result["trade_date"] = pd.to_datetime(result[date_column], errors="coerce")
    vals = pd.to_numeric(result[value_column].astype(str).str.replace(",", "", regex=False), errors="coerce")
    max_abs = float(vals.abs().max()) if vals.notna().any() else 0.0
    if max_abs > 1e11:
        vals = vals / 1_000_000_000.0
    elif max_abs > 1e6:
        vals = vals / 1_000.0
    result["retail_value"] = vals
    return result.dropna(subset=["trade_date", "retail_value"]).sort_values("trade_date")


def _latest_market_value_with_date(
    frame: pd.DataFrame,
    symbol: str,
) -> Tuple[Optional[float], Optional[float], Optional[pd.Timestamp]]:
    """Return ``(latest_value, day_over_day_delta, latest_date)`` deduplicating intraday/duplicate dates."""
    if not isinstance(frame, pd.DataFrame) or frame.empty:
        return None, None, None
    values = None
    if isinstance(frame.columns, pd.MultiIndex):
        for field in ("close_price", "close", "PX_LAST", "OHLC"):
            key = (symbol, field)
            if key in frame.columns:
                values = frame[key]
                break
        if values is None:
            for col in frame.columns:
                if col[0] == symbol:
                    values = frame[col]
                    break
    else:
        for column in ("close_price", "close", "PX_LAST", "OHLC", symbol):
            if column in frame.columns:
                values = frame[column]
                break
    if values is None:
        return None, None, None
    s = pd.to_numeric(values, errors="coerce").dropna()
    if s.empty:
        return None, None, None
    latest_dt: Optional[pd.Timestamp] = None
    try:
        idx_dt = pd.to_datetime(s.index, errors="coerce").normalize()
        valid_mask = idx_dt.notna()
        if valid_mask.any():
            s = s.loc[valid_mask].groupby(idx_dt[valid_mask]).last().sort_index()
            latest_dt = pd.Timestamp(s.index[-1]).normalize()
    except Exception:
        pass
    latest = float(s.iloc[-1])
    previous = float(s.iloc[-2]) if len(s) > 1 else None
    return latest, (latest - previous if previous is not None else None), latest_dt


def _latest_market_value(frame: pd.DataFrame, symbol: str) -> Tuple[Optional[float], Optional[float]]:
    latest, delta, _ = _latest_market_value_with_date(frame, symbol)
    return latest, delta


MARKET_SNAPSHOT_SERIES = (
    ("KOSPI Index", "KOSPI Index", "index"),
    ("USDKRW Curncy", "USDKRW", "fx"),
    ("GVSK10YR Index", "KTB 10Y", "rate"),
    ("KOSDAQ Index", "KOSDAQ", "index"),
    ("KWN+1M Curncy", "KRW NDF 1M", "fx"),
)


def _load_market_snapshot(force_refresh: bool = False) -> list:
    quotes, _, _ = _fetch_live_market_tape()
    return [
        html.Div(
            f"{q['label']}: {q['value']:,.2f}{q['suffix']}" if q["value"] is not None else f"{q['label']}: N/A"
        )
        for q in quotes
    ]


def update_retail_flows(n_clicks: Any = None, as_of_dt: Optional[pd.Timestamp] = None):
    end_dt = as_of_dt.date() if as_of_dt is not None else date.today()
    start_dt = end_dt - timedelta(days=365)
    try:
        ret = _load_retail_frame(start_dt.strftime("%Y-%m-%d"), end_dt.strftime("%Y-%m-%d"))
        raw, source = (ret[0], ret[1]) if (isinstance(ret, tuple) and len(ret) >= 2) else (ret, "live source unavailable")
        frame = slice_as_of(_prepare_retail_frame(raw), as_of_dt)
        if frame.empty:
            return dbc.Alert(f"Retail positioning unavailable: {source}.", color="warning")
        fig = go.Figure(
            go.Scatter(
                x=frame["trade_date"],
                y=frame["retail_value"],
                mode="lines+markers",
                name="Credit Margin Balance",
                line=dict(color="#4dabf7", width=2.4),
                hovertemplate="%{x|%Y-%m-%d}<br>Margin Balance: %{y:,.1f} Bn KRW<extra></extra>",
            )
        )
        _dark_layout(fig, f"Retail Margin Balance ({source})", yaxis_title="Margin Balance (KRW Bn)", height=310, legend_h=False, top_margin=48)
        return dcc.Graph(figure=fig, config={"displayModeBar": False})
    except Exception as exc:
        logger.exception("Failed to fetch retail flows: %s", exc)
        return dbc.Alert("Retail positioning unavailable: live provider request failed.", color="warning")


def update_krx_flows(n_clicks: Any = None):
    end_dt = date.today()
    start_dt = end_dt - timedelta(days=90)
    try:
        raw_krx = _load_krx_flow_frame(start_dt.strftime("%Y-%m-%d"), end_dt.strftime("%Y-%m-%d"))
        if isinstance(raw_krx, tuple):
            raw_krx = raw_krx[0]
        if raw_krx.empty:
            return dcc.Graph(figure=go.Figure())
        krx_df = prepare_krx_flow_frame(raw_krx)
        krx_df = krx_df[pd.to_datetime(krx_df["trade_date"]) <= pd.Timestamp(end_dt)].copy()
        if krx_df.empty:
            return dcc.Graph(figure=go.Figure())
        segmented = segment_krx_foreign_flows(pd.Series(krx_df["flow_krw_bn"].values, index=krx_df["trade_date"]))
        fig = go.Figure()
        fig.add_trace(go.Bar(x=krx_df["trade_date"], y=krx_df["flow_krw_bn"], name="Total Foreign Net", marker_color=["#20c997" if v > 0 else "#fa5252" for v in krx_df["flow_krw_bn"]], opacity=0.55))
        fig.add_trace(go.Scatter(x=krx_df["trade_date"], y=segmented["Passive Index Trackers (ETFs)"].values, mode="lines", name="Passive ETFs (30D)", line=dict(color="#22d3ee", width=2.4)))
        fig.add_trace(go.Scatter(x=krx_df["trade_date"], y=segmented["Fast Money (Active Hedge Funds)"].values, mode="lines+markers", name="Fast Money (HF)", line=dict(color="#b197fc", width=1.4, dash="dot"), marker=dict(size=3)))
        _dark_layout(fig, "KOSPI Foreign Net Buy/Sell — BOK ECOS 802Y001/0030000", yaxis_title="KRW Bn", height=350, legend_h=True)
        return dcc.Graph(figure=fig, config={"displayModeBar": False})
    except Exception as exc:
        logger.error("Failed to fetch KRX flows: %s", exc)
        return dbc.Alert(f"Error loading KRX flows: {exc}", color="warning")


def update_outbound_flows(n_clicks: Any = None):
    end_dt = date.today()
    start_dt = end_dt - timedelta(days=60)
    try:
        raw_seibro = _load_seibro_flow_frame(start_dt.strftime("%Y-%m-%d"), end_dt.strftime("%Y-%m-%d"))
        if isinstance(raw_seibro, tuple):
            raw_seibro = raw_seibro[0]
        frame = prepare_seibro_flow_frame(raw_seibro)
        if frame.empty:
            return dbc.Alert("SEIBRO outbound flow data unavailable.", color="warning")
        fig = go.Figure(go.Bar(x=frame["trade_date"], y=frame["outbound_net_flow"], name="Net outbound flow", marker_color="#4dabf7"))
        _dark_layout(fig, "KSD SEIBRO Overseas Securities Settlement (Daily Net Buy − Sell)", yaxis_title="Mio USD", height=320, legend_h=False, top_margin=48)
        return dcc.Graph(figure=fig, config={"displayModeBar": False})
    except Exception as exc:
        logger.exception("Failed to fetch SEIBRO outbound flows: %s", exc)
        return dbc.Alert("SEIBRO outbound flow data unavailable.", color="warning")
