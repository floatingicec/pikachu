# -*- coding: utf-8 -*-
"""TDD Test Suite for Multi-Theme Suite & Aligned 5-Slot Typography Architecture."""

from __future__ import annotations

import json
from pathlib import Path

import plotly.utils
import pytest

from src.dash_app.utils import theme_manager


ACTIVE_TEN_THEMES = (
    "stitch1",
    "stitch2",
    "emerald",
    "copper",
    "swiss",
    "ft_paper",
    "bloomberg",
    "cyborg",
    "slate",
    "dawn",
)


def test_four_new_themes_registered_in_theme_manager():
    names = theme_manager.get_theme_names()
    for theme_id in ("emerald", "copper", "swiss", "ft_paper"):
        assert theme_id in names
        css_block = theme_manager.build_theme_css(theme_id)
        assert css_block.startswith("<style>:root {")
        assert "--font-caption:" in css_block
        assert "--font-button:" in css_block


def test_theme_options_expose_all_ten_themes_for_selector():
    options = theme_manager.THEME_OPTIONS
    option_values = [opt["value"] for opt in options]
    for theme_id in ACTIVE_TEN_THEMES:
        assert theme_id in option_values


def test_light_vs_dark_scheme_classification():
    assert theme_manager.is_light_theme("swiss") is True
    assert theme_manager.is_light_theme("ft_paper") is True
    assert theme_manager.is_light_theme("dawn") is True
    assert theme_manager.is_light_theme("emerald") is False
    assert theme_manager.is_light_theme("copper") is False
    assert theme_manager.is_light_theme("stitch1") is False


def test_all_ten_themes_define_required_surface_accent_and_five_font_slots():
    required_vars = (
        "--color-scheme",
        "--bg-primary",
        "--bg-secondary",
        "--bg-tertiary",
        "--bg-card",
        "--bg-card-hover",
        "--bg-sidebar",
        "--bg-header",
        "--border-subtle",
        "--border-accent",
        "--text-primary",
        "--text-secondary",
        "--text-muted",
        "--text-on-accent",
        "--accent-gold",
        "--accent-soft-bg",
        "--accent-green",
        "--accent-red",
        "--accent-amber",
        "--accent-cyan",
        "--card-radius",
        "--card-shadow",
        "--font-heading",
        "--font-ui",
        "--font-caption",
        "--font-button",
        "--font-data",
        "--tt-caption",
        "--ls-caption",
        "--fw-caption",
        "--tt-button",
        "--ls-button",
        "--fw-button",
    )
    for theme_id in ACTIVE_TEN_THEMES:
        tokens = theme_manager.THEMES[theme_id]
        for var in required_vars:
            assert var in tokens and str(tokens[var]).strip(), f"{theme_id} missing {var}"


def test_each_new_theme_has_distinct_caption_and_button_font_choices():
    new_themes = ("emerald", "copper", "swiss", "ft_paper")
    caption_fonts = {t: theme_manager.THEMES[t]["--font-caption"] for t in new_themes}
    button_fonts = {t: theme_manager.THEMES[t]["--font-button"] for t in new_themes}

    # Every one of the 4 new themes has its own distinct caption font and its own distinct button font
    assert len(set(caption_fonts.values())) == 4, f"Expected 4 distinct caption fonts, got {caption_fonts}"
    assert len(set(button_fonts.values())) == 4, f"Expected 4 distinct button fonts, got {button_fonts}"

    # Within each new theme, caption and button fonts are purposefully differentiated
    for t in new_themes:
        assert caption_fonts[t] != button_fonts[t], f"{t} should differentiate caption vs button font"

    # FT Research Paper uses Newsreader editorial serif for heading & caption, Libre Franklin for buttons
    assert "Newsreader" in theme_manager.THEMES["ft_paper"]["--font-heading"]
    assert "Newsreader" in theme_manager.THEMES["ft_paper"]["--font-caption"]
    assert "Libre Franklin" in theme_manager.THEMES["ft_paper"]["--font-button"]


def test_obsidian_voltage_css_defines_unified_scale_and_four_new_themes():
    root = Path(__file__).resolve().parents[2]
    css_path = root / "assets" / "obsidian_voltage_theme.css"
    css = css_path.read_text(encoding="utf-8")

    # 1. Consolidated Google Fonts (core eager in CSS + alternate themes lazy-loaded in theme_switcher.js)
    theme_js = (root / "assets" / "theme_switcher.js").read_text(encoding="utf-8")
    font_sources = css + "\n" + theme_js
    for font_name in (
        "Plus+Jakarta+Sans",
        "Space+Grotesk",
        "Outfit",
        "IBM+Plex+Sans",
        "IBM+Plex+Mono",
        "DM+Sans",
        "Newsreader",
        "Source+Sans+3",
        "Libre+Franklin",
        "Fira+Code",
        "JetBrains+Mono",
    ):
        assert font_name in font_sources, f"Missing Google Font {font_name} in CSS/lazy loader"

    # 2. Shared modular size rhythm across tables, buttons, and captions
    for scale_decl in (
        "--fs-hero: 18px",
        "--fs-section: 14px",
        "--fs-body: 12.5px",
        "--fs-table-cell: 12px",
        "--fs-button: 11.5px",
        "--fs-table-header: 11px",
        "--fs-caption: 11px",
        "--fs-kpi: 22px",
    ):
        assert scale_decl in css, f"Missing size token {scale_decl}"

    # 3. All 4 new theme blocks present
    for theme_id in ("emerald", "copper", "swiss", "ft_paper"):
        assert f'[data-theme="{theme_id}"]' in css
        assert f".theme-{theme_id}" in css

    # 4. Variable-driven sidebar, buttons, captions, and tables (no hardcoded #0e0e13 lock on sidebar)
    assert "background-color: #0e0e13 !important;" not in css
    assert "var(--bg-sidebar" in css
    assert "var(--font-button)" in css
    assert "var(--font-caption)" in css
    assert "var(--fs-button)" in css
    assert "var(--fs-table-cell)" in css
    assert "var(--fs-table-header)" in css
    assert "var(--fs-caption)" in css


def test_layout_exposes_new_themes_and_uses_css_variables_without_dark_lock():
    from src.dash_app.layout import get_layout

    layout = get_layout()
    serialized = json.dumps(layout, cls=plotly.utils.PlotlyJSONEncoder)

    # 1. All 4 new themes are selectable in #theme-selector
    for theme_id in ("emerald", "copper", "swiss", "ft_paper"):
        assert f'"value": "{theme_id}"' in serialized

    # 2. MantineProvider is not hard-locked to forceColorScheme="dark"
    assert '"forceColorScheme": "dark"' not in serialized

    # 3. Sidebar and header use CSS custom properties rather than hardcoded #0e0e13
    assert "var(--bg-sidebar)" in serialized
    assert "var(--bg-header)" in serialized
    assert '"backgroundColor": "#0e0e13"' not in serialized


def test_theme_switcher_js_syncs_mantine_scheme_dispatches_event_and_restyles_plotly():
    root = Path(__file__).resolve().parents[2]
    js = (root / "assets" / "theme_switcher.js").read_text(encoding="utf-8")

    for light_id in ("dawn", "swiss", "ft_paper"):
        assert f"'{light_id}'" in js or f'"{light_id}"' in js

    assert "data-mantine-color-scheme" in js
    assert "pikachu:themechange" in js
    assert "Plotly.relayout" in js
    assert "MutationObserver" in js


def test_perspective_assets_support_theme_bus_and_aligned_typography():
    root = Path(__file__).resolve().parents[2]
    psp_css = (root / "assets" / "perspective_theme.css").read_text(encoding="utf-8")
    psp_js = (root / "assets" / "perspective_bridge.js").read_text(encoding="utf-8")

    # CSS uses aligned typography & surface variables while keeping #12161f / #263042 fallbacks
    assert "var(--font-button" in psp_css
    assert "var(--fs-button" in psp_css
    assert "var(--font-caption" in psp_css
    assert "var(--fs-table-header" in psp_css
    assert "var(--font-data" in psp_css
    assert "var(--fs-table-cell" in psp_css
    assert "#12161f" in psp_css
    assert "#263042" in psp_css

    # JS loads pro.css for light themes, listens to pikachu:themechange, and injects --font-caption / --font-data
    assert "pro.css" in psp_js
    assert "Pro Light" in psp_js
    assert "Pro Dark" in psp_js
    assert "pikachu:themechange" in psp_js
    assert "--font-caption" in psp_js
    assert "--font-data" in psp_js


def test_home_tab_and_page_doc_banner_use_semantic_theme_and_typography_variables():
    from src.dash_app.tabs import home_tab
    from src.dash_app.components.page_doc_banner import render_page_doc_banner

    home_json = json.dumps(home_tab.layout(), cls=plotly.utils.PlotlyJSONEncoder)
    banner_json = json.dumps(render_page_doc_banner("/fxvol"), cls=plotly.utils.PlotlyJSONEncoder)

    # Home tab uses semantic theme & font variables instead of hardcoded white/obsidian surfaces
    assert '"color": "#ffffff"' not in home_json
    assert '"backgroundColor": "#1b1b20"' not in home_json
    assert "var(--font-data)" in home_json
    assert "var(--font-caption)" in home_json
    assert "var(--fs-table-header)" in home_json
    assert "var(--fs-table-cell)" in home_json

    # Universal 58-tab Page Doc Banner uses --font-heading, --font-caption, and theme surface tokens
    assert '"color": "#fff4db"' not in banner_json
    assert '"backgroundColor": "#1b1b20"' not in banner_json
    assert "var(--font-heading)" in banner_json
    assert "var(--font-caption)" in banner_json

    from src.dash_app.components.copilot_widget import render_copilot_fab
    fab_json = json.dumps(render_copilot_fab(), cls=plotly.utils.PlotlyJSONEncoder)
    assert '"color": "#ffffff"' not in fab_json
    assert "var(--text-primary)" in fab_json
    assert "var(--font-button)" in fab_json


def test_foldable_sidebar_hover_slides_main_panel_by_196px_without_covering():
    root = Path(__file__).resolve().parents[2]
    css = (root / "assets" / "obsidian_voltage_theme.css").read_text(encoding="utf-8")

    # Foldable hover slides .mantine-AppShell-main right by 196px (260px - 64px) without resizing charts
    assert "translateX(196px)" in css
    assert "#app-sidebar:hover ~ .mantine-AppShell-main" in css
    # Accordion and expanded modes explicitly keep transform: none so they do not double-shift
    assert 'body[data-nav-mode="accordion"] .mantine-AppShell-main' in css
    assert "transform: none !important;" in css
