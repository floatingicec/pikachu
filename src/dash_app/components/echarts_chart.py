# -*- coding: utf-8 -*-
"""Shared Theme-Reactive Apache ECharts v5.6 Component (Zero CDN, Zero Shadow DOM).

Uses the locally vendored bundle (`assets/03_echarts.min.js`) and client bridge
(`assets/echarts_bridge.js`). Automatically resolves `$token:<css-var-name>`
placeholders (e.g. `$token:accent-green`, `$token:bg-card`, `$token:text-primary`)
and `$alpha:<css-var-name>:<0..1>` across all 10 Pikachu themes (dark & light),
re-rendering smoothly on live theme switch with zero server roundtrip.
"""

from __future__ import annotations

import datetime as _dt
import json as _json
import math as _math
import uuid as _uuid
from typing import Any, Mapping, Sequence

import pandas as pd
from dash import html


def _sanitize_json(obj: Any) -> Any:
    """Recursively convert pandas/numpy/date scalars & strip NaN/Inf to strict JSON."""
    if obj is None or isinstance(obj, (bool, str, int)):
        return obj
    if isinstance(obj, float):
        return obj if _math.isfinite(obj) else None
    if isinstance(obj, (pd.Timestamp, _dt.datetime)):
        if pd.isna(obj):
            return None
        return obj.strftime("%Y-%m-%d %H:%M:%S") if (obj.hour or obj.minute or obj.second) else obj.strftime("%Y-%m-%d")
    if isinstance(obj, _dt.date):
        return obj.isoformat()
    if isinstance(obj, Mapping):
        return {str(k): _sanitize_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_sanitize_json(v) for v in obj]
    if hasattr(obj, "tolist") and callable(obj.tolist):
        try:
            return _sanitize_json(obj.tolist())
        except Exception:
            pass
    if hasattr(obj, "item") and callable(obj.item):
        try:
            return _sanitize_json(obj.item())
        except Exception:
            pass
    try:
        if pd.isna(obj):
            return None
    except (TypeError, ValueError):
        pass
    return str(obj)


def create_echarts_chart(
    option: Mapping[str, Any],
    *,
    id: str | None = None,
    title: str | None = None,
    meta: str | None = None,
    badge_text: str = "ECHARTS CANVAS",
    height: int = 380,
    show_toolbar: bool = True,
    show_reset_zoom: bool = False,
    png_filename: str | None = None,
    extra_toolbar: Any = None,
    class_name: str = "",
) -> html.Div:
    """Wrap an Apache ECharts option dict in a theme-aware Canvas component."""
    chart_id = id or f"stitch-ec-{_uuid.uuid4().hex[:10]}"
    fname = png_filename or f"{chart_id}.png"
    clean_opt = _sanitize_json(dict(option))
    payload = {
        "id": chart_id,
        "option": clean_opt,
        "pngFilename": fname,
    }
    payload_json = _json.dumps(payload, separators=(",", ":"), allow_nan=False)

    children: list[Any] = []
    if show_toolbar:
        left_items: list[Any] = []
        if title:
            left_items.append(html.Span(title, className="stitch-ec-title"))
        if meta:
            left_items.append(html.Span(meta, className="stitch-ec-meta"))
        if badge_text:
            left_items.append(html.Span(badge_text, className="stitch-ec-badge"))

        right_items: list[Any] = []
        if extra_toolbar is not None:
            right_items.append(extra_toolbar)
        if show_reset_zoom:
            right_items.append(
                html.Button(
                    "Reset",
                    type="button",
                    className="stitch-ec-btn",
                    title="Reset interactive zoom window",
                    **{"data-ec-action": "reset", "data-ec-target": chart_id},
                )
            )
        right_items.append(
            html.Button(
                "PNG",
                type="button",
                className="stitch-ec-btn",
                title=f"Download chart snapshot as {fname}",
                **{"data-ec-action": "png", "data-ec-target": chart_id},
            )
        )
        children.append(
            html.Div(
                [
                    html.Div(left_items, className="stitch-ec-toolbar-left"),
                    html.Div(right_items, className="stitch-ec-toolbar-right"),
                ],
                className="stitch-ec-toolbar",
            )
        )

    children.append(
        html.Div(
            id=f"{chart_id}-canvas",
            className="stitch-ec-canvas",
            style={"height": f"{int(height)}px", "width": "100%"},
        )
    )

    return html.Div(
        children,
        id=chart_id,
        className=f"stitch-ec-wrapper {class_name}".strip(),
        **{
            "data-ec-chart": "1",
            "data-ec-id": chart_id,
            "data-ec-height": str(int(height)),
            "data-ec-payload": payload_json,
        },
    )


def build_echarts_gauge(
    value: float,
    *,
    id: str | None = None,
    label: str = "",
    unit: str = "%",
    min_val: float = 0.0,
    max_val: float = 10.0,
    decimals: int = 2,
    zones: Sequence[tuple[float, str]] | None = None,
    height: int = 195,
    title: str | None = None,
    show_toolbar: bool = False,
) -> html.Div:
    """Build a crisp institutional ECharts semi-circular speedometer gauge."""
    val_num = float(value) if (value is not None and _math.isfinite(float(value))) else 0.0
    span_zones = list(zones) if zones else [
        (0.35, "$token:accent-green"),
        (0.70, "$token:accent-amber"),
        (1.0, "$token:accent-red"),
    ]
    fmt = f"{{value:.{int(decimals)}f}}{unit}" if False else f"{val_num:+.{int(decimals)}f}{unit}" if (min_val < 0 < max_val) else f"{val_num:.{int(decimals)}f}{unit}"
    option: dict[str, Any] = {
        "backgroundColor": "transparent",
        "series": [
            {
                "type": "gauge",
                "startAngle": 200,
                "endAngle": -20,
                "center": ["50%", "57%"],
                "radius": "86%",
                "min": float(min_val),
                "max": float(max_val),
                "splitNumber": 4,
                "axisLine": {
                    "lineStyle": {
                        "width": 10,
                        "color": [[float(stop), clr] for stop, clr in span_zones],
                    }
                },
                "pointer": {
                    "length": "58%",
                    "width": 3,
                    "itemStyle": {"color": "$token:text-primary"},
                },
                "anchor": {
                    "show": True,
                    "showAbove": True,
                    "size": 7,
                    "itemStyle": {"color": "$token:accent-gold"},
                },
                "axisTick": {
                    "distance": -10,
                    "length": 4,
                    "lineStyle": {"color": "$token:bg-card", "width": 1},
                },
                "splitLine": {
                    "distance": -11,
                    "length": 9,
                    "lineStyle": {"color": "$token:bg-card", "width": 2},
                },
                "axisLabel": {
                    "color": "$token:text-muted",
                    "distance": 13,
                    "fontSize": 9.5,
                    "fontFamily": "$font:data",
                },
                "title": {
                    "offsetCenter": [0, "52%"],
                    "fontSize": 9.5,
                    "fontWeight": 700,
                    "color": "$token:text-muted",
                    "fontFamily": "$font:caption",
                },
                "detail": {
                    "valueAnimation": True,
                    "formatter": fmt,
                    "color": "$token:text-primary",
                    "fontSize": 18,
                    "fontWeight": 700,
                    "fontFamily": "$font:data",
                    "offsetCenter": [0, "29%"],
                },
                "data": [{"value": round(val_num, int(decimals) + 1), "name": label}],
            }
        ],
    }
    return create_echarts_chart(
        option,
        id=id,
        title=title,
        height=height,
        show_toolbar=show_toolbar,
        class_name="stitch-ec-gauge-card",
    )


def build_echarts_multi_line(
    x_labels: Sequence[Any],
    series_specs: Sequence[Mapping[str, Any]],
    *,
    id: str | None = None,
    title: str | None = None,
    meta: str | None = None,
    y_unit: str = "",
    y_title: str = "",
    height: int = 340,
    enable_zoom: bool = True,
    zero_line: bool = False,
    png_filename: str | None = None,
    extra_toolbar: Any = None,
) -> html.Div:
    """Build a crisp interactive multi-series ECharts line/area chart with crosshair + dataZoom."""
    xs = _sanitize_json(list(x_labels))
    series_list: list[dict[str, Any]] = []
    for sp in series_specs:
        clr = sp.get("color", "$token:accent-cyan")
        s_entry: dict[str, Any] = {
            "name": str(sp.get("name", "Series")),
            "type": "line",
            "data": _sanitize_json(list(sp.get("data", []))),
            "smooth": bool(sp.get("smooth", 0.15)),
            "showSymbol": bool(sp.get("showSymbol", False)),
            "symbolSize": int(sp.get("symbolSize", 4)),
            "lineStyle": {
                "width": float(sp.get("width", 2.2)),
                "color": clr,
                "type": sp.get("dash", "solid"),
            },
            "itemStyle": {"color": clr},
            "emphasis": {"focus": "series"},
        }
        if sp.get("area_alpha"):
            alpha = float(sp["area_alpha"])
            var_name = str(clr).replace("$token:", "") if str(clr).startswith("$token:") else "accent-cyan"
            s_entry["areaStyle"] = {"color": f"$alpha:{var_name}:{alpha:.2f}"}
        if zero_line and not series_list:
            s_entry["markLine"] = {
                "silent": True,
                "symbol": "none",
                "label": {"show": False},
                "lineStyle": {"color": "$token:text-muted", "type": "dashed", "width": 1},
                "data": [{"yAxis": 0}],
            }
        series_list.append(s_entry)

    option: dict[str, Any] = {
        "backgroundColor": "transparent",
        "animationDuration": 380,
        "tooltip": {
            "trigger": "axis",
            "backgroundColor": "$token:bg-secondary",
            "borderColor": "$token:border-subtle",
            "borderWidth": 1,
            "textStyle": {"color": "$token:text-primary", "fontFamily": "$font:data", "fontSize": 11},
            "axisPointer": {
                "type": "cross",
                "lineStyle": {"color": "$alpha:accent-gold:0.65", "type": "dashed"},
                "crossStyle": {"color": "$alpha:accent-gold:0.55"},
                "label": {"backgroundColor": "$token:bg-tertiary", "color": "$token:text-primary", "fontFamily": "$font:data", "fontSize": 10},
            },
        },
        "legend": {
            "top": 6,
            "right": 14,
            "icon": "roundRect",
            "itemWidth": 12,
            "itemHeight": 4,
            "textStyle": {"color": "$token:text-secondary", "fontFamily": "$font:ui", "fontSize": 11},
        },
        "grid": {
            "left": 56,
            "right": 22,
            "top": 38,
            "bottom": 58 if enable_zoom else 34,
        },
        "xAxis": {
            "type": "category",
            "boundaryGap": False,
            "data": xs,
            "axisLine": {"lineStyle": {"color": "$token:border-subtle"}},
            "axisTick": {"show": False},
            "axisLabel": {"color": "$token:text-muted", "fontFamily": "$font:data", "fontSize": 10.5},
            "splitLine": {"show": True, "lineStyle": {"color": "$alpha:border-subtle:0.4"}},
        },
        "yAxis": {
            "type": "value",
            "name": y_title,
            "nameTextStyle": {"color": "$token:text-muted", "fontFamily": "$font:caption", "fontSize": 10, "padding": [0, 0, 0, 8]},
            "scale": True,
            "axisLine": {"show": False},
            "axisLabel": {
                "color": "$token:text-muted",
                "fontFamily": "$font:data",
                "fontSize": 10.5,
                "formatter": f"{{value}}{y_unit}",
            },
            "splitLine": {"lineStyle": {"color": "$alpha:border-subtle:0.55", "type": "dashed"}},
        },
        "series": series_list,
    }
    if enable_zoom and len(xs) > 20:
        option["dataZoom"] = [
            {"type": "inside", "start": 0, "end": 100},
            {
                "type": "slider",
                "height": 18,
                "bottom": 10,
                "borderColor": "$token:border-subtle",
                "backgroundColor": "$token:bg-secondary",
                "fillerColor": "$alpha:accent-gold:0.20",
                "handleStyle": {"color": "$token:accent-gold", "borderColor": "$token:accent-gold"},
                "textStyle": {"color": "$token:text-muted", "fontFamily": "$font:data", "fontSize": 9.5},
                "dataBackground": {
                    "lineStyle": {"color": "$token:accent-cyan", "opacity": 0.45},
                    "areaStyle": {"color": "$token:accent-cyan", "opacity": 0.12},
                },
            },
        ]

    return create_echarts_chart(
        option,
        id=id,
        title=title,
        meta=meta or (f"{len(xs):,} pts" if xs else None),
        height=height,
        show_reset_zoom=enable_zoom and len(xs) > 20,
        png_filename=png_filename,
        extra_toolbar=extra_toolbar,
    )


def build_echarts_signed_bar(
    categories: Sequence[Any],
    values: Sequence[float],
    *,
    id: str | None = None,
    title: str | None = None,
    meta: str | None = None,
    y_title: str = "",
    unit: str = " bps",
    decimals: int = 0,
    invert_colors: bool = False,
    bar_colors: Sequence[str] | None = None,
    series_name: str = "Value",
    height: int = 360,
    png_filename: str | None = None,
    extra_toolbar: Any = None,
) -> html.Div:
    """Build a crisp signed vertical bar chart (e.g. Taylor Rule gap, DV01 bucket exposure)."""
    cats = [str(c) for c in categories]
    pos_clr = "$token:accent-red" if invert_colors else "$token:accent-green"
    neg_clr = "$token:accent-green" if invert_colors else "$token:accent-red"
    custom_colors = list(bar_colors) if bar_colors is not None else None
    data_items: list[dict[str, Any]] = []
    for idx, v in enumerate(values):
        fv = float(v) if (v is not None and _math.isfinite(float(v))) else 0.0
        lbl_txt = f"{fv:+.{int(decimals)}f}{unit.rstrip()}" if decimals > 0 else f"{fv:+.0f}{unit}"
        item_clr = (
            str(custom_colors[idx])
            if (custom_colors is not None and idx < len(custom_colors) and custom_colors[idx])
            else (pos_clr if fv >= 0 else neg_clr)
        )
        data_items.append({
            "value": round(fv, max(2, int(decimals))),
            "itemStyle": {
                "color": item_clr,
                "borderRadius": [3, 3, 0, 0] if fv >= 0 else [0, 0, 3, 3],
            },
            "label": {
                "show": len(cats) <= 24,
                "position": "top" if fv >= 0 else "bottom",
                "formatter": lbl_txt,
                "color": "$token:text-secondary",
                "fontFamily": "$font:data",
                "fontSize": 9.5,
                "fontWeight": 600,
            },
        })

    option: dict[str, Any] = {
        "backgroundColor": "transparent",
        "animationDuration": 360,
        "tooltip": {
            "trigger": "axis",
            "axisPointer": {"type": "shadow", "shadowStyle": {"color": "$alpha:accent-gold:0.09"}},
            "backgroundColor": "$token:bg-secondary",
            "borderColor": "$token:border-subtle",
            "borderWidth": 1,
            "textStyle": {"color": "$token:text-primary", "fontFamily": "$font:data", "fontSize": 11.5},
        },
        "grid": {"left": 62, "right": 20, "top": 36, "bottom": 42},
        "xAxis": {
            "type": "category",
            "data": cats,
            "axisLine": {"lineStyle": {"color": "$token:border-subtle"}},
            "axisTick": {"show": False},
            "axisLabel": {"color": "$token:text-primary", "fontFamily": "$font:data", "fontSize": 10.5, "fontWeight": 600},
        },
        "yAxis": {
            "type": "value",
            "name": y_title,
            "nameTextStyle": {"color": "$token:text-muted", "fontFamily": "$font:caption", "fontSize": 10},
            "axisLine": {"show": False},
            "axisLabel": {"color": "$token:text-muted", "fontFamily": "$font:data", "fontSize": 10.5},
            "splitLine": {"lineStyle": {"color": "$alpha:border-subtle:0.55", "type": "dashed"}},
        },
        "series": [
            {
                "name": series_name,
                "type": "bar",
                "barMaxWidth": 38,
                "data": data_items,
                "markLine": {
                    "silent": True,
                    "symbol": "none",
                    "label": {"show": False},
                    "lineStyle": {"color": "$token:text-muted", "width": 1},
                    "data": [{"yAxis": 0}],
                },
            }
        ],
    }

    return create_echarts_chart(
        option,
        id=id,
        title=title,
        meta=meta or f"{len(cats)} bars",
        height=height,
        png_filename=png_filename,
        extra_toolbar=extra_toolbar,
    )
