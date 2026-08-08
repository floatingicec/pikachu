import numpy as np
import pandas as pd

from src.data.access.types import DataResult, DataStatus


def test_commodity_dislocation_monitor_computes_ratio_zscores():
    from src.risk.commodity_dislocation_monitor import compute_commodity_dislocations

    dates = pd.date_range("2024-01-01", periods=320, freq="B")
    t = np.arange(len(dates))
    prices = pd.DataFrame({
        "XAU Curncy": 2000.0 + t * 1.2,
        "XAG Curncy": 24.0 + t * 0.01,
        "HG1 Comdty": 3.8 + np.sin(t / 20.0) * 0.2,
        "CL1 Comdty": 72.0 + np.sin(t / 17.0) * 4.0,
        "CO1 Comdty": 76.0 + np.sin(t / 17.0) * 4.0,
    }, index=dates)
    prices.iloc[-1, prices.columns.get_loc("XAG Curncy")] *= 0.9

    result = compute_commodity_dislocations(prices, lookback=252)

    assert not result.empty
    assert {"metric", "value", "z_score", "signal", "available_inputs"}.issubset(result.columns)
    assert result["z_score"].notna().all()
    assert set(result["signal"]).issubset({"Rich", "Cheap", "Neutral"})
    gold_silver = result[result["metric"] == "Gold/Silver Ratio"].iloc[0]
    assert gold_silver["z_score"] > 0
    assert gold_silver["signal"] in {"Rich", "Neutral"}


def test_commodity_dislocation_monitor_handles_missing_inputs():
    from src.risk.commodity_dislocation_monitor import compute_commodity_dislocations

    result = compute_commodity_dislocations(pd.DataFrame({"XAU Curncy": [2000.0, 2001.0]}))

    assert result.empty


def test_commodity_history_accepts_wide_canonical_dao_frame(monkeypatch):
    from src.risk import commodity_dislocation_monitor

    class _Market:
        def history(self, **kwargs):
            return DataResult(
                data=pd.DataFrame(
                    {
                        "XAU Curncy": [2000.0, 2005.0],
                        "XAG Curncy": [24.0, 24.1],
                    },
                    index=pd.DatetimeIndex(["2026-07-30", "2026-07-31"]),
                ),
                status=DataStatus.VALID,
            )

    class _DAO:
        market = _Market()

    monkeypatch.setattr(commodity_dislocation_monitor, "dao", _DAO())

    result = commodity_dislocation_monitor.fetch_commodity_price_history(
        days=10, tickers=["XAU Curncy", "XAG Curncy"]
    )

    assert result.columns.tolist() == ["XAU Curncy", "XAG Curncy"]
    assert result.iloc[-1, 0] == 2005.0
