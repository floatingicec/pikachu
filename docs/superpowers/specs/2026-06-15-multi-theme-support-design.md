# Multi-Theme Support for Pikachu Dashboard

## Overview
Add 4 user-selectable themes to the Pikachu dashboard: Pikachu Dark (current), Bloomberg (black/gold), Onyx (monochrome low-saturation), and Dawn (light/cream).

## Architecture
The existing `assets/styles.css` already uses CSS custom properties (`var(--bg-primary)` etc.) for all colors. This makes theme switching trivial: define 4 `:root` variable blocks and swap them on selection.

### Components
1. **Theme definitions** — 4 sets of CSS custom property values (the 25 properties already in `:root`)
2. **Theme switcher UI** — dropdown/radio in sidebar, stored in `st.session_state.theme`
3. **CSS injection** — on each rerun, inject the selected theme's `:root` overrides after loading the base CSS

### Theme Color Palettes

| Property | Pikachu Dark | Bloomberg | Onyx | Dawn |
|---|---|---|---|---|
| `--bg-primary` | `#0a0a0c` | `#000000` | `#1a1a1a` | `#f5f0eb` |
| `--bg-secondary` | `#141419` | `#0d0d0d` | `#222222` | `#ffffff` |
| `--bg-tertiary` | `#1b1c23` | `#1a1a1a` | `#2a2a2a` | `#e8e3dc` |
| `--bg-card` | `rgba(25,27,36,0.95)` | `rgba(20,20,20,0.95)` | `rgba(40,40,40,0.95)` | `rgba(255,255,255,0.95)` |
| `--text-primary` | `#ffffff` | `#ffffff` | `#e0e0e0` | `#1a1a2e` |
| `--text-secondary` | `#d8dee6` | `#c0c0c0` | `#b0b0b0` | `#4a4a6a` |
| `--text-muted` | `#a3afbf` | `#808080` | `#808080` | `#888899` |
| `--accent-blue` | `#5b7aff` | `#ffd700` | `#6ba3d6` | `#4361ee` |
| `--accent-cyan` | `#00e5ff` | `#ffd700` | `#888888` | `#00b4d8` |
| `--accent-green` | `#00f5d4` | `#00ff7f` | `#6b8e6b` | `#2ec4b6` |
| `--accent-red` | `#ff4b4b` | `#ff4444` | `#cc6666` | `#e63946` |
| `--accent-amber` | `#ffbe0b` | `#ffd700` | `#999966` | `#f4a261` |
| `--border-subtle` | `rgba(255,255,255,0.20)` | `rgba(255,255,255,0.15)` | `rgba(255,255,255,0.10)` | `rgba(0,0,0,0.15)` |

### Files Modified
- `src/dashboard/pikachu.py` — add theme selector to sidebar; inject selected theme's CSS vars after `load_css()`
- `src/dashboard/assets/styles.css` — unchanged (already uses `var(--*)` everywhere)

### File Created
- `src/dashboard/theme_manager.py` — module holding 4 theme definitions + helper to return CSS `:root` block

### Theme Switcher UI
- Dropdown in sidebar, between the brand header and the first expander group
- Label: "🎨 Theme"
- Options: Pikachu Dark, Bloomberg, Onyx, Dawn
- Default: Pikachu Dark
- On change: sets `st.session_state.theme` → triggers `st.rerun()` → injected CSS changes

## Why Not Streamlit Native Themes?
Streamlit's `[theme]` in `.streamlit/config.toml` only controls basic colors (primaryColor, backgroundColor, etc.) and cannot override chart backgrounds or fine-grained component styling. The CSS variable approach gives full control.

## Testing
1. Select each theme from the dropdown → verify all tabs render without visible CSS breakage
2. Visual check: tab colors, sidebar, dataframes, buttons, chart backgrounds
3. Playwright: navigate each page under each theme, take screenshot, verify 0 console errors
