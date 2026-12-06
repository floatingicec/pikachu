"""
J.P. Morgan / FINOS Perspective WebAssembly Grid & Pivot Component for Plotly Dash.

Serializes pandas DataFrames into compact Apache Arrow IPC binary streams using
`pyarrow` (0 extra Python dependencies) and mounts an interactive `<perspective-viewer>`
Web Component with automatic financial heatmap/color-bar formatting and a
synchronized `dash_table.DataTable` fallback for headless tests and offline environments.
"""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import json
import math
import re
from typing import Any

from dash import dash_table, html
import dash_bootstrap_components as dbc
import numpy as np
import pandas as pd
import pyarrow as pa

# Columns that receive full background color gradients (Z-scores, composite signals, percentiles)
_GRADIENT_PATTERNS = re.compile(
    r"(z-score|zscore|composite|signal|percentile|corr|beta|sharpe|efficiency)",
    re.IGNORECASE,
)

# Columns that receive positive/negative in-cell bar gauges (carry, bps, points, slopes, PnL, returns)
_BAR_PATTERNS = re.compile(
    r"(carry|spread|basis|bps|jump|slope|pts_per_day|pts/d|adjustment|diff|adv|pnl|return|prem|roll)",
    re.IGNORECASE,
)

# Hidden numeric sort column injected into Arrow payloads when a tenor column is detected
_TENOR_SORT_COL = "_tenor_order"

_TENOR_COL_NAME_RE = re.compile(r"(tenor|maturity|term|bucket|pillar)", re.IGNORECASE)
_TENOR_SIMPLE_RE = re.compile(
    r"^(\d+(?:\.\d+)?)\s*(D|DAY|DAYS|W|WK|WKS|WEEK|WEEKS|M|MO|MOS|MTH|MTHS|MONTH|MONTHS|Y|YR|YRS|YEAR|YEARS)$"
)
_TENOR_FWD_RE = re.compile(
    r"^(\d+(?:\.\d+)?)(D|W|M|Y)(\d+(?:\.\d+)?)(D|W|M|Y)$"
)

_TENOR_SPECIAL_YEARS: dict[str, float] = {
    "SPOT": 0.0,
    "O/N": 1.0 / 365.0,
    "ON": 1.0 / 365.0,
    "O/NIGHT": 1.0 / 365.0,
    "T/N": 2.0 / 365.0,
    "TN": 2.0 / 365.0,
    "S/N": 3.0 / 365.0,
    "SN": 3.0 / 365.0,
    "SW": 7.0 / 365.0 - 2e-9,
}


def _unit_to_years(val: float, unit: str) -> float:
    if unit in ("D", "DAY", "DAYS"):
        return val / 365.0 - 3e-9
    if unit in ("W", "WK", "WKS", "WEEK", "WEEKS"):
        return (val * 7.0) / 365.0 - 2e-9
    if unit in ("M", "MO", "MOS", "MTH", "MTHS", "MONTH", "MONTHS"):
        return val / 12.0 - 1e-9
    return val


def _parse_tenor_years(val: Any) -> float | None:
    """Parse a financial tenor label (e.g. 'O/N', '3M', '9M', '10M', '1Y', '10Y', '5Y5Y') into years."""
    if val is None or isinstance(val, (bool, int, float, np.number, dt.date, dt.datetime)):
        return None
    s = str(val).strip().upper().rstrip("*")
    if not s:
        return None
    if s in _TENOR_SPECIAL_YEARS:
        return _TENOR_SPECIAL_YEARS[s]
    m = _TENOR_SIMPLE_RE.match(s)
    if m:
        return _unit_to_years(float(m.group(1)), m.group(2))
    mf = _TENOR_FWD_RE.match(s)
    if mf:
        start_y = _unit_to_years(float(mf.group(1)), mf.group(2))
        len_y = _unit_to_years(float(mf.group(3)), mf.group(4))
        return start_y + len_y * 1e-4
    return None


def _detect_tenor_column(df: pd.DataFrame) -> str | None:
    """Return the first string column whose values are predominantly financial tenor labels."""
    candidates: list[tuple[int, str]] = []
    for col in df.columns:
        s = df[col]
        if pd.api.types.is_numeric_dtype(s) or pd.api.types.is_bool_dtype(s) or pd.api.types.is_datetime64_any_dtype(s):
            continue
        non_empty = [v for v in s if v is not None and not (isinstance(v, float) and np.isnan(v)) and str(v).strip() != ""]
        if len(non_empty) < 2:
            continue
        parsed = [_parse_tenor_years(v) for v in non_empty]
        valid = [p for p in parsed if p is not None]
        if len(valid) / len(non_empty) >= 0.7 and len(set(valid)) >= 2:
            priority = 0 if _TENOR_COL_NAME_RE.search(str(col)) else 1
            candidates.append((priority, str(col)))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    return candidates[0][1]


def _normalise_input_df(value: Any) -> pd.DataFrame:
    if value is None:
        return pd.DataFrame()
    if hasattr(value, "data") and isinstance(value.data, pd.DataFrame):
        value = value.data
    if isinstance(value, pd.DataFrame):
        df = value.copy()
    else:
        df = pd.DataFrame(value)
    if df.index.name or not isinstance(df.index, pd.RangeIndex):
        df = df.reset_index()
    df.columns = [str(c) for c in df.columns]
    return df


def _format_temporal_object(val: Any) -> str:
    if isinstance(val, dt.datetime):
        return val.isoformat()
    if isinstance(val, dt.date):
        return val.isoformat()[:10]
    return str(val)


def _sanitize_for_arrow(df: pd.DataFrame) -> pd.DataFrame:
    """Ensure all columns have clean Arrow-compatible types (convert date/object mixes cleanly)."""
    clean = df.copy()
    for col in clean.columns:
        s = clean[col]
        if pd.api.types.is_object_dtype(s):
            non_null = s.dropna()
            if not non_null.empty and all(isinstance(v, (dt.date, dt.datetime)) for v in non_null):
                clean[col] = non_null.map(_format_temporal_object).reindex(s.index, fill_value="")
            else:
                clean[col] = s.where(s.notna(), "").astype(str)
    return clean


def _sanitize_scalar_for_json(val: Any) -> Any:
    if val is None or val is pd.NA or val is pd.NaT:
        return None
    if isinstance(val, (bool, np.bool_)):
        return bool(val)
    if isinstance(val, (int, np.integer)):
        return int(val)
    if isinstance(val, (float, np.floating)):
        fval = float(val)
        return fval if math.isfinite(fval) else None
    if isinstance(val, dt.datetime):
        return val.isoformat()
    if isinstance(val, dt.date):
        return val.isoformat()[:10]
    try:
        if pd.isna(val):
            return None
    except (TypeError, ValueError):
        pass
    return val


def _clean_records_for_json(df: pd.DataFrame) -> list[dict[str, Any]]:
    """Convert DataFrame rows into JSON-safe dicts with pd.NA/NaN/non-finite values mapped to None."""
    return [
        {str(key): _sanitize_scalar_for_json(val) for key, val in row.items()}
        for row in df.to_dict("records")
    ]


def _arrow_b64_from_sanitized(clean_df: pd.DataFrame) -> str:
    if clean_df.empty:
        return ""
    table = pa.Table.from_pandas(clean_df, preserve_index=False)
    sink = pa.BufferOutputStream()
    with pa.ipc.new_stream(sink, table.schema) as writer:
        writer.write_table(table)
    buf = sink.getvalue()
    return base64.b64encode(buf.to_pybytes()).decode("ascii")


def dataframe_to_arrow_b64(df: pd.DataFrame) -> str:
    """Serialize a pandas DataFrame into a base64-encoded Apache Arrow IPC stream."""
    if df is None or df.empty:
        return ""
    return _arrow_b64_from_sanitized(_sanitize_for_arrow(df))


def infer_perspective_config(
    df: pd.DataFrame,
    group_by: list[str] | None = None,
    split_by: list[str] | None = None,
    sort: list[list[str]] | None = None,
    plugin: str = "Datagrid",
    expressions: dict[str, str] | None = None,
) -> dict[str, Any]:
    """
    Build a FINOS `<perspective-viewer>` restore configuration with automatic
    financial color bars, background gradients, and number formatting.
    """
    col_configs: dict[str, dict[str, Any]] = {}
    aggregates: dict[str, str] = {}

    for col in df.columns:
        col_str = str(col)
        s = df[col]
        if pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s):
            valid = pd.to_numeric(s, errors="coerce").dropna()
            finite_vals = valid[np.isfinite(valid.to_numpy(dtype=float))]
            max_abs = float(finite_vals.abs().max()) if not finite_vals.empty else 10.0
            max_abs = max(max_abs, 1e-4)

            is_int = pd.api.types.is_integer_dtype(s)
            decimals = (
                0
                if is_int
                else (2 if "bps" in col_str.lower() or "%" in col_str or "z-score" in col_str.lower() or "$" in col_str else 4)
            )

            c_entry: dict[str, Any] = {
                "fixed": decimals,
            }
            if _GRADIENT_PATTERNS.search(col_str):
                c_entry["number_bg_mode"] = "gradient"
                c_entry["bg_gradient"] = round(max_abs, 4)
                c_entry["pos_bg_color"] = "#0b5d3b"
                c_entry["neg_bg_color"] = "#6e1b26"
            elif _BAR_PATTERNS.search(col_str):
                c_entry["number_fg_mode"] = "bar"
                c_entry["fg_gradient"] = round(max_abs, 4)
                c_entry["pos_fg_color"] = "#00e676"
                c_entry["neg_fg_color"] = "#ff5252"

            col_configs[col_str] = c_entry
            aggregates[col_str] = "sum" if any(k in col_str.lower() for k in ("pnl", "days", "count", "obs")) else "avg"
        else:
            aggregates[col_str] = "distinct count"

    valid_group_by = [g for g in (group_by or []) if g in df.columns]
    valid_split_by = [s for s in (split_by or []) if s in df.columns]
    valid_sort = [s for s in (sort or []) if len(s) == 2 and s[0] in df.columns]

    return {
        "plugin": plugin,
        "theme": "Pro Dark",
        "group_by": valid_group_by,
        "split_by": valid_split_by,
        "sort": valid_sort,
        "columns": [str(c) for c in df.columns],
        "aggregates": aggregates,
        "expressions": expressions or {},
        "plugin_config": {
            "columns": col_configs,
            "editable": False,
            "scroll_lock": False,
        },
    }


def build_fallback_conditional_styles(df: pd.DataFrame) -> list[dict[str, Any]]:
    """
    Generate Dash `style_data_conditional` heatmap rules so the fallback DataTable
    also displays institutional green/red financial formatting.
    """
    rules: list[dict[str, Any]] = []
    for col in df.columns:
        col_str = str(col)
        s = df[col]
        if pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s):
            if _GRADIENT_PATTERNS.search(col_str) or _BAR_PATTERNS.search(col_str):
                rules.append(
                    {
                        "if": {"filter_query": f"{{{col_str}}} > 0", "column_id": col_str},
                        "color": "#00e676",
                        "fontWeight": "600",
                    }
                )
                rules.append(
                    {
                        "if": {"filter_query": f"{{{col_str}}} < 0", "column_id": col_str},
                        "color": "#ff5252",
                        "fontWeight": "600",
                    }
                )
    return rules


class PerspectiveGridContainer(html.Div):
    """
    Subclass of `dash.html.Div` that exposes `.data` and `.columns` attributes
    from the underlying fallback `DataTable`, maintaining 100% compatibility
    with existing Dash unit tests that inspect `table.data`.
    """

    def __init__(self, *args: Any, _records: list[dict[str, Any]] | None = None, _columns: list[dict[str, Any]] | None = None, **kwargs: Any):
        super().__init__(*args, **kwargs)
        self.data = _records if _records is not None else []
        self.columns = _columns if _columns is not None else []


def create_perspective_grid(
    df: Any,
    table_id: str | None = None,
    title: str | None = None,
    height: int = 420,
    group_by: list[str] | None = None,
    split_by: list[str] | None = None,
    sort: list[list[str]] | None = None,
    plugin: str = "Datagrid",
    expressions: dict[str, str] | None = None,
    page_size: int = 20,
    extra_conditional_styles: list[dict[str, Any]] | None = None,
) -> PerspectiveGridContainer | dbc.Alert:
    """
    Create a hybrid J.P. Morgan Perspective WASM Viewer + Dash fallback DataTable.
    """
    norm_df = _normalise_input_df(df)
    if norm_df.empty:
        return dbc.Alert("No rows returned.", color="warning")

    clean_df = _sanitize_for_arrow(norm_df)
    tenor_col = _detect_tenor_column(norm_df)
    arrow_df = clean_df
    if tenor_col is not None and _TENOR_SORT_COL not in clean_df.columns:
        arrow_df = clean_df.copy()
        arrow_df[_TENOR_SORT_COL] = (
            norm_df[tenor_col]
            .map(lambda v: _parse_tenor_years(v) if _parse_tenor_years(v) is not None else 999999.0)
            .astype(float)
        )
    arrow_b64 = _arrow_b64_from_sanitized(arrow_df)
    psp_config = infer_perspective_config(
        norm_df,
        group_by=group_by,
        split_by=split_by,
        sort=sort,
        plugin=plugin,
        expressions=expressions,
    )
    if tenor_col is not None and _TENOR_SORT_COL in arrow_df.columns:
        psp_config["aggregates"][_TENOR_SORT_COL] = "min"
        if not psp_config["sort"]:
            psp_config["sort"] = [[_TENOR_SORT_COL, "asc"]]

    records = _clean_records_for_json(clean_df)
    dt_columns = []
    for col in norm_df.columns:
        col_str = str(col)
        col_def: dict[str, Any] = {"name": col_str, "id": col_str}
        if pd.api.types.is_numeric_dtype(norm_df[col]) and not pd.api.types.is_bool_dtype(norm_df[col]):
            decimals = psp_config["plugin_config"]["columns"].get(col_str, {}).get("fixed", 4)
            col_def.update({"type": "numeric", "format": {"specifier": f".{decimals}f"}})
        dt_columns.append(col_def)

    cols_digest = hashlib.md5("|".join(norm_df.columns).encode("utf-8")).hexdigest()[:8]
    base_id = table_id or f"psp-grid-{cols_digest}"

    fallback_dt = dash_table.DataTable(
        id=base_id,
        data=records,
        columns=dt_columns,
        page_size=page_size,
        sort_action="native",
        filter_action="native",
        style_table={"overflowX": "auto"},
        style_cell={
            "backgroundColor": "rgb(28, 33, 43)",
            "color": "#e6edf3",
            "textAlign": "left",
            "minWidth": "90px",
            "maxWidth": "240px",
            "whiteSpace": "normal",
            "fontFamily": "JetBrains Mono, Consolas, monospace",
            "fontSize": "12px",
            "padding": "6px 10px",
        },
        style_header={
            "backgroundColor": "rgb(18, 22, 30)",
            "color": "#00d4ff",
            "fontWeight": "bold",
            "borderBottom": "1px solid #30363d",
        },
        style_data_conditional=build_fallback_conditional_styles(norm_df) + list(extra_conditional_styles or []),
    )

    toolbar = html.Div(
        [
            html.Span(
                title or "Interactive Perspective Grid",
                className="psp-toolbar-title text-info fw-bold small me-auto",
            ),
            html.Span(
                f"{len(norm_df):,} rows × {len(norm_df.columns)} cols",
                className="text-muted small me-2",
            ),
            html.Button("Grid", className="psp-mode-btn btn btn-outline-info btn-sm py-0 px-2 me-1", **{"data-psp-action": "grid"}),
            html.Button("Pivot / Group", className="psp-mode-btn btn btn-outline-secondary btn-sm py-0 px-2 me-1", **{"data-psp-action": "pivot"}),
            html.Button("Bar", className="psp-mode-btn btn btn-outline-secondary btn-sm py-0 px-2 me-1", **{"data-psp-action": "bar"}),
            html.Button("Line", className="psp-mode-btn btn btn-outline-secondary btn-sm py-0 px-2 me-1", **{"data-psp-action": "line"}),
            html.Button("Scatter", className="psp-mode-btn btn btn-outline-secondary btn-sm py-0 px-2 me-1", **{"data-psp-action": "scatter"}),
            html.Button("Heatmap", className="psp-mode-btn btn btn-outline-secondary btn-sm py-0 px-2 me-1", **{"data-psp-action": "heatmap"}),
            html.Button("Treemap", className="psp-mode-btn btn btn-outline-secondary btn-sm py-0 px-2 me-1", **{"data-psp-action": "treemap"}),
            html.Button("CSV", className="psp-mode-btn btn btn-outline-success btn-sm py-0 px-2", **{"data-psp-action": "csv"}),
        ],
        className="psp-toolbar d-flex align-items-center mb-1 px-2 py-1 rounded-top",
    )

    viewer_slot = html.Div(
        className="psp-viewer-slot",
        style={"height": f"{int(height)}px", "width": "100%", "display": "none"},
    )

    fallback_slot = html.Div(
        fallback_dt,
        className="psp-fallback-slot",
    )

    return PerspectiveGridContainer(
        [toolbar, viewer_slot, fallback_slot],
        id=f"{base_id}-psp-wrapper",
        className="psp-grid-container mb-3",
        _records=records,
        _columns=dt_columns,
        **{
            "data-table-id": base_id,
            "data-arrow-b64": arrow_b64,
            "data-psp-config": json.dumps(psp_config, allow_nan=False),
            "data-psp-height": str(int(height)),
        },
    )


_PLAIN_NUMBER_RE = re.compile(r"^\s*[+-]?(?:\d+\.?\d*|\.\d+)\s*$")


def _coerce_plain_numeric_strings(df: pd.DataFrame) -> pd.DataFrame:
    """Convert object columns whose non-empty values are all plain numbers into float/int for OLAP & D3FC charting."""
    out = df.copy()
    for col in out.columns:
        s = out[col]
        if not pd.api.types.is_object_dtype(s):
            continue
        non_empty = [v for v in s if v is not None and not (isinstance(v, float) and np.isnan(v)) and str(v).strip() != ""]
        if not non_empty:
            continue
        if all(isinstance(v, (int, float, np.number)) or (isinstance(v, str) and _PLAIN_NUMBER_RE.match(v)) for v in non_empty):
            converted = pd.to_numeric(s, errors="coerce")
            if converted.notna().any():
                out[col] = converted
    return out


def PerspectiveDataTable(**kwargs: Any) -> Any:
    """
    Drop-in J.P. Morgan Perspective replacement for read-only `dash_table.DataTable(...)` calls.

    Safety rules:
    - If `editable=True`, `row_selectable`, `row_deletable`, `dropdown`, or empty `data`
      (e.g., a layout placeholder updated via `Output(id, 'data')`) is provided, delegates
      directly to `dash_table.DataTable(**kwargs)` with zero behavioral change.
    - Otherwise builds a `PerspectiveGridContainer` with Arrow IPC streaming, automatic
      financial color bars/gradients, Pivot/Bar/Line/Scatter/Heatmap/Treemap D3FC presets,
      and full `.data`/`.columns` backward compatibility.
    """
    is_interactive = bool(
        kwargs.get("editable")
        or kwargs.get("row_selectable")
        or kwargs.get("row_deletable")
        or kwargs.get("dropdown")
    )
    raw_data = kwargs.get("data")
    if is_interactive or not raw_data:
        return dash_table.DataTable(**kwargs)

    try:
        df = pd.DataFrame(raw_data)
    except Exception:
        return dash_table.DataTable(**kwargs)

    if df.empty:
        return dash_table.DataTable(**kwargs)

    raw_cols = kwargs.get("columns")
    if isinstance(raw_cols, list) and raw_cols:
        ordered_ids = [
            str(c["id"])
            for c in raw_cols
            if isinstance(c, dict) and "id" in c and str(c["id"]) in df.columns
        ]
        if ordered_ids:
            df = df[ordered_ids]

    df = _coerce_plain_numeric_strings(df)

    table_id = kwargs.get("id")
    if isinstance(table_id, dict):
        # Pattern-matching dict IDs remain safest on native DataTable
        return dash_table.DataTable(**kwargs)

    page_size = int(kwargs.get("page_size") or 20)
    height = int(kwargs.get("psp_height") or min(max(260, 120 + len(df) * 28), 460))
    title = kwargs.get("psp_title") or (
        str(table_id).replace("-", " ").replace("_", " ").title() if table_id else "Interactive Perspective Grid"
    )
    extra_styles = kwargs.get("style_data_conditional")
    if not isinstance(extra_styles, list):
        extra_styles = None

    return create_perspective_grid(
        df,
        table_id=str(table_id) if table_id is not None else None,
        title=title,
        height=height,
        group_by=kwargs.get("psp_group_by"),
        split_by=kwargs.get("psp_split_by"),
        sort=kwargs.get("psp_sort"),
        plugin=kwargs.get("psp_plugin", "Datagrid"),
        expressions=kwargs.get("psp_expressions"),
        page_size=page_size,
        extra_conditional_styles=extra_styles,
    )
