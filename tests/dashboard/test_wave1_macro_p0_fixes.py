# -*- coding: utf-8 -*-
"""Regression tests for Wave 1 P0 Macro Data Integrity, Math & Sign Fixes."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import pytest

from src.data.access.types import DataResult, DataStatus

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_public_market_transforms_fred_cpi_levels_to_yoy_pct():
    from src.data.access.providers.public_market import _transform_fred_series_if_needed

    dates = pd.date_range("2025-01-01", periods=15, freq="MS")
    # ~3% annual inflation on ~320 index level
    vals = np.linspace(320.0, 329.6, 15)
    raw = pd.DataFrame({"date": dates.strftime("%Y-%m-%d"), "value": vals})
    out = _transform_fred_series_if_needed("CPI YOY INDEX", raw)
    assert len(out) == 3
    assert out["value"].between(0.0, 10.0).all()

    out_core = _transform_fred_series_if_needed("CPI XYOY INDEX", raw)
    assert len(out_core) == 3
    assert out_core["value"].between(0.0, 10.0).all()

    # Already-percentage series stays untouched
    pct_df = pd.DataFrame({"date": ["2026-10-31", "2026-11-30"], "value": [2.7, 2.9]})
    assert _transform_fred_series_if_needed("CPI XYOY INDEX", pct_df)["value"].tolist() == [2.7, 2.9]


def test_taylor_overlay_preserves_macro_as_of_and_cb_policy_unifies_us_taylor():
    from src.risk import cb_policy_monitor, taylor_rule_engine

    base_df = pd.DataFrame([{
        "country_code": "US",
        "report_date": pd.Timestamp("2026-11-30"),
        "inflation": 3.80,
        "output_gap": 0.40,
        "policy_rate": 4.125,
        "source": "DAO_BBG",
    }])
    eng = taylor_rule_engine.TaylorRuleEngine(data_access=MagicMock())
    captured_kwargs: dict = {}

    def _fake_overrides(da, **kw):
        captured_kwargs.update(kw)
        return {"US": (4.14, date(2026, 12, 30))}

    with patch.object(taylor_rule_engine, "get_live_policy_rate_overrides", side_effect=_fake_overrides):
        over = eng._apply_live_policy_overlays(base_df)

    assert captured_kwargs.get("allow_ingest") is False
    assert pd.Timestamp(over.iloc[0]["report_date"]).date() == date(2026, 11, 30)
    assert pd.Timestamp(over.iloc[0]["rate_as_of"]).date() == date(2026, 12, 30)
    assert float(over.iloc[0]["policy_rate"]) == pytest.approx(4.14)

    # _compute_live_taylor_rule delegates to TaylorRuleEngine (no 4.59 vs 6.15 split-brain)
    stub_tr = MagicMock()
    stub_tr.compute_taylor_rate.return_value = {"taylor_rate": 6.15, "output_gap": 0.40, "inflation": 3.80}
    with patch.object(taylor_rule_engine, "TaylorRuleEngine", return_value=stub_tr):
        res = cb_policy_monitor._compute_live_taylor_rule(unemployment_fallback=4.0)
    assert res["taylor_rule_estimate"] == pytest.approx(6.15)
    assert res["output_gap"] == pytest.approx(0.40)


def test_funding_stress_usd_sign_inversion_and_fx_carry_expansion():
    from src.analytics.engines.fx_carry_engine import FXCarryEngine
    from src.risk import funding_stress_composite as fsc

    # Positive carry_zscore on EURUSD (quote USD) => Short USD carry; on USDJPY => Long USD carry
    assert fsc._usd_signed_z("EURUSD", 1.5) == pytest.approx(-1.5)
    assert fsc._usd_signed_z("GBPUSD", 1.0) == pytest.approx(-1.0)
    assert fsc._usd_signed_z("AUDUSD", -0.8) == pytest.approx(0.8)
    assert fsc._usd_signed_z("USDJPY", 1.5) == pytest.approx(1.5)

    pivot = pd.DataFrame(
        {"EURUSD": [1.5, 1.5], "USDJPY": [1.5, 1.5]},
        index=pd.to_datetime(["2026-12-29", "2026-12-30"]),
    )
    comp = fsc.compute_composite_stress(pivot)
    assert float(comp.iloc[-1]["avg_carry_z"]) == pytest.approx(0.0)
    assert int(comp.iloc[-1]["n_long_usd"]) == 1
    assert int(comp.iloc[-1]["n_short_usd"]) == 1

    with patch.object(fsc, "fetch_carry_stress_history", return_value=pivot):
        ps = fsc.get_latest_pair_stress().set_index("pair")
    assert ps.loc["EURUSD", "direction"] == "Short USD carry"
    assert ps.loc["USDJPY", "direction"] == "Long USD carry"

    for p in ("USDTWD", "USDIDR", "USDPHP", "USDMYR", "USDMXN", "USDZAR"):
        assert p in FXCarryEngine.PAIRS

    # Verify TradeIdeaFunnelEngine.build_fx_carry_candidates formats NaN basis_zscore as N/A (no NameError / +nan)
    from src.analytics.engines.trade_idea_funnel_engine import TradeIdeaFunnelEngine
    sample_carry = pd.DataFrame([{
        "pair": "USDCHF", "carry_bps": 457.5, "carry_zscore": 1.9, "fwd_zscore": -2.1, "basis_zscore": float("nan"),
    }])
    built = TradeIdeaFunnelEngine.build_fx_carry_candidates(sample_carry)
    assert len(built) == 1
    assert "Basis Z N/A" in built.iloc[0]["Evidence"]
    assert "nan" not in built.iloc[0]["Evidence"].lower()


def test_nfp_feature_masks_unreleased_nan_and_uses_oos_ci():
    from src.analytics.engines.nfp_feature_engine import NFPFeatureTransformer
    from src.analytics.engines.nfp_predictor_engine import NFPPredictorModel

    idx = pd.date_range("2025-01-01", periods=14, freq="MS")
    vals = [10.0, 12.0, 11.0, 13.0, 15.0, 14.0, 16.0, 12.0, 11.0, 14.0, 15.0, 13.0, 12.0, np.nan]
    s = pd.Series(vals, index=idx)
    z = NFPFeatureTransformer()._causal_zscore(s)
    assert float(z.iloc[-1]) == 0.0

    # OOS residuals override narrow in-sample residuals
    rng = np.random.default_rng(1)
    X_tr = pd.DataFrame({"a": rng.normal(size=30), "b": rng.normal(size=30)}, index=pd.date_range("2023-01-01", periods=30, freq="MS"))
    y_tr = pd.Series(150.0 + 10.0 * X_tr["a"], index=X_tr.index)
    model = NFPPredictorModel(model_type="elastic_net").fit(X_tr, y_tr)
    X_new = pd.DataFrame({"a": [0.5], "b": [0.0]}, index=[pd.Timestamp("2025-07-01")])
    pred_in = model.predict(X_new)
    wide_oos = np.array([-180.0, -120.0, -60.0, 0.0, 60.0, 120.0, 180.0])
    pred_oos = model.predict(X_new, oos_residuals=wide_oos)
    assert (pred_oos.ci_80_upper - pred_oos.ci_80_lower) > (pred_in.ci_80_upper - pred_in.ci_80_lower) * 2.0


def test_positioning_gamma_formula_dispatcher_cftc_and_table_name():
    from src.data.access.dispatcher import ingestion_dispatcher

    assert ingestion_dispatcher.is_registered("free.cftc_cot.latest") is True
    assert ingestion_dispatcher.is_registered("free.cftc_cot.history") is True

    canon_src = (REPO_ROOT / "src/data/access/canonical_sources.py").read_text(encoding="utf-8")
    assert "FROM free_cftc_cot" not in canon_src
    assert "FROM cftc_cot_reports" in canon_src

    pos_src = (REPO_ROOT / "src/risk/positioning_engine.py").read_text(encoding="utf-8")
    assert pos_src.count("def get_commodity_positioning(") == 1
    assert 'combined["oi"] / (combined["vol"].clip(lower=0.01) * np.sqrt(T))' in pos_src
    assert 'combined["oi"] * combined["spot"] ** 2' not in pos_src
    assert "IMM Polarity" in pos_src


def test_fxvol_diff_aligns_iv_and_hv_dates():
    from src.analytics.engines.fxvol_engine import FxVolEngine

    idx_iv = pd.to_datetime(["2026-12-28", "2026-12-29", "2026-12-30"])
    idx_hv = pd.to_datetime(["2026-12-28", "2026-12-29"])
    imp_df = pd.DataFrame({"EURUSD": [6.50, 6.88, 9.99]}, index=idx_iv)
    hist_df = pd.DataFrame({"EURUSD": [6.00, 6.12]}, index=idx_hv)
    out = FxVolEngine.build_mon_dataframe(imp_df, hist_df, ["EURUSD"], 1)
    assert len(out) == 1
    row = out.iloc[0]
    assert row["Implied V1M"] == pytest.approx(6.88)
    assert row["Hist V1M"] == pytest.approx(6.12)
    assert row["Diff (IV-HV)"] == pytest.approx(0.76)


def test_macro_surprise_no_cn_ffill_oldest_dislocation_and_time_decay():
    from src.risk import macro_surprise_monitor as msm

    class _FakeDAO:
        class datasets:
            @staticmethod
            def load(dataset_id, *, filters):
                return DataResult(
                    data=pd.DataFrame([
                        {"indicator_code": "CN_CORE_CPI_YOY", "report_date": "2026-04-30", "metric_value": 0.4},
                        {"indicator_code": "CN_CORE_CPI_YOY", "report_date": "2026-05-31", "metric_value": 0.6},
                        {"indicator_code": "CN_PPI_RM_YOY", "report_date": "2026-09-30", "metric_value": 6.1},
                        {"indicator_code": "CN_PPI_RM_YOY", "report_date": "2026-10-31", "metric_value": 7.4},
                    ]),
                    status=DataStatus.VALID,
                )

    with patch.object(msm, "dao", _FakeDAO()):
        cn_df = msm.fetch_chinese_macro_momentum(lookback_days=1095)
    cpi_row = cn_df[cn_df["sub_component"] == "Core CPI (ex Food & Energy YoY%)"].iloc[0]
    ppi_row = cn_df[cn_df["sub_component"] == "Industrial Input Prices (PPIRM YoY%)"].iloc[0]
    assert cpi_row["as_of_date"] == "2026-05-31"
    assert float(cpi_row["monthly_change"]) == pytest.approx(0.2)
    assert ppi_row["as_of_date"] == "2026-10-31"
    assert float(ppi_row["monthly_change"]) == pytest.approx(1.3)

    dis = msm.compute_china_cpi_ppi_dislocation(cn_df)
    assert dis["as_of_date"] == "2026-05-31"
    assert dis["date_gap_days"] == (date(2026, 10, 31) - date(2026, 5, 31)).days

    fresh_dt = date.today().isoformat()
    old_dt = (date.today() - timedelta(days=120)).isoformat()
    w_fresh, w_old = msm._compute_time_decay_weights(
        [pd.DataFrame({"as_of_date": [fresh_dt]}), pd.DataFrame({"as_of_date": [old_dt]})],
        half_life_days=60,
    )
    assert w_fresh > w_old * 3.5
    assert pytest.approx(w_fresh + w_old) == 1.0
