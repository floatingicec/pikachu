# -*- coding: utf-8 -*-
"""Institutional verification tests for the orthogonal Howard Marks-style Cycle Map."""
from __future__ import annotations

import inspect
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from src.analytics.engines.macro_monitor_engine import MacroMonitorEngine
from src.data.cycle_map_inputs import load_cycle_map_orthogonal_inputs

EXPECTED_CYCLES = {
    "Business Cycle",
    "Credit Cycle",
    "Liquidity Cycle",
    "Policy Cycle",
    "Valuation Cycle",
    "Risk Appetite Cycle",
    "Capital Markets Cycle",
}


def _make_synthetic_orthogonal_inputs(n_days: int = 320) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Construct deterministic multi-pillar macro, rates, credit, liquidity, vol, and breadth inputs."""
    idx = pd.bdate_range("2025-09-01", periods=n_days)
    t = np.linspace(0.0, 4.0 * np.pi, n_days)

    fci_df = pd.DataFrame(
        {
            "FCI": 0.1 * np.sin(t),
            "Short_Rates_Contrib": 0.05 * np.cos(t),
            "Long_Rates_Contrib": 0.05 * np.sin(t),
            "Credit_Contrib": 0.04 * np.cos(t),
            "Equity_Contrib": -0.05 * np.sin(t),
            "FX_Contrib": 0.03 * np.sin(t),
        },
        index=idx,
    )
    regime_df = pd.DataFrame(
        {
            "Recovery": np.full(n_days, 0.15),
            "Expansion": np.full(n_days, 0.55),
            "Slowdown": np.full(n_days, 0.20),
            "Contraction": np.full(n_days, 0.10),
            "Dominant_Regime": ["Expansion"] * n_days,
        },
        index=idx,
    )
    ff_df = pd.DataFrame(
        {
            "Contract": ["FF1 Comdty", "FF2 Comdty", "FF3 Comdty", "FF6 Comdty"],
            "Implied Rate": [4.50, 4.40, 4.25, 4.00],
        }
    )

    spx = 5200.0 + 180.0 * np.sin(0.5 * t) + np.linspace(0.0, 120.0, n_days)
    country_mkt = pd.DataFrame(
        {
            "SPX Index": spx,
            "SHCOMP Index": 3200.0 + 80.0 * np.cos(0.5 * t),
            "RSP US Equity": 170.0 + 5.0 * np.sin(0.5 * t) + np.linspace(0.0, 4.0, n_days),
            "IWM US Equity": 210.0 + 7.0 * np.sin(0.5 * t) + np.linspace(0.0, 5.0, n_days),
            "T10Y3M": 0.35 + 0.25 * np.sin(t),
            "T10Y2Y": 0.20 + 0.15 * np.sin(t),
            "ICSA": 220_000.0 + 12_000.0 * np.cos(t),
            "PAYEMS": 158_000.0 + np.linspace(0.0, 450.0, n_days),
            "INDPRO": 102.5 + 0.8 * np.sin(0.3 * t),
            "HG1 Comdty": 440.0 + 18.0 * np.sin(0.7 * t),
            "XAU Curncy": 2650.0 + 60.0 * np.cos(0.4 * t),
            "DFII10": 1.95 + 0.25 * np.cos(t),
            "EFFR": 4.33 + 0.15 * np.sin(0.2 * t),
            "BAMLH0A0HYM2": 3.40 + 0.45 * np.cos(t),
            "BAMLC0A0CM": 0.95 + 0.12 * np.cos(t),
            "DRTSCILM": 4.0 + 6.0 * np.sin(0.3 * t),
            "NFCICREDIT": -0.25 + 0.18 * np.cos(t),
            "NFCI": -0.35 + 0.15 * np.cos(t),
            "NFCILEVERAGE": -0.15 + 0.12 * np.sin(t),
            "NFCIRISK": -0.30 + 0.14 * np.cos(t),
            "WALCL": 6_900_000.0 + 80_000.0 * np.sin(0.4 * t),
            "WTREGEN": 750_000.0 + 40_000.0 * np.cos(0.4 * t),
            "RRPONTSYD": 220.0 + 50.0 * np.cos(0.5 * t),
            "DXY Curncy": 104.0 + 1.8 * np.sin(0.6 * t),
            "VIX Index": 15.5 + 2.5 * np.cos(t),
            "VIX3M Index": 17.5 + 1.8 * np.cos(t),
            "MOVE Index": 95.0 + 8.0 * np.sin(t),
            "EURUSDV1M Curncy": 7.2 + 0.6 * np.cos(t),
            "USDJPYV1M Curncy": 9.4 + 0.9 * np.sin(t),
            "MORTGAGE30US": 6.65 + 0.25 * np.cos(t),
            "HYG US Equity": 78.5 + 1.1 * np.sin(t),
            "LQD US Equity": 108.5 + 0.9 * np.cos(t),
        },
        index=idx,
    )
    return fci_df, regime_df, ff_df, country_mkt


def _score_by_cycle(res: dict[str, pd.DataFrame]) -> dict[str, float]:
    s = res["summary"]
    return {str(r["Cycle"]): float(r["Score"]) for _, r in s.iterrows()}


def test_us_valuation_sign_monotonicity_enriched_and_fci_fallback() -> None:
    """Higher SPX, tighter HY OAS, or higher DFII10 must strictly lower Valuation Cycle score."""
    fci_df, regime_df, ff_df, mkt = _make_synthetic_orthogonal_inputs()

    # 1. Enriched orthogonal mode: SPX higher -> lower Valuation
    mkt_low_spx = mkt.copy()
    mkt_high_spx = mkt.copy()
    mkt_low_spx.iloc[-20:, mkt_low_spx.columns.get_loc("SPX Index")] *= 0.82
    mkt_high_spx.iloc[-20:, mkt_high_spx.columns.get_loc("SPX Index")] *= 1.25
    val_low_spx = _score_by_cycle(MacroMonitorEngine.build_cycle_map(fci_df, regime_df, ff_df, "US", mkt_low_spx))["Valuation Cycle"]
    val_high_spx = _score_by_cycle(MacroMonitorEngine.build_cycle_map(fci_df, regime_df, ff_df, "US", mkt_high_spx))["Valuation Cycle"]
    assert val_high_spx < val_low_spx

    # 2. Enriched mode: tighter HY OAS -> lower (more expensive) Valuation
    mkt_wide_oas = mkt.copy()
    mkt_tight_oas = mkt.copy()
    mkt_wide_oas.iloc[-20:, mkt_wide_oas.columns.get_loc("BAMLH0A0HYM2")] += 1.50
    mkt_tight_oas.iloc[-20:, mkt_tight_oas.columns.get_loc("BAMLH0A0HYM2")] -= 1.20
    val_wide_oas = _score_by_cycle(MacroMonitorEngine.build_cycle_map(fci_df, regime_df, ff_df, "US", mkt_wide_oas))["Valuation Cycle"]
    val_tight_oas = _score_by_cycle(MacroMonitorEngine.build_cycle_map(fci_df, regime_df, ff_df, "US", mkt_tight_oas))["Valuation Cycle"]
    assert val_tight_oas < val_wide_oas

    # 3. Enriched mode: higher real yield (DFII10) -> lower Valuation
    mkt_low_ry = mkt.copy()
    mkt_high_ry = mkt.copy()
    mkt_low_ry.iloc[-20:, mkt_low_ry.columns.get_loc("DFII10")] -= 0.80
    mkt_high_ry.iloc[-20:, mkt_high_ry.columns.get_loc("DFII10")] += 0.80
    val_low_ry = _score_by_cycle(MacroMonitorEngine.build_cycle_map(fci_df, regime_df, ff_df, "US", mkt_low_ry))["Valuation Cycle"]
    val_high_ry = _score_by_cycle(MacroMonitorEngine.build_cycle_map(fci_df, regime_df, ff_df, "US", mkt_high_ry))["Valuation Cycle"]
    assert val_high_ry < val_low_ry

    # 4. FCI-only fallback: more negative Equity_Contrib (higher SPX) -> lower Valuation
    idx = pd.date_range("2026-01-01", periods=5, freq="D")
    fci_low_spx = pd.DataFrame({"FCI": [0.0]*5, "Equity_Contrib": [0.4]*5, "Long_Rates_Contrib": [0.0]*5}, index=idx)
    fci_high_spx = pd.DataFrame({"FCI": [0.0]*5, "Equity_Contrib": [-0.6]*5, "Long_Rates_Contrib": [0.3]*5}, index=idx)
    reg = pd.DataFrame(
        {
            "Recovery": [0.1] * 5,
            "Expansion": [0.5] * 5,
            "Slowdown": [0.2] * 5,
            "Contraction": [0.2] * 5,
            "Dominant_Regime": ["Expansion"] * 5,
        },
        index=idx,
    )
    v_fb_low = _score_by_cycle(MacroMonitorEngine.build_cycle_map(fci_low_spx, reg, None, "US", None))["Valuation Cycle"]
    v_fb_high = _score_by_cycle(MacroMonitorEngine.build_cycle_map(fci_high_spx, reg, None, "US", None))["Valuation Cycle"]
    assert v_fb_high < v_fb_low


def test_spx_perturbation_orthogonality_deconcentration() -> None:
    """Perturbing SPX Index alone causes 0.0 change in Policy/Credit/Liquidity and <=0.25 in Business."""
    fci_df, regime_df, ff_df, mkt_base = _make_synthetic_orthogonal_inputs()
    mkt_shock = mkt_base.copy()
    mkt_shock.iloc[-15:, mkt_shock.columns.get_loc("SPX Index")] *= 1.25

    base_scores = _score_by_cycle(MacroMonitorEngine.build_cycle_map(fci_df, regime_df, ff_df, "US", mkt_base))
    shock_scores = _score_by_cycle(MacroMonitorEngine.build_cycle_map(fci_df, regime_df, ff_df, "US", mkt_shock))

    for isolated_cycle in ("Policy Cycle", "Credit Cycle", "Liquidity Cycle"):
        assert shock_scores[isolated_cycle] == pytest.approx(base_scores[isolated_cycle], abs=1e-12)
    assert abs(shock_scores["Business Cycle"] - base_scores["Business Cycle"]) <= 0.25
    assert shock_scores["Valuation Cycle"] < base_scores["Valuation Cycle"]


def test_truthful_key_evidence_confidence_and_china_proxy_preservation() -> None:
    """Key Evidence & Confidence must accurately reflect active orthogonal inputs and preserve China proxy fallback."""
    fci_df, regime_df, ff_df, mkt = _make_synthetic_orthogonal_inputs()

    # Enriched US mode -> High confidence & no SPX attribution in Policy/Credit/Liquidity
    us_res = MacroMonitorEngine.build_cycle_map(fci_df, regime_df, ff_df, "US", mkt)["summary"]
    assert (us_res["Confidence"] == "High").all()
    for cyc in ("Policy Cycle", "Credit Cycle", "Liquidity Cycle"):
        ev = str(us_res.loc[us_res["Cycle"] == cyc, "Key Evidence"].iloc[0])
        assert "SPX Index" not in ev
    assert "FF curve" in str(us_res.loc[us_res["Cycle"] == "Policy Cycle", "Key Evidence"].iloc[0])
    assert "SLOOS" in str(us_res.loc[us_res["Cycle"] == "Credit Cycle", "Key Evidence"].iloc[0])
    assert "Fed Net Liq" in str(us_res.loc[us_res["Cycle"] == "Liquidity Cycle", "Key Evidence"].iloc[0])

    # Non-US with country_market_df=None -> preserves China proxy & Low FCI-fallback confidence
    cn_fallback = MacroMonitorEngine.build_cycle_map(fci_df, regime_df, None, "CN", None)["summary"]
    assert "China proxy" in str(cn_fallback.loc[cn_fallback["Cycle"] == "Policy Cycle", "Key Evidence"].iloc[0])
    assert str(cn_fallback.loc[cn_fallback["Cycle"] == "Policy Cycle", "Confidence"].iloc[0]) == "Low"
    assert str(cn_fallback.loc[cn_fallback["Cycle"] == "Credit Cycle", "Confidence"].iloc[0]) == "Low"

    # Non-US with local rates/FX -> truthful CN inputs, zero equity vol
    cn_mkt = mkt.copy()
    cn_mkt["ir_2y"] = np.linspace(1.5, 1.2, len(mkt))
    cn_mkt["ir_10y"] = np.linspace(2.0, 1.6, len(mkt))
    cn_mkt["CNH3M Curncy"] = np.linspace(-350.0, -400.0, len(mkt))
    cn_mkt["USDCNH Curncy"] = np.linspace(7.20, 7.25, len(mkt))
    cn_res = MacroMonitorEngine.build_cycle_map(fci_df, regime_df, None, "CN", cn_mkt)["summary"]
    cn_pol_ev = str(cn_res.loc[cn_res["Cycle"] == "Policy Cycle", "Key Evidence"].iloc[0])
    assert "CN 2Y" in cn_pol_ev
    assert "SPX Index" not in cn_pol_ev


def test_api_signature_schema_bounds_and_offline_lkg_loader() -> None:
    """Verify exact 5-param signature, schema/bounds, and non-blocking offline LKG FRED fallback."""
    sig = inspect.signature(MacroMonitorEngine.build_cycle_map)
    assert list(sig.parameters.keys()) == [
        "fci_df",
        "regime_df",
        "ff_df",
        "country_code",
        "country_market_df",
    ]

    fci_df, regime_df, ff_df, mkt = _make_synthetic_orthogonal_inputs()
    res = MacroMonitorEngine.build_cycle_map(fci_df, regime_df, ff_df, "US", mkt)
    summary = res["summary"]
    assert list(summary.columns) == MacroMonitorEngine.CYCLE_SUMMARY_COLUMNS
    assert set(summary["Cycle"]) == EXPECTED_CYCLES
    assert (summary["Score"] >= -2.0).all() and (summary["Score"] <= 2.0).all()

    # Offline stub DAO (no live DB or HTTP): must still load cached FRED LKG parquets cleanly
    offline_dao = SimpleNamespace(
        market=SimpleNamespace(ensure_history=lambda *a, **k: SimpleNamespace(data=None)),
    )
    df_lkg = load_cycle_map_orthogonal_inputs(365, "US", data_access=offline_dao)
    assert isinstance(df_lkg, pd.DataFrame)
    assert not df_lkg.empty
    assert {"NFCI", "BAMLH0A0HYM2", "DFII10"}.intersection(set(df_lkg.columns))
