# -*- coding: utf-8 -*-
"""Theme definitions for Pikachu Dashboard.

Each theme is a dict of CSS custom property overrides.
"""

from __future__ import annotations

from typing import Dict, List


# ── Theme Definitions ──────────────────────────────────────────────────────

THEMES: Dict[str, Dict[str, str]] = {
    "stitch2": {
        "--bg-primary":    "#060e20",
        "--bg-secondary":  "#0b1326",
        "--bg-tertiary":   "#131b2e",
        "--bg-card":       "#131b2e",
        "--bg-card-hover": "#1c263e",
        "--border-subtle": "rgba(148, 163, 184, 0.14)",
        "--border-accent": "rgba(37, 99, 235, 0.5)",
        "--text-primary":  "#dae2fd",
        "--text-secondary":"#c3c6d7",
        "--text-muted":    "#8d90a0",
        "--accent-gold":   "#2563eb",
        "--accent-green":  "#00a6e0",
        "--accent-red":    "#ff4b4b",
        "--accent-amber":  "#f59e0b",
        "--accent-cyan":   "#7bd0ff",
        "--glow-blue":     "0 0 16px rgba(37, 99, 235, 0.2)",
        "--glow-cyan":     "0 0 12px rgba(123, 208, 255, 0.2)",
    },
    "stitch1": {
        "--bg-primary":    "#0a0a0c",
        "--bg-secondary":  "#141419",
        "--bg-tertiary":   "#1b1c23",
        "--bg-card":       "#141419",
        "--bg-card-hover": "#1f1f26",
        "--border-subtle": "rgba(255, 255, 255, 0.08)",
        "--border-accent": "rgba(255, 212, 59, 0.4)",
        "--text-primary":  "#ffffff",
        "--text-secondary":"#d8dee6",
        "--text-muted":    "#a3afbf",
        "--accent-gold":   "#ffd43b",
        "--accent-green":  "#00c896",
        "--accent-red":    "#ff4b4b",
        "--accent-amber":  "#ffbe0b",
        "--accent-cyan":   "#22d3ee",
        "--glow-blue":     "none",
        "--glow-cyan":     "none",
    },
    "Obsidian Voltage": {
        "--bg-primary":    "#0a0a0c",
        "--bg-secondary":  "#141419",
        "--bg-tertiary":   "#1b1c23",
        "--bg-card":       "#141419",
        "--bg-card-hover": "#1f1f26",
        "--border-subtle": "rgba(255, 255, 255, 0.08)",
        "--border-accent": "rgba(255, 212, 59, 0.4)",
        "--text-primary":  "#ffffff",
        "--text-secondary":"#d8dee6",
        "--text-muted":    "#a3afbf",
        "--accent-gold":   "#ffd43b",
        "--accent-green":  "#00c896",
        "--accent-red":    "#ff4b4b",
        "--accent-amber":  "#ffbe0b",
        "--accent-cyan":   "#22d3ee",
        "--glow-blue":     "none",
        "--glow-cyan":     "none",
    },
    "Pikachu Dark": {
        "--bg-primary":    "#0a0a0c",
        "--bg-secondary":  "#141419",
        "--bg-tertiary":   "#1b1c23",
        "--bg-card":       "rgba(25, 27, 36, 0.95)",
        "--bg-card-hover": "rgba(35, 38, 50, 0.95)",
        "--border-subtle": "rgba(255, 255, 255, 0.20)",
        "--border-accent": "rgba(67, 97, 238, 0.5)",
        "--text-primary":  "#ffffff",
        "--text-secondary":"#d8dee6",
        "--text-muted":    "#a3afbf",
        "--accent-blue":   "#5b7aff",
        "--accent-cyan":   "#00e5ff",
        "--accent-green":  "#00f5d4",
        "--accent-red":    "#ff4b4b",
        "--accent-amber":  "#ffbe0b",
        "--glow-blue":     "0 0 20px rgba(91, 122, 255, 0.2)",
        "--glow-cyan":     "0 0 15px rgba(0, 229, 255, 0.15)",
    },
    "Bloomberg": {
        "--bg-primary":    "#000000",
        "--bg-secondary":  "#0d0d0d",
        "--bg-tertiary":   "#1a1a1a",
        "--bg-card":       "rgba(20, 20, 20, 0.95)",
        "--bg-card-hover": "rgba(30, 30, 30, 0.95)",
        "--border-subtle": "rgba(255, 255, 255, 0.15)",
        "--border-accent": "rgba(255, 215, 0, 0.5)",
        "--text-primary":  "#ffffff",
        "--text-secondary":"#c0c0c0",
        "--text-muted":    "#808080",
        "--accent-blue":   "#ffd700",
        "--accent-cyan":   "#ffd700",
        "--accent-green":  "#00ff7f",
        "--accent-red":    "#ff4444",
        "--accent-amber":  "#ffd700",
        "--glow-blue":     "0 0 20px rgba(255, 215, 0, 0.2)",
        "--glow-cyan":     "0 0 15px rgba(255, 215, 0, 0.15)",
    },
    "Onyx": {
        "--bg-primary":    "#1a1a1a",
        "--bg-secondary":  "#222222",
        "--bg-tertiary":   "#2a2a2a",
        "--bg-card":       "rgba(40, 40, 40, 0.95)",
        "--bg-card-hover": "rgba(50, 50, 50, 0.95)",
        "--border-subtle": "rgba(255, 255, 255, 0.10)",
        "--border-accent": "rgba(107, 163, 214, 0.5)",
        "--text-primary":  "#e0e0e0",
        "--text-secondary":"#b0b0b0",
        "--text-muted":    "#808080",
        "--accent-blue":   "#6ba3d6",
        "--accent-cyan":   "#888888",
        "--accent-green":  "#6b8e6b",
        "--accent-red":    "#cc6666",
        "--accent-amber":  "#999966",
        "--glow-blue":     "0 0 20px rgba(107, 163, 214, 0.2)",
        "--glow-cyan":     "0 0 15px rgba(100, 100, 100, 0.15)",
    },
    "Dawn": {
        "--bg-primary":    "#f5f0eb",
        "--bg-secondary":  "#ffffff",
        "--bg-tertiary":   "#e8e3dc",
        "--bg-card":       "rgba(255, 255, 255, 0.95)",
        "--bg-card-hover": "rgba(240, 235, 225, 0.95)",
        "--border-subtle": "rgba(0, 0, 0, 0.15)",
        "--border-accent": "rgba(67, 97, 238, 0.5)",
        "--text-primary":  "#1a1a2e",
        "--text-secondary":"#4a4a6a",
        "--text-muted":    "#888899",
        "--accent-blue":   "#4361ee",
        "--accent-cyan":   "#00b4d8",
        "--accent-green":  "#2ec4b6",
        "--accent-red":    "#e63946",
        "--accent-amber":  "#f4a261",
        "--glow-blue":     "0 0 20px rgba(67, 97, 238, 0.15)",
        "--glow-cyan":     "0 0 15px rgba(0, 180, 216, 0.12)",
    },
}


def get_theme_names() -> List[str]:
    """Return sorted list of theme display names."""
    return list(THEMES.keys())


def build_theme_css(theme_name: str) -> str:
    """Build a <style> block with :root variable overrides for the given theme.

    Args:
        theme_name: Key in THEMES dict (e.g. 'Pikachu Dark').

    Returns:
        Complete <style>...</style> block as a string.

    Raises:
        ValueError: if theme_name is not in THEMES.
    """
    if theme_name not in THEMES:
        valid = ", ".join(THEMES.keys())
        raise ValueError(f"Unknown theme '{theme_name}'. Valid: {valid}")

    vars_block = "\n".join(
        f"    {var}: {val};" for var, val in THEMES[theme_name].items()
    )
    return f"<style>:root {{\n{vars_block}\n}}</style>"


DEFAULT_THEME = "stitch1"
