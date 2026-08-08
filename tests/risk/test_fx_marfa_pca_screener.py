import numpy as np
import pandas as pd
from types import SimpleNamespace


def test_fx_marfa_screener_ranks_latest_residual_zscores():
    from src.risk.fx_marfa_pca_screener import compute_fx_marfa_screener

    dates = pd.date_range("2024-01-01", periods=320, freq="B")
    base = np.cumsum(np.sin(np.linspace(0, 8, len(dates))) * 0.001 + 0.0002)
    prices = pd.DataFrame({
        "EURUSD Curncy": 1.08 * np.exp(base),
        "USDJPY Curncy": 145.0 * np.exp(-base * 0.5),
        "GBPUSD Curncy": 1.25 * np.exp(base * 0.8),
        "AUDUSD Curncy": 0.66 * np.exp(base * 1.1),
        "USDCAD Curncy": 1.35 * np.exp(-base * 0.7),
    }, index=dates)
    prices.iloc[-1, 0] *= 1.03

    result = compute_fx_marfa_screener(prices, n_components=2, lookback=252)

    ranking = result["ranking"]
    assert not ranking.empty
    assert {"ticker", "residual_zscore", "abs_zscore", "signal"}.issubset(ranking.columns)
    assert ranking["abs_zscore"].is_monotonic_decreasing
    shocked = ranking[ranking["ticker"] == "EURUSD Curncy"].iloc[0]
    assert shocked["abs_zscore"] > 1.0
    assert 0.0 <= result["summary"]["pc_explained_variance"] <= 1.0


def test_fx_marfa_screener_handles_empty_input():
    from src.risk.fx_marfa_pca_screener import compute_fx_marfa_screener

    result = compute_fx_marfa_screener(pd.DataFrame())

    assert result["ranking"].empty
    assert result["history"].empty
    assert result["summary"]["available"] is False


def test_fetch_fx_price_history_accepts_canonical_wide_dao_response(monkeypatch):
    from src.risk import fx_marfa_pca_screener as marfa

    dates = pd.date_range("2025-01-01", periods=3, freq="B")
    wide = pd.DataFrame(
        {
            "EURUSD Curncy": [1.08, 1.09, 1.10],
            "USDJPY Curncy": [145.0, 146.0, 147.0],
        },
        index=dates,
    )
    result = SimpleNamespace(require_usable=lambda: wide)
    monkeypatch.setattr(
        marfa.dao,
        "market",
        SimpleNamespace(history=lambda **_: result),
    )

    prices = marfa.fetch_fx_price_history(
        days=7,
        tickers=["EURUSD Curncy", "USDJPY Curncy"],
    )

    assert prices.equals(wide)


def test_fetch_fx_price_history_falls_back_to_liquid_g10_when_broad_batch_is_unavailable(monkeypatch):
    from src.data.access.types import DataUnavailableError
    from src.risk import fx_marfa_pca_screener as marfa

    dates = pd.date_range("2025-01-01", periods=3, freq="B")
    fallback = marfa.FX_MARFA_FALLBACK_TICKERS[:3]
    wide = pd.DataFrame({ticker: [1.0, 1.01, 1.02] for ticker in fallback}, index=dates)
    calls = []

    class _Result:
        def __init__(self, symbols):
            self.symbols = symbols

        def require_usable(self):
            if len(self.symbols) > len(fallback):
                raise DataUnavailableError()
            return wide

    monkeypatch.setattr(
        marfa.dao,
        "market",
        SimpleNamespace(history=lambda **kwargs: (calls.append(kwargs["symbols"]) or _Result(kwargs["symbols"]))),
    )

    prices = marfa.fetch_fx_price_history(days=7, tickers=fallback + ["USDTRY Curncy"])

    assert prices.equals(wide)
    assert calls == [tuple(fallback + ["USDTRY Curncy"]), tuple(fallback)]
