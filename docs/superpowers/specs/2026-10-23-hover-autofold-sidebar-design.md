# Hover Auto-Folding Sidebar Design

## 1. Overview
This specification details the implementation of an interactive, auto-folding left sidebar menu for the Pikachu Dashboard in Dash / Dash Mantine Components (DMC). The sidebar collapses into a sleek 64px icon rail by default and automatically expands to full width (260px) as an overlay on mouse hover, auto-folding back when the cursor leaves.

## 2. User Requirements & Decisions
* **Folding Behavior**: By default, the left menu stays collapsed as a compact icon-only rail (~64px). Hovering anywhere over the sidebar expands it to full width (260px). When the cursor leaves the sidebar, it folds back automatically.
* **Content Interaction**: The expanded sidebar floats as an overlay (`position: fixed`/`absolute`, elevated `z-index`, drop shadow) over the page content. The main page content remains positioned with a fixed 64px left gutter, completely eliminating layout shifts, jitter, and expensive chart reflows during hover.
* **Collapsed Visuals**: Top controls (Theme Selector, Global Context Search, and Status Card) smoothly collapse and fade out in folded mode; only clean icons are visible. On hover, all controls and labels fade in smoothly.
* **Group Headers**: Accordion category controls are equipped with category icons so that each group has an identifiable icon in the folded rail.

## 3. Architecture & File Changes

### 3.1 `src/dash_app/layout.py`
* Update `dmc.AppShell(navbar={"width": 64, "breakpoint": "sm"}, ...)` so that the AppShell reserves a static 64px width for the folded rail.
* Add `id="app-sidebar"` and class `collapsible-sidebar` to `dmc.AppShellNavbar`.
* Wrap `#sidebar-status-card`, `#theme-selector`, and `#master-ticker` inside an `html.Div(className="sidebar-top-controls")`.
* In `SIDEBAR_GROUPS`, assign a default group icon to each category (e.g., `akar-icons:server` for DATA HUB, `akar-icons:graph` for EQUITIES, `akar-icons:statistic-up` for RATES, etc.).
* Update `dmc.AccordionControl` in `_build_accordion` to include the category icon in `icon` / `leftSection` so the group header shows an icon in the folded rail.

### 3.2 `assets/sidebar.css`
* Create `assets/sidebar.css` (automatically served by Dash's asset pipeline).
* **Sidebar Base & Transitions**:
  * Default (`#app-sidebar`):
    * `width: 64px !important`
    * `min-width: 64px !important`
    * `transition: width 0.25s cubic-bezier(0.4, 0, 0.2, 1), box-shadow 0.25s ease`
    * `overflow-x: hidden`
    * `z-index: 1000`
    * `box-shadow: none`
  * Hover (`#app-sidebar:hover`):
    * `width: 260px !important`
    * `box-shadow: 6px 0 24px rgba(0, 0, 0, 0.55)`
    * `transition-delay: 0.08s` (slight debounce to prevent jitter during fast cursor crossing)
* **Top Controls (`.sidebar-top-controls`)**:
  * Default: `max-height: 0`, `opacity: 0`, `overflow: hidden`, `pointer-events: none`, `margin-bottom: 0`, `transition: opacity 0.2s ease, max-height 0.25s ease`
  * On `#app-sidebar:hover .sidebar-top-controls`: `max-height: 320px`, `opacity: 1`, `pointer-events: auto`, `margin-bottom: 1rem`
* **Nav Links & Accordion Text**:
  * Text labels inside `dmc.NavLink` and `dmc.AccordionControl`:
    * Default: `opacity: 0`, `white-space: nowrap`, `transition: opacity 0.2s ease`
    * Hover: `opacity: 1`
  * Accordion chevrons: hidden when collapsed (`opacity: 0`), visible on hover (`opacity: 1`).
  * Ensure icon wrapper (`.mantine-NavLink-section`, etc.) remains strictly visible and aligned at the center of the 64px rail.

## 4. Edge Cases & Constraints
* **Scrollbars**: In collapsed mode (64px), horizontal scrollbars must be hidden (`overflow-x: hidden`). Vertical scrolling in `dmc.ScrollArea` should be enabled on hover if menu height exceeds viewport.
* **Clickable Area**: Top controls must have `pointer-events: none` while collapsed so invisible inputs cannot accidentally intercept clicks.
* **Responsive Breakpoint**: At screen widths below Mantine's `sm` breakpoint, standard mobile drawer or hide behavior is maintained.
* **Theme Compatibility**: Transparent backgrounds are avoided; the sidebar background uses the theme background (`var(--mantine-color-body)` or Cyborg dark theme surface color `#060606`) to ensure content underneath does not show through when expanded.

## 5. Verification Plan
* Validate Python syntax in `src/dash_app/layout.py`.
* Validate CSS syntax in `assets/sidebar.css`.
* Launch application check or smoke test verifying `get_layout()` builds cleanly.
* Confirm that all group icons and links retain their original routes, IDs, and callbacks (`sidebar-accordion`, `theme-selector`, `master-ticker`).
