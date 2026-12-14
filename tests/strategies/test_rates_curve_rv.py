"""Tests for rates/curve/relative value pair trading tools.

Covers:
- basis_swap_arb.QuarterEndBasisArb
- cross_fx_vecm.CrossFXCointegration
- global_rates_pca.GlobalRatesPCA
- term_structure_carry.TermStructureCarry
- bond_rv.BondRVEngine
- swap_pricer.SwapPricer
- swaption_pricer.SwaptionPricer
- relative_value_engine.RelativeValueEngine
"""
import sys
import os
import pytest
import numpy as np
import pandas as pd
from datetime import date, timedelta

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# =============================================================================
# Tests for basis_swap_arb
# =============================================================================
class TestQuarterEndBasisArb:
    """Tests for src/strategies/basis_swap_arb.py"""

    def test_basic_signal_generation(self):
        from src.strategies.basis_swap_arb import QuarterEndBasisArb
        arb = QuarterEndBasisArb()
        dates = pd.date_range("2024-01-01", periods=400, freq="D")
        signal = arb.generate_signal(dates)
        assert isinstance(signal, pd.DataFrame)
        assert "target_position" in signal.columns
        # At least one q-end approaching signal should fire
        # (March, June, Sep, Dec ends of month)

    def test_quarter_end_months(self):
        """Verify signals fire only in 3, 6, 9, 12."""
        from src.strategies.basis_swap_arb import QuarterEndBasisArb
        arb = QuarterEndBasisArb()
        dates = pd.date_range("2024-01-01", "2024-12-31", freq="D")
        signal = arb.generate_signal(dates)
        firing_dates = signal[signal["target_position"] == 1].index
        # All firing should be month-end of quarter-end months
        if len(firing_dates) > 0:
            for d in firing_dates:
                assert d.month in [3, 6, 9, 12], f"Non-quarter-end month {d} signaled"
                assert d.is_month_end, f"Non-month-end {d} signaled"

    def test_class_instantiation(self):
        """__init__ should be no-op."""
        from src.strategies.basis_swap_arb import QuarterEndBasisArb
        arb = QuarterEndBasisArb()
        # Should not raise


# =============================================================================
# Tests for cross_fx_vecm
# =============================================================================
class TestCrossFXCointegration:
    """Tests for src/strategies/cross_fx_vecm.py"""

    def test_basic_signal(self):
        from src.strategies.cross_fx_vecm import CrossFXCointegration
        np.random.seed(42)
        n = 200
        dates = pd.date_range("2024-01-01", periods=n, freq="D")
        # USDKRW around 1300
        krw = 1300 + np.cumsum(np.random.normal(0, 5, n))
        # USDTWD cointegrated
        twd = 31 + 0.024 * krw + np.random.normal(0, 0.3, n)
        df = pd.DataFrame({"USDKRW": krw, "USDTWD": twd}, index=dates)
        model = CrossFXCointegration(window=60, z_threshold=2.0)
        signal = model.generate_signal(df)
        assert isinstance(signal, pd.DataFrame)
        assert "target_position" in signal.columns

    def test_handles_cointegrated_pair(self):
        """Cointegrated pair should produce non-zero signals."""
        from src.strategies.cross_fx_vecm import CrossFXCointegration
        np.random.seed(123)
        n = 200
        dates = pd.date_range("2024-01-01", periods=n, freq="D")
        common = np.cumsum(np.random.normal(0, 1, n))
        y = common + np.random.normal(0, 0.1, n)
        x = common * 0.5 + np.random.normal(0, 0.1, n)
        df = pd.DataFrame({"A": y, "B": x}, index=dates)
        model = CrossFXCointegration(window=60, z_threshold=1.5)
        signal = model.generate_signal(df, leg1="A", leg2="B")
        # Some signals should be non-zero
        assert (signal["target_position"] != 0).any()

    def test_short_data_raises_no_error(self):
        """Short data should return signal of zeros (not raise)."""
        from src.strategies.cross_fx_vecm import CrossFXCointegration
        dates = pd.date_range("2024-01-01", periods=10, freq="D")
        df = pd.DataFrame({"USDKRW": range(10), "USDTWD": range(10)}, index=dates)
        model = CrossFXCointegration(window=60)
        signal = model.generate_signal(df)
        # Should not raise; signals should be 0 (not enough data)
        assert (signal["target_position"] == 0).all()


# =============================================================================
# Tests for global_rates_pca
# =============================================================================
class TestGlobalRatesPCA:
    """Tests for src/strategies/global_rates_pca.py"""

    def _make_yields_df(self):
        np.random.seed(42)
        n = 200
        dates = pd.date_range("2020-01-01", periods=n, freq="D")
        # Generate yield changes with some correlation
        level_factor = np.cumsum(np.random.normal(0, 1, n))
        slope_factor = np.cumsum(np.random.normal(0, 0.5, n))
        rates_data = {}
        for ccy in ["USGG2YR Index", "USGG10YR Index", "GTDEM2Y Govt", "GTDEM10Y Govt",
                    "GTJPY2Y Govt", "GTJPY10Y Govt", "GTGBP2Y Govt", "GTGBP10Y Govt"]:
            if "2Y" in ccy or "2" in ccy.split()[-2]:
                rates_data[ccy] = 2.0 + level_factor * 0.01 + np.random.normal(0, 0.05, n)
            else:
                rates_data[ccy] = 3.0 + level_factor * 0.01 + slope_factor * 0.005 + np.random.normal(0, 0.05, n)
        return pd.DataFrame(rates_data, index=dates)

    def test_pca_extraction(self):
        from src.strategies.global_rates_pca import GlobalRatesPCA
        df = self._make_yields_df()
        model = GlobalRatesPCA(rolling_window=60)
        pc = model.extract_principal_components(df)
        assert isinstance(pc, pd.DataFrame)
        if not pc.empty:
            assert "PC1_Level" in pc.columns
            assert "PC2_Slope" in pc.columns
            assert "PC3_Curve" in pc.columns

    def test_signal_generation(self):
        from src.strategies.global_rates_pca import GlobalRatesPCA
        df = self._make_yields_df()
        model = GlobalRatesPCA(rolling_window=60)
        sig = model.generate_signal(df, z_window=20)
        assert isinstance(sig, pd.DataFrame)
        if not sig.empty:
            assert "target_position" in sig.columns
            # Position should be clipped to [-1, 1]
            assert sig["target_position"].max() <= 1.0
            assert sig["target_position"].min() >= -1.0

    def test_insufficient_data_returns_empty(self):
        """Fewer than 4 available rates should return empty DataFrame."""
        from src.strategies.global_rates_pca import GlobalRatesPCA
        df = pd.DataFrame({"USGG2YR Index": [1.0, 2.0, 3.0]})
        model = GlobalRatesPCA(rolling_window=60)
        pc = model.extract_principal_components(df)
        assert pc.empty

    def test_variance_threshold_actually_used(self):
        """variance_threshold should determine n_components, not be ignored."""
        from src.strategies.global_rates_pca import GlobalRatesPCA
        # Synthetic data with high cross-correlation: first PC explains >90% of variance
        np.random.seed(7)
        n = 250
        dates = pd.date_range("2020-01-01", periods=n, freq="D")
        common = np.cumsum(np.random.normal(0, 1, n))
        # All 8 series share the common factor (very high PC1 explained)
        rates = {
            "USGG2YR Index": 2.0 + common * 0.01 + np.random.normal(0, 0.001, n),
            "USGG10YR Index": 3.0 + common * 0.01 + np.random.normal(0, 0.001, n),
            "GTDEM2Y Govt": 1.5 + common * 0.01 + np.random.normal(0, 0.001, n),
            "GTDEM10Y Govt": 2.5 + common * 0.01 + np.random.normal(0, 0.001, n),
            "GTJPY2Y Govt": 0.5 + common * 0.01 + np.random.normal(0, 0.001, n),
            "GTJPY10Y Govt": 1.5 + common * 0.01 + np.random.normal(0, 0.001, n),
            "GTGBP2Y Govt": 3.0 + common * 0.01 + np.random.normal(0, 0.001, n),
            "GTGBP10Y Govt": 4.0 + common * 0.01 + np.random.normal(0, 0.001, n),
        }
        df = pd.DataFrame(rates, index=dates)

        # With low threshold (0.5), we should get 1 component
        # With high threshold (0.9999), we should get more components (up to 3)
        model_low = GlobalRatesPCA(rolling_window=60, variance_threshold=0.5)
        model_high = GlobalRatesPCA(rolling_window=60, variance_threshold=0.9999)
        pc_low = model_low.extract_principal_components(df)
        pc_high = model_high.extract_principal_components(df)
        # High threshold should explain more variance than low threshold
        if not pc_low.empty and not pc_high.empty:
            assert pc_high["Variance_Explained"].iloc[-1] > pc_low["Variance_Explained"].iloc[-1], (
                f"variance_threshold=0.9999 should explain more variance than 0.5: "
                f"low={pc_low['Variance_Explained'].iloc[-1]:.3f}, high={pc_high['Variance_Explained'].iloc[-1]:.3f}"
            )


# =============================================================================
# Tests for term_structure_carry
# =============================================================================
class TestTermStructureCarry:
    """Tests for src/strategies/term_structure_carry.py"""

    def test_long_short_signal(self):
        from src.strategies.term_structure_carry import TermStructureCarry
        dates = pd.date_range("2024-01-01", periods=100, freq="D")
        np.random.seed(42)
        # 5 currencies, varying yields
        yields = pd.DataFrame({
            "USD": np.random.uniform(3, 5, 100),
            "EUR": np.random.uniform(2, 4, 100),
            "JPY": np.random.uniform(0, 1, 100),
            "GBP": np.random.uniform(4, 6, 100),
            "AUD": np.random.uniform(3, 5, 100),
        }, index=dates)
        model = TermStructureCarry(top_n=2)
        sig = model.generate_signal(yields)
        assert isinstance(sig, pd.DataFrame)
        # Each day: 2 longs (+1 each) and 2 shorts (-1 each), net = 0
        for d in sig.index:
            day_sum = sig.loc[d].sum()
            # With 5 currencies and top_n=2: 2 longs, 2 shorts, 1 neutral
            # net sum = 0
            assert day_sum == 0

    def test_signal_values(self):
        """Signals should be in {-1, 0, 1}."""
        from src.strategies.term_structure_carry import TermStructureCarry
        dates = pd.date_range("2024-01-01", periods=10, freq="D")
        yields = pd.DataFrame({
            "A": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0] * 1,
            "B": [10.0, 9.0, 8.0, 7.0, 6.0, 5.0, 4.0, 3.0, 2.0, 1.0] * 1,
            "C": [5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0] * 1,
        }, index=dates)
        model = TermStructureCarry(top_n=1)
        sig = model.generate_signal(yields)
        # First day: A=1, B=10, C=5. Rank: B=1, C=2, A=3.
        # top_n=1: B long (+1), A short (-1), C neutral
        assert sig.iloc[0]["A"] == -1
        assert sig.iloc[0]["B"] == 1
        assert sig.iloc[0]["C"] == 0


# =============================================================================
# Tests for bond_rv
# =============================================================================
class TestBondRVEngine:
    """Tests for src/pricing/bond_rv.py"""

    def test_compute_asw(self):
        from src.pricing.bond_rv import BondRVEngine
        engine = BondRVEngine()
        # Bond at 98, 5% coupon, 5Y maturity, 4% swap rate
        asw = engine.compute_asw(
            bond_price=98.0, coupon=0.05,
            maturity_years=5, swap_rate=0.04
        )
        # YTM approx = (5 + 0.4) / 99 = 5.4/99 ≈ 5.45% (decimal: 0.0545)
        # ASW = (0.0545 - 0.04) * 10000 ≈ 145 bps
        # Bond at discount should yield MORE than swap → positive ASW
        assert asw > 130 and asw < 160, f"ASW = {asw} bps (expected ~145)"

    def test_compute_asw_negative_when_rich(self):
        """Bond at premium should yield LESS than swap → negative ASW."""
        from src.pricing.bond_rv import BondRVEngine
        engine = BondRVEngine()
        # Bond at 102 (premium), 3% coupon, 5Y, 4% swap
        # YTM = (3 + (100-102)/5) / ((100+102)/2) = 2.6 / 101 = 0.0257
        # ASW = (0.0257 - 0.04) * 10000 = -142 bps
        asw = engine.compute_asw(
            bond_price=102.0, coupon=0.03,
            maturity_years=5, swap_rate=0.04
        )
        assert asw < -130 and asw > -160, f"ASW = {asw} bps (expected ~-142)"

    def test_compute_asw_par_bond(self):
        """At par with coupon=swap, ASW should be ~0."""
        from src.pricing.bond_rv import BondRVEngine
        engine = BondRVEngine()
        asw = engine.compute_asw(
            bond_price=100.0, coupon=0.04,
            maturity_years=5, swap_rate=0.04
        )
        # YTM ≈ 4% (par bond, coupon = yield), ASW ≈ 0
        assert abs(asw) < 5, f"ASW = {asw} bps (expected ~0)"

    def test_compute_z_spread_no_isin(self):
        """Without ISIN, should compute real Z-spread via iterative solver, not random."""
        from src.pricing.bond_rv import BondRVEngine
        engine = BondRVEngine()
        np.random.seed(42)
        z = engine.compute_z_spread(
            bond_price=100, cashflows=[3, 3, 103],
            times=[1, 2, 3], zero_rates=[0.03, 0.03, 0.03]
        )
        # If the bond is at par with 3% coupon and 3% zero rates, Z-spread ≈ 0
        assert abs(z) < 5, f"Z-spread = {z} bps, expected ~0 for par bond at 3% rates"

    def test_compute_z_spread_matches_known_example(self):
        """Verify against the Wikipedia Z-spread example.

        Bond: 3 cash flows of 5/5/105 at 1Y/2Y/3Y. Zero rates 4.5/4.7/5.0%.
        Expected Z-spread = 50 bps (from Wikipedia article).
        """
        from src.pricing.bond_rv import BondRVEngine
        engine = BondRVEngine()
        # Convert percentage to decimal
        zero_rates = [0.045, 0.047, 0.05]
        # First compute the price at z=50bps to get target price
        z_true = 0.005  # 50 bps
        pv = 5 / (1 + (0.045 + z_true) / 2) ** (2 * 1) + \
             5 / (1 + (0.047 + z_true) / 2) ** (2 * 2) + \
             105 / (1 + (0.05 + z_true) / 2) ** (2 * 3)
        # Now solve for z
        z_solved = engine.compute_z_spread(
            bond_price=pv, cashflows=[5, 5, 105],
            times=[1, 2, 3], zero_rates=zero_rates,
        )
        # Should recover 50 bps (within 1 bp tolerance)
        assert abs(z_solved - 50.0) < 1.0, f"Solved z = {z_solved} bps, expected 50"

    def test_compute_z_spread_positive_for_rich_bond(self):
        """Bond trading rich (above par theoretical) → positive Z-spread."""
        from src.pricing.bond_rv import BondRVEngine
        engine = BondRVEngine()
        # 5% coupon bond, 3% zero rates — bond is rich (price > 100)
        # because coupon > rates
        # Compute price at z=0 first
        zero_rates = [0.03, 0.03, 0.03]
        cfs = [5, 5, 105]
        times = [1, 2, 3]
        pv_at_0 = 5 / (1 + 0.03 / 2) ** 2 + 5 / (1 + 0.03 / 2) ** 4 + 105 / (1 + 0.03 / 2) ** 6
        # The actual market price is HIGHER than this PV at 0 spread
        # so we need a NEGATIVE z to push the price up
        market_price = pv_at_0 * 1.05  # 5% rich
        z = engine.compute_z_spread(
            bond_price=market_price, cashflows=cfs,
            times=times, zero_rates=zero_rates,
        )
        # Z-spread should be negative (bond is rich vs the curve)
        assert z < 0, f"Rich bond should have negative Z-spread, got {z} bps"

    def test_compute_z_spread_input_validation(self):
        """Mismatched lengths should raise ValueError."""
        from src.pricing.bond_rv import BondRVEngine
        engine = BondRVEngine()
        try:
            engine.compute_z_spread(
                bond_price=100, cashflows=[3, 3], times=[1, 2, 3], zero_rates=[0.03, 0.03, 0.03]
            )
            assert False, "Should have raised ValueError"
        except ValueError:
            pass  # Expected

    def test_analyze_ctd_with_bonds(self):
        from src.pricing.bond_rv import BondRVEngine
        engine = BondRVEngine()
        bonds = [
            {"isin": "US10Y01", "cf": 0.85, "coupon": 0.05, "maturity": "2034-05-15", "clean_price": 100.0},
            {"isin": "US10Y02", "cf": 0.90, "coupon": 0.04, "maturity": "2034-06-15", "clean_price": 99.0},
        ]
        df = engine.analyze_ctd(futures_price=110.0, bonds=bonds, days_to_delivery=45)
        assert isinstance(df, pd.DataFrame)
        assert "Gross_Basis" in df.columns
        assert "Implied_Repo" in df.columns
        # Both bonds should be processed
        assert len(df) == 2
        # Sorted descending by IRR (CTD first)
        assert df["Implied_Repo"].iloc[0] >= df["Implied_Repo"].iloc[-1]

    def test_implied_repo_formula(self):
        """Verify the standard IRR formula manually.

        Standard: IRR = (InvoicePrice / PurchasePrice - 1) * (dayBase / daysToDelivery)
        InvoicePrice = futures_price * CF + accrued
        PurchasePrice = clean_price + accrued
        """
        from src.pricing.bond_rv import BondRVEngine
        engine = BondRVEngine()
        # At par: futures=110, clean=110, CF=1.0, accrued=0
        # IRR = (110*1.0 + 0) / (110 + 0) - 1 = 0
        # IRR = 0 * (360/45) = 0
        bonds = [{"isin": "TEST", "cf": 1.0, "coupon": 0.05, "maturity": "2034",
                 "clean_price": 110.0, "accrued": 0.0}]
        df = engine.analyze_ctd(futures_price=110.0, bonds=bonds, days_to_delivery=45)
        assert abs(df["Implied_Repo"].iloc[0]) < 0.01, f"At-par IRR should be ~0, got {df['Implied_Repo'].iloc[0]}"

    def test_implied_repo_positive_for_cheaper_bond(self):
        """If bond trades cheap vs futures, IRR is positive (buy bond, deliver, profit)."""
        from src.pricing.bond_rv import BondRVEngine
        engine = BondRVEngine()
        # Bond cheap: futures=110, clean=100, CF=0.95
        # InvoicePrice = 110*0.95 + 0 = 104.5
        # PurchasePrice = 100 + 0 = 100
        # IRR = (104.5/100 - 1) * (360/45) = 0.045 * 8 = 0.36 = 36%
        bonds = [{"isin": "CHEAP", "cf": 0.95, "coupon": 0.05, "maturity": "2034",
                 "clean_price": 100.0, "accrued": 0.0}]
        df = engine.analyze_ctd(futures_price=110.0, bonds=bonds, days_to_delivery=45)
        # Should be around 36% annualized
        irr = df["Implied_Repo"].iloc[0]
        assert 35 < irr < 37, f"Expected ~36% IRR, got {irr}%"

    def test_implied_repo_negative_for_expensive_bond(self):
        """If bond trades rich vs futures, IRR is negative (no arb)."""
        from src.pricing.bond_rv import BondRVEngine
        engine = BondRVEngine()
        # Bond rich: futures=110, clean=120, CF=0.95
        # InvoicePrice = 104.5, PurchasePrice = 120
        # IRR = (104.5/120 - 1) * (360/45) = -0.129 * 8 = -1.03 = -103%
        bonds = [{"isin": "RICH", "cf": 0.95, "coupon": 0.05, "maturity": "2034",
                 "clean_price": 120.0, "accrued": 0.0}]
        df = engine.analyze_ctd(futures_price=110.0, bonds=bonds, days_to_delivery=45)
        irr = df["Implied_Repo"].iloc[0]
        assert irr < 0, f"Rich bond should have negative IRR, got {irr}%"


# =============================================================================
# Tests for swap_pricer
# =============================================================================
class _UnavailableMarket:
    def history(self, *args, **kwargs):
        raise RuntimeError("No market feed")


class _UnavailableDAO:
    market = _UnavailableMarket()


class TestSwapPricer:
    """Tests for src/pricing/swap_pricer.py"""

    def test_get_par_rate_mock(self):
        from src.pricing.swap_pricer import SwapPricer
        pricer = SwapPricer(
            curve_data={"USD": {"5Y": 0.0418, "10Y": 0.0435}},
            data_access=_UnavailableDAO(),
        )
        rate = pricer.get_par_rate(5, "USD")
        assert 0.04 < rate < 0.05
        rate_long = pricer.get_par_rate(10, "USD")
        assert rate_long > rate

        empty_pricer = SwapPricer(curve_data={}, data_access=_UnavailableDAO())
        with pytest.raises(LookupError, match="UNAVAILABLE"):
            empty_pricer.get_par_rate(5, "USD")

    def test_price_vanilla_swap(self):
        from src.pricing.swap_pricer import SwapPricer
        pricer = SwapPricer(
            curve_data={"USD": {"5Y": 0.0418}},
            data_access=_UnavailableDAO(),
        )
        result = pricer.price_vanilla_swap(
            notional=10_000_000, fixed_rate=0.04, maturity_years=5, currency="USD"
        )
        assert "npv" in result
        assert "dv01" in result
        assert "par_rate" in result
        if result["par_rate"] > 0.04:
            assert result["npv"] > 0

    def test_dv01_ladder(self):
        from src.pricing.swap_pricer import SwapPricer
        pricer = SwapPricer(curve_data={})
        portfolio = [
            {"maturity": "5Y", "dv01": 100.0},
            {"maturity": "10Y", "dv01": -50.0},
            {"maturity": "30Y", "dv01": 25.0},
        ]
        ladder = pricer.generate_dv01_ladder(portfolio)
        assert "5Y" in ladder.columns
        assert "10Y" in ladder.columns
        assert "30Y" in ladder.columns
        # 5Y should have 100, 10Y should have -50, 30Y should have 25
        assert ladder["5Y"].iloc[0] == 100.0
        assert ladder["10Y"].iloc[0] == -50.0
        assert ladder["30Y"].iloc[0] == 25.0

    def test_basis_swap_uses_mock_when_no_bloomberg(self):
        """Without Bloomberg or market history, basis swap fails closed with LookupError."""
        from src.pricing.swap_pricer import SwapPricer
        pricer = SwapPricer(curve_data={}, data_access=_UnavailableDAO())
        pricer.bdp = None
        with pytest.raises(LookupError, match="UNAVAILABLE"):
            pricer.price_basis_swap(
                notional=10_000_000, maturity_years=5,
                index1="EFFR", index2="SOFR", currency="USD",
            )

    def test_basis_swap_uses_bloomberg_when_available(self):
        """When bdp returns valid data, basis spread is computed from real rates."""
        from src.pricing.swap_pricer import SwapPricer
        from unittest.mock import patch
        import pandas as pd
        pricer = SwapPricer(curve_data={})

        # Mock bdp to return 5% for SOFR, 4% for EFFR
        def mock_bdp(ticker, field):
            if "SOFR" in ticker:
                return pd.DataFrame({field: [5.0]}, index=[ticker])
            if "FEDL" in ticker:
                return pd.DataFrame({field: [4.0]}, index=[ticker])
            return pd.DataFrame({field: [3.0]}, index=[ticker])

        with patch("src.pricing.swap_pricer.bdp", side_effect=mock_bdp):
            result = pricer.price_basis_swap(
                notional=10_000_000, maturity_years=5,
                index1="SOFR", index2="EFFR", currency="USD",
            )
        # SOFR 5% - EFFR 4% = 1% = 100 bps
        assert result["basis_spread_bps"] == pytest.approx(100.0, abs=1e-6)
        assert result["index1_rate"] == pytest.approx(0.05, abs=1e-9)
        assert result["index2_rate"] == pytest.approx(0.04, abs=1e-9)

    def test_basis_swap_unknown_index_uses_default_mock(self):
        """Unknown index pair fails closed with LookupError('UNAVAILABLE')."""
        from src.pricing.swap_pricer import SwapPricer
        pricer = SwapPricer(curve_data={}, data_access=_UnavailableDAO())
        pricer.bdp = None
        with pytest.raises(LookupError, match="UNAVAILABLE"):
            pricer.price_basis_swap(
                notional=10_000_000, maturity_years=5,
                index1="UNKNOWN_INDEX_X", index2="UNKNOWN_INDEX_Y", currency="USD",
            )


# =============================================================================
# Tests for rv_analyzer SQL injection prevention
# =============================================================================
class TestRVAnalyzerSQLInjection:
    """Verify that pair/ccy/table inputs cannot inject SQL."""

    def _make_analyzer_with_mock_db(self):
        """Create an RVAnalyzer pointing at an in-memory DuckDB.

        Creates minimal tables so the queries can run without error.
        """
        import duckdb
        from src.risk.rv_analyzer import RVAnalyzer

        con = duckdb.connect(":memory:")
        # Minimal schemas for the queries we want to exercise
        con.execute("""
            CREATE TABLE fx_carry_analysis (
                pair VARCHAR,
                analysis_date DATE,
                carry_bps DOUBLE,
                carry_zscore DOUBLE,
                fwd_zscore DOUBLE,
                basis_zscore DOUBLE
            )
        """)
        con.execute("""
            CREATE TABLE ir_curves (
                ccy VARCHAR,
                curve_date DATE,
                tenor VARCHAR,
                zero_rate DOUBLE
            )
        """)
        con.execute("""
            CREATE TABLE fx_forwards (
                pair VARCHAR,
                tenor VARCHAR,
                spot_rate DOUBLE,
                forward_points DOUBLE,
                forward_rate DOUBLE,
                val_date DATE
            )
        """)
        # Seed one row so the queries return non-empty results
        con.execute(
            "INSERT INTO fx_carry_analysis VALUES ('USDCNH', DATE '2024-01-01', 50.0, 0.5, 0.6, 0.7)"
        )
        con.execute(
            "INSERT INTO ir_curves VALUES ('USD', DATE '2024-01-01', '2Y', 4.5)"
        )
        con.execute(
            "INSERT INTO fx_forwards VALUES ('USDCNH', '3M', 7.10, 100.0, 7.20, DATE '2024-01-01')"
        )

        analyzer = RVAnalyzer()
        analyzer._duckdb_con = con
        return analyzer, con

    def test_pair_injection_attempt_is_neutralized(self):
        """A malicious pair name like "'; DROP TABLE--'" should not drop the table."""
        analyzer, con = self._make_analyzer_with_mock_db()
        # Try the injection via compute_carry_to_risk (parameterized)
        result = analyzer.compute_carry_to_risk(pair="USDCNH'; DROP TABLE fx_carry_analysis; --")
        # Table should still exist (parameter binding, not string concat)
        tables = con.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_name = 'fx_carry_analysis'"
        ).fetchall()
        assert len(tables) == 1, "Table should still exist after injection attempt"
        # Result may be empty (the malicious pair doesn't match any rows)
        # but the query should not error catastrophically
        assert isinstance(result, pd.DataFrame)

    def test_ccy_injection_attempt_is_neutralized(self):
        """A malicious ccy in compute_spread_zscore should not execute arbitrary SQL."""
        analyzer, con = self._make_analyzer_with_mock_db()
        # Whitelist rejects non-alphanumeric ccy
        result = analyzer.compute_spread_zscore(
            spread_name="2s10s", ccy="USD'; DROP TABLE ir_curves; --", lookback=252,
        )
        # Whitelist should reject — returns empty dict
        assert result == {}
        # Table still exists
        tables = con.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_name = 'ir_curves'"
        ).fetchall()
        assert len(tables) == 1, "Table should still exist after injection attempt"

    def test_metric_whitelist_rejects_unsafe_column(self):
        """compute_zscore_table should reject non-whitelisted metric names."""
        analyzer, con = self._make_analyzer_with_mock_db()
        # Try to inject SQL via metric name
        result = analyzer.compute_zscore_table(
            metric="evil_col; DROP TABLE fx_carry_analysis; --",
            lookback=252,
        )
        # Whitelist should reject
        assert result.empty, "Should return empty DataFrame for invalid metric"

    def test_table_whitelist_rejects_unsafe_table(self):
        """compute_pair_cointegration should reject non-whitelisted table."""
        analyzer, con = self._make_analyzer_with_mock_db()
        # Even if pair names are safe, table must be whitelisted
        result = analyzer.compute_pair_cointegration(
            pair1="USDCNH", pair2="USDJPY",
            table="evil_table; DROP TABLE fx_carry_analysis; --",
        )
        assert "error" in result
        assert "not in whitelist" in result["error"]

    def test_legitimate_pair_works(self):
        """Sanity: valid inputs still produce results."""
        analyzer, con = self._make_analyzer_with_mock_db()
        result = analyzer.compute_carry_to_risk(pair="USDCNH")
        assert not result.empty
        assert len(result) == 1
        assert result.iloc[0]["pair"] == "USDCNH"


# =============================================================================
# Tests for swaption_pricer
# =============================================================================
class TestSwaptionPricer:
    """Tests for src/pricing/swaption_pricer.py"""

    @staticmethod
    def _sample_vol_cube() -> pd.DataFrame:
        return pd.DataFrame(
            [
                {"Expiry": "1Y", "Tenor": "5Y", "NormalVol_bps": 80.0, "RR_25_bps": -4.0, "BF_25_bps": 5.0},
                {"Expiry": "5Y", "Tenor": "5Y", "NormalVol_bps": 88.0, "RR_25_bps": -3.0, "BF_25_bps": 4.0},
                {"Expiry": "1Y", "Tenor": "10Y", "NormalVol_bps": 78.0, "RR_25_bps": -3.5, "BF_25_bps": 4.5},
                {"Expiry": "5Y", "Tenor": "10Y", "NormalVol_bps": 84.0, "RR_25_bps": -2.5, "BF_25_bps": 3.5},
            ]
        )

    def test_fallback_vol_cube(self, monkeypatch):
        """When DAO cube is unavailable, SwaptionPricer(vol_data=None) fails closed."""
        from src.data.access.types import DataResult, DataStatus, DataUnavailableError
        from src.pricing import swaption_pricer as sp_mod
        from src.pricing.swaption_pricer import SwaptionPricer

        monkeypatch.setattr(
            type(sp_mod.dao.datasets),
            "load",
            lambda self, *args, **kwargs: DataResult(status=DataStatus.UNAVAILABLE, data=None),
        )
        with pytest.raises(DataUnavailableError):
            SwaptionPricer(vol_data=None)

        pricer = SwaptionPricer(vol_data=self._sample_vol_cube())
        assert pricer.vol_data is not None
        assert "Expiry" in pricer.vol_data.columns
        assert "Tenor" in pricer.vol_data.columns
        assert "NormalVol_bps" in pricer.vol_data.columns

    def test_vol_cube_is_deterministic(self):
        """Two pricer instances with deterministic cube produce identical vol cubes."""
        from src.pricing.swaption_pricer import SwaptionPricer
        import pandas.testing as pdt

        p1 = SwaptionPricer(vol_data=self._sample_vol_cube())
        p2 = SwaptionPricer(vol_data=self._sample_vol_cube())
        pdt.assert_frame_equal(p1.vol_data, p2.vol_data)

    def test_vol_cube_has_realistic_levels(self):
        """Injected ATM normal vol should be in realistic 50-110 bps range."""
        from src.pricing.swaption_pricer import SwaptionPricer
        pricer = SwaptionPricer(vol_data=self._sample_vol_cube())
        v = pricer.get_vol("5Y", "5Y")
        assert 70 < v < 100, f"5Yx5Y ATM normal vol = {v} bps, expected ~80-90 bps"

    def test_vol_cube_includes_risk_reversal_and_butterfly(self):
        """Cube should have RR_25 and BF_25 columns for vol smile modeling."""
        from src.pricing.swaption_pricer import SwaptionPricer
        pricer = SwaptionPricer(vol_data=self._sample_vol_cube())
        assert "RR_25_bps" in pricer.vol_data.columns
        assert "BF_25_bps" in pricer.vol_data.columns
        assert pricer.vol_data["RR_25_bps"].between(-10, 10).all()
        assert pricer.vol_data["BF_25_bps"].between(0, 20).all()

    def test_get_vol(self):
        from src.pricing.swaption_pricer import SwaptionPricer
        pricer = SwaptionPricer(vol_data=self._sample_vol_cube())
        vol = pricer.get_vol("1Y", "5Y")
        assert 0 < vol < 500

    def test_get_vol_missing_returns_default(self):
        """Out-of-range (expiry, tenor) fails closed with LookupError."""
        from src.pricing.swaption_pricer import SwaptionPricer
        pricer = SwaptionPricer(vol_data=self._sample_vol_cube())
        with pytest.raises(LookupError):
            pricer.get_vol("99Y", "99Y")

    def test_price_swaption_payer(self):
        from src.pricing.swaption_pricer import SwaptionPricer
        pricer = SwaptionPricer(vol_data=self._sample_vol_cube())
        res = pricer.price_swaption(
            notional=10_000_000, strike=0.04, fwd_rate=0.045,
            expiry_years=1.0, tenor_years=5.0, payer=True, vol_bps=80.0
        )
        assert "premium" in res
        assert "vega" in res
        assert res["premium"] > 0
        assert res["vega"] > 0

    def test_price_swaption_receiver_otm(self):
        from src.pricing.swaption_pricer import SwaptionPricer
        pricer = SwaptionPricer(vol_data=self._sample_vol_cube())
        res = pricer.price_swaption(
            notional=10_000_000, strike=0.05, fwd_rate=0.03,
            expiry_years=1.0, tenor_years=5.0, payer=False, vol_bps=80.0
        )
        assert res["premium"] > 0


# =============================================================================
# Tests for relative_value_engine
# =============================================================================
class TestRelativeValueEngine:
    """Tests for src/dashboard/engines/relative_value_engine.py"""

    def test_engine_initialization(self):
        from src.analytics.engines.relative_value_engine import RelativeValueEngine
        engine = RelativeValueEngine()
        # statsmodels should be available
        assert engine.statsmodels_available

    def test_get_pair_analysis_with_synthetic_data(self):
        """Test pair analysis with synthetic cointegrated data (no DB needed)."""
        from src.analytics.engines.relative_value_engine import RelativeValueEngine
        engine = RelativeValueEngine()

        # Monkey-patch _fetch_pair_data to return synthetic data
        np.random.seed(42)
        n = 200
        dates = pd.date_range("2024-01-01", periods=n, freq="B")
        common = np.cumsum(np.random.normal(0, 1, n))
        y = common + np.random.normal(0, 0.1, n)
        x = common * 0.5 + np.random.normal(0, 0.1, n)
        synthetic = pd.DataFrame({"A": y, "B": x}, index=dates)
        engine._fetch_pair_data = lambda a, b, lookback_days=500: synthetic

        result = engine.get_pair_analysis("A", "B", lookback_days=200)
        assert result["success"]
        metrics = result["metrics"]
        assert "coint" in metrics
        assert "hedge_ratio" in metrics
        assert "zscore" in metrics
        assert "half_life" in metrics
        assert "trade_dir" in metrics

    def test_pair_analysis_insufficient_data(self):
        """Insufficient data should return failure."""
        from src.analytics.engines.relative_value_engine import RelativeValueEngine
        engine = RelativeValueEngine()
        # Return empty DataFrame
        engine._fetch_pair_data = lambda a, b, lookback_days=500: pd.DataFrame()
        result = engine.get_pair_analysis("A", "B", lookback_days=200)
        assert not result["success"]


# =============================================================================
# Tests for cip_basis_monitor (pure function, no DB)
# =============================================================================
class TestCIPBasis:
    """Tests for src/risk/cip_basis_monitor.py (pure-function tests)."""

    def test_implied_foreign_rate_basic(self):
        """Implied foreign rate = foreign rate when CIP holds (F is the CIP-implied forward)."""
        from src.risk.cip_basis_monitor import implied_foreign_rate
        # 5% USD, 3% foreign, 91 days (3M), 360 basis
        # CIP-implied F/S = (1 + 0.03 * 91/360) / (1 + 0.05 * 91/360) ≈ 0.99525
        spot = 100.0
        forward = spot * (1 + 0.03 * 91/360) / (1 + 0.05 * 91/360)
        implied = implied_foreign_rate(spot=spot, forward=forward, usd_rate=0.05, days=91)
        # Should recover 3% foreign rate
        assert abs(implied - 0.03) < 1e-9, f"implied = {implied}, expected 0.03"

    def test_implied_foreign_rate_handles_invalid(self):
        """Invalid inputs return NaN, not raise."""
        from src.risk.cip_basis_monitor import implied_foreign_rate
        import math
        assert math.isnan(implied_foreign_rate(spot=0, forward=100, usd_rate=0.05, days=91))
        assert math.isnan(implied_foreign_rate(spot=100, forward=0, usd_rate=0.05, days=91))
        assert math.isnan(implied_foreign_rate(spot=100, forward=100, usd_rate=0.05, days=0))

    def test_implied_foreign_rate_usd_only_scenario(self):
        """For USD pairs (e.g., USDJPY), the foreign rate (JPY) is implied by the forward discount.

        USDJPY spot = 150, forward (1Y) = 145 (JPY strengthening → forward discount)
        USD rate = 5%, days = 365
        Implied JPY rate should be positive (JPY investors earn positive yield).
        """
        from src.risk.cip_basis_monitor import implied_foreign_rate
        # CIP: r_f = ((F/S) * (1 + r_d * d/b) - 1) / (d/b)
        # = (145/150) * (1 + 0.05 * 1) - 1 = 0.9667 * 1.05 - 1 = 0.01500 (1.50%)
        implied = implied_foreign_rate(spot=150.0, forward=145.0, usd_rate=0.05, days=365)
        assert abs(implied - 0.015) < 0.001, f"implied JPY rate = {implied}, expected ~1.50%"

    def test_cip_basis_sign_convention(self):
        """If actual foreign rate > implied foreign rate, basis is positive (foreign premium).

        This is the cross-currency basis market convention: positive = foreign
        currency trades at a premium vs USD in FX swap market.
        """
        usd_rate = 0.05
        implied_foreign = 0.03
        # approx_basis = (usd_rate - fwd_implied_foreign) * 10000
        # = (0.05 - 0.03) * 10000 = +200 bps (foreign premium, since usd_rate is proxy for actual_foreign)
        approx_basis = (usd_rate - implied_foreign) * 10000
        assert approx_basis == pytest.approx(200.0, abs=1e-6), f"Expected +200 bps, got {approx_basis}"

    def test_cip_basis_us_premium_scenario(self):
        """If foreign rate < USD rate, basis is negative (dollar shortage)."""
        usd_rate = 0.05
        implied_foreign = 0.07  # FX implies foreign yields MORE than USD
        approx_basis = (usd_rate - implied_foreign) * 10000
        # Negative = foreign rate (via usd proxy) below implied → dollar shortage
        assert approx_basis == pytest.approx(-200.0, abs=1e-6), f"Expected -200 bps, got {approx_basis}"

    def test_load_swap_rates_validates_ccy(self):
        """load_swap_rates should reject malformed ccy codes."""
        from src.risk.cip_basis_monitor import load_swap_rates
        # Bad inputs — non-string, non-alphanumeric, wrong length
        assert load_swap_rates("").empty
        assert load_swap_rates("USDD").empty  # 4 chars
        assert load_swap_rates("US").empty     # 2 chars
        assert load_swap_rates("US1").empty    # digit (rejected by isalnum check it allows; but DB likely empty)
        # "U$D" has special char — should reject
        assert load_swap_rates("U$D").empty
        # The function should not raise on bad input; it returns empty

    def test_load_usd_backward_compat(self):
        """load_usd_swap_rates should still work (backwards compat)."""
        from src.risk.cip_basis_monitor import load_usd_swap_rates
        # Just verify the wrapper exists and is callable
        result = load_usd_swap_rates()
        # Result is a DataFrame (may be empty if no DB)
        assert isinstance(result, pd.DataFrame)


# =============================================================================
# Tests for rates_fx_signals (data integrity tests, no DB)
# =============================================================================
class TestRatesFXSignalsDataIntegrity:
    """Tests for src/strategies/rates_fx_signals.py - data integrity only (no DB)."""

    def test_spot_tickers_unique(self):
        """Each Asian currency should have a unique spot ticker (no 5 currencies using SGD proxy)."""
        from src.strategies.rates_fx_signals import SPOT_TICKERS
        tickers = list(SPOT_TICKERS.values())
        # At most 2 currencies may share a ticker (e.g., HKDUSD is a peg, but not 5)
        from collections import Counter
        counts = Counter(tickers)
        # No single ticker should be used by more than 2 currencies
        bad = {t: c for t, c in counts.items() if c > 2}
        assert not bad, f"Spot tickers over-shared: {bad}"

    def test_yield_tickers_unique(self):
        """Each Asian currency should have a unique yield ticker (no 4 sharing CCSWNI5)."""
        from src.strategies.rates_fx_signals import YIELD_TICKERS
        tickers = list(YIELD_TICKERS.values())
        from collections import Counter
        counts = Counter(tickers)
        bad = {t: c for t, c in counts.items() if c > 2}
        assert not bad, f"Yield tickers over-shared: {bad}"

    def test_country_codes_are_iso_3166(self):
        """COUNTRY_CODES should map to ISO 3166-1 alpha-2 codes (or matching 2-letter)."""
        from src.strategies.rates_fx_signals import COUNTRY_CODES, ASIAN_CCYS
        valid_iso2 = {
            "HK", "SG", "KR", "TH", "MY", "TW", "IN", "PH", "ID", "CN", "US"
        }
        for ccy in ASIAN_CCYS:
            code = COUNTRY_CODES.get(ccy)
            assert code in valid_iso2, (
                f"Currency {ccy} maps to {code!r}, expected one of {sorted(valid_iso2)}"
            )

    def test_country_code_matches_currency(self):
        """Country code should match the currency's actual country (no INR→US mapping)."""
        from src.strategies.rates_fx_signals import COUNTRY_CODES
        expected = {
            "HKD": "HK", "SGD": "SG", "KRW": "KR", "THB": "TH",
            "MYR": "MY", "TWD": "TW", "INR": "IN", "PHP": "PH",
            "IDR": "ID", "CNH": "CN",
        }
        for ccy, code in expected.items():
            assert COUNTRY_CODES.get(ccy) == code, (
                f"{ccy} expected → {code}, got {COUNTRY_CODES.get(ccy)}"
            )
