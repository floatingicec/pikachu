import numpy as np
import pandas as pd
import pytest
from src.analytics.fxvol_correlation import compute_corr_matrix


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
        # Different seeds — near-zero correlation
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

    def test_short_lookback_populates_rolling_columns(self):
        s1 = _make_series(n=60, seed=1)
        s2 = _make_series(n=60, seed=2)

        df_long, _ = compute_corr_matrix({"A": s1, "B": s2}, lookback=60)
        row = df_long.iloc[0]

        assert pd.notna(row["Corr 30d"])
        assert pd.notna(row["Corr 60d"])
        assert pd.notna(row["Corr 90d"])
        assert pd.notna(row["90d Z-score"])


class TestSeriesBuilders:
    def test_rv_series_returns_one_per_pair(self):
        """_rv_series pulls 1M realized vol from cached_fetch_realized_vol."""
        from src.analytics.fxvol_correlation import _rv_series
        from unittest.mock import patch

        fake_df = pd.DataFrame(
            {"EURUSD": [0.06, 0.07], "USDJPY": [0.08, 0.09]},
            index=pd.date_range("2025-01-01", periods=2, freq="B"),
        )

        with patch("src.dash_app.tabs.fxvol_tab.cached_fetch_realized_vol",
                   return_value={1: fake_df}):
            result = _rv_series(["EURUSD", "USDJPY"], 252)

        assert set(result.keys()) == {"EURUSD", "USDJPY"}
        assert isinstance(result["EURUSD"], pd.Series)

    def test_iv_series_filters_by_tenor(self):
        from src.analytics.fxvol_correlation import _iv_series
        from unittest.mock import patch

        fake_df = pd.DataFrame(
            {"EURUSD": [0.06, 0.07]},
            index=pd.date_range("2025-01-01", periods=2, freq="B"),
        )

        with patch("src.dash_app.tabs.fxvol_tab.cached_fetch_implied_vol",
                   return_value={3: fake_df}):
            result = _iv_series(["EURUSD"], tenor=3, lookback=252)

        assert "EURUSD" in result
        assert isinstance(result["EURUSD"], pd.Series)

    def test_spot_series_fetches_pair_prices(self):
        from src.analytics.fxvol_correlation import _spot_series
        from unittest.mock import patch, MagicMock

        fake_spot = pd.DataFrame(
            {"EURUSD": [1.1, 1.2], "USDJPY": [150.0, 151.0]},
            index=pd.date_range("2025-01-01", periods=2, freq="B"),
        )
        mock_analyzer = MagicMock()
        mock_analyzer.fetch_spot.return_value = fake_spot

        with patch("src.risk.vol_analyzer.get_vol_analyzer", return_value=mock_analyzer):
            result = _spot_series(["EURUSD", "USDJPY"], 252)

        assert set(result) == {"EURUSD", "USDJPY"}
        assert result["EURUSD"].iloc[-1] == 1.2

    def test_fwdvol_series_keys_are_pair_tenor(self):
        from src.analytics.fxvol_correlation import _fwdvol_series
        from unittest.mock import patch, MagicMock

        # mocked curve df has one row per (pair, tenor) combo
        fake_cv = pd.DataFrame([
            {"pair": "EURUSD", "tenor": 1, "implied_vol": 0.06},
            {"pair": "EURUSD", "tenor": 3, "implied_vol": 0.07},
            {"pair": "USDJPY", "tenor": 1, "implied_vol": 0.08},
            {"pair": "USDJPY", "tenor": 3, "implied_vol": 0.09},
        ])

        mock_analyzer = MagicMock()
        mock_analyzer.compute_curve_structure.return_value = fake_cv

        with patch("src.risk.vol_analyzer.get_vol_analyzer",
                   return_value=mock_analyzer):
            result = _fwdvol_series(["EURUSD", "USDJPY"], [1, 3], 252)

        assert set(result.keys()) == {"EURUSD_1M", "EURUSD_3M",
                                       "USDJPY_1M", "USDJPY_3M"}

    def test_cross_uni_series_unions_two_lists(self):
        from src.analytics.fxvol_correlation import _cross_uni_series
        from unittest.mock import patch

        fake_df_a = pd.DataFrame(
            {"EURUSD": [0.06, 0.07]},
            index=pd.date_range("2025-01-01", periods=2, freq="B"),
        )
        fake_df_b = pd.DataFrame(
            {"USDCNH": [0.05, 0.06]},
            index=pd.date_range("2025-01-01", periods=2, freq="B"),
        )

        def side_effect(pairs, *args, **kwargs):
            return {1: fake_df_a if "EURUSD" in pairs else fake_df_b}

        with patch("src.dash_app.tabs.fxvol_tab.cached_fetch_realized_vol",
                   side_effect=side_effect):
            result = _cross_uni_series(["EURUSD"], ["USDCNH"], 252)

        assert set(result.keys()) == {"EURUSD", "USDCNH"}


class TestComputeImpliedCorrelation:
    def test_triangulates_cross_pair_and_returns_implied_matrix(self):
        from src.analytics.fxvol_correlation import compute_implied_correlation
        from unittest.mock import patch

        dates = pd.date_range("2025-01-01", periods=260, freq="B")
        iv = pd.DataFrame(
            {
                "EURUSD": np.full(len(dates), 10.0),
                "USDJPY": np.full(len(dates), 8.0),
                "EURJPY": np.full(len(dates), 12.0),
            },
            index=dates,
        )
        rv = pd.DataFrame(
            {
                "EURUSD": np.linspace(100, 120, len(dates)),
                "USDJPY": np.linspace(80, 95, len(dates)),
                "EURJPY": np.linspace(100, 125, len(dates)),
            },
            index=dates,
        )

        with patch("src.dash_app.tabs.fxvol_tab.cached_fetch_implied_vol", return_value={3: iv}), \
             patch("src.dash_app.tabs.fxvol_tab.cached_fetch_realized_vol", return_value={1: rv}):
            df_long, df_implied, df_spread, hist_series = compute_implied_correlation(
                ["EURUSD", "USDJPY"],
                base_ccy="USD",
                tenor=3,
                lookback=252,
                all_pairs=["EURUSD", "USDJPY", "EURJPY"],
            )

        assert df_implied.loc["EURUSD", "USDJPY"] == pytest.approx(0.125)
        assert df_long.loc[0, "Cross Pair"] == "EURJPY"
        assert "Spread (Im-Re)" in df_long.columns
        assert df_spread.loc["EURUSD", "USDJPY"] == pytest.approx(
            df_implied.loc["EURUSD", "USDJPY"] - hist_series.loc["EURUSD", "USDJPY"]
        )
