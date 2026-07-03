## Curve Hub Cross-Asset Design

### Goal

Expand the existing Curve Hub so it can host multiple curve-like asset families without breaking the current rates workflow. The first pass adds `FX Forwards` and `Commodity` as adapter-backed asset classes inside the same page, with the hub optimized for viewing snapshots, comparing dates, and refreshing data.

### Scope

In scope for this phase:

- Keep the current rates hub behavior working
- Add an `Asset Class` selector to the hub
- Support `Rates`, `FX Forwards`, and `Commodity` inside the same shell
- Normalize snapshot viewing so each asset can render a table and chart
- Support refresh actions for all three supported asset classes
- Keep `Members` and detailed preload/status controls rates-first

Out of scope for this phase:

- Equity and credit integration
- A unified persistent registry for non-rates assets
- Full parity editing workflows for forwards and commodity curves
- Database migrations that force all curve-like assets into one physical table

### Product Direction

The hub remains one user-facing destination. Users should not need to learn separate pages for rates curves, FX forward curves, and commodity term structures. Instead, they start by choosing an `Asset Class`, then follow the same broad pattern:

1. Choose a structure
2. Choose a date
3. View a normalized curve snapshot
4. Compare across dates
5. Refresh if needed

Rates keeps its current richer workflow, while the new asset classes enter with a lighter `view + refresh` contract.

### User Experience

The hub layout should become:

- Top-level `Asset Class` selector
- Asset-specific filters
- Structure selector
- Date selector
- Tabs that adapt to the selected asset class

#### Rates

Workflow stays close to the current page:

- Filters: `Region`, `Currency`, `Curve Type`, `Search`, `BBG`
- Selection: one curve key and one as-of date
- Tabs: `View`, `Members`, `Refresh`, `Status`

#### FX Forwards

Workflow becomes:

- Filters: `Pair`, optional `Search`
- Selection: one FX pair and one quote date
- Viewer option: `Metric` such as `Forward Rate` or `Forward Points`
- Tabs: `View`, `Refresh`

The `View` tab renders tenors on the x-axis and the selected forward metric on the y-axis.

#### Commodity

Workflow becomes:

- Filters: `Underlying` or `Curve Family`, optional `Search`
- Selection: one commodity curve and one as-of date
- Viewer option: `Metric` appropriate to the source, such as level, spread, or normalized term value
- Tabs: `View`, `Refresh`

The `View` tab renders contract-bucket or expiry-ordered points as a term structure.

### Shared Snapshot Model

The hub should use one normalized in-memory snapshot contract instead of forcing all data into the same table. The model should be simple and renderer-friendly.

Suggested fields:

- `asset_class`
- `structure_key`
- `label`
- `as_of_date`
- `x_points`
- `y_points`
- `point_labels`
- `series_name`
- `meta`

Interpretation:

- `x_points`: numeric positions used for plotting
- `y_points`: numeric values shown in the chart
- `point_labels`: display labels such as `1M`, `3M`, `Jun26`, `CLZ6`
- `meta`: asset-specific detail shown in summary chips or captions

This model is only for the hub UI layer. It does not require rewriting existing storage schemas.

### Adapter Contract

Each asset class should implement a small adapter contract so the hub shell can stay generic.

Required capabilities:

- `list_records()`
  Returns the available structures with labels and filter metadata
- `load_dates(structure_key)`
  Returns valid snapshot dates for the selected structure
- `load_snapshot(structure_key, as_of_date, options=None)`
  Returns the normalized snapshot model
- `refresh(structure_keys, lookback_years=1, options=None)`
  Runs the asset-specific refresh logic and returns refreshed structure keys

Optional capabilities:

- `render_controls()`
  Supplies asset-specific view controls such as metric selection
- `status_frame()`
  Provides rates-style status information when a clean status concept exists
- `supports_members`
- `supports_status`

The hub shell should never know how a given asset reaches Bloomberg or the database. It only consumes the adapter interface.

### Module Boundaries

#### Hub shell

`src/dashboard/curve_hub_tab.py`

Responsibilities:

- Page layout
- Asset class selection
- Shared filtering frame
- Structure/date selection
- Tab selection
- Delegation to asset adapters

This file should stop owning rates-specific data access directly.

#### Shared models

`src/dashboard/curve_hub_models.py`

Responsibilities:

- `HubRecord`
- `HubSnapshot`
- `HubAdapter`
- lightweight helpers for common typing and optional feature flags

#### Shared rendering

`src/dashboard/curve_hub_renderers.py`

Responsibilities:

- generic meta strip rendering
- generic table rendering
- generic chart rendering
- generic historical comparison rendering

These helpers should render from the normalized snapshot model and not depend on a specific asset class.

#### Rates adapter

`src/dashboard/curve_hub_rates_adapter.py`

Responsibilities:

- wrap the current `curve_objects` workflow
- reuse existing logic from `curve_browser_tab.py` and `curve_cache_manager.py`
- preserve `Members`, `Refresh`, and `Status`

This adapter should be the compatibility bridge, not a rewrite of rates infrastructure.

#### FX forwards adapter

`src/dashboard/curve_hub_fx_forwards_adapter.py`

Responsibilities:

- read from `fx_forwards`
- group rows by `pair`
- order tenor points consistently
- expose selectable metrics such as `forward_rate` and `forward_points`
- provide date history by `quote_date`
- invoke the appropriate refresh path for forwards data

#### Commodity adapter

`src/dashboard/curve_hub_commodity_adapter.py`

Responsibilities:

- use the repo's existing commodity or futures-term-structure source
- identify the right curve key and expiry ordering
- normalize the snapshot into the shared plot/table shape
- invoke the appropriate refresh path for commodity structures

### Data Mapping

#### Rates

Source:

- `curve_objects`
- `curve_registry.json`

Mapping:

- `structure_key` maps to `curve_key`
- `point_labels` come from tenor keys
- `y_points` come from `tenor_rates`
- refresh remains Bloomberg curve fetch via the current cache manager

#### FX Forwards

Source:

- `fx_forwards`

Mapping:

- `structure_key` maps to `pair`
- snapshot date maps to `quote_date`
- `point_labels` come from `tenor`
- `y_points` map to a chosen metric such as `forward_rate` or `forward_points`
- metadata can include spot and available tenor count

Refresh:

- reuse the existing forwards population/update path rather than inventing an inline Bloomberg loader inside the hub

#### Commodity

Source:

- existing commodity or futures-term-structure loaders already present in the repo

Mapping:

- `structure_key` maps to the chosen commodity curve identifier
- `point_labels` map to ordered expiries or contract buckets
- `y_points` map to the selected commodity curve metric

Refresh:

- call the existing commodity refresh or ingestion path rather than duplicating extraction logic in Streamlit

### Refresh Strategy

The hub should distinguish between page-level refresh controls and asset-specific ingestion.

Shared refresh UI:

- refresh scope
- lookback years when supported
- preview of selected structures

Asset behavior:

- Rates: existing direct curve refresh remains in-app
- FX Forwards: refresh calls the existing forwards population path
- Commodity: refresh calls the existing commodity update path

This keeps the hub as an orchestration layer instead of making it the source of truth for each ETL path.

### Compatibility

The current `Curve Hub` nav item remains the entry point. Existing users looking for rates curves should land in `Asset Class = Rates` by default and see essentially the current experience.

Old curve page aliases should continue to route into the hub so bookmarks and session state do not break.

### Error Handling

The hub should fail per asset, not globally.

Rules:

- if one adapter cannot list data, the page should show an asset-scoped error and allow the user to switch assets
- if a snapshot has no usable points, show a clear empty-state message
- if a refresh path is unsupported or unavailable, show an explicit message instead of hiding the action silently
- adapter exceptions should be caught and rendered as user-facing errors in the selected asset section

### Testing

Add focused tests around the new abstraction boundary.

Tests should cover:

- normalized snapshot rendering helpers
- rates adapter compatibility with existing behavior
- FX forwards adapter record listing, date loading, and snapshot normalization
- commodity adapter normalization and ordering
- hub tab behavior when switching asset classes
- asset-specific tab visibility
- refresh dispatch by adapter

The first pass does not require end-to-end browser tests for every asset, but the selection flow and rendering logic should be validated in unit tests where practical.

### Implementation Notes

The safest path is incremental:

1. Extract shared rendering and a rates adapter first
2. Move the current hub onto the adapter interface while preserving behavior
3. Add FX forwards adapter and hook it into the shell
4. Add commodity adapter and hook it into the shell
5. Add tests around each adapter and the shared shell

This sequence keeps the current hub usable throughout the transition.

### Risks

- Commodity data may not yet exist in one clean, hub-ready table, so adapter scope may need to start with the most stable existing source
- FX forwards refresh may be batch-oriented and slower than the current rates refresh path
- If too much rates-specific logic stays inside `curve_hub_tab.py`, the abstraction will look generic but still be hard to extend

### Recommendation

Proceed with a shared hub shell plus per-asset adapters, starting with `Rates`, `FX Forwards`, and `Commodity`, and keep the first non-rates pass limited to `View + Refresh`.
