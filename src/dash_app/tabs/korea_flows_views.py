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

import re
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import quote

import dash_bootstrap_components as dbc
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from dash import dcc, html
from plotly.subplots import make_subplots

from src.dash_app.components.ag_grid import create_ag_grid
from src.dash_app.components.korea_flows_pit import (
    _render_matrix_table,
    build_industrial_trade_trend_figure,
    build_pit_availability_matrix,
    build_pit_flow_bridge_figure,
    build_pit_trend_panel,
)

from src.data.korea_flows.bok_fetcher import BPM6_ITEM_SPEC
from src.data.korea_flows.etf_dividend_outflow import summarize_korea_etf_dividends
from src.data.korea_flows.fwd_hedge_model import (
    aggregate_bpm6_frame,
    calculate_fwd_hedge_demand_matrix,
    calculate_fx_clearing_model,
    enrich_bpm6_aggregates,
)

# ---------------------------------------------------------------------------
# Shared Institutional Semantic Palette & Styling Helpers
# ---------------------------------------------------------------------------

_C_BG_HEADER = "#1a1f2b"
_C_BG_CELL = "#11151e"
_C_BG_ALT = "#151a25"
_C_BORDER = "#262d3d"
_C_TEXT = "#e6eaf2"
_C_MUTED = "#8d96a8"
# +KRW / USD Supply (Cool Bullish Family)
_C_GREEN = "#12b886"
_C_TEAL = "#20c997"
_C_MINT = "#63e6be"
_C_CYAN = "#22d3ee"
_C_BLUE = "#339af0"
_C_INDIGO = "#748ffc"
# −KRW / USD Demand (Warm Bearish Family)
_C_RED = "#fa5252"
_C_CORAL = "#ff6b6b"
_C_CRIMSON = "#e03131"
_C_ORANGE = "#fd7e14"
_C_PLUM = "#ae3ec9"
_C_PURPLE = "#b197fc"
_C_PINK = "#f06595"
# Flash / Policy / Benchmark Overlay
_C_GOLD = "#ffd43b"
_C_WHITE = "#f8f9fa"
_C_GRAY = "#868e96"

_ROW_CLASS_RULES: Dict[str, str] = {
    "kr-row-section": "params.data && params.data._row_tier === 'section'",
    "kr-row-total": "params.data && params.data._row_tier === 'total'",
    "kr-row-memo": "params.data && params.data._row_tier === 'memo'",
    "kr-row-sub": "params.data && params.data._row_tier === 'sub'",
    "kr-row-flash": "params.data && params.data._row_tier === 'flash'",
    "kr-row-alert": "params.data && params.data._row_tier === 'alert'",
}

_ROW_STYLE_CONDITIONS: Dict[str, Any] = {
    "styleConditions": [
        {
            "condition": "params.data && params.data._row_tier === 'section'",
            "style": {"fontWeight": "800", "backgroundColor": "#1a2232"},
        },
        {
            "condition": "params.data && params.data._row_tier === 'total'",
            "style": {"fontWeight": "800", "backgroundColor": "#1c2638", "color": "#22d3ee"},
        },
        {
            "condition": "params.data && params.data._row_tier === 'memo'",
            "style": {"fontWeight": "800", "backgroundColor": "#222433", "color": "#ffd43b"},
        },
        {
            "condition": "params.data && params.data._row_tier === 'sub'",
            "style": {"fontWeight": "700", "backgroundColor": "#19202f"},
        },
        {
            "condition": "params.data && params.data._row_tier === 'flash'",
            "style": {"fontWeight": "700", "color": "#ffd43b"},
        },
        {
            "condition": "params.data && params.data._row_tier === 'alert'",
            "style": {"fontWeight": "700", "backgroundColor": "rgba(250,82,82,0.10)"},
        },
    ]
}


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
        "final": ("rgba(18,184,134,0.14)", "#20c997", "rgba(18,184,134,0.38)"),
        "flash": ("rgba(255,212,59,0.14)", "#ffd43b", "rgba(255,212,59,0.38)"),
        "live": ("rgba(51,154,240,0.14)", "#4dabf7", "rgba(51,154,240,0.38)"),
        "model": ("rgba(177,151,252,0.14)", "#b197fc", "rgba(177,151,252,0.38)"),
        "warn": ("rgba(250,82,82,0.15)", "#fa5252", "rgba(250,82,82,0.42)"),
        "secondary": ("rgba(141,150,168,0.12)", "#adb5bd", "rgba(141,150,168,0.28)"),
    }
    bg, fg, bd = palette.get(color, palette["secondary"])
    preserve_case = "σ" in str(text)
    return html.Span(
        text,
        className=f"me-1 {extra_cls}".strip(),
        style={
            "display": "inline-block",
            "padding": "1px 6px",
            "fontSize": "9.5px",
            "fontWeight": "700",
            "letterSpacing": "0.03em",
            "borderRadius": "4px",
            "backgroundColor": bg,
            "color": fg,
            "border": f"1px solid {bd}",
            "textTransform": "none" if preserve_case else "uppercase",
            "verticalAlign": "middle",
            "whiteSpace": "nowrap",
        },
    )


def _section_header(
    title: str,
    subtitle: str = "",
    badges: Optional[List[tuple[str, str]]] = None,
    right_node: Any = None,
) -> html.Div:
    pill_nodes = [_badge(txt, clr) for txt, clr in (badges or [])]
    top_row = html.Div(
        [
            html.Div(
                [
                    html.Span(title, style={"fontSize": "13px", "fontWeight": "700", "color": _C_TEXT, "letterSpacing": "0.01em"}),
                    html.Span(pill_nodes, className="ms-2"),
                ],
                className="d-flex flex-wrap align-items-center gap-1",
            ),
            right_node if right_node is not None else html.Span(),
        ],
        className="d-flex justify-content-between align-items-center gap-2",
    )
    return html.Div(
        [
            top_row,
            html.Small(subtitle, style={"color": _C_MUTED, "fontSize": "11px", "lineHeight": "1.25"}, className="d-block mt-1") if subtitle else html.Span(),
        ],
        className="mb-2",
    )


def _dark_layout(
    fig: go.Figure,
    title: str = "",
    yaxis_title: str = "",
    height: int = 340,
    legend_h: bool = True,
    right_margin: int = 20,
    top_margin: Optional[int] = None,
    hovermode: str = "x unified",
    legend_bottom: Optional[bool] = None,
) -> go.Figure:
    has_title = bool(title and str(title).strip())
    n_traces = len(fig.data) if fig.data is not None else 0
    # Default multi-series legends (>=4 traces) below x-axis to guarantee 0 title/legend collisions at 1366px
    put_bottom = legend_bottom if legend_bottom is not None else (legend_h and n_traces >= 4)

    if top_margin is not None:
        t_pad = top_margin
    elif has_title and legend_h and not put_bottom:
        t_pad = 68
    elif has_title:
        t_pad = 40
    elif legend_h and not put_bottom:
        t_pad = 34
    else:
        t_pad = 14

    b_pad = 62 if (legend_h and put_bottom) else 34

    layout_kwargs: Dict[str, Any] = dict(
        title=dict(text=title, x=0.01, y=0.97, xanchor="left", font=dict(size=12.5, color=_C_TEXT)) if has_title else None,
        template="plotly_dark",
        plot_bgcolor="rgba(17,21,30,0.45)",
        paper_bgcolor="rgba(17,21,30,0.0)",
        height=height,
        margin=dict(l=52, r=right_margin, t=t_pad, b=b_pad),
        yaxis_title=yaxis_title,
        hovermode=hovermode,
        font=dict(family="Inter, Segoe UI, system-ui, sans-serif", size=10.8, color="#cfd6e3"),
    )
    if legend_h:
        if put_bottom:
            layout_kwargs["legend"] = dict(
                orientation="h",
                yanchor="top",
                y=-0.18,
                xanchor="left",
                x=0.0,
                font=dict(size=10),
                bgcolor="rgba(0,0,0,0)",
                itemsizing="constant",
            )
        else:
            layout_kwargs["legend"] = dict(
                orientation="h",
                yanchor="bottom",
                y=1.02,
                xanchor="left",
                x=0.0,
                font=dict(size=10),
                bgcolor="rgba(0,0,0,0)",
                itemsizing="constant",
            )
    else:
        layout_kwargs["showlegend"] = False
    fig.update_layout(**layout_kwargs)
    fig.update_xaxes(showgrid=True, gridcolor="rgba(255,255,255,0.05)", zeroline=False)
    fig.update_yaxes(showgrid=True, gridcolor="rgba(255,255,255,0.07)", zeroline=True, zerolinecolor="rgba(255,255,255,0.22)")
    return fig


def _add_last_callout(
    fig: go.Figure,
    x_val: Any,
    y_val: float,
    label: str,
    color: str = _C_WHITE,
    *,
    secondary_y: bool = False,
    ay: int = -18,
) -> None:
    """Attach a crisp end-of-line data-label badge on the latest point."""
    if x_val is None or pd.isna(y_val) or not np.isfinite(float(y_val)):
        return
    yref = "y2" if secondary_y else "y"
    fig.add_annotation(
        x=x_val,
        y=float(y_val),
        xref="x",
        yref=yref,
        text=f"<b>{label}</b>",
        showarrow=True,
        arrowhead=0,
        arrowwidth=1,
        arrowcolor=color,
        ax=0,
        ay=ay,
        font=dict(size=9.5, color=color, family="JetBrains Mono, Consolas, monospace"),
        bgcolor="rgba(17,21,30,0.88)",
        bordercolor=color,
        borderwidth=1,
        borderpad=2,
    )


def _match_filter_query(row: Dict[str, Any], query: str) -> bool:
    """Evaluate simple Dash DataTable filter_query ('{Col} = "Val"' or '{Col} contains "Val"') on a row."""
    if not query:
        return False
    m_eq = re.match(r'^\{([^}]+)\}\s*=\s*"([^"]*)"$', query.strip())
    if m_eq:
        col, val = m_eq.group(1), m_eq.group(2)
        return str(row.get(col, "")) == val
    m_ct = re.match(r'^\{([^}]+)\}\s+contains\s+"([^"]*)"$', query.strip(), flags=re.IGNORECASE)
    if m_ct:
        col, val = m_ct.group(1), m_ct.group(2)
        return val in str(row.get(col, ""))
    return False


def _color_token_class(color_str: str) -> Optional[str]:
    low = (color_str or "").lower()
    if any(t in low for t in ("ffd43b", "gold", "amber")):
        return "kr-cell-gold"
    if any(t in low for t in ("22d3ee", "cyan")):
        return "kr-cell-cyan"
    if any(t in low for t in ("fa5252", "ff5252", "red")):
        return "kr-cell-red"
    if any(t in low for t in ("20c997", "12b886", "green")):
        return "kr-cell-green"
    if any(t in low for t in ("8d96a8", "muted", "gray")):
        return "kr-cell-muted"
    return None


def _classify_row_tier(rule: Dict[str, Any]) -> Optional[str]:
    bg = str(rule.get("backgroundColor", "")).lower()
    fg = str(rule.get("color", "")).lower()
    fw = str(rule.get("fontWeight", ""))
    btop = str(rule.get("borderTop", ""))
    if "ffd43b" in fg and fw in ("700", "800"):
        return "memo" if bg else "flash"
    if btop or ("#1d2536" in bg and fw == "800"):
        return "total"
    if "#1a2130" in bg and fw in ("700", "800"):
        return "section"
    if "#19202f" in bg and fw in ("700", "800"):
        return "sub"
    if "fa5252" in fg and fw in ("700", "800"):
        return "alert"
    if fw in ("700", "800"):
        return "sub"
    return None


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
    *,
    grid_id: Optional[str] = None,
    compact: Optional[bool] = None,
    show_toolbar: Optional[bool] = None,
    fit_cols: Optional[bool] = None,
    pin_bottom_tiers: Tuple[str, ...] = (),
    pin_bottom_rows_count: int = 0,
) -> html.Div:
    left_set = {str(c) for c in (left_cols or [])}
    widths_map = col_widths or {}
    raw_rows = [dict(r) for r in (data or [])]

    pnl_hint_cols: set[str] = set()
    static_col_classes: Dict[str, str] = {}
    row_rules: List[Dict[str, Any]] = []

    for rule in (cond_styles or []):
        if not isinstance(rule, dict):
            continue
        cond_if = rule.get("if", {}) or {}
        col_id = cond_if.get("column_id")
        fquery = cond_if.get("filter_query")
        ridx = cond_if.get("row_index")
        color_val = str(rule.get("color", ""))
        low_clr = color_val.lower()

        if col_id and fquery and any(h in low_clr for h in ("20c997", "12b886", "fa5252", "00e676", "ff5252", "green", "red")):
            pnl_hint_cols.add(str(col_id))
            # Also highlight row tier for status alerts like Active Settlement
            if str(col_id).lower() == "status":
                row_rules.append(rule)
            continue

        if col_id and not fquery and ridx is None:
            cls_tok = _color_token_class(color_val)
            if cls_tok:
                static_col_classes[str(col_id)] = cls_tok
            continue

        if ridx == "odd" or ridx == "even":
            continue
        if ridx is not None or fquery is not None:
            row_rules.append(rule)

    # Stamp hidden _row_tier onto rows so AG Grid rowClassRules & getRowStyle render bold/tinted hierarchy!
    tier_priority = {"memo": 6, "total": 5, "section": 4, "alert": 3, "flash": 2, "sub": 1}
    for idx, r in enumerate(raw_rows):
        best_tier = str(r.get("_row_tier", "") or "")
        for rule in row_rules:
            cond_if = rule.get("if", {}) or {}
            matched = False
            if "row_index" in cond_if and isinstance(cond_if["row_index"], int):
                matched = cond_if["row_index"] == idx
            elif "filter_query" in cond_if:
                matched = _match_filter_query(r, str(cond_if["filter_query"]))
            if matched:
                tier = _classify_row_tier(rule)
                if tier and tier_priority.get(tier, 0) > tier_priority.get(best_tier, 0):
                    best_tier = tier
        if best_tier:
            r["_row_tier"] = best_tier

    # Split pinned summary rows when requested
    pinned_bottom: List[Dict[str, Any]] = []
    body_rows: List[Dict[str, Any]] = raw_rows
    if pin_bottom_rows_count > 0 and len(raw_rows) > pin_bottom_rows_count:
        body_rows = raw_rows[:-pin_bottom_rows_count]
        pinned_bottom = raw_rows[-pin_bottom_rows_count:]
    elif pin_bottom_tiers:
        body_rows = []
        for r in raw_rows:
            if r.get("_row_tier") in pin_bottom_tiers:
                pinned_bottom.append(r)
            else:
                body_rows.append(r)

    is_compact = compact if compact is not None else (len(raw_rows) <= 15)
    toolbar_on = show_toolbar if show_toolbar is not None else (not is_compact)

    col_defs: List[Dict[str, Any]] = []
    for col in columns:
        cid = str(col.get("id", ""))
        if cid.startswith("_"):
            continue
        raw_name = col.get("name", cid)
        header = " / ".join(str(x) for x in raw_name) if isinstance(raw_name, (list, tuple)) else str(raw_name)
        is_left = cid in left_set
        cdef: Dict[str, Any] = {
            "field": cid,
            "headerName": header,
            "sortable": True,
            "resizable": True,
            "filter": False if is_compact else "agTextColumnFilter",
            "floatingFilter": False,
            "suppressHeaderMenuButton": bool(is_compact),
            "tooltipField": cid,
            "wrapHeaderText": True,
            "autoHeaderHeight": True,
            "minWidth": 62 if is_compact else 80,
        }
        w_raw = widths_map.get(cid)
        if w_raw:
            digits = "".join(ch for ch in str(w_raw) if ch.isdigit())
            if digits:
                w_px = max(44, int(digits))
                cdef["width"] = w_px
                cdef["minWidth"] = w_px if fit_cols is False else (min(w_px, 165) if is_left else min(w_px, 130))
        low = f"{cid} {header}".lower()
        extra_cls = static_col_classes.get(cid, "")
        if not is_left:
            cdef["type"] = "rightAligned"
            cdef["cellClass"] = f"stitch-ag-num {extra_cls}".strip()
            cdef["headerClass"] = "ag-right-aligned-header"
            if cid in pnl_hint_cols:
                cdef["cellRenderer"] = "StitchPnlCell"
        elif any(tok in low for tok in ("status", "signal", "regime", "stance")) and not wrap:
            cdef["cellRenderer"] = "StitchStatusPill"
        elif extra_cls:
            cdef["cellClass"] = extra_cls
        if wrap and is_left:
            cdef["wrapText"] = True
            cdef["autoHeight"] = True
        col_defs.append(cdef)

    use_auto = True
    height_px = 380
    if max_height:
        digits = "".join(ch for ch in str(max_height) if ch.isdigit())
        if digits:
            height_px = max(240, int(digits))
            use_auto = len(body_rows) <= 12 and not fixed_header
    elif len(body_rows) > 18:
        use_auto = False
        height_px = 420

    grid_opts: Dict[str, Any] = {"headerHeight": 34}
    if not wrap:
        grid_opts["rowHeight"] = 27 if is_compact else 29

    # Never paginate BPM6 or moderate accounting statements (keeps MEMO & CHECK visible on 1 sheet)
    use_pagination = len(body_rows) > 40

    use_fit = fit_cols if fit_cols is not None else (len(col_defs) <= 9)

    return create_ag_grid(
        body_rows,
        id=grid_id,
        column_defs=col_defs,
        auto_height=use_auto,
        height=height_px,
        pagination=use_pagination,
        page_size=40,
        floating_filter=False,
        quick_filter=(not is_compact) and len(body_rows) > 20,
        show_toolbar=toolbar_on,
        csv_filename="korea_flows_table.csv",
        fit_columns=use_fit,
        column_size="sizeToFit" if use_fit else "responsiveSizeToFit",
        dash_grid_options=grid_opts,
        row_class_rules=_ROW_CLASS_RULES,
        get_row_style=_ROW_STYLE_CONDITIONS,
        pinned_bottom_rows=pinned_bottom if pinned_bottom else None,
        suppress_filter=is_compact,
        wrap_header=True,
        class_name="kr-grid-compact" if is_compact else "",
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


def _unit_label(agg_mode: str, unit_bn: bool = True) -> str:
    if agg_mode == "Z3Y":
        return "σ (3Y Z-Score)"
    return "USD Bn" if unit_bn else "Mio USD"


def _scale_for_display(df: pd.DataFrame, agg_mode: str) -> pd.DataFrame:
    """Scale Mio USD series to USD Bn for charts unless 3Y Z-Score mode is active."""
    if df is None or df.empty or agg_mode == "Z3Y":
        return df
    return df / 1000.0


def _card_panel(children: Any, class_name: str = "mb-2") -> dbc.Card:
    return dbc.Card(
        dbc.CardBody(children, className="p-2 px-3"),
        className=class_name,
        style={
            "backgroundColor": "#131722",
            "border": f"1px solid {_C_BORDER}",
            "borderRadius": "8px",
        },
    )


def _sign_mult(fx_sign: int, sign_mode: str) -> int:
    return fx_sign if sign_mode == "fx" else 1


def _sparkline_svg_uri(values: List[float], color: str, width: int = 66, height: int = 22) -> str:
    """Render an ultra-fast (<0.1ms) retina SVG micro-sparkline data URI with zero-line & end dot."""
    clean = [float(v) for v in values if v is not None and pd.notna(v) and np.isfinite(float(v))]
    if len(clean) < 2:
        return ""
    lo, hi = min(clean), max(clean)
    if lo > 0:
        lo = 0.0
    if hi < 0:
        hi = 0.0
    span = (hi - lo) if (hi - lo) > 1e-9 else 1.0
    pad_x, pad_y = 2.0, 2.5
    inner_w = width - 2 * pad_x
    inner_h = height - 2 * pad_y
    pts: List[Tuple[float, float]] = []
    n = len(clean)
    for i, v in enumerate(clean):
        x = pad_x + (inner_w * i / (n - 1))
        y = pad_y + inner_h * (1.0 - (v - lo) / span)
        pts.append((x, y))
    y_zero = pad_y + inner_h * (1.0 - (0.0 - lo) / span)
    poly = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    area = f"{pts[0][0]:.1f},{y_zero:.1f} {poly} {pts[-1][0]:.1f},{y_zero:.1f}"
    lx, ly = pts[-1]
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">'
        f'<line x1="{pad_x:.1f}" y1="{y_zero:.1f}" x2="{width - pad_x:.1f}" y2="{y_zero:.1f}" '
        f'stroke="rgba(255,255,255,0.16)" stroke-width="0.8" stroke-dasharray="2,2"/>'
        f'<polygon points="{area}" fill="{color}" fill-opacity="0.14"/>'
        f'<polyline points="{poly}" fill="none" stroke="{color}" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>'
        f'<circle cx="{lx:.1f}" cy="{ly:.1f}" r="2.2" fill="{color}"/>'
        f"</svg>"
    )
    return "data:image/svg+xml;utf8," + quote(svg)


def _series_z3y_and_spark(enr: pd.DataFrame, col: str, sign: float = 1.0) -> Tuple[Optional[float], List[float]]:
    """Compute trailing 3Y Z-score and 12M sparkline array for a KPI metric."""
    if enr is None or enr.empty or col not in enr.columns:
        return None, []
    s = pd.to_numeric(enr[col], errors="coerce").dropna() * sign
    if s.empty:
        return None, []
    spark = (s.tail(12) / 1000.0).tolist()
    s36 = s.tail(36)
    if len(s36) < 12:
        return None, spark
    std = float(s36.std(ddof=0))
    z = (float(s.iloc[-1]) - float(s36.mean())) / std if std > 1e-6 else None
    return z, spark


def build_desk_brief_markdown(
    market_quotes: List[Dict[str, Any]],
    bpm6_piv: pd.DataFrame,
    reserves_df: pd.DataFrame,
    customs_flash_df: Optional[pd.DataFrame] = None,
    etf_div_df: Optional[pd.DataFrame] = None,
    *,
    agg_mode: str = "M",
    exporter_conv: float = 50.0,
    nps_swap: float = 35.0,
    res_hedge: float = 70.0,
    fgn_hedge: float = 85.0,
    as_of: Optional[Any] = None,
) -> str:
    """Build a crisp institutional 5-bullet Bloomberg-chat / email desk brief."""
    cm = calculate_fx_clearing_model(
        bpm6_piv,
        exporter_conv_pct=exporter_conv,
        nps_swap_share_pct=nps_swap,
        res_debt_hedge_pct=res_hedge,
        fgn_bond_hedge_pct=fgn_hedge,
        agg_mode=agg_mode if agg_mode in ("M", "3M", "12M") else "M",
    )
    as_of_lbl = pd.Timestamp(as_of).strftime("%Y-%m-%d") if as_of is not None else "Latest Live"
    q_map = {q.get("label", ""): q for q in (market_quotes or [])}
    fx_q = q_map.get("USD/KRW")
    ndf1_q = q_map.get("1M NDF")
    kospi_q = q_map.get("KOSPI")
    lines = [f"**Korea FX Macro Flows Brief (As-Of: {as_of_lbl})**"]
    if cm.get("available"):
        ca_b = cm["ca_mn"] / 1000.0
        basic_b = cm["basic_balance_mn"] / 1000.0
        broad_b = cm["broad_basic_balance_mn"] / 1000.0
        spot_b = cm["net_spot_fx_mn"] / 1000.0
        res_pi_b = -cm["pi_asset_raw_mn"] / 1000.0
        fgn_pi_b = cm["pi_liab_raw_mn"] / 1000.0
        lines.append(
            f"- **Closed BoP ({cm['period_label']}):** CA {fmt_usd_b(ca_b, True)} | Basic {fmt_usd_b(basic_b, True)} | Broad Basic {fmt_usd_b(broad_b, True)} (Resid {cm['bpm6_residual_mn']:.1f}M)"
        )
        lines.append(
            f"- **Spot FX Clearing ({int(exporter_conv)}% Conv / {int(nps_swap)}% NPS Swap):** {fmt_usd_b(spot_b, True)} ({cm['bias']}) — Net Res PI {fmt_usd_b(res_pi_b, True)}, Net Fgn PI {fmt_usd_b(fgn_pi_b, True)} (±10% Conv = ±${abs(ca_b) * 0.10:,.1f}B/mo)"
        )
    if reserves_df is not None and not reserves_df.empty:
        r_last = reserves_df.iloc[-1]
        r_prev = reserves_df.iloc[-2] if len(reserves_df) > 1 else None
        r_bn = float(r_last["total_usd_mn"]) / 1000.0
        r_mom = (float(r_last["total_usd_mn"]) - float(r_prev["total_usd_mn"])) / 1000.0 if r_prev is not None else 0.0
        r_dt = pd.to_datetime(r_last["report_date"]).strftime("%Y-%m")
        lines.append(f"- **Official Reserves ({r_dt}):** ${r_bn:,.1f}B ({r_mom:+.1f}B MoM)")
    if customs_flash_df is not None and not customs_flash_df.empty:
        cf = customs_flash_df.sort_values("report_date").tail(2)
        parts = [
            f"{r.get('period', '')} ({r.get('period_type', '')}) {fmt_usd_b(float(r['trade_balance_usd_mn']) / 1000.0, True)}"
            for _, r in cf.iterrows()
            if pd.notna(r.get("trade_balance_usd_mn"))
        ]
        if parts:
            lines.append(f"- **Customs Flash:** {' · '.join(parts)}")
    if etf_div_df is not None and not etf_div_df.empty:
        es = summarize_korea_etf_dividends(etf_div_df, ref_date=as_of)
        if es.get("available") and float(es.get("focus_outflow_usd_mn", 0.0)) > 0:
            lines.append(
                f"- **Offshore ETF Dividends ({es['focus_status'].upper()}):** -${float(es['focus_outflow_usd_mn'])/1000.0:,.2f}B ({es['active_window_label']}; Top: {es['top_active_fund']})"
            )
    mkt_bits = []
    if fx_q and fx_q.get("value") is not None:
        dt_bit = f" [{fx_q['as_of_date']}]" if fx_q.get("as_of_date") else ""
        mkt_bits.append(f"USD/KRW {fx_q['value']:,.2f}{dt_bit}")
    if ndf1_q and ndf1_q.get("value") is not None:
        note_bit = f" ({ndf1_q['note']})" if ndf1_q.get("note") else ""
        mkt_bits.append(f"1M NDF {ndf1_q['value']:,.2f}{note_bit}")
    if kospi_q and kospi_q.get("value") is not None:
        mkt_bits.append(f"KOSPI {kospi_q['value']:,.2f}")
    if mkt_bits:
        lines.append(f"- **Market Tape:** {' | '.join(mkt_bits)}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Top Single-Line Market Tape + Macro Regime Strip + Sparkline KPI Ribbon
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
    customs_flash_df: Optional[pd.DataFrame] = None,
    etf_div_df: Optional[pd.DataFrame] = None,
    as_of: Optional[Any] = None,
) -> html.Div:
    # 1. Single-line live terminal quote strip (FX Reserves moved to Regime Strip to prevent 2nd-line wrap!)
    chips = []
    for q in market_quotes:
        val = q.get("value")
        delta = q.get("delta")
        suffix = q.get("suffix", "")
        note = q.get("note", "")
        q_dt = q.get("as_of_date", "")
        is_stale = bool(q.get("is_stale", False))
        val_txt = f"{val:,.2f}{suffix}" if val is not None else "N/A"
        if delta is not None:
            d_clr = _C_GREEN if delta >= 0 else _C_RED
            d_txt = f"{delta:+,.2f}{suffix}"
        else:
            d_clr = _C_MUTED
            d_txt = ""
        dt_node = (
            html.Span(
                f" {q_dt}",
                title=f"Quote date: {q.get('as_of_iso', q_dt)}" + (" (lagging tape)" if is_stale else ""),
                style={
                    "fontSize": "9px",
                    "color": _C_GOLD if is_stale else "#6c7689",
                    "fontWeight": "700" if is_stale else "500",
                    "marginLeft": "4px",
                },
            )
            if q_dt
            else html.Span()
        )
        chips.append(
            html.Div(
                [
                    html.Span(q["label"], style={"fontSize": "9.5px", "color": _C_MUTED, "fontWeight": "700", "letterSpacing": "0.03em"}),
                    html.Span(val_txt, className="ms-1", style={"fontSize": "11.5px", "color": _C_TEXT, "fontWeight": "700", "fontFamily": "JetBrains Mono, Consolas, monospace"}),
                    html.Span(f" {d_txt}", style={"fontSize": "10px", "color": d_clr, "fontFamily": "JetBrains Mono, Consolas, monospace"}) if d_txt else html.Span(),
                    html.Span(f" ({note})", style={"fontSize": "9.5px", "color": _C_GOLD, "fontFamily": "JetBrains Mono, Consolas, monospace"}) if note else html.Span(),
                    dt_node,
                ],
                style={
                    "backgroundColor": "#151a26",
                    "border": f"1px solid {'rgba(255,212,59,0.38)' if is_stale else _C_BORDER}",
                    "borderRadius": "5px",
                    "padding": "3px 8px",
                    "whiteSpace": "nowrap",
                    "flexShrink": "0",
                },
            )
        )

    tape = html.Div(chips, className="kr-tape-strip mb-1")

    # 2. Compute Clearing Model + Enriched Sparklines & 3Y Z-Scores
    enr = enrich_bpm6_aggregates(bpm6_piv) if (bpm6_piv is not None and not bpm6_piv.empty) else pd.DataFrame()
    cm = calculate_fx_clearing_model(
        bpm6_piv,
        exporter_conv_pct=exporter_conv,
        nps_swap_share_pct=nps_swap,
        res_debt_hedge_pct=res_hedge,
        fgn_bond_hedge_pct=fgn_hedge,
        agg_mode=agg_mode if agg_mode in ("M", "3M", "12M") else "M",
    )

    # 3. Auto-Synthesized Executive Macro Regime Strip (The "So What?" Layer)
    res_bit = ""
    if reserves_df is not None and not reserves_df.empty:
        r_last = reserves_df.iloc[-1]
        r_prev = reserves_df.iloc[-2] if len(reserves_df) > 1 else None
        r_bn = float(r_last["total_usd_mn"]) / 1000.0
        r_mom = (float(r_last["total_usd_mn"]) - float(r_prev["total_usd_mn"])) / 1000.0 if r_prev is not None else None
        r_dt = pd.to_datetime(r_last["report_date"]).strftime("%y-%m")
        mom_s = f" ({r_mom:+.1f}B)" if r_mom is not None else ""
        res_bit = f" · Reserves ({r_dt}) ${r_bn:,.1f}B{mom_s}"

    flash_bit = ""
    if customs_flash_df is not None and not customs_flash_df.empty:
        cf_last = customs_flash_df.sort_values("report_date").iloc[-1]
        bal_f = pd.to_numeric(cf_last.get("trade_balance_usd_mn"), errors="coerce")
        if pd.notna(bal_f):
            flash_bit = f" · KCS {cf_last.get('period_type', '')} {fmt_usd_b(float(bal_f)/1000.0, True)}"

    etf_bit = ""
    if etf_div_df is not None and not etf_div_df.empty:
        es = summarize_korea_etf_dividends(etf_div_df, ref_date=as_of)
        if es.get("available") and float(es.get("focus_outflow_usd_mn", 0.0)) > 0:
            tag_e = "Active" if es["focus_status"] == "active" else ("Upcoming" if es["focus_status"] == "upcoming" else "Settled")
            etf_bit = f" · ETF Div ({tag_e}) -${float(es['focus_outflow_usd_mn'])/1000.0:,.2f}B"

    if cm.get("available"):
        ca_b = cm["ca_mn"] / 1000.0
        spot_b = cm["net_spot_fx_mn"] / 1000.0
        conv_b = ca_b * (exporter_conv / 100.0)
        ret_b = ca_b - conv_b
        pi_net_b = cm["pi_fx_mn"] / 1000.0
        sens_10 = abs(ca_b) * 0.10
        if spot_b > 1.0:
            reg_lbl, reg_clr = "SPOT SURPLUS (+KRW)", "final"
        elif spot_b < -1.0:
            reg_lbl, reg_clr = "SPOT DEFICIT (−KRW)", "warn"
        else:
            reg_lbl, reg_clr = "SPOT BALANCED", "flash"
        regime_text = (
            f"{cm['latest_date'][:7]} CA {fmt_usd_b(ca_b, True)} vs {int(round(100 - exporter_conv))}% retention (-${abs(ret_b):,.1f}B) "
            f"& Net PI ({fmt_usd_b(pi_net_b, True)}) → Spot Clearing {fmt_usd_b(spot_b, True)} "
            f"(±10% Conv = ±${sens_10:,.1f}B/mo){flash_bit}{etf_bit}{res_bit}"
        )
    else:
        reg_lbl, reg_clr = "PIT SNAPSHOT", "secondary"
        regime_text = f"No closed BPM6 release on or before cutoff{flash_bit}{res_bit}"

    regime_strip = html.Div(
        [
            html.Div(
                [
                    _badge(reg_lbl, reg_clr),
                    html.Span(
                        regime_text,
                        style={
                            "fontSize": "11px",
                            "color": "#d6dce8",
                            "fontFamily": "JetBrains Mono, Consolas, monospace",
                            "whiteSpace": "nowrap",
                            "overflow": "hidden",
                            "textOverflow": "ellipsis",
                        },
                    ),
                ],
                className="d-flex align-items-center gap-1",
                style={"minWidth": "0", "flex": "1 1 auto", "overflow": "hidden"},
            ),
        ],
        id="kr-regime-strip",
        className="kr-regime-strip d-flex align-items-center justify-content-between gap-2 mb-2",
    )

    # 4. Compact Signal-Dense 6-Card KPI Ribbon (Inline 12M Sparklines + 3Y Z-Score Pills)
    def _kpi(
        title: str,
        big_val: str,
        color: str,
        sub1: str,
        *,
        z_score: Optional[float] = None,
        spark_vals: Optional[List[float]] = None,
        badge_pair: Optional[tuple[str, str]] = None,
        highlight: bool = False,
    ) -> dbc.Col:
        if z_score is not None and np.isfinite(z_score):
            z_clr = "final" if z_score >= 1.0 else ("warn" if z_score <= -1.0 else "secondary")
            right_badge = _badge(f"{z_score:+.1f}σ", z_clr)
        elif badge_pair:
            right_badge = _badge(badge_pair[0], badge_pair[1])
        else:
            right_badge = html.Span()

        spark_uri = _sparkline_svg_uri(spark_vals or [], color) if spark_vals else ""
        spark_node = (
            html.Img(src=spark_uri, alt="", style={"width": "64px", "height": "22px", "display": "block", "flexShrink": "0"})
            if spark_uri
            else html.Span()
        )
        card_style: Dict[str, Any] = {}
        if highlight:
            card_style["borderLeftColor"] = color
        return dbc.Col(
            dbc.Card(
                dbc.CardBody(
                    [
                        html.Div(
                            [
                                html.Small(
                                    title,
                                    style={
                                        "fontSize": "9.5px",
                                        "color": _C_TEXT if highlight else _C_MUTED,
                                        "fontWeight": "700",
                                        "textTransform": "uppercase",
                                        "letterSpacing": "0.035em",
                                        "whiteSpace": "nowrap",
                                    },
                                ),
                                right_badge,
                            ],
                            className="d-flex justify-content-between align-items-center",
                        ),
                        html.Div(
                            [
                                html.Div(
                                    big_val,
                                    style={
                                        "fontSize": "18px",
                                        "fontWeight": "800",
                                        "color": color,
                                        "fontFamily": "JetBrains Mono, Consolas, monospace",
                                        "lineHeight": "1.15",
                                        "fontVariantNumeric": "tabular-nums",
                                        "whiteSpace": "nowrap",
                                    },
                                ),
                                spark_node,
                            ],
                            className="d-flex justify-content-between align-items-center my-1",
                        ),
                        html.Div(
                            sub1,
                            style={
                                "fontSize": "10px",
                                "color": "#b0b8c9",
                                "whiteSpace": "nowrap",
                                "overflow": "hidden",
                                "textOverflow": "ellipsis",
                            },
                            title=sub1,
                        ),
                    ],
                    className="py-1 px-2",
                ),
                className="kr-kpi-card kr-kpi-card-highlight" if highlight else "kr-kpi-card",
                style=card_style,
            ),
            xs=12, sm=6, md=4, xl=2,
        )

    if cm.get("available"):
        ca_b = cm["ca_mn"] / 1000.0
        basic_b = cm["basic_balance_mn"] / 1000.0
        broad_b = cm["broad_basic_balance_mn"] / 1000.0
        res_pi_b = -cm["pi_asset_raw_mn"] / 1000.0  # negative = USD outflow
        fgn_pi_b = cm["pi_liab_raw_mn"] / 1000.0    # positive = USD inflow
        spot_b = cm["net_spot_fx_mn"] / 1000.0
        conv_b = ca_b * (exporter_conv / 100.0)

        z_ca, sp_ca = _series_z3y_and_spark(enr, "ca", 1.0)
        z_bas, sp_bas = _series_z3y_and_spark(enr, "basic_balance", 1.0)
        z_brd, sp_brd = _series_z3y_and_spark(enr, "broad_basic_balance", 1.0)
        z_rpi, sp_rpi = _series_z3y_and_spark(enr, "pi_asset", -1.0)
        z_fpi, sp_fpi = _series_z3y_and_spark(enr, "pi_liab", 1.0)
        # Approximate 12M spot-clearing sparkline for Card 6
        sp_spot: List[float] = []
        if not enr.empty and {"ca", "pi_asset", "pi_liab"}.issubset(enr.columns):
            tail_e = enr.tail(12)
            spot_s = (
                tail_e["ca"] * (exporter_conv / 100.0)
                - tail_e["pi_asset"] * (1.0 - 0.35 * (nps_swap / 100.0))
                + tail_e["pi_liab"] * 0.65
            ) / 1000.0
            sp_spot = spot_s.tolist()

        cards = [
            _kpi(
                "Current Account",
                fmt_usd_b(ca_b, signed=True),
                _C_GREEN if ca_b >= 0 else _C_RED,
                f"{int(round(exporter_conv))}% conv {fmt_usd_b(conv_b, True)} · 12M {fmt_usd_b(cm['ca_12m_bn'], True)}",
                z_score=z_ca,
                spark_vals=sp_ca,
            ),
            _kpi(
                "Basic Balance",
                fmt_usd_b(basic_b, signed=True),
                _C_GREEN if basic_b >= 0 else _C_RED,
                f"FDI {fmt_usd_b(cm['fdi_fx_mn']/1000.0, True)} · 12M {fmt_usd_b(cm['basic_12m_bn'], True)}",
                z_score=z_bas,
                spark_vals=sp_bas,
            ),
            _kpi(
                "Broad Basic",
                fmt_usd_b(broad_b, signed=True),
                _C_CYAN if broad_b >= 0 else _C_RED,
                f"Net PI {fmt_usd_b(cm['pi_fx_mn']/1000.0, True)} · 12M {fmt_usd_b(cm['broad_12m_bn'], True)}",
                z_score=z_brd,
                spark_vals=sp_brd,
            ),
            _kpi(
                "Net Resident PI",
                fmt_usd_b(res_pi_b, signed=True),
                _C_ORANGE if res_pi_b < 0 else _C_GREEN,
                f"NPS {fmt_usd_b(cm['nps_raw_mn']/1000.0)} · HH {fmt_usd_b(cm['hh_raw_mn']/1000.0)} · OFC {fmt_usd_b(cm['other_inst_raw_mn']/1000.0)}",
                z_score=z_rpi,
                spark_vals=sp_rpi,
            ),
            _kpi(
                "Net Foreign PI",
                fmt_usd_b(fgn_pi_b, signed=True),
                _C_GREEN if fgn_pi_b >= 0 else _C_RED,
                f"Eq {fmt_usd_b(cm['pi_l_eq_mn']/1000.0, True)} · Debt {fmt_usd_b(cm['pi_l_debt_mn']/1000.0, True)}",
                z_score=z_fpi,
                spark_vals=sp_fpi,
            ),
            _kpi(
                "Spot FX Clearing",
                fmt_usd_b(spot_b, signed=True),
                _C_GREEN if spot_b >= 0 else _C_RED,
                f"Conv {fmt_usd_b(conv_b, True)} · Net PI {fmt_usd_b(cm['pi_fx_mn']/1000.0, True)} · Res {cm['bpm6_residual_mn']:.1f}",
                badge_pair=("SPOT", "final" if spot_b >= 0 else "warn"),
                spark_vals=sp_spot,
                highlight=True,
            ),
        ]
    elif legacy_pressure is not None:
        cards = [
            _kpi("Exporter USD Supply", fmt_usd_b(legacy_pressure["exporter_usd_supply_monthly_bn"], signed=True), _C_GREEN,
                 f"50% of {fmt_usd_b(legacy_pressure['latest_ca_monthly_bn'])} CA · {legacy_pressure['latest_ca_period']}"),
            _kpi("Net NPS PI", fmt_usd_b(-legacy_pressure["nps_demand_monthly_bn"], signed=True), _C_ORANGE,
                 f"Eq {fmt_usd_b(legacy_pressure['nps_equity_bn'])} · Debt {fmt_usd_b(legacy_pressure['nps_debt_bn'])}"),
            _kpi("Net Household PI", fmt_usd_b(-legacy_pressure["household_demand_monthly_bn"], signed=True), _C_CORAL,
                 f"Eq {fmt_usd_b(legacy_pressure['household_equity_bn'])} · Debt {fmt_usd_b(legacy_pressure['household_debt_bn'])}"),
            _kpi("Net BoP Marginal", fmt_usd_b(legacy_pressure["net_bop_marginal_flow_bn"], signed=True), _C_CYAN,
                 legacy_pressure["krw_pressure_bias"], highlight=True),
        ]
    else:
        cards = [
            _kpi("BoP Snapshot", "N/A", _C_MUTED, "No closed BPM6 release on or before cutoff", badge_pair=("PIT", "secondary")),
        ]

    return html.Div([tape, regime_strip, dbc.Row(cards, className="g-2")])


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
    t12_mn = float(s.get("trailing_12m_outflow_usd_mn", ytd_mn))
    latest_dec_yr = s.get("latest_dec_year")
    dec_curr = float(s.get("latest_dec_usd_mn", s["dec_current_yr_usd_mn"]))
    dec_prev = float(s.get("prior_dec_usd_mn", s["dec_prev_yr_usd_mn"]))
    yoy_mult = (dec_curr / dec_prev) if dec_prev > 0 else float("nan")
    dec_yr_lbl = f"Dec {int(latest_dec_yr)}" if latest_dec_yr is not None else "Dec"
    annual_big_val = f"-${ytd_mn / 1000.0:,.2f}B YTD" if ytd_mn > 0 else f"-${t12_mn / 1000.0:,.2f}B T12M"
    annual_title = "YTD / Dec Wave YoY" if ytd_mn > 0 else "T12M / Latest Dec YoY"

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
                        html.Small(lbl, style={"fontSize": "9.5px", "color": _C_MUTED, "fontWeight": "700", "textTransform": "uppercase"}),
                        _badge(b_txt, b_clr),
                    ], className="d-flex justify-content-between align-items-center mb-1"),
                    html.Div(val, style={"fontSize": "17px", "fontWeight": "800", "color": clr, "fontFamily": "JetBrains Mono, Consolas, monospace"}),
                    html.Small(sub, style={"fontSize": "10px", "color": "#b8c0d0"}),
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
            "RIC short/long-term capital gains drive wave surge",
            _C_GOLD,
            "DIST MIX",
            "flash",
        ),
        _kcard(
            annual_title,
            annual_big_val,
            (f"{dec_yr_lbl}: -${dec_curr/1000.0:,.2f}B vs -${dec_prev/1000.0:,.2f}B ({yoy_mult:.1f}× YoY)" if np.isfinite(yoy_mult) else f"{dec_yr_lbl}: -${dec_curr/1000.0:,.2f}B"),
            _C_PINK,
            "DEC WAVE",
            "model",
        ),
    ], className="g-2 mb-2")

    # Chart 1: Monthly Stacked Offshore ETF Dividend & Cap-Gain Outflows (USD Bn, FX Sign: negative = USD outflow)
    fig_m = go.Figure()
    m_df = s["monthly_df"]
    if isinstance(m_df, pd.DataFrame) and not m_df.empty:
        m_vis = _filter_horizon(m_df, horizon if horizon != "YTD" else "3Y", "report_date")
        fig_m.add_trace(go.Bar(
            x=m_vis["report_date"], y=-m_vis["direct_income_mn"] / 1000.0,
            name="Direct Korea — Income", marker_color=_C_ORANGE,
            hovertemplate="%{x|%Y-%m}<br>Direct Income: $%{y:+,.2f}B<extra></extra>",
        ))
        fig_m.add_trace(go.Bar(
            x=m_vis["report_date"], y=-m_vis["direct_capgain_mn"] / 1000.0,
            name="Direct Korea — Cap Gain", marker_color=_C_CRIMSON,
            hovertemplate="%{x|%Y-%m}<br>Direct Cap Gain: $%{y:+,.2f}B<extra></extra>",
        ))
        fig_m.add_trace(go.Bar(
            x=m_vis["report_date"], y=-m_vis["em_slice_mn"] / 1000.0,
            name="EM/Asia — Korea Slice", marker_color=_C_PLUM,
            hovertemplate="%{x|%Y-%m}<br>EM/Asia Slice: $%{y:+,.2f}B<extra></extra>",
        ))
    fig_m.update_layout(barmode="relative")
    _dark_layout(
        fig_m,
        "",
        yaxis_title="FX Outflow (USD Bn)",
        height=295,
        legend_h=True,
        legend_bottom=False,
    )

    # Chart 2: Annual Comparison (Income vs Cap Gain, USD Bn)
    fig_y = go.Figure()
    a_df = s["annual_df"]
    if isinstance(a_df, pd.DataFrame) and not a_df.empty:
        yrs = [f"FY{int(y)}" for y in a_df["year"]]
        fig_y.add_trace(go.Bar(
            x=yrs, y=-a_df["income_mn"] / 1000.0,
            name="Regular Income Dividends", marker_color=_C_ORANGE,
            text=[f"-${v/1000.0:.2f}B" if v > 80 else "" for v in a_df["income_mn"]],
            textposition="inside",
        ))
        fig_y.add_trace(go.Bar(
            x=yrs, y=-a_df["capgain_mn"] / 1000.0,
            name="RIC Capital-Gain Distributions", marker_color=_C_CRIMSON,
            text=[f"-${v/1000.0:.2f}B" if v > 80 else "" for v in a_df["capgain_mn"]],
            textposition="inside",
        ))
    fig_y.update_layout(barmode="relative")
    _dark_layout(
        fig_y,
        "",
        yaxis_title="USD Bn (− = Outflow)",
        height=295,
        legend_h=True,
        legend_bottom=False,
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
                "Gross ($M)": f"${float(r['gross_fund_outflow_usd_mn']):,.1f}M",
                "Korea FX Outflow ($M)": f"-${float(r['korea_outflow_usd_mn']):,.1f}M",
            })

    led_tbl = _styled_table(
        tbl_rows,
        [{"name": k, "id": k} for k in tbl_rows[0].keys()] if tbl_rows else [],
        left_cols=["Status", "ETF", "Bucket", "Ex-Date", "Pay-Date", "Dist Type"],
        cond_styles=[
            {"if": {"filter_query": '{Status} = "Active Settlement"', "column_id": "Status"}, "color": _C_RED, "fontWeight": "800"},
            {"if": {"filter_query": '{Status} = "Upcoming (Declared)"', "column_id": "Status"}, "color": _C_GOLD, "fontWeight": "800"},
            {"if": {"filter_query": '{Status} = "Settled (≤30d)"'}, "backgroundColor": "#19202f", "fontWeight": "700"},
            {"if": {"column_id": "Korea FX Outflow ($M)"}, "color": _C_RED, "fontWeight": "700"},
        ],
        max_height="340px",
        compact=True,
        show_toolbar=True,
        col_widths={
            "Status": "126px",
            "ETF": "58px",
            "Bucket": "108px",
            "KR Wt": "58px",
            "Ex-Date": "88px",
            "Pay-Date": "88px",
            "Dist Type": "134px",
            "Div/Sh ($)": "80px",
            "Shares (M)": "80px",
            "Gross ($M)": "96px",
            "Korea FX Outflow ($M)": "130px",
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
                ], className="g-2 mb-2"),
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
    etf_banner = _build_etf_dividend_alert_banner(etf_div_df, ref_date=as_of)
    if bpm6_piv.empty:
        pit_card = _build_overview_pit_card(pit_datasets, as_of, usdkrw_spot, horizon)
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
        "",
        yaxis_title="USD Billions (+ = +KRW)",
        height=330,
        legend_h=False,
        top_margin=22,
        hovermode="closest",
    )
    fig_wf.update_xaxes(tickangle=-22)

    # 2. 12M Rolling BoP Decomposition vs USDKRW (Inverted RHS, Legend Below Plot -> Zero 1366px Overlap!)
    roll12 = enr[["ca", "fdi_fx", "pi_fx", "deriv_fx", "oi_fx", "broad_basic_balance"]].rolling(12, min_periods=12).sum().dropna() / 1000.0
    roll12["other_deriv"] = roll12["deriv_fx"] + roll12["oi_fx"]
    roll_vis = _filter_horizon(roll12, horizon if horizon != "YTD" else "2Y")

    fig_fx = make_subplots(specs=[[{"secondary_y": True}]])
    if not roll_vis.empty:
        fig_fx.add_trace(go.Bar(x=roll_vis.index, y=roll_vis["ca"], name="Current Acct", marker_color=_C_GREEN, opacity=0.88), secondary_y=False)
        fig_fx.add_trace(go.Bar(x=roll_vis.index, y=roll_vis["fdi_fx"], name="Net FDI", marker_color=_C_ORANGE, opacity=0.85), secondary_y=False)
        fig_fx.add_trace(go.Bar(x=roll_vis.index, y=roll_vis["pi_fx"], name="Net Portfolio", marker_color=_C_CORAL, opacity=0.85), secondary_y=False)
        fig_fx.add_trace(go.Bar(x=roll_vis.index, y=roll_vis["other_deriv"], name="Other+Deriv", marker_color=_C_PLUM, opacity=0.72), secondary_y=False)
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
                        name="USD/KRW (RHS inv)",
                        mode="lines+markers",
                        marker=dict(size=3.5),
                        line=dict(color=_C_WHITE, width=2.2),
                    ),
                    secondary_y=True,
                )
                _add_last_callout(
                    fig_fx,
                    fx_sub["report_date"].iloc[-1],
                    float(fx_sub["usdkrw"].iloc[-1]),
                    f"{float(fx_sub['usdkrw'].iloc[-1]):,.0f}",
                    color=_C_WHITE,
                    secondary_y=True,
                    ay=-16,
                )
    fig_fx.update_layout(barmode="relative")
    _dark_layout(
        fig_fx,
        "",
        yaxis_title="12M Rolling (USD Bn)",
        height=330,
        legend_h=True,
        legend_bottom=True,
        right_margin=54,
        top_margin=16,
    )
    fig_fx.update_yaxes(title_text="USD/KRW (Inv.)", autorange="reversed", showgrid=False, secondary_y=True)

    # 3. Interactive Spot-Clearing Pass-Through Decomposition Table (Pinned Bold Total, Zero Clipping!)
    spot_rows = []
    tot_raw = 0.0
    tot_spot = 0.0
    for c in cm["components"]:
        tot_raw += c["raw_fx_mn"]
        tot_spot += c["spot_fx_mn"]
        spot_rows.append({
            "Pillar": c["pillar"],
            "Raw Flow ($M)": fmt_mn(c["raw_fx_mn"], signed=True),
            "Pass-Through": f"{int(round(c['pass_through_pct']))}%",
            "Est. Spot ($M)": fmt_mn(c["spot_fx_mn"], signed=True),
            "Est. Spot ($B)": fmt_usd_b(c["spot_fx_mn"] / 1000.0, signed=True),
            "FX Clearing Channel / Mechanics": c["channel"],
        })
    spot_rows.append({
        "Pillar": "TOTAL SPOT-CLEARING BALANCE",
        "Raw Flow ($M)": fmt_mn(tot_raw, signed=True),
        "Pass-Through": "--",
        "Est. Spot ($M)": fmt_mn(tot_spot, signed=True),
        "Est. Spot ($B)": fmt_usd_b(tot_spot / 1000.0, signed=True),
        "FX Clearing Channel / Mechanics": cm["bias"],
    })
    spot_tbl = _styled_table(
        spot_rows,
        [{"name": k, "id": k} for k in spot_rows[0].keys()],
        left_cols=["Pillar", "FX Clearing Channel / Mechanics"],
        wrap=True,
        compact=True,
        show_toolbar=False,
        pin_bottom_rows_count=1,
        col_widths={
            "Pillar": "240px",
            "Raw Flow ($M)": "118px",
            "Pass-Through": "104px",
            "Est. Spot ($M)": "118px",
            "Est. Spot ($B)": "112px",
            "FX Clearing Channel / Mechanics": "340px",
        },
        cond_styles=[
            {"if": {"filter_query": '{Pillar} = "TOTAL SPOT-CLEARING BALANCE"'}, "backgroundColor": "#1d2536", "fontWeight": "800", "color": _C_CYAN, "borderTop": f"2px solid {_C_BLUE}"},
            {"if": {"column_id": "Est. Spot ($B)", "filter_query": '{Est. Spot ($B)} contains "+"'}, "color": _C_GREEN, "fontWeight": "700"},
            {"if": {"column_id": "Est. Spot ($B)", "filter_query": '{Est. Spot ($B)} contains "-"'}, "color": _C_RED, "fontWeight": "700"},
        ],
    )

    # 4. Complete Closed IMF BPM6 Hierarchical Statement Table (All 30 Rows on 1 Sheet + Pinned MEMO/CHECK!)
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
        mult = 1 if code in ("DERIVED", "CHECK") else _sign_mult(fx_s, sign_mode)
        prefix = ("\u00A0" * (indent * 2) + ("└ " if indent >= 2 else "• " if indent == 1 else ""))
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

    stmt_col_widths: Dict[str, str] = {"Account (IMF BPM6)": "296px", "ECOS Code": "102px", "12M Sum": "92px", "3Y Z": "68px"}
    for c_spec in stmt_cols:
        cid = str(c_spec["id"])
        if cid not in stmt_col_widths:
            stmt_col_widths[cid] = "86px"

    stmt_tbl = _styled_table(
        stmt_rows,
        stmt_cols,
        left_cols=["Account (IMF BPM6)"],
        cond_styles=stmt_cond,
        font_size="11px",
        max_height="520px",
        fixed_header=True,
        compact=True,
        show_toolbar=True,
        fit_cols=False,
        pin_bottom_tiers=("memo",),
        col_widths=stmt_col_widths,
    )

    sign_desc = (
        "FX-Clearing Sign (+ = USD supply / KRW bullish; − = USD demand / KRW bearish)"
        if sign_mode == "fx"
        else "IMF BPM6 Raw Sign (FA Asset purchase = +; Net FA = Assets − Liabilities)"
    )

    # 5. Row 3 Segmented Workspace (PIT Flow Bridge Charts | 30-Row Closed BPM6 Statement | 11-Pillar PIT Matrix)
    sub_tabs: List[dbc.Tab] = []
    if pit_datasets is not None:
        cutoff_tag = pd.Timestamp(as_of).strftime("%Y-%m-%d") if as_of is not None else "LATEST"
        fig_bridge = build_pit_flow_bridge_figure(
            pit_datasets.get("bpm6"), pit_datasets.get("customs_flash"), pit_datasets.get("krx_kospi"),
            pit_datasets.get("krx_kosdaq"), pit_datasets.get("seibro"), pit_datasets.get("usdkrw_m"),
            as_of=as_of, usdkrw_spot=usdkrw_spot, horizon=horizon,
        )
        fig_trade = build_industrial_trade_trend_figure(
            pit_datasets.get("customs_hist"), pit_datasets.get("customs_flash"), pit_datasets.get("tot"),
            as_of=as_of, horizon=horizon,
        )
        matrix_df = build_pit_availability_matrix(pit_datasets, as_of=as_of, usdkrw_spot=usdkrw_spot)
        pit_tbl = _render_matrix_table(matrix_df, _styled_table, grid_id="kr-pit-matrix-grid")

        sub_tabs.append(
            dbc.Tab(
                html.Div(
                    dbc.Row(
                        [
                            dbc.Col(dcc.Graph(figure=fig_bridge, config={"displayModeBar": False}), lg=6, xs=12),
                            dbc.Col(dcc.Graph(figure=fig_trade, config={"displayModeBar": False}), lg=6, xs=12),
                        ],
                        className="g-2 pt-2",
                    )
                ),
                label=f"PIT Flow Bridge & Semi Trend ({cutoff_tag})",
                tab_id="tab-ov-bridge",
            )
        )
        sub_tabs.append(
            dbc.Tab(
                html.Div(
                    [
                        html.Small(
                            f"Active convention: {sign_desc}. Max residual across {len(enr)}M ({enr.index[0].strftime('%Y-%m')} → {enr.index[-1].strftime('%Y-%m')}): {enr['bpm6_residual'].abs().max():.2f}M · MEMO & CHECK pinned below.",
                            className="d-block my-2",
                            style={"color": _C_MUTED, "fontSize": "11px"},
                        ),
                        stmt_tbl,
                    ]
                ),
                label=f"Closed IMF BPM6 Statement ({len(stmt_rows)} Rows)",
                tab_id="tab-ov-stmt",
            )
        )
        sub_tabs.append(
            dbc.Tab(
                html.Div(
                    [
                        html.Small(
                            f"Strict PIT availability audit (As-Of: {cutoff_tag}) — zero forward-fills. Click any Flow Pillar row to jump to its detail tab.",
                            className="d-block my-2",
                            style={"color": _C_MUTED, "fontSize": "11px"},
                        ),
                        pit_tbl,
                    ]
                ),
                label="11-Pillar PIT Availability Audit",
                tab_id="tab-ov-pit",
            )
        )
    else:
        sub_tabs.append(
            dbc.Tab(
                html.Div([html.Small(sign_desc, className="d-block my-2 text-muted"), stmt_tbl]),
                label=f"Closed IMF BPM6 Statement ({len(stmt_rows)} Rows)",
                tab_id="tab-ov-stmt",
            )
        )

    sections: List[Any] = [p for p in (etf_banner,) if p is not None]
    sections.extend([
        # Row 1 — VISUAL-FIRST HERO CHARTS ABOVE THE FOLD!
        dbc.Row([
            dbc.Col(
                _card_panel([
                    _section_header(
                        f"Closed BPM6 FX-Clearing Waterfall ({cm['period_label']})",
                        "Reconciles Current, Capital & Financial accounts to Δ Reserve Assets (USD Bn, + = USD supply).",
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
                        "Compares 12M rolling CA against Broad Basic Balance & Other Inv. vs inverted USD/KRW.",
                        [("301Y013 + 731Y004", "final")],
                    ),
                    dcc.Graph(figure=fig_fx, config={"displayModeBar": False}),
                ]),
                lg=5,
            ),
        ], className="g-2"),

        # Row 2 — Interactive Spot-Clearing Pass-Through Table (Compact + Pinned Bold Total)
        _card_panel([
            _section_header(
                f"Spot-Clearing FX Pressure Model ({cm['period_label']})",
                f"Empirical BoP retention check (Trade Credit + Overseas Deposits / Goods): {cm['implied_retention_pct']:.1f}% ({fmt_usd_b(cm['parked_usd_mn']/1000.0)} parked).",
                [("Interactive", "model"), (f"Conv {int(exporter_conv)}%", "secondary"), (f"NPS Swap {int(nps_swap)}%", "secondary")],
            ),
            spot_tbl,
        ]),

        # Row 3 — Segmented Analytical Drawer (Bridge Charts | 30-Row Statement | 11-Pillar PIT Audit)
        _card_panel([
            html.Div(
                dbc.Tabs(sub_tabs, id="kr-overview-subtabs", active_tab=sub_tabs[0].tab_id),
                className="kr-subtabs",
            ),
        ]),
    ])
    return html.Div(sections)


# ---------------------------------------------------------------------------
# Tab 2: Current Account & Trade Nowcast (Dynamic FY Rollover-Safe!)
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
    # Dynamically resolve comparison fiscal years (rollover-safe for 2027-01-01 AND historical PIT cutoffs!)
    ca_years = (
        sorted(pd.to_numeric(ca_df["fiscal_year"], errors="coerce").dropna().astype(int).unique().tolist())
        if (ca_df is not None and not ca_df.empty and "fiscal_year" in ca_df.columns)
        else []
    )
    flash_years: List[int] = []
    if isinstance(customs_flash_df, pd.DataFrame) and not customs_flash_df.empty and "report_date" in customs_flash_df.columns:
        flash_years = sorted(pd.to_datetime(customs_flash_df["report_date"], errors="coerce").dropna().dt.year.astype(int).unique().tolist())
    if ca_years:
        max_ca_yr = int(ca_years[-1])
        n_max_ca = int((pd.to_numeric(ca_df["fiscal_year"], errors="coerce") == max_ca_yr).sum())
        curr_fy = int(flash_years[-1]) if (n_max_ca >= 12 and flash_years and int(flash_years[-1]) > max_ca_yr) else max_ca_yr
    elif flash_years:
        curr_fy = int(flash_years[-1])
    else:
        curr_fy = int(pd.Timestamp(as_of).year) if as_of is not None else int(pd.Timestamp.today().year)
    prev_fy = curr_fy - 1
    prev_fy_s = str(prev_fy)[2:]
    curr_fy_s = str(curr_fy)[2:]

    # 1. CA Sub-Components Stacked Chart (USD Bn, highlighting April corp div & Dec ETF waves!)
    fig_sub = go.Figure()
    if not bpm6_piv.empty:
        sub_cols = [c for c in ("goods", "services", "primary_inc", "secondary_inc", "ca") if c in bpm6_piv.columns]
        sub_agg = _scale_for_display(aggregate_bpm6_frame(bpm6_piv[sub_cols], agg_mode), agg_mode)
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
                           marker=dict(size=3.5), line=dict(color=_C_GOLD, width=2.2))
            )
            if not sub_vis.empty and pd.notna(sub_vis["ca"].iloc[-1]):
                l_ca = float(sub_vis["ca"].iloc[-1])
                lbl_ca = f"{l_ca:+.1f}σ" if agg_mode == "Z3Y" else fmt_usd_b(l_ca, True)
                _add_last_callout(fig_sub, sub_vis.index[-1], l_ca, lbl_ca, color=_C_GOLD, ay=-20)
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
                        annotation_font=dict(size=8.5, color=_C_GOLD),
                    )
                elif dt_i.month == 12:
                    fig_sub.add_vrect(
                        x0=dt_i - pd.Timedelta(days=14),
                        x1=dt_i + pd.Timedelta(days=14),
                        fillcolor="rgba(253,126,20,0.08)",
                        line_width=0,
                        annotation_text="Dec ETF",
                        annotation_position="top left",
                        annotation_font=dict(size=8.5, color=_C_ORANGE),
                    )
    fig_sub.update_layout(barmode="relative")
    _dark_layout(
        fig_sub,
        "",
        yaxis_title=_unit_label(agg_mode, unit_bn=True),
        height=330,
        legend_h=True,
        legend_bottom=True,
    )

    # 2. Dynamic FY{prev_fy} vs FY{curr_fy} Current Account + KCS Customs Flash (USD Bn with Direct Flash Bar Labels!)
    df_prev = ca_df[ca_df["fiscal_year"] == prev_fy].copy() if (ca_df is not None and not ca_df.empty) else pd.DataFrame()
    df_curr = ca_df[ca_df["fiscal_year"] == curr_fy].copy() if (ca_df is not None and not ca_df.empty) else pd.DataFrame()
    known_m_curr = set(int(p.split("/")[0]) for p in df_curr["period"]) if not df_curr.empty else set()

    flash_by_m_curr: Dict[int, Dict[str, Any]] = {}
    _ptype_rank = {"10D": 1, "20D": 2, "M": 3}
    if isinstance(customs_flash_df, pd.DataFrame) and not customs_flash_df.empty:
        cf = customs_flash_df.copy()
        cf["rd"] = pd.to_datetime(cf["report_date"], errors="coerce")
        cf = cf[cf["rd"].dt.year == curr_fy].sort_values("rd")
        for _, cr in cf.iterrows():
            mo = int(cr["rd"].month)
            if mo not in known_m_curr:
                ptype = str(cr.get("period_type", "Flash")).strip().upper()
                prev = flash_by_m_curr.get(mo)
                if prev is None or _ptype_rank.get(ptype, 0) >= _ptype_rank.get(prev["ptype"], 0):
                    flash_by_m_curr[mo] = {
                        "period": f"{cr.get('period', '')} (KCS {ptype})",
                        "ptype": ptype,
                        "trade_balance_usd_mn": float(cr.get("trade_balance_usd_mn", 0.0)),
                    }

    flash_summary_parts = [
        f"{pd.Timestamp(year=curr_fy, month=m, day=1).strftime('%b')} {flash_by_m_curr[m]['ptype']}"
        for m in sorted(flash_by_m_curr.keys())
    ]
    flash_trace_name = f"FY{curr_fy} KCS Flash ({', '.join(flash_summary_parts)})" if flash_summary_parts else f"FY{curr_fy} KCS Flash"
    flash_badge_txt = (
        "KCS " + "/".join(f"M{m}({flash_by_m_curr[m]['ptype']})" for m in sorted(flash_by_m_curr.keys()))
        if flash_by_m_curr
        else "KCS Flash"
    )
    flash_footnote = (
        "*" + ", ".join(f"M{m} ({flash_by_m_curr[m]['period']})" for m in sorted(flash_by_m_curr.keys())) + " reflect customs trade flash."
        if flash_by_m_curr
        else ""
    )

    fig_yoy = go.Figure()
    if not df_prev.empty:
        fig_yoy.add_trace(go.Bar(
            x=[p.split("/")[0] + "M" for p in df_prev["period"]],
            y=df_prev["ca_balance_usd_mn"] / 1000.0,
            name=f"FY{prev_fy} BOK CA",
            marker_color=_C_GRAY,
            hovertemplate=f"FY{prev_fy} %{{x}}: $%{{y:,.2f}}B<extra></extra>",
        ))
    if not df_curr.empty:
        fig_yoy.add_trace(go.Bar(
            x=[p.split("/")[0] + "M" for p in df_curr["period"]],
            y=df_curr["ca_balance_usd_mn"] / 1000.0,
            name=f"FY{curr_fy} BOK CA",
            marker_color=_C_GREEN,
            hovertemplate=f"FY{curr_fy} %{{x}}: $%{{y:,.2f}}B<extra></extra>",
        ))
    if flash_by_m_curr:
        ms = sorted(flash_by_m_curr.keys())
        fl_bn = [flash_by_m_curr[m]["trade_balance_usd_mn"] / 1000.0 for m in ms]
        fl_lbls = [
            f"${v:,.1f}B*" if flash_by_m_curr[m]["ptype"] == "M" else f"${v:,.1f}B ({flash_by_m_curr[m]['ptype']})"
            for m, v in zip(ms, fl_bn)
        ]
        fig_yoy.add_trace(
            go.Bar(
                x=[f"{m}M" for m in ms],
                y=fl_bn,
                name=flash_trace_name,
                marker_color=_C_GOLD,
                marker_pattern_shape="/",
                text=fl_lbls,
                textposition="outside",
                textfont=dict(size=9.5, color=_C_GOLD),
                customdata=[flash_by_m_curr[m]["period"] for m in ms],
                hovertemplate="<b>%{customdata}</b><br>Customs Balance: $%{y:,.2f}B<extra></extra>",
            )
        )
    fig_yoy.update_layout(barmode="group")
    _dark_layout(
        fig_yoy,
        "",
        yaxis_title="USD Bn",
        height=330,
        legend_h=True,
        legend_bottom=False,
    )
    yoy_vals = []
    if not df_prev.empty:
        yoy_vals.extend((df_prev["ca_balance_usd_mn"] / 1000.0).dropna().tolist())
    if not df_curr.empty:
        yoy_vals.extend((df_curr["ca_balance_usd_mn"] / 1000.0).dropna().tolist())
    if flash_by_m_curr:
        yoy_vals.extend([v["trade_balance_usd_mn"] / 1000.0 for v in flash_by_m_curr.values()])
    if yoy_vals:
        y_hi = max(yoy_vals)
        y_lo = min(0.0, min(yoy_vals))
        fig_yoy.update_yaxes(range=[y_lo * 1.12 if y_lo < 0 else 0.0, y_hi * 1.18 if y_hi > 0 else 10.0])

    # 3. Monthly Matrix (Dynamic FY{prev_fy} vs FY{curr_fy}, indexed by month 1..12 with matched-YTD YoY & Pinned Totals)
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

    m_prev_map = _by_month(df_prev)
    m_curr_map = _by_month(df_curr)
    tot_prev_full = sum(v for v, _ in m_prev_map.values())
    tot_curr = sum(v for v, _ in m_curr_map.values())
    matched_m_curr = sorted(m_curr_map.keys())
    tot_prev_ytd = sum(m_prev_map[m][0] for m in matched_m_curr if m in m_prev_map)
    n_m_curr = len(matched_m_curr)
    ann_rr = (tot_curr / n_m_curr * 12.0) if n_m_curr > 0 else 0.0
    ytd_yoy_txt = f"{((tot_curr / tot_prev_ytd) - 1.0) * 100:+.1f}%" if tot_prev_ytd > 0 else "--"

    col_prev_dt = f"FY{prev_fy_s} Date"
    col_prev_val = f"FY{prev_fy} (Mio USD)"
    col_curr_dt = f"FY{curr_fy_s} Date"
    col_curr_val = f"FY{curr_fy} (Mio USD)"

    mat_rows = []
    for m_num in range(1, 13):
        vp, pp = m_prev_map.get(m_num, (None, ""))
        vc, pc = m_curr_map.get(m_num, (None, ""))
        status = "ACTUAL" if vc is not None else "--"
        is_fl = False
        fl_ptype = ""
        if vc is None and m_num in flash_by_m_curr:
            vc = flash_by_m_curr[m_num]["trade_balance_usd_mn"]
            pc = flash_by_m_curr[m_num]["period"]
            fl_ptype = flash_by_m_curr[m_num]["ptype"]
            status = f"{fl_ptype} FLASH*" if fl_ptype in ("10D", "20D") else "FLASH*"
            is_fl = True
        if is_fl and fl_ptype in ("10D", "20D"):
            yoy_txt = f"-- ({fl_ptype})"
        elif vp is not None and vp != 0 and vc is not None:
            yoy_txt = f"{((vc / vp) - 1.0) * 100:+.1f}%"
        else:
            yoy_txt = "--"
        mat_rows.append({
            "Month": f"M{m_num}",
            col_prev_dt: pp,
            col_prev_val: f"{vp:,.1f}" if vp is not None else "--",
            col_curr_dt: pc,
            col_curr_val: (f"{vc:,.1f}*" if is_fl else f"{vc:,.1f}") if vc is not None else "--",
            "YoY Growth": yoy_txt,
            "Status": status,
        })
    mat_rows.append({
        "Month": f"YTD ({n_m_curr}M)",
        col_prev_dt: f"Matched YTD ({n_m_curr}M)",
        col_prev_val: f"{tot_prev_ytd:,.1f}" if n_m_curr > 0 else "--",
        col_curr_dt: f"BOK Actual ({n_m_curr}M)",
        col_curr_val: f"{tot_curr:,.1f}" if n_m_curr > 0 else "--",
        "YoY Growth": ytd_yoy_txt,
        "Status": "ACTUAL",
    })
    if n_m_curr < 12 and tot_prev_full > 0:
        mat_rows.append({
            "Month": "FULL YR",
            col_prev_dt: f"FY{prev_fy_s} Full Year (12M)",
            col_prev_val: f"{tot_prev_full:,.1f}",
            col_curr_dt: f"Ann. Run-Rate ({n_m_curr}M→12M)",
            col_curr_val: f"{ann_rr:,.1f}" if n_m_curr > 0 else "--",
            "YoY Growth": f"{((ann_rr / tot_prev_full) - 1.0) * 100:+.1f}%" if (n_m_curr > 0 and tot_prev_full > 0) else "--",
            "Status": "RUN-RATE",
        })
    mat_tbl = _styled_table(
        mat_rows,
        [{"name": k, "id": k} for k in mat_rows[0].keys()],
        left_cols=["Month", col_prev_dt, col_curr_dt, "Status"],
        compact=True,
        show_toolbar=False,
        pin_bottom_tiers=("total", "sub"),
        col_widths={
            "Month": "78px",
            col_prev_dt: "118px",
            col_prev_val: "108px",
            col_curr_dt: "152px",
            col_curr_val: "108px",
            "YoY Growth": "88px",
            "Status": "96px",
        },
        cond_styles=[
            {"if": {"filter_query": '{Month} contains "YTD"'}, "fontWeight": "800", "backgroundColor": "#1d2536", "color": _C_GREEN},
            {"if": {"filter_query": '{Month} = "FULL YR"'}, "fontWeight": "700", "backgroundColor": "#19202f", "color": _C_CYAN},
            {"if": {"filter_query": '{Status} contains "FLASH*"'}, "color": _C_GOLD, "fontWeight": "700"},
            {"if": {"column_id": "YoY Growth", "filter_query": '{YoY Growth} contains "+"'}, "color": _C_GREEN, "fontWeight": "700"},
            {"if": {"column_id": "YoY Growth", "filter_query": '{YoY Growth} contains "-"'}, "color": _C_RED, "fontWeight": "700"},
        ],
    )

    # 4. Customs-to-BoP Goods Basis Tracker (USD Bn)
    fig_basis = go.Figure()
    if not bpm6_piv.empty and "goods" in bpm6_piv.columns and not customs_hist_df.empty:
        b_df = pd.merge(
            bpm6_piv[["goods"]].reset_index(),
            customs_hist_df[["report_date", "trade_balance_usd_mn"]],
            on="report_date",
            how="outer",
        ).sort_values("report_date")
        b_df["basis_gap"] = (b_df["goods"] - b_df["trade_balance_usd_mn"]) / 1000.0
        b_df["goods_bn"] = b_df["goods"] / 1000.0
        b_df["cust_bn"] = b_df["trade_balance_usd_mn"] / 1000.0
        b_vis = _filter_horizon(b_df, horizon, "report_date")
        fig_basis.add_trace(go.Bar(x=b_vis["report_date"], y=b_vis["basis_gap"], name="BoP − Customs Gap", marker_color=_C_PURPLE, opacity=0.68))
        fig_basis.add_trace(go.Scatter(x=b_vis["report_date"], y=b_vis["goods_bn"], name="BoP Goods (FOB)", line=dict(color=_C_GREEN, width=2.2)))
        fig_basis.add_trace(go.Scatter(x=b_vis["report_date"], y=b_vis["cust_bn"], name="Customs (FOB−CIF)", line=dict(color=_C_GOLD, width=2.0, dash="dot")))
    _dark_layout(fig_basis, "", yaxis_title="USD Bn", height=300, legend_h=True, legend_bottom=False)

    # 5. Terms of Trade Indices (403Y005, 2020=100)
    fig_tot = go.Figure()
    tot_thru_lbl = "N/A"
    if tot_df is not None and not tot_df.empty:
        t_vis = _filter_horizon(tot_df, horizon, "report_date")
        tot_thru_lbl = pd.to_datetime(tot_df["report_date"]).max().strftime("%Y-%m")
        fig_tot.add_trace(go.Scatter(x=t_vis["report_date"], y=t_vis["net_barter_tot"], name="Net Barter TOT", mode="lines+markers", marker=dict(size=3.5), line=dict(color=_C_CYAN, width=2.3)))
        fig_tot.add_trace(go.Scatter(x=t_vis["report_date"], y=t_vis["income_tot"], name="Income TOT (Price×Vol)", mode="lines+markers", marker=dict(size=3.5), line=dict(color=_C_GREEN, width=2.3)))
        fig_tot.add_hline(y=100.0, line_dash="dot", line_color="rgba(255,255,255,0.28)")
        if not t_vis.empty and pd.notna(t_vis["net_barter_tot"].iloc[-1]):
            _add_last_callout(fig_tot, t_vis["report_date"].iloc[-1], float(t_vis["net_barter_tot"].iloc[-1]), f"{float(t_vis['net_barter_tot'].iloc[-1]):.1f}", color=_C_CYAN, ay=-16)
    _dark_layout(fig_tot, "", yaxis_title="Index (2020=100)", height=300, legend_h=True, legend_bottom=False)

    # 6. Services & Primary Income Sub-Component Table (Widened Sub-Component -> Zero Clipping!)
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
        compact=True,
        show_toolbar=False,
        cond_styles=[
            {"if": {"column_id": "Code"}, "color": _C_MUTED, "textAlign": "center", "fontSize": "10px"},
            {"if": {"filter_query": '{Sub-Component} contains "Memo:"'}, "fontWeight": "700", "backgroundColor": "#19202f"},
            {"if": {"column_id": "12M Sum", "filter_query": '{12M Sum} contains "+"'}, "color": _C_GREEN, "fontWeight": "700"},
            {"if": {"column_id": "12M Sum", "filter_query": '{12M Sum} contains "-"'}, "color": _C_RED, "fontWeight": "700"},
        ],
        col_widths={"Sub-Component": "285px", "Code": "76px", "12M Sum": "92px"},
    ) if detail_rows else html.Div()

    # 7. Corporate (Apr BPM6 3B2X00) vs. Offshore ETF (Jun/Dec) Dividend Outflow Seasonality Comparison (USD Bn)
    etf_div_comp_card: Any = html.Div(id="kr-corp-vs-etf-dividend-card")
    etf_sum = summarize_korea_etf_dividends(etf_div_df, ref_date=as_of) if (etf_div_df is not None and not etf_div_df.empty) else {"available": False}
    if etf_sum.get("available"):
        m_etf = etf_sum["monthly_df"]
        fig_div_cmp = go.Figure()
        if not bpm6_piv.empty and "inc_eq_dr" in bpm6_piv.columns:
            corp_vis = _filter_horizon(bpm6_piv[["inc_eq_dr"]], horizon if horizon != "YTD" else "3Y")
            fig_div_cmp.add_trace(go.Bar(
                x=corp_vis.index,
                y=-corp_vis["inc_eq_dr"].abs() / 1000.0,
                name="Corp Dividends Debit (Apr Peak)",
                marker_color=_C_GOLD,
                opacity=0.75,
            ))
        if isinstance(m_etf, pd.DataFrame) and not m_etf.empty:
            etf_vis = _filter_horizon(m_etf, horizon if horizon != "YTD" else "3Y", "report_date")
            fig_div_cmp.add_trace(go.Bar(
                x=etf_vis["report_date"],
                y=-etf_vis["total_korea_outflow_mn"] / 1000.0,
                name="Offshore ETF Dist. (Jun/Dec Peak)",
                marker_color=_C_CRIMSON,
                opacity=0.88,
            ))
        fig_div_cmp.update_layout(barmode="group")
        _dark_layout(
            fig_div_cmp,
            "",
            yaxis_title="FX Outflow (USD Bn)",
            height=300,
            legend_h=True,
            legend_bottom=False,
        )
        etf_div_comp_card = html.Div(
            id="kr-corp-vs-etf-dividend-card",
            children=[
                _section_header(
                    "Two-Wave Dividend FX Outflows (USD Bn)",
                    "Mid-December offshore ETF waves (EWY + EM slices) vs traditional April corporate dividends.",
                    [("301Y013/3B2X00", "final"), ("Bloomberg ETFs", "live")],
                ),
                dcc.Graph(figure=fig_div_cmp, config={"displayModeBar": False}),
            ],
        )

    return html.Div([
        # Row 1 — VISUAL-FIRST HERO CHARTS ABOVE THE FOLD
        dbc.Row([
            dbc.Col(_card_panel([
                _section_header(
                    f"BPM6 Current Account Decomposition ({_agg_label(agg_mode)})",
                    "Shaded April bands mark corporate dividends; shaded December bands mark offshore ETF waves.",
                    [("301Y013", "final"), (_unit_label(agg_mode, True), "secondary")],
                ),
                dcc.Graph(figure=fig_sub, config={"displayModeBar": False}),
            ]), lg=6),
            dbc.Col(_card_panel([
                _section_header(
                    f"FY{prev_fy} vs. FY{curr_fy} Current Account + KCS Flash",
                    f"Hatched gold bars show DAO/MOTIR/KCS trade flash prior to BOK release. Matched YTD YoY: {ytd_yoy_txt}.",
                    [("301Y013", "final"), (flash_badge_txt, "flash")],
                ),
                dcc.Graph(figure=fig_yoy, config={"displayModeBar": False}),
            ]), lg=6),
        ], className="g-2"),

        # Row 2 — Segmented Drawer (Monthly Matrix + Dividend Waves | Basis Gap, TOT & Services Ledger)
        _card_panel([
            html.Div(
                dbc.Tabs(
                    [
                        dbc.Tab(
                            html.Div(
                                [
                                    dbc.Row(
                                        [
                                            dbc.Col(
                                                [
                                                    _section_header(
                                                        f"FY{prev_fy} vs. FY{curr_fy} Monthly Matrix (Mio USD)",
                                                        f"Annualized Run-Rate: USD {ann_rr:,.1f}M ({n_m_curr}M FY{curr_fy} actuals). {flash_footnote}".strip(),
                                                        [("301Y013/000000", "final")],
                                                    ),
                                                    mat_tbl,
                                                ],
                                                lg=7,
                                            ),
                                            dbc.Col(etf_div_comp_card, lg=5),
                                        ],
                                        className="g-3 pt-2",
                                    )
                                ]
                            ),
                            label=f"Monthly Matrix & Dividend Seasonality (FY{curr_fy})",
                            tab_id="tab-ca-matrix",
                        ),
                        dbc.Tab(
                            html.Div(
                                [
                                    dbc.Row(
                                        [
                                            dbc.Col([
                                                _section_header("Customs-to-BoP Goods Basis Tracker", "CIF freight deduction + overseas merchanting/processing goods.", [("301Y013 vs 901Y118", "final")]),
                                                dcc.Graph(figure=fig_basis, config={"displayModeBar": False}),
                                            ], lg=6),
                                            dbc.Col([
                                                _section_header("Terms of Trade Indices", f"Through {tot_thru_lbl}. Semiconductor export price tailwind vs import costs.", [("403Y005", "final")]),
                                                dcc.Graph(figure=fig_tot, config={"displayModeBar": False}),
                                            ], lg=6),
                                        ],
                                        className="g-2 pt-2 mb-2",
                                    ),
                                    _section_header("Services & Primary Income Granular Ledger (Mio USD)", "Last 6 official months + 12M rolling sum. Equity dividends DR shown negative (FX outflow).", [("301Y013", "final")]),
                                    detail_tbl,
                                ]
                            ),
                            label="Basis Gap, Terms of Trade & Services Ledger",
                            tab_id="tab-ca-trade",
                        ),
                    ],
                    id="kr-ca-subtabs",
                    active_tab="tab-ca-matrix",
                ),
                className="kr-subtabs",
            )
        ]),
    ])


# ---------------------------------------------------------------------------
# Tab 3: Capital & Financial Account (Unified Semantic Palette + Sync Y-Scale!)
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

    mult_asset = _sign_mult(-1, sign_mode)  # FX mode: negative = USD outflow; BPM6 mode: positive = asset build
    mult_liab = _sign_mult(1, sign_mode)    # + = foreign buying Korea in both modes!
    asset_note = "− = USD Outflow (FX mode)" if sign_mode == "fx" else "+ = Asset Build (BPM6 Raw)"

    # 1. Resident Portfolio Outflows by Institutional Sector (Warm Bearish Family ONLY — zero green collision!)
    sec_cols = ["res_pi_gov", "res_pi_ofc", "res_pi_bank", "res_pi_hh"]
    sec_agg = _scale_for_display(aggregate_bpm6_frame(enr[sec_cols] * mult_asset, agg_mode), agg_mode)
    sec_vis = _filter_horizon(sec_agg, horizon)
    fig_res = go.Figure()
    for col, nm, clr in [
        ("res_pi_gov", "NPS / Gen Gov", _C_ORANGE),
        ("res_pi_ofc", "Other Fin / Insurers", _C_PLUM),
        ("res_pi_bank", "Deposit Banks", _C_CRIMSON),
        ("res_pi_hh", "Nonfin & Households", _C_CORAL),
    ]:
        fig_res.add_trace(go.Bar(x=sec_vis.index, y=sec_vis[col], name=nm, marker_color=clr))
    fig_res.update_layout(barmode="relative")

    # 2. Foreign Portfolio Inflows by Instrument (Cool Bullish Family ONLY!)
    liab_df = pd.DataFrame(index=enr.index)
    liab_df["fgn_eq"] = enr.get("pi_l_eq", 0.0)
    liab_df["fgn_ktb"] = enr.get("pi_l_lt_gov", 0.0)
    liab_df["fgn_msb"] = enr.get("pi_l_lt_cb", 0.0)
    liab_df["fgn_corp_bk"] = enr.get("pi_l_lt_bank", 0.0) + enr.get("pi_l_lt_other", 0.0)
    liab_df["fgn_st"] = enr.get("pi_l_st", 0.0)
    liab_agg = _scale_for_display(aggregate_bpm6_frame(liab_df * mult_liab, agg_mode), agg_mode)
    liab_vis = _filter_horizon(liab_agg, horizon)
    fig_fgn = go.Figure()
    for col, nm, clr in [
        ("fgn_eq", "Korean Equities", _C_GREEN),
        ("fgn_ktb", "KTB (Gov LT)", _C_TEAL),
        ("fgn_msb", "MSB (BOK LT)", _C_BLUE),
        ("fgn_corp_bk", "Bank/Corp LT", _C_INDIGO),
        ("fgn_st", "Short-Term Debt", _C_GOLD),
    ]:
        fig_fgn.add_trace(go.Bar(x=liab_vis.index, y=liab_vis[col], name=nm, marker_color=clr))
    fig_fgn.update_layout(barmode="relative")

    # Compute synchronized Y-axis range across Resident Outflows & Foreign Inflows (visual magnitude parity!)
    def _stacked_bounds(df_b: pd.DataFrame) -> Tuple[float, float]:
        if df_b is None or df_b.empty:
            return 0.0, 0.0
        pos_max = float(df_b.clip(lower=0.0).sum(axis=1).max())
        neg_min = float(df_b.clip(upper=0.0).sum(axis=1).min())
        return neg_min, pos_max

    r_lo, r_hi = _stacked_bounds(sec_vis)
    f_lo, f_hi = _stacked_bounds(liab_vis)
    shared_lo = min(r_lo, f_lo) * 1.12 if min(r_lo, f_lo) < 0 else 0.0
    shared_hi = max(r_hi, f_hi) * 1.12 if max(r_hi, f_hi) > 0 else 1.0
    shared_range = [round(shared_lo, 2), round(shared_hi, 2)]

    _dark_layout(fig_res, "", yaxis_title=_unit_label(agg_mode, True), height=330, legend_h=True, legend_bottom=True)
    _dark_layout(fig_fgn, "", yaxis_title=_unit_label(agg_mode, True), height=330, legend_h=True, legend_bottom=True)
    fig_res.update_yaxes(range=shared_range, autorange=False)
    fig_fgn.update_yaxes(range=shared_range, autorange=False)

    ka_banner = html.Div(
        [
            html.Div(
                [
                    _badge("Capital Account · BPM6", "final"),
                    html.Span(
                        f"Latest ({l_dt.strftime('%Y-%m')}): {fmt_mn(ka_val)}M | Transfers: {fmt_mn(ka_tr)}M | Non-Prod: {fmt_mn(ka_np)}M | 12M: {fmt_mn(ka_12)}M",
                        style={"fontSize": "11.5px", "color": _C_TEXT, "fontFamily": "JetBrains Mono, Consolas, monospace"},
                    ),
                ],
                className="d-flex flex-wrap align-items-center gap-1",
            ),
            html.Div(
                [
                    dcc.Store(id="kr-tab3-yrange-store", data={"shared": shared_range}),
                    dbc.Switch(
                        id="kr-tab3-sync-y",
                        label="Sync Y-Scale",
                        value=True,
                        className="mb-0 small",
                        style={"fontSize": "11px", "color": _C_CYAN},
                    ),
                ],
                className="d-flex align-items-center",
            ),
        ],
        className="d-flex flex-wrap justify-content-between align-items-center p-2 px-3 mb-2 gap-2",
        style={"backgroundColor": "#161c2a", "border": f"1px solid {_C_BORDER}", "borderRadius": "6px"},
    )

    # 3. Direct Investment (FDI): Outbound vs Inbound & Net (USD Bn)
    fdi_df = pd.DataFrame({
        "out": enr.get("fdi_asset", 0.0) * mult_asset,
        "inb": enr.get("fdi_liab", 0.0) * mult_liab,
        "net": enr.get("fdi_net", 0.0) * _sign_mult(-1, sign_mode),
    }, index=enr.index)
    fdi_vis = _filter_horizon(_scale_for_display(aggregate_bpm6_frame(fdi_df, agg_mode), agg_mode), horizon)
    fig_fdi = go.Figure()
    fig_fdi.add_trace(go.Bar(x=fdi_vis.index, y=fdi_vis["out"], name="Outbound FDI (Assets)", marker_color=_C_ORANGE))
    fig_fdi.add_trace(go.Bar(x=fdi_vis.index, y=fdi_vis["inb"], name="Inbound FDI (Liab)", marker_color=_C_GREEN))
    fig_fdi.add_trace(go.Scatter(x=fdi_vis.index, y=fdi_vis["net"], name="Net FDI", line=dict(color=_C_GOLD, width=2.2)))
    fig_fdi.update_layout(barmode="relative")
    _dark_layout(fig_fdi, "", yaxis_title=_unit_label(agg_mode, True), height=295, legend_h=True, legend_bottom=False)

    # 4. Other Investment Assets (Exporter USD Retention Channel, USD Bn)
    oi_df = pd.DataFrame({
        "trade": enr.get("oi_a_trade", 0.0) * mult_asset,
        "dep": enr.get("oi_a_dep", 0.0) * mult_asset,
        "loans": enr.get("oi_a_loans", 0.0) * mult_asset,
    }, index=enr.index)
    oi_vis = _filter_horizon(_scale_for_display(aggregate_bpm6_frame(oi_df, agg_mode), agg_mode), horizon)
    fig_oi = go.Figure()
    fig_oi.add_trace(go.Bar(x=oi_vis.index, y=oi_vis["trade"], name="Trade Credit (A)", marker_color=_C_GOLD))
    fig_oi.add_trace(go.Bar(x=oi_vis.index, y=oi_vis["dep"], name="Currency & Deposits (A)", marker_color=_C_PLUM))
    fig_oi.add_trace(go.Bar(x=oi_vis.index, y=oi_vis["loans"], name="Loans (A)", marker_color=_C_ORANGE))
    fig_oi.update_layout(barmode="relative")
    _dark_layout(fig_oi, "", yaxis_title=_unit_label(agg_mode, True), height=295, legend_h=True, legend_bottom=False)

    # 5. Latest-FY NPS & Household Ledgers (Dynamic fiscal_year + Pinned Bold Totals!)
    def _latest_sector_fy(df_sec: pd.DataFrame) -> int:
        if df_sec is not None and not df_sec.empty and "fiscal_year" in df_sec.columns:
            yrs = pd.to_numeric(df_sec["fiscal_year"], errors="coerce").dropna()
            if not yrs.empty:
                return int(yrs.max())
        return int(l_dt.year)

    nps_fy = _latest_sector_fy(nps_df)
    hh_fy = _latest_sector_fy(hh_df)

    def _sector_ledger(df_sec: pd.DataFrame, target_fy: int, eq_clr: str, dt_clr: str, eq_col: str, dt_col: str) -> html.Div:
        d_fy = df_sec[df_sec["fiscal_year"] == target_fy].copy() if (df_sec is not None and not df_sec.empty) else pd.DataFrame()
        fig_s = go.Figure()
        rows_s = []
        if not d_fy.empty:
            fig_s.add_trace(go.Bar(x=d_fy["period"], y=d_fy["equity_usd_mn"] / 1000.0, name=eq_col, marker_color=eq_clr))
            fig_s.add_trace(go.Bar(x=d_fy["period"], y=d_fy["debt_usd_mn"] / 1000.0, name=dt_col, marker_color=dt_clr))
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
        _dark_layout(fig_s, "", yaxis_title="USD Bn (Gross Buy)", height=240, legend_h=True, legend_bottom=False)
        tbl_s = _styled_table(
            rows_s,
            [{"name": k, "id": k} for k in rows_s[0].keys()] if rows_s else [],
            left_cols=["Period"],
            compact=True,
            show_toolbar=False,
            pin_bottom_rows_count=2 if len(rows_s) > 2 else 0,
            cond_styles=[
                {"if": {"filter_query": '{Period} contains "TOTAL"'}, "fontWeight": "800", "backgroundColor": "#1d2536", "color": _C_CYAN},
                {"if": {"filter_query": '{Period} = "Annualized"'}, "fontWeight": "700", "backgroundColor": "#19202f"},
            ],
        ) if rows_s else html.Div()
        return html.Div([dcc.Graph(figure=fig_s, config={"displayModeBar": False}), html.Div(tbl_s, className="mt-2")])

    return html.Div([
        ka_banner,
        dbc.Row([
            dbc.Col(_card_panel([
                _section_header(
                    "Outflows — Resident Portfolio Assets",
                    f"Warm palette = USD outflows ({asset_note}). Exposes Insurers/OFC & Banks alongside NPS/HH.",
                    [("301Y013", "final"), (_unit_label(agg_mode, True), "secondary")],
                ),
                dcc.Graph(id="kr-tab3-res-graph", figure=fig_res, config={"displayModeBar": False}),
            ]), lg=6),
            dbc.Col(_card_panel([
                _section_header(
                    "Inflows — Foreign Portfolio Liabilities",
                    "Cool palette = USD inflows (+ = Net Buy). Splits Korean Equities from KTB, MSB, Bank/Corp & ST debt.",
                    [("301Y013", "final"), (_unit_label(agg_mode, True), "secondary")],
                ),
                dcc.Graph(id="kr-tab3-fgn-graph", figure=fig_fgn, config={"displayModeBar": False}),
            ]), lg=6),
        ], className="g-2"),

        _card_panel([
            html.Div(
                dbc.Tabs(
                    [
                        dbc.Tab(
                            dbc.Row(
                                [
                                    dbc.Col([
                                        _section_header("Direct Investment (FDI)", "Korean corporate overseas capex (US fabs/batteries) vs. inbound M&A.", [("BOPF10000000", "final")]),
                                        dcc.Graph(figure=fig_fdi, config={"displayModeBar": False}),
                                    ], lg=6),
                                    dbc.Col([
                                        _section_header("Other Investment Assets (Unconverted FX)", f"Tracks offshore trade credit & FX deposits ({asset_note}).", [("BOPF41000000", "final")]),
                                        dcc.Graph(figure=fig_oi, config={"displayModeBar": False}),
                                    ], lg=6),
                                ],
                                className="g-2 pt-2",
                            ),
                            label="FDI & Exporter FX Retention Channel",
                            tab_id="tab-cf-fdi",
                        ),
                        dbc.Tab(
                            dbc.Row(
                                [
                                    dbc.Col([
                                        _section_header(f"NPS / General Gov FY{nps_fy} Ledger", "BOPF21120000 (Eq) & BOPF21212000 (LT Debt). Raw gross purchase sign.", [("301Y013", "final")]),
                                        html.Div(id="nps-flows-container", children=_sector_ledger(nps_df, nps_fy, _C_ORANGE, _C_GOLD, "Gov Equity", "Gov LT Debt")),
                                    ], lg=6),
                                    dbc.Col([
                                        _section_header(f"Household / Nonfin FY{hh_fy} Ledger", "BOPF21142000 (Eq) & BOPF21214200 (LT Debt). Raw gross purchase sign.", [("301Y013", "final")]),
                                        html.Div(id="household-flows-container", children=_sector_ledger(hh_df, hh_fy, _C_CORAL, _C_PLUM, "HH Equity", "HH LT Debt")),
                                    ], lg=6),
                                ],
                                className="g-2 pt-2",
                            ),
                            label=f"NPS & Household Sector Ledgers (FY{nps_fy})",
                            tab_id="tab-cf-ledgers",
                        ),
                    ],
                    id="kr-cf-subtabs",
                    active_tab="tab-cf-fdi",
                ),
                className="kr-subtabs",
            )
        ]),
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
        compact=True,
        show_toolbar=False,
        col_widths={
            "Release": "132px",
            "Total Exports (Mio)": "124px",
            "Semiconductors (Mio)": "138px",
            "Semi Share": "82px",
            "Ex-Semi Exports (Mio)": "136px",
            "Total Imports (Mio)": "122px",
            "Trade Balance (Mio)": "128px",
        },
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
                   marker_color=[_C_GREEN if v > 0 else _C_RED for v in kd["flow_krw_bn"]], opacity=0.65),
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
            go.Scatter(x=kd["dt"], y=cum_tn, name="Cum. KOSPI (tn, RHS)", line=dict(color=_C_WHITE, width=2.0, dash="dot")),
            secondary_y=True,
        )
        if not cum_tn.empty:
            _add_last_callout(fig_krx, kd["dt"].iloc[-1], float(cum_tn.iloc[-1]), f"{float(cum_tn.iloc[-1]):+.1f}tn", color=_C_WHITE, secondary_y=True, ay=-16)
    fig_krx.update_layout(barmode="relative")
    _dark_layout(fig_krx, "", yaxis_title="Daily Net Flow (KRW Bn)", height=315, legend_h=True, legend_bottom=True, right_margin=54)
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
        sf["ym"] = sf["dt"].dt.strftime("%Y-%m")
        m_sei = sf.groupby("ym")["outbound_net_flow"].sum().reset_index()
        hh_map = {}
        if not hh_bop_df.empty:
            hb = hh_bop_df.copy()
            hb["ym"] = pd.to_datetime(hb["report_date"]).dt.strftime("%Y-%m")
            hh_map = dict(zip(hb["ym"], hb["total_usd_mn"]))
        m_sei["bok_hh"] = m_sei["ym"].map(hh_map)
        fig_trk.add_trace(go.Bar(x=m_sei["ym"], y=m_sei["outbound_net_flow"] / 1000.0, name="SEIBRO Sum ($B)", marker_color=_C_ORANGE))
        fig_trk.add_trace(go.Bar(x=m_sei["ym"], y=m_sei["bok_hh"] / 1000.0, name="BOK HH BoP Actual ($B)", marker_color=_C_CORAL))
    _dark_layout(fig_sei, "", yaxis_title="Mio USD (Orange=Outflow)", height=285, legend_h=False)
    fig_trk.update_layout(barmode="group")
    _dark_layout(fig_trk, "", yaxis_title="USD Bn", height=285, legend_h=True, legend_bottom=False)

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
                   marker_color=[_C_ORANGE if (v or 0) >= 0 else _C_GREEN for v in fd_vis["mom_usd_bn"].fillna(0)], opacity=0.65),
            secondary_y=True,
        )
        fig_dep.add_trace(
            go.Scatter(x=fd_vis["report_date"], y=fd_vis["fx_dep_usd_bn"], name="FX Deposits (USD Bn)",
                       mode="lines+markers", marker=dict(size=3.5), line=dict(color=_C_PURPLE, width=2.4)),
            secondary_y=False,
        )
        if not fd_vis.empty and pd.notna(fd_vis["fx_dep_usd_bn"].iloc[-1]):
            _add_last_callout(fig_dep, fd_vis["report_date"].iloc[-1], float(fd_vis["fx_dep_usd_bn"].iloc[-1]), f"${float(fd_vis['fx_dep_usd_bn'].iloc[-1]):,.1f}B", color=_C_PURPLE, ay=-16)
    _dark_layout(fig_dep, "", yaxis_title="Stock (USD Bn)", height=300, legend_h=True, legend_bottom=False, right_margin=54)
    fig_dep.update_yaxes(title_text="MoM Δ (USD Bn)", showgrid=False, secondary_y=True)

    as_of_note = f" | As-Of: {pd.Timestamp(as_of).strftime('%Y-%m-%d')}" if as_of is not None else ""
    etf_alert = _build_etf_dividend_alert_banner(etf_div_df, ref_date=as_of)
    etf_panel = build_etf_dividend_outflow_panel(etf_div_df, horizon=horizon, ref_date=as_of)
    top_blocks: List[Any] = [
        html.Div(
            [
                _badge("POST-BOP NOWCAST", "live"),
                html.Span(
                    f"Latest closed BOK BoP (301Y013): {bop_last_lbl}{as_of_note} — T+1 to T+10 feeds isolated strictly post-BoP (zero mixing into settled accounting statements).",
                    style={"fontSize": "11.5px", "color": "#cfd6e3"},
                ),
            ],
            className="p-2 px-3 mb-2 d-flex flex-wrap align-items-center gap-2",
            style={"backgroundColor": "#151d2e", "border": "1px solid rgba(51,154,240,0.32)", "borderRadius": "6px"},
        ),
    ]
    if etf_alert is not None:
        top_blocks.append(etf_alert)
    top_blocks.append(proxy_row)
    top_blocks.append(
        _card_panel([
            html.Div(
                dbc.Tabs(
                    [
                        dbc.Tab(
                            html.Div(
                                [
                                    html.Div(
                                        [
                                            _section_header(
                                                "Daily Foreign Equity Flows (KOSPI + KOSDAQ)",
                                                "Official BOK ECOS 802Y001 KRX regular-session foreign net buy + 30D passive ETF trend & cumulative flow.",
                                                [("802Y001 · KRX Only", "live")],
                                            ),
                                            dcc.Graph(figure=fig_krx, config={"displayModeBar": False}),
                                        ],
                                        className="pt-2 mb-2",
                                    ),
                                    dbc.Row(
                                        [
                                            dbc.Col([
                                                _section_header("Daily KSD SEIBRO Settlement", "Live overseas securities settlement (Orange = USD outflow, Green = repatriation).", [("SEIBRO XML", "live")]),
                                                dcc.Graph(figure=fig_sei, config={"displayModeBar": False}),
                                            ], lg=7),
                                            dbc.Col([
                                                _section_header(
                                                    "SEIBRO vs. BOK HH Proxy Tracking",
                                                    f"Post-{bop_last_lbl[:7]} months lead pending BOK BoP release." if bop_last_lbl != "N/A" else "Monthly SEIBRO vs official BOK HH actuals.",
                                                    [("Tracking", "model")],
                                                ),
                                                dcc.Graph(figure=fig_trk, config={"displayModeBar": False}),
                                            ], lg=5),
                                        ],
                                        className="g-2",
                                    ),
                                ]
                            ),
                            label="Nowcast Pulse (KRX & SEIBRO)",
                            tab_id="tab-nc-pulse",
                        ),
                        dbc.Tab(
                            html.Div(etf_panel, className="pt-2"),
                            label="Offshore ETF Dividends (9 ETFs)",
                            tab_id="tab-nc-etf",
                        ),
                        dbc.Tab(
                            html.Div(
                                [
                                    html.Div(
                                        [
                                            _section_header("Korea Customs Service (KCS) High-Frequency Trade Flash", "10D, 20D & Full-Month releases sourced via Unified DAO (Bloomberg KCS/MOTIR) + BOK ECOS 901Y118.", [("DAO / 901Y118", "flash")]),
                                            kcs_tbl,
                                        ],
                                        className="pt-2 mb-3",
                                    ),
                                    _section_header("Onshore Bank FX Deposits (Empirical Exporter Retention)", "Rising FX deposits signal exporters parking USD rather than converting into KRW spot.", [("104Y013/BCB2", "final")]),
                                    dcc.Graph(figure=fig_dep, config={"displayModeBar": False}),
                                ]
                            ),
                            label="KCS Customs Flash & Onshore FX Deposits",
                            tab_id="tab-nc-customs",
                        ),
                    ],
                    id="kr-nowcast-subtabs",
                    active_tab="tab-nc-pulse",
                ),
                className="kr-subtabs",
            )
        ])
    )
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

    # 1. Official FX Reserves Dual-Panel (Top: Zoomed Total Stock + BOK-NPS $65B Buffer; Bottom: Zero-Aligned MoM Δ Bars!)
    fig_resv = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.07,
        row_heights=[0.66, 0.34],
    )
    res_latest_txt = "--"
    if reserves_df is not None and not reserves_df.empty:
        rv = reserves_df.copy().sort_values("report_date")
        rv["tot_bn"] = rv["total_usd_mn"] / 1000.0
        rv["mom_bn"] = rv["tot_bn"].diff()
        rv_vis = _filter_horizon(rv, horizon, "report_date")
        if not rv_vis.empty:
            res_latest_txt = f"${float(rv_vis['tot_bn'].iloc[-1]):,.1f}B"
            fig_resv.add_trace(
                go.Scatter(
                    x=rv_vis["report_date"],
                    y=rv_vis["tot_bn"],
                    name="Official Reserves ($B)",
                    mode="lines+markers",
                    marker=dict(size=3.5, color=_C_CYAN),
                    line=dict(color=_C_CYAN, width=2.4),
                    fill="tozeroy",
                    fillcolor="rgba(34,211,238,0.10)",
                    hovertemplate="%{x|%Y-%m}<br>Total Reserves: $%{y:,.1f}B<extra></extra>",
                ),
                row=1,
                col=1,
            )
            r_min = float(rv_vis["tot_bn"].min())
            r_max = float(rv_vis["tot_bn"].max())
            fig_resv.update_yaxes(range=[max(0.0, r_min - 14.0), r_max + 12.0], title_text="Stock ($B)", row=1, col=1)
            _add_last_callout(fig_resv, rv_vis["report_date"].iloc[-1], float(rv_vis["tot_bn"].iloc[-1]), res_latest_txt, color=_C_CYAN, ay=-16)

            mom_vals = rv_vis["mom_bn"].fillna(0.0)
            fig_resv.add_trace(
                go.Bar(
                    x=rv_vis["report_date"],
                    y=mom_vals,
                    name="MoM Δ ($B)",
                    marker_color=[_C_GREEN if v >= 0 else _C_RED for v in mom_vals],
                    opacity=0.82,
                    hovertemplate="%{x|%Y-%m}<br>MoM Δ: $%{y:+,.2f}B<extra></extra>",
                ),
                row=2,
                col=1,
            )
            fig_resv.add_hline(y=0.0, line_dash="dash", line_color="rgba(255,255,255,0.32)", line_width=1, row=2, col=1)
            fig_resv.update_yaxes(title_text="MoM Δ", row=2, col=1)
            # Tighten x-axis end to eliminate dead Jan 2027 whitespace
            x_min = pd.Timestamp(rv_vis["report_date"].min()) - pd.Timedelta(days=12)
            x_max = pd.Timestamp(rv_vis["report_date"].max()) + pd.Timedelta(days=18)
            fig_resv.update_xaxes(range=[x_min, x_max])
    _dark_layout(fig_resv, "", yaxis_title="", height=335, legend_h=True, legend_bottom=False, right_margin=20)
    fig_resv.update_yaxes(showgrid=True, gridcolor="rgba(255,255,255,0.06)")

    # 2. External Debt & Reserve Adequacy (311Y004 + 50% Watch Threshold + Latest Callout)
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
                       mode="lines+markers", marker=dict(size=4.5), line=dict(color=_C_GOLD, width=2.3)),
            secondary_y=True,
        )
        fig_debt.add_shape(
            type="line",
            xref="paper",
            x0=0,
            x1=1,
            yref="y2",
            y0=50.0,
            y1=50.0,
            line=dict(color="rgba(250,82,82,0.58)", width=1.3, dash="dot"),
        )
        fig_debt.add_annotation(
            xref="paper",
            x=0.01,
            yref="y2",
            y=50.0,
            text="50% Watch",
            showarrow=False,
            xanchor="left",
            yanchor="bottom",
            font=dict(size=9, color=_C_RED),
        )
        if pd.notna(id_df["st_to_res_pct"].iloc[-1]):
            _add_last_callout(fig_debt, id_df["quarter"].iloc[-1], float(id_df["st_to_res_pct"].iloc[-1]), st_ratio_txt, color=_C_GOLD, secondary_y=True, ay=-16)
        st_min = float(id_df["st_to_res_pct"].dropna().min()) if id_df["st_to_res_pct"].notna().any() else 30.0
        st_max = float(id_df["st_to_res_pct"].dropna().max()) if id_df["st_to_res_pct"].notna().any() else 50.0
        fig_debt.update_yaxes(range=[max(0.0, st_min - 4.0), max(54.0, st_max + 4.0)], secondary_y=True)
    fig_debt.update_layout(barmode="stack")
    _dark_layout(fig_debt, "", yaxis_title="USD Bn", height=335, legend_h=True, legend_bottom=False, right_margin=52)
    fig_debt.update_yaxes(title_text="ST Debt / Res (%)", showgrid=False, secondary_y=True)

    # 3. Quarterly IIP Stock Balance Sheet (311Y001 — Pinned Bold Total + Zero Clipping!)
    fig_iip = go.Figure()
    iip_tbl_node: Any = html.Div()
    if iip_df is not None and not iip_df.empty:
        id_df = iip_df.sort_values("report_date")
        fig_iip.add_trace(go.Bar(x=id_df["quarter"], y=id_df["assets_usd_mn"]/1000.0, name="External Assets", marker_color=_C_GREEN, opacity=0.80))
        fig_iip.add_trace(go.Bar(x=id_df["quarter"], y=-id_df["liab_usd_mn"]/1000.0, name="External Liabilities", marker_color=_C_RED, opacity=0.75))
        fig_iip.add_trace(go.Scatter(x=id_df["quarter"], y=id_df["net_iip_usd_mn"]/1000.0, name="Net IIP (NFA)", mode="lines+markers", line=dict(color=_C_GOLD, width=2.5)))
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
            compact=True,
            show_toolbar=False,
            pin_bottom_rows_count=1,
            col_widths={
                "Category (Bn USD)": "196px",
                "Assets": "104px",
                "Liabilities": "104px",
                "Net (A − L)": "112px",
            },
            cond_styles=[
                {"if": {"filter_query": '{Category (Bn USD)} contains "TOTAL"'}, "fontWeight": "800", "backgroundColor": "#1d2536", "color": _C_GOLD},
                {"if": {"column_id": "Net (A − L)", "filter_query": '{Net (A − L)} contains "+"'}, "color": _C_GREEN, "fontWeight": "700"},
                {"if": {"column_id": "Net (A − L)", "filter_query": '{Net (A − L)} contains "-"'}, "color": _C_RED, "fontWeight": "700"},
            ],
        )
    fig_iip.update_layout(barmode="relative")
    _dark_layout(fig_iip, "", yaxis_title="USD Bn", height=300, legend_h=True, legend_bottom=False)

    # 4. KOSPI Foreign Holdings & Forward Hedge Scenario Matrix (strictly PIT-safe)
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
        compact=True,
        show_toolbar=False,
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
            "Δ Holdings (tn)": f"+{r['portfolio_gain_tn_krw']:,.1f}",
            "5% Hedge (tn)": f"{r['fwd_demand_5pct_tn_krw']:.1f}",
            "7.5% Hedge (tn)": f"{r['fwd_demand_7_5pct_tn_krw']:.1f}",
            "10% Hedge (tn)": f"{r['fwd_demand_10pct_tn_krw']:.1f}",
            "7.5% ($B)": f"${r['fwd_demand_7_5pct_usd_bn']:.1f}B",
            "10% ($B)": f"${r['fwd_demand_10pct_usd_bn']:.1f}B",
        })
    scen_tbl = (
        _styled_table(
            scen_rows,
            [{"name": k, "id": k} for k in scen_rows[0].keys()],
            left_cols=["KOSPI Rally"],
            compact=True,
            show_toolbar=False,
            cond_styles=[
                {"if": {"column_id": "10% ($B)"}, "color": _C_GOLD, "fontWeight": "700"},
                {"if": {"column_id": "7.5% ($B)"}, "color": _C_CYAN, "fontWeight": "700"},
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
        # Row 1 — VISUAL-FIRST POLICY & RESERVE ADEQUACY ABOVE THE FOLD
        dbc.Row([
            dbc.Col(_card_panel([
                _section_header(
                    f"Official FX Reserves ({res_latest_txt}) & MoM Δ",
                    "Zoomed total stock + zero-aligned MoM Δ bars (excludes forward book).",
                    [("732Y001", "final"), ("BOK–NPS Swap: $65B", "flash")],
                ),
                dcc.Graph(figure=fig_resv, config={"displayModeBar": False}),
            ]), lg=6),
            dbc.Col(_card_panel([
                _section_header(
                    f"External Debt & Reserve Adequacy (ST/Res: {st_ratio_txt})",
                    "Quarterly gross vs. short-term external debt relative to reserve assets (50% watch line).",
                    [("311Y004", "final")],
                ),
                dcc.Graph(figure=fig_debt, config={"displayModeBar": False}),
            ]), lg=6),
        ], className="g-2"),

        # Row 2 — Segmented Drawer (Quarterly IIP | Forward Hedge Matrix | Microstructure)
        _card_panel([
            html.Div(
                dbc.Tabs(
                    [
                        dbc.Tab(
                            dbc.Row(
                                [
                                    dbc.Col([
                                        _section_header("Quarterly IIP — Assets, Liabilities & NFA", "Stock denominator behind hedge-ratio & valuation flows (USD Bn).", [("311Y001", "final")]),
                                        dcc.Graph(figure=fig_iip, config={"displayModeBar": False}),
                                    ], lg=6),
                                    dbc.Col(html.Div(iip_tbl_node, className="pt-2"), lg=6),
                                ],
                                className="g-3 align-items-center pt-2",
                            ),
                            label="Quarterly IIP Stock Balance Sheet",
                            tab_id="tab-hd-iip",
                        ),
                        dbc.Tab(
                            html.Div(
                                [
                                    _section_header(
                                        "KOSPI Foreign Ownership & Forward Hedge Tail-Risk Matrix",
                                        f"Anchor — Base KOSPI: {kospi_disp} | Foreign Holdings: {hold_disp}{hold_usd_disp} | Latest: {latest_h_period}",
                                        [("802Y001 / FSS", "live"), ("Model", "model")],
                                    ),
                                    html.Div(id="fwd-hedge-matrix-container", children=[
                                        dbc.Row([
                                            dbc.Col([html.Small("KOSPI Foreign Ownership History (tn KRW)", className="text-muted fw-bold d-block mb-1"), hist_tbl], lg=12, className="mb-2"),
                                            dbc.Col([html.Small("Dynamic Forward Hedge USD Demand Matrix", style={"color": _C_GOLD}, className="fw-bold d-block mb-1"), scen_tbl], lg=12),
                                        ]),
                                    ]),
                                ],
                                className="pt-2",
                            ),
                            label="KOSPI Ownership & Forward Hedge Matrix",
                            tab_id="tab-hd-fwd",
                        ),
                        dbc.Tab(
                            html.Div(
                                [
                                    _section_header("Domestic Equity Microstructure & Retail Margin Leverage", "Leveraged/inverse ETF dealer rebalancing convexity & official KOFIA credit margin balance.", [("901Y056/S23E", "final")]),
                                    html.Div(id="microstructure-container", children=microstructure_node),
                                ],
                                className="pt-2",
                            ),
                            label="Equity Microstructure & KOFIA Margin",
                            tab_id="tab-hd-micro",
                        ),
                    ],
                    id="kr-hedging-subtabs",
                    active_tab="tab-hd-iip",
                ),
                className="kr-subtabs",
            )
        ]),
    ])
