# -*- coding: utf-8 -*-
from __future__ import annotations

import datetime as _dt
import logging
import time as _time
from datetime import date, timedelta
import numpy as np
import pandas as pd
import dash
from dash import html, dcc, callback, Input, Output, State
import dash_mantine_components as dmc
from dash_iconify import DashIconify

from src.data import dao, unified_dao
from src.data.access.types import AccessPolicy

logger = logging.getLogger(__name__)

# Sparkline SVGs matching Stitch design
SPARKLINE_UP = "data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='48' height='12' viewBox='0 0 48 12' fill='none'><path d='M0 10 L14 8 L28 4 L48 1' stroke='%2300c896' stroke-width='1.5' stroke-linecap='round'/></svg>"
SPARKLINE_DOWN = "data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='48' height='12' viewBox='0 0 48 12' fill='none'><path d='M0 2 L16 5 L32 8 L48 11' stroke='%23ff4b4b' stroke-width='1.5' stroke-linecap='round'/></svg>"
SPARKLINE_FLAT = "data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='48' height='12' viewBox='0 0 48 12' fill='none'><path d='M0 6 L14 3 L28 7 L48 5' stroke='%23a3afbf' stroke-width='1.5' stroke-linecap='round'/></svg>"
SPARKLINE_STRATEGY = "data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='64' height='12' viewBox='0 0 64 12' fill='none'><path d='M0 10 L10 8 L22 9 L34 5 L46 6 L56 2 L64 1' stroke='%2300c896' stroke-width='1.5' stroke-linecap='round'/></svg>"

BENCHMARK_SPECS = [
    # (Category, Ticker, Description, Symbol, Kind, VolIndex)
    ("US EQUITIES & INDICES", "SPX", "S&P 500 Index", "SPX Index", "price", "VIX"),
    ("US EQUITIES & INDICES", "NDX", "Nasdaq 100", "NDX Index", "price", "VXN"),
    ("US EQUITIES & INDICES", "RUT", "Russell 2000", "RTY Index", "price", "RVX"),
    ("ASIAN EQUITIES", "N225", "Nikkei 225", "NKY Index", "price", "JNIV"),
    ("ASIAN EQUITIES", "HSI", "Hang Seng Index", "HSI Index", "price", "VHSI"),
    ("US RATES & YIELD CURVES", "US10Y", "US 10Y Benchmark", "USGG10YR Index", "rate", "MOVE"),
    ("US RATES & YIELD CURVES", "US2Y", "US 2Y Benchmark", "USGG2YR Index", "rate", "IV"),
    ("US RATES & YIELD CURVES", "2s10s", "10Y-2Y Curve Spread", "USGG10YR Index", "spread", "--"),
    ("CURRENCIES (G10 FX)", "DXY", "US Dollar Index", "DXY Curncy", "price", "3M"),
    ("CURRENCIES (G10 FX)", "EUR/USD", "Euro / US Dollar", "EURUSD Curncy", "price", "3M"),
    ("CURRENCIES (G10 FX)", "USD/JPY", "US Dollar / Yen", "USDJPY Curncy", "price", "3M"),
    ("COMMODITIES & ENERGY", "CL1", "WTI Crude Oil", "CL1 Comdty", "price", "OVX"),
    ("COMMODITIES & ENERGY", "XAUUSD", "Spot Gold", "XAU Curncy", "price", "GVZ"),
]

_SNAPSHOT_CACHE: dict[str, object] = {
    "rows": None,
    "as_of": None,
    "refreshed_at": None,
    "regime": None,
    "ts": 0.0,
}

_CAT_FILTER_MAP = {
    "ALL": None,
    "EQUITIES": ("EQUITIES",),
    "RATES": ("RATES",),
    "FX": ("CURRENCIES",),
    "COMMODITIES": ("COMMODITIES",),
}


def _fetch_live_regime_info() -> dict[str, str]:
    """Fetch canonical live Bridgewater/Macro regime summary from MacroMonitorEngine."""
    cached = _SNAPSHOT_CACHE.get("regime")
    now_ts = _time.monotonic()
    if isinstance(cached, dict) and (now_ts - float(_SNAPSHOT_CACHE.get("ts", 0.0))) < 60.0:
        return cached
    try:
        from src.analytics.engines.macro_monitor_engine import MacroMonitorEngine

        reg = MacroMonitorEngine.get_unified_macro_regime() or {}
        code = str(reg.get("regime_code") or "UNKNOWN").upper()
        dom = str(reg.get("dominant_regime") or "Unknown")
        g_bias = str(reg.get("growth_bias") or "Mixed")
        i_bias = str(reg.get("inflation_bias") or "Mixed")
        q_num = reg.get("quadrant", "-")
        as_of = str(reg.get("as_of") or str(date.today()))
        info = {
            "badge": f"Q{q_num} {code}",
            "dominant": dom.upper(),
            "subtext": f"Growth: {g_bias} · Infl: {i_bias}",
            "as_of": as_of,
            "color": "var(--accent-cyan)" if code == "DEFLATION" else ("var(--accent-red)" if code == "STAGFLATION" else "var(--accent-gold)"),
        }
        return info
    except Exception:
        return {
            "badge": "UNAVAILABLE",
            "dominant": "UNKNOWN",
            "subtext": "Canonical regime engine unavailable",
            "as_of": str(date.today()),
            "color": "var(--text-muted)",
        }


def _fetch_live_snapshot_rows(force_refresh: bool = False) -> tuple[list[dict], str, str]:
    """Load canonical live snapshot rows across BENCHMARK_SPECS via BACKTEST + knowledge_cutoff."""
    now_ts = _time.monotonic()
    cached_rows = _SNAPSHOT_CACHE.get("rows")
    if (
        not force_refresh
        and cached_rows is not None
        and (now_ts - float(_SNAPSHOT_CACHE.get("ts", 0.0))) < 55.0
    ):
        return (
            list(cached_rows),
            str(_SNAPSHOT_CACHE.get("as_of") or str(date.today())),
            str(_SNAPSHOT_CACHE.get("refreshed_at") or _dt.datetime.now().strftime("%H:%M:%S")),
        )

    end_dt = date.today()
    start_dt = end_dt - timedelta(days=450)
    now_utc = _dt.datetime.now(_dt.timezone.utc)
    symbols = list(dict.fromkeys([b[3] for b in BENCHMARK_SPECS] + ["USGG2YR Index", "VIX Index", "MOVE Index"]))

    df = pd.DataFrame()
    try:
        from src.data.access.live_helpers import load_live_history
        res = load_live_history(
            unified_dao,
            symbols=tuple(symbols),
            start=start_dt,
            end=end_dt,
            fields=("close_price",),
            allow_ingest=bool(force_refresh),
        )
        if hasattr(res, "data") and isinstance(res.data, pd.DataFrame) and not res.data.empty:
            df = res.data
    except Exception as exc:
        logger.warning(f"Batch Home snapshot DAO failed: {exc}")

    # Resilient per-symbol salvage if any single symbol invalidated batch
    if df.empty:
        frames = []
        for sym in symbols:
            try:
                from src.data.access.live_helpers import load_live_history
                r1 = load_live_history(
                    unified_dao,
                    symbols=(sym,),
                    start=start_dt,
                    end=end_dt,
                    fields=("close_price",),
                    allow_ingest=bool(force_refresh),
                )
                if hasattr(r1, "data") and isinstance(r1.data, pd.DataFrame) and not r1.data.empty:
                    frames.append(r1.data)
            except Exception:
                continue
        if frames:
            df = pd.concat(frames, axis=1)

    if df.empty:
        return [], "UNAVAILABLE", _dt.datetime.now().strftime("%H:%M:%S")

    df = df.apply(pd.to_numeric, errors="coerce").sort_index()
    max_dates = []
    rows = []
    for cat, ticker, name, sym, kind, vol_idx in BENCHMARK_SPECS:
        if kind == "spread":
            if "USGG10YR Index" not in df.columns or "USGG2YR Index" not in df.columns:
                continue
            s = ((df["USGG10YR Index"] - df["USGG2YR Index"]) * 100.0).dropna()
        else:
            if sym not in df.columns:
                continue
            s = df[sym].dropna()

        if len(s) < 2:
            continue
        max_dates.append(pd.Timestamp(s.index[-1]))
        spot = float(s.iloc[-1])
        if kind == "rate":
            d1 = float((s.iloc[-1] - s.iloc[-2]) * 100.0)
            m1 = float((s.iloc[-1] - s.iloc[-22]) * 100.0) if len(s) >= 22 else 0.0
        elif kind == "spread":
            d1 = float(s.iloc[-1] - s.iloc[-2])
            m1 = float(s.iloc[-1] - s.iloc[-22]) if len(s) >= 22 else 0.0
        else:
            d1 = float((s.iloc[-1] / s.iloc[-2] - 1.0) * 100.0)
            m1 = float((s.iloc[-1] / s.iloc[-22] - 1.0) * 100.0) if len(s) >= 22 else 0.0

        cur_year = pd.Timestamp(s.index[-1]).year
        s_ytd = s[pd.DatetimeIndex(s.index).year == cur_year]
        if s_ytd.empty:
            ytd = 0.0
        elif kind == "rate":
            ytd = float((s.iloc[-1] - s_ytd.iloc[0]) * 100.0)
        elif kind == "spread":
            ytd = float(s.iloc[-1] - s_ytd.iloc[0])
        else:
            ytd = float((s.iloc[-1] / s_ytd.iloc[0] - 1.0) * 100.0)

        if vol_idx == "VIX" and "VIX Index" in df.columns and not df["VIX Index"].dropna().empty:
            iv = f"{float(df['VIX Index'].dropna().iloc[-1]):.2f} VIX"
        elif vol_idx == "MOVE" and "MOVE Index" in df.columns and not df["MOVE Index"].dropna().empty:
            iv = f"{float(df['MOVE Index'].dropna().iloc[-1]):.1f} MOVE"
        elif vol_idx == "--":
            iv = "--"
        else:
            ret = s.pct_change().dropna()
            iv_val = float(ret.tail(30).std() * np.sqrt(252) * 100.0) if len(ret) >= 10 else 0.0
            iv = f"{iv_val:.2f} {vol_idx}"

        ma50 = float(s.tail(50).mean()) if len(s) >= 50 else spot
        ma200 = float(s.tail(200).mean()) if len(s) >= 200 else spot
        if spot > ma50 and ma50 > ma200:
            signal, trend = "OVERWEIGHT", "up"
        elif spot < ma50 and ma50 < ma200:
            signal, trend = "UNDERWEIGHT", "down"
        else:
            signal, trend = "NEUTRAL", "flat"

        if kind == "rate":
            spot_str = f"{spot:.3f}%"
            d1_str, m1_str, ytd_str = f"{d1:+.1f} bps", f"{m1:+.1f} bps", f"{ytd:+.1f} bps"
        elif kind == "spread":
            spot_str = f"{spot:+.1f} bps"
            d1_str, m1_str, ytd_str = f"{d1:+.1f} bps", f"{m1:+.1f} bps", f"{ytd:+.1f} bps"
        else:
            if ticker == "EUR/USD":
                spot_str = f"{spot:,.4f}"
            elif "CL1" in ticker or "XAU" in ticker:
                spot_str = f"${spot:,.2f}"
            else:
                spot_str = f"{spot:,.2f}"
            d1_str, m1_str, ytd_str = f"{d1:+.2f}%", f"{m1:+.2f}%", f"{ytd:+.2f}%"

        rows.append({
            "cat": cat,
            "ticker": ticker,
            "name": name,
            "spot": spot_str,
            "d1": d1_str,
            "m1": m1_str,
            "ytd": ytd_str,
            "iv": iv,
            "signal": signal,
            "trend": trend,
        })

    as_of_str = str(max(max_dates).date()) if max_dates else str(end_dt)
    refreshed_str = _dt.datetime.now().strftime("%H:%M:%S")
    regime_info = _fetch_live_regime_info()
    if rows:
        _SNAPSHOT_CACHE["rows"] = rows
        _SNAPSHOT_CACHE["as_of"] = as_of_str
        _SNAPSHOT_CACHE["refreshed_at"] = refreshed_str
        _SNAPSHOT_CACHE["regime"] = regime_info
        _SNAPSHOT_CACHE["ts"] = _time.monotonic()
    return rows, as_of_str, refreshed_str


def _filter_snapshot_rows(rows: list[dict], active_cat: str = "ALL", query: str = "") -> list[dict]:
    """Filter snapshot rows by asset-class tab and ticker/name search string."""
    out = rows or []
    cat_key = str(active_cat or "ALL").upper()
    allowed_tokens = _CAT_FILTER_MAP.get(cat_key)
    if allowed_tokens:
        out = [r for r in out if any(tok in str(r.get("cat", "")).upper() for tok in allowed_tokens)]
    q = str(query or "").strip().lower()
    if q:
        out = [
            r for r in out
            if q in str(r.get("ticker", "")).lower() or q in str(r.get("name", "")).lower() or q in str(r.get("cat", "")).lower()
        ]
    return out


def _render_snapshot_grid(rows=None, total_count=None, active_cat="ALL", search_query=""):
    if rows is None:
        all_rows, _, _ = _fetch_live_snapshot_rows()
        total_count = len(all_rows)
        rows = _filter_snapshot_rows(all_rows, active_cat=active_cat, query=search_query)
    total_n = total_count if total_count is not None else len(rows)

    grouped = {}
    for r in rows:
        cat = r.get("cat", "OTHER")
        grouped.setdefault(cat, []).append(r)

    table_rows = []
    if not rows:
        table_rows.append(
            html.Tr([
                html.Td(
                    "DataStatus.UNAVAILABLE or no matching assets for current filter.",
                    colSpan=8,
                    style={"padding": "16px", "textAlign": "center", "color": "var(--text-muted)"},
                )
            ])
        )
    for cat_name, items in grouped.items():
        # Category Band Header
        table_rows.append(
            html.Tr([
                html.Td([
                    html.Span("■ ", style={"color": "var(--accent-gold)", "fontWeight": 700}),
                    cat_name
                ], colSpan=8, className="stitch-category-row")
            ])
        )

        for item in items:
            d1_text = str(item.get("d1", ""))
            is_pos = "+" in d1_text
            is_neg = "-" in d1_text
            d1_color = "var(--accent-green)" if is_pos else ("var(--accent-red)" if is_neg else "var(--text-muted)")

            m1_text = str(item.get("m1", ""))
            ytd_text = str(item.get("ytd", ""))
            sig = str(item.get("signal", "NEUTRAL")).upper()

            trend_type = item.get("trend", "flat")
            trend_svg = SPARKLINE_UP if trend_type == "up" else (SPARKLINE_DOWN if trend_type == "down" else SPARKLINE_FLAT)

            # Signal badge
            if "OVERWEIGHT" in sig:
                badge_class = "stitch-badge-overweight"
            elif "UNDERWEIGHT" in sig:
                badge_class = "stitch-badge-underweight"
            else:
                badge_class = "stitch-badge-neutral"

            table_rows.append(
                html.Tr([
                    # Ticker & Asset Name
                    html.Td([
                        html.Span(item.get("ticker", ""), style={"fontFamily": "var(--font-data)", "fontWeight": 700, "color": "var(--text-primary)", "marginRight": "8px", "fontSize": "var(--fs-table-cell)"}),
                        html.Span(item.get("name", ""), style={"fontFamily": "var(--font-caption)", "color": "var(--text-muted)", "fontSize": "var(--fs-caption)"}),
                    ], style={"padding": "6px 12px", "borderBottom": "1px solid var(--border-subtle)"}),

                    # Spot
                    html.Td(
                        html.Span(item.get("spot", ""), style={"fontFamily": "var(--font-data)", "fontWeight": 600, "color": "var(--text-primary)", "fontSize": "var(--fs-table-cell)"}),
                        style={"padding": "6px 12px", "textAlign": "right", "borderBottom": "1px solid var(--border-subtle)"}
                    ),

                    # 1D
                    html.Td(
                        html.Span(d1_text, style={"fontFamily": "var(--font-data)", "fontWeight": 600, "color": d1_color, "fontSize": "var(--fs-table-cell)"}),
                        style={"padding": "6px 12px", "textAlign": "right", "borderBottom": "1px solid var(--border-subtle)"}
                    ),

                    # 1M
                    html.Td(
                        html.Span(m1_text, style={"fontFamily": "var(--font-data)", "color": "var(--accent-green)" if "+" in m1_text else ("var(--accent-red)" if "-" in m1_text else "var(--text-muted)"), "fontSize": "var(--fs-table-cell)"}),
                        style={"padding": "6px 12px", "textAlign": "right", "borderBottom": "1px solid var(--border-subtle)"}
                    ),

                    # YTD
                    html.Td(
                        html.Span(ytd_text, style={"fontFamily": "var(--font-data)", "color": "var(--accent-green)" if "+" in ytd_text else ("var(--accent-red)" if "-" in ytd_text else "var(--text-muted)"), "fontSize": "var(--fs-table-cell)"}),
                        style={"padding": "6px 12px", "textAlign": "right", "borderBottom": "1px solid var(--border-subtle)"}
                    ),

                    # Implied Vol
                    html.Td(
                        html.Span(item.get("iv", ""), style={"fontFamily": "var(--font-data)", "color": "var(--text-secondary)", "fontSize": "var(--fs-table-cell)"}),
                        style={"padding": "6px 12px", "textAlign": "right", "borderBottom": "1px solid var(--border-subtle)"}
                    ),

                    # Quant Signal
                    html.Td(
                        html.Span(sig, className=f"{badge_class}", style={"padding": "2px 6px", "borderRadius": "3px", "letterSpacing": "0.04em"}),
                        style={"padding": "6px 12px", "textAlign": "center", "borderBottom": "1px solid var(--border-subtle)"}
                    ),

                    # Trend Sparkline
                    html.Td(
                        html.Img(src=trend_svg, style={"width": "48px", "height": "12px", "display": "inline-block"}),
                        style={"padding": "6px 12px", "textAlign": "right", "borderBottom": "1px solid var(--border-subtle)"}
                    ),
                ], className="stitch-data-row")
            )

    header_cols = [
        ("TICKER / ASSET", "left"),
        ("SPOT / LEVEL", "right"),
        ("1D Δ", "right"),
        ("1M Δ", "right"),
        ("YTD", "right"),
        ("IMPLIED VOL", "right"),
        ("QUANT SIGNAL", "center"),
        ("TREND", "right"),
    ]

    th_elements = [
        html.Th(label, style={
            "fontFamily": "var(--font-caption)",
            "fontSize": "var(--fs-table-header)",
            "fontWeight": "var(--fw-caption)",
            "letterSpacing": "var(--ls-caption)",
            "color": "var(--accent-cyan)",
            "backgroundColor": "var(--bg-tertiary)",
            "padding": "8px 12px",
            "textAlign": align,
            "textTransform": "var(--tt-caption)",
            "borderBottom": "1px solid var(--border-subtle)"
        })
        for label, align in header_cols
    ]

    cat_badge_label = f"{len(rows)} Assets Tracked" if len(rows) == total_n else f"{len(rows)} of {total_n} Assets Tracked"
    active_c = str(active_cat or "ALL").upper()
    btn_specs = [
        ("ALL", "home-btn-all"),
        ("EQUITIES", "home-btn-equities"),
        ("RATES", "home-btn-rates"),
        ("FX", "home-btn-fx"),
        ("COMMODITIES", "home-btn-commodities"),
    ]

    return html.Div([
        # Table Header Toolbar
        html.Div([
            html.Div([
                DashIconify(icon="akar-icons:statistic-up", width=16, style={"color": "var(--accent-gold)", "marginRight": "6px"}),
                html.Span("Cross-Asset Tactical Snapshot", style={"fontFamily": "var(--font-heading)", "fontWeight": 700, "fontSize": "var(--fs-section)", "color": "var(--text-primary)", "marginRight": "10px"}),
                html.Span(cat_badge_label, id="home-asset-count-badge", style={"fontFamily": "var(--font-caption)", "fontSize": "var(--fs-caption)", "color": "var(--text-muted)", "background": "var(--bg-secondary)", "border": "1px solid var(--border-subtle)", "padding": "2px 6px", "borderRadius": "3px"}),
            ], style={"display": "flex", "alignItems": "center"}),

            html.Div([
                html.Div([
                    html.Button(
                        lbl,
                        id=bid,
                        className="stitch-filter-tab active" if active_c == lbl else "stitch-filter-tab",
                    )
                    for lbl, bid in btn_specs
                ], style={"display": "flex", "gap": "2px", "background": "var(--bg-secondary)", "border": "1px solid var(--border-subtle)", "padding": "2px", "borderRadius": "4px"}),

                dcc.Input(
                    id="home-ticker-search",
                    placeholder="Filter ticker...",
                    type="text",
                    value=search_query or "",
                    debounce=False,
                    style={"background": "var(--bg-secondary)", "border": "1px solid var(--border-subtle)", "borderRadius": "4px", "color": "var(--text-primary)", "fontSize": "var(--fs-body)", "fontFamily": "var(--font-ui)", "padding": "3px 8px", "width": "140px"}
                ),
                html.Button(DashIconify(icon="akar-icons:arrow-cycle", width=12, style={"color": "var(--text-muted)"}), id="home-refresh-btn", className="stitch-hdr-btn"),
            ], style={"display": "flex", "gap": "8px", "alignItems": "center"}),
        ], className="stitch-table-toolbar"),

        # Table
        html.Table([
            html.Thead(html.Tr(th_elements)),
            html.Tbody(table_rows),
        ], style={"width": "100%", "borderCollapse": "collapse"}),

        # Table Bottom Status Line
        html.Div([
            html.Div([
                html.Span(className="pulse-live"),
                html.Span("All feeds active · Sub-millisecond tick router NY4-PROD", style={"fontFamily": "var(--font-caption)", "fontSize": "var(--fs-caption)", "color": "var(--text-muted)"}),
            ], style={"display": "flex", "alignItems": "center"}),
            html.Div([
                html.Span("Pricing Engine: v2.9-Q", style={"fontFamily": "var(--font-caption)", "fontSize": "var(--fs-caption)", "color": "var(--text-muted)", "marginRight": "12px"}),
                html.Span("Composite Alpha Weight: 100%", style={"fontFamily": "var(--font-caption)", "fontSize": "var(--fs-caption)", "color": "var(--text-muted)"}),
            ], style={"display": "flex", "alignItems": "center"}),
        ], style={"background": "var(--bg-tertiary)", "padding": "6px 12px", "borderTop": "1px solid var(--border-subtle)", "display": "flex", "justifyContent": "space-between", "alignItems": "center"}),
    ], className="stitch-table-container")


def layout():
    cached_rows = _SNAPSHOT_CACHE.get("rows")
    if cached_rows is not None and (_time.monotonic() - float(_SNAPSHOT_CACHE.get("ts", 0.0))) < 55.0:
        live_rows = list(cached_rows)
        as_of_str = str(_SNAPSHOT_CACHE.get("as_of") or str(date.today()))
        refreshed_str = str(_SNAPSHOT_CACHE.get("refreshed_at") or _dt.datetime.now().strftime("%H:%M:%S"))
    else:
        live_rows, as_of_str, refreshed_str = [], "Loading...", "syncing"
    regime_info = _fetch_live_regime_info()
    # 1. Top Breadcrumb, Title & Fast Actions
    hero_bar = html.Div([
        html.Div([
            html.Div([
                dcc.Link("HOME", href="/", style={"color": "var(--text-muted)", "textDecoration": "none"}),
                html.Span(" › ", style={"color": "var(--text-muted)", "opacity": "0.5", "margin": "0 4px"}),
                html.Span("OVERVIEW", style={"color": "var(--accent-gold)", "fontWeight": 700}),
                html.Span(" / ", style={"color": "var(--text-muted)", "opacity": "0.5", "margin": "0 4px"}),
                html.Span("GLOBAL MACRO DESK 01", style={"color": "var(--text-muted)"}),
            ], className="stitch-breadcrumb"),
            html.Div([
                html.H1("Overview", className="stitch-page-title", style={"display": "inline-block", "margin": "0"}),
                html.Span([
                    html.Span(className="pulse-live"),
                    "LIVE DESK"
                ], style={"marginLeft": "10px", "padding": "2px 8px", "borderRadius": "4px", "backgroundColor": "var(--accent-soft-bg)", "color": "var(--accent-green)", "fontFamily": "var(--font-caption)", "fontSize": "var(--fs-caption)", "fontWeight": 700, "letterSpacing": "var(--ls-caption)", "border": "1px solid var(--border-subtle)"}),
                html.Span([
                    f"As Of {as_of_str} · Synced ",
                    html.Span(refreshed_str, id="sync-counter", style={"color": "var(--text-primary)", "fontWeight": 600}),
                ], id="home-freshness-badge", style={"marginLeft": "12px", "color": "var(--text-muted)", "fontSize": "var(--fs-caption)", "fontFamily": "var(--font-data)"}),
            ], style={"display": "flex", "alignItems": "center", "flexWrap": "wrap"}),
            html.P("Global cross-asset quantitative trading and multi-horizon research platform.", style={"color": "var(--text-muted)", "fontFamily": "var(--font-caption)", "fontSize": "var(--fs-body)", "margin": "4px 0 0 0"}),
        ]),

        html.Div([
            html.Button([
                DashIconify(icon="akar-icons:download", width=13),
                "EXPORT (CSV/PARQUET)"
            ], className="stitch-btn-secondary"),
            html.Button([
                DashIconify(icon="akar-icons:arrow-cycle", width=13, style={"color": "var(--accent-gold)"}),
                "SYNC BOOK"
            ], className="stitch-btn-secondary", id="btn-sync-book"),
            html.Button([
                DashIconify(icon="akar-icons:grid", width=14),
                "Custom Layout"
            ], className="stitch-btn-gold"),
        ], style={"display": "flex", "gap": "6px", "alignItems": "center"}),
    ], style={"backgroundColor": "var(--bg-card)", "boxShadow": "var(--card-shadow)", "padding": "10px 14px", "borderRadius": "var(--card-radius)", "border": "1px solid var(--border-subtle)", "display": "flex", "justifyContent": "space-between", "alignItems": "center", "flexWrap": "wrap", "gap": "10px", "marginBottom": "10px"})

    # 2. KPI Cards Strip
    kpi_strip = dmc.Grid([
        # Card 1: Active Strategies
        dmc.GridCol([
            html.Div([
                html.Div([
                    html.Span("ACTIVE STRATEGIES", className="stitch-metric-label"),
                    DashIconify(icon="akar-icons:settings-vertical", width=16, style={"color": "var(--text-muted)"}),
                ], style={"display": "flex", "justifyContent": "space-between", "alignItems": "center"}),
                html.Div([
                    html.Span("12", className="stitch-metric-val"),
                    html.Div([
                        DashIconify(icon="akar-icons:statistic-up", width=14, style={"color": "var(--accent-green)", "marginRight": "4px"}),
                        html.Span("+8.4% 30D", style={"fontFamily": "var(--font-data)", "color": "var(--accent-green)", "fontSize": "var(--fs-table-cell)", "fontWeight": 600}),
                    ], style={"display": "flex", "justifyContent": "space-between", "alignItems": "center"}),
                ], style={"display": "flex", "justifyContent": "space-between", "alignItems": "baseline", "margin": "4px 0"}),
                html.Div([
                    html.Span("+2 deployed this week", style={"fontFamily": "var(--font-caption)", "color": "var(--text-muted)", "fontSize": "var(--fs-caption)"}),
                    html.Img(src=SPARKLINE_STRATEGY, style={"width": "64px", "height": "12px"}),
                ], style={"display": "flex", "justifyContent": "space-between", "alignItems": "center", "borderTop": "1px solid var(--border-subtle)", "paddingTop": "6px", "marginTop": "4px"}),
            ], className="stitch-metric-card")
        ], span=3),

        # Card 2: Open Positions
        dmc.GridCol([
            html.Div([
                html.Div([
                    html.Span("OPEN POSITIONS", className="stitch-metric-label"),
                    DashIconify(icon="akar-icons:circle", width=16, style={"color": "var(--accent-green)"}),
                ], style={"display": "flex", "justifyContent": "space-between", "alignItems": "center"}),
                html.Div([
                    html.Span("8", className="stitch-metric-val"),
                    html.Span([
                        "Util: ",
                        html.Span("62.0%", style={"color": "var(--text-primary)", "fontWeight": 600})
                    ], style={"fontFamily": "var(--font-data)", "color": "var(--text-muted)", "fontSize": "var(--fs-table-cell)"}),
                ], style={"display": "flex", "justifyContent": "space-between", "alignItems": "baseline", "margin": "4px 0"}),
                html.Div([
                    html.Div([
                        html.Div(style={"width": "62%", "height": "100%", "backgroundColor": "var(--accent-green)", "borderRadius": "2px"}),
                    ], style={"width": "100%", "height": "4px", "backgroundColor": "var(--bg-tertiary)", "borderRadius": "2px", "marginBottom": "6px"}),
                    html.Div([
                        html.Span("Gross: $48.2M", style={"fontFamily": "var(--font-data)", "color": "var(--text-muted)", "fontSize": "var(--fs-caption)"}),
                        html.Span("Net: +$14.1M", style={"fontFamily": "var(--font-data)", "color": "var(--accent-green)", "fontWeight": 600, "fontSize": "var(--fs-caption)"}),
                    ], style={"display": "flex", "justifyContent": "space-between"}),
                ], style={"borderTop": "1px solid var(--border-subtle)", "paddingTop": "6px", "marginTop": "4px"}),
            ], className="stitch-metric-card")
        ], span=3),

        # Card 3: Active Portfolios
        dmc.GridCol([
            html.Div([
                html.Div([
                    html.Span("ACTIVE PORTFOLIOS", className="stitch-metric-label"),
                    DashIconify(icon="akar-icons:folder", width=16, style={"color": "var(--accent-cyan)"}),
                ], style={"display": "flex", "justifyContent": "space-between", "alignItems": "center"}),
                html.Div([
                    html.Span("3", className="stitch-metric-val"),
                    html.Span("Target Vol: 8.5%", style={"fontFamily": "var(--font-data)", "color": "var(--text-muted)", "fontSize": "var(--fs-table-cell)"}),
                ], style={"display": "flex", "justifyContent": "space-between", "alignItems": "baseline", "margin": "4px 0"}),
                html.Div([
                    html.Span("Alpha", style={"color": "var(--text-secondary)", "fontSize": "var(--fs-caption)"}),
                    html.Span(" · ", style={"color": "var(--text-muted)"}),
                    html.Span("G10 Carry", style={"color": "var(--text-secondary)", "fontSize": "var(--fs-caption)"}),
                    html.Span(" · ", style={"color": "var(--text-muted)"}),
                    html.Span("US Steepener", style={"color": "var(--text-secondary)", "fontSize": "var(--fs-caption)"}),
                ], style={"fontFamily": "var(--font-caption)", "borderTop": "1px solid var(--border-subtle)", "paddingTop": "6px", "marginTop": "4px", "whiteSpace": "nowrap", "overflow": "hidden", "textOverflow": "ellipsis"}),
            ], className="stitch-metric-card")
        ], span=3),

        # Card 4: Live Macro Regime
        dmc.GridCol([
            html.Div([
                html.Div([
                    html.Span("MACRO REGIME", className="stitch-metric-label"),
                    DashIconify(icon="akar-icons:network", width=16, style={"color": regime_info["color"]}),
                ], style={"display": "flex", "justifyContent": "space-between", "alignItems": "center"}),
                html.Div([
                    html.Span(regime_info["badge"], id="home-regime-badge", style={"padding": "3px 8px", "borderRadius": "3px", "backgroundColor": regime_info["color"], "color": "#0b0f19", "fontFamily": "var(--font-caption)", "fontWeight": 700, "fontSize": "var(--fs-caption)", "letterSpacing": "var(--ls-caption)"}),
                    html.Span(regime_info["dominant"], style={"fontFamily": "var(--font-data)", "color": regime_info["color"], "fontSize": "var(--fs-table-cell)", "fontWeight": 600}),
                ], style={"display": "flex", "justifyContent": "space-between", "alignItems": "center", "margin": "6px 0"}),
                html.Div([
                    html.Span(regime_info["subtext"], style={"fontFamily": "var(--font-caption)", "color": "var(--text-muted)", "fontSize": "var(--fs-caption)"}),
                    html.Span(f"As Of {regime_info['as_of']}", style={"fontFamily": "var(--font-caption)", "color": "var(--text-muted)", "fontSize": "10px", "fontWeight": 700}),
                ], style={"display": "flex", "justifyContent": "space-between", "borderTop": "1px solid var(--border-subtle)", "paddingTop": "6px", "marginTop": "4px"}),
            ], className="stitch-metric-card")
        ], span=3),
    ], mb="sm")

    # 3. Cross-Asset Tactical Snapshot Container
    snapshot_panel = html.Div(
        id="snapshot-table-container",
        children=_render_snapshot_grid(live_rows, total_count=len(live_rows), active_cat="ALL", search_query=""),
    )
    active_store = dcc.Store(id="home-active-cat", data="ALL")

    # 4. Quick Launch Interactive Modules (4 Cards)
    quick_modules = dmc.Grid([
        # Module 1: Macro Monitor
        dmc.GridCol([
            html.Div([
                html.Div([
                    html.Div([
                        DashIconify(icon="akar-icons:globe", width=16, style={"color": "var(--accent-gold)", "marginRight": "6px"}),
                        html.Span("Macro Monitor", style={"fontFamily": "var(--font-heading)", "fontWeight": 700, "fontSize": "var(--fs-section)", "color": "var(--text-primary)"}),
                    ], style={"display": "flex", "alignItems": "center"}),
                    html.Span("WORKSPACE 01", className="stitch-module-chip"),
                ], style={"display": "flex", "justifyContent": "space-between", "alignItems": "center", "marginBottom": "6px"}),
                html.P("Real-time global liquidity, central bank rate curves & Taylor rule nowcasts across G10.", style={"fontFamily": "var(--font-ui)", "color": "var(--text-muted)", "fontSize": "var(--fs-body)", "lineHeight": "1.45", "margin": "0 0 12px 0"}),
                dcc.Link([
                    html.Span("Launch Workspace →", style={"fontFamily": "var(--font-button)", "fontSize": "var(--fs-button)", "fontWeight": "var(--fw-button)", "color": "var(--accent-gold)"}),
                ], href="/macro-monitor", style={"textDecoration": "none"}),
            ], className="stitch-module-card", style={"borderLeft": "3px solid var(--accent-gold)"})
        ], span=3),

        # Module 2: FX Trade Scanner
        dmc.GridCol([
            html.Div([
                html.Div([
                    html.Div([
                        DashIconify(icon="akar-icons:search", width=16, style={"color": "var(--accent-green)", "marginRight": "6px"}),
                        html.Span("FX Trade Scanner", style={"fontFamily": "var(--font-heading)", "fontWeight": 700, "fontSize": "var(--fs-section)", "color": "var(--text-primary)"}),
                    ], style={"display": "flex", "alignItems": "center"}),
                    html.Span("SCANNER 04", className="stitch-module-chip"),
                ], style={"display": "flex", "justifyContent": "space-between", "alignItems": "center", "marginBottom": "6px"}),
                html.P("G10/EM multi-horizon carry, valuation z-scores & volatility surface mispricings.", style={"fontFamily": "var(--font-ui)", "color": "var(--text-muted)", "fontSize": "var(--fs-body)", "lineHeight": "1.45", "margin": "0 0 12px 0"}),
                dcc.Link([
                    html.Span("Launch Scanner →", style={"fontFamily": "var(--font-button)", "fontSize": "var(--fs-button)", "fontWeight": "var(--fw-button)", "color": "var(--accent-green)"}),
                ], href="/trade-scanner", style={"textDecoration": "none"}),
            ], className="stitch-module-card", style={"borderLeft": "3px solid var(--accent-green)"})
        ], span=3),

        # Module 3: Scenario Planner
        dmc.GridCol([
            html.Div([
                html.Div([
                    html.Div([
                        DashIconify(icon="akar-icons:calculator", width=16, style={"color": "var(--accent-amber)", "marginRight": "6px"}),
                        html.Span("Scenario Planner", style={"fontFamily": "var(--font-heading)", "fontWeight": 700, "fontSize": "var(--fs-section)", "color": "var(--text-primary)"}),
                    ], style={"display": "flex", "alignItems": "center"}),
                    html.Span("RISK ENGINE", className="stitch-module-chip"),
                ], style={"display": "flex", "justifyContent": "space-between", "alignItems": "center", "marginBottom": "6px"}),
                html.P("Monte Carlo macro stress-test & geopolitics shock simulations across active books.", style={"fontFamily": "var(--font-ui)", "color": "var(--text-muted)", "fontSize": "var(--fs-body)", "lineHeight": "1.45", "margin": "0 0 12px 0"}),
                dcc.Link([
                    html.Span("Open Simulator →", style={"fontFamily": "var(--font-button)", "fontSize": "var(--fs-button)", "fontWeight": "var(--fw-button)", "color": "var(--accent-amber)"}),
                ], href="/scenario", style={"textDecoration": "none"}),
            ], className="stitch-module-card", style={"borderLeft": "3px solid var(--accent-amber)"})
        ], span=3),

        # Module 4: Portfolio Manager
        dmc.GridCol([
            html.Div([
                html.Div([
                    html.Div([
                        DashIconify(icon="akar-icons:folder", width=16, style={"color": "var(--accent-cyan)", "marginRight": "6px"}),
                        html.Span("Portfolio Manager", style={"fontFamily": "var(--font-heading)", "fontWeight": 700, "fontSize": "var(--fs-section)", "color": "var(--text-primary)"}),
                    ], style={"display": "flex", "alignItems": "center"}),
                    html.Span("ALLOCATION", className="stitch-module-chip"),
                ], style={"display": "flex", "justifyContent": "space-between", "alignItems": "center", "marginBottom": "6px"}),
                html.P("Factor tilts, VaR decomposition, tracking error & desk margin utilization metrics.", style={"fontFamily": "var(--font-ui)", "color": "var(--text-muted)", "fontSize": "var(--fs-body)", "lineHeight": "1.45", "margin": "0 0 12px 0"}),
                dcc.Link([
                    html.Span("Manage Books →", style={"fontFamily": "var(--font-button)", "fontSize": "var(--fs-button)", "fontWeight": "var(--fw-button)", "color": "var(--accent-cyan)"}),
                ], href="/portfolio", style={"textDecoration": "none"}),
            ], className="stitch-module-card", style={"borderLeft": "3px solid var(--accent-cyan)"})
        ], span=3),
    ], mb="md")

    return html.Div([
        active_store,
        hero_bar,
        kpi_strip,
        snapshot_panel,
        quick_modules,
    ], style={"padding": "0", "width": "100%"})


@callback(
    Output("home-active-cat", "data"),
    Input("home-btn-all", "n_clicks"),
    Input("home-btn-equities", "n_clicks"),
    Input("home-btn-rates", "n_clicks"),
    Input("home-btn-fx", "n_clicks"),
    Input("home-btn-commodities", "n_clicks"),
    prevent_initial_call=True,
)
def _select_home_category(n_all, n_eq, n_rates, n_fx, n_cmd):
    ctx = dash.callback_context
    trig = ctx.triggered[0]["prop_id"].split(".")[0] if ctx.triggered else ""
    mapping = {
        "home-btn-all": "ALL",
        "home-btn-equities": "EQUITIES",
        "home-btn-rates": "RATES",
        "home-btn-fx": "FX",
        "home-btn-commodities": "COMMODITIES",
    }
    return mapping.get(trig, "ALL")


@callback(
    Output('snapshot-table-container', 'children'),
    Output('home-freshness-badge', 'children'),
    Input('home-active-cat', 'data'),
    Input('home-ticker-search', 'value'),
    Input('home-refresh-btn', 'n_clicks'),
    Input('btn-sync-book', 'n_clicks'),
    Input('status-interval', 'n_intervals'),
    prevent_initial_call=False,
)
def update_snapshot(active_cat='ALL', search_query='', n_ref=None, n_sync=None, n_int=None):
    ctx = dash.callback_context
    trig = ctx.triggered[0]["prop_id"].split(".")[0] if ctx.triggered else ""
    force = trig in ("home-refresh-btn", "btn-sync-book")
    rows, as_of_str, refreshed_str = _fetch_live_snapshot_rows(force_refresh=force)
    filtered = _filter_snapshot_rows(rows, active_cat=active_cat or "ALL", query=search_query or "")
    freshness_children = [
        f"As Of {as_of_str} · Synced ",
        html.Span(refreshed_str, id="sync-counter", style={"color": "var(--text-primary)", "fontWeight": 600}),
    ]
    return _render_snapshot_grid(filtered, total_count=len(rows), active_cat=active_cat or "ALL", search_query=search_query or ""), freshness_children
