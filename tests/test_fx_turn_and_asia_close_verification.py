"""Zero-mock tests for FX forward turn curve generation & Asia-close realized points."""
import datetime as dt

import pandas as pd

from src.analytics.engines import quantlib_dash_engine
from src.analytics.engines.fx_points_engine import FXPointsEngine
from src.analytics.engines.roll_monitor_engine import RollMonitorEngine
from src.pricing.fx_forward_pricer import FXForwardPricer
from src.pricing.turn_predictor import TurnPredictor
from src.strategies import fwdscanner
from src.strategies.fwdscanner import ForwardScanner


def test_interpolate_broken_date_points_auto_resolves_turns():
    """Calling interpolate_broken_date_points(turns=None) must resolve turn jumps automatically."""
    for pair, spot in (("USDJPY", 154.0), ("USDCNH", 7.25)):
        res = FXForwardPricer.interpolate_broken_date_points(
            broken_date=dt.date(2027, 1, 5),
            near_pillar_date=dt.date(2026, 12, 15),
            far_pillar_date=dt.date(2027, 1, 15),
            near_points=-50.0,
            far_points=-150.0,
            spot=spot,
            pair=pair,
            turns=None,
        )
        assert abs(res["turn_adjustment"]) > 0.0
        assert res["total_turn_jump"] != 0.0
        assert len(res["turns_straddling"]) >= 1


def test_front_end_ois_curve_and_ladder_inject_turn_jumps():
    """front_end_ois_forward_curve and build_daily_points_ladder Scenario A & B must inject turns."""
    turns = TurnPredictor.resolve_turns(
        "USDJPY",
        start_date=dt.date(2026, 12, 15),
        end_date=dt.date(2027, 1, 20),
        spot=154.0,
    )
    curve_no_turn = FXForwardPricer.front_end_ois_forward_curve(
        spot=154.0,
        pair="USDJPY",
        val_date=dt.date(2026, 12, 15),
        days_lookahead=31,
        base_rate=0.045,
        quote_rate=0.005,
        turns=[],
    )
    curve_with_turn = FXForwardPricer.front_end_ois_forward_curve(
        spot=154.0,
        pair="USDJPY",
        val_date=dt.date(2026, 12, 15),
        days_lookahead=31,
        base_rate=0.045,
        quote_rate=0.005,
        turns=turns,
    )
    diffs = [abs(a["forward_points"] - b["forward_points"]) for a, b in zip(curve_no_turn, curve_with_turn)]
    assert max(diffs) > 0.1

    # Scenario A (with market pillars, auto turns=None) & Scenario B (no pillars, auto turns=None)
    lad_a = FXForwardPricer.build_daily_points_ladder(
        spot=154.0,
        pair="USDJPY",
        val_date=dt.date(2026, 12, 15),
        days_lookahead=31,
        pillar_dates=[dt.date(2026, 12, 15), dt.date(2027, 1, 15)],
        pillar_points=[-50.0, -150.0],
        turns=None,
    )
    lad_b = FXForwardPricer.build_daily_points_ladder(
        spot=154.0,
        pair="USDJPY",
        val_date=dt.date(2026, 12, 15),
        days_lookahead=31,
        turns=None,
    )
    assert any(abs(r.get("turn_jump_points", 0.0)) > 0.0 for r in lad_a)
    assert any(abs(r.get("turn_jump_points", 0.0)) > 0.0 for r in lad_b)


def test_meeting_steps_honors_jump_rate_bps():
    """interpolate_broken_date_with_meeting_steps must compute jumps from jump_rate_bps when jump_points omitted."""
    turns = [{"turn_date": dt.date(2026, 12, 31), "jump_rate_bps": -145.0, "turn_days": 5}]
    res = FXForwardPricer.interpolate_broken_date_with_meeting_steps(
        broken_date=dt.date(2027, 1, 5),
        near_pillar_date=dt.date(2026, 12, 15),
        far_pillar_date=dt.date(2027, 1, 15),
        near_points=-40.0,
        far_points=-120.0,
        spot=154.0,
        pair="USDJPY",
        meetings=[],
        turns=turns,
    )
    assert len(res["turns_applied"]) == 1
    assert res["meeting_adjustment"] != 0.0


def test_fx_points_engine_get_turn_analysis_and_backend():
    """FXPointsEngine.get_turn_analysis and quantlib_dash_engine wrapper work end-to-end."""
    fwdscanner._run_analysis_cache.clear()
    engine = FXPointsEngine()
    res = engine.get_turn_analysis("USDCNH", days_lookahead=90)
    assert res["success"] is True
    assert res["turn_count"] >= 1
    assert not res["df_turns"].empty
    assert not res["df_ladder"].empty
    assert res["fig_ladder"] is not None
    assert res["fig_turns"] is not None
    assert isinstance(res["broken_res"], dict)

    backend_res = quantlib_dash_engine.run_turn_analyzer_backend("USDJPY", lookahead_days=90)
    assert backend_res["success"] is True
    assert not backend_res["df_turns"].empty


def test_forward_scanner_loads_canonical_db_points_for_asian_pairs():
    """Asian pairs must load stored market points from canonical DB instead of static IRP."""
    fwdscanner._run_analysis_cache.clear()
    for pair in ("USDKRW", "USDCNH", "USDJPY"):
        sc = ForwardScanner(pair)
        df = sc.run_analysis()
        assert df is not None and not df.empty
        assert sc.data_source in ("canonical_daily_prices", "canonical_fx_forwards", "bloomberg")
        assert sc.data_source != "irp_fallback"


def test_roll_monitor_excludes_incomplete_trailing_windows():
    """RollMonitorEngine must filter out partial-coverage trailing periods so Diff (bps) is realistic."""
    rm = RollMonitorEngine()
    for pair in ("USDCNH", "USDJPY"):
        res = rm.get_single_roll_analysis(pair, target_tenor="1M", roll_tenor="TN", lookback_days=365)
        assert res["success"] is True
        df_c = res["df_complete"]
        assert not df_c.empty
        assert bool(df_c["Is Complete"].all())
        assert (df_c["Roll Coverage (%)"] >= 65.0).all()
        assert abs(res["last_metrics"]["diff_bps"]) < 150.0


def test_asia_close_realized_points_evaluator_live_and_explicit():
    """Verify live DB proxy evaluation + warning AND explicit Asia-close evaluation across Asian pairs."""
    engine = FXPointsEngine()
    for pair in ("USDJPY", "USDCNH", "USDSGD", "USDKRW", "USDINR"):
        res = engine.evaluate_asia_close_realized_points(pair=pair, lookback_days=365)
        assert res["success"] is True
        assert res["close_cut_source"] in ("daily_close_proxy", "explicit_asia_close")
        if res["close_cut_source"] == "daily_close_proxy":
            assert res["asia_close_warning"]
        assert res["curve_summary"]["n_obs"] >= 1

    # Explicit Asia-close series supplied by caller clears proxy warning
    dates = pd.date_range("2025-11-01", "2026-03-01", freq="B")
    spot_s = pd.Series(7.25, index=dates)
    tn_s = pd.Series(-4.8, index=dates)
    ye_mask = (dates >= "2025-12-29") & (dates <= "2025-12-31")
    tn_s.loc[ye_mask] = 12.0
    explicit_res = engine.evaluate_asia_close_realized_points(
        pair="USDCNH",
        asia_close_tn_series=tn_s,
        spot_series=spot_s,
    )
    assert explicit_res["close_cut_source"] == "explicit_asia_close"
    assert explicit_res["asia_close_warning"] is None
    assert explicit_res["n_turn_analogs_evaluated"] >= 1

    panel = engine.evaluate_asia_close_panel(lookback_days=365)
    assert len(panel) == 12
    assert (panel["Curve Obs"] > 0).all()



def test_china_all_major_local_holidays_detected_as_turns_without_us_false_positives():
    """China CNH/CNY must detect all 6 major China local holidays and exclude US-only holidays."""
    from src.strategies.turn_detector import get_turns_in_interval

    expected_cn = {
        "Lunar-New-Year",
        "CN-Qingming",
        "CN-Labor-Day",
        "CN-Dragon-Boat",
        "CN-Mid-Autumn",
        "CN-Golden-Week",
    }
    for pair, spot in (("USDCNH", 7.25), ("USDCNY", 7.24)):
        turns = TurnPredictor.resolve_turns(
            pair=pair,
            start_date=dt.date(2026, 1, 1),
            end_date=dt.date(2026, 12, 31),
            spot=spot,
            turn_profile="core",
        )
        sigs = {t["signature"] for t in turns}
        assert expected_cn.issubset(sigs), f"Missing CN holidays for {pair}: {expected_cn - sigs}"
        # Positive desk priors on all 6 China local holidays; model_default stays strictly > 0,
        # while historical_similar follows authentic Bloomberg CNHTN/CNHON analogs (e.g. 2022/2024 CN-Mid-Autumn < 0).
        for sig in expected_cn:
            matching = [t for t in turns if t["signature"] == sig]
            assert matching
            assert float(matching[0]["prior_bps"]) > 0.0
            if matching[0]["source"] == "model_default" or sig in ("Lunar-New-Year", "CN-Golden-Week"):
                assert float(matching[0]["jump_points"]) > 0.0
            else:
                assert matching[0]["match_tier"] == "pair_signature"
                assert pd.notna(matching[0]["jump_points"])

        # US-only 3-day/4-day weekends (MLK Jan 19, Memorial Day May 25, July 4 Jul 3) must NOT be CN holiday turns
        starts = {t["turn_start"] for t in turns if t["turn_type"] == "Holiday"}
        for us_gap_start in (dt.date(2026, 1, 16), dt.date(2026, 5, 22), dt.date(2026, 7, 2)):
            assert us_gap_start not in starts, f"US-only holiday falsely treated as CN local holiday: {us_gap_start}"

        # core profile omits ordinary Month-End & IMM while keeping structural + China holidays
        turn_types = {t["turn_type"] for t in turns}
        assert "IMM" not in turn_types
        assert "Month-End" not in turn_types
        # Check get_turns_in_interval directly as well
        raw_core = get_turns_in_interval(dt.date(2026, 1, 1), dt.date(2026, 12, 31), pair=pair, turn_profile="core")
        assert {t["signature"] for t in raw_core} >= expected_cn


def test_asian_local_currency_holidays_detected_across_complex():
    """All key Asian local currency holidays must resolve to signed local signatures in 2026."""
    expected_by_pair = {
        "USDJPY": {"JP-Fiscal-Year-End", "JP-Golden-Week", "JP-Silver-Week", "JP-Fiscal-Half-Year"},
        "USDHKD": {"Lunar-New-Year", "HK-Easter-Ching-Ming", "HK-Mid-Autumn"},
        "USDSGD": {"Lunar-New-Year", "SG-Deepavali"},
        "USDKRW": {"Lunar-New-Year", "KR-Chuseok"},
        "USDTWD": {"Lunar-New-Year", "TW-Tomb-Sweeping", "TW-Mid-Autumn"},
        "USDINR": {"IN-Fiscal-Year-End", "IN-Diwali"},
        "USDTHB": {"TH-Songkran", "TH-Labor-Coronation"},
        "USDIDR": {"ID-Lebaran"},
        "USDMYR": {"Lunar-New-Year", "MY-Hari-Raya"},
        "USDPHP": {"PH-Holy-Week", "PH-Christmas"},
    }
    for pair, required_sigs in expected_by_pair.items():
        turns = TurnPredictor.resolve_turns(
            pair=pair,
            start_date=dt.date(2026, 1, 1),
            end_date=dt.date(2026, 12, 31),
            spot=100.0,
            turn_profile="core",
        )
        sigs = {t["signature"] for t in turns}
        missing = required_sigs - sigs
        assert not missing, f"{pair} missing expected local signatures {missing}; got {sorted(sigs)}"


def test_fx_points_engine_core_turn_profile_curve_for_china():
    """FXPointsEngine.get_turn_analysis with turn_profile='core' builds full China local-holiday curve."""
    engine = FXPointsEngine()
    res = engine.get_turn_analysis(
        pair="USDCNH",
        val_date=dt.date(2026, 1, 1),
        days_lookahead=365,
        turn_profile="core",
    )
    assert res["success"] is True
    sigs = set(res["df_turns"]["Signature"].tolist())
    assert {"Lunar-New-Year", "CN-Qingming", "CN-Labor-Day", "CN-Dragon-Boat", "CN-Mid-Autumn", "CN-Golden-Week"}.issubset(sigs)



def test_turn_validity_statistical_test_tn_and_multi_tenor():
    """Verify empirical special-vs-neighbor validity stats on T/N and 1W/1M entry steps."""
    # 1. EURUSD & USDJPY long T/N history
    res_eur = TurnPredictor.validate_historical_turns("EURUSD", lookback_years=6)
    df_eur = res_eur["tn_validity_df"]
    assert not df_eur.empty
    ye_eur = df_eur[df_eur["signature"] == "Year-End"].iloc[0]
    assert ye_eur["n_obs"] >= 4
    assert ye_eur["validity_status"] in ("VALID_SIGNIFICANT", "DIRECTIONAL")
    assert ye_eur["median_bps"] > 20.0
    imm_eur = df_eur[df_eur["signature"] == "IMM"].iloc[0]
    assert imm_eur["validity_status"] == "WEAK_OR_NOISE"

    res_jpy = TurnPredictor.validate_historical_turns("USDJPY", lookback_years=6)
    df_jpy = res_jpy["tn_validity_df"]
    assert not df_jpy.empty
    q2_jpy = df_jpy[df_jpy["signature"] == "Quarter-End-Q2"].iloc[0]
    assert q2_jpy["validity_status"] in ("VALID_SIGNIFICANT", "DIRECTIONAL")
    assert q2_jpy["median_bps"] < 0.0

    # 2. USDCNH single-year China local holidays produce finite event_z vs neighboring dates
    res_cnh = TurnPredictor.validate_historical_turns("USDCNH", lookback_years=2, turn_profile="core")
    assert not res_cnh["tn_events_df"].empty
    assert "event_z" in res_cnh["tn_events_df"].columns
    assert not res_cnh["tenor_validity_df"].empty

    # 3. USDKRW lacks TN in DB but still produces 1M/1W entry-step validity stats
    res_krw = TurnPredictor.validate_historical_turns("USDKRW", lookback_years=3, turn_profile="core")
    assert not res_krw["tenor_validity_df"].empty
    assert {"1M", "1W"}.issubset(set(res_krw["tenor_validity_df"]["horizon"]))


def test_turn_evolution_1m_1w_daily_to_tn():
    """Verify contemporaneous turn pricing across 1M (-20bd), 1W (-5bd), daily, S/N, and realized T/N (0bd)."""
    # 1. EURUSD 2024-12-31 Year-End (accrual_days = 2d)
    evo_eur = TurnPredictor.track_turn_evolution("EURUSD", signature="Year-End", lookback_years=4)
    assert evo_eur["n_events"] >= 2
    cp_eur = evo_eur["checkpoints_df"]
    assert {
        "accrual_days",
        "1M Out (-20bd)", "1W Out (-5bd)", "1D Out (-1bd)", "Realized T/N (0bd)",
        "Drift 1M->TN (bps)", "Drift 1W->TN (bps)",
        "1M Out (pts)", "1W Out (pts)", "S/N (pts)", "T/N (pts)",
        "Drift 1M->TN (pts)", "Drift 1W->TN (pts)",
    }.issubset(cp_eur.columns)
    assert {"median_1m_pts", "median_1w_pts", "median_sn_pts", "median_tn_pts"}.issubset(
        evo_eur["signature_evolution_df"].columns
    )
    eur24 = cp_eur[cp_eur["turn_start"].astype(str) == "2024-12-31"].iloc[0]
    assert int(eur24["accrual_days"]) == 2
    for col in ("1M Out (pts)", "1W Out (pts)", "S/N (pts)", "T/N (pts)"):
        assert 0.8 <= float(eur24[col]) <= 2.3, f"EURUSD 2024-12-31 {col}={eur24[col]}"
    assert abs(float(eur24["T/N (pts)"]) - float(eur24["1W Out (pts)"])) < 0.6
    eur24_daily = evo_eur["daily_evolution_df"]
    eur24_win = eur24_daily[
        (eur24_daily["turn_start"].astype(str) == "2024-12-31")
        & (eur24_daily["bdays_to_turn"].between(-20, -6))
    ]
    assert (eur24_win["implied_1m_pts"].dropna() > 0.5).all()

    # 2. USDJPY Year-End & JP-Fiscal-Half-Year
    evo_jpy = TurnPredictor.track_turn_evolution("USDJPY", lookback_years=5, turn_profile="core")
    assert evo_jpy["n_events"] >= 3
    df_daily = evo_jpy["daily_evolution_df"]
    df_cp = evo_jpy["checkpoints_df"]
    assert not df_daily.empty
    assert not df_cp.empty
    assert (-20 in set(df_daily["bdays_to_turn"])) and (0 in set(df_daily["bdays_to_turn"]))
    assert df_cp["Realized T/N (0bd)"].notna().any()

    jpy25 = df_cp[df_cp["turn_start"].astype(str) == "2025-12-30"].iloc[0]
    assert int(jpy25["accrual_days"]) == 6
    assert -6.5 <= float(jpy25["1M Out (pts)"]) <= -0.8
    assert -6.5 <= float(jpy25["1W Out (pts)"]) <= -1.5
    assert -5.5 <= float(jpy25["S/N (pts)"]) <= -2.0
    assert float(jpy25["T/N (pts)"]) < -10.0
    jpy25_win = df_daily[
        (df_daily["turn_start"].astype(str) == "2025-12-30")
        & (df_daily["bdays_to_turn"].between(-20, -6))
    ]
    assert jpy25_win["implied_1m_pts"].dropna().between(-5.0, -0.8).all()

    jpy_hy = df_cp[(df_cp["turn_start"].astype(str) == "2026-09-30") & (df_cp["signature"] == "JP-Fiscal-Half-Year")].iloc[0]
    assert int(jpy_hy["accrual_days"]) == 1
    assert -0.8 <= float(jpy_hy["1W Out (pts)"]) <= -0.1
    assert -0.8 <= float(jpy_hy["T/N (pts)"]) <= -0.1
    assert abs(float(jpy_hy["T/N (pts)"]) - float(jpy_hy["1W Out (pts)"])) < 0.4

    # 3. USDCNH 2026 CN-Mid-Autumn (4d) & CN-Qingming (5d)
    evo_cnh = TurnPredictor.track_turn_evolution("USDCNH", lookback_years=2, turn_profile="core")
    assert evo_cnh["n_events"] >= 2
    cp_cnh = evo_cnh["checkpoints_df"]
    assert not cp_cnh.empty
    cnh_ma = cp_cnh[(cp_cnh["signature"] == "CN-Mid-Autumn") & (cp_cnh["turn_start"].astype(str).str.startswith("2026-09"))].iloc[0]
    assert int(cnh_ma["accrual_days"]) == 4
    assert -4.0 <= float(cnh_ma["T/N (pts)"]) <= 0.5
    cnh_qm = cp_cnh[(cp_cnh["signature"] == "CN-Qingming") & (cp_cnh["turn_start"].astype(str).str.startswith("2026-04"))].iloc[0]
    assert -12.0 <= float(cnh_qm["1W Out (pts)"]) <= -2.0


def test_fx_points_engine_get_turn_validity_and_evolution():
    """Verify FXPointsEngine.get_turn_validity_and_evolution returns valid metrics and charts."""
    engine = FXPointsEngine()
    res = engine.get_turn_validity_and_evolution("USDJPY", signature="Year-End", lookback_years=5)
    assert res["success"] is True
    assert not res["tn_validity_df"].empty
    assert not res["tenor_validity_df"].empty
    assert not res["checkpoints_df"].empty
    assert res["fig_validity"] is not None
    assert res["fig_evolution"] is not None



def test_non_holiday_regulatory_tax_and_seasonality_turns():
    """Verify non-holiday regulatory, tax-fiscal, and seasonality turns and drivers."""
    from src.strategies.turn_detector import get_turns_in_interval

    # China CNH with 'core' includes Regulatory + Tax-Fiscal + Holiday (zero Month-End/IMM)
    core_cnh = TurnPredictor.resolve_turns(
        "USDCNH", dt.date(2026, 1, 1), dt.date(2026, 12, 31), spot=7.25, turn_profile="core"
    )
    drivers_core = {t.get("turn_driver") for t in core_cnh}
    sigs_core = {t.get("signature") for t in core_cnh}
    assert {"Regulatory", "Tax-Fiscal", "Holiday"}.issubset(drivers_core)
    assert {"CN-Tax-MLF", "US-Corp-Tax"}.issubset(sigs_core)
    assert "Seasonality" not in drivers_core

    # 'seasonality' profile adds Gotobi/LPR/Post-Month-End-Reset
    seas_jpy = TurnPredictor.resolve_turns(
        "USDJPY", dt.date(2026, 1, 1), dt.date(2026, 3, 31), spot=154.0, turn_profile="seasonality"
    )
    sigs_jpy = {t["signature"] for t in seas_jpy}
    assert any(s.startswith("JP-Gotobi") for s in sigs_jpy)
    assert "Post-Month-End-Reset" in sigs_jpy
    assert {"Regulatory", "Seasonality"}.issubset({t.get("turn_driver") for t in seas_jpy})

    # India advance tax
    in_turns = get_turns_in_interval(dt.date(2026, 1, 1), dt.date(2026, 12, 31), pair="USDINR", turn_profile="core")
    assert any(t["signature"] == "IN-Advance-Tax" and t["turn_driver"] == "Tax-Fiscal" for t in in_turns)


def test_exact_tn_value_window_alignment():
    """Verify single-leg settlement holiday T/N value windows match market calendar."""
    from src.strategies.turn_detector import get_tn_value_window

    # Good Friday 2024-03-29: US closed, JP open -> USDJPY 2024-03-28 T/N spans 3d (Mar 29 -> Apr 1)
    vs_jpy, ve_jpy, pdays_jpy = get_tn_value_window(dt.date(2024, 3, 28), pair="USDJPY")
    assert vs_jpy == dt.date(2024, 3, 29)
    assert ve_jpy == dt.date(2024, 4, 1)
    assert pdays_jpy == 3

    # CN Mid-Autumn Sep 24-25 2026: CN closed, US open -> USDCNH 2026-09-23 T/N spans 4d (Sep 24 -> Sep 28)
    vs_cnh1, ve_cnh1, pdays_cnh1 = get_tn_value_window(dt.date(2026, 9, 23), pair="USDCNH")
    assert vs_cnh1 == dt.date(2026, 9, 24)
    assert ve_cnh1 == dt.date(2026, 9, 28)
    assert pdays_cnh1 == 4

    # CN Golden Week Oct 1-7 2026: USDCNH 2026-09-29 T/N spans 8d (Sep 30 -> Oct 8)
    vs_cnh2, ve_cnh2, pdays_cnh2 = get_tn_value_window(dt.date(2026, 9, 29), pair="USDCNH")
    assert vs_cnh2 == dt.date(2026, 9, 30)
    assert ve_cnh2 == dt.date(2026, 10, 8)
    assert pdays_cnh2 == 8


def test_empirical_non_holiday_turn_discovery():
    """Verify bottom-up discovery detects non-holiday regulatory/seasonality patterns in DB history."""
    for pair in ("EURUSD", "USDJPY", "USDCNH"):
        disc = TurnPredictor.discover_empirical_turns(pair, lookback_years=6)
        assert disc["n_obs_total"] >= 100
        assert not disc["eom_offset_df"].empty
        assert not disc["dom_seasonality_df"].empty
        assert "is_significant" in disc["eom_offset_df"].columns

    engine = FXPointsEngine()
    res = engine.get_turn_validity_and_evolution("EURUSD", signature="Year-End", lookback_years=6)
    assert not res["eom_offset_df"].empty
    assert not res["dom_seasonality_df"].empty
    assert "discovered_turns_df" in res
    assert "top_anomalies_df" in res


def test_turn_accrual_lands_inside_turn_window_not_preceding_day():
    """Turn jumps must accrue across [turn_start -> turn_end], never on the preceding business day."""
    # Case A: USDCNH CN-Golden-Week 2026-09-30 -> 2026-10-08
    gw_turns = TurnPredictor.resolve_turns(
        "USDCNH", dt.date(2026, 9, 25), dt.date(2026, 10, 30), spot=7.10, turn_profile="core"
    )
    gw_item = [t for t in gw_turns if t["signature"] == "CN-Golden-Week"][0]
    j_gw = float(gw_item["jump_points"])
    lad_gw = FXForwardPricer.build_daily_points_ladder(
        spot=7.10,
        pair="USDCNH",
        val_date=dt.date(2026, 9, 25),
        days_lookahead=35,
        pillar_dates=[dt.date(2026, 9, 29), dt.date(2026, 10, 8), dt.date(2026, 10, 29)],
        pillar_points=[0.0, -35.0, -140.0],
        turns=gw_turns,
    )
    df_gw = pd.DataFrame(lad_gw).set_index("date")
    pre_gw_step = float(df_gw.loc[dt.date(2026, 9, 30), "forward_points"] - df_gw.loc[dt.date(2026, 9, 29), "forward_points"])
    gw_roll = float(df_gw.loc[dt.date(2026, 10, 8), "forward_points"] - df_gw.loc[dt.date(2026, 9, 30), "forward_points"])
    assert abs(pre_gw_step - (-35.0 - j_gw) / 9.0) < 1e-2
    assert abs((gw_roll - 8.0 * pre_gw_step) - j_gw) < 1e-2
    assert bool(df_gw.loc[dt.date(2026, 9, 30), "is_turn"]) is False
    assert bool(df_gw.loc[dt.date(2026, 10, 8), "is_turn"]) is True

    # Case B: USDCNH Year-End 2026-12-31 -> 2027-01-04
    ye_turns = TurnPredictor.resolve_turns(
        "USDCNH", dt.date(2026, 12, 4), dt.date(2027, 1, 15), spot=6.67, turn_profile="core"
    )
    ye_item = [t for t in ye_turns if t["signature"] == "Year-End"][0]
    j_ye = float(ye_item["jump_points"])
    lad_ye = FXForwardPricer.build_daily_points_ladder(
        spot=6.67,
        pair="USDCNH",
        val_date=dt.date(2026, 12, 4),
        days_lookahead=40,
        pillar_dates=[dt.date(2026, 12, 8), dt.date(2026, 12, 15), dt.date(2027, 1, 8)],
        pillar_points=[0.0, -39.0, -172.0],
        turns=ye_turns,
    )
    df_ye = pd.DataFrame(lad_ye).set_index("date")
    step_dec30 = float(df_ye.loc[dt.date(2026, 12, 30), "forward_points"] - df_ye.loc[dt.date(2026, 12, 29), "forward_points"])
    step_dec31 = float(df_ye.loc[dt.date(2026, 12, 31), "forward_points"] - df_ye.loc[dt.date(2026, 12, 30), "forward_points"])
    ye_roll = float(df_ye.loc[dt.date(2027, 1, 4), "forward_points"] - df_ye.loc[dt.date(2026, 12, 31), "forward_points"])
    assert abs(step_dec31 - step_dec30) < 1e-2
    assert abs((ye_roll - 4.0 * step_dec30) - j_ye) < 1e-2


def test_signature_specific_turns_do_not_fallback_to_generic_quarter_end_and_spot_anchored():
    """CN-Golden-Week must match exact signature analogs or its positive prior (never generic Quarter-End), and get_turn_analysis anchors Spot=0."""
    turns = TurnPredictor.resolve_turns(
        "USDCNH", dt.date(2026, 9, 1), dt.date(2026, 10, 15), spot=7.10, turn_profile="core"
    )
    gw = [t for t in turns if t["signature"] == "CN-Golden-Week"][0]
    assert gw["source"] in ("historical_similar", "model_default")
    assert gw["match_tier"] in ("pair_signature", "prior")
    assert all(a["signature"] == "CN-Golden-Week" for a in gw["historical_analogs"])
    assert float(gw["jump_points"]) > 0.0

    fwdscanner._run_analysis_cache.clear()
    engine = FXPointsEngine()
    res = engine.get_turn_analysis(
        "USDCNH", val_date=dt.date(2026, 12, 4), days_lookahead=45, turn_profile="core"
    )
    assert res["success"] is True
    dl = res["df_ladder"].set_index("date")
    assert dt.date(2026, 12, 8) in dl.index
    assert abs(float(dl.loc[dt.date(2026, 12, 8), "forward_points"])) < 1e-4


def test_usdhkd_hibor_and_usdcnh_ndirs_multi_tenor_curves():
    """Verify USDHKD uses HIHD03M HIBOR cash curve and USDCNH uses CNY Offshore NDIRS curve."""
    from src.strategies.fwdscanner import CURVE_INFO, fetch_curve_for_ccy

    fwdscanner._run_analysis_cache.clear()
    assert CURVE_INFO["HKD"]["fallback"]["3M"] == "HIHD03M Index"
    assert CURVE_INFO["CNH"]["name"] == "CNY NDIRS"
    assert CURVE_INFO["CNH"]["fallback"]["3M"] == "CCSWNIC Curncy"
    assert CURVE_INFO["CNH"]["fallback"]["1Y"] == "CCSWNI1 Curncy"

    hkd_c = fetch_curve_for_ccy("HKD")
    assert isinstance(hkd_c, dict) and "3M" in hkd_c and len(hkd_c) >= 2
    assert 2.0 <= float(hkd_c["3M"]) <= 6.0

    cnh_c = fetch_curve_for_ccy("CNH")
    assert isinstance(cnh_c, dict) and "1Y" in cnh_c and len(cnh_c) >= 4
    assert 0.5 <= float(cnh_c["1Y"]) <= 4.0

    engine = FXPointsEngine()
    res_hkd = engine.get_forward_scanner_analysis("USDHKD")
    assert res_hkd["success"] is True
    df_hkd = res_hkd["df_styled"].data
    assert "HIBOR (%)" in df_hkd.columns
    assert df_hkd["HIBOR (%)"].dropna().nunique() > 1
    assert df_hkd["Basis (%)"].notna().any()

    res_cnh = engine.get_forward_scanner_analysis("USDCNH")
    assert res_cnh["success"] is True
    df_cnh = res_cnh["df_styled"].data
    assert "CNY NDIRS (%)" in df_cnh.columns
    assert df_cnh["CNY NDIRS (%)"].dropna().nunique() > 1
    assert df_cnh["Basis (%)"].notna().any()


def test_fwdscanner_and_rates_curve_engine_share_canonical_loader():
    """Verify ForwardScanner and RatesCurveEngine resolve identical live/DB curves without stale USD 5.30%."""
    from src.analytics.engines.rates_curve_engine import RatesCurveEngine
    from src.pricing.rates.live_curve_loader import clear_rate_curve_cache
    from src.strategies.fwdscanner import CURVE_INFO, fetch_curve_for_ccy

    clear_rate_curve_cache()
    rates_engine = RatesCurveEngine()

    for ccy in ("USD", "HKD", "CNH"):
        fwd_curve = fetch_curve_for_ccy(ccy)
        eng_curve, eng_source = rates_engine.fetch_rates(ccy, max_tenor_years=5.0)
        assert fwd_curve == eng_curve
        assert eng_source in ("bloomberg", "canonical_db")
        assert len(fwd_curve) >= 5

    # USD SOFR must come from real USOSFR*/SOFRRATE pillars (~3.0%-5.0%), never the old stale 5.30% YCSW0490 fallback
    assert CURVE_INFO["USD"]["bbg_curve"] is None
    assert CURVE_INFO["USD"]["fallback"]["3M"] == "USOSFRC Curncy"
    usd_curve = fetch_curve_for_ccy("USD")
    assert "ON" in usd_curve and "1Y" in usd_curve
    assert all(3.0 <= float(v) <= 5.0 for v in usd_curve.values())
    assert abs(float(usd_curve.get("1M", usd_curve["ON"])) - 5.30) > 0.25
