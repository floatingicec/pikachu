# -*- coding: utf-8 -*-
"""Regression tests for Phase 1 Macro Framework P0/P1 remediation (Tasks 1-3)."""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import create_engine, text


# =============================================================================
# Task 1: macro_framework, macro_scoring, macro_runner
# =============================================================================


class TestTask1MacroFramework:
    """Verify MacroFramework indicator_code, directionality, confidence, and sentiment."""

    def test_macro_metric_sets_indicator_code_and_single_obs_confidence_below_one(self):
        from src.strategies.macro_framework import MacroFramework, MacroFrameworkConfig

        df = pd.DataFrame(
            [
                {
                    "country_code": "US",
                    "angle": "CA",
                    "indicator_code": "CA_GDP",
                    "metric_name": "Current Account % GDP",
                    "value": -3.2,
                    "report_date": date(2026, 6, 30),
                    "source": "WorldBank",
                }
            ]
        )
        fw = MacroFramework(MacroFrameworkConfig(countries=["US"]))
        scores = fw.compute_all_scores({"US": df})

        ca_score = scores["US"].scores["CA"]
        assert ca_score.metrics[0].indicator_code == "CA_GDP"
        assert 0.0 < ca_score.confidence < 1.0
        assert ca_score.confidence == pytest.approx(1.0 / 3.0, abs=1e-6)

    def test_directional_z_score_inverts_lower_is_better_indicator(self):
        from src.strategies.macro_framework import MacroFramework, MacroFrameworkConfig

        # CS_BPS has direction=False: rising credit spread should yield bearish score (< 50)
        df = pd.DataFrame(
            [
                {
                    "country_code": "US",
                    "angle": "FCI",
                    "indicator_code": "CS_BPS",
                    "metric_name": "Credit Spread bps",
                    "value": v,
                    "report_date": date(2026, 1, 1) + timedelta(days=30 * i),
                    "source": "BBG",
                }
                for i, v in enumerate([100.0, 105.0, 110.0, 260.0])
            ]
        )
        fw = MacroFramework(MacroFrameworkConfig(countries=["US"]))
        scores = fw.compute_all_scores({"US": df})

        fci = scores["US"].scores["FCI"]
        assert fci.score < 40.0
        assert fci.sentiment == "bearish"

    def test_overall_sentiment_uses_weighted_composite_not_unweighted_mean(self):
        from src.strategies.macro_framework import (
            AngleScore,
            CountryScore,
            MacroFramework,
            MacroFrameworkConfig,
        )

        # CA weight = 0.80 (score 90), WGI = 0.10 (score 30), TOT = 0.10 (score 30)
        # Unweighted avg = 50.0 (neutral), weighted composite = 78.0 (bullish)
        weights = {"CA": 0.80, "WGI": 0.10, "TOT": 0.10}
        fw = MacroFramework(MacroFrameworkConfig(countries=["US"], weights=weights))
        cs = CountryScore(country_code="US", report_date=date(2026, 12, 7), weights=weights)
        cs.scores["CA"] = AngleScore(angle="CA", score=90.0, confidence=1.0, sentiment="bullish")
        cs.scores["WGI"] = AngleScore(angle="WGI", score=30.0, confidence=1.0, sentiment="bearish")
        cs.scores["TOT"] = AngleScore(angle="TOT", score=30.0, confidence=1.0, sentiment="bearish")
        fw._scores = {"US": cs}
        fw._compute_composite_scores()

        assert cs.composite_score == pytest.approx(78.0, abs=1e-6)
        assert cs.overall_sentiment == "bullish"

    def test_docstring_reports_19_countries(self):
        import src.strategies.macro_framework as mf

        assert len(mf.COUNTRY_INFO) == 19
        doc = mf.__doc__ or ""
        assert "19" in doc
        assert "G7 (7)" not in doc


class TestTask1MacroScoring:
    """Verify MacroScoringEngine peer z-scores, sentiment, and GoldmanFCIModel."""

    def test_compute_metric_score_bearish_and_none_directionality(self):
        from src.strategies.macro_scoring import compute_metric_score

        vals = pd.Series([10.0, 12.0, 11.0, 1.0])
        score_low, sent_low = compute_metric_score(vals, directionality=True)
        assert score_low < 40.0
        assert sent_low == "bearish"

        score_none, sent_none = compute_metric_score(vals, directionality=None)
        assert score_none == 50.0
        assert sent_none == "neutral"

    def test_cross_country_peer_scoring_is_order_independent(self):
        from src.strategies.macro_scoring import MacroScoringEngine

        def _make_df(cc: str, rows: list[tuple[date, float]]) -> pd.DataFrame:
            return pd.DataFrame(
                [
                    {
                        "country_code": cc,
                        "report_date": d,
                        "angle": "CA",
                        "indicator_code": "CA_GDP",
                        "metric_name": "CA % GDP",
                        "value": v,
                        "source": "WorldBank",
                    }
                    for d, v in rows
                ]
            )

        ordered = {
            "SG": _make_df("SG", [(date(2025, 12, 31), 15.0), (date(2026, 6, 30), 18.0)]),
            "CN": _make_df("CN", [(date(2025, 12, 31), 2.0), (date(2026, 6, 30), 2.5)]),
            "US": _make_df("US", [(date(2025, 12, 31), -2.0), (date(2026, 6, 30), -4.0)]),
        }
        shuffled = {
            "US": _make_df("US", [(date(2026, 6, 30), -4.0), (date(2025, 12, 31), -2.0)]),
            "SG": _make_df("SG", [(date(2026, 6, 30), 18.0), (date(2025, 12, 31), 15.0)]),
            "CN": _make_df("CN", [(date(2026, 6, 30), 2.5), (date(2025, 12, 31), 2.0)]),
        }

        s1 = MacroScoringEngine().compute_scores(ordered)
        s2 = MacroScoringEngine().compute_scores(shuffled)

        assert s1["SG"].scores["CA"].score > s1["CN"].scores["CA"].score > s1["US"].scores["CA"].score
        assert s1["US"].scores["CA"].sentiment == "bearish"
        for cc in ("SG", "CN", "US"):
            assert s1[cc].scores["CA"].score == pytest.approx(s2[cc].scores["CA"].score, abs=1e-6)

    def test_composite_overall_sentiment_uses_weighted_score(self):
        from src.strategies.macro_framework import AngleScore, CountryScore
        from src.strategies.macro_scoring import MacroScoringEngine

        weights = {"CA": 0.80, "WGI": 0.10, "TOT": 0.10}
        engine = MacroScoringEngine()
        cs = CountryScore(country_code="US", report_date=date(2026, 12, 7), weights=weights)
        cs.scores["CA"] = AngleScore(angle="CA", score=15.0, confidence=1.0, sentiment="bearish")
        cs.scores["WGI"] = AngleScore(angle="WGI", score=70.0, confidence=1.0, sentiment="bullish")
        cs.scores["TOT"] = AngleScore(angle="TOT", score=70.0, confidence=1.0, sentiment="bullish")
        engine._scores = {"US": cs}
        engine._compute_composite(weights)

        # Unweighted avg = 51.67 (neutral); weighted = 26.0 (bearish)
        assert cs.composite_score == pytest.approx(26.0, abs=1e-6)
        assert cs.overall_sentiment == "bearish"

    def test_goldman_fci_model_history_stats_fx_sign_and_zero_real_rate(self):
        from src.strategies.macro_scoring import GoldmanFCIModel

        model = GoldmanFCIModel(history_stats={"fx_rate": (0.0, 2.0), "real_short_rate": (0.0, 1.0)})
        fci_app, comps_app = model.compute_fci(fx_appreciation=4.0, policy_rate=2.5, inflation=2.5)
        fci_dep, comps_dep = model.compute_fci(fx_appreciation=-4.0, policy_rate=2.5, inflation=2.5)

        assert "real_short_rate" in comps_app
        assert comps_app["real_short_rate"] == pytest.approx(0.0)
        assert comps_app["fx_rate"] == pytest.approx(-4.0)
        assert fci_app < fci_dep
        assert "MacroMonitorEngine" in (GoldmanFCIModel.__doc__ or "")

    def test_compute_fci_from_dataframe_supports_indicator_codes_and_descriptive_names(self):
        from src.strategies.macro_scoring import compute_fci_from_dataframe

        df_abbrev = pd.DataFrame(
            [
                {"indicator_code": "PC", "value": 4.0},
                {"indicator_code": "CPI_Y", "value": 2.0},
                {"indicator_code": "CS_BPS", "value": 150.0},
            ]
        )
        score_a, comps_a = compute_fci_from_dataframe(df_abbrev, "US")
        assert {"real_short_rate", "credit_spreads"}.issubset(comps_a.keys())
        assert comps_a["real_short_rate"] == pytest.approx(-2.0)
        assert comps_a["credit_spreads"] == pytest.approx(-1.5)
        assert 0.0 <= score_a <= 100.0

        df_desc = pd.DataFrame(
            [
                {"indicator": "RATE_3M", "value": 4.5},
                {"indicator": "YIELD_10Y", "value": 5.0},
                {"indicator": "CPI_YOY", "value": 2.0},
                {"indicator": "CS_IG", "value": 120.0},
                {"indicator": "EQUITY_RETURN", "value": 10.0},
                {"indicator": "FX_EFFECTIVE", "value": 3.0},
            ]
        )
        score_d, comps_d = compute_fci_from_dataframe(df_desc, "US")
        assert set(comps_d.keys()) == {
            "real_short_rate",
            "real_long_rate",
            "credit_spreads",
            "equity_return",
            "fx_rate",
        }
        assert comps_d["real_short_rate"] == pytest.approx(-2.5)
        assert comps_d["fx_rate"] == pytest.approx(-3.0)
        assert 0.0 <= score_d <= 100.0


class TestTask1MacroRunnerPersistence:
    """Verify SQLAlchemy persistence helpers in macro_runner on sqlite:///:memory:."""

    def test_runner_save_and_reload_roundtrip_on_sqlite(self):
        from src.strategies.macro_runner import (
            MacroRunner,
            init_all_schemas,
            init_macro_tables,
            load_cached_data,
            load_macro_data_duckdb,
            load_macro_data_sql,
        )

        eng = create_engine("sqlite:///:memory:")
        init_macro_tables(engine=eng)
        init_all_schemas(engine=eng)

        raw = {
            "US": pd.DataFrame(
                [
                    {
                        "country_code": "US",
                        "report_date": date(2026, 6, 30),
                        "angle": "CA",
                        "indicator_code": "CA_GDP",
                        "metric_name": "Current Account % GDP",
                        "value": -3.5,
                        "source": "WorldBank",
                    },
                    {
                        "country_code": "US",
                        "report_date": date(2026, 6, 30),
                        "angle": "FCI",
                        "indicator_code": "CS_BPS",
                        "metric_name": "Credit Spread bps",
                        "value": 180.0,
                        "source": "BBG",
                    },
                ]
            ),
            "SG": pd.DataFrame(
                [
                    {
                        "country_code": "SG",
                        "report_date": date(2026, 6, 30),
                        "angle": "CA",
                        "indicator_code": "CA_GDP",
                        "metric_name": "Current Account % GDP",
                        "value": 18.0,
                        "source": "WorldBank",
                    },
                    {
                        "country_code": "SG",
                        "report_date": date(2026, 6, 30),
                        "angle": "FCI",
                        "indicator_code": "CS_BPS",
                        "metric_name": "Credit Spread bps",
                        "value": 90.0,
                        "source": "BBG",
                    },
                ]
            ),
        }

        runner = MacroRunner(countries=["US", "SG"])
        runner._raw_data = raw
        runner.compute_scores()
        saved = runner.save(sync_to_maria=True, engine=eng)
        assert saved["macro_data"] == 4
        assert saved["macro_scores"] == 2

        # Idempotent re-save does not duplicate rows
        runner.save(sync_to_maria=True, engine=eng)
        reloaded = load_macro_data_sql(countries=["US"], angles=["CA"], engine=eng)
        assert len(reloaded) == 1
        row = reloaded.iloc[0]
        assert row["indicator_code"] == "CA_GDP"
        assert pd.notna(row["observation_date"])
        assert pd.notna(row["release_date"])
        assert pd.notna(row["available_at"])
        # WorldBank lag = 180 days
        assert (pd.to_datetime(row["release_date"]) - pd.to_datetime(row["observation_date"])).days == 180

        alias_df = load_macro_data_duckdb(countries=["SG"], engine=eng)
        assert len(alias_df) == 2

        cached = load_cached_data(countries=["US", "SG"], engine=eng)
        assert set(cached.keys()) == {"US", "SG"}

        # Check both descriptive and abbreviated score columns in macro_scores
        with eng.connect() as conn:
            score_rows = conn.execute(
                text(
                    "SELECT country_code, bop_score, ca_score, financial_score, fci_score, "
                    "composite_score, overall_sentiment FROM macro_scores ORDER BY country_code"
                )
            ).fetchall()
        assert len(score_rows) == 2
        sg_row = score_rows[0]
        assert sg_row[0] == "SG"
        assert float(sg_row[1]) == pytest.approx(float(sg_row[2]), abs=1e-4)
        assert float(sg_row[3]) == pytest.approx(float(sg_row[4]), abs=1e-4)
        assert sg_row[6] == "bullish"


# =============================================================================
# Task 2: macro_scoring_tab & regional_regime_detector
# =============================================================================


class TestTask2MacroScoringTab:
    """Verify zero-mock fail-closed behavior and memo reset in macro_scoring_tab."""

    def test_memo_reset_and_default_benchmark_removed(self):
        from src.dash_app.tabs import macro_scoring_tab as mod

        assert not hasattr(mod, "_DEFAULT_REGIMES_BENCHMARK")
        assert mod._REGIONAL_REGIMES_MEMO["timestamp"] == 0.0
        assert mod._REGIONAL_REGIMES_MEMO["data"] is None

    def test_regional_regimes_fail_closed_on_detector_failure(self, monkeypatch):
        from src.dash_app.tabs import macro_scoring_tab as mod
        import src.risk.regional_regime_detector as rrd

        class _FailingDetector:
            def compute_region_regime(self, region):
                raise RuntimeError("db offline")

            def compute_etf_rotations(self):
                raise RuntimeError("db offline")

            def compute_style_shifts(self):
                raise RuntimeError("db offline")

            def generate_pm_trade_ideas(self):
                raise RuntimeError("db offline")

        monkeypatch.setitem(mod._REGIONAL_REGIMES_MEMO, "data", None)
        monkeypatch.setitem(mod._REGIONAL_REGIMES_MEMO, "timestamp", 0.0)
        monkeypatch.setattr(rrd, "RegionalRegimeDetector", _FailingDetector)

        usa, chn, kor, rot_df, style_df, ideas = mod._get_cached_regional_regimes()
        for reg in (usa, chn, kor):
            assert reg.get("status") == "UNAVAILABLE"
            assert "Unavailable" in reg["regime_label"]
            assert reg["pc1_score"] is None or reg["pc1_score"] == 0.0
        assert rot_df.empty
        assert style_df.empty
        assert ideas == []

    def test_render_tab_content_none_data_returns_unavailable_alert(self):
        import dash_bootstrap_components as dbc
        from src.dash_app.tabs import macro_scoring_tab as mod

        for tab_id in ("tab-leaderboard", "tab-radar", "tab-details"):
            rendered = mod.render_tab_content(tab_id, None)
            rendered_str = str(rendered)
            assert "DataStatus.UNAVAILABLE" in rendered_str
            assert "82.0" not in rendered_str
            assert isinstance(rendered, dbc.Alert) or "Alert(" in rendered_str

    def test_update_leaderboard_none_data_returns_empty_figure_and_no_fake_rows(self):
        from src.dash_app.tabs import macro_scoring_tab as mod

        fig, table = mod.update_leaderboard(["G7", "Asia"], None)
        assert len(fig.data) == 0
        table_str = str(table)
        assert "DataStatus.UNAVAILABLE" in table_str
        assert "82.0" not in table_str
        assert "75.0" not in table_str

    def test_layout_subtitle_mentions_19_economies_and_unavailable_badge_secondary(self, monkeypatch):
        from src.dash_app.tabs import macro_scoring_tab as mod

        unavail = (
            {"region": "USA", "regime_label": "Data Unavailable", "status": "UNAVAILABLE", "pc1_score": None, "explained_variance": None, "conviction": None},
            {"region": "China", "regime_label": "Data Insufficient", "status": "UNAVAILABLE", "pc1_score": 0.0, "explained_variance": 0.0, "conviction": 0.0},
            {"region": "Korea", "regime_label": "Data Unavailable", "status": "UNAVAILABLE", "pc1_score": None, "explained_variance": None, "conviction": None},
            pd.DataFrame(),
            pd.DataFrame(),
            [],
        )
        monkeypatch.setattr(mod, "_get_cached_regional_regimes", lambda: unavail)
        monkeypatch.setattr(mod, "fetch_macro_scores", lambda _n: ("", None))

        # layout() is a fast lazy shell (cold-layout SLA): it must NOT eagerly fetch scores/regimes.
        root = mod.layout()
        root_str = str(root)
        assert "19 global economies (Asia + G7)" in root_str
        assert "20 global economies" not in root_str

        # Regional-regime cards are rendered by the tab-content callback; unavailable regimes use a secondary badge.
        content_str = str(mod.render_tab_content("tab-regional-regimes", None))
        assert "color='secondary'" in content_str


class TestTask2RegionalRegimeDetector:
    """Verify deterministic PCA sign anchoring and removal of hardcoded IDEA-CN-003."""

    def test_pca_pc1_sign_anchored_positively_to_equity_proxy(self, monkeypatch):
        from src.risk.regional_regime_detector import RegionalRegimeDetector

        rng = np.random.default_rng(7)
        n = 90
        factor = rng.normal(0.0, 0.01, size=n)
        factor[-1] = 0.04  # Strong positive Risk-On shock on latest day
        idx = pd.bdate_range("2026-01-01", periods=n)

        us_prices = pd.DataFrame(
            {
                "SPX Index": 100.0 * np.exp(np.cumsum(factor + rng.normal(0, 0.001, n))),
                "RTY Index": 100.0 * np.exp(np.cumsum(factor + rng.normal(0, 0.001, n))),
                "VIX Index": 20.0 * np.exp(np.cumsum(-factor + rng.normal(0, 0.001, n))),
            },
            index=idx,
        )
        cn_prices = pd.DataFrame(
            {
                "510300 CH Equity": 4.0 * np.exp(np.cumsum(factor + rng.normal(0, 0.001, n))),
                "510050 CH Equity": 3.0 * np.exp(np.cumsum(factor + rng.normal(0, 0.001, n))),
                "USDCNH Curncy": 7.2 * np.exp(np.cumsum(-factor + rng.normal(0, 0.001, n))),
            },
            index=idx,
        )

        # Monkeypatch PCA.fit to force an arbitrary negative first eigenvector
        import src.risk.regional_regime_detector as rrd

        orig_pca = rrd.PCA

        class _FlippedPCA(orig_pca):
            def fit(self, X, y=None):
                super().fit(X, y)
                if self.components_[0, 0] > 0:
                    self.components_[0] = -self.components_[0]
                return self

        monkeypatch.setattr(rrd, "PCA", _FlippedPCA)

        det = RegionalRegimeDetector(window=63)
        monkeypatch.setattr(det, "_fetch_prices_from_db", lambda syms, lookback_days=365: us_prices)
        us_res = det.compute_region_regime("USA")
        assert us_res["pc1_score"] > 0.0
        assert us_res["regime_label"] == "Risk-On"

        monkeypatch.setattr(det, "_fetch_prices_from_db", lambda syms, lookback_days=365: cn_prices)
        cn_res = det.compute_region_regime("China")
        assert cn_res["pc1_score"] > 0.0
        assert cn_res["regime_label"] == "Risk-On"

    def test_generate_pm_trade_ideas_never_emits_hardcoded_idea_cn_003(self, monkeypatch):
        from src.risk.regional_regime_detector import RegionalRegimeDetector

        det = RegionalRegimeDetector(window=63)
        monkeypatch.setattr(det, "_fetch_prices_from_db", lambda syms, lookback_days=365: pd.DataFrame())
        ideas = det.generate_pm_trade_ideas()
        assert ideas == []
        assert all(item.get("Idea ID") != "IDEA-CN-003" for item in ideas)


# =============================================================================
# Task 3: Look-ahead leakage, proxies, cycle clock, VECM, fetcher, scripts
# =============================================================================


class TestTask3MacroMonitorEngine:
    """Verify zero-mock fail-closed behavior, causality, PMI label, and USGGBE10."""

    def test_empty_market_data_returns_empty_not_hardcoded_benchmarks(self, monkeypatch):
        from src.analytics.engines import macro_monitor_engine as mme
        from src.analytics.engines.currency_basket_engine import CurrencyBasketEngine

        monkeypatch.setattr(mme, "_load_close_history", lambda *a, **k: pd.DataFrame())
        monkeypatch.setattr(
            CurrencyBasketEngine,
            "compute_forward_basket_timeseries",
            classmethod(lambda cls, *a, **k: None),
        )
        mme.MacroMonitorEngine._cached_dislocations = None
        mme.MacroMonitorEngine._cached_regime = {}
        mme.MacroMonitorEngine._cached_fci = {}

        assert mme.MacroMonitorEngine.compute_cross_asset_dislocations(180) == []
        assert mme.MacroMonitorEngine.get_regime_probabilities(60).empty
        assert mme.MacroMonitorEngine.get_fci_data(60).empty

        ry = mme.get_real_yield_decomposition_history(60)
        assert ry.empty
        assert list(ry.columns) == ["nominal_10y", "tips_real_10y", "breakeven_10y"]
        assert ry.attrs.get("data_status") == "UNAVAILABLE"

        unified = mme.get_unified_macro_regime(60)
        assert unified.get("data_status") == "UNAVAILABLE"
        assert unified.get("dominant_regime") == "Unknown"

    def test_parquet_fallback_does_not_fabricate_lf98oas_from_hyg(self, monkeypatch, tmp_path):
        from src.analytics.engines import macro_monitor_engine as mme

        pq_dir = tmp_path / "data" / "parquet"
        pq_dir.mkdir(parents=True)
        pq_file = pq_dir / "daily_prices.parquet"
        pd.DataFrame(
            {
                "trade_date": [date(2026, 6, 1), date(2026, 6, 2)],
                "symbol": ["HYG US Equity", "HYG US Equity"],
                "close_price": [78.5, 79.0],
            }
        ).to_parquet(pq_file, index=False)

        monkeypatch.chdir(tmp_path)
        mme._CLOSE_HISTORY_CACHE.clear()

        class _BrokenDAO:
            class market:
                @staticmethod
                def history(**kwargs):
                    raise RuntimeError("offline")

        monkeypatch.setattr(mme, "unified_dao", _BrokenDAO)
        res = mme._load_close_history(
            ("LF98OAS Index", "HYG US Equity"), date(2026, 5, 1), date(2026, 6, 10)
        )
        assert "LF98OAS Index" not in res.columns

    def test_build_cycle_map_is_causal_and_preserves_us_policy_history(self):
        from src.analytics.engines.macro_monitor_engine import MacroMonitorEngine

        idx = pd.date_range("2026-01-01", periods=10, freq="B")
        fci = pd.DataFrame(
            {
                "FCI": np.linspace(-0.5, 0.5, 10),
                "Short_Rates_Contrib": np.linspace(-0.4, 0.6, 10),
                "Long_Rates_Contrib": np.linspace(-0.2, 0.4, 10),
                "Credit_Contrib": np.zeros(10),
                "Equity_Contrib": np.zeros(10),
                "FX_Contrib": np.zeros(10),
            },
            index=idx,
        )
        # Regime starts only on day 5 — early rows MUST NOT bfill from future day 5
        reg_base = pd.DataFrame(
            {
                "Recovery": [0.1] * 5,
                "Expansion": [0.7] * 5,
                "Slowdown": [0.1] * 5,
                "Contraction": [0.1] * 5,
                "Dominant_Regime": ["Expansion"] * 5,
            },
            index=idx[5:],
        )
        reg_shocked = reg_base.copy()
        reg_shocked.iloc[-1, reg_shocked.columns.get_loc("Expansion")] = 999.0
        reg_shocked.iloc[0, reg_shocked.columns.get_loc("Contraction")] = 999.0

        ff_df = pd.DataFrame({"Contract": ["FF1", "FF6"], "Implied Rate": [4.50, 3.75]})

        out_base = MacroMonitorEngine.build_cycle_map(fci, reg_base, ff_df, country_code="US")
        out_shock = MacroMonitorEngine.build_cycle_map(fci, reg_shocked, ff_df, country_code="US")

        # Early Business Cycle rows (before idx[5]) must be 0.0 (not backfilled)
        assert (out_base["history"]["Business Cycle"].iloc[:5] == 0.0).all()
        pd.testing.assert_series_equal(
            out_base["history"]["Business Cycle"].iloc[:5],
            out_shock["history"]["Business Cycle"].iloc[:5],
        )

        # US Policy Cycle history must retain time-varying FCI rates series, not constant +0.75
        pol_hist = out_base["history"]["Policy Cycle"]
        assert pol_hist.nunique() > 1
        pol_row = out_base["summary"].loc[out_base["summary"]["Cycle"] == "Policy Cycle"].iloc[0]
        assert "Fed funds curve slope" in pol_row["Key Evidence"]
        assert pol_row["Direction"] == "Easing"

    def test_dislocations_renames_synthetic_pmi_label(self, monkeypatch):
        from src.analytics.engines import macro_monitor_engine as mme
        from src.analytics.engines.currency_basket_engine import CurrencyBasketEngine

        idx = pd.bdate_range("2025-10-01", periods=100)
        prices = pd.DataFrame(
            {
                "SPX Index": np.linspace(5000, 5400, 100),
                "HYG US Equity": np.linspace(75, 79, 100),
                "HG1 Comdty": np.linspace(4.0, 4.4, 100),
                "XAU Curncy": np.linspace(2600, 2700, 100),
            },
            index=idx,
        )
        monkeypatch.setattr(mme, "_load_close_history", lambda *a, **k: prices)
        monkeypatch.setattr(
            CurrencyBasketEngine,
            "compute_forward_basket_timeseries",
            classmethod(lambda cls, *a, **k: None),
        )
        items = mme.MacroMonitorEngine.compute_cross_asset_dislocations(180, data_access=object())
        assets = {d["asset"] for d in items}
        assert "Global Manufacturing PMI" not in assets
        assert "Market-Implied Growth Proxy (PMI-eq.)" in assets

    def test_regime_probabilities_uses_usggbe10_when_present_and_tags_source(self, monkeypatch):
        from src.analytics.engines import macro_monitor_engine as mme

        idx = pd.bdate_range("2025-01-01", periods=220)
        rng = np.random.default_rng(11)
        core = pd.DataFrame(
            {
                "SPX Index": 5000.0 + np.cumsum(rng.normal(2.0, 15.0, 220)),
                "HYG US Equity": 77.0 + np.cumsum(rng.normal(0.01, 0.2, 220)),
                "VIX Index": 18.0 + np.abs(rng.normal(0.0, 1.5, 220)),
                "USGG10YR Index": 4.2 + np.cumsum(rng.normal(0.0, 0.03, 220)),
            },
            index=idx,
        )
        with_be = core.copy()
        with_be["USGGBE10 Index"] = 2.3 + np.cumsum(rng.normal(0.0, 0.02, 220))

        captured_syms = []

        def _fake_load_with_be(symbols, *a, **k):
            captured_syms.append(tuple(symbols))
            return with_be

        monkeypatch.setattr(mme, "_load_close_history", _fake_load_with_be)
        res_be = mme.MacroMonitorEngine.get_regime_probabilities(60, data_access=object())
        assert "USGGBE10 Index" in captured_syms[0]
        assert not res_be.empty
        assert res_be.attrs.get("inflation_source") == "USGGBE10 Index"

        monkeypatch.setattr(mme, "_load_close_history", lambda *a, **k: core)
        res_proxy = mme.MacroMonitorEngine.get_regime_probabilities(60, data_access=object())
        assert not res_proxy.empty
        assert res_proxy.attrs.get("inflation_source") == "nominal_equity_proxy"


class TestTask3CycleClockAndVecm:
    """Verify CYCLE_CONTRACTION reachability and causal CrossFXCointegration."""

    def test_inverted_bull_steepening_returns_cycle_contraction(self):
        from src.risk.cycle_regime_clock import (
            CYCLE_CONTRACTION,
            CYCLE_PEAK,
            INVERTED,
            classify_cycle_phase,
        )

        phase_contract = classify_cycle_phase(
            INVERTED,
            s2s10=-0.25,
            s2s10_percentile=0.15,
            y2_percentile=0.85,
            slope_chg=0.12,
            y2_chg=-0.10,
        )
        assert phase_contract == CYCLE_CONTRACTION

        # Backward-compatible default (no steepening) stays Peak
        phase_peak = classify_cycle_phase(INVERTED, s2s10=-0.25, s2s10_percentile=0.15, y2_percentile=0.85)
        assert phase_peak == CYCLE_PEAK

    def test_cross_fx_vecm_causal_cointegration_invariant_to_future_shock(self):
        from src.strategies.cross_fx_vecm import CrossFXCointegration

        rng = np.random.default_rng(42)
        n = 160
        idx = pd.bdate_range("2025-01-01", periods=n)
        x = 30.0 + np.cumsum(rng.normal(0.0, 0.1, n))
        # Stationary OU residual so trailing windows are cointegrated
        eps = np.zeros(n)
        for i in range(1, n):
            eps[i] = 0.55 * eps[i - 1] + rng.normal(0.0, 0.08)
        y = 10.0 + 2.0 * x + eps
        df_base = pd.DataFrame({"USDKRW": y, "USDTWD": x}, index=idx)

        cut = 135
        df_shocked = df_base.copy()
        df_shocked.iloc[cut + 1 :, df_shocked.columns.get_loc("USDKRW")] += 999.0

        model = CrossFXCointegration(
            window=60, z_threshold=1.5, require_cointegration=True, pvalue_threshold=0.05
        )
        sig_base = model.generate_signal(df_base, "USDKRW", "USDTWD")
        sig_shock = model.generate_signal(df_shocked, "USDKRW", "USDTWD")

        assert sig_base["is_cointegrated"].dtype == bool
        assert sig_base["is_cointegrated"].iloc[cut] in (True, False)
        pd.testing.assert_frame_equal(sig_base.iloc[: cut + 1], sig_shock.iloc[: cut + 1])
        # Shocked post-window tail must eventually lose cointegration and flatten position
        assert (sig_shock.loc[~sig_shock["is_cointegrated"], "target_position"] == 0).all()


class TestTask3FetcherDatasetsAndScripts:
    """Verify 19-country fetcher mappings, RES_M fix, optional start_date, and Wind M0001228."""

    def test_fetcher_covers_all_19_countries_and_exact_reserves_wdi_codes(self):
        from src.data.macro_data_fetcher import (
            IMF_COUNTRY_CODES,
            WB_COUNTRY_CODES,
            WB_INDICATORS,
        )
        from src.strategies.macro_framework import COUNTRY_INFO

        expected = set(COUNTRY_INFO.keys())
        assert len(expected) == 19
        assert set(WB_COUNTRY_CODES.keys()) == expected
        assert set(IMF_COUNTRY_CODES.keys()) == expected
        assert WB_INDICATORS["CA"]["RES_M"] == "FI.RES.TOTL.MO"
        assert WB_INDICATORS["CA"]["RES_EX_GOLD"] == "FI.RES.XGLD.CD"

    def test_macro_indicators_history_defaults_start_date(self, monkeypatch):
        from src.data.access.datasets import SQLDatasetRepository
        from src.data.access.requests import DatasetRequest

        captured = {}

        def _fake_read_sql(stmt, eng, params=None):
            captured["params"] = dict(params or {})
            return pd.DataFrame(columns=["indicator_code", "report_date", "metric_value"])

        monkeypatch.setattr(pd, "read_sql", _fake_read_sql)
        repo = SQLDatasetRepository(engine=object())
        req = DatasetRequest(dataset_id="macro.indicators.history", filters={"country_code": "CN"})
        repo.load(req)
        assert captured["params"]["country_code"] == "CN"
        assert captured["params"]["start_date"] == date(2000, 1, 1)

    def test_scripts_fix_m0001228_and_drop_stale_cn_cpi_ex_food(self):
        from pathlib import Path

        repo_root = Path(__file__).resolve().parents[2]
        pop_src = (repo_root / "scripts" / "populate_ir_fx.py").read_text(encoding="utf-8")
        assert "'M0001228': ('CN_PPI_RM_YOY', 'Industrial Purchasing Price (PPIRM YoY%)')" in pop_src
        assert "resolve_publication_lag_days" in pop_src
        assert "observation_date" in pop_src
        assert "release_date" in pop_src
        assert "available_at" in pop_src

        nodeps_src = (repo_root / "scripts" / "print_current_regime_nodeps.py").read_text(encoding="utf-8")
        assert "CN_CPI_EX_FOOD_YOY" not in nodeps_src
        assert "CN_CORE_CPI_YOY" in nodeps_src
        assert "CN_PPI_RM_YOY" in nodeps_src
