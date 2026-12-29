"""Regression tests for Taylor Rule stance/gap visual scoring consistency and macro input calibration."""

from __future__ import annotations

import json

import pandas as pd
import plotly.utils
import pytest

from src.data.ingestion.taylor_inputs_sync import (
    TAYLOR_LIVE_TICKER_MAP,
    _build_sync_rows,
)
from src.dash_app.tabs import rates_tab
from src.risk.taylor_rule_engine import TaylorRuleEngine


@pytest.fixture(autouse=True)
def mock_sql_engines():
    """Allow genuine read-only MariaDB queries in live Taylor UI tests."""
    yield


def test_taylor_summary_uses_numeric_gap_and_consistent_five_tier_stance_renderers() -> None:
    comp = rates_tab.update_taylor_output(0, "classic", "ALL", "US")
    payload = json.dumps(comp, cls=plotly.utils.PlotlyJSONEncoder, allow_nan=False)

    # Dedicated Taylor stance & gap renderers must be wired (never inverted StitchPnlCell/StitchStatusPill)
    assert "StitchTaylorStancePill" in payload
    assert "StitchTaylorGapCell" in payload
    assert "taylor-gap-ec-chart" in payload
    assert "Stance-Colored" in payload

    # Deep dive for Near Neutral CN must use text-success (green)
    cn_dive = rates_tab._build_taylor_deep_dive("CN", "classic")
    cn_payload = json.dumps(cn_dive, cls=plotly.utils.PlotlyJSONEncoder, allow_nan=False)
    assert "text-success" in cn_payload

    # Deep dive for US (Bloomberg TAYL exact alignment: r*=1.25%, PCE=3.80%, Okun y=+0.40% -> 6.15%)
    us_row = TaylorRuleEngine().compute_taylor_rate("US", variant="classic")
    assert us_row["neutral_rate"] == pytest.approx(1.25, abs=1e-4)
    assert us_row["output_gap"] == pytest.approx(0.40, abs=0.05)
    assert us_row["taylor_rate"] == pytest.approx(6.15, abs=0.05)
    us_dive = rates_tab._build_taylor_deep_dive("US", "classic")
    us_payload = json.dumps(us_dive, cls=plotly.utils.PlotlyJSONEncoder, allow_nan=False)
    assert "Okun Output Gap" in us_payload
    us_abs_gap = abs(float(us_row["gap"]))
    expected_us_cls = "text-danger" if us_abs_gap >= 2.0 else ("text-warning" if us_abs_gap >= 0.75 else "text-success")
    assert expected_us_cls in us_payload

    # Deep dive for Significantly Loose economy (IT) must use text-danger (red), NOT text-success (green)
    it_dive = rates_tab._build_taylor_deep_dive("IT", "classic")
    it_payload = json.dumps(it_dive, cls=plotly.utils.PlotlyJSONEncoder, allow_nan=False)
    assert "text-danger" in it_payload


def test_taylor_sync_prefers_core_cpi_jp_yoy_gdp_and_dampened_output_gap() -> None:
    assert TAYLOR_LIVE_TICKER_MAP["EZ"]["cpi"][0] == "CPEXEMUY Index"
    assert TAYLOR_LIVE_TICKER_MAP["TH"]["cpi"][0] == "THCOPIY Index"
    assert TAYLOR_LIVE_TICKER_MAP["ID"]["cpi"][0] == "IDIFCRIY Index"
    assert TAYLOR_LIVE_TICKER_MAP["JP"]["gdp"][0] == "EHGDJPY Index"
    for dm_code in ("US", "EZ", "DE", "FR", "IT", "GB", "CA", "JP", "AU", "NZ"):
        assert TAYLOR_LIVE_TICKER_MAP[dm_code].get("unemp"), f"Missing unemp ticker for {dm_code}"

    idx = pd.to_datetime(["2026-03-31", "2026-06-30", "2026-09-30", "2026-11-30"])
    wide = pd.DataFrame(
        {
            "EUORDEPO Index": [2.5, 2.5, 2.5, 2.75],
            "CPEXEMUY Index": [2.5, 2.5, 2.4, 2.40],
            "ECCPEMUY Index": [3.5, 3.6, 3.8, 3.70],
            "EUGNEMUY Index": [0.8, 1.0, 1.2, 1.4],
            "UMRTEMU Index": [6.5, 6.5, 6.6, 6.6],
            "SIBCSORA Index": [1.8, 1.7, 1.7, 1.67],
            "SMASCORE Index": [1.8, 1.7, 1.6, 1.50],
            "SIFCTOTY Index": [6.0, 6.2, 6.4, 6.2],
        },
        index=idx,
    )
    rows = {r["country_code"]: r for r in _build_sync_rows(wide, {})}
    # EZ picks Core CPI 2.40% and Okun output gap 1.5 * (6.50 - 6.60) = -0.15%
    assert rows["EZ"]["inflation"] == pytest.approx(2.40, abs=1e-4)
    assert rows["EZ"]["output_gap"] == pytest.approx(-0.15, abs=1e-4)

    # SG (EM/Asia fallback) output gap is 0.5 * (6.2 - 2.5) = +1.85% (not slammed into +3.0% ceiling)
    assert rows["SG"]["output_gap"] == pytest.approx(1.85, abs=0.05)
