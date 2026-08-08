"""Tests for the ForwardScanner imply_leg and turn_types features."""
from __future__ import annotations

import datetime as dt
import sys
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

# The Bloomberg libraries are not available in the test environment.
# Mock them at the module level so that src.core.api_bloomberg can be imported.
for _mod in ("blpapi", "pdblp", "blp", "bql"):
    if _mod not in sys.modules:
        sys.modules[_mod] = MagicMock()

from src.strategies.fwdscanner import ForwardScanner  # noqa: E402


@pytest.fixture
def mock_ois_curves():
    """Factory for mock OIS curves returning predictable zero rates."""
    def _make(base_rate: float = 0.05, quote_rate: float = 0.02):
        class MockCurve:
            def __init__(self, rate):
                self.rate_val = rate

            def zeroRate(self, T, comp, freq):
                return MagicMock(rate=lambda: self.rate_val)

        return MockCurve(base_rate), MockCurve(quote_rate)
    return _make


@pytest.fixture
def minimal_fetch_data():
    """Return a minimal _fetch_data tuple for USDCNH."""
    spot = 7.25
    curr_fwd = pd.DataFrame(
        {"PX_LAST": [120.0], "DS132": [30.0]},
        index=["CNH1M Curncy"],
    )
    hist_pts = pd.DataFrame()
    hist_spot = pd.DataFrame()
    base_dict = {"1M": 5.30, "3M": 5.40}
    quote_dict = {"3M": 1.85}
    hist_quote = pd.DataFrame()
    return spot, curr_fwd, hist_pts, hist_spot, base_dict, quote_dict, hist_quote


def _patch_run(monkeypatch, scanner, fetch_data, create_ois_side_effect):
    """Patch a scanner's data fetching and curve building for unit tests."""
    spot, curr_fwd, hist_pts, hist_spot, base_dict, quote_dict, hist_quote = fetch_data
    scanner.spot = spot
    monkeypatch.setattr(
        scanner,
        "_fetch_data",
        lambda *args, **kwargs: (curr_fwd, hist_pts, hist_spot, base_dict, quote_dict, hist_quote),
    )
    monkeypatch.setattr(
        "src.strategies.fwdscanner.ql_rates.create_ois_curve",
        create_ois_side_effect,
    )


class TestImplyLegParameter:
    def test_default_imply_leg_is_quote(self):
        scanner = ForwardScanner(ccy_pair="USDCNH")
        assert scanner.imply_leg == "quote"

    def test_imply_leg_quote_explicit(self):
        scanner = ForwardScanner(ccy_pair="USDCNH", imply_leg="quote")
        assert scanner.imply_leg == "quote"

    def test_imply_leg_base_explicit(self):
        scanner = ForwardScanner(ccy_pair="EURGBP", imply_leg="base")
        assert scanner.imply_leg == "base"

    @pytest.mark.parametrize("invalid", ["both", "baseccy", "", None])
    def test_imply_leg_invalid_raises(self, invalid):
        with pytest.raises(ValueError, match="imply_leg must be 'quote' or 'base'"):
            ForwardScanner(ccy_pair="USDCNH", imply_leg=invalid)


class TestImplyLegFormula:
    @pytest.fixture(autouse=True)
    def clear_cache(self):
        # ForwardScanner caches run_analysis results by (pair, date, hour).
        # Clear it between tests to avoid stale results.
        from src.strategies import fwdscanner
        fwdscanner._run_analysis_cache.clear()

    def _make_side_effect(self, mock_ois_curves, quote_curve_return_none: bool = False):
        base_curve, quote_curve = mock_ois_curves()

        def side_effect(curve_dict, benchmark=None):
            if benchmark == "SOFR":
                return base_curve, MagicMock()
            if quote_curve_return_none:
                return None, MagicMock()
            return quote_curve, MagicMock()

        return side_effect

    def test_quote_mode_formula(self, monkeypatch, mock_ois_curves, minimal_fetch_data):
        scanner = ForwardScanner(ccy_pair="USDCNH", imply_leg="quote")
        side_effect = self._make_side_effect(mock_ois_curves)
        _patch_run(monkeypatch, scanner, minimal_fetch_data, side_effect)

        df = scanner.run_analysis()
        fwd_prem = (120.0 / 10000.0 / 7.25) * (360.0 / 30.0) * 100.0
        expected = 5.0 + fwd_prem
        col = "CNH Implied Yield (%)"
        assert col in df.columns
        assert df.loc["1M", col] == pytest.approx(expected, rel=1e-6)

    def test_base_mode_formula_with_quote_curve(
        self, monkeypatch, mock_ois_curves, minimal_fetch_data
    ):
        scanner = ForwardScanner(ccy_pair="USDCNH", imply_leg="base")
        side_effect = self._make_side_effect(mock_ois_curves)
        _patch_run(monkeypatch, scanner, minimal_fetch_data, side_effect)

        df = scanner.run_analysis()
        fwd_prem = (120.0 / 10000.0 / 7.25) * (360.0 / 30.0) * 100.0
        expected = 2.0 - fwd_prem
        col = "CNH Implied Yield (base leg) (%)"
        assert col in df.columns
        assert df.loc["1M", col] == pytest.approx(expected, rel=1e-6)

    def test_base_mode_fallback_to_quote_dict(
        self, monkeypatch, mock_ois_curves, minimal_fetch_data
    ):
        """When quote_curve is None but quote_dict has 3M, use that value."""
        scanner = ForwardScanner(ccy_pair="USDCNH", imply_leg="base")
        side_effect = self._make_side_effect(
            mock_ois_curves, quote_curve_return_none=True
        )
        _patch_run(monkeypatch, scanner, minimal_fetch_data, side_effect)

        df = scanner.run_analysis()
        fwd_prem = (120.0 / 10000.0 / 7.25) * (360.0 / 30.0) * 100.0
        expected = 1.85 - fwd_prem
        col = "CNH Implied Yield (base leg) (%)"
        assert col in df.columns
        assert df.loc["1M", col] == pytest.approx(expected, rel=1e-6)

    def test_base_mode_missing_quote_data_raises(
        self, monkeypatch, mock_ois_curves, minimal_fetch_data
    ):
        """When quote_curve and quote_dict are both missing, raise ValueError."""
        scanner = ForwardScanner(ccy_pair="USDCNH", imply_leg="base")
        side_effect = self._make_side_effect(
            mock_ois_curves, quote_curve_return_none=True
        )
        spot, curr_fwd, hist_pts, hist_spot, base_dict, _quote_dict, hist_quote = (
            minimal_fetch_data
        )
        scanner.spot = spot
        monkeypatch.setattr(
            scanner,
            "_fetch_data",
            lambda *args, **kwargs: (curr_fwd, hist_pts, hist_spot, base_dict, None, hist_quote),
        )
        monkeypatch.setattr(
            "src.strategies.fwdscanner.ql_rates.create_ois_curve", side_effect
        )

        with pytest.raises(ValueError, match="requires a quote curve"):
            scanner.run_analysis()


class TestTurnTypes:
    def test_default_turn_types_is_none(self):
        scanner = ForwardScanner(ccy_pair="USDCNH")
        assert scanner.turn_types is None

    def test_turn_types_passed_through(self):
        scanner = ForwardScanner(ccy_pair="USDCNH", turn_types=["IMM", "Month-End"])
        assert scanner.turn_types == ["IMM", "Month-End"]

    def test_build_turn_banner_with_no_upcoming_turn(self):
        scanner = ForwardScanner(ccy_pair="USDCNH", turn_types=["Month-End"])
        with patch("src.strategies.fwdscanner.next_turn", return_value=(None, "")):
            banner = scanner._build_turn_banner()
        assert banner == ""

    def test_build_turn_banner_with_upcoming_turn(self):
        scanner = ForwardScanner(ccy_pair="USDCNH", turn_types=["IMM"])
        with patch(
            "src.strategies.fwdscanner.next_turn",
            return_value=(dt.date(2024, 3, 20), "IMM"),
        ):
            banner = scanner._build_turn_banner()
        assert "IMM" in banner
        assert "2024-03-20" in banner

    def test_build_turn_banner_singular_day(self):
        scanner = ForwardScanner(ccy_pair="USDCNH", turn_types=["IMM"])
        with patch(
            "src.strategies.fwdscanner.next_turn",
            return_value=(dt.date.today() + dt.timedelta(days=1), "IMM"),
        ):
            banner = scanner._build_turn_banner()
        assert "1 day" in banner

    def test_get_turn_flags(self):
        scanner = ForwardScanner(ccy_pair="USDCNH", turn_types=["Month-End"])
        idx = pd.DatetimeIndex(
            [dt.date(2024, 1, 29), dt.date(2024, 1, 30), dt.date(2024, 2, 15)]
        )
        flags = scanner.get_turn_flags(idx)
        assert flags.iloc[0] == "Month-End"
        assert flags.iloc[1] == "Month-End"
        assert flags.iloc[2] == ""
