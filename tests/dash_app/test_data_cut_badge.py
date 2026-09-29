from datetime import date
import dash_mantine_components as dmc
from src.dash_app.components.data_cut_badge import render_data_cut_badge
from src.dash_app.components.quality_alerts import collect_text


def test_data_cut_badge_default():
    badge = render_data_cut_badge()
    assert isinstance(badge, dmc.Group)
    txt = collect_text(badge)
    assert "As of:" in txt
    assert "2026" in txt


def test_data_cut_badge_custom_date():
    badge = render_data_cut_badge(as_of=date(2026, 9, 30), cut="4pm London", source="Bloomberg BFIX")
    txt = collect_text(badge)
    assert "2026-09-30" in txt
    assert "4pm London" in txt
    assert "Bloomberg BFIX" in txt
