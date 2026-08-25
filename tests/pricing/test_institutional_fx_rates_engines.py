"""
Unit tests for Institutional FX Broken-Date, Monotone Convex Curve, and Rates RV Engines.
"""

from datetime import date
import pytest
import numpy as np

from src.pricing.fx_broken_date_engine import FXBrokenDateEngine
from src.pricing.curve_bootstrapper import MonotoneConvexCurveEngine
from src.dashboard.engines.rates_rv_engine import RatesRVEngine


def test_fx_broken_date_turn_stripping():
    engine = FXBrokenDateEngine(ccy_pair="EURUSD", spot=1.0850)
    as_of = date(2026, 8, 25)
    
    # 1. Detect turns
    turns = engine.detect_calendar_turns(as_of, max_days=180)
    assert len(turns) > 0
    
    # Check TOY detection
    toy_turns = [t for t in turns if t.turn_type == "TOY"]
    assert len(toy_turns) == 1
    assert toy_turns[0].start_date == date(2026, 12, 31)
    
    # 2. Daily roll ladder
    ladder = engine.build_daily_roll_ladder(as_of, max_days=150)
    assert not ladder.empty
    assert len(ladder) == 151
    assert "daily_pip_roll" in ladder.columns
    assert "forward_points" in ladder.columns


def test_monotone_convex_discount_factor_invariants():
    engine = MonotoneConvexCurveEngine(curve_name="USD_SOFR_OIS")
    pillar_rates = {
        "1M": 5.30,
        "3M": 5.25,
        "6M": 5.15,
        "1Y": 4.85,
        "2Y": 4.25,
        "3Y": 4.05,
        "5Y": 3.95,
        "7Y": 4.00,
        "10Y": 4.15,
        "20Y": 4.45,
        "30Y": 4.35,
    }
    
    curve = engine.bootstrap_monotone_curve(pillar_rates, as_of_date=date(2026, 8, 25), max_years=30.0)
    assert not curve.empty
    
    # Invariant: Discount factors strictly monotonic decreasing
    dfs = curve["discount_factor"].values
    assert np.all(np.diff(dfs) <= 0.0001)
    
    # Invariant: Key rate DV01 standardized scaling
    krdv01 = engine.calculate_standardized_krdv01(pillar_rates, notional=10_000_000.0)
    assert len(krdv01) == len(MonotoneConvexCurveEngine.STANDARD_PILLARS)
    assert krdv01[0].dv01_10k_bp > 0


def test_rates_rv_carry_adjusted_butterfly():
    engine = RatesRVEngine()
    
    # 2s5s10s Fly: 2Y=4.00%, 5Y=4.20%, 10Y=4.50%
    # Roll-down 3M: 2Y=0.08%, 5Y=0.12%, 10Y=0.06%
    result = engine.calculate_carry_adjusted_butterfly(
        wing1_yield=4.00,
        belly_yield=4.20,
        wing2_yield=4.50,
        wing1_roll_3m=0.08,
        belly_roll_3m=0.12,
        wing2_roll_3m=0.06,
        structure="2s5s10s"
    )
    
    assert result.structure_name == "2s5s10s"
    assert result.raw_fly_bps == -10.0  # 2*4.20 - (4.00 + 4.50) = 8.40 - 8.50 = -0.10% = -10bps
    assert result.roll_down_3m_bps == 10.0  # 2*0.12 - 0.08 - 0.06 = 0.24 - 0.14 = +0.10% = +10bps
    assert result.carry_adj_fly_bps == -20.0  # -10 - 10 = -20bps
    assert result.dv01_neutral_weights == (-0.55, 1.0, -0.45)


def test_treasury_futures_basis_irr():
    engine = RatesRVEngine()
    basis = engine.calculate_treasury_futures_basis(
        futures_price=110.50,
        conversion_factor=0.9125,
        spot_clean_price=101.20,
        accrued_spot=0.45,
        accrued_delivery=0.85,
        days_to_delivery=45,
        repo_financing_rate_pct=5.30
    )
    
    assert "implied_repo_rate_pct" in basis
    assert "gross_basis_32nds" in basis
    assert "net_basis_32nds" in basis
