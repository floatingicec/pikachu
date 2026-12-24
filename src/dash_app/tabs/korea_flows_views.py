# -*- coding: utf-8 -*-
"""Institutional View Builders for the Korea FX Flows & IMF BPM6 Balance of Payments Monitor.

Pure Dash/Plotly builders organized across 5 institutional sub-tabs:
1. BoP Overview & Closed IMF BPM6 Identity (Waterfall, 12M vs USDKRW, Spot Clearing, Hierarchy Table)
2. Current Account & Trade Nowcast (Sub-components, FY25/26 + KCS Flash, Basis Gap, Terms of Trade)
3. Capital & Financial Account (Capital Acct, Sector Outflows, Foreign Inflows, FDI, Other Inv, NPS/HH)
4. Live T+1 Nowcast Bridge (Post-BoP Lag: KCS Flash, Daily KOSPI+KOSDAQ, SEIBRO Tracking, FX Deposits)
5. Hedging, Reserves, IIP & Microstructure (Reserves, External Debt, Quarterly IIP, FWD Matrix, ETF/KOFIA)
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

import dash_bootstrap_components as dbc
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from dash import dcc, html
from plotly.subplots import make_subplots

from src.dash_app.components.ag_grid import create_ag_grid
from src.dash_app.components.korea_flows_pit import build_pit_trend_panel

from src.data.korea_flows.bok_fetcher import BPM6_ITEM_SPEC
from src.data.korea_flows.etf_dividend_outflow import summarize_korea_etf_dividends
from src.data.korea_flows.fwd_hedge_model import (
    aggregate_bpm6_frame,
    calculate_fwd_hedge_demand_matrix,
    calculate_fx_clearing_model,
    enrich_bpm6_aggregates,
)

# ---------------------------------------------------------------------------
# Shared Institutional Styling Helpers
# ---------------------------------------------------------------------------

_C_BG_HEADER = "#1a1f2b"
_C_BG_CELL = "#11151e"
_C_BG_ALT = "#151a25"
_C_BORDER = "#262d3d"
_C_TEXT = "#e6eaf2"
_C_MUTED = "#8d96a8"
_C_GREEN = "#20c997"
_C_RED = "#fa5252"
_C_BLUE = "#4dabf7"
_C_GOLD = "#ffd43b"
_C_ORANGE = "#ff922b"
_C_PURPLE = "#b197fc"
_C_PINK = "#f06595"
_C_CYAN = "#22d3ee"
_C_GRAY = "#868e96"


def fmt_usd_b(val: float, signed: bool = False) -> str:
    if pd.isna(val):
        return "--"
    if val < 0:
        return f"-${abs(val):,.1f}B"
    return f"+${val:,.1f}B" if signed else f"${val:,.1f}B"


def fmt_mn(val: float, signed: bool = True, decimals: int = 1) -> str:
    if pd.isna(val):
        return "--"
    if signed:
        return f"{val:+,.{decimals}f}"
    return f"{val:,.{decimals}f}"


def _badge(text: str, color: str = "secondary", extra_cls: str = "") -> html.Span:
    palette = {
        "final": ("rgba(32,201,151,0.14)", "#20c997", "rgba(32,201,151,0.38)"),
        "flash": ("rgba(255,212,59,0.14)", "#ffd43b", "rgba(255,212,59,0.38)"),
        "live": ("rgba(77,171,247,0.14)", "#4dabf7", "rgba(77,171,247,0.38)"),
        "model": ("rgba(177,151,252,0.14)", "#b197fc", "rgba(177,151,252,0.38)"),
        "warn": ("rgba(250,82,82,0.14)", "#fa5252", "rgba(250,82,82,0.38)"),
        "secondary": ("rgba(141,150,168,0.12)", "#adb5bd", "rgba(141,150,168,0.28)"),
    }
    bg, fg, bd = palette.get(color, palette["secondary"])
    return html.Span(
        text,
        className=f"me-1 {extra_cls}".strip(),
        style={
            "display": "inline-block",
            "padding": "2px 7px",
            "fontSize": "10px",
            "fontWeight": "700",
            "letterSpacing": "0.04em",
            "borderRadius": "4px",
            "backgroundColor": bg,
            "color": fg,
            "border": f"1px solid {bd}",
            "textTransform": "uppercase",
            "verticalAlign": "middle",
        },
    )


def _section_header(title: str, subtitle: str = "", badges: Optional[List[tuple[str, str]]] = None) -> html.Div:
    pill_nodes = [_badge(txt, clr) for txt, clr in (badges or [])]
    return html.Div(
        [
            html.Div(
                [
                    html.Span(title, style={"fontSize": "14px", "fontWeight": "700", "color": _C_TEXT, "letterSpacing": "0.01em"}),
                    html.Span(pill_nodes, className="ms-2"),
                ],
                className="d-flex flex-wrap align-items-center gap-1",
            ),
            html.Small(subtitle, style={"color": _C_MUTED, "fontSize": "11.5px"}) if subtitle else html.Span(),
        ],
        className="mb-2 mt-1",
    )


def _dark_layout(
    fig: go.Figure,
    title: str,
    yaxis_title: str = "",
    height: int = 395,
    legend_h: bool = True,
    right_margin: int = 24,
    top_margin: Optional[int] = None,
    hovermode: str = "x unified",
) -> go.Figure:
    t_pad = top_margin if top_margin is not None else (92 if legend_h else 50)
    layout_kwargs: Dict[str, Any] = dict(
        title=dict(text=title, x=0.01, y=0.97, xanchor="left", font=dict(size=13.5, color=_C_TEXT)),
        template="plotly_dark",
        plot_bgcolor="rgba(17,21,30,0.45)",
        paper_bgcolor="rgba(17,21,30,0.0)",
        height=height,
        margin=dict(l=54, r=right_margin, t=t_pad, b=40),
        yaxis_title=yaxis_title,
        hovermode=hovermode,
        font=dict(family="Inter, Segoe UI, system-ui, sans-serif", size=11, color="#cfd6e3"),
    )
    if legend_h:
        layout_kwargs["legend"] = dict(
            orientation="h",
            yanchor="bottom",
            y=1.02,
            xanchor="left",
            x=0.0,
            font=dict(size=10.2),
            bgcolor="rgba(0,0,0,0)",
            itemsizing="constant",
        )
    fig.update_layout(**layout_kwargs)
    fig.update_xaxes(showgrid=True, gridcolor="rgba(255,255,255,0.05)", zeroline=False)
    fig.update_yaxes(showgrid=True, gridcolor="rgba(255,255,255,0.07)", zeroline=True, zerolinecolor="rgba(255,255,255,0.22)")
    return fig


def _styled_table(
    data: List[Dict[str, Any]],
    columns: List[Dict[str, str]],
    left_cols: Optional[List[str]] = None,
    cond_styles: Optional[List[Dict[str, Any]]] = None,
    font_size: str = "11.5px",
    max_height: Optional[str] = None,
    wrap: bool = False,
    fixed_header: bool = False,
    col_widths: Optional[Dict[str, str]] = None,
) -> html.Div:
    left_set = {str(c) for c in (left_cols or [])}
    widths_map = col_widths or {}

    pnl_hint_cols: set[str] = set()
    for rule in (cond_styles or []):
        cond_if = rule.get("if", {}) if isinstance(rule, dict) else {}
        col_id = cond_if.get("column_id")
        color_val = str(rule.get("color", "")).lower()
        if col_id and any(h in color_val for h in ("20c997", "fa5252", "00e676", "ff5252", "green", "red", "22c55e", "ef4444")):
            pnl_hint_cols.add(str(col_id))

    col_defs: List[Dict[str, Any]] = []
    for col in columns:
        cid = str(col.get("id", ""))
        raw_name = col.get("name", cid)
        header = " / ".join(str(x) for x in raw_name) if isinstance(raw_name, (list, tuple)) else str(raw_name)
        is_left = cid in left_set
        cdef: Dict[str, Any] = {
            "field": cid,
            "headerName": header,
            "sortable": True,
            "resizable": True,
            "filter": "agTextColumnFilter",
            "floatingFilter": False,
            "tooltipField": cid,
            "minWidth": 84,
        }
        w_raw = widths_map.get(cid)
        if w_raw:
            digits = "".join(ch for ch in str(w_raw) if ch.isdigit())
            if digits:
                w_px = max(50, int(digits))
                cdef["width"] = w_px
                cdef["minWidth"] = w_px if is_left else min(w_px, 140)
        low = f"{cid} {header}".lower()
        if not is_left:
            cdef["type"] = "rightAligned"
            cdef["cellClass"] = "stitch-ag-num"
            cdef["headerClass"] = "ag-right-aligned-header"
            if cid in pnl_hint_cols:
                cdef["cellRenderer"] = "StitchPnlCell"
        elif any(tok in low for tok in ("status", "signal", "regime", "stance")) and not wrap:
            cdef["cellRenderer"] = "StitchStatusPill"
        if wrap and is_left:
            cdef["wrapText"] = True
            cdef["autoHeight"] = True
        col_defs.append(cdef)

    rows = list(data or [])
    use_auto = True
    height_px = 380
    if max_height:
        digits = "".join(ch for ch in str(max_height) if ch.isdigit())
        if digits:
            height_px = max(220, int(digits))
            use_auto = len(rows) <= 10 and not fixed_header
    elif len(rows) > 18:
        use_auto = False
        height_px = 420

    return create_ag_grid(
        rows,
        column_defs=col_defs,
        auto_height=use_auto,
        height=height_px,
        pagination=len(rows) > 25,
        page_size=25,
        floating_filter=False,
        quick_filter=len(rows) > 15,
        csv_filename="korea_flows_table.csv",
        fit_columns=len(col_defs) <= 11,
        column_size="sizeToFit" if len(col_defs) <= 11 else "autoSize",
        dash_grid_options={"rowHeight": 30} if not wrap else {},
    )


def _filter_horizon(df: pd.DataFrame, horizon: str, date_col: Optional[str] = None) -> pd.DataFrame:
    if df is None or df.empty:
        return df
    idx = pd.to_datetime(df[date_col]) if date_col else pd.to_datetime(df.index)
    max_dt = idx.max()
    if horizon == "YTD":
        cutoff = pd.Timestamp(year=max_dt.year, month=1, day=1)
    elif horizon == "1Y":
        cutoff = max_dt - pd.DateOffset(months=11)
    elif horizon == "2Y":
        cutoff = max_dt - pd.DateOffset(months=23)
    else:  # 3Y / All
        cutoff = max_dt - pd.DateOffset(months=47)
    return df.loc[idx >= cutoff].copy()


def _agg_label(agg_mode: str) -> str:
    return {
        "M": "Monthly",
        "3M": "3M Rolling Sum",
        "12M": "12M Rolling Sum",
        "Z3Y": "3Y Z-Score (σ)",
    }.get(agg_mode, "Monthly")


def _unit_label(agg_mode: str) -> str:
    return "σ (3Y Z-Score)" if agg_mode == "Z3Y" else "Mio USD"


def _card_panel(children: Any, class_name: str = "mb-3") -> dbc.Card:
    return dbc.Card(
        dbc.CardBody(children, className="p-3"),
        className=class_name,
        style={
            "backgroundColor": "#131722",
            "border": f"1px solid {_C_BORDER}",
            "borderRadius": "8px",
        },
    )


def _sign_mult(fx_sign: int, sign_mode: str) -> int:
    return fx_sign if sign_mode == "fx" else 1


# ---------------------------------------------------------------------------
# Top Market Tape + KPI Ribbon
# ---------------------------------------------------------------------------

def build_market_tape_and_kpis(
    market_quotes: List[Dict[str, Any]],
    bpm6_piv: pd.DataFrame,
    reserves_df: pd.DataFrame,
    legacy_pressure: Optional[Dict[str, Any]],
    agg_mode: str,
    exporter_conv: float,
    nps_swap: float,
    res_hedge: float,
    fgn_hedge: float,
) -> html.Div:
    # 1. Compact live terminal quote strip
    chips = []
    for q in market_quotes:
        val = q.get("value")
        delta = q.get("delta")
        suffix = q.get("suffix", "")
        note = q.get("note", "")
        val_txt = f"{val:,.2f}{suffix}" if val is not None else "N/A"
        if delta is not None:
            d_clr = _C_GREEN if delta >= 0 else _C_RED
            d_txt = f"{delta:+,.2f}{suffix}"
        else:
            d_clr = _C_MUTED
            d_txt = ""
        chips.append(
            html.Div(
                [
                    html.Span(q["label"], style={"fontSize": "10px", "color": _C_MUTED, "fontWeight": "600", "letterSpacing": "0.04em"}),
                    html.Span(val_txt, className="ms-2", style={"fontSize": "12px", "color": _C_TEXT, "fontWeight": "700", "fontFamily": "JetBrains Mono, Consolas, monospace"}),
                    html.Span(f" {d_txt}", style={"fontSize": "10.5px", "color": d_clr, "fontFamily": "JetBrains Mono, Consolas, monospace"}) if d_txt else html.Span(),
                    html.Span(f" ({note})", style={"fontSize": "10px", "color": _C_GOLD, "fontFamily": "JetBrains Mono, Consolas, monospace"}) if note else html.Span(),
                ],
                style={
                    "backgroundColor": "#151a26",
                    "border": f"1px solid {_C_BORDER}",
                    "borderRadius": "5px",
                    "padding": "4px 10px",
                    "whiteSpace": "nowrap",
                },
            )
        )

    # Append official FX Reserves chip (732Y001)
    if reserves_df is not None and not reserves_df.empty:
        r_last = reserves_df.iloc[-1]
        r_prev = reserves_df.iloc[-2] if len(reserves_df) > 1 else None
        r_bn = float(r_last["total_usd_mn"]) / 1000.0
        r_mom = (float(r_last["total_usd_mn"]) - float(r_prev["total_usd_mn"])) / 1000.0 if r_prev is not None else None
        r_dt = pd.to_datetime(r_last["report_date"]).strftime("%Y-%m")
        chips.append(
            html.Div(
                [
                    html.Span(f"FX RESERVES ({r_dt})", style={"fontSize": "10px", "color": _C_MUTED, "fontWeight": "600"}),
                    html.Span(f"${r_bn:,.1f}B", className="ms-2", style={"fontSize": "12px", "color": _C_CYAN, "fontWeight": "700", "fontFamily": "JetBrains Mono, Consolas, monospace"}),
                    html.Span(
                        f" {r_mom:+.1f}B MoM",
                        style={"fontSize": "10.5px", "color": _C_GREEN if (r_mom or 0) >= 0 else _C_RED, "fontFamily": "JetBrains Mono, Consolas, monospace"},
                    ) if r_mom is not None else html.Span(),
                ],
                style={
                    "backgroundColor": "#151a26",
                    "border": "1px solid rgba(34,211,238,0.32)",
                    "borderRadius": "5px",
                    "padding": "4px 10px",
                    "whiteSpace": "nowrap",
                },
            )
        )

    tape = html.Div(chips, className="d-flex flex-wrap gap-2 mb-2")

    # 2. Institutional 6-card KPI row
    cm = calculate_fx_clearing_model(
        bpm6_piv,
        exporter_conv_pct=exporter_conv,
        nps_swap_share_pct=nps_swap,
        res_debt_hedge_pct=res_hedge,
        fgn_bond_hedge_pct=fgn_hedge,
        agg_mode=agg_mode if agg_mode in ("M", "3M", "12M") else "M",
    )

    def _kpi(title: str, big_val: str, color: str, sub1: str, sub2: str = "", badge_pair: Optional[tuple[str, str]] = None) -> dbc.Col:
        return dbc.Col(
            dbc.Card(
                dbc.CardBody(
                    [
                        html.Div(
                            [
                                html.Small(title, style={"fontSize": "10px", "color": _C_MUTED, "fontWeight": "700", "textTransform": "uppercase", "letterSpacing": "0.04em"}),
                                _badge(badge_pair[0], badge_pair[1]) if badge_pair else html.Span(),
                            ],
                            className="d-flex justify-content-between align-items-center mb-1",
                        ),
                        html.Div(
                            big_val,
                            style={
                                "fontSize": "20px",
                                "fontWeight": "800",
                                "color": color,
                                "fontFamily": "JetBrains Mono, Consolas, monospace",
                                "lineHeight": "1.15",
                            },
                        ),
                        html.Div(sub1, style={"fontSize": "10.8px", "color": "#b8c0d0", "marginTop": "3px"}),
                        html.Div(sub2, style={"fontSize": "10px", "color": _C_MUTED}) if sub2 else html.Span(),
                    ],
                    className="py-2 px-3",
                ),
                style={"backgroundColor": "#151a25", "border": f"1px solid {_C_BORDER}", "borderRadius": "7px", "height": "100%"},
            ),
            xs=12, sm=6, md=4, xl=2,
        )

    if cm.get("available"):
        win_tag = "12M" if cm["window_months"] == 12 else ("3M" if cm["window_months"] == 3 else "1M")
        ca_b = cm["ca_mn"] / 1000.0
        basic_b = cm["basic_balance_mn"] / 1000.0
        broad_b = cm["broad_basic_balance_mn"] / 1000.0
        res_pi_b = -cm["pi_asset_raw_mn"] / 1000.0  # negative = USD outflow
        fgn_pi_b = cm["pi_liab_raw_mn"] / 1000.0    # positive = USD inflow
        spot_b = cm["net_spot_fx_mn"] / 1000.0
        conv_b = ca_b * (exporter_conv / 100.0)

        cards = [
            _kpi(
                "Current Account",
                fmt_usd_b(ca_b, signed=True),
                _C_GREEN if ca_b >= 0 else _C_RED,
                f"{int(round(exporter_conv))}% conv: {fmt_usd_b(conv_b, signed=True)}",
                f"12M sum: {fmt_usd_b(cm['ca_12m_bn'], signed=True)} · {cm['latest_date'][:7]}",
                (win_tag, "final"),
            ),
            _kpi(
                "Basic Balance",
                fmt_usd_b(basic_b, signed=True),
                _C_GREEN if basic_b >= 0 else _C_RED,
                f"CA + Net FDI ({fmt_usd_b(cm['fdi_fx_mn']/1000.0, signed=True)})",
                f"12M sum: {fmt_usd_b(cm['basic_12m_bn'], signed=True)}",
                ("BPM6", "final"),
            ),
            _kpi(
                "Broad Basic Bal.",
                fmt_usd_b(broad_b, signed=True),
                _C_CYAN if broad_b >= 0 else _C_RED,
                f"Basic + Net PI ({fmt_usd_b(cm['pi_fx_mn']/1000.0, signed=True)})",
                f"12M sum: {fmt_usd_b(cm['broad_12m_bn'], signed=True)}",
                ("BPM6", "final"),
            ),
            _kpi(
                "Resident PI Outflow",
                fmt_usd_b(res_pi_b, signed=True),
                _C_ORANGE if res_pi_b < 0 else _C_GREEN,
                f"NPS {fmt_usd_b(cm['nps_raw_mn']/1000.0)} · HH {fmt_usd_b(cm['hh_raw_mn']/1000.0)}",
                f"OFC/Banks: {fmt_usd_b(cm['other_inst_raw_mn']/1000.0)}",
                ("Assets", "secondary"),
            ),
            _kpi(
                "Foreign PI Inflow",
                fmt_usd_b(fgn_pi_b, signed=True),
                _C_GREEN if fgn_pi_b >= 0 else _C_RED,
                f"Eq: {fmt_usd_b(cm['pi_l_eq_mn']/1000.0, signed=True)}",
                f"Debt/KTB: {fmt_usd_b(cm['pi_l_debt_mn']/1000.0, signed=True)}",
                ("Liab", "secondary"),
            ),
            _kpi(
                "Spot FX Clearing",
                fmt_usd_b(spot_b, signed=True),
                _C_BLUE if spot_b >= 0 else _C_RED,
                cm["bias"],
                (
                    f"3-pillar: {fmt_usd_b(legacy_pressure['net_bop_marginal_flow_bn'], signed=True)} · Resid {cm['bpm6_residual_mn']:.1f}"
                    if legacy_pressure is not None
                    else f"PIT sliced · Resid {cm['bpm6_residual_mn']:.1f}"
                ),
                ("Model", "model"),
            ),
        ]
    elif legacy_pressure is not None:
        cards = [
            _kpi("Exporter USD Supply", fmt_usd_b(legacy_pressure["exporter_usd_supply_monthly_bn"], signed=True), _C_GREEN,
                 f"50% of {fmt_usd_b(legacy_pressure['latest_ca_monthly_bn'])} CA", legacy_pressure["latest_ca_period"]),
            _kpi("NPS Outflows", fmt_usd_b(-legacy_pressure["nps_demand_monthly_bn"], signed=True), _C_ORANGE,
                 f"Eq: {fmt_usd_b(legacy_pressure['nps_equity_bn'])} · Debt: {fmt_usd_b(legacy_pressure['nps_debt_bn'])}"),
            _kpi("Household Outflows", fmt_usd_b(-legacy_pressure["household_demand_monthly_bn"], signed=True), _C_BLUE,
                 f"Eq: {fmt_usd_b(legacy_pressure['household_equity_bn'])} · Debt: {fmt_usd_b(legacy_pressure['household_debt_bn'])}"),
            _kpi("Net BoP Marginal", fmt_usd_b(legacy_pressure["net_bop_marginal_flow_bn"], signed=True), _C_CYAN,
                 legacy_pressure["krw_pressure_bias"]),
        ]
    else:
        cards = [
            _kpi("BoP Snapshot", "N/A", _C_MUTED, "No closed BPM6 release on or before cutoff", "", ("PIT", "secondary")),
        ]

    return html.Div([tape, dbc.Row(cards, className="g-2")])


# ---------------------------------------------------------------------------
# Tab 1: BoP Overview & Closed IMF BPM6 Identity
# ---------------------------------------------------------------------------

def _build_overview_pit_card(
    pit_datasets: Optional[Dict[str, Optional[pd.DataFrame]]],
    as_of: Optional[Any],
    usdkrw_spot: Optional[float],
    horizon: str,
) -> Optional[dbc.Card]:
    if pit_datasets is None:
        return None
    cutoff_tag = pd.Timestamp(as_of).strftime("%Y-%m-%d") if as_of is not None else "LATEST"
    panel = build_pit_trend_panel(
        pit_datasets,
        as_of=as_of,
        usdkrw_spot=usdkrw_spot,
        horizon=horizon,
        table_builder=_styled_table,
    )
    return _card_panel([
        _section_header(
            "Point-in-Time Data Availability & Flow Trend Matrix",
            "Strict as-of release vintage audit bridging closed IMF BPM6 actuals to post-BoP customs flash & daily T+1 flows (zero forward-fills).",
            [(f"AS-OF: {cutoff_tag}", "model"), ("11 Pillars", "final")],
        ),
        panel,
    ])


def _build_etf_dividend_alert_banner(
    etf_div_df: Optional[pd.DataFrame],
    ref_date: Optional[Any] = None,
) -> Optional[html.Div]:
    """High-visibility desk callout when an active or upcoming offshore Korea ETF dividend wave is settling."""
    if etf_div_df is None or etf_div_df.empty:
        return None
    s = summarize_korea_etf_dividends(etf_div_df, ref_date=ref_date)
    if not s.get("available"):
        return None
    active_mn = float(s.get("active_outflow_usd_mn", 0.0))
    upcoming_mn = float(s.get("upcoming_30d_outflow_usd_mn", 0.0))
    if active_mn <= 0.0 and upcoming_mn <= 0.0:
        return None

    is_active = active_mn > 0.0
    amt_mn = active_mn if is_active else upcoming_mn
    tag_txt = "ACTIVE ETF DIV OUTFLOW" if is_active else "UPCOMING ETF DIV OUTFLOW"
    tag_clr = "warn" if is_active else "flash"
    border_clr = "rgba(250,82,82,0.48)" if is_active else "rgba(255,212,59,0.42)"
    bg_clr = "rgba(250,82,82,0.09)" if is_active else "rgba(255,212,59,0.08)"

    direct_b = float(s.get("active_direct_usd_mn", 0.0)) / 1000.0
    em_b = float(s.get("active_em_slice_usd_mn", 0.0)) / 1000.0
    inc_b = float(s.get("active_income_usd_mn", 0.0)) / 1000.0
    cg_b = float(s.get("active_capgain_usd_mn", 0.0)) / 1000.0
    dec_curr = float(s.get("dec_current_yr_usd_mn", 0.0))
    dec_prev = float(s.get("dec_prev_yr_usd_mn", 0.0))
    yoy_txt = (
        f"  |  Full Dec: −${dec_curr / 1000.0:,.2f}B ({dec_curr / dec_prev:.1f}× prior Dec)"
        if (dec_curr > 0 and dec_prev > 0)
        else ""
    )
    win_lbl = s.get("active_window_label", "")
    top_fund = s.get("top_active_fund", "EWY")
    top_b = float(s.get("top_active_fund_usd_mn", 0.0)) / 1000.0

    detail = (
        f"−${amt_mn / 1000.0:,.2f}B settling {win_lbl}  |  "
        f"Top: {top_fund} (−${top_b:,.2f}B)  |  "
        f"Direct Korea −${direct_b:,.2f}B + EM/Asia Slice −${em_b:,.2f}B  |  "
        f"Income −${inc_b:,.2f}B + Cap Gain −${cg_b:,.2f}B{yoy_txt}"
    ) if is_active else (
        f"−${amt_mn / 1000.0:,.2f}B declared upcoming ({win_lbl})  |  Top: {top_fund} (−${top_b:,.2f}B)"
    )

    return html.Div(
        [
            _badge(tag_txt, tag_clr),
            html.Span(
                detail,
                style={"fontSize": "12px", "color": _C_TEXT, "fontFamily": "JetBrains Mono, Consolas, monospace"},
            ),
        ],
        id="kr-etf-dividend-alert-banner",
        className="p-2 px-3 mb-3",
        style={"backgroundColor": bg_clr, "border": f"1px solid {border_clr}", "borderRadius": "6px"},
    )


def build_etf_dividend_outflow_panel(
    etf_div_df: Optional[pd.DataFrame],
    horizon: str = "3Y",
    ref_date: Optional[Any] = None,
) -> dbc.Card:
    """Institutional Offshore Korea ETF Dividend & Cap-Gain Distribution Outflow Tracker panel."""
    if etf_div_df is None or etf_div_df.empty:
        return _card_panel([
            _section_header(
                "Offshore Korea ETF Dividend & Distribution Outflow Tracker",
                "Tracks EWY, FLKR, KORU, IKOR + Korea-weighted IEMG/EEM/EMXC/AAXJ/EEMA cash dividends & RIC capital-gain distributions.",
                [("Bloomberg DVD_HIST_ALL", "secondary")],
            ),
            dbc.Alert(
                "Offshore ETF dividend distribution cache is not yet populated. Click 'Sync Live Data' while Bloomberg Terminal is online to ingest live Ex-Date / Payable-Date schedules (Zero-Mock).",
                color="warning",
                className="py-2 mb-0 small",
            ),
        ])

    s = summarize_korea_etf_dividends(etf_div_df, ref_date=ref_date)
    if not s.get("available"):
        return _card_panel([
            _section_header("Offshore Korea ETF Dividend & Distribution Outflow Tracker", "", [("Unavailable", "secondary")]),
            dbc.Alert("No offshore ETF distributions available as of the selected cutoff.", color="info", className="py-2 mb-0 small"),
        ])

    active_mn = float(s["active_outflow_usd_mn"])
    upcoming_mn = float(s["upcoming_30d_outflow_usd_mn"])
    recent_mn = float(s["recent_30d_outflow_usd_mn"])
    ytd_mn = float(s["ytd_outflow_usd_mn"])
    dec_curr = float(s["dec_current_yr_usd_mn"])
    dec_prev = float(s["dec_prev_yr_usd_mn"])
    yoy_mult = (dec_curr / dec_prev) if dec_prev > 0 else float("nan")

    focus_mn = active_mn if active_mn > 0 else (upcoming_mn if upcoming_mn > 0 else recent_mn)
    focus_lbl = (
        "Active Settlement Outflow"
        if active_mn > 0
        else ("Upcoming ≤30D Outflow" if upcoming_mn > 0 else "Recent ≤30D Settled Outflow")
    )
    focus_badge = ("ACTIVE" if active_mn > 0 else ("UPCOMING" if upcoming_mn > 0 else "SETTLED"), "warn" if active_mn > 0 else ("flash" if upcoming_mn > 0 else "secondary"))

    def _kcard(lbl: str, val: str, sub: str, clr: str, b_txt: str, b_clr: str) -> dbc.Col:
        return dbc.Col(
            dbc.Card(
                dbc.CardBody([
                    html.Div([
                        html.Small(lbl, style={"fontSize": "10px", "color": _C_MUTED, "fontWeight": "700", "textTransform": "uppercase"}),
                        _badge(b_txt, b_clr),
                    ], className="d-flex justify-content-between align-items-center mb-1"),
                    html.Div(val, style={"fontSize": "18px", "fontWeight": "800", "color": clr, "fontFamily": "JetBrains Mono, Consolas, monospace"}),
                    html.Small(sub, style={"fontSize": "10.5px", "color": "#b8c0d0"}),
                ], className="py-2 px-3"),
                style={"backgroundColor": "#151a25", "border": f"1px solid {_C_BORDER}", "borderRadius": "7px"},
            ),
            xs=12, sm=6, lg=3,
        )

    focus_direct_mn = float(s.get("focus_direct_usd_mn", s["active_direct_usd_mn"]))
    focus_em_mn = float(s.get("focus_em_slice_usd_mn", s["active_em_slice_usd_mn"]))
    focus_inc_mn = float(s.get("focus_income_usd_mn", s["active_income_usd_mn"]))
    focus_cg_mn = float(s.get("focus_capgain_usd_mn", s["active_capgain_usd_mn"]))

    kpi_row = dbc.Row([
        _kcard(
            focus_lbl,
            f"-${focus_mn / 1000.0:,.2f}B" if focus_mn > 0 else "$0.00B",
            f"{s['active_window_label']} · {s['n_active_events']} active / {s['n_upcoming_events']} upcoming",
            _C_RED if focus_mn > 0 else _C_MUTED,
            focus_badge[0],
            focus_badge[1],
        ),
        _kcard(
            "Direct Korea vs EM Slice",
            f"-${focus_direct_mn/1000.0:,.2f}B / -${focus_em_mn/1000.0:,.2f}B",
            f"Top fund: {s['top_active_fund']} (-${float(s['top_active_fund_usd_mn'])/1000.0:,.2f}B)",
            _C_ORANGE,
            "9 ETFs",
            "live",
        ),
        _kcard(
            "Income vs Cap Gain Split",
            f"-${focus_inc_mn/1000.0:,.2f}B / -${focus_cg_mn/1000.0:,.2f}B",
            "RIC short/long-term capital gains drive 2026 surge",
            _C_GOLD,
            "DIST MIX",
            "flash",
        ),
        _kcard(
            "YTD / Dec Wave YoY",
            f"-${ytd_mn / 1000.0:,.2f}B YTD",
            (f"Dec: -${dec_curr/1000.0:,.2f}B vs -${dec_prev/1000.0:,.2f}B ({yoy_mult:.1f}× YoY)" if np.isfinite(yoy_mult) else f"Dec: -${dec_curr/1000.0:,.2f}B"),
            _C_PINK,
            "DEC WAVE",
            "model",
        ),
    ], className="g-2 mb-3")

    # Chart 1: Monthly Stacked Offshore ETF Dividend & Cap-Gain Outflows (FX Sign: negative = USD outflow)
    fig_m = go.Figure()
    m_df = s["monthly_df"]
    if isinstance(m_df, pd.DataFrame) and not m_df.empty:
        m_vis = _filter_horizon(m_df, horizon if horizon != "YTD" else "3Y", "report_date")
        fig_m.add_trace(go.Bar(
            x=m_vis["report_date"], y=-m_vis["direct_income_mn"],
            name="Direct Korea ETFs — Income", marker_color=_C_ORANGE,
        ))
        fig_m.add_trace(go.Bar(
            x=m_vis["report_date"], y=-m_vis["direct_capgain_mn"],
            name="Direct Korea ETFs — Cap Gain", marker_color=_C_RED,
        ))
        fig_m.add_trace(go.Bar(
            x=m_vis["report_date"], y=-m_vis["em_slice_mn"],
            name="EM/Asia ETFs — Korea Slice", marker_color=_C_PURPLE,
        ))
    fig_m.update_layout(barmode="relative")
    _dark_layout(
        fig_m,
        "Monthly Offshore Korea ETF Distribution FX Outflows (Mio USD · − = KRW Outflow)",
        yaxis_title="FX Outflow (Mio USD)",
        height=340,
        legend_h=True,
    )

    # Chart 2: Annual FY2021-FY2026 Comparison (Income vs Cap Gain)
    fig_y = go.Figure()
    a_df = s["annual_df"]
    if isinstance(a_df, pd.DataFrame) and not a_df.empty:
        yrs = [f"FY{int(y)}" for y in a_df["year"]]
        fig_y.add_trace(go.Bar(
            x=yrs, y=-a_df["income_mn"] / 1000.0,
            name="Regular Income Dividends", marker_color=_C_ORANGE,
            text=[f"-${v/1000.0:.2f}B" if v > 50 else "" for v in a_df["income_mn"]],
            textposition="inside",
        ))
        fig_y.add_trace(go.Bar(
            x=yrs, y=-a_df["capgain_mn"] / 1000.0,
            name="RIC Capital-Gain Distributions", marker_color=_C_RED,
            text=[f"-${v/1000.0:.2f}B" if v > 50 else "" for v in a_df["capgain_mn"]],
            textposition="inside",
        ))
    fig_y.update_layout(barmode="relative")
    _dark_layout(
        fig_y,
        "Annual Offshore Korea ETF Distribution Outflow Wave (Bn USD)",
        yaxis_title="Bn USD (− = Outflow)",
        height=340,
        legend_h=True,
    )

    # Settlement Calendar & Fund Ledger Table (Active Settlement -> Upcoming -> Settled <=30d -> Historical)
    led = s["ledger_df"]
    tbl_rows: List[Dict[str, Any]] = []
    if isinstance(led, pd.DataFrame) and not led.empty:
        for _, r in led.head(24).iterrows():
            ex_s = pd.Timestamp(r["ex_date"]).strftime("%Y-%m-%d") if pd.notna(r["ex_date"]) else "--"
            pay_s = pd.Timestamp(r["pay_date"]).strftime("%Y-%m-%d") if pd.notna(r["pay_date"]) else "--"
            tbl_rows.append({
                "Status": str(r["window_status"]),
                "ETF": str(r["short_ticker"]),
                "Bucket": str(r["bucket"]),
                "KR Wt": f"{float(r['korea_weight']) * 100.0:.1f}%",
                "Ex-Date": ex_s,
                "Pay-Date": pay_s,
                "Dist Type": str(r["dist_type"]),
                "Div/Sh ($)": f"${float(r['dividend_per_share_usd']):.4f}",
                "Shares (M)": f"{float(r['shares_out_mn']):,.1f}",
                "Gross Fund ($M)": f"${float(r['gross_fund_outflow_usd_mn']):,.1f}M",
                "Korea FX Outflow ($M)": f"-${float(r['korea_outflow_usd_mn']):,.1f}M",
            })

    led_tbl = _styled_table(
        tbl_rows,
        [{"name": k, "id": k} for k in tbl_rows[0].keys()] if tbl_rows else [],
        left_cols=["Status", "ETF", "Bucket", "Ex-Date", "Pay-Date", "Dist Type"],
        cond_styles=[
            {"if": {"filter_query": '{Status} = "Active Settlement"', "column_id": "Status"}, "color": _C_RED, "fontWeight": "800"},
            {"if": {"filter_query": '{Status} = "Upcoming (Declared)"', "column_id": "Status"}, "color": _C_GOLD, "fontWeight": "800"},
            {"if": {"column_id": "Korea FX Outflow ($M)"}, "color": _C_RED, "fontWeight": "700"},
        ],
        max_height="360px",
        col_widths={
            "Status": "124px",
            "ETF": "56px",
            "Bucket": "94px",
            "KR Wt": "58px",
            "Ex-Date": "84px",
            "Pay-Date": "84px",
            "Dist Type": "120px",
            "Div/Sh ($)": "76px",
            "Shares (M)": "76px",
            "Gross Fund ($M)": "100px",
            "Korea FX Outflow ($M)": "118px",
        },
    ) if tbl_rows else html.Div()

    return _card_panel([
        html.Div(
            id="kr-etf-dividend-outflow-panel",
            children=[
                _section_header(
                    "Offshore Korea ETF Dividend & Capital-Gain Distribution Outflow Tracker",
                    "Captures concentrated mid-Dec & Jun KRW→USD repatriation waves from offshore Korea ETFs (EWY, FLKR, KORU, IKOR) and MSCI Korea slices of IEMG/EEM/EMXC/AAXJ/EEMA.",
                    [("Bloomberg DVD_HIST_ALL", "live"), ("EQY_SH_OUT PIT", "final"), (f"Ref: {s['ref_date']}", "model")],
                ),
                kpi_row,
                dbc.Row([
                    dbc.Col(dcc.Graph(figure=fig_m, config={"displayModeBar": False}), lg=7),
                    dbc.Col(dcc.Graph(figure=fig_y, config={"displayModeBar": False}), lg=5),
                ], className="g-3 mb-2"),
                html.Small(
                    "ETF Distribution Settlement Schedule (Active & Upcoming First · Historical Shares at Ex-Date)",
                    className="text-muted fw-bold d-block mb-1",
                ),
                led_tbl,
            ],
        )
    ])


def build_overview_tab(
    bpm6_piv: pd.DataFrame,
    usdkrw_m: pd.DataFrame,
    horizon: str,
    agg_mode: str,
    sign_mode: str,
    exporter_conv: float,
    nps_swap: float,
    res_hedge: float,
    fgn_hedge: float,
    pit_datasets: Optional[Dict[str, Optional[pd.DataFrame]]] = None,
    as_of: Optional[Any] = None,
    usdkrw_spot: Optional[float] = None,
    etf_div_df: Optional[pd.DataFrame] = None,
) -> html.Div:
    pit_card = _build_overview_pit_card(pit_datasets, as_of, usdkrw_spot, horizon)
    etf_banner = _build_etf_dividend_alert_banner(etf_div_df, ref_date=as_of)
    if bpm6_piv.empty:
        alert = dbc.Alert("Full BPM6 301Y013 dataset not available for the selected cutoff.", color="warning")
        parts = [p for p in (etf_banner, pit_card, alert) if p is not None]
        return html.Div(parts) if len(parts) > 1 else alert

    enr = enrich_bpm6_aggregates(bpm6_piv)
    cm = calculate_fx_clearing_model(
        bpm6_piv,
        exporter_conv_pct=exporter_conv,
        nps_swap_share_pct=nps_swap,
        res_debt_hedge_pct=res_hedge,
        fgn_bond_hedge_pct=fgn_hedge,
        agg_mode=agg_mode if agg_mode in ("M", "3M", "12M") else "M",
    )

    # 1. Closed IMF BPM6 Waterfall (FX-clearing sign -> closes EXACTLY to Δ Reserve Assets!)
    win_n = cm["window_months"]
    w_row = enr.iloc[-win_n:].sum() if (win_n > 1 and len(enr) >= win_n) else enr.iloc[-1]
    wf_labels = [
        "Goods (FOB)", "Services", "Prim+Sec Inc", "Capital Acct",
        "Net FDI", "Resident PI", "Foreign PI", "Derivatives",
        "Other Inv", "E&O", "Δ Reserves",
    ]
    wf_vals_bn = [
        float(w_row.get("goods", 0.0)) / 1000.0,
        float(w_row.get("services", 0.0)) / 1000.0,
        (float(w_row.get("primary_inc", 0.0)) + float(w_row.get("secondary_inc", 0.0))) / 1000.0,
        float(w_row.get("ka", 0.0)) / 1000.0,
        -float(w_row.get("fdi_net", 0.0)) / 1000.0,
        -float(w_row.get("pi_asset", 0.0)) / 1000.0,
        float(w_row.get("pi_liab", 0.0)) / 1000.0,
        -float(w_row.get("deriv_net", 0.0)) / 1000.0,
        -float(w_row.get("oi_net", 0.0)) / 1000.0,
        float(w_row.get("eo", 0.0)) / 1000.0,
        float(w_row.get("reserves_bop", 0.0)) / 1000.0,
    ]
    fig_wf = go.Figure(
        go.Waterfall(
            orientation="v",
            measure=["relative"] * 10 + ["total"],
            x=wf_labels,
            y=wf_vals_bn,
            text=[f"{v:+.1f}B" for v in wf_vals_bn],
            textposition="outside",
            textfont=dict(size=9.5),
            connector={"line": {"color": "rgba(255,255,255,0.18)", "width": 1}},
            increasing={"marker": {"color": _C_GREEN}},
            decreasing={"marker": {"color": _C_RED}},
            totals={"marker": {"color": _C_CYAN}},
            hovertemplate="<b>%{x}</b><br>%{y:+,.2f} Bn USD<extra></extra>",
        )
    )
    _dark_layout(
        fig_wf,
        f"Closed BPM6 FX-Clearing Waterfall — {cm['period_label']} (Bn USD, + = USD Supply)",
        yaxis_title="USD Billions",
        height=405,
        legend_h=False,
        top_margin=54,
        hovermode="closest",
    )
    fig_wf.update_xaxes(tickangle=-25)

    # 2. 12M Rolling BoP Decomposition vs USDKRW (Inverted RHS)
    roll12 = enr[["ca", "fdi_fx", "pi_fx", "deriv_fx", "oi_fx", "broad_basic_balance"]].rolling(12, min_periods=12).sum().dropna() / 1000.0
    roll12["other_deriv"] = roll12["deriv_fx"] + roll12["oi_fx"]
    roll_vis = _filter_horizon(roll12, horizon if horizon != "YTD" else "2Y")

    fig_fx = make_subplots(specs=[[{"secondary_y": True}]])
    if not roll_vis.empty:
        fig_fx.add_trace(go.Bar(x=roll_vis.index, y=roll_vis["ca"], name="Current Acct", marker_color=_C_GREEN, opacity=0.85), secondary_y=False)
        fig_fx.add_trace(go.Bar(x=roll_vis.index, y=roll_vis["fdi_fx"], name="Net FDI", marker_color=_C_ORANGE, opacity=0.85), secondary_y=False)
        fig_fx.add_trace(go.Bar(x=roll_vis.index, y=roll_vis["pi_fx"], name="Net Portfolio", marker_color=_C_BLUE, opacity=0.85), secondary_y=False)
        fig_fx.add_trace(go.Bar(x=roll_vis.index, y=roll_vis["other_deriv"], name="Other+Deriv", marker_color=_C_PURPLE, opacity=0.72), secondary_y=False)
        fig_fx.add_trace(
            go.Scatter(
                x=roll_vis.index,
                y=roll_vis["broad_basic_balance"],
                name="Broad Basic Bal",
                mode="lines",
                line=dict(color=_C_GOLD, width=2.2, dash="dot"),
            ),
            secondary_y=False,
        )
        if usdkrw_m is not None and not usdkrw_m.empty:
            fx_sub = usdkrw_m[(usdkrw_m["report_date"] >= roll_vis.index.min()) & (usdkrw_m["report_date"] <= roll_vis.index.max())]
            if not fx_sub.empty:
                fig_fx.add_trace(
                    go.Scatter(
                        x=fx_sub["report_date"],
                        y=fx_sub["usdkrw"],
                        name="USDKRW (RHS inv)",
                        mode="lines+markers",
                        marker=dict(size=4),
                        line=dict(color="#ffffff", width=2.2),
                    ),
                    secondary_y=True,
                )
    fig_fx.update_layout(barmode="relative")
    _dark_layout(
        fig_fx,
        "12M Rolling BoP Flows (Bn USD) vs. USD/KRW Close (RHS Inverted)",
        yaxis_title="12M Rolling Sum (Bn USD)",
        height=405,
        legend_h=True,
        right_margin=56,
        top_margin=84,
    )
    fig_fx.update_yaxes(title_text="USD/KRW (Inv.)", autorange="reversed", showgrid=False, secondary_y=True)

    # 3. Interactive Spot-Clearing Pass-Through Decomposition Table (Zero Clipping!)
    spot_rows = []
    tot_raw = 0.0
    tot_spot = 0.0
    for c in cm["components"]:
        tot_raw += c["raw_fx_mn"]
        tot_spot += c["spot_fx_mn"]
        spot_rows.append({
            "Pillar": c["pillar"],
            "Raw Flow (Mio USD)": fmt_mn(c["raw_fx_mn"], signed=True),
            "Spot Pass-Through": f"{int(round(c['pass_through_pct']))}%",
            "Est. Spot FX (Mio USD)": fmt_mn(c["spot_fx_mn"], signed=True),
            "Est. Spot (Bn USD)": fmt_usd_b(c["spot_fx_mn"] / 1000.0, signed=True),
            "FX Clearing Channel / Mechanics": c["channel"],
        })
    spot_rows.append({
        "Pillar": "TOTAL SPOT-CLEARING BALANCE",
        "Raw Flow (Mio USD)": fmt_mn(tot_raw, signed=True),
        "Spot Pass-Through": "--",
        "Est. Spot FX (Mio USD)": fmt_mn(tot_spot, signed=True),
        "Est. Spot (Bn USD)": fmt_usd_b(tot_spot / 1000.0, signed=True),
        "FX Clearing Channel / Mechanics": cm["bias"],
    })
    spot_tbl = _styled_table(
        spot_rows,
        [{"name": k, "id": k} for k in spot_rows[0].keys()],
        left_cols=["Pillar", "FX Clearing Channel / Mechanics"],
        wrap=True,
        col_widths={
            "Pillar": "255px",
            "Raw Flow (Mio USD)": "130px",
            "Spot Pass-Through": "110px",
            "Est. Spot FX (Mio USD)": "138px",
            "Est. Spot (Bn USD)": "115px",
            "FX Clearing Channel / Mechanics": "320px",
        },
        cond_styles=[
            {"if": {"filter_query": '{Pillar} = "TOTAL SPOT-CLEARING BALANCE"'}, "backgroundColor": "#1d2536", "fontWeight": "800", "color": _C_CYAN, "borderTop": f"2px solid {_C_BLUE}"},
            {"if": {"column_id": "Est. Spot (Bn USD)", "filter_query": '{Est. Spot (Bn USD)} contains "+"'}, "color": _C_GREEN, "fontWeight": "700"},
            {"if": {"column_id": "Est. Spot (Bn USD)", "filter_query": '{Est. Spot (Bn USD)} contains "-"'}, "color": _C_RED, "fontWeight": "700"},
        ],
    )

    # 4. Complete Closed IMF BPM6 Hierarchical Statement Table (Last 6M + YTD + 12M + 3Y Z)
    statement_keys = [
        ("000000", "ca", "I. Current Account", 1, 0, True),
        ("100000", "goods", "Goods (BoP FOB)", 1, 1, False),
        ("110000", "goods_exp", "Exports (FOB)", 1, 2, False),
        ("120000", "goods_imp", "Imports (FOB)", -1, 2, False),
        ("200000", "services", "Services", 1, 1, False),
        ("300000", "primary_inc", "Primary Income", 1, 1, False),
        ("400000", "secondary_inc", "Secondary Income", 1, 1, False),
        ("BOPC00000000", "ka", "II. Capital Account", 1, 0, True),
        ("BOPF00000000", "fa", "III. Financial Account (incl. Res.)", -1, 0, True),
        ("BOPF10000000", "fdi_net", "Direct Investment (Net)", -1, 1, False),
        ("BOPF11000000", "fdi_asset", "Outbound Direct Inv (Assets)", -1, 2, False),
        ("BOPF12000000", "fdi_liab", "Inbound Direct Inv (Liabilities)", 1, 2, False),
        ("BOPF20000000", "pi_net", "Portfolio Investment (Net)", -1, 1, False),
        ("BOPF21000000", "pi_asset", "Resident Portfolio (Assets)", -1, 2, False),
        ("BOPF21120000", "res_pi_gov", "Gen. Gov / NPS (Eq + Debt)", -1, 3, False),
        ("BOPF21141000", "res_pi_ofc", "Other Fin / Insurers (Eq + Debt)", -1, 3, False),
        ("BOPF21130000", "res_pi_bank", "Deposit Banks (Eq + Debt)", -1, 3, False),
        ("BOPF21142000", "res_pi_hh", "Nonfin Corps & HH (Eq + Debt)", -1, 3, False),
        ("BOPF22000000", "pi_liab", "Foreign Portfolio (Liabilities)", 1, 2, False),
        ("BOPF22100000", "pi_l_eq", "Foreign Equity Inflows", 1, 3, False),
        ("BOPF22200000", "pi_l_debt", "Foreign Debt Inflows (KTB/MSB/etc.)", 1, 3, False),
        ("BOPF33000000", "deriv_net", "Financial Derivatives (Net)", -1, 1, False),
        ("BOPF40000000", "oi_net", "Other Investment (Net)", -1, 1, False),
        ("BOPF41000000", "oi_asset", "Other Inv Assets (Deposits/Trade Cr)", -1, 2, False),
        ("BOPF42000000", "oi_liab", "Other Inv Liabilities", 1, 2, False),
        ("BOPF50000000", "reserves_bop", "Reserve Assets (BoP Txn Basis)", -1, 1, False),
        ("BOPO00000000", "eo", "IV. Net Errors & Omissions", 1, 0, True),
        ("DERIVED", "basic_balance", "MEMO: Basic Balance (CA + Net FDI)", 1, 0, True),
        ("DERIVED", "broad_basic_balance", "MEMO: Broad Basic Bal. (+ Net PI)", 1, 0, True),
        ("CHECK", "bpm6_residual", "CHECK: CA + KA − FA + E&O", 1, 0, True),
    ]
    last6_idx = enr.index[-6:]
    latest_yr = enr.index[-1].year
    ytd_mask = enr.index.year == latest_yr
    last12 = enr.iloc[-12:]
    last36 = enr.iloc[-36:]

    stmt_rows = []
    bold_idxs: List[int] = []
    memo_idxs: List[int] = []
    for code, key, lbl, fx_s, indent, is_bold in statement_keys:
        if key not in enr.columns:
            continue
        # Memo lines and residual check are already in canonical sign
        mult = 1 if code in ("DERIVED", "CHECK") else _sign_mult(fx_s, sign_mode)
        prefix = ("\u00A0" * (indent * 3) + ("└ " if indent >= 2 else "• " if indent == 1 else ""))
        disp = f"{prefix}{lbl}"
        row_i = len(stmt_rows)
        if is_bold:
            bold_idxs.append(row_i)
        if code in ("DERIVED", "CHECK"):
            memo_idxs.append(row_i)
        rec: Dict[str, Any] = {"Account (IMF BPM6)": disp, "ECOS Code": code}
        for dt_i in last6_idx:
            col_nm = dt_i.strftime("%Y-%m")
            val = float(enr.loc[dt_i, key]) * mult if pd.notna(enr.loc[dt_i, key]) else np.nan
            rec[col_nm] = fmt_mn(val, signed=True)
        ytd_v = float(enr.loc[ytd_mask, key].sum()) * mult
        r12_v = float(last12[key].sum()) * mult
        rec[f"FY{str(latest_yr)[2:]} YTD"] = fmt_mn(ytd_v, signed=True)
        rec["12M Sum"] = fmt_mn(r12_v, signed=True)
        if code == "CHECK":
            rec["3Y Z"] = "0.00"
        else:
            s36 = enr.loc[last36.index, key].dropna() * mult
            std = float(s36.std(ddof=0)) if len(s36) >= 12 else 0.0
            z = (float(enr[key].iloc[-1]) * mult - float(s36.mean())) / std if std > 1e-6 else np.nan
            rec["3Y Z"] = f"{z:+.2f}σ" if pd.notna(z) else "--"
        stmt_rows.append(rec)

    stmt_cols = [{"name": k, "id": k} for k in stmt_rows[0].keys()]
    stmt_cond = [
        {"if": {"column_id": "ECOS Code"}, "color": _C_MUTED, "fontSize": "10px", "textAlign": "center"},
    ]
    for bi in bold_idxs:
        stmt_cond.append({"if": {"row_index": bi}, "fontWeight": "800", "backgroundColor": "#1a2130"})
    for mi in memo_idxs:
        stmt_cond.append({"if": {"row_index": mi}, "color": _C_GOLD, "backgroundColor": "#1f2433", "fontWeight": "800"})

    stmt_col_widths: Dict[str, str] = {"Account (IMF BPM6)": "225px", "ECOS Code": "80px", "12M Sum": "82px", "3Y Z": "64px"}
    for c_spec in stmt_cols:
        cid = str(c_spec["id"])
        if cid not in stmt_col_widths:
            stmt_col_widths[cid] = "76px"

    stmt_tbl = _styled_table(
        stmt_rows,
        stmt_cols,
        left_cols=["Account (IMF BPM6)"],
        cond_styles=stmt_cond,
        font_size="11px",
        max_height="520px",
        fixed_header=True,
        col_widths=stmt_col_widths,
    )

    sign_desc = (
        "FX-Clearing Sign (+ = USD supply / KRW bullish; − = USD demand / KRW bearish)"
        if sign_mode == "fx"
        else "IMF BPM6 Raw Sign (FA Asset purchase = +; Net FA = Assets − Liabilities)"
    )

    sections: List[Any] = [p for p in (etf_banner, pit_card) if p is not None]
    sections.extend([
        dbc.Row([
            dbc.Col(
                _card_panel([
                    _section_header(
                        "Closed BPM6 Identity Waterfall",
                        f"Reconciles all Current, Capital & Financial accounts to Δ Reserve Assets (BoP Txn Basis).",
                        [("301Y013", "final"), (f"Residual: {cm['bpm6_residual_mn']:.1f}M", "final" if abs(cm["bpm6_residual_mn"]) < 0.5 else "warn")],
                    ),
                    dcc.Graph(figure=fig_wf, config={"displayModeBar": False}),
                ]),
                lg=7,
            ),
            dbc.Col(
                _card_panel([
                    _section_header(
                        "12M Structural Flows vs. USD/KRW",
                        "Why spot USD/KRW diverges from headline trade: compare CA against Broad Basic Balance & Other Inv.",
                        [("301Y013 + 731Y004", "final")],
                    ),
                    dcc.Graph(figure=fig_fx, config={"displayModeBar": False}),
                ]),
                lg=5,
            ),
        ], className="g-3"),

        _card_panel([
            _section_header(
                f"Spot-Clearing FX Pressure Model ({cm['period_label']})",
                f"Adjust conversion & hedge ratios in the Pass-Through drawer above. Empirical BoP retention check (Trade Credit + Corp/HH Overseas Deposits / Goods): {cm['implied_retention_pct']:.1f}% ({fmt_usd_b(cm['parked_usd_mn']/1000.0)} parked).",
                [("Interactive", "model"), (f"Conv {int(exporter_conv)}%", "secondary"), (f"NPS Swap {int(nps_swap)}%", "secondary")],
            ),
            spot_tbl,
        ]),

        _card_panel([
            _section_header(
                "Closed IMF BPM6 Monthly Statement (Unit: Mio USD)",
                f"Active convention: {sign_desc}. Max residual across all {len(enr)} months ({enr.index[0].strftime('%Y-%m')} → {enr.index[-1].strftime('%Y-%m')}): {enr['bpm6_residual'].abs().max():.2f}M.",
                [("BOK ECOS 301Y013", "final"), (f"{len(enr)}M Verified", "final"), (sign_mode.upper(), "live")],
            ),
            stmt_tbl,
        ]),
    ])
    return html.Div(sections)


# ---------------------------------------------------------------------------
# Tab 2: Current Account & Trade Nowcast
# ---------------------------------------------------------------------------

def build_current_account_tab(
    bpm6_piv: pd.DataFrame,
    ca_df: pd.DataFrame,
    customs_flash_df: pd.DataFrame,
    customs_hist_df: pd.DataFrame,
    tot_df: pd.DataFrame,
    horizon: str,
    agg_mode: str,
    etf_div_df: Optional[pd.DataFrame] = None,
    as_of: Optional[Any] = None,
) -> html.Div:
    # 1. CA Sub-Components Stacked Chart (highlighting April dividend seasonality!)
    fig_sub = go.Figure()
    if not bpm6_piv.empty:
        sub_cols = [c for c in ("goods", "services", "primary_inc", "secondary_inc", "ca") if c in bpm6_piv.columns]
        sub_agg = aggregate_bpm6_frame(bpm6_piv[sub_cols], agg_mode)
        sub_vis = _filter_horizon(sub_agg, horizon)
        for col, name, clr in [
            ("goods", "Goods (FOB)", _C_GREEN),
            ("services", "Services", _C_RED),
            ("primary_inc", "Primary Income", _C_BLUE),
            ("secondary_inc", "Secondary Income", _C_GRAY),
        ]:
            if col in sub_vis.columns:
                fig_sub.add_trace(go.Bar(x=sub_vis.index, y=sub_vis[col], name=name, marker_color=clr))
        if "ca" in sub_vis.columns:
            fig_sub.add_trace(
                go.Scatter(x=sub_vis.index, y=sub_vis["ca"], name="Headline CA", mode="lines+markers",
                           marker=dict(size=4), line=dict(color=_C_GOLD, width=2.2))
            )
        # Highlight April corporate dividend & December offshore ETF distribution windows if Monthly
        if agg_mode == "M":
            for dt_i in sub_vis.index:
                if dt_i.month == 4:
                    fig_sub.add_vrect(
                        x0=dt_i - pd.Timedelta(days=14),
                        x1=dt_i + pd.Timedelta(days=14),
                        fillcolor="rgba(255,212,59,0.08)",
                        line_width=0,
                        annotation_text="Apr Div",
                        annotation_position="top left",
                        annotation_font=dict(size=9, color=_C_GOLD),
                    )
                elif dt_i.month == 12:
                    fig_sub.add_vrect(
                        x0=dt_i - pd.Timedelta(days=14),
                        x1=dt_i + pd.Timedelta(days=14),
                        fillcolor="rgba(255,146,43,0.08)",
                        line_width=0,
                        annotation_text="Dec ETF",
                        annotation_position="top left",
                        annotation_font=dict(size=9, color=_C_ORANGE),
                    )
    fig_sub.update_layout(barmode="relative")
    _dark_layout(
        fig_sub,
        f"Current Account Sub-Components — {_agg_label(agg_mode)} ({_unit_label(agg_mode)})",
        yaxis_title=_unit_label(agg_mode),
        height=390,
        legend_h=True,
    )

    # 2. FY2025 vs FY2026 Current Account + KCS Customs Flash (M10/M11 Hatched Gold)
    df_25 = ca_df[ca_df["fiscal_year"] == 2025].copy() if not ca_df.empty else pd.DataFrame()
    df_26 = ca_df[ca_df["fiscal_year"] == 2026].copy() if not ca_df.empty else pd.DataFrame()
    known_m26 = set(int(p.split("/")[0]) for p in df_26["period"]) if not df_26.empty else set()

    flash_by_m26: Dict[int, Dict[str, Any]] = {}
    _ptype_rank = {"10D": 1, "20D": 2, "M": 3}
    if isinstance(customs_flash_df, pd.DataFrame) and not customs_flash_df.empty:
        cf = customs_flash_df.copy()
        cf["rd"] = pd.to_datetime(cf["report_date"], errors="coerce")
        cf = cf[cf["rd"].dt.year == 2026].sort_values("rd")
        for _, cr in cf.iterrows():
            mo = int(cr["rd"].month)
            if mo not in known_m26:
                ptype = str(cr.get("period_type", "Flash")).strip().upper()
                prev = flash_by_m26.get(mo)
                if prev is None or _ptype_rank.get(ptype, 0) >= _ptype_rank.get(prev["ptype"], 0):
                    flash_by_m26[mo] = {
                        "period": f"{cr.get('period', '')} (KCS {ptype})",
                        "ptype": ptype,
                        "trade_balance_usd_mn": float(cr.get("trade_balance_usd_mn", 0.0)),
                    }

    flash_summary_parts = [
        f"{pd.Timestamp(year=2026, month=m, day=1).strftime('%b')} {flash_by_m26[m]['ptype']}"
        for m in sorted(flash_by_m26.keys())
    ]
    flash_trace_name = f"FY2026 KCS Flash ({', '.join(flash_summary_parts)})" if flash_summary_parts else "FY2026 KCS Flash"
    flash_badge_txt = (
        "KCS " + "/".join(f"M{m}({flash_by_m26[m]['ptype']})" for m in sorted(flash_by_m26.keys()))
        if flash_by_m26
        else "KCS Flash"
    )
    flash_footnote = (
        "*" + ", ".join(f"M{m} ({flash_by_m26[m]['period']})" for m in sorted(flash_by_m26.keys())) + " reflect customs trade flash."
        if flash_by_m26
        else ""
    )

    fig_yoy = go.Figure()
    if not df_25.empty:
        fig_yoy.add_trace(go.Bar(x=[p.split("/")[0] + "M" for p in df_25["period"]], y=df_25["ca_balance_usd_mn"], name="FY2025 BOK CA", marker_color=_C_GRAY))
    if not df_26.empty:
        fig_yoy.add_trace(go.Bar(x=[p.split("/")[0] + "M" for p in df_26["period"]], y=df_26["ca_balance_usd_mn"], name="FY2026 BOK CA", marker_color=_C_GREEN))
    if flash_by_m26:
        ms = sorted(flash_by_m26.keys())
        fig_yoy.add_trace(
            go.Bar(
                x=[f"{m}M" for m in ms],
                y=[flash_by_m26[m]["trade_balance_usd_mn"] for m in ms],
                name=flash_trace_name,
                marker_color=_C_GOLD,
                marker_pattern_shape="/",
                customdata=[flash_by_m26[m]["period"] for m in ms],
                hovertemplate="<b>%{customdata}</b><br>Customs Balance: $%{y:,.1f}M<extra></extra>",
            )
        )
    fig_yoy.update_layout(barmode="group")
    _dark_layout(
        fig_yoy,
        "FY2025 vs. FY2026 Current Account + KCS Flash (Mio USD)",
        yaxis_title="Mio USD",
        height=390,
        legend_h=True,
    )

    # 3. Monthly Matrix (FY25 vs FY26, indexed strictly by calendar month 1..12 with matched-YTD YoY)
    def _by_month(df_y: pd.DataFrame) -> Dict[int, tuple[float, str]]:
        out: Dict[int, tuple[float, str]] = {}
        if df_y is None or df_y.empty:
            return out
        tmp = df_y.copy()
        if "report_date" in tmp.columns:
            tmp["_m"] = pd.to_datetime(tmp["report_date"], errors="coerce").dt.month
        else:
            tmp["_m"] = tmp["period"].astype(str).str.split("/").str[0].astype(int)
        for _, r in tmp.dropna(subset=["_m", "ca_balance_usd_mn"]).iterrows():
            out[int(r["_m"])] = (float(r["ca_balance_usd_mn"]), str(r.get("period", "")))
        return out

    m25_map = _by_month(df_25)
    m26_map = _by_month(df_26)
    tot_25_full = sum(v for v, _ in m25_map.values())
    tot_26 = sum(v for v, _ in m26_map.values())
    matched_m26 = sorted(m26_map.keys())
    tot_25_ytd = sum(m25_map[m][0] for m in matched_m26 if m in m25_map)
    n_m26 = len(matched_m26)
    ann_rr = (tot_26 / n_m26 * 12.0) if n_m26 > 0 else 0.0
    mat_rows = []
    for m_num in range(1, 13):
        v25, p25 = m25_map.get(m_num, (None, ""))
        v26, p26 = m26_map.get(m_num, (None, ""))
        status = "ACTUAL" if v26 is not None else "--"
        is_fl = False
        fl_ptype = ""
        if v26 is None and m_num in flash_by_m26:
            v26 = flash_by_m26[m_num]["trade_balance_usd_mn"]
            p26 = flash_by_m26[m_num]["period"]
            fl_ptype = flash_by_m26[m_num]["ptype"]
            status = f"{fl_ptype} FLASH*" if fl_ptype in ("10D", "20D") else "FLASH*"
            is_fl = True
        if is_fl and fl_ptype in ("10D", "20D"):
            yoy_txt = f"-- ({fl_ptype})"
        elif v25 is not None and v25 != 0 and v26 is not None:
            yoy_txt = f"{((v26 / v25) - 1.0) * 100:+.1f}%"
        else:
            yoy_txt = "--"
        mat_rows.append({
            "Month": f"M{m_num}",
            "FY25 Date": p25,
            "FY2025 (Mio USD)": f"{v25:,.1f}" if v25 is not None else "--",
            "FY26 Date": p26,
            "FY2026 (Mio USD)": (f"{v26:,.1f}*" if is_fl else f"{v26:,.1f}") if v26 is not None else "--",
            "YoY Growth": yoy_txt,
            "Status": status,
        })
    mat_rows.append({
        "Month": f"YTD ({n_m26}M)",
        "FY25 Date": f"Matched YTD ({n_m26}M)",
        "FY2025 (Mio USD)": f"{tot_25_ytd:,.1f}" if n_m26 > 0 else "--",
        "FY26 Date": f"BOK Actual ({n_m26}M)",
        "FY2026 (Mio USD)": f"{tot_26:,.1f}" if n_m26 > 0 else "--",
        "YoY Growth": f"{((tot_26 / tot_25_ytd) - 1.0) * 100:+.1f}%" if tot_25_ytd > 0 else "--",
        "Status": "ACTUAL",
    })
    if n_m26 < 12 and tot_25_full > 0:
        mat_rows.append({
            "Month": "FULL YR",
            "FY25 Date": "FY25 Full Year (12M)",
            "FY2025 (Mio USD)": f"{tot_25_full:,.1f}",
            "FY26 Date": f"Ann. Run-Rate ({n_m26}M→12M)",
            "FY2026 (Mio USD)": f"{ann_rr:,.1f}" if n_m26 > 0 else "--",
            "YoY Growth": f"{((ann_rr / tot_25_full) - 1.0) * 100:+.1f}%" if (n_m26 > 0 and tot_25_full > 0) else "--",
            "Status": "RUN-RATE",
        })
    mat_tbl = _styled_table(
        mat_rows,
        [{"name": k, "id": k} for k in mat_rows[0].keys()],
        left_cols=["Month", "FY25 Date", "FY26 Date"],
        cond_styles=[
            {"if": {"filter_query": '{Month} contains "YTD"'}, "fontWeight": "800", "backgroundColor": "#1d2536", "color": _C_GREEN},
            {"if": {"filter_query": '{Month} = "FULL YR"'}, "fontWeight": "700", "backgroundColor": "#19202f", "color": _C_CYAN},
            {"if": {"filter_query": '{Status} contains "FLASH*"', "column_id": "FY2026 (Mio USD)"}, "color": _C_GOLD, "fontWeight": "700"},
            {"if": {"filter_query": '{Status} contains "FLASH*"', "column_id": "Status"}, "color": _C_GOLD, "fontWeight": "700", "textAlign": "center"},
            {"if": {"filter_query": '{Status} = "ACTUAL"', "column_id": "Status"}, "color": _C_GREEN, "textAlign": "center"},
        ],
    )

    # 4. Customs-to-BoP Goods Basis Tracker (CIF/FOB + Merchanting gap; outer join keeps latest DAO monthly customs!)
    fig_basis = go.Figure()
    if not bpm6_piv.empty and "goods" in bpm6_piv.columns and not customs_hist_df.empty:
        b_df = pd.merge(
            bpm6_piv[["goods"]].reset_index(),
            customs_hist_df[["report_date", "trade_balance_usd_mn"]],
            on="report_date",
            how="outer",
        ).sort_values("report_date")
        b_df["basis_gap"] = b_df["goods"] - b_df["trade_balance_usd_mn"]
        b_vis = _filter_horizon(b_df, horizon, "report_date")
        fig_basis.add_trace(go.Bar(x=b_vis["report_date"], y=b_vis["basis_gap"], name="BoP − Customs Gap", marker_color=_C_PURPLE, opacity=0.65))
        fig_basis.add_trace(go.Scatter(x=b_vis["report_date"], y=b_vis["goods"], name="BoP Goods (FOB)", line=dict(color=_C_GREEN, width=2.2)))
        fig_basis.add_trace(go.Scatter(x=b_vis["report_date"], y=b_vis["trade_balance_usd_mn"], name="Customs (FOB−CIF)", line=dict(color=_C_GOLD, width=2.0, dash="dot")))
    _dark_layout(fig_basis, "Customs-to-BoP Goods Basis Gap (Mio USD)", yaxis_title="Mio USD", height=350, legend_h=True)

    # 5. Terms of Trade Indices (403Y005, 2020=100)
    fig_tot = go.Figure()
    tot_thru_lbl = "N/A"
    if tot_df is not None and not tot_df.empty:
        t_vis = _filter_horizon(tot_df, horizon, "report_date")
        tot_thru_lbl = pd.to_datetime(tot_df["report_date"]).max().strftime("%Y-%m")
        fig_tot.add_trace(go.Scatter(x=t_vis["report_date"], y=t_vis["net_barter_tot"], name="Net Barter TOT", mode="lines+markers", marker=dict(size=4), line=dict(color=_C_CYAN, width=2.3)))
        fig_tot.add_trace(go.Scatter(x=t_vis["report_date"], y=t_vis["income_tot"], name="Income TOT (Price×Vol)", mode="lines+markers", marker=dict(size=4), line=dict(color=_C_GREEN, width=2.3)))
        fig_tot.add_hline(y=100.0, line_dash="dot", line_color="rgba(255,255,255,0.28)")
    _dark_layout(fig_tot, "Terms of Trade Indices — BOK ECOS 403Y005 (2020 = 100)", yaxis_title="Index (2020=100)", height=350, legend_h=True)

    # 6. Services & Primary Income Sub-Component Table (Last 6M + 12M Sum)
    detail_rows = []
    if not bpm6_piv.empty:
        l6 = bpm6_piv.index[-6:]
        items = [
            ("svc_transport", "Services — Transport", "2B0000", 1),
            ("svc_travel", "Services — Travel", "2C0000", 1),
            ("svc_ict", "Services — Telecom / Computer / IT", "2G0000", 1),
            ("svc_ip", "Services — IP Usage Charges", "2H0000", 1),
            ("svc_other_biz", "Services — Other Business", "2J0000", 1),
            ("inc_di", "Primary Inc — Direct Inv. Income", "3BA000", 1),
            ("inc_pi", "Primary Inc — Portfolio Inv. Income", "3BC000", 1),
            ("inc_oi", "Primary Inc — Other Inv. Income", "3BD000", 1),
            ("inc_eq_cr", "Memo: Equity Dividends Credit (CR)", "3B1X00", 1),
            ("inc_eq_dr", "Memo: Equity Dividends Debit (DR)", "3B2X00", -1),
        ]
        for key, lbl, code, mult in items:
            if key not in bpm6_piv.columns:
                continue
            r: Dict[str, Any] = {"Sub-Component": lbl, "Code": code}
            for dt_i in l6:
                r[dt_i.strftime("%Y-%m")] = fmt_mn(float(bpm6_piv.loc[dt_i, key]) * mult)
            r["12M Sum"] = fmt_mn(float(bpm6_piv[key].iloc[-12:].sum()) * mult)
            detail_rows.append(r)

    detail_tbl = _styled_table(
        detail_rows,
        [{"name": k, "id": k} for k in detail_rows[0].keys()] if detail_rows else [],
        left_cols=["Sub-Component"],
        cond_styles=[{"if": {"column_id": "Code"}, "color": _C_MUTED, "textAlign": "center", "fontSize": "10px"}],
        col_widths={"Sub-Component": "265px", "Code": "72px"},
    ) if detail_rows else html.Div()

    # 7. Corporate (Apr BPM6 3B2X00) vs. Offshore ETF (Jun/Dec) Dividend Outflow Seasonality Comparison
    etf_div_comp_card: Any = html.Div()
    etf_sum = summarize_korea_etf_dividends(etf_div_df, ref_date=as_of) if (etf_div_df is not None and not etf_div_df.empty) else {"available": False}
    if etf_sum.get("available"):
        m_etf = etf_sum["monthly_df"]
        fig_div_cmp = go.Figure()
        if not bpm6_piv.empty and "inc_eq_dr" in bpm6_piv.columns:
            corp_vis = _filter_horizon(bpm6_piv[["inc_eq_dr"]], horizon if horizon != "YTD" else "3Y")
            fig_div_cmp.add_trace(go.Bar(
                x=corp_vis.index,
                y=-corp_vis["inc_eq_dr"].abs(),
                name="Corporate Equity Dividends Debit (BOK 3B2X00 · Apr Peak)",
                marker_color=_C_GOLD,
                opacity=0.72,
            ))
        if isinstance(m_etf, pd.DataFrame) and not m_etf.empty:
            etf_vis = _filter_horizon(m_etf, horizon if horizon != "YTD" else "3Y", "report_date")
            fig_div_cmp.add_trace(go.Bar(
                x=etf_vis["report_date"],
                y=-etf_vis["total_korea_outflow_mn"],
                name="Offshore ETF Div & Cap-Gain Outflows (Bloomberg · Jun/Dec Peak)",
                marker_color=_C_RED,
                opacity=0.88,
            ))
        fig_div_cmp.update_layout(barmode="group")
        _dark_layout(
            fig_div_cmp,
            "Two-Wave Dividend FX Outflow Seasonality: Onshore Corporate (Apr) vs. Offshore ETFs (Jun/Dec)",
            yaxis_title="FX Outflow (Mio USD)",
            height=340,
            legend_h=True,
        )
        etf_div_comp_card = _card_panel([
            html.Div(
                id="kr-corp-vs-etf-dividend-card",
                children=[
                    _section_header(
                        "Corporate vs. Offshore ETF Dividend Outflow Seasonality (Mio USD)",
                        "Shows how mid-December offshore ETF distributions (EWY + EM/Asia slices) create a second major KRW outflow wave outside the traditional April corporate dividend window.",
                        [("301Y013/3B2X00", "final"), ("Bloomberg ETFs", "live")],
                    ),
                    dcc.Graph(figure=fig_div_cmp, config={"displayModeBar": False}),
                ],
            )
        ])

    return html.Div([
        dbc.Row([
            dbc.Col(_card_panel([
                _section_header("BPM6 Current Account Decomposition", "Shaded April bands mark onshore corporate dividends; shaded December bands mark offshore ETF distribution waves.", [("301Y013", "final")]),
                dcc.Graph(figure=fig_sub, config={"displayModeBar": False}),
            ]), lg=6),
            dbc.Col(_card_panel([
                _section_header("FY2025 vs. FY2026 Current Account + Flash", "Hatched gold bars show DAO/MOTIR/KCS customs trade flash prior to BOK BoP release.", [("301Y013", "final"), (flash_badge_txt, "flash")]),
                dcc.Graph(figure=fig_yoy, config={"displayModeBar": False}),
            ]), lg=6),
        ], className="g-3"),

        etf_div_comp_card,

        _card_panel([
            _section_header("Current Account Monthly Comparison Matrix (Mio USD)", f"Annualized Run-Rate: USD {ann_rr:,.1f}M (from {n_m26}M FY2026 official BOK actuals). {flash_footnote}".strip(), [("301Y013/000000", "final")]),
            mat_tbl,
        ]),

        dbc.Row([
            dbc.Col(_card_panel([
                _section_header("Customs-to-BoP Goods Basis Tracker", "Positive gap reflects CIF freight/insurance deduction + overseas merchanting/processing goods.", [("301Y013 vs DAO/901Y118", "final")]),
                dcc.Graph(figure=fig_basis, config={"displayModeBar": False}),
            ]), lg=6),
            dbc.Col(_card_panel([
                _section_header("Terms of Trade Indices", f"Through {tot_thru_lbl}. Captures semiconductor export price tailwind relative to energy/import costs.", [("403Y005", "final")]),
                dcc.Graph(figure=fig_tot, config={"displayModeBar": False}),
            ]), lg=6),
        ], className="g-3"),

        _card_panel([
            _section_header("Services & Primary Income Granular Ledger (Mio USD)", "Last 6 official months + 12M rolling sum. Equity dividends DR shown negative (FX outflow).", [("301Y013", "final")]),
            detail_tbl,
        ]),
    ])


# ---------------------------------------------------------------------------
# Tab 3: Capital & Financial Account (Resident vs. Foreign Dealer Matrix)
# ---------------------------------------------------------------------------

def build_capital_financial_tab(
    bpm6_piv: pd.DataFrame,
    nps_df: pd.DataFrame,
    hh_df: pd.DataFrame,
    horizon: str,
    agg_mode: str,
    sign_mode: str,
) -> html.Div:
    if bpm6_piv.empty:
        return dbc.Alert("Full BPM6 301Y013 dataset unavailable.", color="warning")

    enr = enrich_bpm6_aggregates(bpm6_piv)
    l_dt = enr.index[-1]
    ka_val = float(enr["ka"].iloc[-1])
    ka_12 = float(enr["ka"].iloc[-12:].sum())
    ka_tr = float(enr.get("ka_transfers", pd.Series([0.0])).iloc[-1])
    ka_np = float(enr.get("ka_nonprod", pd.Series([0.0])).iloc[-1])

    ka_banner = html.Div(
        [
            _badge("Capital Account · BPM6", "final"),
            html.Span(
                f"Latest ({l_dt.strftime('%Y-%m')}): {fmt_mn(ka_val)}M  |  Capital Transfers: {fmt_mn(ka_tr)}M  |  Non-Produced Non-Fin Assets: {fmt_mn(ka_np)}M  |  12M Sum: {fmt_mn(ka_12)}M  (Separated from Financial Account per IMF BPM6)",
                style={"fontSize": "12px", "color": _C_TEXT, "fontFamily": "JetBrains Mono, Consolas, monospace"},
            ),
        ],
        className="p-2 px-3 mb-3",
        style={"backgroundColor": "#161c2a", "border": f"1px solid {_C_BORDER}", "borderRadius": "6px"},
    )

    mult_asset = _sign_mult(-1, sign_mode)  # FX mode: negative = USD outflow; BPM6 mode: positive = asset build
    mult_liab = _sign_mult(1, sign_mode)    # + = foreign buying Korea in both modes!
    asset_note = "− = USD Outflow (FX mode)" if sign_mode == "fx" else "+ = Asset Build (BPM6 Raw)"

    # 1. Resident Portfolio Outflows by Institutional Sector (Assets)
    sec_cols = ["res_pi_gov", "res_pi_ofc", "res_pi_bank", "res_pi_hh"]
    sec_agg = aggregate_bpm6_frame(enr[sec_cols] * mult_asset, agg_mode)
    sec_vis = _filter_horizon(sec_agg, horizon)
    fig_res = go.Figure()
    for col, nm, clr in [
        ("res_pi_gov", "NPS / Gen Gov", _C_BLUE),
        ("res_pi_ofc", "Other Fin / Insurers", _C_PURPLE),
        ("res_pi_bank", "Deposit Banks", _C_ORANGE),
        ("res_pi_hh", "Nonfin & Households", _C_GREEN),
    ]:
        fig_res.add_trace(go.Bar(x=sec_vis.index, y=sec_vis[col], name=nm, marker_color=clr))
    fig_res.update_layout(barmode="relative")
    _dark_layout(fig_res, f"Resident Portfolio Abroad by Sector ({asset_note})", yaxis_title=_unit_label(agg_mode), height=385, legend_h=True)

    # 2. Foreign Portfolio Inflows by Instrument (Liabilities)
    liab_df = pd.DataFrame(index=enr.index)
    liab_df["fgn_eq"] = enr.get("pi_l_eq", 0.0)
    liab_df["fgn_ktb"] = enr.get("pi_l_lt_gov", 0.0)
    liab_df["fgn_msb"] = enr.get("pi_l_lt_cb", 0.0)
    liab_df["fgn_corp_bk"] = enr.get("pi_l_lt_bank", 0.0) + enr.get("pi_l_lt_other", 0.0)
    liab_df["fgn_st"] = enr.get("pi_l_st", 0.0)
    liab_agg = aggregate_bpm6_frame(liab_df * mult_liab, agg_mode)
    liab_vis = _filter_horizon(liab_agg, horizon)
    fig_fgn = go.Figure()
    for col, nm, clr in [
        ("fgn_eq", "Korean Equities", _C_GREEN),
        ("fgn_ktb", "KTB (Gov LT)", _C_CYAN),
        ("fgn_msb", "MSB (BOK LT)", _C_GOLD),
        ("fgn_corp_bk", "Bank/Corp LT", _C_BLUE),
        ("fgn_st", "Short-Term Debt", _C_PINK),
    ]:
        fig_fgn.add_trace(go.Bar(x=liab_vis.index, y=liab_vis[col], name=nm, marker_color=clr))
    fig_fgn.update_layout(barmode="relative")
    _dark_layout(fig_fgn, "Foreign Portfolio Inflows in Korea (+ = Net Buy)", yaxis_title=_unit_label(agg_mode), height=385, legend_h=True)

    # 3. Direct Investment (FDI): Outbound vs Inbound & Net
    fdi_df = pd.DataFrame({
        "out": enr.get("fdi_asset", 0.0) * mult_asset,
        "inb": enr.get("fdi_liab", 0.0) * mult_liab,
        "net": enr.get("fdi_net", 0.0) * _sign_mult(-1, sign_mode),
    }, index=enr.index)
    fdi_vis = _filter_horizon(aggregate_bpm6_frame(fdi_df, agg_mode), horizon)
    fig_fdi = go.Figure()
    fig_fdi.add_trace(go.Bar(x=fdi_vis.index, y=fdi_vis["out"], name="Outbound FDI (Assets)", marker_color=_C_ORANGE))
    fig_fdi.add_trace(go.Bar(x=fdi_vis.index, y=fdi_vis["inb"], name="Inbound FDI (Liab)", marker_color=_C_GREEN))
    fig_fdi.add_trace(go.Scatter(x=fdi_vis.index, y=fdi_vis["net"], name="Net FDI", line=dict(color=_C_GOLD, width=2.2)))
    fig_fdi.update_layout(barmode="relative")
    _dark_layout(fig_fdi, f"Direct Investment — Outbound Capex vs. Inbound FDI ({_agg_label(agg_mode)})", yaxis_title=_unit_label(agg_mode), height=350, legend_h=True)

    # 4. Other Investment Assets (Exporter USD Retention Channel)
    oi_df = pd.DataFrame({
        "trade": enr.get("oi_a_trade", 0.0) * mult_asset,
        "dep": enr.get("oi_a_dep", 0.0) * mult_asset,
        "loans": enr.get("oi_a_loans", 0.0) * mult_asset,
    }, index=enr.index)
    oi_vis = _filter_horizon(aggregate_bpm6_frame(oi_df, agg_mode), horizon)
    fig_oi = go.Figure()
    fig_oi.add_trace(go.Bar(x=oi_vis.index, y=oi_vis["trade"], name="Trade Credit (A)", marker_color=_C_GOLD))
    fig_oi.add_trace(go.Bar(x=oi_vis.index, y=oi_vis["dep"], name="Currency & Deposits (A)", marker_color=_C_PURPLE))
    fig_oi.add_trace(go.Bar(x=oi_vis.index, y=oi_vis["loans"], name="Loans (A)", marker_color=_C_BLUE))
    fig_oi.update_layout(barmode="relative")
    _dark_layout(fig_oi, f"Other Investment Assets — Unconverted FX Channel ({asset_note})", yaxis_title=_unit_label(agg_mode), height=350, legend_h=True)

    # 5. Latest-FY NPS & Household Ledgers (Dynamic fiscal_year so historical PIT & future years stay accurate)
    def _latest_sector_fy(df_sec: pd.DataFrame) -> int:
        if df_sec is not None and not df_sec.empty and "fiscal_year" in df_sec.columns:
            yrs = pd.to_numeric(df_sec["fiscal_year"], errors="coerce").dropna()
            if not yrs.empty:
                return int(yrs.max())
        return int(l_dt.year)

    nps_fy = _latest_sector_fy(nps_df)
    hh_fy = _latest_sector_fy(hh_df)

    def _sector_ledger(df_sec: pd.DataFrame, target_fy: int, title: str, eq_clr: str, dt_clr: str, eq_col: str, dt_col: str) -> html.Div:
        d_fy = df_sec[df_sec["fiscal_year"] == target_fy].copy() if (df_sec is not None and not df_sec.empty) else pd.DataFrame()
        fig_s = go.Figure()
        rows_s = []
        if not d_fy.empty:
            fig_s.add_trace(go.Bar(x=d_fy["period"], y=d_fy["equity_usd_mn"], name=eq_col, marker_color=eq_clr))
            fig_s.add_trace(go.Bar(x=d_fy["period"], y=d_fy["debt_usd_mn"], name=dt_col, marker_color=dt_clr))
            for _, r in d_fy.iterrows():
                rows_s.append({
                    "Period": r["period"],
                    "Equity (Mio)": f"{r['equity_usd_mn']:,.1f}",
                    "LT Debt (Mio)": f"{r['debt_usd_mn']:,.1f}",
                    "Total (Mio)": f"{r['total_usd_mn']:,.1f}",
                })
            n_m = len(d_fy)
            te, td = float(d_fy["equity_usd_mn"].sum()), float(d_fy["debt_usd_mn"].sum())
            rows_s.append({"Period": f"TOTAL ({n_m}M)", "Equity (Mio)": f"{te:,.1f}", "LT Debt (Mio)": f"{td:,.1f}", "Total (Mio)": f"{te+td:,.1f}"})
            rows_s.append({"Period": "Annualized", "Equity (Mio)": f"{te*12/n_m:,.1f}", "LT Debt (Mio)": f"{td*12/n_m:,.1f}", "Total (Mio)": f"{(te+td)*12/n_m:,.1f}"})
        fig_s.update_layout(barmode="relative")
        _dark_layout(fig_s, title, yaxis_title="Mio USD (Gross Purchase)", height=290, legend_h=True)
        tbl_s = _styled_table(
            rows_s,
            [{"name": k, "id": k} for k in rows_s[0].keys()] if rows_s else [],
            left_cols=["Period"],
            cond_styles=[
                {"if": {"filter_query": '{Period} contains "TOTAL"'}, "fontWeight": "800", "backgroundColor": "#1d2536", "color": _C_CYAN},
            ],
        ) if rows_s else html.Div()
        return html.Div([dcc.Graph(figure=fig_s, config={"displayModeBar": False}), html.Div(tbl_s, className="mt-2")])

    return html.Div([
        ka_banner,
        dbc.Row([
            dbc.Col(_card_panel([
                _section_header("Outflows — Resident Portfolio Assets", "Exposes Other Financial Corps (life insurers, asset mgrs, ETFs) & Deposit Banks alongside NPS/HH (incl. ST debt).", [("301Y013", "final")]),
                dcc.Graph(figure=fig_res, config={"displayModeBar": False}),
            ]), lg=6),
            dbc.Col(_card_panel([
                _section_header("Inflows — Foreign Portfolio Liabilities", "Splits foreign Korean equity flows from KTB, MSB, corporate/bank LT bonds & ST debt.", [("301Y013", "final")]),
                dcc.Graph(figure=fig_fgn, config={"displayModeBar": False}),
            ]), lg=6),
        ], className="g-3"),

        dbc.Row([
            dbc.Col(_card_panel([
                _section_header("Direct Investment (FDI)", "Korean corporate overseas capex (US fabs/batteries) vs. inbound greenfield/M&A.", [("BOPF10000000", "final")]),
                dcc.Graph(figure=fig_fdi, config={"displayModeBar": False}),
            ]), lg=6),
            dbc.Col(_card_panel([
                _section_header("Other Investment Assets (Retention)", "Tracks where unconverted exporter USD lands: offshore trade credit & FX deposits.", [("BOPF41000000", "final")]),
                dcc.Graph(figure=fig_oi, config={"displayModeBar": False}),
            ]), lg=6),
        ], className="g-3"),

        dbc.Row([
            dbc.Col(_card_panel([
                _section_header(f"NPS / General Gov FY{nps_fy} Ledger", "BOPF21120000 (Eq) & BOPF21212000 (LT Debt). Negative debt rendered below zero.", [("301Y013", "final")]),
                html.Div(id="nps-flows-container", children=_sector_ledger(nps_df, nps_fy, f"NPS: Equity vs. LT Debt (FY{nps_fy} Mio USD)", _C_BLUE, _C_ORANGE, "Gov Equity", "Gov LT Debt")),
            ]), lg=6),
            dbc.Col(_card_panel([
                _section_header(f"Household / Nonfin FY{hh_fy} Ledger", "BOPF21142000 (Eq) & BOPF21214200 (LT Debt). Raw purchase sign (+ = buy).", [("301Y013", "final")]),
                html.Div(id="household-flows-container", children=_sector_ledger(hh_df, hh_fy, f"Households: Equity vs. LT Debt (FY{hh_fy} Mio USD)", _C_GREEN, _C_PINK, "HH Equity", "HH LT Debt")),
            ]), lg=6),
        ], className="g-3"),
    ])


# ---------------------------------------------------------------------------
# Tab 4: Live T+1 Nowcast Bridge (Post-BoP Release Lag)
# ---------------------------------------------------------------------------

def _resolve_post_bop_window(
    bop_cutoff_date: Optional[Any],
    hh_bop_df: pd.DataFrame,
) -> tuple[pd.Timestamp, str]:
    """Derive post-BoP start date dynamically from last closed BoP date (no hardcoded cutoff)."""
    if bop_cutoff_date is not None:
        last_dt = pd.Timestamp(bop_cutoff_date).normalize()
        return last_dt + pd.Timedelta(days=1), last_dt.strftime("%Y-%m-%d")
    if hh_bop_df is not None and not hh_bop_df.empty and "report_date" in hh_bop_df.columns:
        dts = pd.to_datetime(hh_bop_df["report_date"], errors="coerce").dropna()
        if not dts.empty:
            last_dt = pd.Timestamp(dts.max()).normalize()
            return last_dt + pd.Timedelta(days=1), last_dt.strftime("%Y-%m-%d")
    return pd.Timestamp("1900-01-01"), "N/A"


def _extract_post_bop_flash_cards(
    customs_flash_df: pd.DataFrame,
    cutoff_post_bop: pd.Timestamp,
) -> List[tuple[str, str, str, str, str, str]]:
    """Build 2 post-BoP customs flash card tuples preferring Full-Month (M), else latest 20D / 10D."""
    _rank = {"10D": 1, "20D": 2, "M": 3}
    by_month: Dict[pd.Period, Dict[str, Any]] = {}
    if customs_flash_df is not None and not customs_flash_df.empty and "report_date" in customs_flash_df.columns:
        cf = customs_flash_df.copy()
        cf["rd"] = pd.to_datetime(cf["report_date"], errors="coerce").dt.normalize()
        cf = cf[cf["rd"].notna() & (cf["rd"] >= cutoff_post_bop)].sort_values("rd")
        for _, r in cf.iterrows():
            bal = pd.to_numeric(r.get("trade_balance_usd_mn"), errors="coerce")
            if pd.isna(bal):
                continue
            rd = pd.Timestamp(r["rd"])
            per = rd.to_period("M")
            ptype = str(r.get("period_type", "M")).strip().upper() or "M"
            exp = pd.to_numeric(r.get("total_export_usd_mn"), errors="coerce")
            imp = pd.to_numeric(r.get("total_import_usd_mn"), errors="coerce")
            semi = pd.to_numeric(r.get("semiconductor_usd_mn"), errors="coerce")
            prev = by_month.get(per)
            if prev is None or _rank.get(ptype, 0) >= _rank.get(prev["ptype"], 0):
                by_month[per] = {
                    "rd": rd,
                    "ptype": ptype,
                    "bal": float(bal),
                    "exp": float(exp) if pd.notna(exp) else None,
                    "imp": float(imp) if pd.notna(imp) else None,
                    "semi": float(semi) if (pd.notna(semi) and float(semi) > 0) else None,
                }

    picked = [by_month[p] for p in sorted(by_month.keys())[-2:]]
    cards: List[tuple[str, str, str, str, str, str]] = []
    for idx in range(2):
        if idx < len(picked):
            rec = picked[idx]
            rd, ptype, bal = rec["rd"], rec["ptype"], rec["bal"]
            val_txt = f"{bal/1000.0:+.2f}B".replace("+", "+$").replace("-", "-$")
            if ptype == "M":
                title = f"{rd.strftime('%b %Y')} Customs Bal"
                sub = (
                    f"DAO/KCS Full-Month · Semis ${rec['semi']/1000.0:.2f}B"
                    if rec["semi"] is not None
                    else "DAO/BOK 901Y118 (Monthly)"
                )
                badge_txt = "FLASH"
            else:
                title = f"{rd.strftime('%b %Y')} ({ptype}) Customs"
                exp_imp = (
                    f"Exp ${rec['exp']/1000.0:.2f}B / Imp ${rec['imp']/1000.0:.2f}B"
                    if (rec["exp"] is not None and rec["imp"] is not None)
                    else "Intra-month KCS flash"
                )
                semi_bit = f" · Semis ${rec['semi']/1000.0:.2f}B" if rec["semi"] is not None else ""
                sub = f"KCS {rd.strftime('%m/%d')} ({ptype}) · {exp_imp}{semi_bit}"
                badge_txt = f"{ptype} FLASH"
            cards.append((title, val_txt, sub, _C_GOLD, badge_txt, "flash"))
        else:
            ref_m = (cutoff_post_bop + pd.DateOffset(months=idx)).strftime("%b %Y") if cutoff_post_bop.year > 1900 else f"M+{idx + 1}"
            cards.append((f"{ref_m} Customs Bal", "N/A", "Not yet released as of cutoff", _C_MUTED, "PENDING", "secondary"))
    return cards


def _resolve_nowcast_fx_ref(usdkrw_spot: Optional[float], usdkrw_m: Optional[pd.DataFrame]) -> Optional[float]:
    if usdkrw_spot is not None and pd.notna(usdkrw_spot) and float(usdkrw_spot) > 500:
        return float(usdkrw_spot)
    if usdkrw_m is not None and not usdkrw_m.empty and "usdkrw" in usdkrw_m.columns:
        vals = pd.to_numeric(usdkrw_m["usdkrw"], errors="coerce").dropna()
        if not vals.empty and float(vals.iloc[-1]) > 500:
            return float(vals.iloc[-1])
    return None


def build_live_nowcast_tab(
    customs_flash_df: pd.DataFrame,
    krx_kospi_df: pd.DataFrame,
    krx_kosdaq_df: pd.DataFrame,
    seibro_df: pd.DataFrame,
    hh_bop_df: pd.DataFrame,
    fx_dep_df: pd.DataFrame,
    usdkrw_m: pd.DataFrame,
    usdkrw_spot: Optional[float],
    segment_fn: Callable[[pd.Series], pd.DataFrame],
    horizon: str,
    bop_cutoff_date: Optional[Any] = None,
    as_of: Optional[Any] = None,
    etf_div_df: Optional[pd.DataFrame] = None,
) -> html.Div:
    fx_ref = _resolve_nowcast_fx_ref(usdkrw_spot, usdkrw_m)
    cutoff_post_bop, bop_last_lbl = _resolve_post_bop_window(bop_cutoff_date, hh_bop_df)
    post_tag = f"Post-{bop_last_lbl[:7]}" if bop_last_lbl != "N/A" else "Post-BoP"
    post_kospi_bn = 0.0
    last_krx_dt = "N/A"
    has_post_krx = False
    if krx_kospi_df is not None and not krx_kospi_df.empty:
        k_tmp = krx_kospi_df.copy()
        k_tmp["dt"] = pd.to_datetime(k_tmp["trade_date"])
        last_krx_dt = k_tmp["dt"].max().strftime("%Y-%m-%d")
        sub_k = k_tmp.loc[k_tmp["dt"] >= cutoff_post_bop, "flow_krw_bn"]
        has_post_krx = not sub_k.empty
        post_kospi_bn = float(sub_k.sum())
    post_kosdaq_bn = 0.0
    if krx_kosdaq_df is not None and not krx_kosdaq_df.empty:
        kd_dt = pd.to_datetime(krx_kosdaq_df["date"])
        sub_kd = krx_kosdaq_df.loc[kd_dt >= cutoff_post_bop, "foreign_cash_krw"]
        has_post_krx = has_post_krx or not sub_kd.empty
        post_kosdaq_bn = float(sub_kd.sum())
    post_eq_usd_bn = ((post_kospi_bn + post_kosdaq_bn) / fx_ref) if (fx_ref is not None and has_post_krx) else None

    post_seibro_mn = 0.0
    last_seibro_dt = "N/A"
    has_post_sei = False
    if seibro_df is not None and not seibro_df.empty:
        s_tmp = seibro_df.copy()
        s_tmp["dt"] = pd.to_datetime(s_tmp["trade_date"])
        last_seibro_dt = s_tmp["dt"].max().strftime("%Y-%m-%d")
        sub_s = s_tmp.loc[s_tmp["dt"] >= cutoff_post_bop, "outbound_net_flow"]
        has_post_sei = not sub_s.empty
        post_seibro_mn = float(sub_s.sum())

    flash_cards = _extract_post_bop_flash_cards(customs_flash_df, cutoff_post_bop)

    def _pcard(lbl: str, val: str, sub: str, clr: str, b_txt: str, b_clr: str) -> dbc.Col:
        return dbc.Col(
            dbc.Card(
                dbc.CardBody([
                    html.Div([html.Small(lbl, style={"fontSize": "10px", "color": _C_MUTED, "fontWeight": "700", "textTransform": "uppercase"}), _badge(b_txt, b_clr)],
                             className="d-flex justify-content-between align-items-center mb-1"),
                    html.Div(val, style={"fontSize": "19px", "fontWeight": "800", "color": clr, "fontFamily": "JetBrains Mono, Consolas, monospace"}),
                    html.Small(sub, style={"fontSize": "10.5px", "color": "#b8c0d0"}),
                ], className="py-2 px-3"),
                style={"backgroundColor": "#151a25", "border": f"1px solid {_C_BORDER}", "borderRadius": "7px"},
            ),
            xs=12, sm=6, lg=3,
        )

    eq_val_txt = fmt_usd_b(post_eq_usd_bn, signed=True) if post_eq_usd_bn is not None else "N/A"
    eq_sub_txt = (
        f"KOSPI {post_kospi_bn/1000:+.1f}tn · KOSDAQ {post_kosdaq_bn/1000:+.1f}tn (thru {last_krx_dt})"
        if has_post_krx
        else "Not yet released as of cutoff"
    )
    eq_clr = (_C_GREEN if post_eq_usd_bn >= 0 else _C_RED) if post_eq_usd_bn is not None else _C_MUTED
    sei_val_txt = fmt_usd_b(post_seibro_mn / 1000.0, signed=True) if has_post_sei else "N/A"
    sei_sub_txt = (
        f"Daily Buy−Sell sum {cutoff_post_bop.strftime('%Y-%m-%d')} → {last_seibro_dt} (− = repat.)"
        if has_post_sei
        else "Not yet released as of cutoff"
    )
    sei_clr = (_C_GREEN if post_seibro_mn < 0 else _C_ORANGE) if has_post_sei else _C_MUTED

    proxy_row = dbc.Row([
        _pcard(*flash_cards[0]),
        _pcard(*flash_cards[1]),
        _pcard(f"{post_tag} Fgn Equity", eq_val_txt, eq_sub_txt, eq_clr, "LIVE T+1" if has_post_krx else "PENDING", "live" if has_post_krx else "secondary"),
        _pcard(f"{post_tag} SEIBRO Net", sei_val_txt, sei_sub_txt, sei_clr, "LIVE T+1" if has_post_sei else "PENDING", "live" if has_post_sei else "secondary"),
    ], className="g-2 mb-3")

    # 1. KCS High-Frequency Trade Flash Table (latest 12 rows with Semi Share % + Ex-Semi)
    kcs_rows = []
    if not customs_flash_df.empty:
        for _, cr in customs_flash_df.tail(12).iloc[::-1].iterrows():
            exp = pd.to_numeric(cr.get("total_export_usd_mn"), errors="coerce")
            semi = pd.to_numeric(cr.get("semiconductor_usd_mn"), errors="coerce")
            imp = pd.to_numeric(cr.get("total_import_usd_mn"), errors="coerce")
            bal = pd.to_numeric(cr.get("trade_balance_usd_mn"), errors="coerce")
            has_semi = pd.notna(semi) and float(semi) > 0
            exp_f = float(exp) if pd.notna(exp) else 0.0
            semi_f = float(semi) if has_semi else None
            imp_f = float(imp) if pd.notna(imp) else 0.0
            bal_f = float(bal) if pd.notna(bal) else 0.0
            kcs_rows.append({
                "Release": f"{cr.get('period', '')} ({cr.get('period_type', '')})",
                "Total Exports (Mio)": f"{exp_f:,.1f}",
                "Semiconductors (Mio)": f"{semi_f:,.1f}" if semi_f is not None else "--",
                "Semi Share": f"{(semi_f/exp_f)*100:.1f}%" if (semi_f is not None and exp_f > 0) else "--",
                "Ex-Semi Exports (Mio)": f"{max(exp_f-semi_f, 0.0):,.1f}" if semi_f is not None else "--",
                "Total Imports (Mio)": f"{imp_f:,.1f}",
                "Trade Balance (Mio)": f"{bal_f:+,.1f}",
            })
    kcs_tbl = _styled_table(
        kcs_rows,
        [{"name": k, "id": k} for k in kcs_rows[0].keys()] if kcs_rows else [],
        left_cols=["Release"],
        cond_styles=[
            {"if": {"column_id": "Trade Balance (Mio)", "filter_query": '{Trade Balance (Mio)} contains "+"'}, "color": _C_GREEN, "fontWeight": "700"},
            {"if": {"column_id": "Trade Balance (Mio)", "filter_query": '{Trade Balance (Mio)} contains "-"'}, "color": _C_RED, "fontWeight": "700"},
            {"if": {"filter_query": '{Release} contains "(M)"'}, "backgroundColor": "#19202f", "fontWeight": "700"},
        ],
    ) if kcs_rows else html.Div()

    # 2. Combined Daily Foreign Equity Flows (KOSPI + KOSDAQ + Active/Passive + Cumulative)
    fig_krx = make_subplots(specs=[[{"secondary_y": True}]])
    if not krx_kospi_df.empty:
        kd = krx_kospi_df.copy()
        kd["dt"] = pd.to_datetime(kd["trade_date"])
        kd = kd.sort_values("dt")
        seg = segment_fn(pd.Series(kd["flow_krw_bn"].values, index=kd["dt"]))
        fig_krx.add_trace(
            go.Bar(x=kd["dt"], y=kd["flow_krw_bn"], name="KOSPI Fgn Net",
                   marker_color=[_C_GREEN if v > 0 else _C_RED for v in kd["flow_krw_bn"]], opacity=0.62),
            secondary_y=False,
        )
        if not krx_kosdaq_df.empty:
            fig_krx.add_trace(
                go.Bar(x=krx_kosdaq_df["date"], y=krx_kosdaq_df["foreign_cash_krw"], name="KOSDAQ Fgn Net",
                       marker_color=_C_CYAN, opacity=0.55),
                secondary_y=False,
            )
        fig_krx.add_trace(
            go.Scatter(x=kd["dt"], y=seg["Passive Index Trackers (ETFs)"].values, name="Passive Trend (30D)",
                       line=dict(color=_C_GOLD, width=2.2)),
            secondary_y=False,
        )
        cum_tn = kd["flow_krw_bn"].cumsum() / 1000.0
        fig_krx.add_trace(
            go.Scatter(x=kd["dt"], y=cum_tn, name="Cum. KOSPI (tn, RHS)", line=dict(color="#ffffff", width=2.0, dash="dot")),
            secondary_y=True,
        )
    fig_krx.update_layout(barmode="relative")
    _dark_layout(fig_krx, "Daily Foreign Net Buy/Sell — BOK ECOS 802Y001/0030000 & 0113000 (KRW Bn)", yaxis_title="Daily Net Flow (KRW Bn)", height=370, legend_h=True, right_margin=54)
    fig_krx.update_yaxes(title_text="Cumulative (tn KRW)", showgrid=False, secondary_y=True)

    # 3. Daily SEIBRO Overseas Settlement + Monthly Proxy Tracking Comparison vs Official BOK Household BoP
    fig_sei = go.Figure()
    fig_trk = go.Figure()
    if not seibro_df.empty:
        sf = seibro_df.copy()
        sf["dt"] = pd.to_datetime(sf["trade_date"])
        sf = sf.sort_values("dt")
        sf_60 = sf[sf["dt"] >= sf["dt"].max() - pd.Timedelta(days=70)]
        fig_sei.add_trace(
            go.Bar(
                x=sf_60["dt"],
                y=sf_60["outbound_net_flow"],
                name="Daily Net (Buy − Sell)",
                marker_color=[_C_ORANGE if v > 0 else _C_GREEN for v in sf_60["outbound_net_flow"]],
                hovertemplate="%{x|%Y-%m-%d}<br>Net: %{y:+,.1f} Mio USD<extra></extra>",
            )
        )
        # Monthly aggregation vs Official BOK Household total
        sf["ym"] = sf["dt"].dt.strftime("%Y-%m")
        m_sei = sf.groupby("ym")["outbound_net_flow"].sum().reset_index()
        hh_map = {}
        if not hh_bop_df.empty:
            hb = hh_bop_df.copy()
            hb["ym"] = pd.to_datetime(hb["report_date"]).dt.strftime("%Y-%m")
            hh_map = dict(zip(hb["ym"], hb["total_usd_mn"]))
        m_sei["bok_hh"] = m_sei["ym"].map(hh_map)
        fig_trk.add_trace(go.Bar(x=m_sei["ym"], y=m_sei["outbound_net_flow"], name="SEIBRO Sum (Mio USD)", marker_color=_C_BLUE))
        fig_trk.add_trace(go.Bar(x=m_sei["ym"], y=m_sei["bok_hh"], name="BOK HH BoP Actual", marker_color=_C_GREEN))
    _dark_layout(fig_sei, "KSD SEIBRO Daily Overseas Settlement (Mio USD; Orange=Outflow, Green=Repat.)", yaxis_title="Mio USD", height=330, legend_h=False, top_margin=50)
    fig_trk.update_layout(barmode="group")
    _dark_layout(fig_trk, "Proxy Check: Monthly SEIBRO vs. BOK HH BoP (Mio USD)", yaxis_title="Mio USD", height=330, legend_h=True)

    # 4. Onshore Foreign Currency Deposits (104Y013/BCB2) — Empirical Exporter Retention Tracker
    fig_dep = make_subplots(specs=[[{"secondary_y": True}]])
    if fx_dep_df is not None and not fx_dep_df.empty:
        fd = fx_dep_df.copy().sort_values("report_date")
        if usdkrw_m is not None and not usdkrw_m.empty:
            fd = pd.merge(fd, usdkrw_m, on="report_date", how="left")
            fd["usdkrw"] = fd["usdkrw"].ffill()
            if fx_ref is not None:
                fd["usdkrw"] = fd["usdkrw"].fillna(fx_ref)
        else:
            fd["usdkrw"] = fx_ref if fx_ref is not None else np.nan
        fd["fx_dep_usd_bn"] = fd["fx_deposits_krw_bn"] / fd["usdkrw"]
        fd["mom_usd_bn"] = fd["fx_dep_usd_bn"].diff()
        fd_vis = _filter_horizon(fd, horizon, "report_date")
        fig_dep.add_trace(
            go.Bar(x=fd_vis["report_date"], y=fd_vis["mom_usd_bn"], name="MoM Δ USD Bn (RHS)",
                   marker_color=[_C_GOLD if (v or 0) >= 0 else _C_CYAN for v in fd_vis["mom_usd_bn"].fillna(0)], opacity=0.6),
            secondary_y=True,
        )
        fig_dep.add_trace(
            go.Scatter(x=fd_vis["report_date"], y=fd_vis["fx_dep_usd_bn"], name="FX Deposits (USD Bn)",
                       mode="lines+markers", marker=dict(size=4), line=dict(color=_C_PURPLE, width=2.4)),
            secondary_y=False,
        )
    _dark_layout(fig_dep, "Onshore Bank Foreign Currency Deposits — BOK ECOS 104Y013/BCB2 (USD Bn Equiv.)", yaxis_title="Stock (USD Bn)", height=330, legend_h=True, right_margin=54)
    fig_dep.update_yaxes(title_text="MoM Δ (USD Bn)", showgrid=False, secondary_y=True)

    as_of_note = f" | As-Of: {pd.Timestamp(as_of).strftime('%Y-%m-%d')}" if as_of is not None else ""
    etf_alert = _build_etf_dividend_alert_banner(etf_div_df, ref_date=as_of)
    etf_panel = build_etf_dividend_outflow_panel(etf_div_df, horizon=horizon, ref_date=as_of)
    top_blocks: List[Any] = [
        dbc.Alert(
            f"Official BOK BoP (301Y013) carries a ~5–6 week publication lag (latest closed: {bop_last_lbl}{as_of_note}). This tab isolates high-frequency T+1 to T+10 feeds strictly post-BoP without mixing proxies into settled accounting statements.",
            color="info", className="py-2 mb-3 small",
        ),
    ]
    if etf_alert is not None:
        top_blocks.append(etf_alert)
    top_blocks.extend([
        proxy_row,
        etf_panel,
        _card_panel([
            _section_header("Korea Customs Service (KCS) High-Frequency Trade Flash", "10D, 20D & Full-Month releases sourced via Unified DAO (Bloomberg KCS/MOTIR) + BOK ECOS 901Y118.", [("DAO / 901Y118", "flash")]),
            kcs_tbl,
        ]),
        _card_panel([
            _section_header("Daily Foreign Equity Flows (KOSPI + KOSDAQ)", "Official BOK ECOS daily foreign net buying with 30D passive ETF trend & cumulative curve.", [("802Y001", "live")]),
            dcc.Graph(figure=fig_krx, config={"displayModeBar": False}),
        ]),
        dbc.Row([
            dbc.Col(_card_panel([
                _section_header("Daily KSD SEIBRO Settlement", "Live overseas securities settlement XML feed (Mio USD).", [("SEIBRO XML", "live")]),
                dcc.Graph(figure=fig_sei, config={"displayModeBar": False}),
            ]), lg=7),
            dbc.Col(_card_panel([
                _section_header(
                    "SEIBRO vs. BOK HH Proxy Tracking",
                    (
                        f"Post-{bop_last_lbl[:7]} months show SEIBRO ahead of pending BOK BoP release."
                        if bop_last_lbl != "N/A"
                        else "Monthly KSD SEIBRO overseas settlements vs. official BOK HH BoP actuals."
                    ),
                    [("Tracking", "model")],
                ),
                dcc.Graph(figure=fig_trk, config={"displayModeBar": False}),
            ]), lg=5),
        ], className="g-3"),
        _card_panel([
            _section_header("Onshore Bank FX Deposits (Empirical Exporter Retention)", "Rising FX deposits signal exporters parking USD rather than converting into KRW spot. Converted from Bil. KRW using BOK monthly closing USD/KRW.", [("104Y013/BCB2", "final")]),
            dcc.Graph(figure=fig_dep, config={"displayModeBar": False}),
        ]),
    ])
    return html.Div(top_blocks)


# ---------------------------------------------------------------------------
# Tab 5: Hedging, Reserves, IIP & Domestic Microstructure
# ---------------------------------------------------------------------------

def build_hedging_iip_tab(
    reserves_df: pd.DataFrame,
    iip_df: pd.DataFrame,
    holdings_df: pd.DataFrame,
    base_kospi: Optional[float],
    usdkrw_spot: Optional[float],
    microstructure_node: Any,
    horizon: str,
    usdkrw_m: Optional[pd.DataFrame] = None,
) -> html.Div:
    fx_ref = float(usdkrw_spot) if (usdkrw_spot is not None and pd.notna(usdkrw_spot) and float(usdkrw_spot) > 500) else None

    # 1. Official FX Reserves (732Y001, thru 2026-11)
    fig_resv = make_subplots(specs=[[{"secondary_y": True}]])
    if reserves_df is not None and not reserves_df.empty:
        rv = reserves_df.copy().sort_values("report_date")
        rv["mom_bn"] = rv["total_usd_mn"].diff() / 1000.0
        rv_vis = _filter_horizon(rv, horizon, "report_date")
        fig_resv.add_trace(go.Bar(x=rv_vis["report_date"], y=rv_vis["fx_usd_mn"]/1000.0, name="FX Securities/Dep", marker_color=_C_CYAN, opacity=0.8), secondary_y=False)
        fig_resv.add_trace(go.Bar(x=rv_vis["report_date"], y=rv_vis["sdr_usd_mn"]/1000.0, name="SDR", marker_color=_C_BLUE), secondary_y=False)
        fig_resv.add_trace(go.Bar(x=rv_vis["report_date"], y=rv_vis["gold_usd_mn"]/1000.0, name="Gold", marker_color=_C_GOLD), secondary_y=False)
        fig_resv.add_trace(go.Bar(x=rv_vis["report_date"], y=rv_vis["imf_usd_mn"]/1000.0, name="IMF Pos.", marker_color=_C_PURPLE), secondary_y=False)
        fig_resv.add_trace(
            go.Scatter(x=rv_vis["report_date"], y=rv_vis["mom_bn"], name="MoM Δ (RHS)", mode="lines+markers",
                       marker=dict(size=4), line=dict(color="#ffffff", width=1.8)),
            secondary_y=True,
        )
    fig_resv.update_layout(barmode="stack")
    _dark_layout(fig_resv, "Official International Reserves — BOK ECOS 732Y001 (Bn USD)", yaxis_title="Reserves (Bn USD)", height=350, legend_h=True, right_margin=52)
    fig_resv.update_yaxes(title_text="MoM Δ (Bn USD)", showgrid=False, secondary_y=True)

    # 2. External Debt & Reserve Adequacy (311Y004)
    fig_debt = make_subplots(specs=[[{"secondary_y": True}]])
    st_ratio_txt = "--"
    if iip_df is not None and not iip_df.empty:
        id_df = iip_df.copy().sort_values("report_date")
        id_df["lt_debt"] = (id_df["ext_debt_gross"] - id_df["ext_debt_short"]).clip(lower=0.0)
        id_df["st_to_res_pct"] = np.where(id_df["assets_reserves"] > 0, (id_df["ext_debt_short"] / id_df["assets_reserves"]) * 100.0, np.nan)
        if pd.notna(id_df["st_to_res_pct"].iloc[-1]):
            st_ratio_txt = f"{id_df['st_to_res_pct'].iloc[-1]:.1f}%"
        fig_debt.add_trace(go.Bar(x=id_df["quarter"], y=id_df["lt_debt"]/1000.0, name="Long-Term Debt", marker_color=_C_BLUE, opacity=0.78), secondary_y=False)
        fig_debt.add_trace(go.Bar(x=id_df["quarter"], y=id_df["ext_debt_short"]/1000.0, name="Short-Term Debt", marker_color=_C_ORANGE), secondary_y=False)
        fig_debt.add_trace(
            go.Scatter(x=id_df["quarter"], y=id_df["st_to_res_pct"], name="ST Debt / Res % (RHS)",
                       mode="lines+markers", marker=dict(size=5), line=dict(color=_C_GOLD, width=2.3)),
            secondary_y=True,
        )
    fig_debt.update_layout(barmode="stack")
    _dark_layout(fig_debt, f"External Debt & Short-Term Ratio — 311Y004 (Latest ST/Res: {st_ratio_txt})", yaxis_title="Bn USD", height=350, legend_h=True, right_margin=52)
    fig_debt.update_yaxes(title_text="ST Debt / Res (%)", showgrid=False, secondary_y=True)

    # 3. Quarterly IIP Stock Balance Sheet (311Y001)
    fig_iip = go.Figure()
    iip_tbl_node: Any = html.Div()
    if iip_df is not None and not iip_df.empty:
        id_df = iip_df.sort_values("report_date")
        fig_iip.add_trace(go.Bar(x=id_df["quarter"], y=id_df["assets_usd_mn"]/1000.0, name="External Assets", marker_color=_C_GREEN, opacity=0.78))
        fig_iip.add_trace(go.Bar(x=id_df["quarter"], y=-id_df["liab_usd_mn"]/1000.0, name="External Liabilities", marker_color=_C_RED, opacity=0.72))
        fig_iip.add_trace(go.Scatter(x=id_df["quarter"], y=id_df["net_iip_usd_mn"]/1000.0, name="Net IIP (NFA)", mode="lines+markers", line=dict(color=_C_GOLD, width=2.6)))
        lq = id_df.iloc[-1]
        iip_rows = [
            {"Category (Bn USD)": "Direct Investment", "Assets": f"${lq['assets_fdi']/1000:,.1f}B", "Liabilities": f"${lq['liab_fdi']/1000:,.1f}B", "Net (A − L)": fmt_usd_b((lq['assets_fdi']-lq['liab_fdi'])/1000, True)},
            {"Category (Bn USD)": "Portfolio — Equity", "Assets": f"${lq['assets_pi_eq']/1000:,.1f}B", "Liabilities": f"${lq['liab_pi_eq']/1000:,.1f}B", "Net (A − L)": fmt_usd_b((lq['assets_pi_eq']-lq['liab_pi_eq'])/1000, True)},
            {"Category (Bn USD)": "Portfolio — Debt", "Assets": f"${lq['assets_pi_debt']/1000:,.1f}B", "Liabilities": f"${lq['liab_pi_debt']/1000:,.1f}B", "Net (A − L)": fmt_usd_b((lq['assets_pi_debt']-lq['liab_pi_debt'])/1000, True)},
            {"Category (Bn USD)": "Financial Derivatives", "Assets": f"${lq['assets_deriv']/1000:,.1f}B", "Liabilities": f"${lq['liab_deriv']/1000:,.1f}B", "Net (A − L)": fmt_usd_b((lq['assets_deriv']-lq['liab_deriv'])/1000, True)},
            {"Category (Bn USD)": "Other Investment", "Assets": f"${lq['assets_other']/1000:,.1f}B", "Liabilities": f"${lq['liab_other']/1000:,.1f}B", "Net (A − L)": fmt_usd_b((lq['assets_other']-lq['liab_other'])/1000, True)},
            {"Category (Bn USD)": "Reserve Assets", "Assets": f"${lq['assets_reserves']/1000:,.1f}B", "Liabilities": "--", "Net (A − L)": fmt_usd_b(lq['assets_reserves']/1000, True)},
            {"Category (Bn USD)": f"TOTAL IIP ({lq['quarter']})", "Assets": f"${lq['assets_usd_mn']/1000:,.1f}B", "Liabilities": f"${lq['liab_usd_mn']/1000:,.1f}B", "Net (A − L)": fmt_usd_b(lq['net_iip_usd_mn']/1000, True)},
        ]
        iip_tbl_node = _styled_table(
            iip_rows,
            [{"name": k, "id": k} for k in iip_rows[0].keys()],
            left_cols=["Category (Bn USD)"],
            cond_styles=[
                {"if": {"filter_query": '{Category (Bn USD)} contains "TOTAL"'}, "fontWeight": "800", "backgroundColor": "#1d2536", "color": _C_GOLD},
            ],
        )
    fig_iip.update_layout(barmode="relative")
    _dark_layout(fig_iip, "International Investment Position — Assets, Liabilities & NFA (Bn USD)", yaxis_title="Bn USD", height=330, legend_h=True)

    # 4. KOSPI Foreign Holdings & Forward Hedge Scenario Matrix (strictly PIT-safe: zero 2026 fallback when empty)
    has_holdings = holdings_df is not None and not holdings_df.empty
    base_holdings = float(holdings_df["foreign_holdings_tn_krw"].iloc[-1]) if has_holdings else None
    latest_h_period = str(holdings_df["period"].iloc[-1]) if has_holdings else "N/A"
    fwd_mat = (
        calculate_fwd_hedge_demand_matrix(base_kospi=base_kospi, base_foreign_holding_tn_krw=base_holdings, usdkrw_spot=fx_ref)
        if has_holdings
        else pd.DataFrame()
    )

    fx_by_ym: Dict[str, float] = {}
    if usdkrw_m is not None and not usdkrw_m.empty and "usdkrw" in usdkrw_m.columns and "report_date" in usdkrw_m.columns:
        for _, fxr in usdkrw_m.dropna(subset=["report_date", "usdkrw"]).iterrows():
            v = pd.to_numeric(fxr["usdkrw"], errors="coerce")
            if pd.notna(v) and float(v) > 500:
                fx_by_ym[pd.Timestamp(fxr["report_date"]).strftime("%Y-%m")] = float(v)

    hist_rows = []
    for _, r in holdings_df.tail(8).iterrows():
        rd_val = pd.to_datetime(r.get("report_date"), errors="coerce")
        ym_key = rd_val.strftime("%Y-%m") if pd.notna(rd_val) else ""
        row_fx = fx_by_ym.get(ym_key, fx_ref)
        usd_disp = f"${(r['foreign_holdings_tn_krw']*1000.0/row_fx):,.1f}B" if row_fx else "N/A"
        hist_rows.append({
            "Date": r["period"],
            "Market Cap (tn KRW)": f"{r['market_cap_tn_krw']:,.0f}",
            "Foreign Net Buy (tn)": f"{r['foreign_net_buy_tn_krw']:+,.1f}",
            "Foreign Holdings (tn)": f"{r['foreign_holdings_tn_krw']:,.0f}",
            "Holdings (Bn USD)": usd_disp,
            "Holding Ratio": f"{r['holding_ratio_pct']:.2f}%",
        })
    hist_tbl = _styled_table(
        hist_rows,
        [{"name": k, "id": k} for k in hist_rows[0].keys()] if hist_rows else [],
        left_cols=["Date"],
        cond_styles=[
            {"if": {"column_id": "Foreign Net Buy (tn)", "filter_query": '{Foreign Net Buy (tn)} contains "+"'}, "color": _C_GREEN, "fontWeight": "700"},
            {"if": {"column_id": "Foreign Net Buy (tn)", "filter_query": '{Foreign Net Buy (tn)} contains "-"'}, "color": _C_RED, "fontWeight": "700"},
        ],
    ) if hist_rows else html.Div()

    scen_rows = []
    for _, r in fwd_mat.iterrows():
        scen_rows.append({
            "KOSPI Rally": r["scenario_label"],
            "Target KOSPI": f"{r['target_kospi_index']:,.2f}",
            "Δ Holdings (tn KRW)": f"+{r['portfolio_gain_tn_krw']:,.1f}",
            "5% Hedge (tn KRW)": f"{r['fwd_demand_5pct_tn_krw']:.1f}",
            "7.5% Hedge (tn KRW)": f"{r['fwd_demand_7_5pct_tn_krw']:.1f}",
            "10% Hedge (tn KRW)": f"{r['fwd_demand_10pct_tn_krw']:.1f}",
            "7.5% (Bn USD)": f"${r['fwd_demand_7_5pct_usd_bn']:.1f}B",
            "10% (Bn USD)": f"${r['fwd_demand_10pct_usd_bn']:.1f}B",
        })
    scen_tbl = (
        _styled_table(
            scen_rows,
            [{"name": k, "id": k} for k in scen_rows[0].keys()],
            left_cols=["KOSPI Rally"],
            cond_styles=[
                {"if": {"column_id": "10% (Bn USD)"}, "color": _C_GOLD, "fontWeight": "700"},
                {"if": {"column_id": "7.5% (Bn USD)"}, "color": _C_CYAN, "fontWeight": "700"},
            ],
        )
        if scen_rows
        else dbc.Alert(
            "KOSPI Foreign Ownership & Forward Hedge scenario matrix unavailable as of selected PIT cutoff (series begins Jan 2026).",
            color="secondary",
            className="py-2 mb-0 small",
        )
    )

    kospi_disp = f"{float(base_kospi):,.2f}" if (base_kospi is not None and pd.notna(base_kospi)) else "N/A"
    hold_disp = f"{base_holdings:,.1f} tn KRW" if base_holdings is not None else "N/A"
    hold_usd_disp = f" (${base_holdings*1000/fx_ref:,.1f}B @ {fx_ref:,.2f})" if (base_holdings is not None and fx_ref) else ""

    return html.Div([
        dbc.Row([
            dbc.Col(_card_panel([
                _section_header("Official FX Reserves", "Policy buffer alongside BOK–NPS FX swap facility (excludes forward book).", [("732Y001", "final")]),
                dcc.Graph(figure=fig_resv, config={"displayModeBar": False}),
            ]), lg=6),
            dbc.Col(_card_panel([
                _section_header("External Debt & Reserve Adequacy", "Quarterly gross vs. short-term external debt relative to reserve assets.", [("311Y004", "final")]),
                dcc.Graph(figure=fig_debt, config={"displayModeBar": False}),
            ]), lg=6),
        ], className="g-3"),

        _card_panel([
            _section_header("Quarterly International Investment Position (IIP Stock Balance Sheet)", "Gives the stock denominator behind hedge-ratio & valuation flows.", [("311Y001", "final")]),
            dbc.Row([
                dbc.Col(dcc.Graph(figure=fig_iip, config={"displayModeBar": False}), lg=6),
                dbc.Col(html.Div(iip_tbl_node, className="mt-2"), lg=6),
            ], className="g-3 align-items-center"),
        ]),

        _card_panel([
            _section_header(
                "KOSPI Foreign Ownership & Forward Hedge Tail-Risk Matrix",
                f"Anchor — Base KOSPI: {kospi_disp} | Foreign Holdings: {hold_disp}{hold_usd_disp} | Latest: {latest_h_period}",
                [("802Y001 / 901Y014", "live"), ("Model", "model")],
            ),
            html.Div(id="fwd-hedge-matrix-container", children=[
                dbc.Row([
                    dbc.Col([html.Small("KOSPI Foreign Ownership History (tn KRW)", className="text-muted fw-bold d-block mb-1"), hist_tbl], lg=12, className="mb-3"),
                    dbc.Col([html.Small("Dynamic Forward Hedge USD Demand Matrix", style={"color": _C_GOLD}, className="fw-bold d-block mb-1"), scen_tbl], lg=12),
                ]),
            ]),
        ]),

        _card_panel([
            _section_header("Domestic Equity Microstructure & Retail Margin Leverage", "Leveraged/inverse ETF dealer rebalancing convexity & official KOFIA credit margin balance.", [("901Y056/S23E", "final")]),
            html.Div(id="microstructure-container", children=microstructure_node),
        ]),
    ])
