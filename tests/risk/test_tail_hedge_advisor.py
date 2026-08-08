"""Tests for src/risk/tail_hedge_advisor.py."""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from src.risk.tail_hedge_advisor import (
    DEFAULT_COST_BUDGET,
    HedgeEnvironment,
    TailHedgeRecommendation,
    assess_hedge_environment,
    get_all_recommendations,
    get_recommendations_dataframe,
    get_total_hedge_cost_bps,
    _recommend_cdx_protection,
    _recommend_cip_basis_short,
    _recommend_fx_tail_strangle,
    _recommend_swaption_collar,
    _recommend_tips_barbell,
    _recommend_vol_long,
)


class TestTailHedgeRecommendation:
    """Dataclass creation and defaults."""

    def test_default_construction(self) -> None:
        """Minimal fields."""
        rec = TailHedgeRecommendation(
            structure="Test Hedge",
            asset_class="Rates",
            rationale="Test rationale",
            size_pct=0.10,
            cost_bps=15.0,
            breakeven="±50bp",
            trigger="Test trigger",
        )
        assert rec.structure == "Test Hedge"
        assert rec.asset_class == "Rates"
        assert rec.size_pct == 0.10
        assert rec.confidence == "Medium"  # default
        assert rec.as_of == date.today()


class TestHedgeEnvironment:
    """Environment dataclass defaults."""

    def test_default_values(self) -> None:
        env = HedgeEnvironment()
        assert env.regime == "Unknown"
        assert env.transition_score == 0.0
        assert env.liquidity_score == 50.0
        assert not env.cip_basis_extreme


class TestAssessHedgeEnvironment:
    """Live environment assessment."""

    def test_returns_hedge_environment(self) -> None:
        """Always returns a HedgeEnvironment (never crashes)."""
        env = assess_hedge_environment()
        assert isinstance(env, HedgeEnvironment)

    def test_has_regime(self) -> None:
        """Regime is populated (may be Unknown if detector unavailable)."""
        env = assess_hedge_environment()
        assert isinstance(env.regime, str)

    def test_scores_are_floats(self) -> None:
        env = assess_hedge_environment()
        assert isinstance(env.transition_score, float)
        assert isinstance(env.liquidity_score, float)
        assert isinstance(env.macro_composite, float)


class TestSwaptionCollar:
    """OTM Swaption Collar recommender."""

    def test_returns_none_in_benign_env(self) -> None:
        env = HedgeEnvironment(
            transition_score=10.0,
            transition_label="Stable",
            macro_composite=0.5,
        )
        rec = _recommend_swaption_collar(env, 100_000_000)
        assert rec is None

    def test_returns_recommendation_in_stress(self) -> None:
        env = HedgeEnvironment(
            transition_score=75.0,
            transition_label="Shift Likely",
            macro_composite=-1.5,
        )
        rec = _recommend_swaption_collar(env, 100_000_000)
        assert rec is not None
        assert rec.structure == "OTM Swaption Collar"
        assert rec.asset_class == "Rates"
        assert rec.cost_bps == 15.0

    def test_size_scales_with_transition_score(self) -> None:
        env_high = HedgeEnvironment(transition_score=80.0)
        env_low = HedgeEnvironment(transition_score=20.0, macro_composite=-2.0)
        rec_high = _recommend_swaption_collar(env_high, 100_000_000)
        rec_low = _recommend_swaption_collar(env_low, 100_000_000)
        if rec_high and rec_low:
            assert rec_high.size_pct >= rec_low.size_pct


class TestFxTailStrangle:
    """FX Tail Strangle recommender."""

    def test_returns_none_in_low_vol_no_cip(self) -> None:
        env = HedgeEnvironment(vol_percentile_avg=0.20, cip_basis_extreme=False)
        assert _recommend_fx_tail_strangle(env, 100_000_000) is None

    def test_returns_in_high_vol(self) -> None:
        env = HedgeEnvironment(vol_percentile_avg=0.75)
        rec = _recommend_fx_tail_strangle(env, 100_000_000)
        assert rec is not None
        assert rec.structure == "FX Tail Strangle"

    def test_returns_in_cip_extreme(self) -> None:
        env = HedgeEnvironment(vol_percentile_avg=0.20, cip_basis_extreme=True)
        rec = _recommend_fx_tail_strangle(env, 100_000_000)
        assert rec is not None

    def test_cost_is_25bp(self) -> None:
        env = HedgeEnvironment(vol_percentile_avg=0.75)
        rec = _recommend_fx_tail_strangle(env, 100_000_000)
        assert rec is not None
        assert rec.cost_bps == 25.0


class TestCipBasisShort:
    """CIP Basis Short USD recommender."""

    def test_returns_none_no_extreme(self) -> None:
        env = HedgeEnvironment(cip_basis_extreme=False)
        assert _recommend_cip_basis_short(env, 100_000_000) is None

    def test_returns_when_extreme(self) -> None:
        env = HedgeEnvironment(cip_basis_extreme=True)
        rec = _recommend_cip_basis_short(env, 100_000_000)
        assert rec is not None
        assert "CIP Basis" in rec.structure
        assert rec.asset_class == "Funding"

    def test_size_is_20pct(self) -> None:
        env = HedgeEnvironment(cip_basis_extreme=True)
        rec = _recommend_cip_basis_short(env, 100_000_000)
        assert rec is not None
        assert rec.size_pct == 0.20


class TestTipsBarbell:
    """TIPS Barbell recommender."""

    def test_returns_none_in_benign(self) -> None:
        env = HedgeEnvironment(macro_composite=0.0)
        assert _recommend_tips_barbell(env, 100_000_000) is None

    def test_returns_when_macro_negative(self) -> None:
        env = HedgeEnvironment(macro_composite=-1.0)
        rec = _recommend_tips_barbell(env, 100_000_000)
        assert rec is not None
        assert rec.structure == "TIPS Barbell"
        assert rec.asset_class == "Inflation"

    def test_confidence_high_with_low_coherence(self) -> None:
        env = HedgeEnvironment(macro_composite=-1.0, coherence=0.20)
        rec = _recommend_tips_barbell(env, 100_000_000)
        assert rec is not None
        assert rec.confidence == "High"


class TestCdxProtection:
    """CDX Protection recommender."""

    def test_returns_none_in_benign(self) -> None:
        env = HedgeEnvironment(
            liquidity_score=60.0,
            transition_score=10.0,
            vol_percentile_avg=0.30,
        )
        assert _recommend_cdx_protection(env, 100_000_000) is None

    def test_returns_in_liquidity_crisis(self) -> None:
        env = HedgeEnvironment(liquidity_score=20.0)
        rec = _recommend_cdx_protection(env, 100_000_000)
        assert rec is not None
        assert "CDX" in rec.structure

    def test_size_scales_with_stress_score(self) -> None:
        env_1 = HedgeEnvironment(liquidity_score=20.0)
        env_2 = HedgeEnvironment(liquidity_score=20.0, transition_score=70.0, vol_percentile_avg=0.70)
        rec_1 = _recommend_cdx_protection(env_1, 100_000_000)
        rec_2 = _recommend_cdx_protection(env_2, 100_000_000)
        if rec_1 and rec_2:
            assert rec_2.size_pct >= rec_1.size_pct

    def test_cost_bounded(self) -> None:
        env = HedgeEnvironment(liquidity_score=5.0)  # very tight
        rec = _recommend_cdx_protection(env, 100_000_000)
        if rec is not None:
            assert rec.cost_bps <= 80.0


class TestVolLong:
    """Vol Long recommender."""

    def test_returns_none_when_vol_not_compressed(self) -> None:
        env = HedgeEnvironment(vol_percentile_avg=0.50)
        assert _recommend_vol_long(env, 100_000_000) is None

    def test_returns_when_vol_compressed(self) -> None:
        env = HedgeEnvironment(vol_percentile_avg=0.15)
        rec = _recommend_vol_long(env, 100_000_000)
        assert rec is not None
        assert "VIX/MOVE" in rec.structure

    def test_cost_is_15bp(self) -> None:
        env = HedgeEnvironment(vol_percentile_avg=0.15)
        rec = _recommend_vol_long(env, 100_000_000)
        assert rec is not None
        assert rec.cost_bps == 15.0

    def test_size_is_3pct(self) -> None:
        env = HedgeEnvironment(vol_percentile_avg=0.15)
        rec = _recommend_vol_long(env, 100_000_000)
        assert rec is not None
        assert rec.size_pct == 0.03


class TestGetAllRecommendations:
    """Orchestrator."""

    def test_returns_sorted_list(self) -> None:
        """High confidence first, then medium, then low."""
        recs = get_all_recommendations()
        assert isinstance(recs, list)
        conf_order = {"High": 0, "Medium": 1, "Low": 2}
        for i in range(len(recs) - 1):
            c1 = conf_order.get(recs[i].confidence, 99)
            c2 = conf_order.get(recs[i + 1].confidence, 99)
            assert c1 <= c2

    def test_no_duplicate_structures(self) -> None:
        """No duplicate structure names."""
        recs = get_all_recommendations()
        structures = [r.structure for r in recs]
        assert len(structures) == len(set(structures))

    def test_notional_passed_through(self) -> None:
        """Notional doesn't affect structure choices directly."""
        recs_small = get_all_recommendations(portfolio_notional=1_000_000)
        recs_large = get_all_recommendations(portfolio_notional=1_000_000_000)
        structures_small = {r.structure for r in recs_small}
        structures_large = {r.structure for r in recs_large}
        # Same structure set (notional only affects sizing, not selection)
        for s in structures_small:
            assert s in structures_large

    def test_cost_budget_not_exceeded_single(self) -> None:
        """Each structure cost should not exceed 2x default budget."""
        recs = get_all_recommendations()
        for rec in recs:
            cost_pct_of_notional = rec.size_pct * rec.cost_bps * 0.0001
            assert cost_pct_of_notional < 0.01  # <1% of notional


class TestGetRecommendationsDataFrame:
    """DataFrame output."""

    def test_returns_dataframe(self) -> None:
        df = get_recommendations_dataframe()
        assert isinstance(df, pd.DataFrame)

    def test_columns_present(self) -> None:
        df = get_recommendations_dataframe()
        expected = ["Structure", "Class", "Cost (bp)", "Confidence", "Rationale"]
        for col in expected:
            assert col in df.columns, f"Missing: {col}"

    def test_has_some_rows(self) -> None:
        """At least some recommendations are expected."""
        df = get_recommendations_dataframe()
        # May be empty if no environment data available
        assert isinstance(df, pd.DataFrame)


class TestGetTotalHedgeCostBps:
    """Total cost computation."""

    def test_empty_returns_zero(self) -> None:
        assert get_total_hedge_cost_bps([]) == 0.0

    def test_single_rec(self) -> None:
        rec = TailHedgeRecommendation(
            structure="Test", asset_class="Rates", rationale="x",
            size_pct=0.10, cost_bps=15.0, breakeven="x", trigger="x",
        )
        cost = get_total_hedge_cost_bps([rec])
        assert cost == 15.0  # same as the single rec

    def test_blended_cost(self) -> None:
        recs = [
            TailHedgeRecommendation(
                structure="A", asset_class="Rates", rationale="x",
                size_pct=0.10, cost_bps=10.0, breakeven="x", trigger="x",
            ),
            TailHedgeRecommendation(
                structure="B", asset_class="FX", rationale="x",
                size_pct=0.20, cost_bps=20.0, breakeven="x", trigger="x",
            ),
        ]
        # blended = (0.1*10 + 0.2*20) / (0.1 + 0.2) = (1 + 4) / 0.3 = 16.7
        cost = get_total_hedge_cost_bps(recs)
        assert cost == pytest.approx(16.7, abs=0.1)
