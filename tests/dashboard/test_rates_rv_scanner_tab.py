import pandas as pd

from src.dash_app.tabs.rates_rv_scanner_tab import (
    build_rates_history_snapshot,
    build_rates_rv_candidates,
)


def test_build_rates_history_snapshot_adds_spreads_and_statistics():
    history = pd.DataFrame(
        {
            "as_of_date": pd.date_range("2026-01-01", periods=4),
            "tenor_rates": [
                {"2Y": 1.00, "5Y": 1.50, "10Y": 2.00, "30Y": 2.50},
                {"2Y": 1.10, "5Y": 1.55, "10Y": 2.05, "30Y": 2.55},
                {"2Y": 1.20, "5Y": 1.60, "10Y": 2.20, "30Y": 2.60},
                {"2Y": 1.25, "5Y": 1.70, "10Y": 2.50, "30Y": 2.80},
            ],
        }
    )

    result = build_rates_history_snapshot(history, lookback=4)

    assert "2Y10Y" in result["Tenor"].tolist()
    assert "5Y30Y" in result["Tenor"].tolist()
    ten_year = result.loc[result["Tenor"] == "10Y"].iloc[0]
    assert ten_year["Live"] == 2.50
    assert round(ten_year["1D Chg (bp)"], 6) == 30.0
    assert ten_year["Z-Score"] > 1.0


def test_build_rates_rv_candidates_classifies_outrights_and_curves():
    snapshot = pd.DataFrame(
        {
            "Tenor": ["10Y", "2Y10Y"],
            "Live": [4.25, -0.35],
            "1D Chg (bp)": [6.0, -4.0],
            "Z-Score": [2.2, -2.1],
        }
    )
    carry_roll = pd.DataFrame(
        {"Tenor": ["10Y"], "3M Carry": [3.5], "3M Roll": [1.5]}
    )

    result = build_rates_rv_candidates(snapshot, carry_roll, currency="USD")

    assert list(result["Candidate"]) == ["USD 10Y RECEIVE", "USD 2Y10Y STEEPENER"]
    assert list(result["Expression"]) == ["Swap", "Curve spread"]
    assert list(result["Priority"]) == ["High", "High"]
    assert "Carry +3.5 bp" in result.loc[0, "Evidence"]


def test_build_rates_rv_candidates_ignores_non_extreme_rows():
    snapshot = pd.DataFrame(
        {"Tenor": ["5Y"], "Live": [3.0], "1D Chg (bp)": [1.0], "Z-Score": [0.4]}
    )

    result = build_rates_rv_candidates(snapshot, pd.DataFrame(), currency="EUR")

    assert result.empty
