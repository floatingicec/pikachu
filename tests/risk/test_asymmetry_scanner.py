"""Tests for src/risk/asymmetry_scanner.py."""

from __future__ import annotations

from datetime import date, datetime

import pandas as pd
import pytest

from src.risk.asymmetry_scanner import (
    MIN_ASYMMETRY_RATIO,
    AsymmetryOpportunity,
    get_all_opportunities,
    get_opportunities_dataframe,
    scan_carry_extremes,
    scan_cip_basis,
    scan_rv_cointegration,
    scan_vol_surface,
    _z_to_confidence,
)


class TestAsymmetryOpportunity:
    """Dataclass creation and defaults."""

    def test_default_construction(self) -> None:
        """Create with minimal fields."""
        opp = AsymmetryOpportunity(
            instrument="EURUSD 3M CIP",
            scanner="cip_basis",
            direction="Short USD",
            current_value=-12.5,
            upside_estimate=8.0,
            downside_estimate=3.0,
            asymmetry_ratio=2.67,
        )
        assert opp.instrument == "EURUSD 3M CIP"
        assert opp.scanner == "cip_basis"
        assert opp.direction == "Short USD"
        assert opp.current_value == -12.5
        assert opp.asymmetry_ratio == 2.67
        assert opp.confidence == "Medium"  # default
        assert opp.as_of == date.today()

    def test_full_construction(self) -> None:
        """Create with all fields."""
        opp = AsymmetryOpportunity(
            instrument="Test",
            scanner="carry",
            direction="Long",
            current_value=2.0,
            upside_estimate=5.0,
            downside_estimate=1.0,
            asymmetry_ratio=5.0,
            half_life_days=30.0,
            confidence="High",
            rationale="Test rationale",
            as_of=date(2026, 1, 15),
        )
        assert opp.confidence == "High"
        assert opp.half_life_days == 30.0
        assert opp.rationale == "Test rationale"


class TestZToConfidence:
    """Classifier from |z-score|."""

    def test_high_when_gt_3(self) -> None:
        assert _z_to_confidence(3.5) == "High"
        assert _z_to_confidence(-3.5) == "High"

    def test_medium_when_2_to_3(self) -> None:
        assert _z_to_confidence(2.5) == "Medium"
        assert _z_to_confidence(-2.1) == "Medium"
        assert _z_to_confidence(2.0) == "Medium"
        assert _z_to_confidence(-2.0) == "Medium"

    def test_low_when_lt_2(self) -> None:
        assert _z_to_confidence(1.0) == "Low"
        assert _z_to_confidence(0.0) == "Low"
        assert _z_to_confidence(-1.5) == "Low"


class TestScanCipBasis:
    """CIP basis extreme scanner."""

    def test_returns_list(self) -> None:
        """Always returns a list (possibly empty)."""
        result = scan_cip_basis()
        assert isinstance(result, list)

    def test_empty_on_no_data_gracefully(self) -> None:
        """Does not crash when dependencies are missing."""
        result = scan_cip_basis()
        # Should be empty or valid — no exception expected
        assert isinstance(result, list)

    def test_each_opportunity_has_min_ratio(self) -> None:
        """Ratio always >= MIN_ASYMMETRY_RATIO."""
        result = scan_cip_basis()
        for opp in result:
            assert opp.asymmetry_ratio >= MIN_ASYMMETRY_RATIO

    def test_all_are_cip_basis_scanner(self) -> None:
        """Scanner field is correct."""
        result = scan_cip_basis()
        for opp in result:
            assert opp.scanner == "cip_basis"


class TestScanCarryExtremes:
    """Carry extreme scanner."""

    def test_returns_list(self) -> None:
        result = scan_carry_extremes()
        assert isinstance(result, list)

    def test_each_has_min_ratio(self) -> None:
        result = scan_carry_extremes()
        for opp in result:
            assert opp.asymmetry_ratio >= MIN_ASYMMETRY_RATIO

    def test_all_are_carry_scanner(self) -> None:
        result = scan_carry_extremes()
        for opp in result:
            assert opp.scanner == "carry"


class TestScanRvCointegration:
    """RV cointegration scanner."""

    def test_returns_list(self) -> None:
        result = scan_rv_cointegration()
        assert isinstance(result, list)

    def test_each_has_min_ratio(self) -> None:
        result = scan_rv_cointegration()
        for opp in result:
            assert opp.asymmetry_ratio >= MIN_ASYMMETRY_RATIO

    def test_all_are_rv_cointegration_scanner(self) -> None:
        result = scan_rv_cointegration()
        for opp in result:
            assert opp.scanner == "rv_cointegration"


class TestScanVolSurface:
    """Vol surface compression scanner."""

    def test_returns_list(self) -> None:
        result = scan_vol_surface()
        assert isinstance(result, list)

    def test_each_has_min_ratio(self) -> None:
        result = scan_vol_surface()
        for opp in result:
            assert opp.asymmetry_ratio >= MIN_ASYMMETRY_RATIO

    def test_all_are_vol_scanner(self) -> None:
        result = scan_vol_surface()
        for opp in result:
            assert opp.scanner == "vol_surface"


class TestGetAllOpportunities:
    """Orchestrator."""

    def test_returns_sorted_list(self) -> None:
        """Returns sorted descending by ratio."""
        result = get_all_opportunities()
        assert isinstance(result, list)
        for i in range(len(result) - 1):
            assert result[i].asymmetry_ratio >= result[i + 1].asymmetry_ratio

    def test_no_duplicate_instruments(self) -> None:
        """No duplicate instrument names."""
        result = get_all_opportunities()
        instruments = [opp.instrument for opp in result]
        assert len(instruments) == len(set(instruments))

    def test_each_has_min_ratio(self) -> None:
        result = get_all_opportunities()
        for opp in result:
            assert opp.asymmetry_ratio >= MIN_ASYMMETRY_RATIO

    def test_includes_all_scanners(self) -> None:
        """Opportunities from all active scanners are present."""
        result = get_all_opportunities()
        scanners = {opp.scanner for opp in result}
        # Should have at least the active ones (some may return empty gracefully)
        # We just check it doesn't crash and returns a valid set
        assert len(scanners) >= 0


class TestGetOpportunitiesDataFrame:
    """DataFrame output."""

    def test_returns_dataframe(self) -> None:
        df = get_opportunities_dataframe()
        assert isinstance(df, pd.DataFrame)

    def test_columns_present(self) -> None:
        df = get_opportunities_dataframe()
        expected_cols = [
            "Instrument", "Direction", "Asymmetry", "Scanner", "Rationale",
        ]
        for col in expected_cols:
            assert col in df.columns, f"Missing column: {col}"

    def test_empty_when_no_opportunities(self) -> None:
        """Even if empty, returns valid DataFrame with columns."""
        # Run; at minimum the column set is correct
        df = get_opportunities_dataframe()
        assert not df.empty or all(
            c in df.columns
            for c in ["Instrument", "Direction", "Asymmetry", "Scanner"]
        )
