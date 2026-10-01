from pathlib import Path
import pandas as pd
from src.dash_app.utils import apply_plotly_theme, sanitize_display_df, sanitize_metric_value, get_engine
from src.dash_app.utils.theme_manager import THEMES, get_theme_names, build_theme_css
from src.dash_app.components.regime_badge import render_regime_badge
from src.dash_app.components.curve_hub_renderers import build_snapshot_chart, normalized_snapshot_meta

def test_utils_functions():
    df = pd.DataFrame([{"a": 1.23456, "b": None}])
    clean = sanitize_display_df(df, decimal_places=2)
    assert not clean.empty
    assert callable(apply_plotly_theme)
    assert callable(get_engine)
    assert sanitize_metric_value(12.345, is_bps=True) == "+12.35 bp"
    assert callable(render_regime_badge)
    assert callable(build_snapshot_chart)

def test_theme_manager():
    assert "Pikachu Dark" in THEMES
    assert len(get_theme_names()) >= 4
    css = build_theme_css("Pikachu Dark")
    assert "<style>" in css

def test_zero_streamlit_in_dash_utils_and_components():
    for folder in ["utils", "components"]:
        target_dir = Path(__file__).resolve().parents[2] / "src" / "dash_app" / folder
        for py_file in target_dir.rglob("*.py"):
            content = py_file.read_text(encoding="utf-8", errors="ignore")
            for line_no, line in enumerate(content.splitlines(), start=1):
                assert "import streamlit" not in line and "from streamlit" not in line, (
                    f"{py_file.name}:{line_no} contains streamlit: {line.strip()}"
                )
