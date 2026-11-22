"""Tests for Task 1: Core contracts and UnifiedDAO matrix market data loader."""

from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd
import pytest

from src.backtest.matrix.data_loader import (
    get_fx_pip_scale,
    interpolate_2w_vol,
    load_matrix_market_bundle,
    resolve_fx_vol_aliases,
)
from src.backtest.matrix.types import (
    DEFAULT_FX_PAIRS,
    DEFAULT_RATES_CURVES,
    HORIZON_SPECS,
    MatrixConfig,
    StrategyWindowRow,
)


def test_horizon_specs_match_spec():
    assert HORIZON_SPECS["1W"][0] == 5
    assert HORIZON_SPECS["2W"][0] == 10
    assert HORIZON_SPECS["1M"][0] == 21
    assert HORIZON_SPECS["3M"][0] == 63
    assert np.isclose(HORIZON_SPECS["1W"][1], 7.0 / 365.0)
    assert np.isclose(HORIZON_SPECS["2W"][1], 14.0 / 365.0)
    assert np.isclose(HORIZON_SPECS["1M"][1], 30.0 / 365.0)
    assert np.isclose(HORIZON_SPECS["3M"][1], 91.0 / 365.0)


def test_interpolate_2w_vol_handles_normal_and_inverted_variance():
    idx = pd.bdate_range("2025-01-01", periods=3)
    v1w = pd.Series([8.0, 25.0, 10.0], index=idx)  # day 2: inverted w_1M < w_1W
    v1m = pd.Series([10.0, 8.0, 10.0], index=idx)
    v2w, clamped = interpolate_2w_vol(v1w, v1m)
    assert np.all(np.isfinite(v2w))
    assert 8.0 < v2w.iloc[0] < 10.0
    assert bool(clamped.iloc[0]) is False
    assert bool(clamped.iloc[1]) is True
    assert v2w.iloc[1] > 0.0
    assert np.isclose(v2w.iloc[2], 10.0, atol=1e-6)
    assert bool(clamped.iloc[2]) is False


def test_missing_series_emits_unavailable_without_mocking():
    class _EmptyMarket:
        def history(self, **kwargs):
            return type("R", (), {"data": pd.DataFrame(), "status": "UNAVAILABLE"})()

    class _EmptyRef:
        def instruments(self):
            return type("R", (), {"data": pd.DataFrame({"symbol": []})})()

    class _StubDAO:
        market = _EmptyMarket()
        reference = _EmptyRef()
        datasets = type(
            "D",
            (),
            {"load": staticmethod(lambda *a, **k: type("R", (), {"data": pd.DataFrame()})())},
        )()

    cfg = MatrixConfig(
        start_date=dt.date(2025, 1, 1),
        end_date=dt.date(2025, 6, 30),
        fx_pairs=["EURUSD"],
        rates_curves=["USD_SOFR"],
    )
    bundle = load_matrix_market_bundle(cfg, dao_client=_StubDAO())
    assert bundle.fx["EURUSD"].data_status == "UNAVAILABLE"
    assert bundle.rates["USD_SOFR"].data_status == "UNAVAILABLE"
    assert len(bundle.warnings) >= 2


def test_matrix_config_defaults_and_validation():
    cfg = MatrixConfig(
        start_date=dt.date(2024, 1, 1),
        end_date=dt.date(2024, 12, 31),
    )
    assert cfg.fx_pairs == DEFAULT_FX_PAIRS
    assert cfg.rates_curves == DEFAULT_RATES_CURVES
    assert cfg.strike_mode == "fixed"
    assert cfg.floating_roll_days == 5
    assert cfg.moneyness_mode == "delta"
    assert cfg.hedge_mode == "both"
    assert cfg.fly_weight_mode == "duration_neutral"
    assert cfg.entry_mode == "unconditional"
    assert cfg.sampling_mode == "non_overlapping"
    assert cfg.target_vol == 0.10
    assert cfg.spot_tc_bps == 2.0
    assert cfg.em_spot_tc_bps == 5.0
    assert cfg.option_tc_vol_pts == 0.15
    assert cfg.rates_tc_bps == 0.5

    with pytest.raises(ValueError):
        MatrixConfig(start_date=dt.date(2025, 6, 1), end_date=dt.date(2025, 1, 1))
    with pytest.raises(ValueError):
        MatrixConfig(
            start_date=dt.date(2025, 1, 1),
            end_date=dt.date(2025, 6, 1),
            windows=["6M"],
        )


def test_resolve_fx_vol_aliases_prefers_full_and_falls_back_to_short():
    available = {
        "EURUSDV1W Curncy",
        "EURV1W Curncy",
        "EURV1M Curncy",
        "EUR25R1M Curncy",
        "EURUSD25B1M Curncy",
        "EURUSD10R1M Curncy",
        "EURUSD10B1M Curncy",
        "KRWV1M Curncy",
        "KRW25R1M Curncy",
    }
    eur_map = resolve_fx_vol_aliases("EURUSD", available)
    assert eur_map["1W:ATM"] == "EURUSDV1W Curncy"
    assert eur_map["1M:ATM"] == "EURV1M Curncy"
    assert eur_map["1M:25R"] == "EUR25R1M Curncy"
    assert eur_map["1M:25B"] == "EURUSD25B1M Curncy"
    assert eur_map["1M:10R"] == "EURUSD10R1M Curncy"
    assert eur_map["1M:10B"] == "EURUSD10B1M Curncy"

    krw_map = resolve_fx_vol_aliases("USDKRW", available)
    assert krw_map["1M:ATM"] == "KRWV1M Curncy"
    assert krw_map["1M:25R"] == "KRW25R1M Curncy"
    assert "1M:25B" not in krw_map


def test_fx_pip_scale_conventions():
    assert get_fx_pip_scale("EURUSD") == 10000.0
    assert get_fx_pip_scale("GBPUSD") == 10000.0
    assert get_fx_pip_scale("USDCNH") == 10000.0
    assert get_fx_pip_scale("USDJPY") == 100.0
    assert get_fx_pip_scale("USDINR") == 100.0
    assert get_fx_pip_scale("USDTHB") == 100.0
    assert get_fx_pip_scale("EURCZK") == 1000.0
    assert get_fx_pip_scale("USDKRW") == 1.0
    assert get_fx_pip_scale("USDIDR") == 1.0
    assert get_fx_pip_scale("USDTWD") == 1.0


def test_load_matrix_market_bundle_fx_carry_vols_and_rates():
    idx = pd.bdate_range("2025-01-02", periods=30)
    data_map = {
        "USDJPY Curncy": pd.Series(150.0, index=idx),
        "JPY1M Curncy": pd.Series(-50.0, index=idx),  # -0.50 outright -> F = 149.50
        "USDJPYV1W Curncy": pd.Series([10.0] * 15 + [22.0] * 15, index=idx),
        "USDJPYV1M Curncy": pd.Series([11.0] * 15 + [8.0] * 15, index=idx),  # inverted in 2nd half
        "USDJPYV3M Curncy": pd.Series(11.5, index=idx),
        "JPY25R1M Curncy": pd.Series(-1.2, index=idx),
        "USDJPY25B1M Curncy": pd.Series(0.35, index=idx),
        "USOSFR1 Curncy": pd.Series(4.50, index=idx),
        "USOSFR2 Curncy": pd.Series(4.30, index=idx),
        "USOSFR5 Curncy": pd.Series(4.10, index=idx),
        "USOSFR10 Curncy": pd.Series(4.20, index=idx),
    }
    queried_batches: list[tuple[str, ...]] = []

    class _StubMarket:
        def history(self, *, symbols, start, end, fields=("close_price",), policy=None, **kwargs):
            queried_batches.append(tuple(symbols))
            assert set(symbols).issubset(set(data_map.keys()))
            if len(fields) > 1:
                cols = {}
                for s in symbols:
                    for f in fields:
                        cols[(s, f)] = data_map[s]
                df = pd.DataFrame(cols, index=idx)
                df.columns = pd.MultiIndex.from_tuples(df.columns)
            else:
                df = pd.DataFrame({s: data_map[s] for s in symbols}, index=idx)
            return type("R", (), {"data": df, "status": "VALID"})()

    class _StubRef:
        def instruments(self, symbols=()):
            avail = sorted(data_map.keys())
            if symbols:
                avail = [s for s in avail if s in set(symbols)]
            return type("R", (), {"data": pd.DataFrame({"symbol": avail})})()

    class _StubDAO:
        market = _StubMarket()
        reference = _StubRef()
        datasets = type(
            "D",
            (),
            {"load": staticmethod(lambda *a, **k: type("R", (), {"data": pd.DataFrame()})())},
        )()

    cfg = MatrixConfig(
        start_date=dt.date(2025, 1, 2),
        end_date=dt.date(2025, 3, 1),
        fx_pairs=["USDJPY"],
        rates_curves=["USD_SOFR"],
    )
    bundle = load_matrix_market_bundle(cfg, dao_client=_StubDAO())

    assert len(queried_batches) >= 1
    fx = bundle.fx["USDJPY"]
    assert fx.data_status == "VALID"
    assert "3-Pt Smile" in fx.data_provenance
    assert "2W Var-Interp" in fx.data_provenance
    assert fx.pip_scale == 100.0
    # Implied carry parity: F = S * exp((rd - rf) * T_1M) = 149.50
    expected_diff = np.log(149.50 / 150.0) / (30.0 / 365.0)
    assert np.isclose(fx.carry_diff.iloc[0], expected_diff, atol=1e-6)
    assert np.isclose(fx.rf.iloc[0], 0.045, atol=1e-6)
    assert np.isclose(fx.rd.iloc[0] - fx.rf.iloc[0], expected_diff, atol=1e-6)
    # Vols stored in percentage points and 2W calendar clamp recorded
    assert np.isclose(fx.vols["1M"]["ATM"].iloc[0], 11.0)
    assert "2W" in fx.vols and "ATM" in fx.vols["2W"]
    assert bool(fx.vol_clamped_2w.iloc[0]) is False
    assert bool(fx.vol_clamped_2w.iloc[-1]) is True

    # Rates stored in percentage points
    rates = bundle.rates["USD_SOFR"]
    assert rates.data_status == "VALID"
    assert np.isclose(rates.pillars[2.0].iloc[0], 4.30)
    assert np.isclose(rates.pillars[10.0].iloc[0], 4.20)
    assert np.isclose(rates.funding_rate.iloc[0], 4.50)


def test_strategy_window_row_sanitizes_non_finite_floats():
    row = StrategyWindowRow(
        row_id="fx_eurusd_1m",
        asset_class="FX Spot",
        instrument="EURUSD",
        strategy="Long Spot+Carry",
        direction="Long",
        moneyness="Spot",
        strike_mode="N/A",
        hedge_mode="N/A",
        window="1M",
        entry_mode="unconditional",
        sampling_mode="non_overlapping",
        sharpe=float("nan"),
        payoff_ratio=float("inf"),
        ann_return_pct=5.25,
    )
    payload = row.to_dict()
    assert payload["sharpe"] is None
    assert payload["payoff_ratio"] is None
    assert payload["ann_return_pct"] == 5.25


def test_matrix_config_floating_roll_days_validation():
    for valid_days in (1, 5, 10, 21):
        cfg = MatrixConfig(
            start_date=dt.date(2024, 1, 1),
            end_date=dt.date(2024, 12, 31),
            strike_mode="floating",
            floating_roll_days=valid_days,
        )
        assert cfg.floating_roll_days == valid_days

    for invalid_days in (0, -1, 2, 3, 7, 14, 15, 30, True, False):
        with pytest.raises(ValueError, match="floating_roll_days"):
            MatrixConfig(
                start_date=dt.date(2024, 1, 1),
                end_date=dt.date(2024, 12, 31),
                floating_roll_days=invalid_days,
            )


def _make_stub_dao(idx: pd.DatetimeIndex, data_map: dict[str, pd.Series]):
    class _StubMarket:
        def history(self, *, symbols, start, end, fields=("close_price",), policy=None, **kwargs):
            if len(fields) > 1:
                cols = {(s, f): data_map[s] for s in symbols for f in fields}
                df = pd.DataFrame(cols, index=idx)
                df.columns = pd.MultiIndex.from_tuples(df.columns)
            else:
                df = pd.DataFrame({s: data_map[s] for s in symbols}, index=idx)
            return type("R", (), {"data": df, "status": "VALID"})()

    class _StubRef:
        def instruments(self, symbols=()):
            avail = sorted(data_map.keys())
            if symbols:
                avail = [s for s in avail if s in set(symbols)]
            return type("R", (), {"data": pd.DataFrame({"symbol": avail})})()

    return type(
        "_StubDAO",
        (),
        {
            "market": _StubMarket(),
            "reference": _StubRef(),
            "datasets": type(
                "D",
                (),
                {"load": staticmethod(lambda *a, **k: type("R", (), {"data": pd.DataFrame()})())},
            )(),
        },
    )()


def test_usd_ois_splicing_and_zero_lookahead_leading_gap():
    idx = pd.bdate_range("2020-12-01", periods=30)
    usgg3m = pd.Series(np.nan, index=idx, dtype=float)
    usgg3m.iloc[5:15] = 1.50
    usgg3m.iloc[15:] = 1.60
    usgg3m.iloc[20] = 1.70
    usgg3m.iloc[21] = np.nan

    usosfr1 = pd.Series(np.nan, index=idx, dtype=float)
    usosfr1.iloc[15:] = 4.50
    usosfr1.iloc[20] = np.nan
    usosfr1.iloc[21] = np.nan

    data_map = {
        "EURUSD Curncy": pd.Series(1.10, index=idx),
        "EUR1M Curncy": pd.Series(15.0, index=idx),
        "USOSFR1 Curncy": usosfr1,
        "USGG3M Index": usgg3m,
    }
    cfg = MatrixConfig(
        start_date=dt.date(2020, 12, 1),
        end_date=dt.date(2021, 1, 15),
        fx_pairs=["EURUSD"],
        rates_curves=[],
    )
    bundle = load_matrix_market_bundle(cfg, dao_client=_make_stub_dao(idx, data_map))
    fx = bundle.fx["EURUSD"]

    assert fx.data_status == "VALID"
    # Leading gap before either OIS/T-bill series starts must be 0.0 (no backward lookahead)
    assert np.allclose(fx.rd.iloc[:5].to_numpy(), 0.0)
    # Pre-SOFR window must use USGG3M (1.50%), not future USOSFR1 (4.50%)
    assert np.allclose(fx.rd.iloc[5:15].to_numpy(), 0.015)
    # Post-SOFR start prefers USOSFR1 (4.50%)
    assert np.isclose(fx.rd.iloc[15], 0.045)
    # Single-day USOSFR1 gap filled by USGG3M (1.70%)
    assert np.isclose(fx.rd.iloc[20], 0.017)
    # Mutual holiday gap forward-filled causally from day 20 (1.70%)
    assert np.isclose(fx.rd.iloc[21], 0.017)
    # USOSFR1 resumes on day 22
    assert np.isclose(fx.rd.iloc[22], 0.045)
    # Forward parity rd - rf == carry_diff holds across all dates
    assert np.allclose((fx.rd - fx.rf).to_numpy(), fx.carry_diff.to_numpy(), atol=1e-12)


def test_resolve_fx_vol_aliases_close_df_depth_freshness_and_tiebreak():
    idx = pd.bdate_range("2025-01-02", periods=30)
    # 1W:ATM — full alias empty in close_df, short alias populated
    full_1w = pd.Series(np.nan, index=idx, dtype=float)
    short_1w = pd.Series(8.5, index=idx, dtype=float)
    # 1M:ATM — full alias sparse (10 rows), short alias deeper (25 rows)
    full_1m = pd.Series([np.nan] * 20 + [9.0] * 10, index=idx, dtype=float)
    short_1m = pd.Series([np.nan] * 5 + [9.5] * 25, index=idx, dtype=float)
    # 3M:ATM — same count (15 rows), short alias has fresher latest date
    full_3m = pd.Series([10.0] * 15 + [np.nan] * 15, index=idx, dtype=float)
    short_3m = pd.Series([np.nan] * 10 + [10.5] * 15 + [np.nan] * 5, index=idx, dtype=float)
    # 1M:25R — exact tie on count (20 rows) and latest date -> full-pair preference wins
    full_25r = pd.Series([np.nan] * 10 + [-0.6] * 20, index=idx, dtype=float)
    short_25r = pd.Series([np.nan] * 10 + [-0.5] * 20, index=idx, dtype=float)
    # 1M:25B — both empty in close_df -> neither resolved
    full_25b = pd.Series(np.nan, index=idx, dtype=float)
    short_25b = pd.Series(np.nan, index=idx, dtype=float)

    close_df = pd.DataFrame(
        {
            "EURUSDV1W Curncy": full_1w,
            "EURV1W Curncy": short_1w,
            "EURUSDV1M Curncy": full_1m,
            "EURV1M Curncy": short_1m,
            "EURUSDV3M Curncy": full_3m,
            "EURV3M Curncy": short_3m,
            "EURUSD25R1M Curncy": full_25r,
            "EUR25R1M Curncy": short_25r,
            "EURUSD25B1M Curncy": full_25b,
            "EUR25B1M Curncy": short_25b,
        },
        index=idx,
    )
    available = set(close_df.columns)

    resolved = resolve_fx_vol_aliases("EURUSD", available, close_df=close_df)
    assert resolved["1W:ATM"] == "EURV1W Curncy"
    assert resolved["1M:ATM"] == "EURV1M Curncy"
    assert resolved["3M:ATM"] == "EURV3M Curncy"
    assert resolved["1M:25R"] == "EURUSD25R1M Curncy"
    assert "1M:25B" not in resolved

    # End-to-end bundle check: _build_fx_dataset uses close_df-backed alias resolution
    data_map = {"EURUSD Curncy": pd.Series(1.08, index=idx), **{c: close_df[c] for c in close_df.columns}}
    cfg = MatrixConfig(
        start_date=dt.date(2025, 1, 2),
        end_date=dt.date(2025, 3, 1),
        fx_pairs=["EURUSD"],
        rates_curves=[],
    )
    bundle = load_matrix_market_bundle(cfg, dao_client=_make_stub_dao(idx, data_map))
    fx = bundle.fx["EURUSD"]
    assert fx.resolved_tickers["vol:1W:ATM"] == "EURV1W Curncy"
    assert fx.resolved_tickers["vol:1M:ATM"] == "EURV1M Curncy"
    assert fx.resolved_tickers["vol:3M:ATM"] == "EURV3M Curncy"
    assert fx.resolved_tickers["vol:1M:25R"] == "EURUSD25R1M Curncy"
    assert "vol:1M:25B" not in fx.resolved_tickers
    assert np.isclose(fx.vols["1W"]["ATM"].iloc[0], 8.5)
    assert np.isclose(fx.vols["1M"]["ATM"].iloc[-1], 9.5)
