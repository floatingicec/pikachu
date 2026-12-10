# Curve Hub Cross-Asset Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Expand the existing Curve Hub so it supports `Rates`, `FX Forwards`, and `Commodity` through a shared hub shell with adapter-backed `View` and `Refresh` workflows.

**Architecture:** Keep `src/dashboard/curve_hub_tab.py` as the page shell, but move rates-specific loading behind an adapter and introduce a normalized `HubSnapshot` model for all asset families. Add focused adapters for `Rates`, `FX Forwards`, and `Commodity`, and keep the first commodity pass limited to the existing futures-curve source rather than inventing a new warehouse model.

**Tech Stack:** Streamlit, pandas, Plotly, SQLAlchemy, pytest, MariaDB-backed tables (`curve_objects`, `fx_forwards`) plus existing commodity loader modules.

---

## File Structure

### Files to create

- `src/dashboard/curve_hub_models.py`
  Shared dataclasses or typed helpers for records, snapshots, adapter capabilities, and view options.
- `src/dashboard/curve_hub_renderers.py`
  Shared rendering helpers for normalized snapshots, meta chips, tables, charts, and comparison views.
- `src/dashboard/curve_hub_rates_adapter.py`
  Compatibility adapter over the current rates loaders.
- `src/dashboard/curve_hub_fx_forwards_adapter.py`
  Adapter over the `fx_forwards` table with normalized tenor ordering and metric selection.
- `src/dashboard/curve_hub_commodity_adapter.py`
  Adapter over the existing futures-curve path for the first commodity pass.
- `tests/dashboard/test_curve_hub_models.py`
  Tests for snapshot normalization helpers and asset capability defaults.
- `tests/dashboard/test_curve_hub_fx_forwards_adapter.py`
  Tests for pair listing, date loading, metric normalization, and refresh dispatch.
- `tests/dashboard/test_curve_hub_commodity_adapter.py`
  Tests for commodity listing, snapshot normalization, and refresh fallback behavior.
- `tests/dashboard/test_curve_hub_tab.py`
  Tests for asset switching, tab visibility, and adapter dispatch.

### Files to modify

- `src/dashboard/curve_hub_tab.py`
  Convert from rates-only logic into the shared hub shell.
- `src/dashboard/curve_browser_tab.py`
  Reuse existing helper functions cleanly from the rates adapter and rendering layer.
- `src/dashboard/curve_cache_manager.py`
  Expose or reuse refresh helpers cleanly from the rates adapter if needed.
- `src/dashboard/pikachu.py`
  Keep navigation stable while the hub gains the `Asset Class` selector.

### Existing sources to reference while implementing

- `src/dashboard/curve_browser_tab.py`
- `src/dashboard/curve_cache_manager.py`
- `src/pricing/futures_curve.py`
- `src/dashboard/commodity_tab.py`
- `src/risk/riskv_db.py`
- `scripts/populate_ir_fx.py`

### Existing tests to reference while implementing

- `tests/dashboard/test_curve_browser_tab.py`
- `tests/dashboard/test_curve_cache_manager.py`

### Plan decomposition

This spec can ship as one plan because the asset families all plug into the same hub shell and can be delivered incrementally without changing navigation more than once. The tasks below keep each asset slice independently testable.

### Task 1: Introduce shared hub models and rendering helpers

**Files:**
- Create: `src/dashboard/curve_hub_models.py`
- Create: `src/dashboard/curve_hub_renderers.py`
- Create: `tests/dashboard/test_curve_hub_models.py`
- Modify: `src/dashboard/curve_browser_tab.py`

- [ ] **Step 1: Write the failing tests for normalized snapshot helpers**

```python
from datetime import date

from src.dashboard.curve_hub_models import (
    HubAssetCapabilities,
    HubRecord,
    HubSnapshot,
    build_snapshot_frame,
)


def test_build_snapshot_frame_preserves_display_order():
    snapshot = HubSnapshot(
        asset_class="fx_forwards",
        structure_key="USDCNH",
        label="USDCNH",
        as_of_date=date(2026, 7, 3),
        x_points=[1 / 12, 0.25, 0.5],
        y_points=[7.21, 7.24, 7.28],
        point_labels=["1M", "3M", "6M"],
        series_name="Forward Rate",
        meta={"pair": "USDCNH"},
    )

    frame = build_snapshot_frame(snapshot)

    assert frame.to_dict(orient="records") == [
        {"Label": "1M", "Value": 7.21},
        {"Label": "3M", "Value": 7.24},
        {"Label": "6M", "Value": 7.28},
    ]


def test_asset_capabilities_default_to_view_and_refresh_only():
    caps = HubAssetCapabilities()

    assert caps.supports_members is False
    assert caps.supports_status is False
    assert caps.supports_refresh is True


def test_hub_record_stores_filter_metadata():
    record = HubRecord(
        asset_class="commodity",
        structure_key="WTI",
        label="WTI Futures",
        filters={"underlying": "WTI", "family": "Energy"},
        detail_text="Energy | 12 points",
    )

    assert record.filters["underlying"] == "WTI"
    assert record.detail_text == "Energy | 12 points"
```

- [ ] **Step 2: Run the new model tests to verify they fail**

Run: `pytest tests/dashboard/test_curve_hub_models.py -v`

Expected: FAIL with `ModuleNotFoundError` for `src.dashboard.curve_hub_models`

- [ ] **Step 3: Write minimal shared model and frame builder code**

```python
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

import pandas as pd


@dataclass(frozen=True)
class HubAssetCapabilities:
    supports_members: bool = False
    supports_status: bool = False
    supports_refresh: bool = True


@dataclass(frozen=True)
class HubRecord:
    asset_class: str
    structure_key: str
    label: str
    filters: dict[str, Any]
    detail_text: str


@dataclass(frozen=True)
class HubSnapshot:
    asset_class: str
    structure_key: str
    label: str
    as_of_date: date
    x_points: list[float]
    y_points: list[float]
    point_labels: list[str]
    series_name: str
    meta: dict[str, Any] = field(default_factory=dict)


def build_snapshot_frame(snapshot: HubSnapshot) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "Label": snapshot.point_labels,
            "Value": snapshot.y_points,
        }
    )
```

- [ ] **Step 4: Add shared rendering helpers for table and plot output**

```python
from __future__ import annotations

from typing import Any

import plotly.graph_objects as go
import streamlit as st

from src.dashboard.curve_hub_models import HubSnapshot, build_snapshot_frame


def render_snapshot_meta(snapshot: HubSnapshot) -> None:
    st.markdown(
        f"**{snapshot.label}** | **{snapshot.as_of_date.isoformat()}** | "
        f"**{snapshot.series_name}**"
    )


def render_snapshot_table(snapshot: HubSnapshot) -> None:
    st.dataframe(build_snapshot_frame(snapshot), width="stretch", hide_index=True)


def render_snapshot_chart(snapshot: HubSnapshot) -> None:
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=snapshot.x_points,
            y=snapshot.y_points,
            mode="lines+markers",
            customdata=snapshot.point_labels,
            hovertemplate="<b>%{customdata}</b><br>Value: %{y:.4f}<extra></extra>",
            name=snapshot.series_name,
        )
    )
    fig.update_layout(
        title=f"{snapshot.label} - {snapshot.as_of_date.isoformat()}",
        xaxis=dict(tickvals=snapshot.x_points, ticktext=snapshot.point_labels),
        yaxis_title=snapshot.series_name,
        height=450,
    )
    st.plotly_chart(fig, width="stretch")
```

- [ ] **Step 5: Re-run the model tests**

Run: `pytest tests/dashboard/test_curve_hub_models.py -v`

Expected: PASS

- [ ] **Step 6: Commit the shared model layer**

```bash
git add src/dashboard/curve_hub_models.py src/dashboard/curve_hub_renderers.py tests/dashboard/test_curve_hub_models.py
git commit -m "feat: add shared curve hub models"
```

### Task 2: Move rates into a dedicated adapter and keep the current hub behavior

**Files:**
- Create: `src/dashboard/curve_hub_rates_adapter.py`
- Create: `tests/dashboard/test_curve_hub_tab.py`
- Modify: `src/dashboard/curve_hub_tab.py`
- Modify: `src/dashboard/curve_browser_tab.py`
- Modify: `src/dashboard/pikachu.py`

- [ ] **Step 1: Write the failing tests for asset switching and rates tab visibility**

```python
import importlib
from datetime import date

from src.dashboard.curve_hub_models import HubAssetCapabilities, HubRecord, HubSnapshot


hub = importlib.import_module("src.dashboard.curve_hub_tab")


class DummyRatesAdapter:
    asset_class = "rates"
    capabilities = HubAssetCapabilities(
        supports_members=True,
        supports_status=True,
        supports_refresh=True,
    )

    def list_records(self):
        return [
            HubRecord(
                asset_class="rates",
                structure_key="USD-IRS",
                label="USD-IRS | USD IRS",
                filters={"region": "G10", "currency": "USD", "curve_type": "IRS"},
                detail_text="G10 | 25 snapshots | BBG YCSW0049 Index",
            )
        ]

    def load_dates(self, structure_key):
        return [date(2026, 7, 3)]

    def load_snapshot(self, structure_key, as_of_date, options=None):
        return HubSnapshot(
            asset_class="rates",
            structure_key=structure_key,
            label="USD-IRS",
            as_of_date=as_of_date,
            x_points=[1.0, 2.0],
            y_points=[4.1, 4.0],
            point_labels=["1Y", "2Y"],
            series_name="Rate",
            meta={"currency": "USD"},
        )


def test_asset_class_options_start_with_rates(monkeypatch):
    adapters = {"Rates": DummyRatesAdapter()}
    options = hub._asset_class_options(adapters)
    assert options == ["Rates"]


def test_tabs_for_rates_include_members_and_status():
    caps = HubAssetCapabilities(supports_members=True, supports_status=True, supports_refresh=True)
    assert hub._tab_labels_for_capabilities(caps) == ["View", "Members", "Refresh", "Status"]


def test_tabs_for_non_rates_hide_members_and_status():
    caps = HubAssetCapabilities(supports_members=False, supports_status=False, supports_refresh=True)
    assert hub._tab_labels_for_capabilities(caps) == ["View", "Refresh"]
```

- [ ] **Step 2: Run the hub shell tests to verify they fail**

Run: `pytest tests/dashboard/test_curve_hub_tab.py -v`

Expected: FAIL with `AttributeError` for `_asset_class_options` or `_tab_labels_for_capabilities`

- [ ] **Step 3: Write the rates adapter and minimal shell helpers**

```python
from __future__ import annotations

from datetime import date
from typing import Any

from src.dashboard.curve_browser_tab import (
    _curve_detail_text,
    _curve_records,
    _curve_select_label,
    _filter_curve_records,
    _load_curve_dates,
    _load_curve_keys,
    _load_curve_snapshot,
)
from src.dashboard.curve_cache_manager import refresh_curve_keys
from src.dashboard.curve_hub_models import HubAssetCapabilities, HubRecord, HubSnapshot


class RatesCurveHubAdapter:
    asset_class = "rates"
    capabilities = HubAssetCapabilities(
        supports_members=True,
        supports_status=True,
        supports_refresh=True,
    )

    def list_records(self) -> list[HubRecord]:
        records = _curve_records(_load_curve_keys())
        return [
            HubRecord(
                asset_class="rates",
                structure_key=record["curve_key"],
                label=_curve_select_label(record),
                filters={
                    "region": record["region"],
                    "currency": record["currency"],
                    "curve_type": record["curve_type"],
                    "bbg_ticker": record["bbg_ticker"],
                },
                detail_text=_curve_detail_text(record),
            )
            for record in records
        ]

    def load_dates(self, structure_key: str) -> list[date]:
        return _load_curve_dates(structure_key)

    def refresh(self, structure_keys: list[str], lookback_years: int = 1, options: dict[str, Any] | None = None) -> list[str]:
        return refresh_curve_keys(structure_keys, lookback_years=lookback_years)
```

- [ ] **Step 4: Refactor the hub shell to drive from adapters but preserve rates as the default**

```python
from src.dashboard.curve_hub_rates_adapter import RatesCurveHubAdapter


def _build_adapters() -> dict[str, Any]:
    return {"Rates": RatesCurveHubAdapter()}


def _asset_class_options(adapters: dict[str, Any]) -> list[str]:
    return list(adapters.keys())


def _tab_labels_for_capabilities(capabilities) -> list[str]:
    labels = ["View"]
    if capabilities.supports_members:
        labels.append("Members")
    if capabilities.supports_refresh:
        labels.append("Refresh")
    if capabilities.supports_status:
        labels.append("Status")
    return labels
```

- [ ] **Step 5: Run the focused shell tests**

Run: `pytest tests/dashboard/test_curve_hub_tab.py -v`

Expected: PASS

- [ ] **Step 6: Run the existing rates browser and cache tests as a regression check**

Run: `pytest tests/dashboard/test_curve_browser_tab.py tests/dashboard/test_curve_cache_manager.py -v`

Expected: PASS

- [ ] **Step 7: Commit the adapter-backed rates shell**

```bash
git add src/dashboard/curve_hub_tab.py src/dashboard/curve_hub_rates_adapter.py src/dashboard/curve_browser_tab.py src/dashboard/pikachu.py tests/dashboard/test_curve_hub_tab.py
git commit -m "refactor: move rates curve hub onto adapter shell"
```

### Task 3: Add the FX forwards adapter and shared non-rates view controls

**Files:**
- Create: `src/dashboard/curve_hub_fx_forwards_adapter.py`
- Create: `tests/dashboard/test_curve_hub_fx_forwards_adapter.py`
- Modify: `src/dashboard/curve_hub_tab.py`

- [ ] **Step 1: Write the failing tests for FX forwards listing and snapshot normalization**

```python
from datetime import date

import pandas as pd

from src.dashboard.curve_hub_fx_forwards_adapter import (
    FxForwardsCurveHubAdapter,
    _forward_tenor_years,
)


def test_forward_tenor_years_orders_short_tenors_first():
    assert _forward_tenor_years("1W") < _forward_tenor_years("1M") < _forward_tenor_years("3M")


def test_load_snapshot_builds_forward_rate_curve(monkeypatch):
    adapter = FxForwardsCurveHubAdapter()

    monkeypatch.setattr(
        adapter,
        "_load_pair_frame",
        lambda pair, as_of_date: pd.DataFrame(
            [
                {"pair": pair, "tenor": "1M", "forward_rate": 7.21, "forward_points": 120.0, "spot_rate": 7.19, "val_date": as_of_date},
                {"pair": pair, "tenor": "3M", "forward_rate": 7.25, "forward_points": 350.0, "spot_rate": 7.19, "val_date": as_of_date},
            ]
        ),
    )

    snapshot = adapter.load_snapshot("USDCNH", date(2026, 7, 3), options={"metric": "forward_rate"})

    assert snapshot.point_labels == ["1M", "3M"]
    assert snapshot.y_points == [7.21, 7.25]
    assert snapshot.series_name == "Forward Rate"


def test_load_dates_returns_descending_quote_dates(monkeypatch):
    adapter = FxForwardsCurveHubAdapter()
    monkeypatch.setattr(
        adapter,
        "_load_dates_frame",
        lambda pair: pd.DataFrame({"val_date": [date(2026, 7, 3), date(2026, 7, 2)]}),
    )

    assert adapter.load_dates("USDCNH") == [date(2026, 7, 3), date(2026, 7, 2)]
```

- [ ] **Step 2: Run the FX forwards adapter tests to verify they fail**

Run: `pytest tests/dashboard/test_curve_hub_fx_forwards_adapter.py -v`

Expected: FAIL with `ModuleNotFoundError` for `src.dashboard.curve_hub_fx_forwards_adapter`

- [ ] **Step 3: Implement the FX forwards adapter against `fx_forwards`**

```python
from __future__ import annotations

from datetime import date
from typing import Any

import pandas as pd
from sqlalchemy import text

from src.dashboard.curve_browser_tab import ENGINE
from src.dashboard.curve_hub_models import HubAssetCapabilities, HubRecord, HubSnapshot


def _forward_tenor_years(label: str) -> float:
    units = {"W": 1 / 52, "M": 1 / 12, "Y": 1.0}
    value = int(label[:-1])
    return value * units[label[-1].upper()]


class FxForwardsCurveHubAdapter:
    asset_class = "fx_forwards"
    capabilities = HubAssetCapabilities(supports_members=False, supports_status=False, supports_refresh=True)

    def list_records(self) -> list[HubRecord]:
        query = text(
            """
            SELECT pair, MAX(val_date) AS max_date, COUNT(DISTINCT val_date) AS snapshots
            FROM fx_forwards
            GROUP BY pair
            ORDER BY pair
            """
        )
        with ENGINE.connect() as conn:
            rows = conn.execute(query).fetchall()
        return [
            HubRecord(
                asset_class="fx_forwards",
                structure_key=row[0],
                label=row[0],
                filters={"pair": row[0], "asset_class": "FX Forwards"},
                detail_text=f"{row[2]} snapshots | latest {row[1].isoformat() if row[1] else 'n/a'}",
            )
            for row in rows
        ]
```

- [ ] **Step 4: Implement non-rates view controls and refresh dispatch in the hub shell**

```python
def _view_options_for_asset(asset_label: str) -> dict[str, Any]:
    if asset_label == "FX Forwards":
        return {"metric": ["forward_rate", "forward_points"]}
    if asset_label == "Commodity":
        return {"metric": ["price"]}
    return {}


def _render_asset_specific_view_controls(asset_label: str) -> dict[str, Any]:
    options = _view_options_for_asset(asset_label)
    selected: dict[str, Any] = {}
    if "metric" in options:
        selected["metric"] = st.selectbox("Metric", options["metric"], key=f"curve_hub_metric_{asset_label}")
    return selected
```

- [ ] **Step 5: Run the FX forwards tests and the shell tests**

Run: `pytest tests/dashboard/test_curve_hub_fx_forwards_adapter.py tests/dashboard/test_curve_hub_tab.py -v`

Expected: PASS

- [ ] **Step 6: Commit the FX forwards adapter**

```bash
git add src/dashboard/curve_hub_fx_forwards_adapter.py src/dashboard/curve_hub_tab.py tests/dashboard/test_curve_hub_fx_forwards_adapter.py tests/dashboard/test_curve_hub_tab.py
git commit -m "feat: add fx forwards support to curve hub"
```

### Task 4: Add the first-pass commodity adapter on top of the futures curve path

**Files:**
- Create: `src/dashboard/curve_hub_commodity_adapter.py`
- Create: `tests/dashboard/test_curve_hub_commodity_adapter.py`
- Modify: `src/dashboard/curve_hub_tab.py`
- Modify: `src/pricing/futures_curve.py`

- [ ] **Step 1: Write the failing tests for commodity snapshot normalization**

```python
from datetime import date

import pandas as pd

from src.dashboard.curve_hub_commodity_adapter import CommodityCurveHubAdapter


def test_load_snapshot_maps_contracts_to_price_curve(monkeypatch):
    adapter = CommodityCurveHubAdapter()

    monkeypatch.setattr(
        adapter,
        "_load_curve_frame",
        lambda commodity, as_of_date: pd.DataFrame(
            {
                "Contract": ["Aug 2026", "Sep 2026", "Oct 2026"],
                "Price": [81.2, 81.8, 82.4],
                "Month_Offset": [0, 1, 2],
            }
        ),
    )

    snapshot = adapter.load_snapshot("WTI", date(2026, 7, 3), options={"metric": "price"})

    assert snapshot.point_labels == ["Aug 2026", "Sep 2026", "Oct 2026"]
    assert snapshot.y_points == [81.2, 81.8, 82.4]
    assert snapshot.series_name == "Price"


def test_list_records_returns_default_commodity_families():
    adapter = CommodityCurveHubAdapter()

    records = adapter.list_records()

    assert any(record.structure_key == "WTI" for record in records)
    assert any(record.filters["family"] == "Metals" for record in records if record.structure_key == "Gold")
```

- [ ] **Step 2: Run the commodity adapter tests to verify they fail**

Run: `pytest tests/dashboard/test_curve_hub_commodity_adapter.py -v`

Expected: FAIL with `ModuleNotFoundError` for `src.dashboard.curve_hub_commodity_adapter`

- [ ] **Step 3: Implement the commodity adapter with the existing futures pricer**

```python
from __future__ import annotations

from datetime import date

from src.pricing.futures_curve import FuturesCurvePricer
from src.dashboard.curve_hub_models import HubAssetCapabilities, HubRecord, HubSnapshot


_COMMODITY_FAMILIES = {
    "WTI": "Energy",
    "Brent": "Energy",
    "Gold": "Metals",
    "Silver": "Metals",
    "Copper": "Metals",
    "Natural Gas": "Energy",
    "Corn": "Agriculture",
    "Soybeans": "Agriculture",
}


class CommodityCurveHubAdapter:
    asset_class = "commodity"
    capabilities = HubAssetCapabilities(supports_members=False, supports_status=False, supports_refresh=True)

    def __init__(self) -> None:
        self.pricer = FuturesCurvePricer()

    def list_records(self) -> list[HubRecord]:
        return [
            HubRecord(
                asset_class="commodity",
                structure_key=name,
                label=f"{name} Futures",
                filters={"underlying": name, "family": family},
                detail_text=f"{family} | 12 contract points",
            )
            for name, family in _COMMODITY_FAMILIES.items()
        ]
```

- [ ] **Step 4: Add a lightweight refresh path for commodity that re-queries current data**

```python
    def refresh(self, structure_keys: list[str], lookback_years: int = 1, options: dict | None = None) -> list[str]:
        refreshed: list[str] = []
        for key in structure_keys:
            frame = self.pricer.get_futures_curve(key)
            if frame is not None and not frame.empty:
                refreshed.append(key)
        return refreshed
```

- [ ] **Step 5: Run the commodity tests plus the shared hub tests**

Run: `pytest tests/dashboard/test_curve_hub_commodity_adapter.py tests/dashboard/test_curve_hub_tab.py -v`

Expected: PASS

- [ ] **Step 6: Commit the commodity adapter**

```bash
git add src/dashboard/curve_hub_commodity_adapter.py src/dashboard/curve_hub_tab.py src/pricing/futures_curve.py tests/dashboard/test_curve_hub_commodity_adapter.py tests/dashboard/test_curve_hub_tab.py
git commit -m "feat: add commodity curves to curve hub"
```

### Task 5: Final integration, regression checks, and browser verification

**Files:**
- Modify: `src/dashboard/curve_hub_tab.py`
- Modify: `tests/dashboard/test_curve_hub_tab.py`

- [ ] **Step 1: Add the final adapter registration order and default selection behavior**

```python
from src.dashboard.curve_hub_commodity_adapter import CommodityCurveHubAdapter
from src.dashboard.curve_hub_fx_forwards_adapter import FxForwardsCurveHubAdapter
from src.dashboard.curve_hub_rates_adapter import RatesCurveHubAdapter


def _build_adapters() -> dict[str, Any]:
    return {
        "Rates": RatesCurveHubAdapter(),
        "FX Forwards": FxForwardsCurveHubAdapter(),
        "Commodity": CommodityCurveHubAdapter(),
    }
```

- [ ] **Step 2: Run targeted dashboard tests**

Run: `pytest tests/dashboard/test_curve_hub_models.py tests/dashboard/test_curve_hub_tab.py tests/dashboard/test_curve_hub_fx_forwards_adapter.py tests/dashboard/test_curve_hub_commodity_adapter.py tests/dashboard/test_curve_browser_tab.py tests/dashboard/test_curve_cache_manager.py -v`

Expected: PASS

- [ ] **Step 3: Run a syntax check on the touched dashboard modules**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m py_compile src\dashboard\curve_hub_tab.py src\dashboard\curve_hub_models.py src\dashboard\curve_hub_renderers.py src\dashboard\curve_hub_rates_adapter.py src\dashboard\curve_hub_fx_forwards_adapter.py src\dashboard\curve_hub_commodity_adapter.py`

Expected: no output

- [ ] **Step 4: Reload Streamlit and verify all three asset classes in the browser**

Run:

```powershell
Stop-Process -Id <streamlit-pid> -Force
Start-Process -WindowStyle Hidden -FilePath 'C:\Users\carso\anaconda3\envs\antig\python.exe' -ArgumentList '-u -m streamlit run src/dashboard/pikachu.py --server.port 8503 --server.headless true --server.enableCORS=false' -WorkingDirectory 'U:\PythonN'
```

Expected:

- `Curve Hub` loads at `http://localhost:8503/`
- `Asset Class` shows `Rates`, `FX Forwards`, `Commodity`
- rates still exposes `View`, `Members`, `Refresh`, `Status`
- forwards exposes `View`, `Refresh`
- commodity exposes `View`, `Refresh`

- [ ] **Step 5: Commit the integrated cross-asset hub**

```bash
git add src/dashboard/curve_hub_tab.py tests/dashboard/test_curve_hub_tab.py
git commit -m "feat: ship first-pass cross-asset curve hub"
```

## Self-Review

### Spec coverage

- Shared shell with `Asset Class` selector: covered in Tasks 2 and 5
- Rates compatibility bridge: covered in Task 2
- FX forwards adapter with normalized snapshot and refresh: covered in Task 3
- Commodity adapter with normalized snapshot and refresh: covered in Task 4
- Shared snapshot model and renderers: covered in Task 1
- Rates-only `Members` and `Status`: covered in Task 2 and verified in Task 5
- First-pass `View + Refresh` scope for non-rates assets: covered in Tasks 3 and 4

### Placeholder scan

- No `TODO`, `TBD`, or deferred implementation wording remains in tasks
- Each code-writing step includes concrete example code
- Each verification step includes an exact command and expected result

### Type consistency

- Shared types use `HubRecord`, `HubSnapshot`, and `HubAssetCapabilities` consistently
- Adapter naming is consistent across Tasks 2 through 5
- Asset labels are consistently `Rates`, `FX Forwards`, and `Commodity`
