from __future__ import annotations

import datetime as dt
import json
import logging
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import pytest
import QuantLib as ql

from src.backtest import ql_curve_cache
from src.data.access.types import DataResult, DataStatus


@pytest.fixture(autouse=True)
def _restore_ql_state_and_cache():
    prev_date = ql.Settings.instance().evaluationDate
    ql_curve_cache.clear_curve_cache()
    try:
        yield
    finally:
        ql.Settings.instance().evaluationDate = prev_date
        ql_curve_cache.clear_curve_cache()


def test_ois_bootstrap_reprices_input_par_swaps_exactly():
    curve_date = dt.date(2026, 6, 15)
    par_quotes = {
        "1M": 3.60,
        "3M": 3.65,
        "6M": 3.72,
        "1Y": 3.80,
        "2Y": 3.95,
        "5Y": 4.20,
        "10Y": 4.50,
    }
    handle = ql_curve_cache.bootstrap_curve_from_par_rates(
        "USD", curve_date, par_quotes, curve_type="OIS_DISCOUNT", rate_unit="pct"
    )
    with ql_curve_cache.ql_eval_date(curve_date):
        for yr, expected_pct in [(2, 3.95), (5, 4.20), (10, 4.50)]:
            ois = ql.MakeOIS(
                ql.Period(yr, ql.Years),
                ql.Sofr(handle),
                expected_pct / 100.0,
                ql.Period("0D"),
                nominal=10_000_000.0,
                discountingTermStructure=handle,
            )
            assert ois.fairRate() == pytest.approx(expected_pct / 100.0, abs=1e-6)
            assert abs(ois.NPV()) < 1.0


def test_dual_curve_ois_and_ibor_cache_keys_are_distinct(monkeypatch):
    ql_curve_cache.clear_curve_cache()
    curve_date = dt.date(2026, 6, 15)
    ois_df = pd.DataFrame(
        {
            "as_of_date": [curve_date],
            "tenor_rates": [
                json.dumps({"3M": 3.60, "1Y": 3.75, "2Y": 3.85, "5Y": 4.00})
            ],
        }
    )
    ibor_df = pd.DataFrame(
        {
            "as_of_date": [curve_date],
            "tenor_rates": [
                json.dumps({"3M": 3.80, "1Y": 3.95, "2Y": 4.10, "5Y": 4.30})
            ],
        }
    )

    def _fake_load(self, dataset_id, *, filters=None, max_age_hours=24.0, force_refresh=False):
        ck = (filters or {}).get("curve_key")
        if dataset_id == "curves.history" and ck == "USD-OIS":
            return DataResult(status=DataStatus.VALID, data=ois_df)
        if dataset_id == "curves.history" and ck == "USD-IRS":
            return DataResult(status=DataStatus.VALID, data=ibor_df)
        return DataResult(status=DataStatus.UNAVAILABLE, data=None)

    monkeypatch.setattr(type(ql_curve_cache.unified_dao.datasets), "load", _fake_load)

    ois_h = ql_curve_cache.get_curve("USD", curve_date, curve_type="OIS_DISCOUNT")
    ibor_h = ql_curve_cache.get_curve("USD", curve_date, curve_type="IBOR_FORECAST")
    df_ois_5y = ql_curve_cache.get_discount_factor("USD", curve_date, 1825, curve_type="OIS_DISCOUNT")
    df_ibor_5y = ql_curve_cache.get_discount_factor("USD", curve_date, 1825, curve_type="IBOR_FORECAST")

    assert ois_h is not ibor_h
    assert df_ibor_5y < df_ois_5y
    # Second get_curve returns cached handle without rebuilding
    assert ql_curve_cache.get_curve("USD", curve_date, curve_type="OIS_DISCOUNT") is ois_h


def test_cached_curve_is_invariant_to_global_evaluation_date_changes():
    d1 = dt.date(2026, 6, 1)
    d2 = dt.date(2026, 8, 15)
    handle = ql_curve_cache.bootstrap_curve_from_par_rates(
        "HKD",
        d1,
        {"3M": 3.40, "1Y": 3.55, "2Y": 3.65, "5Y": 3.85},
        curve_type="OIS_DISCOUNT",
        rate_unit="pct",
    )
    target = ql.Date(d1.day, d1.month, d1.year) + ql.Period(365, ql.Days)
    with ql_curve_cache.ql_eval_date(d1):
        df_before = handle.discount(target)

    # Mutate global evaluation date elsewhere
    with ql_curve_cache.ql_eval_date(d2):
        df_during_other_date = handle.discount(target)

    assert df_during_other_date == pytest.approx(df_before, abs=1e-12)


def test_ql_eval_date_restores_previous_date_and_is_thread_safe():
    prev_global = ql.Settings.instance().evaluationDate
    sentinel = ql.Date(10, 1, 2026)
    try:
        ql.Settings.instance().evaluationDate = sentinel

        def _worker(day_offset: int) -> float:
            d = dt.date(2026, 6, 1) + dt.timedelta(days=day_offset)
            h = ql_curve_cache.bootstrap_curve_from_par_rates(
                "SGD",
                d,
                {"3M": 3.0 + 0.01 * day_offset, "1Y": 3.1, "2Y": 3.2, "5Y": 3.4},
                curve_type="OIS_DISCOUNT",
                rate_unit="pct",
            )
            with ql_curve_cache.ql_eval_date(d) as ql_d:
                return float(h.discount(ql_d + ql.Period(180, ql.Days)))

        with ThreadPoolExecutor(max_workers=4) as pool:
            dfs = list(pool.map(_worker, range(1, 9)))

        assert all(0.95 < x < 1.0 for x in dfs)
        assert ql.Settings.instance().evaluationDate == sentinel
    finally:
        ql.Settings.instance().evaluationDate = prev_global
        ql_curve_cache.clear_curve_cache()


def test_currency_conventions_act360_vs_act365():
    assert ql_curve_cache.get_curve_convention("USD").ois_day_count == "ACT/360"
    assert ql_curve_cache.get_curve_convention("EUR").ois_day_count == "ACT/360"
    for ccy in ("GBP", "JPY", "HKD", "SGD", "THB", "AUD", "KRW"):
        assert ql_curve_cache.get_curve_convention(ccy).ois_day_count == "ACT/365F"
    assert ql_curve_cache.get_curve_convention("GBP").settlement_days == 0
    assert ql_curve_cache.get_curve_convention("USD").settlement_days == 2


def test_front_end_on_tn_sn_dating_uses_correct_fixing_days():
    curve_date = dt.date(2026, 6, 15)  # Monday
    conv = ql_curve_cache.get_curve_convention("USD")  # settlement_days=2
    with ql_curve_cache.ql_eval_date(curve_date) as calc_date:
        helpers = ql_curve_cache._build_rate_helpers(
            calc_date,
            conv,
            [("O/N", 3.50), ("T/N", 3.55), ("S/N", 3.60), ("1W", 3.65)],
            "OIS_DISCOUNT",
            None,
            "pct",
        )
        assert len(helpers) == 4
        # O/N: [T, T+1] = June 15 -> June 16
        assert (helpers[0].earliestDate(), helpers[0].maturityDate()) == (
            ql.Date(15, 6, 2026), ql.Date(16, 6, 2026)
        )
        # T/N: [T+1, T+2] = June 16 -> June 17
        assert (helpers[1].earliestDate(), helpers[1].maturityDate()) == (
            ql.Date(16, 6, 2026), ql.Date(17, 6, 2026)
        )
        # S/N: [T+2, T+3] = June 17 -> June 18
        assert (helpers[2].earliestDate(), helpers[2].maturityDate()) == (
            ql.Date(17, 6, 2026), ql.Date(18, 6, 2026)
        )
        # 1W: [T+2, T+2+1W] = June 17 -> June 24
        assert (helpers[3].earliestDate(), helpers[3].maturityDate()) == (
            ql.Date(17, 6, 2026), ql.Date(24, 6, 2026)
        )

    # Verify O/N compound discount factor over 1 day matches ACT/360 simple rate at fixing_days=0
    handle = ql_curve_cache.bootstrap_curve_from_par_rates(
        "USD",
        curve_date,
        {"O/N": 3.60, "T/N": 3.65, "S/N": 3.70, "1W": 3.75, "1M": 3.80},
        curve_type="OIS_DISCOUNT",
        rate_unit="pct",
    )
    with ql_curve_cache.ql_eval_date(curve_date) as calc_date:
        df_1d = float(handle.discount(calc_date + ql.Period(1, ql.Days)))
    assert df_1d == pytest.approx(1.0 / (1.0 + 0.036 * (1.0 / 360.0)), abs=1e-10)


def test_load_canonical_tenor_rates_status_and_cross_type_warnings(monkeypatch, caplog):
    curve_date = dt.date(2026, 6, 15)
    sample_df = pd.DataFrame(
        {"as_of_date": [curve_date], "tenor_rates": [json.dumps({"3M": 3.60, "1Y": 3.75, "5Y": 4.00})]}
    )

    class _ExplodingUnavailable:
        status = DataStatus.UNAVAILABLE

        @property
        def data(self):
            raise AssertionError("UNAVAILABLE result.data must not be accessed")

    def _fake_load_degraded_and_cross(self, dataset_id, *, filters=None, max_age_hours=24.0, force_refresh=False):
        ck = (filters or {}).get("curve_key")
        if dataset_id == "curves.history" and ck == "USD-OIS":
            return _ExplodingUnavailable()
        if dataset_id == "curves.history" and ck == "USD-IRS":
            return DataResult(status=DataStatus.DEGRADED, data=sample_df)
        return DataResult(status=DataStatus.UNAVAILABLE, data=None)

    monkeypatch.setattr(type(ql_curve_cache.unified_dao.datasets), "load", _fake_load_degraded_and_cross)
    with caplog.at_level(logging.WARNING, logger="src.backtest.ql_curve_cache"):
        key, rates = ql_curve_cache._load_canonical_tenor_rates("USD", curve_date, curve_type="OIS_DISCOUNT")

    assert key == "USD-IRS"
    assert rates["5Y"] == pytest.approx(4.00)
    assert any("DEGRADED" in rec.message for rec in caplog.records)
    assert any("Cross-type yield curve fallback" in rec.message and "OIS_DISCOUNT" in rec.message for rec in caplog.records)

    # Also verify IBOR_FORECAST resolving an OIS key emits cross-type warning
    caplog.clear()

    def _fake_load_ibor_from_ois(self, dataset_id, *, filters=None, max_age_hours=24.0, force_refresh=False):
        ck = (filters or {}).get("curve_key")
        if dataset_id == "curves.history" and ck == "USD-OIS":
            return DataResult(status=DataStatus.VALID, data=sample_df)
        return DataResult(status=DataStatus.UNAVAILABLE, data=None)

    monkeypatch.setattr(type(ql_curve_cache.unified_dao.datasets), "load", _fake_load_ibor_from_ois)
    with caplog.at_level(logging.WARNING, logger="src.backtest.ql_curve_cache"):
        key2, rates2 = ql_curve_cache._load_canonical_tenor_rates("USD", curve_date, curve_type="IBOR_FORECAST")

    assert key2 == "USD-OIS"
    assert rates2["1Y"] == pytest.approx(3.75)
    assert any("Cross-type yield curve fallback" in rec.message and "IBOR_FORECAST" in rec.message for rec in caplog.records)
