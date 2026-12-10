# -*- coding: utf-8 -*-
"""Unit & integration tests for Bloomberg BFIX Active Asia T/N Rolling Window (09:00-12:00 Local).

Covers:
  - Per-hub 09:00-12:00 local -> Tokyo Txxx cut mappings across all 11 Asian pairs
  - Explicit cut override (e.g. close_cut="T090" -> CNHTN T090 Curncy, USDCNH T090 Curncy)
  - NDF swap-point vs '+' outright exclusion safety and unpublished roll tenors
  - Multi-cut aggregation (median / mean / primary) and window_dispersion_pts
  - FXPointsEngine strict timestamp matching, mismatch degradation warning, strict_bfix fail-closed
  - Removal of `else 1.0` latest_spot fallback in fx_points_engine.py
  - TurnPredictor BFIX provenance, cache isolation, and strict fail-closed on NDF without rolls
  - ForwardScanner.compute_roll_monitor & RollMonitorEngine BFIX forwarding and provenance
  - Live canonical DB verification of ingested BFIX cuts (read-only, allow_ingest=False)
"""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import pytest

from src.data.fx_bfix_windows import (
    ASIA_BFIX_HUB_WINDOWS,
    ASIA_BFIX_UNIVERSE,
    ASIA_DELIVERABLE_PAIRS,
    ASIA_NDF_PAIRS,
    aggregate_bfix_window_series,
    build_bfix_fwd_tickers,
    build_bfix_outright_ticker,
    build_bfix_spot_ticker,
    build_verified_ingestion_tickers,
    get_bfix_hub_window,
    is_explicit_bfix_cut,
    resolve_bfix_cuts,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _make_wide_history(dates: pd.DatetimeIndex, cols: dict[str, np.ndarray | list[float] | float]) -> pd.DataFrame:
    data = {}
    for sym, vals in cols.items():
        if np.isscalar(vals):
            data[sym] = np.full(len(dates), float(vals), dtype=float)
        else:
            data[sym] = np.asarray(vals, dtype=float)
    df = pd.DataFrame(data, index=dates)
    df.index.name = "trade_date"
    return df


def _make_long_history(dates: pd.DatetimeIndex, cols: dict[str, np.ndarray | list[float] | float]) -> pd.DataFrame:
    wide = _make_wide_history(dates, cols)
    rows = []
    for sym in wide.columns:
        sub = pd.DataFrame(
            {
                "symbol": sym,
                "trade_date": wide.index,
                "close_price": wide[sym].to_numpy(dtype=float),
            }
        )
        rows.append(sub)
    return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame(columns=["symbol", "trade_date", "close_price"])


# =============================================================================
# 1. Registry: 11-pair hub mappings, cut overrides, Hxxx/Sxxx rejection
# =============================================================================


def test_bfix_hub_window_mappings_all_11_pairs_and_overrides():
    assert len(ASIA_BFIX_UNIVERSE) == 11
    assert len(ASIA_DELIVERABLE_PAIRS) == 5
    assert len(ASIA_NDF_PAIRS) == 6

    expected = {
        # UTC+9: 09:00-12:00 local = T090..T120 JST
        "USDJPY": (9.0, ("T090", "T093", "T100", "T103", "T110", "T113", "T120"), "JPY", False),
        "USDKRW": (9.0, ("T090", "T093", "T100", "T103", "T110", "T113", "T120"), "KWN", True),
        # UTC+8: 09:00-12:00 local = T100..T130 JST
        "USDCNH": (8.0, ("T100", "T103", "T110", "T113", "T120", "T123", "T130"), "CNH", False),
        "USDHKD": (8.0, ("T100", "T103", "T110", "T113", "T120", "T123", "T130"), "HKD", False),
        "USDSGD": (8.0, ("T100", "T103", "T110", "T113", "T120", "T123", "T130"), "SGD", False),
        "USDTWD": (8.0, ("T100", "T103", "T110", "T113", "T120", "T123", "T130"), "NTN", True),
        "USDMYR": (8.0, ("T100", "T103", "T110", "T113", "T120", "T123", "T130"), "MRN", True),
        "USDPHP": (8.0, ("T100", "T103", "T110", "T113", "T120", "T123", "T130"), "PPN", True),
        # UTC+7: 09:00-12:00 local = T110..T140 JST
        "USDTHB": (7.0, ("T110", "T113", "T120", "T123", "T130", "T133", "T140"), "THB", False),
        "USDIDR": (7.0, ("T110", "T113", "T120", "T123", "T130", "T133", "T140"), "IHN", True),
        # UTC+5:30: 09:00-12:00 local = T123..T153 JST
        "USDINR": (5.5, ("T123", "T130", "T133", "T140", "T143", "T150", "T153"), "IRN", True),
    }

    for pair, (offset, cuts, fwd_pfx, is_ndf) in expected.items():
        hub = get_bfix_hub_window(pair)
        assert hub.utc_offset_hours == offset
        assert hub.local_window == "09:00-12:00"
        assert hub.bfix_cuts == cuts
        assert hub.primary_cut in cuts
        assert hub.fwd_prefix == fwd_pfx
        assert hub.is_ndf is is_ndf
        assert resolve_bfix_cuts(pair, "ASIA_TN_WINDOW") == cuts
        assert resolve_bfix_cuts(pair, "ASIA_CLOSE") == cuts
        assert resolve_bfix_cuts(pair, None) == cuts
        assert resolve_bfix_cuts(pair, "BGN") == ()
        assert resolve_bfix_cuts(pair, "DAILY_CLOSE") == ()

    # Explicit cut override (e.g. T090 -> CNHTN T090 Curncy, USDCNH T090 Curncy)
    assert resolve_bfix_cuts("USDCNH", "T090") == ("T090",)
    assert resolve_bfix_cuts("USD/CNH", "t090") == ("T090",)
    assert build_bfix_spot_ticker("USDCNH", "T090") == "USDCNH T090 Curncy"
    assert build_bfix_fwd_tickers("USDCNH", "TN", "T090") == ["CNHTN T090 Curncy"]
    assert build_bfix_fwd_tickers("USDCNH", "1M", "T090") == ["CNH1M T090 Curncy"]

    # Bloomberg rejects Hxxx / Sxxx with BAD_SEC -> must NOT be accepted as explicit cuts
    for bad in ("H090", "S100", "T240", "T095", "INVALID"):
        assert not is_explicit_bfix_cut(bad)
        with pytest.raises(ValueError):
            resolve_bfix_cuts("USDCNH", bad)

    # FWD_TICKER_PREFIX in fwdscanner matches registry across all 11 pairs
    from src.strategies.fwdscanner import FWD_TICKER_PREFIX

    for pair in ASIA_BFIX_UNIVERSE:
        assert FWD_TICKER_PREFIX[pair] == ASIA_BFIX_HUB_WINDOWS[pair].fwd_prefix


def test_ndf_plus_outright_exclusion_and_roll_availability():
    # Default include_outright=False must NEVER emit '+' outright tickers for swap points
    for pair in ASIA_NDF_PAIRS:
        hub = get_bfix_hub_window(pair)
        pts = build_bfix_fwd_tickers(pair, "1M", hub.primary_cut)
        assert pts == [f"{hub.fwd_prefix}1M {hub.primary_cut} Curncy"]
        assert all("+" not in t for t in pts)

        with_out = build_bfix_fwd_tickers(pair, "1M", hub.primary_cut, include_outright=True)
        assert build_bfix_outright_ticker(pair, "1M", hub.primary_cut) == f"{hub.fwd_prefix}+1M {hub.primary_cut} Curncy"
        assert with_out == [f"{hub.fwd_prefix}1M {hub.primary_cut} Curncy", f"{hub.fwd_prefix}+1M {hub.primary_cut} Curncy"]

    # Verified unpublished BFIX ON/TN/SN pairs return [] (never send BAD_SEC roll tickers)
    for pair in ("USDKRW", "USDTWD", "USDINR", "USDIDR"):
        for rt in ("ON", "TN", "SN"):
            assert build_bfix_fwd_tickers(pair, rt, get_bfix_hub_window(pair).primary_cut) == []

    # Onshore roll vs offshore NDF split pairs
    assert build_bfix_fwd_tickers("USDMYR", "TN", "T100") == ["MYRTN T100 Curncy"]
    assert build_bfix_fwd_tickers("USDMYR", "1M", "T100") == ["MRN1M T100 Curncy"]
    assert get_bfix_hub_window("USDMYR").roll_is_onshore_basis is True
    assert build_bfix_fwd_tickers("USDPHP", "TN", "T100") == ["PHPTN T100 Curncy"]
    assert build_bfix_fwd_tickers("USDPHP", "SN", "T100") == []  # unpublished on PHP
    assert get_bfix_hub_window("USDPHP").roll_is_onshore_basis is True

    # USDTWD does not publish 12M NDF BFIX
    assert "12M" not in get_bfix_hub_window("USDTWD").available_fwd_tenors

    # Verified ingestion matrix has zero '+' outright tickers
    ing = build_verified_ingestion_tickers()
    all_syms = [s for syms in ing.values() for s in syms]
    assert len(all_syms) == 718
    assert all("+" not in s for s in all_syms)


# =============================================================================
# 2. Multi-cut Window Aggregation & Dispersion
# =============================================================================


def test_aggregate_bfix_window_series_modes_and_dispersion():
    idx = pd.bdate_range("2026-01-05", periods=3)
    cut_map = {
        "T100": pd.Series([-6.0, -5.0, -4.0], index=idx),
        "T110": pd.Series([-5.0, -4.0, -3.0], index=idx),
        "T120": pd.Series([-1.0, -2.0, -1.0], index=idx),
    }

    med, disp_m, act_m = aggregate_bfix_window_series(cut_map, window_agg="median", primary_cut="T110")
    assert list(med.values) == pytest.approx([-5.0, -4.0, -3.0])
    assert list(disp_m.values) == pytest.approx([5.0, 3.0, 3.0])
    assert act_m == "MEDIAN(T100,T110,T120)"

    mean, disp_a, act_a = aggregate_bfix_window_series(cut_map, window_agg="mean", primary_cut="T110")
    assert list(mean.values) == pytest.approx([-4.0, -11.0 / 3.0, -8.0 / 3.0])
    assert list(disp_a.values) == pytest.approx([5.0, 3.0, 3.0])
    assert act_a == "MEAN(T100,T110,T120)"

    prim, disp_p, act_p = aggregate_bfix_window_series(cut_map, window_agg="primary", primary_cut="T120")
    assert list(prim.values) == pytest.approx([-1.0, -2.0, -1.0])
    assert list(disp_p.values) == pytest.approx([5.0, 3.0, 3.0])
    assert act_p == "T120"

    # Single cut -> zero dispersion and exact cut code
    s_out, s_disp, s_act = aggregate_bfix_window_series({"T090": cut_map["T100"]}, window_agg="median")
    assert s_act == "T090"
    assert list(s_disp.values) == pytest.approx([0.0, 0.0, 0.0])
    assert list(s_out.values) == pytest.approx([-6.0, -5.0, -4.0])

    # Empty map & invalid agg mode
    e_out, e_disp, e_act = aggregate_bfix_window_series({})
    assert e_out.empty and e_disp.empty and e_act is None
    with pytest.raises(ValueError):
        aggregate_bfix_window_series(cut_map, window_agg="invalid_mode")


# =============================================================================
# 3. FXPointsEngine: Strict Timestamp Matching & No `else 1.0` Spot Fallback
# =============================================================================


def _patch_dao_wide(dates: pd.DatetimeIndex, cols: dict[str, np.ndarray | list[float] | float]):
    """Patch the UnifiedDAO singleton's market methods (catches both local and module-level aliases)."""
    from src.data import unified_dao as _real_dao

    wide = _make_wide_history(dates, cols) if cols else pd.DataFrame()

    def _query(symbols=(), **kwargs):
        if wide.empty:
            return MagicMock(data=pd.DataFrame())
        keep = [s for s in symbols if s in wide.columns]
        if not keep:
            return MagicMock(data=pd.DataFrame())
        return MagicMock(data=wide[list(dict.fromkeys(keep))].copy())

    mock_market = MagicMock()
    mock_market.ensure_history.side_effect = _query
    mock_market.history.side_effect = _query
    mock_market.latest_quotes.return_value = MagicMock(data=pd.DataFrame())
    return patch.object(_real_dao, "market", mock_market)


def test_fx_points_engine_strict_timestamp_matching_and_degradation():
    from src.analytics.engines.fx_points_engine import FXPointsEngine

    dates = pd.bdate_range("2026-01-05", periods=90)
    # 3 matched cuts (T100, T110, T120) for USDCNH Spot, TN, 1W, 1M
    cols = {
        "USDCNH T100 Curncy": 7.10,
        "USDCNH T110 Curncy": 7.11,
        "USDCNH T120 Curncy": 7.14,
        "CNHTN T100 Curncy": -6.0,
        "CNHTN T110 Curncy": -5.0,
        "CNHTN T120 Curncy": -2.0,  # spread = 4.0 pts
        "CNH1W T100 Curncy": -42.0,
        "CNH1W T110 Curncy": -35.0,
        "CNH1W T120 Curncy": -14.0,
        "CNH1M T100 Curncy": -180.0,
        "CNH1M T110 Curncy": -150.0,
        "CNH1M T120 Curncy": -60.0,
        # Single explicit T090 cut
        "USDCNH T090 Curncy": 7.09,
        "CNHTN T090 Curncy": -5.5,
        "CNH1W T090 Curncy": -38.5,
        "CNH1M T090 Curncy": -165.0,
    }
    engine = FXPointsEngine()

    with _patch_dao_wide(dates, cols):
        res_win = engine.evaluate_asia_close_realized_points(
            "USDCNH", lookback_days=120, target_tenor="1M", roll_tenor="TN",
            close_cut="ASIA_TN_WINDOW", window_agg="median", strict_bfix=True,
        )
        assert res_win["success"] is True
        assert res_win["timestamp_matched"] is True
        assert res_win["close_cut_source"] == "explicit_bfix_window"
        assert res_win["bfix_hub"] == "Hong Kong / CNH"
        assert res_win["local_window"] == "09:00-12:00"
        assert set(res_win["bfix_cuts_loaded"]) == {"T100", "T110", "T120"}
        assert float(res_win["tn_dispersion_pts"]) == pytest.approx(4.0, abs=1e-6)
        assert float(res_win["window_dispersion_pts"]) > 0.0

        # Explicit T090 override
        res_t090 = engine.evaluate_asia_close_realized_points(
            "USDCNH", lookback_days=120, target_tenor="1M", roll_tenor="TN",
            close_cut="T090", strict_bfix=True,
        )
        assert res_t090["success"] is True
        assert res_t090["timestamp_matched"] is True
        assert res_t090["close_cut_source"] == "explicit_bfix_cut"
        assert res_t090["active_cut_used"] == "T090"
        assert float(res_t090["window_dispersion_pts"]) == pytest.approx(0.0, abs=1e-9)
        assert float(res_t090["spot"]) == pytest.approx(7.09, abs=1e-6)

    # Mismatched cuts: Spot on T100, TN on T110, Pillars only on generic BGN
    mismatched_cols = {
        "USDCNH T100 Curncy": 7.10,
        "CNHTN T110 Curncy": -5.0,
        "USDCNH Curncy": 7.12,
        "CNH1W Curncy": -35.0,
        "CNH1M Curncy": -150.0,
    }
    with _patch_dao_wide(dates, mismatched_cols):
        loose = engine.evaluate_asia_close_realized_points(
            "USDCNH", lookback_days=120, target_tenor="1M", roll_tenor="TN",
            close_cut="ASIA_TN_WINDOW", strict_bfix=False,
        )
        assert loose["timestamp_matched"] is False
        assert loose["data_status"] in ("DEGRADED", "UNAVAILABLE")
        assert loose.get("asia_close_warning")

        strict = engine.evaluate_asia_close_realized_points(
            "USDCNH", lookback_days=120, target_tenor="1M", roll_tenor="TN",
            close_cut="ASIA_TN_WINDOW", strict_bfix=True,
        )
        assert strict["success"] is False
        assert strict["data_status"] == "UNAVAILABLE"
        assert strict["close_cut_source"] == "unavailable"
        assert strict["timestamp_matched"] is False
        assert strict["spot"] is None

    # Unpublished NDF roll (USDKRW): strict with TN fails closed; strict curve-only (roll_tenor="") succeeds
    krw_cols = {
        "USDKRW T100 Curncy": 1350.0,
        "KWN1W T100 Curncy": 0.25,
        "KWN1M T100 Curncy": 0.90,
        "KWN3M T100 Curncy": 2.40,
    }
    with _patch_dao_wide(dates, krw_cols):
        krw_strict_tn = engine.evaluate_asia_close_realized_points(
            "USDKRW", lookback_days=120, target_tenor="1M", roll_tenor="TN",
            close_cut="ASIA_TN_WINDOW", strict_bfix=True,
        )
        assert krw_strict_tn["success"] is False
        assert krw_strict_tn["data_status"] == "UNAVAILABLE"

        krw_curve_only = engine.evaluate_asia_close_realized_points(
            "USDKRW", lookback_days=120, target_tenor="1M", roll_tenor="",
            close_cut="ASIA_TN_WINDOW", strict_bfix=True,
        )
        assert krw_curve_only["success"] is True
        assert krw_curve_only["timestamp_matched"] is True
        assert tuple(krw_curve_only["bfix_cuts_loaded"]) == ("T100",)


def test_fx_points_engine_removed_else_1_0_spot_fallback():
    """Verify missing, NaN, zero, or negative spot fails closed instead of defaulting latest_spot = 1.0."""
    from src.analytics.engines.fx_points_engine import FXPointsEngine

    src_text = (PROJECT_ROOT / "src/analytics/engines/fx_points_engine.py").read_text(encoding="utf-8")
    assert not re.search(r"latest_spot\s*=.*else\s+1\.0", src_text), "Found prohibited `latest_spot = ... else 1.0` fallback"

    dates = pd.bdate_range("2026-01-05", periods=40)
    tn_s = pd.Series(-5.0, index=dates)
    pillar_df = pd.DataFrame({"1W": -35.0, "1M": -150.0}, index=dates)
    engine = FXPointsEngine()

    for bad_spot in (
        pd.Series(dtype=float),
        pd.Series([np.nan] * len(dates), index=dates),
        pd.Series(0.0, index=dates),
        pd.Series(-5.0, index=dates),
    ):
        with _patch_dao_wide(dates, {}):
            res = engine.evaluate_asia_close_realized_points(
                "USDCNH",
                lookback_days=60,
                target_tenor="1M",
                roll_tenor="TN",
                close_cut="BGN",
                asia_close_tn_series=tn_s,
                asia_close_pillar_df=pillar_df,
                spot_series=bad_spot,
            )
        assert res["success"] is False
        assert res["spot"] is None
        assert res["data_status"] == "UNAVAILABLE"


# =============================================================================
# 4. TurnPredictor & ForwardScanner / RollMonitorEngine BFIX Support
# =============================================================================


def test_turn_predictor_bfix_provenance_cache_isolation_and_fail_closed():
    from src.pricing.turn_predictor import TurnPredictor

    dates = pd.bdate_range("2024-01-02", "2026-02-15")
    base_tn = np.full(len(dates), -5.0)
    # Inject a realistic Year-End jump so measure_historical_turns captures an analog
    ye_mask = (dates.month == 12) & (dates.day.isin([27, 28, 29, 30, 31]))
    base_tn_t090 = base_tn.copy()
    base_tn_t090[ye_mask] = 25.0
    base_tn_t100 = base_tn.copy()
    base_tn_t100[ye_mask] = 15.0
    base_tn_t110 = base_tn.copy()
    base_tn_t110[ye_mask] = 21.0

    cols = {
        "USDCNH T090 Curncy": 7.15,
        "CNHTN T090 Curncy": base_tn_t090,
        "USDCNH T100 Curncy": 7.16,
        "CNHTN T100 Curncy": base_tn_t100,
        "USDCNH T110 Curncy": 7.17,
        "CNHTN T110 Curncy": base_tn_t110,
    }
    TurnPredictor._HIST_CACHE.clear()
    try:
        with _patch_dao_wide(dates, cols):
            tn_90, sp_90 = TurnPredictor._fetch_short_tenor_history(
                "USDCNH", lookback_years=3, ref_date=dt.date(2026, 2, 15), bfix_cut="T090", strict_bfix=True
            )
            assert tn_90 is not None and sp_90 is not None
            prov_90 = tn_90.attrs.get("bfix_provenance", {})
            assert prov_90.get("timestamp_matched") is True
            assert prov_90.get("bfix_cut_used") == "T090"

            # Cache isolation: T100 returns distinct series from T090
            tn_100, _ = TurnPredictor._fetch_short_tenor_history(
                "USDCNH", lookback_years=3, ref_date=dt.date(2026, 2, 15), bfix_cut="T100", strict_bfix=True
            )
            assert tn_100 is not None
            assert tn_100.attrs["bfix_provenance"]["bfix_cut_used"] == "T100"
            assert not np.allclose(tn_90.to_numpy(), tn_100.to_numpy())

            # Rolling window mode attaches provenance onto measured analog dicts
            analogs = TurnPredictor.measure_historical_turns(
                "USDCNH", lookback_years=3, ref_date=dt.date(2026, 2, 15),
                use_asia_tn_window=True, window_agg="median", strict_bfix=True,
            )
            assert len(analogs) > 0
            sample = analogs[0]
            assert sample.get("timestamp_matched") is True
            assert sample.get("bfix_hub") == "Hong Kong / CNH"
            assert "bfix_cut_used" in sample

            # USDKRW has no published BFIX roll -> strict_bfix=True fails closed to []
            krw_analogs = TurnPredictor.measure_historical_turns(
                "USDKRW", lookback_years=2, ref_date=dt.date(2026, 2, 15),
                use_asia_tn_window=True, strict_bfix=True,
            )
            assert krw_analogs == []
    finally:
        TurnPredictor._HIST_CACHE.clear()


def test_forward_scanner_and_roll_monitor_engine_bfix_provenance():
    from src.analytics.engines.roll_monitor_engine import RollMonitorEngine
    from src.strategies.fwdscanner import ForwardScanner

    dates = pd.bdate_range("2026-01-05", periods=80)
    cols = {
        "USDCNH T090 Curncy": 7.10,
        "CNHTN T090 Curncy": -5.0,
        "CNH1W T090 Curncy": -35.0,
        "CNH1M T090 Curncy": -150.0,
        "USDCNH T100 Curncy": 7.11,
        "CNHTN T100 Curncy": -6.0,
        "CNH1W T100 Curncy": -42.0,
        "USDCNH T110 Curncy": 7.12,
        "CNHTN T110 Curncy": -4.0,
        "CNH1W T110 Curncy": -28.0,
        # Generic default series
        "USDCNH Curncy": 7.10,
        "CNHTN Curncy": -5.0,
        "CNH1W Curncy": -35.0,
    }

    with _patch_dao_wide(dates, cols):
        sc = ForwardScanner("USDCNH")
        # Default mode leaves legacy columns untouched (no BFIX Cut column)
        df_def = sc.compute_roll_monitor(roll_tenor="TN", target_tenor="1W", lookback_days=120)
        assert not df_def.empty
        assert "BFIX Cut" not in df_def.columns

        # Explicit T090 mode
        df_90 = sc.compute_roll_monitor(
            roll_tenor="TN", target_tenor="1W", lookback_days=120, bfix_cut="T090", strict_bfix=True
        )
        assert not df_90.empty
        assert "BFIX Cut" in df_90.columns and "Timestamp Matched" in df_90.columns
        assert bool(df_90["Timestamp Matched"].all()) is True
        prov_90 = df_90.attrs.get("bfix_provenance", {})
        assert prov_90.get("active_cut_used") == "T090"

        # Rolling window mode with dispersion == 2.0 pts on TN (-4 - (-6))
        df_win = sc.compute_roll_monitor(
            roll_tenor="TN", target_tenor="1W", lookback_days=120,
            use_asia_tn_window=True, window_agg="median", strict_bfix=True,
        )
        assert not df_win.empty
        assert df_win.attrs["bfix_provenance"]["timestamp_matched"] is True
        assert float(df_win["Window Dispersion (pts)"].iloc[-1]) == pytest.approx(2.0, abs=1e-6)

        # USDKRW strict fail-closed returns empty DataFrame tagged UNAVAILABLE
        sc_krw = ForwardScanner("USDKRW")
        df_krw = sc_krw.compute_roll_monitor(
            roll_tenor="TN", target_tenor="1M", lookback_days=120,
            use_asia_tn_window=True, strict_bfix=True,
        )
        assert df_krw.empty
        assert df_krw.attrs.get("data_status") == "UNAVAILABLE"

        # RollMonitorEngine threads BFIX kwargs and exposes bfix_provenance
        rme = RollMonitorEngine()
        single = rme.get_single_roll_analysis(
            "USDCNH", "1W", "TN", 120, bfix_cut="T090", strict_bfix=True
        )
        assert single.get("bfix_provenance", {}).get("active_cut_used") == "T090"
        multi = rme.get_multi_tenor_analysis(
            "USDCNH", "TN", 120, tenors=("1W", "1M"), bfix_cut="T090", strict_bfix=True
        )
        assert multi.get("success") is True or len(multi.get("results", multi.get("tenors", {}))) >= 1


# =============================================================================
# 5. Live Canonical DB Spot-Check (Read-Only, allow_ingest=False)
# =============================================================================


def test_live_canonical_db_bfix_window_spot_check():
    """Verify ingested Bloomberg BFIX cuts in pikachu_v2.daily_prices evaluate cleanly without hitting BBG."""
    from src.analytics.engines.fx_points_engine import FXPointsEngine

    engine = FXPointsEngine()
    probe = engine.evaluate_asia_close_realized_points(
        "USDCNH", lookback_days=365, target_tenor="1M", roll_tenor="TN",
        close_cut="T090", strict_bfix=True,
    )
    if not probe.get("success"):
        pytest.skip(f"Canonical BFIX DB rows not populated in this environment: {probe.get('error')}")

    assert probe["timestamp_matched"] is True
    assert probe["close_cut_source"] == "explicit_bfix_cut"
    assert probe["active_cut_used"] == "T090"
    assert probe["spot"] is not None and 5.0 < float(probe["spot"]) < 10.0

    win = engine.evaluate_asia_close_realized_points(
        "USDCNH", lookback_days=365, target_tenor="1M", roll_tenor="TN",
        close_cut="ASIA_TN_WINDOW", window_agg="median", strict_bfix=True,
    )
    assert win["success"] is True
    assert win["timestamp_matched"] is True
    assert len(win["bfix_cuts_loaded"]) == 7

    krw_curve = engine.evaluate_asia_close_realized_points(
        "USDKRW", lookback_days=365, target_tenor="1M", roll_tenor="",
        close_cut="ASIA_TN_WINDOW", window_agg="median", strict_bfix=True,
    )
    assert krw_curve["success"] is True
    assert krw_curve["timestamp_matched"] is True
    assert len(krw_curve["bfix_cuts_loaded"]) == 7


# =============================================================================
# 6. Three-Way Integration: TurnPredictor Remediation + FXPointsEngine + UI
# =============================================================================


def _find_dash_component(node, target_id: str):
    if node is None:
        return None
    if getattr(node, "id", None) == target_id:
        return node
    children = getattr(node, "children", None)
    if isinstance(children, (list, tuple)):
        for ch in children:
            found = _find_dash_component(ch, target_id)
            if found is not None:
                return found
    elif children is not None:
        return _find_dash_component(children, target_id)
    return None


def test_merged_turn_predictor_bfix_and_remediation_coexist():
    """Verify BFIX cut/window loading coexists with all 5 TurnPredictor remediation safeguards."""
    import inspect
    from src.pricing.turn_predictor import TurnPredictor

    dates = pd.bdate_range("2024-01-02", "2026-02-15")
    base_tn = np.full(len(dates), -5.0)
    ye_mask = (dates.month == 12) & (dates.day.isin([27, 28, 29, 30, 31]))
    tn_t090 = base_tn.copy()
    tn_t090[ye_mask] = 28.0
    tn_t100 = base_tn.copy()
    tn_t100[ye_mask] = 16.0
    tn_t110 = base_tn.copy()
    tn_t110[ye_mask] = 24.0
    eur_tn_l100 = np.full(len(dates), 0.30)
    eur_tn_l100[ye_mask] = -4.5

    cols = {
        "USDCNH T090 Curncy": 7.15,
        "CNHTN T090 Curncy": tn_t090,
        "USDCNH T100 Curncy": 7.16,
        "CNHTN T100 Curncy": tn_t100,
        "USDCNH T110 Curncy": 7.17,
        "CNHTN T110 Curncy": tn_t110,
        "EURUSD L100 Curncy": 1.085,
        "EURTN L100 Curncy": eur_tn_l100,
    }
    TurnPredictor._HIST_CACHE.clear()
    try:
        with _patch_dao_wide(dates, cols):
            # 1) Explicit Asia BFIX cut -> CNHTN T090 Curncy
            analogs_90 = TurnPredictor.measure_historical_turns(
                "USDCNH", lookback_years=3, ref_date=dt.date(2026, 2, 15),
                bfix_cut="T090", strict_bfix=True,
            )
            assert analogs_90
            assert analogs_90[0]["bfix_cut_used"] == "T090"
            assert analogs_90[0]["roll_ticker_used"] == "CNHTN T090 Curncy"
            assert analogs_90[0]["timestamp_matched"] is True
            assert "accrual_jump_rate_bps" in analogs_90[0]
            assert analogs_90[0]["tenor_type"] == "TN"

            # 2) Rolling active Asia T/N window
            analogs_win = TurnPredictor.measure_historical_turns(
                "USDCNH", lookback_years=3, ref_date=dt.date(2026, 2, 15),
                use_asia_tn_window=True, window_agg="median", strict_bfix=True,
            )
            assert analogs_win
            assert set(analogs_win[0]["bfix_cuts_loaded"]) == {"T100", "T110"}

            # 3) Non-Asia explicit cut (EURUSD L100 -> EURTN L100 Curncy)
            eur_tn, eur_sp = TurnPredictor._fetch_short_tenor_history(
                "EURUSD", lookback_years=3, ref_date=dt.date(2026, 2, 15),
                bfix_cut="L100", strict_bfix=True,
            )
            assert eur_tn is not None and eur_sp is not None
            assert eur_tn.attrs["bfix_provenance"]["roll_ticker_used"] == "EURTN L100 Curncy"
            assert eur_tn.attrs["bfix_provenance"]["bfix_cut_used"] == "L100"
            assert eur_tn.attrs["bfix_provenance"]["timestamp_matched"] is True

            # 4) Empirical-Bayes shrinkage defaults (hl=3.0, n0=2.0) + strict causal guard
            future_turn = {
                "turn_date": dt.date(2026, 12, 31),
                "turn_start": dt.date(2026, 12, 30),
                "turn_end": dt.date(2027, 1, 4),
                "turn_type": "Year-End",
                "signature": "Year-End",
                "turn_days": 5,
                "accrual_days": 5,
            }
            leaked_history = list(analogs_90) + [{
                "pair": "USDCNH",
                "signature": "Year-End",
                "turn_type": "Year-End",
                "turn_start": dt.date(2026, 12, 30),
                "turn_end": dt.date(2027, 1, 4),
                "trade_date": dt.date(2026, 12, 29),
                "jump_rate_bps": 9999.0,
            }]
            pred = TurnPredictor.predict_turn(
                "USDCNH", future_turn, spot=7.15,
                historical_turns=leaked_history, ref_date=dt.date(2026, 2, 15),
            )
            assert pred["half_life_years"] == pytest.approx(3.0)
            assert pred["prior_weight"] == pytest.approx(2.0)
            assert pred["raw_w_med_bps"] is not None
            assert pred["prior_bps"] is not None
            assert all(a["jump_rate_bps"] != 9999.0 for a in pred["historical_analogs"])
            lo_b = min(pred["raw_w_med_bps"], pred["prior_bps"])
            hi_b = max(pred["raw_w_med_bps"], pred["prior_bps"])
            assert lo_b - 0.05 <= pred["jump_rate_bps"] <= hi_b + 0.05

            # 5) Causal baseline invariance on explicit BFIX cut
            tn_mut = tn_t090.copy()
            tn_mut[dates > pd.Timestamp("2025-12-30")] = -200.0
            s_a = pd.Series(tn_t090, index=dates)
            s_b = pd.Series(tn_mut, index=dates)
            sp_s = pd.Series(7.15, index=dates)
            m_a = TurnPredictor.measure_historical_turns(
                "USDCNH", hist_tn=s_a, hist_spot=sp_s, ref_date=dt.date(2026, 2, 15), types=["Year-End"]
            )
            m_b = TurnPredictor.measure_historical_turns(
                "USDCNH", hist_tn=s_b, hist_spot=sp_s, ref_date=dt.date(2026, 2, 15), types=["Year-End"]
            )
            ye_2025_a = [a for a in m_a if a["turn_start"].year == 2025]
            ye_2025_b = [a for a in m_b if a["turn_start"].year == 2025]
            assert ye_2025_a and ye_2025_b
            assert ye_2025_a[0]["baseline_daily_pts"] == pytest.approx(ye_2025_b[0]["baseline_daily_pts"])

            # 6) Synthetic fx_forwards rejection & track_turn_evolution strip_minor_turns default False
            synth_df = pd.DataFrame({"1W": np.linspace(1.0, 2.0, 20), "1M": np.linspace(4.0, 8.0, 20)})
            is_synth, _ = TurnPredictor._is_synthetic_fx_forwards(synth_df, {})
            assert is_synth is True
            sig_evo = inspect.signature(TurnPredictor.track_turn_evolution)
            assert sig_evo.parameters["strip_minor_turns"].default is False
    finally:
        TurnPredictor._HIST_CACHE.clear()


def test_fx_points_engine_get_turn_analysis_bfix_provenance_and_non_asia_window():
    """Verify FXPointsEngine.get_turn_analysis forwards bfix_cut and handles ACTIVE_WINDOW gracefully."""
    from src.analytics.engines.fx_points_engine import FXPointsEngine
    from src.pricing.turn_predictor import TurnPredictor

    dates = pd.bdate_range("2024-06-01", "2026-02-15")
    cols = {
        "USDCNH T090 Curncy": 7.15,
        "CNHTN T090 Curncy": -5.5,
        "USDCNH T100 Curncy": 7.15,
        "CNHTN T100 Curncy": -6.0,
        "USDCNH T110 Curncy": 7.16,
        "CNHTN T110 Curncy": -3.0,
        "EURUSD L100 Curncy": 1.085,
        "EURTN L100 Curncy": 0.35,
        "AUDUSD Curncy": 0.65,
        "AUDTN Curncy": -0.15,
    }
    engine = FXPointsEngine()
    TurnPredictor._HIST_CACHE.clear()
    try:
        with _patch_dao_wide(dates, cols):
            res_t090 = engine.get_turn_analysis(
                "USDCNH", spot=7.15, val_date=dt.date(2026, 2, 15), days_lookahead=60,
                bfix_cut="T090", strict_bfix=True,
            )
            assert res_t090["success"] is True
            assert res_t090["bfix_cut_used"] == "T090"
            assert res_t090["tn_source_ticker"] == "CNHTN T090 Curncy"
            assert res_t090["timestamp_matched"] is True
            assert "T090" in res_t090["ref_cut_label"]
            assert float(res_t090["window_dispersion_pts"]) == pytest.approx(0.0, abs=1e-9)

            res_win = engine.get_turn_analysis(
                "USDCNH", spot=7.15, val_date=dt.date(2026, 2, 15), days_lookahead=60,
                bfix_cut="ACTIVE_WINDOW", window_agg="median", strict_bfix=True,
            )
            assert res_win["success"] is True
            assert res_win["timestamp_matched"] is True
            assert float(res_win["window_dispersion_pts"]) == pytest.approx(3.0, abs=1e-6)
            assert "Local Median" in res_win["ref_cut_label"]

            # Non-Asia pairs with ACTIVE_WINDOW map to L100 (EURUSD) or fall back to BGN (AUDUSD) without crashing
            res_eur = engine.get_turn_analysis(
                "EURUSD", spot=1.085, val_date=dt.date(2026, 2, 15), days_lookahead=60,
                bfix_cut="ACTIVE_WINDOW",
            )
            assert res_eur["success"] is True
            assert res_eur["bfix_cut_used"] == "L100"
            assert res_eur["tn_source_ticker"] == "EURTN L100 Curncy"

            res_aud = engine.get_turn_analysis(
                "AUDUSD", spot=0.65, val_date=dt.date(2026, 2, 15), days_lookahead=60,
                bfix_cut="ACTIVE_WINDOW",
            )
            assert res_aud["success"] is True
            assert "BGN" in res_aud["ref_cut_label"]
    finally:
        TurnPredictor._HIST_CACHE.clear()


def test_quantlib_tab_layout_exposes_verified_bfix_cut_dropdowns_without_nxxx():
    """Verify quantlib_tab.layout() exposes ql-turn-bfix-cut & ql-roll-bfix-cut with zero Nxxx options."""
    from src.data.fx_bfix_windows import get_bfix_cut_dropdown_options, resolve_ui_bfix_cut
    from src.dash_app.tabs import quantlib_tab

    opts = get_bfix_cut_dropdown_options()
    vals = [o["value"] for o in opts]
    required = {"ACTIVE_WINDOW", "BGN", "T090", "T100", "T110", "T120", "T133", "L100", "L160"}
    assert required.issubset(set(vals))
    assert not any(re.match(r"^N\d{3}$", str(v).upper()) for v in vals), f"Prohibited Nxxx cut found: {vals}"

    tree = quantlib_tab.layout()
    for cid in ("ql-turn-bfix-cut", "ql-roll-bfix-cut"):
        comp = _find_dash_component(tree, cid)
        assert comp is not None, f"Missing Dash control id={cid!r} in quantlib_tab.layout()"
        c_vals = [o["value"] for o in (getattr(comp, "options", None) or [])]
        assert required.issubset(set(c_vals))
        assert not any(re.match(r"^N\d{3}$", str(v).upper()) for v in c_vals)

    assert resolve_ui_bfix_cut("USDCNH", "ACTIVE_WINDOW") == (None, True)
    assert resolve_ui_bfix_cut("EURUSD", "ACTIVE_WINDOW") == ("L100", False)
    assert resolve_ui_bfix_cut("AUDUSD", "ACTIVE_WINDOW") == (None, False)
    assert resolve_ui_bfix_cut("USDCNH", "T090") == ("T090", False)
    assert resolve_ui_bfix_cut("USDCNH", "BGN") == (None, False)
