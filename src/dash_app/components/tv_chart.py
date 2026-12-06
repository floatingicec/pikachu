# -*- coding: utf-8 -*-
"""Shared Theme-Reactive TradingView Lightweight Charts Component (v4.2.3).

Renders ultra-fast, GPU-accelerated HTML5 Canvas financial charts using the
locally vendored standalone bundle (`assets/02_lightweight-charts.standalone.production.js`)
and client bridge (`assets/tv_chart_bridge.js`).

Features:
- Zero external CDN dependency, zero Shadow DOM.
- Automatically reacts to all 10 Pikachu themes (dark & light) via CSS tokens.
- Supports OHLC candlesticks, Area/Line close series, secondary histogram
  overlays (e.g. TD Sequential Setup or Volume), SMA-20 toggle, native markers,
  horizontal price lines (stops / support / resistance), 60 FPS crosshair legend,
  range presets (1M/3M/6M/1Y/ALL), Log scale toggle, Fit, and instant PNG export.
"""

from __future__ import annotations

import datetime as _dt
import json as _json
import math as _math
import uuid as _uuid
from typing import Any, Mapping, Sequence

import pandas as pd
from dash import html


def _safe_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    return f if _math.isfinite(f) else None


def _format_time(val: Any) -> str | int | None:
    """Normalize date/timestamp to TradingView 'YYYY-MM-DD' string or UTC seconds."""
    if val is None:
        return None
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        if not _math.isfinite(float(val)):
            return None
        return int(val)
    if isinstance(val, pd.Timestamp):
        if pd.isna(val):
            return None
        if val.hour or val.minute or val.second:
            return int(val.timestamp())
        return val.strftime("%Y-%m-%d")
    if isinstance(val, _dt.datetime):
        if val.hour or val.minute or val.second:
            return int(val.timestamp())
        return val.strftime("%Y-%m-%d")
    if isinstance(val, _dt.date):
        return val.isoformat()
    txt = str(val).strip()
    if not txt or txt.lower() in ("nat", "nan", "none"):
        return None
    try:
        ts = pd.to_datetime(txt)
        if pd.isna(ts):
            return None
        if ts.hour or ts.minute or ts.second:
            return int(ts.timestamp())
        return ts.strftime("%Y-%m-%d")
    except Exception:
        return txt


def _dedupe_sort_by_time(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Lightweight Charts requires strictly ascending unique timestamps."""
    seen: dict[str | int, dict[str, Any]] = {}
    for row in rows:
        t = row.get("time")
        if t is None:
            continue
        seen[t] = dict(row)
    return [seen[k] for k in sorted(seen.keys())]


def infer_price_precision(values: Sequence[float]) -> tuple[int, float]:
    """Choose sensible decimal precision & minMove for FX, rates, and equities."""
    finite = [abs(v) for v in values if v is not None and _math.isfinite(v) and v > 0]
    if not finite:
        return 2, 0.01
    med = sorted(finite)[len(finite) // 2]
    if med < 3.0:
        return 4, 0.0001
    if med < 25.0:
        return 3, 0.001
    return 2, 0.01


def build_ohlc_records(
    df: pd.DataFrame,
    *,
    date_col: str = "trade_date",
    open_col: str | None = "open_price",
    high_col: str | None = "high_price",
    low_col: str | None = "low_price",
    close_col: str = "close_price",
) -> tuple[list[dict[str, Any]], bool]:
    """Build sanitized OHLC records; returns (records, open_inferred_from_prev_close)."""
    if df is None or df.empty or close_col not in df.columns:
        return [], False

    work = df.copy()
    if date_col in work.columns:
        dates = work[date_col].tolist()
    else:
        dates = work.index.tolist()

    has_open = bool(open_col and open_col in work.columns and work[open_col].notna().any())
    has_hl = bool(
        high_col and low_col
        and high_col in work.columns and low_col in work.columns
        and work[high_col].notna().any() and work[low_col].notna().any()
    )

    closes = work[close_col].tolist()
    opens = work[open_col].tolist() if has_open else [None] * len(work)
    highs = work[high_col].tolist() if has_hl else closes
    lows = work[low_col].tolist() if has_hl else closes

    # Dedupe & sort chronologically first so inferred prev_close opens follow true time order
    ordered: dict[str | int, tuple[Any, Any, Any, float]] = {}
    for d, o_raw, h_raw, l_raw, c_raw in zip(dates, opens, highs, lows, closes):
        t = _format_time(d)
        c = _safe_float(c_raw)
        if t is None or c is None:
            continue
        ordered[t] = (o_raw, h_raw, l_raw, c)

    raw_rows: list[dict[str, Any]] = []
    prev_close: float | None = None
    for t in sorted(ordered.keys()):
        o_raw, h_raw, l_raw, c = ordered[t]
        h = _safe_float(h_raw)
        lo = _safe_float(l_raw)
        o = _safe_float(o_raw)
        if o is None:
            o = prev_close if prev_close is not None else c
        if h is None:
            h = max(o, c)
        if lo is None:
            lo = min(o, c)
        if lo > h:
            lo, h = h, lo
        # Clamp inferred open inside real [low, high] range so wicks stay truthful
        if not has_open:
            o = min(max(o, lo), h)
        else:
            h = max(h, o, c)
            lo = min(lo, o, c)
        raw_rows.append({"time": t, "open": o, "high": h, "low": lo, "close": c})
        prev_close = c

    return raw_rows, (not has_open and has_hl)


def build_line_records(
    dates: Sequence[Any],
    values: Sequence[Any],
) -> list[dict[str, Any]]:
    raw: list[dict[str, Any]] = []
    for d, v in zip(dates, values):
        t = _format_time(d)
        fv = _safe_float(v)
        if t is not None and fv is not None:
            raw.append({"time": t, "value": fv})
    return _dedupe_sort_by_time(raw)


def create_tv_chart(
    *,
    id: str | None = None,
    title: str | None = None,
    subtitle: str | None = None,
    badge_text: str = "TRADINGVIEW",
    height: int = 470,
    ohlc: Sequence[Mapping[str, Any]] | None = None,
    area_data: Sequence[Mapping[str, Any]] | None = None,
    default_mode: str = "candles",
    open_inferred: bool = False,
    histogram: Mapping[str, Any] | None = None,
    line_series: Sequence[Mapping[str, Any]] = (),
    markers: Sequence[Mapping[str, Any]] = (),
    price_lines: Sequence[Mapping[str, Any]] = (),
    bar_meta: Mapping[str, Mapping[str, Any]] | None = None,
    precision: int | None = None,
    min_move: float | None = None,
    show_sma_toggle: bool = True,
    default_sma: bool = False,
    default_range: str = "ALL",
    png_filename: str | None = None,
    extra_toolbar: Any = None,
    class_name: str = "",
) -> html.Div:
    """Create a theme-aware TradingView Lightweight Charts Canvas component."""
    chart_id = id or f"stitch-tv-{_uuid.uuid4().hex[:10]}"
    clean_ohlc = _dedupe_sort_by_time(ohlc or [])
    clean_area = _dedupe_sort_by_time(area_data or [])
    if not clean_area and clean_ohlc:
        clean_area = [{"time": r["time"], "value": r["close"]} for r in clean_ohlc]

    has_ohlc = bool(clean_ohlc)
    mode = "candles" if (has_ohlc and default_mode == "candles") else "area"

    sample_vals = [float(r["close"]) for r in clean_ohlc] if clean_ohlc else [float(r["value"]) for r in clean_area]
    auto_prec, auto_mm = infer_price_precision(sample_vals)
    eff_prec = auto_prec if precision is None else int(precision)
    eff_mm = auto_mm if min_move is None else float(min_move)

    clean_hist = None
    if histogram and histogram.get("data"):
        hist_rows = _dedupe_sort_by_time(histogram["data"])
        if hist_rows:
            clean_hist = {
                "name": str(histogram.get("name", "Overlay")),
                "data": hist_rows,
                "topMargin": float(histogram.get("topMargin", 0.78)),
                "bottomMargin": float(histogram.get("bottomMargin", 0.0)),
                "priceScaleId": str(histogram.get("priceScaleId", "hist")),
            }

    clean_lines: list[dict[str, Any]] = []
    for ls in line_series:
        pts = _dedupe_sort_by_time(ls.get("data") or [])
        if pts:
            clean_lines.append({
                "name": str(ls.get("name", "Series")),
                "data": pts,
                "color": ls.get("color"),
                "lineWidth": int(ls.get("lineWidth", 2)),
                "lineStyle": int(ls.get("lineStyle", 0)),
            })

    clean_markers: list[dict[str, Any]] = []
    for m in markers:
        t = _format_time(m.get("time"))
        if t is None:
            continue
        clean_markers.append({
            "time": t,
            "position": str(m.get("position", "aboveBar")),
            "color": str(m.get("color", "#f59e0b")),
            "shape": str(m.get("shape", "circle")),
            "text": str(m.get("text", "")),
            "size": int(m.get("size", 1)),
        })
    clean_markers.sort(key=lambda item: item["time"])

    clean_price_lines: list[dict[str, Any]] = []
    for pl in price_lines:
        px = _safe_float(pl.get("price"))
        if px is None:
            continue
        clean_price_lines.append({
            "price": px,
            "color": str(pl.get("color", "#f59e0b")),
            "title": str(pl.get("title", "")),
            "lineWidth": int(pl.get("lineWidth", 1)),
            "lineStyle": int(pl.get("lineStyle", 2)),  # 2 = dashed
        })

    n_bars = len(clean_ohlc) if clean_ohlc else len(clean_area)
    fname = png_filename or f"{chart_id}.png"

    payload = {
        "id": chart_id,
        "mode": mode,
        "hasOhlc": has_ohlc,
        "openInferred": bool(open_inferred),
        "ohlc": clean_ohlc,
        "area": clean_area,
        "histogram": clean_hist,
        "lines": clean_lines,
        "markers": clean_markers,
        "priceLines": clean_price_lines,
        "barMeta": dict(bar_meta) if bar_meta else {},
        "precision": eff_prec,
        "minMove": eff_mm,
        "defaultSma": bool(default_sma),
        "defaultRange": str(default_range or "ALL").upper(),
        "pngFilename": fname,
    }
    payload_json = _json.dumps(payload, separators=(",", ":"), allow_nan=False)

    left_items: list[Any] = []
    if title:
        left_items.append(html.Span(title, className="stitch-tv-title"))
    if n_bars:
        left_items.append(html.Span(f"{n_bars:,} bars", className="stitch-tv-meta"))
    if badge_text:
        left_items.append(html.Span(badge_text, className="stitch-tv-badge"))
    if subtitle:
        left_items.append(html.Span(subtitle, className="stitch-tv-sub"))

    range_btns = [
        html.Button(
            rng,
            type="button",
            className=f"stitch-tv-btn{' is-active' if rng == str(default_range).upper() else ''}",
            **{"data-tv-action": "range", "data-tv-val": rng, "data-tv-target": chart_id},
        )
        for rng in ("1M", "3M", "6M", "1Y", "ALL")
    ]

    right_items: list[Any] = []
    if extra_toolbar is not None:
        right_items.append(extra_toolbar)
    right_items.append(html.Div(range_btns, className="stitch-tv-btn-group"))

    if has_ohlc:
        right_items.append(
            html.Div(
                [
                    html.Button(
                        "Candles",
                        type="button",
                        className=f"stitch-tv-btn{' is-active' if mode == 'candles' else ''}",
                        **{"data-tv-action": "mode", "data-tv-val": "candles", "data-tv-target": chart_id},
                    ),
                    html.Button(
                        "Area",
                        type="button",
                        className=f"stitch-tv-btn{' is-active' if mode == 'area' else ''}",
                        **{"data-tv-action": "mode", "data-tv-val": "area", "data-tv-target": chart_id},
                    ),
                ],
                className="stitch-tv-btn-group",
            )
        )

    if show_sma_toggle and n_bars >= 20:
        right_items.append(
            html.Button(
                "SMA 20",
                type="button",
                className=f"stitch-tv-btn{' is-active' if default_sma else ''}",
                title="Toggle 20-bar Simple Moving Average overlay",
                **{"data-tv-action": "sma", "data-tv-target": chart_id},
            )
        )

    right_items.extend([
        html.Button(
            "Log",
            type="button",
            className="stitch-tv-btn",
            title="Toggle logarithmic price scale",
            **{"data-tv-action": "log", "data-tv-target": chart_id},
        ),
        html.Button(
            "Fit",
            type="button",
            className="stitch-tv-btn",
            title="Fit all bars to viewport",
            **{"data-tv-action": "fit", "data-tv-target": chart_id},
        ),
        html.Button(
            "PNG",
            type="button",
            className="stitch-tv-btn",
            title=f"Download chart snapshot as {fname}",
            **{"data-tv-action": "png", "data-tv-target": chart_id},
        ),
    ])

    return html.Div(
        [
            html.Div(
                [
                    html.Div(left_items, className="stitch-tv-toolbar-left"),
                    html.Div(right_items, className="stitch-tv-toolbar-right"),
                ],
                className="stitch-tv-toolbar",
            ),
            html.Div(
                [
                    html.Div(
                        "Hover chart for crosshair readout",
                        className="stitch-tv-legend",
                        **{"data-tv-legend": chart_id},
                    ),
                    html.Div(
                        id=f"{chart_id}-canvas",
                        className="stitch-tv-canvas",
                        style={"height": f"{int(height)}px", "width": "100%"},
                    ),
                ],
                className="stitch-tv-stage",
            ),
        ],
        id=chart_id,
        className=f"stitch-tv-wrapper {class_name}".strip(),
        **{
            "data-tv-chart": "1",
            "data-tv-id": chart_id,
            "data-tv-height": str(int(height)),
            "data-tv-payload": payload_json,
        },
    )
