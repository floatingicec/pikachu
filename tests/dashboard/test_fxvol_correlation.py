import numpy as np
import pandas as pd
import pytest
from src.dashboard.fxvol_correlation import compute_corr_matrix


def _make_series(n: int = 252, seed: int = 42, name: str = "X") -> pd.Series:
    """Build a price-like series with daily noise."""
    rng = np.random.default_rng(seed)
    dates = pd.date_range("2025-01-01", periods=n, freq="B")
    prices = 100 + np.cumsum(rng.normal(0, 0.5, n))
    s = pd.Series(prices, index=dates, name=name)
    return s


class TestComputeCorrMatrix:
    def test_perfect_positive_correlation(self):
        s = _make_series()
        df_long, df_pivot = compute_corr_matrix({"A": s, "B": s})
        # Same series, perfectly correlated
        assert df_pivot.loc["A", "B"] == pytest.approx(1.0, abs=1e-9)

    def test_perfect_negative_correlation(self):
        s = _make_series()
        rets = s.pct_change().dropna()
        neg_s = pd.Series([100] + ((1 - rets).cumprod() * 100).tolist(), index=s.index)
        df_long, df_pivot = compute_corr_matrix({"A": s, "B": neg_s})
        assert df_pivot.loc["A", "B"] == pytest.approx(-1.0, abs=1e-9)

    def test_uncorrelated_series(self):
        s1 = _make_series(seed=1)
        s2 = _make_series(seed=2)
        df_long, df_pivot = compute_corr_matrix({"A": s1, "B": s2})
        # Different seeds → near-zero correlation
        assert abs(df_pivot.loc["A", "B"]) < 0.2

    def test_raises_on_fewer_than_two_series(self):
        with pytest.raises(ValueError, match="at least 2 series"):
            compute_corr_matrix({"A": _make_series()})

    def test_returns_correct_long_format_columns(self):
        s1 = _make_series(seed=1)
        s2 = _make_series(seed=2)
        df_long, _ = compute_corr_matrix({"A": s1, "B": s2})
        required = {"Pair 1", "Pair 2", "Hist Corr", "Corr 30d",
                    "Corr 60d", "Corr 90d", "90d Z-score"}
        assert required.issubset(set(df_long.columns))