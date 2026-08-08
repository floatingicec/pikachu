import numpy as np
import pandas as pd

from src.data.access.types import DataResult, DataStatus


def test_gold_bubble_monitor_returns_bounded_confidence_and_regimes():
    from src.risk.gold_lppls_monitor import compute_gold_bubble_monitor

    dates = pd.date_range("2024-01-01", periods=320, freq="B")
    trend = np.linspace(0.0, 1.0, len(dates))
    prices = pd.DataFrame({
        "date": dates,
        "price": 1900.0 * np.exp(0.0008 * np.arange(len(dates)) + 0.18 * trend ** 2),
    })

    result = compute_gold_bubble_monitor(prices, window=126)

    assert not result.empty
    assert {"date", "price", "confidence", "regime", "drawdown_from_peak"}.issubset(result.columns)
    assert result["confidence"].between(0.0, 1.0).all()
    assert result["confidence"].iloc[-1] > 0.1
    flat_prices = pd.DataFrame({"date": dates, "price": 1900.0 + np.arange(len(dates)) * 0.01})
    flat_result = compute_gold_bubble_monitor(flat_prices, window=126)
    assert result["confidence"].iloc[-1] > flat_result["confidence"].iloc[-1]
    assert result["regime"].iloc[-1] in {
        "Early-Stage Bubble",
        "Late-Stage Bubble",
    }


def test_gold_bubble_monitor_handles_insufficient_history():
    from src.risk.gold_lppls_monitor import compute_gold_bubble_monitor

    result = compute_gold_bubble_monitor(pd.DataFrame({"price": [1900.0, 1901.0]}), window=126)

    assert result.empty


def test_gold_history_accepts_wide_canonical_dao_frame(monkeypatch):
    from src.risk import gold_lppls_monitor

    class _Market:
        def history(self, **kwargs):
            assert kwargs["symbols"] == ("XAU BGN Curncy",)
            return DataResult(
                data=pd.DataFrame(
                    {"XAU BGN Curncy": [2000.0, 2005.0]},
                    index=pd.DatetimeIndex(["2026-07-30", "2026-07-31"]),
                ),
                status=DataStatus.VALID,
            )

    class _DAO:
        market = _Market()

    monkeypatch.setattr(gold_lppls_monitor, "dao", _DAO())

    result = gold_lppls_monitor.fetch_gold_price_history(days=10)

    assert result["price"].tolist() == [2000.0, 2005.0]
