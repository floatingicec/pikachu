# -*- coding: utf-8 -*-
"""Shared Theme-Aware AG Grid Component (dash-ag-grid v32+).

Provides an institutional, zero-CDN, zero-Shadow-DOM replacement for deprecated
``dash_table.DataTable`` and standard non-pivot tables across all 10 Pikachu themes
(stitch1, stitch2, emerald, copper, swiss, ft_paper, bloomberg, cyborg, slate, dawn).
"""

from __future__ import annotations

import datetime as _dt
import decimal as _decimal
import math as _math
import re as _re
import uuid as _uuid
from typing import Any, Mapping, Sequence

try:
    import dash_ag_grid as dag
    HAS_AG_GRID = True
except ImportError:
    dag = None  # type: ignore[assignment]
    HAS_AG_GRID = False

import pandas as pd
from dash import dash_table, dcc, html

_NUMERIC_TEXT_RE = _re.compile(
    r"^\s*[+\-$€£¥S]*\s*\d[\d,]*(?:\.\d+)?\s*(?:%|bps|bp|x|σ|M|K|B|/bp)?\s*$",
    _re.IGNORECASE,
)


def _json_safe_value(val: Any) -> Any:
    """Convert pandas/numpy/datetime/Decimal scalars into strict JSON-safe primitives."""
    if val is None:
        return None
    if isinstance(val, bool):
        return val
    if isinstance(val, (int,)):
        return int(val)
    if isinstance(val, float):
        return None if (not _math.isfinite(val)) else val
    if isinstance(val, _decimal.Decimal):
        f = float(val)
        return None if (not _math.isfinite(f)) else f
    if isinstance(val, (pd.Timestamp, _dt.datetime)):
        if pd.isna(val):
            return None
        return val.strftime("%Y-%m-%d %H:%M:%S") if (val.hour or val.minute or val.second) else val.strftime("%Y-%m-%d")
    if isinstance(val, _dt.date):
        return val.isoformat()
    try:
        if pd.isna(val):
            return None
    except (TypeError, ValueError):
        pass
    # numpy numeric scalars
    if hasattr(val, "item") and callable(val.item):
        try:
            return _json_safe_value(val.item())
        except Exception:
            pass
    return str(val)


def _normalize_frame(data: pd.DataFrame | Sequence[Mapping[str, Any]] | None) -> pd.DataFrame:
    if data is None:
        return pd.DataFrame()
    if isinstance(data, pd.DataFrame):
        return data.copy()
    rows = list(data)
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame(rows)


def _looks_numeric_series(series: pd.Series) -> bool:
    if pd.api.types.is_bool_dtype(series):
        return False
    if pd.api.types.is_numeric_dtype(series):
        return True
    non_null = [str(v).strip() for v in series.dropna().head(30) if str(v).strip() not in ("", "-", "N/A", "None", "nan")]
    if not non_null:
        return False
    hits = sum(1 for v in non_null if _NUMERIC_TEXT_RE.match(v))
    return (hits / len(non_null)) >= 0.75


def _pretty_header(col_name: str) -> str:
    raw = str(col_name)
    if " " in raw or any(ch.isupper() for ch in raw):
        return raw
    return raw.replace("_", " ").upper()


def _serialize_records(df: pd.DataFrame) -> list[dict[str, Any]]:
    if df.empty:
        return []
    cols = [str(c) for c in df.columns]
    records: list[dict[str, Any]] = []
    for row in df.itertuples(index=False, name=None):
        records.append({c: _json_safe_value(v) for c, v in zip(cols, row)})
    return records


def infer_ag_column_defs(
    df: pd.DataFrame,
    *,
    pin_left: Sequence[str] = (),
    numeric_cols: Sequence[str] | None = None,
    action_link_cols: Sequence[str] = (),
    status_cols: Sequence[str] = (),
    pnl_cols: Sequence[str] = (),
    col_overrides: Mapping[str, Mapping[str, Any]] | None = None,
    floating_filter: bool = True,
) -> list[dict[str, Any]]:
    """Infer institutional AG Grid columnDefs with right-aligned tabular numbers & custom renderers."""
    pin_set = {str(c) for c in pin_left}
    action_set = {str(c) for c in action_link_cols}
    status_set = {str(c) for c in status_cols}
    pnl_set = {str(c) for c in pnl_cols}
    explicit_num = {str(c) for c in numeric_cols} if numeric_cols is not None else None
    overrides = col_overrides or {}

    col_defs: list[dict[str, Any]] = []
    for orig_col in df.columns:
        field = str(orig_col)
        series = df[orig_col]
        is_num_dtype = (not pd.api.types.is_bool_dtype(series)) and pd.api.types.is_numeric_dtype(series)
        is_num = (field in explicit_num) if explicit_num is not None else (
            field not in action_set and field not in status_set and _looks_numeric_series(series)
        )

        cdef: dict[str, Any] = {
            "field": field,
            "headerName": _pretty_header(field),
            "sortable": True,
            "resizable": True,
            "filter": "agNumberColumnFilter" if is_num_dtype else "agTextColumnFilter",
            "floatingFilter": bool(floating_filter and field not in action_set),
            "tooltipField": field,
            "minWidth": 90,
        }

        if field in pin_set:
            cdef["pinned"] = "left"

        if field in action_set:
            cdef["cellRenderer"] = "StitchActionLink"
            cdef["sortable"] = False
            cdef["filter"] = False
            cdef["floatingFilter"] = False
            cdef["headerClass"] = "ag-center-header"
            cdef["cellClass"] = "stitch-ag-center"
            cdef["tooltipField"] = None
            cdef["width"] = 96
            cdef["minWidth"] = 88
            cdef["maxWidth"] = 120
        elif field in status_set:
            cdef["cellRenderer"] = "StitchStatusPill"
            cdef["minWidth"] = 128
        elif field in pnl_set:
            cdef["type"] = "rightAligned"
            cdef["cellClass"] = "stitch-ag-num"
            cdef["headerClass"] = "ag-right-aligned-header"
            cdef["cellRenderer"] = "StitchPnlCell"
            if pd.api.types.is_float_dtype(series):
                cdef["valueFormatter"] = {
                    "function": "params.value == null ? '—' : params.value.toLocaleString(undefined, {maximumFractionDigits: 4})"
                }
        elif is_num:
            cdef["type"] = "rightAligned"
            cdef["cellClass"] = "stitch-ag-num"
            cdef["headerClass"] = "ag-right-aligned-header"
            if pd.api.types.is_float_dtype(series):
                cdef["valueFormatter"] = {
                    "function": "params.value == null ? '—' : (Math.abs(params.value) >= 1000 ? params.value.toLocaleString(undefined, {maximumFractionDigits: 2}) : params.value.toLocaleString(undefined, {maximumFractionDigits: 4}))"
                }

        if field in overrides:
            cdef.update(dict(overrides[field]))
        col_defs.append(cdef)

    return col_defs


_AG_COMPAT_PROPS: tuple[str, ...] = (
    "rowData",
    "columnDefs",
    "selectedRows",
    "dashGridOptions",
    "filterModel",
    "virtualRowData",
    "cellClicked",
    "cellValueChanged",
    "getRowId",
    "csvExportParams",
    "exportDataAsCsv",
)


def _cdefs_to_datatable_columns(cdefs: Sequence[Mapping[str, Any]] | None) -> list[dict[str, str]]:
    """Map AG Grid ``columnDefs`` dicts to ``dash_table.DataTable`` ``columns``."""
    if not cdefs:
        return []
    return [
        {
            "name": str(c.get("headerName") or c.get("field") or ""),
            "id": str(c.get("field") or ""),
        }
        for c in cdefs
        if c.get("field")
    ]


class _FallbackAgGrid(dash_table.DataTable):
    """Thin ``dash_table.DataTable`` subclass preserving AG Grid prop compatibility.

    When optional ``dash-ag-grid`` is absent (``HAS_AG_GRID = False``), Dash still
    validates callbacks targeting ``rowData``, ``columnDefs``, ``selectedRows``,
    ``dashGridOptions``, and ``filterModel`` against ``_prop_names`` /
    ``available_properties``. Serializes with ``type="DataTable"`` and
    ``namespace="dash_table"`` so the React renderer hydrates cleanly.
    """

    _type = "DataTable"
    _namespace = "dash_table"

    def __init__(
        self,
        *args: Any,
        rowData: Any = None,
        columnDefs: Any = None,
        selectedRows: Any = None,
        dashGridOptions: Any = None,
        filterModel: Any = None,
        **kwargs: Any,
    ) -> None:
        if rowData is not None and "data" not in kwargs:
            kwargs["data"] = rowData
        if columnDefs is not None and "columns" not in kwargs:
            kwargs["columns"] = _cdefs_to_datatable_columns(columnDefs)
        super().__init__(*args, **kwargs)
        self._prop_names = list(self._prop_names)
        self.available_properties = list(self.available_properties)
        for prop in _AG_COMPAT_PROPS:
            if prop not in self._prop_names:
                self._prop_names.append(prop)
            if prop not in self.available_properties:
                self.available_properties.append(prop)
        object.__setattr__(self, "rowData", kwargs.get("data", []) if rowData is None else rowData)
        object.__setattr__(self, "columnDefs", [] if columnDefs is None else columnDefs)
        object.__setattr__(self, "selectedRows", [] if selectedRows is None else selectedRows)
        if dashGridOptions is not None:
            object.__setattr__(self, "dashGridOptions", dashGridOptions)
        if filterModel is not None:
            object.__setattr__(self, "filterModel", filterModel)

    def __setattr__(self, name: str, value: Any) -> None:
        if name == "rowData":
            object.__setattr__(self, "rowData", value)
            if value is not None:
                super().__setattr__("data", value)
            return
        if name == "columnDefs":
            object.__setattr__(self, "columnDefs", value)
            if value is not None:
                super().__setattr__("columns", _cdefs_to_datatable_columns(value))
            return
        if name in _AG_COMPAT_PROPS:
            object.__setattr__(self, name, value)
            return
        super().__setattr__(name, value)

    def to_plotly_json(self) -> dict[str, Any]:
        payload = super().to_plotly_json()
        props = payload.get("props")
        if isinstance(props, dict):
            for prop in _AG_COMPAT_PROPS:
                props.pop(prop, None)
        return payload


def create_ag_grid(
    data: pd.DataFrame | Sequence[Mapping[str, Any]] | None,
    *,
    id: str | None = None,
    title: str | None = None,
    badge_text: str = "AG GRID",
    height: int = 400,
    auto_height: bool = False,
    pagination: bool = True,
    page_size: int = 20,
    floating_filter: bool = True,
    quick_filter: bool = False,
    csv_filename: str | None = None,
    pin_left: Sequence[str] = (),
    numeric_cols: Sequence[str] | None = None,
    action_link_cols: Sequence[str] = (),
    status_cols: Sequence[str] = (),
    pnl_cols: Sequence[str] = (),
    col_overrides: Mapping[str, Mapping[str, Any]] | None = None,
    column_defs: list[dict[str, Any]] | None = None,
    row_selection: str | None = None,
    selected_rows: Sequence[Mapping[str, Any]] | None = None,
    fit_columns: bool = True,
    column_size: str | None = None,
    show_toolbar: bool = True,
    extra_toolbar: Any = None,
    dash_grid_options: Mapping[str, Any] | None = None,
    row_class_rules: Mapping[str, str] | None = None,
    get_row_style: Mapping[str, Any] | None = None,
    pinned_bottom_rows: Sequence[Mapping[str, Any]] | None = None,
    suppress_filter: bool = False,
    wrap_header: bool = False,
    class_name: str = "",
) -> html.Div:
    """Create a styled, 10-theme-aware AG Grid wrapped with an optional compact toolbar."""
    df = _normalize_frame(data)
    grid_id = id or f"stitch-ag-{_uuid.uuid4().hex[:10]}"
    row_data = _serialize_records(df)

    cdefs = column_defs if column_defs is not None else infer_ag_column_defs(
        df,
        pin_left=pin_left,
        numeric_cols=numeric_cols,
        action_link_cols=action_link_cols,
        status_cols=status_cols,
        pnl_cols=pnl_cols,
        col_overrides=col_overrides,
        floating_filter=floating_filter,
    )

    grid_opts: dict[str, Any] = {
        "headerHeight": 32,
        "floatingFiltersHeight": 30,
        "rowHeight": 31,
        "animateRows": False,
        "enableCellTextSelection": True,
        "ensureDomOrder": True,
        "suppressFieldDotNotation": True,
        "tooltipShowDelay": 250,
        "suppressCellFocus": False,
        "pagination": bool(pagination and not auto_height),
        "paginationPageSize": int(page_size),
        "paginationPageSizeSelector": sorted({10, 20, 25, 50, 100} | ({int(page_size)} if int(page_size) > 0 else set())),
        "localeText": {"noRowsToShow": "No rows to display"},
    }
    if auto_height:
        grid_opts["domLayout"] = "autoHeight"
    if row_selection in ("single", "multiple"):
        is_multi = row_selection == "multiple"
        grid_opts["rowSelection"] = {
            "mode": "multiRow" if is_multi else "singleRow",
            "checkboxes": True,
            "enableClickSelection": True,
            **({"headerCheckbox": True} if is_multi else {}),
        }
        grid_opts.setdefault(
            "selectionColumnDef",
            {"pinned": "left", "width": 46, "minWidth": 44, "maxWidth": 52, "resizable": False, "sortable": False},
        )
    if pinned_bottom_rows:
        grid_opts["pinnedBottomRowData"] = [
            {str(k): _json_safe_value(v) for k, v in dict(r).items()}
            for r in pinned_bottom_rows
        ]
    if dash_grid_options:
        grid_opts.update(dict(dash_grid_options))

    grid_style: dict[str, Any] = {"width": "100%"}
    if not auto_height:
        grid_style["height"] = f"{int(height)}px"

    csv_name = csv_filename or f"{grid_id}.csv"
    col_size = column_size if column_size else ("sizeToFit" if (fit_columns and 0 < len(cdefs) <= 9) else "autoSize")

    dag_kwargs: dict[str, Any] = {}
    if selected_rows is not None:
        dag_kwargs["selectedRows"] = [
            {str(k): _json_safe_value(v) for k, v in dict(r).items()}
            for r in selected_rows
        ]
    if row_class_rules:
        dag_kwargs["rowClassRules"] = dict(row_class_rules)
    if get_row_style:
        dag_kwargs["getRowStyle"] = dict(get_row_style)

    default_col_def: dict[str, Any] = {
        "sortable": True,
        "resizable": True,
        "filter": not suppress_filter,
        "suppressHeaderMenuButton": bool(suppress_filter),
    }
    if wrap_header:
        default_col_def["wrapHeaderText"] = True
        default_col_def["autoHeaderHeight"] = True

    if HAS_AG_GRID and dag is not None:
        grid_component: Any = dag.AgGrid(
            id=grid_id,
            rowData=row_data,
            columnDefs=cdefs,
            defaultColDef=default_col_def,
            columnSize=col_size,
            columnSizeOptions={"defaultMinWidth": 52} if col_size == "sizeToFit" else {"skipHeader": False},
            dashGridOptions=grid_opts,
            csvExportParams={"fileName": csv_name},
            className=f"ag-theme-alpine stitch-ag-grid {class_name}".strip(),
            style=grid_style,
            **dag_kwargs,
        )
    else:
        dt_columns = _cdefs_to_datatable_columns(cdefs)
        dt_style_table: dict[str, Any] = {"overflowX": "auto", "width": "100%"}
        if not auto_height:
            dt_style_table["maxHeight"] = f"{int(height)}px"
            dt_style_table["overflowY"] = "auto"
        dt_extra_kwargs: dict[str, Any] = {}
        if row_selection in ("single", "multiple"):
            dt_extra_kwargs["row_selectable"] = "multi" if row_selection == "multiple" else "single"
        compat_selected = dag_kwargs.get("selectedRows")
        if compat_selected is not None and row_data:
            sel_indices = [idx for idx, row in enumerate(row_data) if row in compat_selected]
            dt_extra_kwargs["selected_rows"] = sel_indices
        grid_component = _FallbackAgGrid(
            id=grid_id,
            data=row_data,
            columns=dt_columns,
            rowData=row_data,
            columnDefs=cdefs,
            selectedRows=compat_selected if compat_selected is not None else [],
            dashGridOptions=grid_opts,
            sort_action="native",
            filter_action="native" if floating_filter else "none",
            page_action="native" if (pagination and not auto_height) else "none",
            page_size=int(page_size) if int(page_size) > 0 else 20,
            export_format="csv",
            style_table=dt_style_table,
            style_header={
                "backgroundColor": "var(--bg-tertiary, #1c2333)",
                "color": "var(--text-primary, #e6edf3)",
                "fontWeight": "600",
                "fontFamily": "var(--font-data, monospace)",
                "fontSize": "12px",
                "border": "1px solid var(--border-subtle, #30363d)",
            },
            style_cell={
                "backgroundColor": "var(--bg-card, #0d1117)",
                "color": "var(--text-primary, #e6edf3)",
                "fontFamily": "var(--font-data, monospace)",
                "fontSize": "12px",
                "padding": "5px 8px",
                "border": "1px solid var(--border-subtle, #21262d)",
                "textAlign": "left",
                "maxWidth": "280px",
                "overflow": "hidden",
                "textOverflow": "ellipsis",
            },
            **dt_extra_kwargs,
        )

    children: list[Any] = []
    if show_toolbar:
        left_items: list[Any] = []
        if title:
            left_items.append(html.Span(title, className="stitch-ag-title"))
        left_items.append(
            html.Span(
                f"{len(row_data):,} rows × {len(cdefs)} cols",
                className="stitch-ag-meta",
            )
        )
        if badge_text:
            left_items.append(html.Span(badge_text, className="stitch-ag-badge"))

        right_items: list[Any] = []
        if extra_toolbar is not None:
            right_items.append(extra_toolbar)
        if quick_filter:
            right_items.append(
                html.Span(
                    dcc.Input(
                        type="search",
                        placeholder="Quick filter rows...",
                        className="stitch-ag-search",
                        debounce=False,
                    ),
                    className="stitch-ag-search-wrap",
                    **{"data-ag-quickfilter": grid_id},
                )
            )
        right_items.append(
            html.Button(
                "CSV",
                type="button",
                className="stitch-ag-btn",
                title=f"Export visible rows to {csv_name}",
                **{"data-ag-export": grid_id},
            )
        )
        right_items.append(
            html.Button(
                "Fit",
                type="button",
                className="stitch-ag-btn",
                title="Auto-size columns to grid width",
                **{"data-ag-fit": grid_id},
            )
        )
        children.append(
            html.Div(
                [
                    html.Div(left_items, className="stitch-ag-toolbar-left"),
                    html.Div(right_items, className="stitch-ag-toolbar-right"),
                ],
                className="stitch-ag-toolbar",
            )
        )

    children.append(grid_component)
    return html.Div(children, className="stitch-ag-wrapper")
