from __future__ import annotations

import datetime as dt
import json
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import pytest
import QuantLib as ql

from src.backtest import ql_curve_cache
from src.data.access.types import DataResult, DataStatus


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
    sentinel = ql.Date(10, 1, 2026)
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


def test_currency_conventions_act360_vs_act365():
    assert ql_curve_cache.get_curve_convention("USD").ois_day_count == "ACT/360"
    assert ql_curve_cache.get_curve_convention("EUR").ois_day_count == "ACT/360"
    for ccy in ("GBP", "JPY", "HKD", "SGD", "THB", "AUD", "KRW"):
        assert ql_curve_cache.get_curve_convention(ccy).ois_day_count == "ACT/365F"
    assert ql_curve_cache.get_curve_convention("GBP").settlement_days == 0
    assert ql_curve_cache.get_curve_convention("USD").settlement_days == 2
