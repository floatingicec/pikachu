"""Tests that home_tab's update_snapshot queries market data and returns up-to-date cross-asset metrics."""
from src.dash_app.tabs.home_tab import update_snapshot


def test_update_snapshot_live_data():
    """Verify that update_snapshot returns calculated data with full cross-asset coverage."""
    data = update_snapshot(0)
    assert isinstance(data, list)
    assert len(data) >= 8, f"Expected at least 8 cross-asset benchmarks, got {len(data)}"

    benchmarks = {row["Benchmark"]: row for row in data}
    assert "S&P 500 (SPX)" in benchmarks, "S&P 500 (SPX) benchmark missing from snapshot"
    assert "US 10Y Yield" in benchmarks, "US 10Y Yield benchmark missing from snapshot"

    spx = benchmarks["S&P 500 (SPX)"]
    assert spx["Spot"] is not None and spx["Spot"] > 0, f"Expected positive SPX spot, got {spx['Spot']}"

    us10y = benchmarks["US 10Y Yield"]
    assert us10y["Spot"] is not None and us10y["Spot"] > 0, f"Expected positive US 10Y spot, got {us10y['Spot']}"

    required_keys = {"Asset Class", "Benchmark", "Spot", "1D Chg (%)", "1M Chg (%)", "YTD Chg (%)", "Implied Vol", "Signal"}
    for row in data:
        assert required_keys.issubset(row.keys()), f"Missing keys in row: {row}"
        assert row["Signal"] in ("OVERWEIGHT", "UNDERWEIGHT", "NEUTRAL"), f"Unexpected signal: {row['Signal']}"
