# Multi-Theme Suite & Unified Typography System Design

## 1. Overview
This specification defines the addition of **four new full-stack themes** (`emerald`, `copper`, `swiss`, `ft_paper`) to Pikachu Command Center alongside a **unified typographic scale and 5-slot per-theme font architecture** across all 10 themes. Every theme controls surface colors, data accents, card geometry, Mantine light/dark color scheme, FINOS Perspective WebAssembly grid shadow-DOM styling, Plotly live chart relayout, and distinct font selections for headings, body UI, captions, buttons, and quantitative tables.

## 2. Goals & Design Decisions
* **Balanced 4-Theme Expansion (2 Dark + 2 Light/Editorial)**:
  1. `emerald` (**🌲 Emerald Sovereign**): Deep forest surfaces with jade, mint, and teal accents for institutional rates & sovereign desks.
  2. `copper` (**🏺 Copper Macro**): Warm espresso surfaces with burnished copper and amber accents for low-glare commodities & macro workflows.
  3. `swiss` (**🏔️ Swiss Daylight**): Crisp white cards over cool alabaster surfaces with cobalt blue accents and subtle elevation shadows.
  4. `ft_paper` (**📰 FT Research Paper**): Warm salmon-ivory broadsheet surfaces with claret/terracotta accents, crisp ink borders, and editorial serif headings/captions.
* **Aligned Font Sizing From Tables to Buttons**:
  * Eliminate ad-hoc `9px`–`14px` hardcoded font sizes across `.stitch-*`, Bootstrap, Mantine, Dash DataTables, and Perspective grids.
  * Enforce one shared modular CSS variable scale (`--fs-hero`, `--fs-section`, `--fs-body`, `--fs-table-cell`, `--fs-table-header`, `--fs-button`, `--fs-caption`, `--fs-kpi`) across every component so switching themes never causes layout jumps or mismatched button/table proportions.
* **Per-Theme Caption & Button Font Personalities**:
  * Every theme (all 4 new themes + all 6 existing themes) explicitly defines 5 semantic font-family slots: `--font-heading`, `--font-ui`, `--font-caption`, `--font-button`, and `--font-data`, plus caption/button case and tracking tokens (`--tt-caption`, `--ls-caption`, `--fw-caption`, `--tt-button`, `--ls-button`, `--fw-button`).
* **Full-Stack Live Switching (Zero Server Round-Trip)**:
  * Remove hardcoded Obsidian dark hex values (`#0e0e13`, `#1b1b20`, `#2a292f`, `#ffd43b`, `#999079`) from `layout.py`, `obsidian_voltage_theme.css`, and `perspective_theme.css`, replacing them with CSS variables whose `stitch1` values preserve exact backward visual fidelity.
  * Broadcast a client-side `pikachu:themechange` event from `assets/theme_switcher.js` to dynamically re-skin Mantine (`data-mantine-color-scheme`), `<perspective-viewer>` shadow roots (`Pro Dark` vs `Pro Light` + custom font/color injection), and mounted/newly added `.js-plotly-plot` charts (`Plotly.relayout`).

---

## 3. Unified Typographic Scale & Per-Theme Font Matrix

### 3.1 Shared Size & Rhythm Tokens (`:root`)
All 10 themes share this calibrated quantitative scale (with optical compensation `--fs-caption: 11.5px` on `ft_paper` for serif legibility):

| Token | Value | Target Elements Across the App |
| :--- | :--- | :--- |
| `--fs-hero` | `18px` (`lh: 1.25`) | Page hero titles (`h2`, `.stitch-page-title`, `.mantine-Title-root[data-order="2"]`) |
| `--fs-section` | `14px` (`lh: 1.35`) | Section & card-group headings (`h3`, `h4`, `.stitch-brand-title`) |
| `--fs-body` | `12.5px` (`lh: 1.45`) | Body copy, inputs, selects, nav sublinks, sub-tabs (`.form-control`, `.mantine-Input-input`, `.nav-tabs .nav-link`, `.stitch-sublink-text`) |
| `--fs-table-cell` | `12px` (`lh: 1.4`) | **All table cells**: `.table tbody td`, Dash `.dash-table-container .dash-cell`, Perspective `regular-table td` (`tabular-nums`) |
| `--fs-button` | `11.5px` (`lh: 1`) | **All buttons**: `.btn`, `.mantine-Button-root`, `.stitch-btn-primary`, `.stitch-btn-gold`, `.stitch-btn-secondary`, `.stitch-hdr-btn`, `.psp-mode-btn`, `.stitch-filter-tab` |
| `--fs-table-header` | `11px` (`lh: 1.3`) | **All table headers**: `.table thead th`, Dash `.dash-table-container .dash-header`, Perspective `regular-table th` |
| `--fs-caption` | `11px` (`lh: 1.35`) | **All captions & structural labels**: `caption`, `small`, `.form-label`, `.mantine-InputWrapper-label`, `.card-header`, `.stitch-kpi-label`, `.stitch-metric-label`, `.stitch-breadcrumb`, `.stitch-category-row`, `.stitch-rail-group-title`, `.psp-offline-badge` |
| `--fs-kpi` | `22px` (`lh: 1.15`) | **All KPI hero metrics**: `.stitch-kpi-value`, `.stitch-metric-val` (`tabular-nums`) |

Standardized button geometry: `min-height: 30px` (`26px` for compact `.psp-mode-btn` / `.stitch-filter-tab`), `padding: 0 12px`, `display: inline-flex; align-items: center; justify-content: center`.

### 3.2 Per-Theme 5-Slot Font Selection Matrix

| Theme ID | Scheme | `--font-heading` | `--font-ui` | `--font-caption` (Captions & `th`) | `--font-button` (All Buttons) | `--font-data` (Cells & KPIs) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **`emerald`** *(New)* | Dark | `Plus Jakarta Sans` | `Plus Jakarta Sans` | `Space Grotesk` (UPPER, `0.06em`, `600`) | `Outfit` (Normal case, `0.02em`, `600`) | `JetBrains Mono` |
| **`copper`** *(New)* | Dark | `IBM Plex Sans` | `IBM Plex Sans` | `IBM Plex Mono` (UPPER, `0.07em`, `600`) | `IBM Plex Sans Condensed` (UPPER, `0.05em`, `600`) | `IBM Plex Mono` |
| **`swiss`** *(New)* | Light | `DM Sans` | `Inter` | `DM Sans` (UPPER, `0.05em`, `700`) | `Plus Jakarta Sans` (Normal case, `0.01em`, `600`) | `Fira Code` |
| **`ft_paper`** *(New)* | Light | `Newsreader` (Serif) | `Source Sans 3` | `Newsreader` (Serif, Normal case, `0.02em`, `600`, `11.5px`) | `Libre Franklin` (UPPER, `0.05em`, `700`) | `IBM Plex Mono` |
| `stitch1` | Dark | `Inter` | `Inter` | `JetBrains Mono` (UPPER, `0.06em`, `700`) | `Inter` (Normal case, `0.02em`, `600`) | `JetBrains Mono` |
| `stitch2` | Dark | `Plus Jakarta Sans` | `Plus Jakarta Sans` | `Space Grotesk` (UPPER, `0.06em`, `600`) | `Plus Jakarta Sans` (Normal case, `0.02em`, `600`) | `JetBrains Mono` |
| `bloomberg` | Dark | `IBM Plex Mono` | `IBM Plex Sans` | `JetBrains Mono` (UPPER, `0.07em`, `700`) | `JetBrains Mono` (UPPER, `0.05em`, `700`) | `JetBrains Mono` |
| `cyborg` | Dark | `Space Grotesk` | `Inter` | `Space Grotesk` (UPPER, `0.07em`, `600`) | `JetBrains Mono` (UPPER, `0.05em`, `600`) | `JetBrains Mono` |
| `slate` | Dark | `Inter` | `Inter` | `Outfit` (UPPER, `0.05em`, `600`) | `DM Sans` (Normal case, `0.01em`, `600`) | `JetBrains Mono` |
| `dawn` | Light | `DM Sans` | `Inter` | `Plus Jakarta Sans` (UPPER, `0.05em`, `600`) | `DM Sans` (Normal case, `0.01em`, `600`) | `Fira Code` |

All web fonts are imported via a consolidated Google Fonts `@import` in `assets/obsidian_voltage_theme.css` with `display=swap` and clean OS fallbacks (`-apple-system, BlinkMacSystemFont, "Segoe UI", Georgia, monospace`).

---

## 4. Color & Geometry Tokens for the 4 New Themes

| Token | `emerald` (Emerald Sovereign) | `copper` (Copper Macro) | `swiss` (Swiss Daylight) | `ft_paper` (FT Research Paper) |
| :--- | :--- | :--- | :--- | :--- |
| `--color-scheme` | `dark` | `dark` | `light` | `light` |
| `--bg-primary` | `#06110e` | `#100c0a` | `#f4f6f9` | `#fff1e5` |
| `--bg-secondary` | `#0a1814` | `#16110e` | `#ffffff` | `#fff8f2` |
| `--bg-tertiary` | `#132821` | `#241c17` | `#e9eef5` | `#f2dfce` |
| `--bg-card` | `#0d1d18` | `#1a1411` | `#ffffff` | `#fff9f5` |
| `--bg-card-hover` | `#152c25` | `#261d18` | `#f8fafc` | `#f7e7d8` |
| `--bg-sidebar` | `#050e0b` | `#0d0908` | `#ffffff` | `#f9e8d9` |
| `--bg-header` | `rgba(6, 17, 14, 0.95)` | `rgba(16, 12, 10, 0.95)` | `rgba(255, 255, 255, 0.95)` | `rgba(255, 241, 229, 0.96)` |
| `--border-subtle` | `rgba(52, 211, 153, 0.14)` | `rgba(224, 142, 69, 0.16)` | `rgba(15, 23, 42, 0.10)` | `rgba(38, 42, 51, 0.15)` |
| `--border-accent` | `rgba(16, 185, 129, 0.45)` | `rgba(224, 142, 69, 0.48)` | `rgba(15, 82, 186, 0.40)` | `rgba(153, 15, 61, 0.42)` |
| `--text-primary` | `#ecfdf5` | `#f5ebe6` | `#0f172a` | `#1d1d1b` |
| `--text-secondary` | `#b8d8cc` | `#d6c5bc` | `#334155` | `#3b3834` |
| `--text-muted` | `#7aa395` | `#9c877c` | `#64748b` | `#6b6257` |
| `--text-on-accent` | `#04120e` | `#120c08` | `#ffffff` | `#ffffff` |
| `--accent-gold` (Brand) | `#10b981` | `#e08e45` | `#0f52ba` | `#990f3d` |
| `--accent-soft-bg` | `rgba(16, 185, 129, 0.14)` | `rgba(224, 142, 69, 0.15)` | `rgba(15, 82, 186, 0.10)` | `rgba(153, 15, 61, 0.10)` |
| `--accent-green` | `#34d399` | `#4ade80` | `#059669` | `#0d7680` |
| `--accent-red` | `#f87171` | `#ef4444` | `#dc2626` | `#cc0000` |
| `--accent-amber` | `#fbbf24` | `#f59e0b` | `#d97706` | `#b45309` |
| `--accent-cyan` | `#2dd4bf` | `#f4a261` | `#0284c7` | `#0f5499` |
| `--card-radius` | `8px` | `4px` | `8px` | `2px` |
| `--card-shadow` | `none` | `none` | `0 1px 3px rgba(15, 23, 42, 0.06)` | `0 1px 2px rgba(38, 42, 51, 0.05)` |

---

## 5. Architecture & File Modifications

### 5.1 `src/dash_app/utils/theme_manager.py`
* Add `emerald`, `copper`, `swiss`, and `ft_paper` definitions (including surface, accent, font, and geometry tokens) to `THEMES`, and update existing theme entries with their 5-slot font tokens so server-side helpers (`get_theme_names()`, `build_theme_css()`) remain authoritative and testable.

### 5.2 `assets/obsidian_voltage_theme.css`
* Import Google Fonts for the 5-slot typography matrix (`Inter`, `Plus Jakarta Sans`, `Space Grotesk`, `Outfit`, `IBM Plex Sans`, `IBM Plex Sans Condensed`, `IBM Plex Mono`, `DM Sans`, `Newsreader`, `Source Sans 3`, `Libre Franklin`, `Fira Code`, `JetBrains Mono`).
* Define shared size tokens in `:root` and full color + 5-slot typography + geometry tokens for all 10 themes (`stitch1`, `stitch2`, `emerald`, `copper`, `swiss`, `ft_paper`, `bloomberg`, `cyborg`, `slate`, `dawn`).
* Refactor hardcoded colors and font sizes in `.stitch-*`, `#app-sidebar`, `.mantine-*`, `.card*`, `.table*`, `.btn*`, `.alert*`, and `.dash-table-container*` to consume CSS variables (`--bg-sidebar`, `--bg-header`, `--bg-card`, `--bg-tertiary`, `--text-primary`, `--text-muted`, `--accent-gold`, `--accent-soft-bg`, `--text-on-accent`, `--font-heading`, `--font-caption`, `--font-button`, `--font-data`, `--fs-*`).

### 5.3 `src/dash_app/layout.py`
* Update `#theme-selector` options to include the 4 new themes with descriptive labels (`🌲 Emerald Sovereign`, `🏺 Copper Macro`, `🏔️ Swiss Daylight`, `📰 FT Research Paper`).
* Remove `forceColorScheme="dark"` lock on `dmc.MantineProvider` (replacing with `defaultColorScheme="dark"` so client-side `data-mantine-color-scheme` toggles cleanly between `"dark"` and `"light"`).
* Replace inline hardcoded hex values in `AppShellNavbar`, `AppShellHeader`, search `Kbd` badges, status card, and `_build_hover_nav` / `_build_accordion` / `_build_expanded_nav` with CSS variable references (`var(--bg-sidebar)`, `var(--bg-header)`, `var(--accent-gold)`, `var(--text-muted)`, `var(--text-primary)`).

### 5.4 `assets/theme_switcher.js`
* Maintain a `LIGHT_THEMES = new Set(['dawn', 'swiss', 'ft_paper'])` registry.
* On `applyTheme(theme)`:
  1. Set `data-theme` on `document.documentElement` and `document.body`, plus `.theme-<name>` class.
  2. Set `data-mantine-color-scheme` to `'light'` or `'dark'` on `document.documentElement` so all Mantine selects, inputs, modals, and accordions adapt automatically.
  3. Dispatch `window.dispatchEvent(new CustomEvent('pikachu:themechange', { detail: { theme, isLight } }))`.
  4. Sync `#theme-selector` display if needed and persist `pikachu_active_theme` in `localStorage`.
* Add **Plotly Live Theme Adapter**:
  * Read active computed CSS variables (`--bg-card`, `--text-primary`, `--text-secondary`, `--text-muted`, `--border-subtle`, `--font-ui`, `--font-heading`, `--font-caption`, `--font-data`).
  * Call `window.Plotly.relayout(plotEl, ...)` on all `.js-plotly-plot` nodes on `pikachu:themechange` and via a debounced `MutationObserver` when new charts mount during tab switches. Guard safely if `window.Plotly` is absent or if a plot has not finished initializing (`!plotEl._fullLayout`).

### 5.5 `assets/perspective_theme.css` & `assets/perspective_bridge.js`
* Update `assets/perspective_theme.css` so `.psp-grid-container`, `.psp-toolbar`, `.psp-mode-btn`, `.psp-offline-badge`, `.psp-fallback-slot`, and `perspective-viewer` use `var(--bg-card)`, `var(--bg-tertiary)`, `var(--border-subtle)`, `var(--text-primary)`, `var(--accent-cyan)`, `var(--font-button)`, `var(--fs-button)`, `var(--font-caption)`, `var(--fs-table-header)`, `var(--font-data)`, and `var(--fs-table-cell)`.
* Update `assets/perspective_bridge.js`:
  * Load `pro.css` alongside `pro-dark.css` so Perspective supports both light and dark modes natively.
  * Replace `applyHighContrastDarkTheme(viewer)` with `applyPerspectiveTheme(viewer)`, reading computed theme tokens from `document.body`, switching `viewer.setAttribute("theme", isLight ? "Pro Light" : "Pro Dark")`, and updating an injected `<style id="pikachu-psp-theme">` inside `viewer.shadowRoot` with the active theme's surface, header (`--font-caption`, `--fs-table-header`), and cell (`--font-data`, `--fs-table-cell`) rules.
  * Listen to `window.addEventListener('pikachu:themechange', ...)` to update all mounted `<perspective-viewer>` instances in place without reloading WebAssembly tables.

---

## 6. Edge Cases & Fallbacks
* **Offline / Font CDN Blocked**: Every `--font-*` declaration includes native OS font stacks (`Segoe UI`, `Helvetica Neue`, `Georgia`, `Consolas`) so metrics and alignment hold even without internet access.
* **Light Theme Button & Badge Contrast**: Buttons using `--accent-gold` background pair with `--text-on-accent` (`#ffffff` on dark cobalt `#0f52ba` and claret `#990f3d`; dark ink `#0a0a0c` on bright gold `#ffd43b` and jade `#10b981`), guaranteeing WCAG AA contrast across all 10 themes.
* **Perspective Re-Theming Idempotency**: Re-use a single `<style data-pikachu-psp-style="1">` tag inside each viewer's `shadowRoot` rather than appending duplicate style tags on repeated theme switches.
* **Plotly Guardrails**: Only relayout layout-level properties (`paper_bgcolor`, `plot_bgcolor`, `font`, `title.font`, `legend.font`, `xaxis`/`yaxis` grid & tick fonts) so multi-series trace colors and custom annotations remain intact.

## 7. Verification Plan
1. Unit test `theme_manager.py` to confirm all 10 themes validate and expose required surface and 5-slot font tokens.
2. Verify Python compilation across `src/dash_app/layout.py` and `src/dash_app/utils/theme_manager.py`.
3. Restart live Dash server on port `8050` and run a Playwright end-to-end verification script across Home (`/`), Macro Monitor (`/macro-monitor`), and Rates/FX Vol:
   * Assert computed `font-family` and `font-size` alignment across buttons (`11.5px`), captions & table headers (`11px` / `11.5px` on `ft_paper`), and table cells (`12px`) for each of the 4 new themes.
   * Assert Mantine color scheme (`light` vs `dark`), Perspective shadow-DOM contrast, and Plotly chart background/text adaptation.
   * Capture visual verification screenshots in `docs/stitch/` for `emerald`, `copper`, `swiss`, and `ft_paper`, and mirror all modified files to `U:\PythonN`.
