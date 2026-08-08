import math
import json
from unittest.mock import patch

from dash import dcc, dash_table
from plotly.utils import PlotlyJSONEncoder

from src.dash_app.tabs.fxvol_tab import compute_visual_structuring, render_tab_content
from src.dashboard.engines.fxvol_engine import FxVolEngine


def _walk(component):
    if isinstance(component, (list, tuple)):
        for child in component:
            yield from _walk(child)
        return
    if component is None:
        return
    yield component
    children = getattr(component, "children", None)
    if children is not None:
        yield from _walk(children)


def test_visual_structuring_call_spread_matches_sell_side_metrics():
    pack = FxVolEngine.build_visual_structuring_pack(
        underlying="QQQ.OQ",
        strategy="Call Spread",
        spot=695.33,
        forward=702.06,
        lower_strike=695.33,
        upper_strike=764.86,
        premium=28.97,
        tenor_days=92,
        implied_vol=0.24,
        payout=1.0,
    )

    metrics = pack["metrics"]

    assert metrics["Break-even"] == 724.3
    assert metrics["Max Payout"] == 69.53
    assert metrics["Max Payout Multiple"] == 2.4
    assert set(["date", "p10", "p20", "p30", "p40", "p50", "p60", "p70", "p80", "p90"]).issubset(
        pack["fan"].columns
    )
    assert {"Terminal", "Gross Payoff", "Net Payoff", "Payoff Multiple"}.issubset(pack["payoff"].columns)


def test_visual_structuring_dnt_pays_only_inside_barriers():
    pack = FxVolEngine.build_visual_structuring_pack(
        underlying="USDCNH",
        strategy="DNT",
        spot=7.2,
        forward=7.21,
        lower_strike=7.0,
        upper_strike=7.4,
        premium=0.08,
        tenor_days=90,
        implied_vol=0.07,
        payout=0.5,
    )

    payoff = pack["payoff"]
    inside = payoff.iloc[(payoff["Terminal"] - 7.2).abs().argsort().iloc[0]]
    below = payoff.iloc[0]
    above = payoff.iloc[-1]

    assert math.isclose(inside["Gross Payoff"], 0.5, rel_tol=1e-9)
    assert below["Gross Payoff"] == 0.0
    assert above["Gross Payoff"] == 0.0


def test_visual_structuring_model_premium_adds_greeks():
    pack = FxVolEngine.build_visual_structuring_pack(
        underlying="QQQ.OQ",
        strategy="Call Spread",
        spot=695.33,
        forward=702.06,
        lower_strike=695.33,
        upper_strike=764.86,
        premium=28.97,
        tenor_days=92,
        implied_vol=0.24,
        payout=1.0,
        premium_source="Model",
        r_dom=0.05,
        r_for=0.0,
    )

    metrics = pack["metrics"]

    assert metrics["Premium Source"] == "Model"
    assert 0.0 < metrics["Cost"] < metrics["Max Payout"]
    assert metrics["Delta"] > 0.0
    assert metrics["Vega"] > 0.0
    assert metrics["Gamma"] >= 0.0


def test_visual_structuring_trade_screener_builds_ranked_rows():
    screener = FxVolEngine.build_visual_trade_screener(
        underlying="QQQ.OQ",
        spot=695.33,
        forward=702.06,
        lower_strike=695.33,
        upper_strike=764.86,
        tenor_days=92,
        implied_vol=0.24,
        r_dom=0.05,
        r_for=0.0,
    )

    assert {"Strategy", "Premium", "Break-even", "Max Payout", "Max Payout Multiple", "Delta", "Vega"}.issubset(
        screener.columns
    )
    assert len(screener) >= 6
    assert screener["Strategy"].iloc[0] in {"Call Spread", "Put Spread", "Digital Call", "Digital Put", "Knockout Call", "Knockout Put", "DNT"}
    assert not screener["Premium"].isna().any()


def test_visual_structuring_tab_renders_controls():
    rendered = render_tab_content("tab-visual-structuring", ["EURUSD Curncy"], 370)
    ids = {getattr(component, "id", None) for component in _walk(rendered)}

    assert "fxv-vs-strategy" in ids
    assert "fxv-vs-btn" in ids
    assert "fxv-vs-results" in ids


def test_visual_structuring_tab_does_not_require_vol_analyzer():
    with patch("src.dash_app.tabs.fxvol_tab.get_initial_data", return_value=([], [], False, "offline")):
        rendered = render_tab_content("tab-visual-structuring", [], 370)

    ids = {getattr(component, "id", None) for component in _walk(rendered)}

    assert "fxv-vs-results" in ids


def test_visual_structuring_callback_returns_chart_and_tables():
    rendered = compute_visual_structuring(
        1,
        "QQQ.OQ",
        "Call Spread",
        695.33,
        702.06,
        695.33,
        764.86,
        28.97,
        92,
        24.0,
        1.0,
        "Manual",
        5.0,
        0.0,
    )

    graphs = [component for component in _walk(rendered) if isinstance(component, dcc.Graph)]
    tables = [component for component in _walk(rendered) if isinstance(component, dash_table.DataTable)]

    assert len(graphs) >= 2
    assert len(tables) >= 3
    json.dumps(graphs[0].figure, cls=PlotlyJSONEncoder)
    assert tables[0].data[0]["Metric"] == "Spot"
    assert any(row["Metric"] == "Max Payout Multiple" and row["Value"] == "2.40x" for row in tables[0].data)
    assert any(any(col["id"] == "Strategy" for col in table.columns) for table in tables)
