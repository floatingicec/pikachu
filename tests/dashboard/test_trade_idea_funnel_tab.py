import sys
from unittest.mock import MagicMock
import pandas as pd

sys.modules["blpapi"] = MagicMock()
sys.modules["pdblp"] = MagicMock()

from src.dash_app.tabs.trade_idea_funnel_tab import (
    CANDIDATE_COLUMNS,
    build_fx_carry_candidates,
    build_rates_rv_idea_candidates,
    candidate_to_scenario_prefill,
    _load_candidates,
)
from unittest.mock import patch


def test_build_fx_carry_candidates_normalizes_trade_scanner_rows():
    carry = pd.DataFrame(
        {
            "pair": ["USDJPY", "EURUSD"],
            "carry_bps": [125.0, -40.0],
            "carry_zscore": [2.1, -0.4],
            "fwd_zscore": [0.3, -0.8],
            "basis_zscore": [0.1, 0.2],
        }
    )

    result = build_fx_carry_candidates(carry)

    assert list(result["Candidate"]) == ["USDJPY LONG", "EURUSD SHORT"]
    assert list(result["Source"]) == ["FX Carry", "FX Carry"]
    assert list(result["Expression"]) == ["Forward", "Forward"]
    assert result.loc[0, "Priority"] == "High"
    assert result.loc[1, "Priority"] == "Watch"


def test_build_fx_carry_candidates_returns_empty_schema_for_no_data():
    result = build_fx_carry_candidates(pd.DataFrame())

    assert result.empty
    assert list(result.columns) == [
        "Candidate",
        "Asset Class",
        "Source",
        "Expression",
        "Priority",
        "Evidence",
    ]


def test_candidate_to_scenario_prefill_maps_rates_actions_to_direction():
    receive = candidate_to_scenario_prefill(
        {"Candidate": "USD 10Y RECEIVE", "Evidence": "Rates are cheap"}
    )
    flattener = candidate_to_scenario_prefill(
        {"Candidate": "EUR 2Y10Y FLATTENER", "Evidence": "Curve is steep"}
    )

    assert receive["idea_ticker"] == "USD 10Y"
    assert receive["idea_direction"] == "LONG"
    assert flattener["idea_ticker"] == "EUR 2Y10Y"
    assert flattener["idea_direction"] == "SHORT"


_SAMPLE_IDEAS = pd.DataFrame([
    {"Currency": "USD", "Tenor": "10Y", "Strategy": "Outright",
     "Direction": "RECEIVE", "Conviction": 4,
     "Rationale": "USD 10Y at 4.2% (z=+2.1). Carry +3.2 bps confirms."},
    {"Currency": "USD", "Tenor": "2Y10Y", "Strategy": "Curve Trade",
     "Direction": "FLATTENER", "Conviction": 3,
     "Rationale": "USD 2Y10Y spread z=+1.8."},
])


def test_build_rates_rv_idea_candidates_has_required_columns() -> None:
    result = build_rates_rv_idea_candidates(_SAMPLE_IDEAS)
    assert set(CANDIDATE_COLUMNS).issubset(result.columns)


def test_build_rates_rv_idea_candidates_maps_conviction_to_priority() -> None:
    result = build_rates_rv_idea_candidates(_SAMPLE_IDEAS)
    row_recv = result[result["Candidate"].str.contains("10Y RECEIVE")].iloc[0]
    assert row_recv["Priority"] == "High"
    row_flat = result[result["Candidate"].str.contains("FLATTENER")].iloc[0]
    assert row_flat["Priority"] == "Watch"


def test_build_rates_rv_idea_candidates_empty_input() -> None:
    result = build_rates_rv_idea_candidates(pd.DataFrame())
    assert result.empty
    assert set(CANDIDATE_COLUMNS).issubset(result.columns)


def test_build_rates_rv_idea_candidates_source_label() -> None:
    result = build_rates_rv_idea_candidates(_SAMPLE_IDEAS)
    assert (result["Source"] == "Rates RV Engine").all()


def test_build_rates_rv_idea_candidates_missing_columns() -> None:
    result = build_rates_rv_idea_candidates(pd.DataFrame({"Currency": ["USD"], "Tenor": ["10Y"]}))
    assert result.empty
    assert list(result.columns) == CANDIDATE_COLUMNS


@patch("src.dash_app.tabs.trade_scanner_tab.load_latest_carry")
@patch("src.risk.rates_rv_engine.RatesRVEngine")
@patch("src.dash_app.tabs.trade_idea_funnel_tab.st")
def test_load_candidates_graceful_degradation(mock_st, mock_engine_cls, mock_load_carry):
    mock_load_carry.return_value = pd.DataFrame()
    mock_st.session_state.get.return_value = None
    mock_engine_cls.side_effect = ImportError("No QuantLib")
    
    candidates = _load_candidates()
    assert candidates.empty
    assert list(candidates.columns) == CANDIDATE_COLUMNS
