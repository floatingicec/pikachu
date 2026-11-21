# J.P. Morgan (FINOS) Perspective Integration Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Embed J.P. Morgan's FINOS Perspective (`@finos/perspective`) streaming WebAssembly OLAP pivot/datagrid/heatmap engine into the Pikachu Dash platform using zero new Python `pip` packages (`pyarrow` binary Arrow IPC $\to$ `<perspective-viewer>` Web Component with automatic heatmap/color-bar styling and backward-compatible Dash fallback).

**Architecture:** A reusable Python component (`src/dash_app/components/perspective_grid.py`) normalizes any `pandas.DataFrame` or `pandas.io.formats.style.Styler`, serializes it into a compact base64-encoded Apache Arrow IPC buffer via `pyarrow` alongside an auto-inferred financial column configuration (detecting carry, Z-score, basis, PnL, and slope columns for positive/negative color bars and heatmap gradients), and renders a hybrid container (`PerspectiveGridContainer`, a subclass of `html.Div` exposing `.data` and `.columns` for 100% compatibility with existing Dash callback unit tests). In the browser, `assets/perspective_bridge.js` + `assets/perspective_theme.css` observe `.psp-grid-container` elements, decode the Arrow IPC payload into a `@finos/perspective` WebAssembly worker table, mount `<perspective-viewer theme="Pro Dark">`, and attach a 1-click Trader Toolbar (**Grid**, **Pivot / Group**, **Heatmap**, **Treemap**, **Reset**, **CSV/Arrow Export**).

**Tech Stack:** Python 3.13, `pyarrow` (already installed), `pandas`, Plotly Dash (`dash`, `dash_bootstrap_components`), `@finos/perspective` + `@finos/perspective-viewer` + `@finos/perspective-viewer-datagrid` + `@finos/perspective-viewer-d3fc` (ES module WebAssembly bundle loaded client-side via `assets/perspective_bridge.js`).

## Global Constraints

- **Zero New Python Package Dependencies:** Must not add any new `pip` requirement; use the existing `pyarrow` and `pandas` libraries in Python.
- **100% Backward Compatibility with Existing Dash Tests:** Every table returned by `create_perspective_grid(...)` must expose `.data` (`list[dict]`) and `.columns` (`list[dict]`) attributes on the root Python component and preserve the caller's `table_id` so existing tests (e.g., `hasattr(turns_table, "data")`) pass without modification.
- **Automatic Financial Heatmap & Color-Bar Detection:** Numeric columns matching financial signal patterns (`Carry`, `Z-Score`, `Signal`, `Basis`, `Slope`, `pts_per_day`, `Jump`, `Rate (bps)`, `Diff (bps)`, `Adv`, `PnL`, `Return`) must automatically receive positive/negative color-bar or gradient styling both in `<perspective-viewer>` (`plugin_config.columns`) and in the fallback `dash_table.DataTable` (`style_data_conditional`).
- **Offline / Air-Gapped Resilience:** If the browser is offline and cannot load the `@finos/perspective` WASM bundle, the component must automatically keep the styled `dash_table.DataTable` visible (with server-computed green/red heatmap conditional formatting) and show a subtle offline indicator rather than a blank box.

---

### File Structure Map

- **Create:** `src/dash_app/components/perspective_grid.py` — Core Python serializer (`dataframe_to_arrow_b64`), automatic financial column styling & view preset builder (`infer_perspective_config`), and `PerspectiveGridContainer(html.Div)` component factory (`create_perspective_grid`).
- **Create:** `assets/perspective_bridge.js` — Browser ES module loader and `MutationObserver` bridge that mounts `<perspective-viewer>`, loads the `data-arrow-b64` Apache Arrow IPC stream into a WebAssembly `perspective.worker()`, applies `plugin_config` and preset buttons (**Grid**, **Pivot**, **Heatmap**, **Treemap**, **Export CSV/Arrow**), and falls back cleanly if offline.
- **Create:** `assets/perspective_theme.css` — Institutional dark terminal CSS (`Pro Dark` variables, toolbar styling, compact cell padding matching `CYBORG`).
- **Modify:** `src/dash_app/tabs/quantlib_tab.py` — Upgrade `_data_table()` to delegate to `create_perspective_grid()`, add preset pivot/grouping configurations for **FX Forward Scanner**, **Turn & Broken-Date (FWDS)** (including a new interactive **Day-by-Day Points Ladder** Perspective grid `ql-turn-ladder-table`), **Cross-Pair Scanner**, and **Roll Monitor**.
- **Modify:** `src/dash_app/tabs/backtest_tab.py` — Upgrade `build_trade_ledger_table()` to use `create_perspective_grid()` with numeric PnL/Return preservation, grouping by trade direction/symbol, and cumulative PnL color bars.
- **Create:** `tests/dash_app/test_perspective_grid.py` — Unit and integration tests verifying Arrow IPC round-trip serialization, financial column heatmap inference, backward-compatible `.data` access, `/quantlib` callback outputs, and `/backtest` trade ledger rendering.

---

### Task 1: Core Python Arrow IPC Serializer & `PerspectiveGridContainer` (`src/dash_app/components/perspective_grid.py`)

**Files:**
- Create: `src/dash_app/components/perspective_grid.py`
- Create: `tests/dash_app/test_perspective_grid.py`

**Interfaces:**
- Produces:
  - `dataframe_to_arrow_b64(df: pd.DataFrame) -> str`
  - `infer_perspective_config(df: pd.DataFrame, group_by: list[str] | None = None, split_by: list[str] | None = None, sort: list[list[str]] | None = None, plugin: str = "Datagrid", expressions: dict[str, str] | None = None) -> dict[str, Any]`
  - `build_fallback_conditional_styles(df: pd.DataFrame) -> list[dict[str, Any]]`
  - `create_perspective_grid(df: Any, table_id: str | None = None, title: str | None = None, height: int = 420, group_by: list[str] | None = None, split_by: list[str] | None = None, sort: list[list[str]] | None = None, plugin: str = "Datagrid", expressions: dict[str, str] | None = None, page_size: int = 20) -> PerspectiveGridContainer | dbc.Alert`

- [ ] **Step 1: Write the failing unit tests in `tests/dash_app/test_perspective_grid.py`**

```python
import base64
import datetime as dt
import io

import pandas as pd
import pyarrow as pa
import pytest

from src.dash_app.components.perspective_grid import (
    PerspectiveGridContainer,
    build_fallback_conditional_styles,
    create_perspective_grid,
    dataframe_to_arrow_b64,
    infer_perspective_config,
)


def test_dataframe_to_arrow_b64_roundtrip():
    df = pd.DataFrame(
        {
            "Tenor": ["ON*", "TN*", "1M", "3M"],
            "Days": [1, 1, 30, 90],
            "Points": [-1.45, -1.52, -42.10, -125.40],
            "Carry Spread": [1.25, 1.30, 1.85, 2.10],
            "Z-Score (1Y)": [-0.8, 0.4, 1.9, 2.6],
            "Settlement Date": [
                dt.date(2026, 11, 23),
                dt.date(2026, 11, 24),
                dt.date(2026, 12, 23),
                dt.date(2027, 2, 23),
            ],
        }
    )
    b64_str = dataframe_to_arrow_b64(df)
    assert isinstance(b64_str, str) and len(b64_str) > 40

    raw_bytes = base64.b64decode(b64_str)
    reader = pa.ipc.open_stream(io.BytesIO(raw_bytes))
    table = reader.read_all()
    df_out = table.to_pandas()
    assert list(df_out.columns) == list(df.columns)
    assert len(df_out) == 4
    assert pytest.approx(float(df_out["Carry Spread"].iloc[3]), rel=1e-6) == 2.10


def test_infer_perspective_config_detects_financial_signal_columns():
    df = pd.DataFrame(
        {
            "Pair": ["USDJPY", "EURUSD"],
            "Carry Spread": [2.1, -0.5],
            "Z-Score (1Y)": [2.4, -1.8],
            "Active Rate (bps)": [-180.0, 95.0],
            "Trade PnL ($)": [1450.0, -320.0],
            "Days": [30, 30],
        }
    )
    cfg = infer_perspective_config(
        df,
        group_by=["Pair"],
        sort=[["Carry Spread", "desc"]],
    )
    assert cfg["plugin"] == "Datagrid"
    assert cfg["group_by"] == ["Pair"]
    assert cfg["sort"] == [["Carry Spread", "desc"]]
    col_cfg = cfg["plugin_config"]["columns"]
    assert col_cfg["Carry Spread"]["number_fg_mode"] == "bar"
    assert col_cfg["Z-Score (1Y)"]["number_bg_mode"] == "gradient"
    assert col_cfg["Active Rate (bps)"]["number_fg_mode"] == "bar"
    assert col_cfg["Trade PnL ($)"]["number_fg_mode"] == "bar"


def test_create_perspective_grid_exposes_backward_compatible_data_and_styles():
    df = pd.DataFrame(
        {
            "Signature": ["Year-End", "JP-Fiscal-Year-End"],
            "Turn Start": ["2026-12-30", "2027-03-31"],
            "Active Rate (bps)": [-145.0, -85.0],
            "Jump (pts)": [-3.12, -1.83],
        }
    )
    grid = create_perspective_grid(
        df,
        table_id="ql-turn-upcoming-datatable",
        title="Upcoming Turns",
        group_by=["Signature"],
    )
    assert isinstance(grid, PerspectiveGridContainer)
    assert hasattr(grid, "data")
    assert len(grid.data) == 2
    assert grid.data[0]["Signature"] == "Year-End"
    assert "data-arrow-b64" in grid.__dict__.get("data-arrow-b64", "") or "data-arrow-b64" in str(grid)
    styles = build_fallback_conditional_styles(df)
    assert len(styles) >= 2
```

- [ ] **Step 2: Run pytest to verify the new test file fails**

Run: `python -m pytest tests/dash_app/test_perspective_grid.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'src.dash_app.components.perspective_grid'`

- [ ] **Step 3: Implement `src/dash_app/components/perspective_grid.py`**

```python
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
import io
import json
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
    return df


def _sanitize_for_arrow(df: pd.DataFrame) -> pd.DataFrame:
    """Ensure all columns have clean Arrow-compatible types (convert date/object mixes cleanly)."""
    clean = df.copy()
    for col in clean.columns:
        s = clean[col]
        if pd.api.types.is_object_dtype(s):
            non_null = s.dropna()
            if not non_null.empty and all(isinstance(v, (dt.date, dt.datetime)) for v in non_null):
                clean[col] = non_null.map(lambda v: v.isoformat()[:10] if hasattr(v, "isoformat") else str(v))
                clean[col] = clean[col].reindex(s.index, fill_value="")
            else:
                clean[col] = s.where(s.notna(), "").astype(str)
    return clean


def dataframe_to_arrow_b64(df: pd.DataFrame) -> str:
    """Serialize a pandas DataFrame into a base64-encoded Apache Arrow IPC stream."""
    if df is None or df.empty:
        return ""
    clean_df = _sanitize_for_arrow(df)
    table = pa.Table.from_pandas(clean_df, preserve_index=False)
    sink = pa.BufferOutputStream()
    with pa.ipc.new_stream(sink, table.schema) as writer:
        writer.write_table(table)
    buf = sink.getvalue()
    return base64.b64encode(buf.to_pybytes()).decode("ascii")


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
            max_abs = float(valid.abs().max()) if not valid.empty else 10.0
            max_abs = max(max_abs, 1e-4)

            is_int = pd.api.types.is_integer_dtype(s)
            decimals = 0 if is_int else (2 if "bps" in col_str.lower() or "%" in col_str or "z-score" in col_str.lower() else 4)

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
            aggregates[col_str] = "sum" if any(k in col_str.lower() for k in ("pnl", "days", "count", "obs")) else " avg"
            aggregates[col_str] = aggregates[col_str].strip()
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

    def __init__(self, *args, _records=None, _columns=None, **kwargs):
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
) -> PerspectiveGridContainer | dbc.Alert:
    """
    Create a hybrid J.P. Morgan Perspective WASM Viewer + Dash fallback DataTable.
    """
    norm_df = _normalise_input_df(df)
    if norm_df.empty:
        return dbc.Alert("No rows returned.", color="warning")

    arrow_b64 = dataframe_to_arrow_b64(norm_df)
    psp_config = infer_perspective_config(
        norm_df,
        group_by=group_by,
        split_by=split_by,
        sort=sort,
        plugin=plugin,
        expressions=expressions,
    )

    clean_df = _sanitize_for_arrow(norm_df)
    records = clean_df.to_dict("records")
    dt_columns = []
    for col in norm_df.columns:
        col_str = str(col)
        col_def: dict[str, Any] = {"name": col_str, "id": col_str}
        if pd.api.types.is_numeric_dtype(norm_df[col]) and not pd.api.types.is_bool_dtype(norm_df[col]):
            decimals = psp_config["plugin_config"]["columns"].get(col_str, {}).get("fixed", 4)
            col_def.update({"type": "numeric", "format": {"specifier": f".{decimals}f"}})
        dt_columns.append(col_def)

    base_id = table_id or f"psp-grid-{abs(hash(tuple(norm_df.columns))) % 100000}"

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
        style_data_conditional=build_fallback_conditional_styles(norm_df),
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
            "data-psp-config": json.dumps(psp_config),
            "data-psp-height": str(int(height)),
        },
    )
```

- [ ] **Step 4: Run pytest to verify Task 1 passes**

Run: `python -m pytest tests/dash_app/test_perspective_grid.py -v`
Expected: PASS (`3 passed`)

- [ ] **Step 5: Commit Task 1**

```bash
git add src/dash_app/components/perspective_grid.py tests/dash_app/test_perspective_grid.py
git commit -m "feat(perspective): add Arrow IPC serializer and PerspectiveGridContainer component"
```

---

### Task 2: Browser WebAssembly Bridge & Institutional Dark Theme (`assets/perspective_bridge.js`, `assets/perspective_theme.css`)

**Files:**
- Create: `assets/perspective_bridge.js`
- Create: `assets/perspective_theme.css`
- Modify: `tests/dash_app/test_perspective_grid.py`

**Interfaces:**
- Consumes: `.psp-grid-container` DOM nodes with `data-arrow-b64`, `data-psp-config`, and `.psp-mode-btn[data-psp-action]` buttons produced by `create_perspective_grid`.
- Produces: Automatic browser initialization of `@finos/perspective` WASM worker, binary Arrow table loading, `<perspective-viewer theme="Pro Dark">` mounting, 1-click toolbar actions (`grid`, `pivot`, `heatmap`, `treemap`, `csv`), and automatic offline fallback.

- [ ] **Step 1: Add asset verification test to `tests/dash_app/test_perspective_grid.py`**

```python
from pathlib import Path


def test_perspective_assets_exist_and_contain_arrow_loader():
    root = Path(__file__).resolve().parents[2]
    js_path = root / "assets" / "perspective_bridge.js"
    css_path = root / "assets" / "perspective_theme.css"
    assert js_path.exists()
    assert css_path.exists()

    js_code = js_path.read_text(encoding="utf-8")
    assert "data-arrow-b64" in js_code
    assert "perspective-viewer" in js_code
    assert "MutationObserver" in js_code
```

- [ ] **Step 2: Run pytest to verify the new asset test fails**

Run: `python -m pytest tests/dash_app/test_perspective_grid.py::test_perspective_assets_exist_and_contain_arrow_loader -v`
Expected: FAIL (`assert js_path.exists()`)

- [ ] **Step 3: Create `assets/perspective_theme.css` and `assets/perspective_bridge.js`**

`assets/perspective_theme.css`:
```css
/* Institutional Dark Terminal Styling for J.P. Morgan / FINOS Perspective Containers */
.psp-grid-container {
    border: 1px solid #263042;
    border-radius: 6px;
    background: #12161f;
    overflow: hidden;
}

.psp-toolbar {
    background: linear-gradient(90deg, rgba(18, 24, 36, 0.98), rgba(24, 32, 48, 0.98));
    border-bottom: 1px solid #263042;
}

.psp-mode-btn {
    font-size: 11px !important;
    line-height: 1.4 !important;
}

.psp-viewer-slot perspective-viewer {
    width: 100%;
    height: 100%;
    --plugin--background: #12161f;
    font-family: "JetBrains Mono", Consolas, monospace;
    font-size: 12px;
}
```

`assets/perspective_bridge.js`:
```javascript
/* assets/perspective_bridge.js
 * Client-side WebAssembly bridge for J.P. Morgan / FINOS Perspective (@finos/perspective).
 * Decodes pyarrow base64 Apache Arrow IPC streams into WebAssembly tables, mounts
 * <perspective-viewer theme="Pro Dark">, wires 1-click toolbar presets, and preserves
 * the styled Dash DataTable fallback if the browser is offline.
 */
(function () {
    const CDN_BASE = "https://cdn.jsdelivr.net/npm";
    const PSP_VERSION = "3.1.3";
    let pspWorkerPromise = null;
    let pspLoadFailed = false;

    function loadCssOnce(href) {
        if (document.querySelector(`link[href="${href}"]`)) return;
        const link = document.createElement("link");
        link.rel = "stylesheet";
        link.href = href;
        document.head.appendChild(link);
    }

    async function getPerspectiveWorker() {
        if (pspLoadFailed) return null;
        if (pspWorkerPromise) return pspWorkerPromise;

        pspWorkerPromise = (async () => {
            try {
                loadCssOnce(`${CDN_BASE}/@finos/perspective-viewer@${PSP_VERSION}/dist/css/pro-dark.css`);
                const [pspMod] = await Promise.all([
                    import(`${CDN_BASE}/@finos/perspective@${PSP_VERSION}/dist/cdn/perspective.js`),
                    import(`${CDN_BASE}/@finos/perspective-viewer@${PSP_VERSION}/dist/cdn/perspective-viewer.js`),
                    import(`${CDN_BASE}/@finos/perspective-viewer-datagrid@${PSP_VERSION}/dist/cdn/perspective-viewer-datagrid.js`),
                    import(`${CDN_BASE}/@finos/perspective-viewer-d3fc@${PSP_VERSION}/dist/cdn/perspective-viewer-d3fc.js`),
                ]);
                const perspective = pspMod.default || pspMod;
                return await perspective.worker();
            } catch (err) {
                console.warn("[PerspectiveBridge] Offline or CDN blocked; keeping styled Dash DataTable fallback.", err);
                pspLoadFailed = true;
                return null;
            }
        })();
        return pspWorkerPromise;
    }

    function base64ToUint8Array(b64) {
        const binStr = window.atob(b64);
        const len = binStr.length;
        const bytes = new Uint8Array(len);
        for (let i = 0; i < len; i++) {
            bytes[i] = binStr.charCodeAt(i);
        }
        return bytes;
    }

    async function mountContainer(container) {
        const b64 = container.getAttribute("data-arrow-b64");
        if (!b64) return;
        const renderedHash = container.getAttribute("data-psp-rendered-hash");
        const hashKey = `${b64.length}:${b64.slice(0, 32)}:${b64.slice(-32)}`;
        if (renderedHash === hashKey) return;

        container.setAttribute("data-psp-rendered-hash", hashKey);
        const worker = await getPerspectiveWorker();
        if (!worker) return;

        try {
            const cfgRaw = container.getAttribute("data-psp-config") || "{}";
            const baseConfig = JSON.parse(cfgRaw);
            const viewerSlot = container.querySelector(".psp-viewer-slot");
            const fallbackSlot = container.querySelector(".psp-fallback-slot");
            if (!viewerSlot) return;

            let viewer = viewerSlot.querySelector("perspective-viewer");
            if (!viewer) {
                viewer = document.createElement("perspective-viewer");
                viewer.setAttribute("theme", "Pro Dark");
                viewerSlot.innerHTML = "";
                viewerSlot.appendChild(viewer);
            }

            const arrowBytes = base64ToUint8Array(b64);
            const table = await worker.table(arrowBytes.buffer);
            await viewer.load(table);
            await viewer.restore(baseConfig);

            viewerSlot.style.display = "block";
            if (fallbackSlot) fallbackSlot.style.display = "none";

            bindToolbar(container, viewer, baseConfig);
        } catch (err) {
            console.warn("[PerspectiveBridge] Failed to mount viewer; keeping fallback DataTable.", err);
        }
    }

    function bindToolbar(container, viewer, baseConfig) {
        if (container.getAttribute("data-psp-toolbar-bound") === "1") return;
        container.setAttribute("data-psp-toolbar-bound", "1");

        const cols = baseConfig.columns || [];
        const firstTextCol = cols.find((c) => {
            const cCfg = (baseConfig.plugin_config && baseConfig.plugin_config.columns) || {};
            return !cCfg[c];
        }) || cols[0];

        container.querySelectorAll(".psp-mode-btn").forEach((btn) => {
            btn.addEventListener("click", async (e) => {
                e.preventDefault();
                const action = btn.getAttribute("data-psp-action");
                try {
                    if (action === "grid") {
                        await viewer.restore({
                            ...baseConfig,
                            plugin: "Datagrid",
                            group_by: [],
                            split_by: [],
                        });
                    } else if (action === "pivot") {
                        const grp = (baseConfig.group_by && baseConfig.group_by.length > 0)
                            ? baseConfig.group_by
                            : (firstTextCol ? [firstTextCol] : []);
                        await viewer.restore({
                            ...baseConfig,
                            plugin: "Datagrid",
                            group_by: grp,
                        });
                    } else if (action === "heatmap") {
                        await viewer.restore({
                            ...baseConfig,
                            plugin: "Heatmap",
                        });
                    } else if (action === "treemap") {
                        const grp = (baseConfig.group_by && baseConfig.group_by.length > 0)
                            ? baseConfig.group_by
                            : (firstTextCol ? [firstTextCol] : []);
                        await viewer.restore({
                            ...baseConfig,
                            plugin: "Treemap",
                            group_by: grp,
                        });
                    } else if (action === "csv") {
                        const view = await viewer.getView();
                        const csv = await view.to_csv();
                        const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
                        const url = URL.createObjectURL(blob);
                        const a = document.createElement("a");
                        a.href = url;
                        a.download = `${container.getAttribute("data-table-id") || "perspective_export"}.csv`;
                        a.click();
                        URL.revokeObjectURL(url);
                    }
                } catch (err) {
                    console.warn("[PerspectiveBridge] Toolbar action failed:", err);
                }
            });
        });
    }

    function scanAllContainers() {
        document.querySelectorAll(".psp-grid-container[data-arrow-b64]").forEach((el) => {
            mountContainer(el);
        });
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", scanAllContainers);
    } else {
        scanAllContainers();
    }

    const observer = new MutationObserver(() => {
        scanAllContainers();
    });
    observer.observe(document.documentElement, {
        childList: true,
        subtree: true,
        attributes: true,
        attributeFilter: ["data-arrow-b64"],
    });
})();
```

- [ ] **Step 4: Run pytest to verify Task 2 passes**

Run: `python -m pytest tests/dash_app/test_perspective_grid.py -v`
Expected: PASS (`4 passed`)

- [ ] **Step 5: Commit Task 2**

```bash
git add assets/perspective_bridge.js assets/perspective_theme.css tests/dash_app/test_perspective_grid.py
git commit -m "feat(perspective): add client-side WebAssembly Arrow bridge and dark terminal theme"
```

---

### Task 3: Embed J.P. Morgan Perspective Grids Across `/quantlib` (`src/dash_app/tabs/quantlib_tab.py`)

**Files:**
- Modify: `src/dash_app/tabs/quantlib_tab.py`
- Modify: `tests/dash_app/test_perspective_grid.py`

**Interfaces:**
- Consumes: `create_perspective_grid` from `src.dash_app.components.perspective_grid`.
- Produces:
  - Upgraded `_data_table(df, table_id=None, **psp_kwargs)` in `src/dash_app/tabs/quantlib_tab.py` that returns a `PerspectiveGridContainer` with automatic financial color bars and heatmaps.
  - Pre-configured pivot/grouping & sort defaults for:
    - `ql-fwd-output-table` (FX Forward Scanner)
    - `ql-turn-upcoming-datatable` (Upcoming Market-Specific Turns — grouped by `Signature` on pivot)
    - `ql-turn-analogs-datatable` (Historical Similar-Turn Analogs — grouped by `Signature` on pivot)
    - `ql-turn-ladder-datatable` (New interactive **Day-by-Day FX Points Ladder** Perspective grid in `ql-turn-ladder-table` container inside the **Turn & Broken-Date (FWDS)** tab)
    - `ql-xpair-output-table` (Cross-Pair Scanner)
    - `ql-roll-output-table` (Roll Monitor)

- [ ] **Step 1: Add `/quantlib` Perspective integration test to `tests/dash_app/test_perspective_grid.py`**

```python
from src.dash_app.tabs import quantlib_tab


def test_quantlib_turn_analyzer_returns_perspective_grids():
    res = quantlib_tab.run_or_update_turn_analyzer(
        run_clicks=1,
        save_clicks=None,
        clear_clicks=None,
        pair="USDJPY",
        lookahead=90,
        schedule_mode="calendar",
        broken_date="2027-01-05",
        override_mode="signature",
        override_key="Year-End",
        override_bps=-180.0,
        override_note="Perspective test",
    )
    status_banner, broken_metrics, fig_ladder, fig_turns, turns_table, analogs_table, ladder_table = res
    assert isinstance(turns_table, PerspectiveGridContainer)
    assert isinstance(ladder_table, PerspectiveGridContainer)
    assert len(turns_table.data) >= 1
    assert len(ladder_table.data) == 91
```

- [ ] **Step 2: Run pytest to verify the test fails before updating `quantlib_tab.py`**

Run: `python -m pytest tests/dash_app/test_perspective_grid.py::test_quantlib_turn_analyzer_returns_perspective_grids -v`
Expected: FAIL (`ValueError: not enough values to unpack (expected 7, got 6)`)

- [ ] **Step 3: Update `src/dash_app/tabs/quantlib_tab.py` to use `create_perspective_grid` and render the Day-by-Day Points Ladder Perspective Grid**

1. Import `create_perspective_grid` in `src/dash_app/tabs/quantlib_tab.py`:
```python
from src.dash_app.components.perspective_grid import create_perspective_grid
```
2. Update `_data_table(df, table_id=None, **psp_kwargs)` in `src/dash_app/tabs/quantlib_tab.py`:
```python
def _data_table(df, table_id=None, **psp_kwargs):
    df = quantlib_service.normalise_df(df)
    if df.empty:
        return dbc.Alert("No rows returned.", color="warning")
    return create_perspective_grid(df, table_id=table_id, **psp_kwargs)
```
3. In `_create_turn_analyzer_layout()` (`src/dash_app/tabs/quantlib_tab.py`), add the interactive Day-by-Day FX Points Ladder Perspective grid container `html.Div(id="ql-turn-ladder-table", className="mb-3")` beneath `ql-turn-upcoming-table`, and add `Output("ql-turn-ladder-table", "children")` to `run_or_update_turn_analyzer`, returning:
```python
        turns_table = _data_table(
            df_turns,
            "ql-turn-upcoming-datatable",
            title=f"{res['pair']} Upcoming Market-Specific Turns",
            group_by=["Signature"],
            height=340,
        )
        analogs_table = (
            _data_table(
                df_analogs,
                "ql-turn-analogs-datatable",
                title=f"{res['pair']} Historical Similar-Turn Analogs (TN/ON)",
                group_by=["Signature"],
                height=340,
            )
            if df_analogs is not None and not df_analogs.empty
            else dbc.Alert(
                "No historical TN/ON series found in local store for this pair — using calibrated market-specific priors.",
                color="secondary",
            )
        )
        ladder_table = _data_table(
            res.get("df_ladder"),
            "ql-turn-ladder-datatable",
            title=f"{res['pair']} Day-by-Day FX Points Ladder ({schedule_mode} mode)",
            group_by=["turn_type"],
            height=420,
        )

        return status_banner, broken_metrics, fig_ladder, fig_turns, turns_table, analogs_table, ladder_table
```

- [ ] **Step 4: Run pytest to verify Task 3 and existing forward pricer tests pass**

Run: `python -m pytest tests/dash_app/test_perspective_grid.py tests/pricing/test_fx_forward_pricer.py -v`
Expected: PASS

- [ ] **Step 5: Commit Task 3**

```bash
git add src/dash_app/tabs/quantlib_tab.py tests/dash_app/test_perspective_grid.py
git commit -m "feat(quantlib): embed J.P. Morgan Perspective grids across QuantLib and FWDS Turn Analyzer"
```

---

### Task 4: Embed J.P. Morgan Perspective in Backtest Trade Blotter (`src/dash_app/tabs/backtest_tab.py`)

**Files:**
- Modify: `src/dash_app/tabs/backtest_tab.py:35-75`
- Modify: `tests/dash_app/test_perspective_grid.py`

**Interfaces:**
- Consumes: `create_perspective_grid` from `src.dash_app.components.perspective_grid`.
- Produces: Upgraded `build_trade_ledger_table(res, symbol="USD/KRW", initial_capital=100000.0)` in `src/dash_app/tabs/backtest_tab.py` that preserves numeric PnL/Return columns for Perspective sorting, aggregation, pivoting, and positive/negative color bars while remaining backward-compatible with existing tests.

- [ ] **Step 1: Add backtest trade ledger Perspective test to `tests/dash_app/test_perspective_grid.py`**

```python
from types import SimpleNamespace
from src.dash_app.tabs.backtest_tab import build_trade_ledger_table


def test_backtest_trade_ledger_uses_perspective_grid():
    trades_df = pd.DataFrame(
        {
            "Entry Date": ["2026-01-15", "2026-02-10"],
            "Exit Date": ["2026-01-30", "2026-02-25"],
            "Direction": ["LONG", "SHORT"],
            "Position Sizing ($)": [100000.0, 100000.0],
            "Trade PnL ($)": [1850.25, -620.50],
            "Cumulative PnL ($)": [1850.25, 1229.75],
            "Return (%)": [0.0185, -0.0062],
        }
    )
    dummy_res = SimpleNamespace(trades=trades_df)
    comp = build_trade_ledger_table(dummy_res, symbol="USDJPY")
    assert isinstance(comp, PerspectiveGridContainer)
    assert len(comp.data) == 2
```

- [ ] **Step 2: Run pytest to verify the new test fails before updating `backtest_tab.py`**

Run: `python -m pytest tests/dash_app/test_perspective_grid.py::test_backtest_trade_ledger_uses_perspective_grid -v`
Expected: FAIL (`AssertionError: assert isinstance(comp, PerspectiveGridContainer)`)

- [ ] **Step 3: Update `build_trade_ledger_table` in `src/dash_app/tabs/backtest_tab.py`**

```python
def build_trade_ledger_table(res, symbol="USD/KRW", initial_capital=100000.0):
    """Render engine-produced round trips inside an interactive J.P. Morgan Perspective grid."""
    from src.dash_app.components.perspective_grid import create_perspective_grid

    trades_df = getattr(res, 'trades', None)
    if trades_df is None or not isinstance(trades_df, pd.DataFrame) or trades_df.empty:
        return dbc.Alert(
            'No round-trip trades were generated. The P&L vector below still shows all marked positions and costs.',
            color='secondary',
        )
    trades_df = trades_df.copy()
    for column in ('Position Sizing ($)', 'Trade PnL ($)', 'Cumulative PnL ($)'):
        if column in trades_df:
            trades_df[column] = pd.to_numeric(trades_df[column], errors='coerce').round(2)
    if 'Return (%)' in trades_df:
        trades_df['Return (%)'] = (pd.to_numeric(trades_df['Return (%)'], errors='coerce') * 100.0).round(2)

    grp_cols = [c for c in ('Direction', 'Side', 'Signal', 'Symbol') if c in trades_df.columns][:1]
    return create_perspective_grid(
        trades_df,
        table_id='backtest-trade-ledger-table',
        title=f'{symbol} Round-Trip Trade Blotter (Perspective OLAP)',
        group_by=grp_cols,
        height=380,
        page_size=12,
    )
```

- [ ] **Step 4: Run full verification across all Perspective and Pricing test suites**

Run: `python -m pytest tests/dash_app/test_perspective_grid.py tests/pricing/test_fx_forward_pricer.py tests/pricing/test_turn_predictor.py tests/strategies/test_turn_detector.py -v`
Expected: PASS

- [ ] **Step 5: Commit Task 4**

```bash
git add src/dash_app/tabs/backtest_tab.py tests/dash_app/test_perspective_grid.py
git commit -m "feat(backtest): upgrade trade ledger blotter to J.P. Morgan Perspective OLAP grid"
```
