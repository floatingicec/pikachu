"""Unit tests for Inflation Transmission Bridge, Beveridge Curve, and Consensus Densities.

Tests cover:
- InflationLaborLinkage dataclass contract
- Real wage growth and wage-push inflation pressure
- Margin compression risk (PPI vs CPI pass-through)
- 4-quadrant macro inflation regime classification
  (Stagflationary, Reflationary, Goldilocks, Disinflationary)
- Beveridge Curve ratio (V/U) with defensive zero-division guard
- Consensus dispersion (IQR) and whisper skew from prediction market densities
- Cleveland Fed inflation nowcast integration
- Empty series defense and missing consensus distributions (Fix Round 1)
"""

import pytest
import pandas as pd
import numpy as np

from src.analytics.engines.macro_inflation_nfp_bridge import (
    InflationLaborLinkage,
    evaluate_inflation_labor_linkage,
    classify_macro_regime,
)


def test_inflation_labor_linkage_regime():
    """Verify inflation-labor linkage calculates negative real wage growth and classifies regime."""
    cpi = pd.Series([0.2, 0.3, 0.4, 0.5], index=pd.date_range("2026-01-01", periods=4, freq="MS"))
    wages = pd.Series([0.1, 0.1, 0.2, 0.2], index=pd.date_range("2026-01-01", periods=4, freq="MS"))
    be = pd.Series([2.2, 2.3, 2.4, 2.5], index=pd.date_range("2026-01-01", periods=4, freq="MS"))

    linkage = evaluate_inflation_labor_linkage(cpi, wages, be)
    assert isinstance(linkage, InflationLaborLinkage)
    assert linkage.real_wage_growth < 0.0  # Nominal wages lagging inflation
    assert linkage.inflation_regime in {"Stagflationary", "Reflationary", "Goldilocks", "Disinflationary"}
    assert linkage.inflation_regime == "Stagflationary"


def test_all_four_macro_regimes():
    """Verify distinct economic conditions trigger all 4 macro regimes accurately."""
    # 1. Stagflationary: Rising inflation (0.5%), negative real wages (wages 0.1% vs cpi 0.5%)
    reg_stag = classify_macro_regime(cpi_mom=0.5, real_wage_growth=-0.4, be_zscore=1.5, vu_ratio=0.8)
    assert reg_stag == "Stagflationary"

    # 2. Reflationary: Rising inflation (0.4%), positive real wages, tight labor market (V/U=1.4 >= 1.0)
    reg_refl = classify_macro_regime(cpi_mom=0.4, real_wage_growth=0.2, be_zscore=1.0, vu_ratio=1.4)
    assert reg_refl == "Reflationary"

    # 3. Goldilocks: Low inflation (0.15%), positive real wages (wages 0.35% vs cpi 0.15%)
    reg_gold = classify_macro_regime(cpi_mom=0.15, real_wage_growth=0.2, be_zscore=-0.2, vu_ratio=1.2)
    assert reg_gold == "Goldilocks"

    # 4. Disinflationary: Decelerating/falling inflation (0.05%), falling breakevens
    reg_dis = classify_macro_regime(cpi_mom=0.05, real_wage_growth=0.0, be_zscore=-1.5, vu_ratio=0.7)
    assert reg_dis == "Disinflationary"


def test_vu_ratio_regime_impact():
    """Verify slack labor market (vu_ratio < 1.0) flags Stagflationary even if real wages are flat."""
    reg = classify_macro_regime(cpi_mom=0.35, real_wage_growth=0.0, be_zscore=0.8, vu_ratio=0.75)
    assert reg == "Stagflationary"


def test_beveridge_curve_ratio_and_zero_division():
    """Verify Beveridge ratio (V/U) calculation with defensive zero division guards."""
    dates = pd.date_range("2026-01-01", periods=3, freq="MS")
    cpi = pd.Series([0.2, 0.2, 0.2], index=dates)
    wages = pd.Series([0.3, 0.3, 0.3], index=dates)
    be = pd.Series([2.3, 2.3, 2.3], index=dates)

    # Valid JOLTS and Unemployment
    jolts = pd.Series([8500.0, 8700.0, 9000.0], index=dates)
    unemp = pd.Series([6000.0, 6000.0, 6000.0], index=dates)
    linkage = evaluate_inflation_labor_linkage(cpi, wages, be, jolts_series=jolts, unemp_series=unemp)
    assert linkage.beveridge_ratio_vu == pytest.approx(9000.0 / 6000.0)

    # Zero unemployed count guard
    unemp_zero = pd.Series([6000.0, 6000.0, 0.0], index=dates)
    link_zero = evaluate_inflation_labor_linkage(cpi, wages, be, jolts_series=jolts, unemp_series=unemp_zero)
    assert link_zero.beveridge_ratio_vu >= 1.0  # Safe fallback without raising ZeroDivisionError


def test_margin_compression_risk_ppi_pass_through():
    """Verify margin compression risk measures producer cost pass-through pressure."""
    dates = pd.date_range("2026-01-01", periods=3, freq="MS")
    cpi = pd.Series([0.2, 0.2, 0.2], index=dates)
    wages = pd.Series([0.3, 0.3, 0.3], index=dates)
    be = pd.Series([2.3, 2.3, 2.3], index=dates)

    # PPI rising at 0.6% MoM while CPI is only 0.2% -> Upstream margin squeeze of +0.4%
    ppi = pd.Series([0.4, 0.5, 0.6], index=dates)
    linkage = evaluate_inflation_labor_linkage(cpi, wages, be, ppi_series=ppi)
    assert linkage.margin_compression_risk == pytest.approx(0.6 - 0.2, abs=1e-5)


def test_consensus_dispersion_iqr_and_whisper_skew():
    """Verify consensus IQR and whisper skew accurately reflect dispersion."""
    dates = pd.date_range("2026-01-01", periods=3, freq="MS")
    cpi = pd.Series([0.2, 0.2, 0.2], index=dates)
    wages = pd.Series([0.3, 0.3, 0.3], index=dates)
    be = pd.Series([2.3, 2.3, 2.3], index=dates)

    # Consensus forecasts with Q25=160, Median=175, Q75=190 -> IQR=30
    consensus_dist = [150.0, 160.0, 170.0, 175.0, 180.0, 190.0, 205.0]
    # Whisper forecasts skewed higher (Median=185)
    whisper_dist = [170.0, 180.0, 185.0, 195.0, 210.0]

    linkage = evaluate_inflation_labor_linkage(
        cpi, wages, be,
        consensus_forecasts=consensus_dist,
        whisper_forecasts=whisper_dist,
    )
    assert linkage.consensus_dispersion_iqr > 0.0
    assert linkage.whisper_skew > 0.0  # Whisper distribution is higher than consensus median


def test_missing_consensus_distributions():
    """Verify IQR returns 0.0 without crashing when consensus distribution is omitted or singleton."""
    dates = pd.date_range("2026-01-01", periods=3, freq="MS")
    cpi = pd.Series([0.2, 0.2, 0.2], index=dates)
    wages = pd.Series([0.3, 0.3, 0.3], index=dates)
    be = pd.Series([2.3, 2.3, 2.3], index=dates)

    linkage_none = evaluate_inflation_labor_linkage(cpi, wages, be, consensus_forecasts=None)
    assert linkage_none.consensus_dispersion_iqr == 0.0

    linkage_single = evaluate_inflation_labor_linkage(cpi, wages, be, consensus_forecasts=[175.0])
    assert linkage_single.consensus_dispersion_iqr == 0.0


def test_empty_series_handling():
    """Verify evaluate_inflation_labor_linkage handles empty series gracefully without IndexError."""
    empty_s = pd.Series(dtype=float)
    valid_s = pd.Series([0.2, 0.3], index=pd.date_range("2026-01-01", periods=2, freq="MS"))

    linkage = evaluate_inflation_labor_linkage(empty_s, valid_s, valid_s)
    assert np.isnan(linkage.real_wage_growth)
    assert np.isnan(linkage.wage_push_inflation_pressure)
    assert np.isnan(linkage.margin_compression_risk)
    assert np.isnan(linkage.breakeven_momentum_zscore)
    assert linkage.inflation_regime == "Disinflationary"


def test_cleveland_fed_nowcast_integration():
    """Verify Cleveland Fed inflation nowcast value is correctly populated."""
    dates = pd.date_range("2026-01-01", periods=3, freq="MS")
    cpi = pd.Series([0.2, 0.2, 0.2], index=dates)
    wages = pd.Series([0.3, 0.3, 0.3], index=dates)
    be = pd.Series([2.3, 2.3, 2.3], index=dates)

    linkage = evaluate_inflation_labor_linkage(cpi, wages, be, cleveland_fed_cpi=0.32)
    assert linkage.cleveland_fed_nowcast_cpi_mom == 0.32
