"""Tests for public central bank feeds, Parquet cache, and Zero-Mock UnifiedFixingDAO."""

from __future__ import annotations

import datetime
import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pandas as pd
import pyarrow.parquet as pq
import pytest
from sqlalchemy import create_engine, text

from src.data.access.types import AccessPolicy, DataStatus
from src.pricing.rates.fixing_predictor.dao import BBG_TICKER_MAP, UnifiedFixingDAO
from src.pricing.rates.fixing_predictor.public_feeds import (
    fetch_bot_thor_history,
    fetch_fred_rate_csv,
    fetch_hkma_daily_liquidity,
    fetch_mas_sora_history,
    parse_fred_csv,
    parse_hkma_records,
    parse_mas_records,
)
from src.pricing.rates.fixing_predictor.types import BenchmarkId


def test_corrected_bloomberg_tickers():
    assert BBG_TICKER_MAP[BenchmarkId.THOR_ON]["fixing"] == "TTHORON Index"
    assert BBG_TICKER_MAP[BenchmarkId.THOR_ON]["policy"] == "BTRR1DAY Index"
    assert BBG_TICKER_MAP[BenchmarkId.SORA_ON]["fixing"] == "SIBCSORA Index"
    assert BBG_TICKER_MAP[BenchmarkId.HIBOR_ON]["fwd_on"] == "HKDON Curncy"
    assert BBG_TICKER_MAP[BenchmarkId.HIBOR_1M]["fixing"] == "HIHD01M Index"
    assert BBG_TICKER_MAP[BenchmarkId.THOR_ON]["fwd_on"] == "THBON Curncy"


def test_parse_hkma_records_scales_balance_to_billions():
    raw = [
        {
            "end_of_date": "2026-10-02",
            "hibor_overnight": "3.45",
            "hibor_fixing_1m": "3.80",
            "closing_balance": "44800",
            "opening_balance": "45100",
            "disc_win_base_rate": "4.75",
            "cu_weakside": "7.85",
            "cu_strongside": "7.75",
        }
    ]
    df = parse_hkma_records(raw)
    assert abs(df.loc["2026-10-02", "liquidity_metric"] - 44.8) < 1e-6
    assert abs(df.loc["2026-10-02", "closing_balance"] - 44.8) < 1e-6
    assert abs(df.loc["2026-10-02", "opening_balance"] - 45.1) < 1e-6
    assert abs(df.loc["2026-10-02", "hibor_overnight"] - 3.45) < 1e-6
    assert abs(df.loc["2026-10-02", "hibor_fixing_1m"] - 3.80) < 1e-6
    assert abs(df.loc["2026-10-02", "disc_win_base_rate"] - 4.75) < 1e-6


def test_parse_mas_records_extracts_sora():
    raw = [
        {
            "end_of_day": "2026-10-02",
            "sora": "3.1245",
            "comp_sora_1m": "3.1800",
            "comp_sora_3m": "3.2100",
            "mas_bill_4w": "3.30",
        }
    ]
    df = parse_mas_records(raw)
    assert abs(df.loc["2026-10-02", "fixing"] - 3.1245) < 1e-6
    assert abs(df.loc["2026-10-02", "sora"] - 3.1245) < 1e-6
    assert abs(df.loc["2026-10-02", "comp_sora_1m"] - 3.1800) < 1e-6
    assert abs(df.loc["2026-10-02", "mas_bill_4w"] - 3.30) < 1e-6


def test_parse_fred_csv_handles_dots():
    csv_text = "observation_date,SOFR\n2026-10-01,4.82\n2026-10-02,.\n2026-10-03,4.83\n"
    df = parse_fred_csv(csv_text, "SOFR")
    assert len(df) == 2
    assert abs(df.loc["2026-10-01", "sofr"] - 4.82) < 1e-6
    assert abs(df.loc["2026-10-03", "sofr"] - 4.83) < 1e-6


def test_fetch_hkma_daily_liquidity_mocked_and_failure():
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {
        "result": {
            "records": [
                {
                    "end_of_date": "2026-10-02",
                    "hibor_overnight": 3.45,
                    "hibor_fixing_1m": 3.80,
                    "closing_balance": 44800,
                    "opening_balance": 44900,
                    "disc_win_base_rate": 4.75,
                }
            ]
        }
    }
    with patch("src.pricing.rates.fixing_predictor.public_feeds.requests.get", return_value=resp):
        df = fetch_hkma_daily_liquidity(datetime.date(2026, 10, 1), datetime.date(2026, 10, 5))
    assert len(df) == 1
    assert abs(df.loc["2026-10-02", "liquidity_metric"] - 44.8) < 1e-6

    with patch("src.pricing.rates.fixing_predictor.public_feeds.requests.get", side_effect=OSError("offline")):
        df_err = fetch_hkma_daily_liquidity(datetime.date(2026, 10, 1), datetime.date(2026, 10, 5))
    assert df_err.empty


def test_fetch_mas_sora_history_paginated_and_non_json_failure():
    page1 = MagicMock(status_code=200)
    page1.json.return_value = {
        "result": {
            "records": [{"end_of_day": "2026-10-02", "sora": "3.12"}] * 1000,
        }
    }
    page2 = MagicMock(status_code=200)
    page2.json.return_value = {
        "result": {
            "records": [{"end_of_day": "2026-10-01", "sora": "3.10"}],
        }
    }
    with patch(
        "src.pricing.rates.fixing_predictor.public_feeds.requests.get",
        side_effect=[page1, page2],
    ):
        df = fetch_mas_sora_history(datetime.date(2026, 10, 1), datetime.date(2026, 10, 5))
    assert len(df) == 2
    assert abs(df.loc["2026-10-01", "fixing"] - 3.10) < 1e-6

    html_resp = MagicMock(status_code=200)
    html_resp.json.side_effect = ValueError("not json")
    with patch("src.pricing.rates.fixing_predictor.public_feeds.requests.get", return_value=html_resp):
        df_bad = fetch_mas_sora_history(datetime.date(2026, 10, 1), datetime.date(2026, 10, 5))
    assert df_bad.empty


def test_fetch_fred_rate_csv_mocked():
    resp = MagicMock(status_code=200, text="observation_date,SOFR\n2026-10-01,4.82\n2026-10-02,4.84\n")
    with patch("src.pricing.rates.fixing_predictor.public_feeds.requests.get", return_value=resp):
        df = fetch_fred_rate_csv("SOFR", datetime.date(2026, 10, 1), datetime.date(2026, 10, 2))
    assert len(df) == 2
    assert abs(df.loc["2026-10-02", "sofr"] - 4.84) < 1e-6


def test_fetch_bot_thor_history_absent_key_and_mocked(monkeypatch):
    monkeypatch.delenv("BOT_API_KEY", raising=False)
    df_no_key = fetch_bot_thor_history(datetime.date(2026, 10, 1), datetime.date(2026, 10, 5))
    assert df_no_key.empty

    rate_resp = MagicMock(status_code=200)
    rate_resp.json.return_value = {
        "result": {"data": {"data_detail": [{"period": "2026-10-02", "thor": "2.25", "vol": "120000"}]}}
    }
    pol_resp = MagicMock(status_code=200)
    pol_resp.json.return_value = {
        "result": {"data": {"data_detail": [{"period": "2026-10-02", "policy_rate": "2.25"}]}}
    }
    with patch(
        "src.pricing.rates.fixing_predictor.public_feeds.requests.get",
        side_effect=[rate_resp, pol_resp],
    ):
        df_ok = fetch_bot_thor_history(
            datetime.date(2026, 10, 1),
            datetime.date(2026, 10, 5),
            api_key="test-key",
        )
    assert len(df_ok) == 1
    assert abs(df_ok.loc["2026-10-02", "fixing"] - 2.25) < 1e-6
    assert abs(df_ok.loc["2026-10-02", "policy_rate"] - 2.25) < 1e-6


def test_dao_returns_unavailable_never_synthetic_when_empty(tmp_path):
    dao_obj = UnifiedFixingDAO(cache_dir=tmp_path)
    with patch.object(dao_obj, "_read_canonical_sql", return_value=None):
        res = dao_obj.load_historical_panel(
            BenchmarkId.THOR_ON,
            datetime.date(2025, 1, 1),
            datetime.date(2025, 6, 1),
            policy=AccessPolicy.BACKTEST,
        )
    assert res.status == DataStatus.UNAVAILABLE
    assert res.data is None
    assert len(res.warnings) >= 1


def test_intraday_trades_never_leak_cached_fixing(tmp_path):
    dao_obj = UnifiedFixingDAO(cache_dir=tmp_path)
    trades = dao_obj.get_intraday_trades(BenchmarkId.SORA_ON, datetime.date(2026, 10, 2))
    assert trades == []


def test_dao_backfill_and_sqlite_canonical_merge(tmp_path):
    engine = create_engine("sqlite:///:memory:")
    dates = pd.bdate_range("2026-09-01", periods=20)
    with engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE daily_prices ("
                "symbol TEXT, field TEXT, trade_date DATE, close_price REAL, sett_price REAL)"
            )
        )
        conn.execute(
            text("CREATE TABLE curve_objects (curve_key TEXT, as_of_date DATE, tenor_rates TEXT)")
        )
        for idx_i, dt in enumerate(dates):
            d_str = dt.date().isoformat()
            conn.execute(
                text("INSERT INTO daily_prices VALUES (:s, 'close_price', :d, :v, NULL)"),
                [
                    {"s": "USDHKD Curncy", "d": d_str, "v": 7.78 + 0.001 * idx_i},
                    {"s": "HKDON Curncy", "d": d_str, "v": -1.5},
                    {"s": "HKD1M Curncy", "d": d_str, "v": -35.0},
                ],
            )
            conn.execute(
                text("INSERT INTO curve_objects VALUES ('HKD-OIS', :d, :r)"),
                {"d": d_str, "r": json.dumps({"1W": 3.40, "1M": 3.55, "3M": 3.70})},
            )

    hkma_df = pd.DataFrame(
        {
            "hibor_overnight": [3.45 + 0.01 * i for i in range(len(dates))],
            "hibor_fixing_1m": [3.75 + 0.01 * i for i in range(len(dates))],
            "closing_balance": [44.8] * len(dates),
            "liquidity_metric": [44.8] * len(dates),
            "disc_win_base_rate": [4.75] * len(dates),
        },
        index=dates,
    )
    sofr_df = pd.DataFrame({"sofr": [4.82] * len(dates)}, index=dates)

    dao_obj = UnifiedFixingDAO(cache_dir=tmp_path)
    with (
        patch("src.pricing.rates.fixing_predictor.dao.data_dao.canonical_connection", side_effect=lambda: engine.connect()),
        patch("src.pricing.rates.fixing_predictor.dao.fetch_hkma_daily_liquidity", return_value=hkma_df),
        patch("src.pricing.rates.fixing_predictor.dao.fetch_fred_rate_csv", return_value=sofr_df),
    ):
        bf_res = dao_obj.backfill(BenchmarkId.HIBOR_ON, dates[0].date(), dates[-1].date())

    assert bf_res.status == DataStatus.VALID
    assert bf_res.data is not None
    assert len(bf_res.data) == 20
    parquet_path = tmp_path / "hibor_on.parquet"
    assert parquet_path.exists()
    schema = pq.read_schema(parquet_path)
    assert str(schema.field("date").type) == "date32[day]"

    with patch.object(dao_obj, "_read_canonical_sql", return_value=None):
        loaded = dao_obj.load_historical_panel(
            BenchmarkId.HIBOR_ON,
            dates[5].date(),
            dates[14].date(),
            policy=AccessPolicy.BACKTEST,
        )
    assert loaded.status == DataStatus.VALID
    assert loaded.data is not None
    assert len(loaded.data) == 10
    assert abs(loaded.data["ois_1m"].iloc[0] - 3.55) < 1e-6
    assert abs(loaded.data["spot_fx"].iloc[0] - 7.785) < 1e-6


def test_fetch_bbg_history_uses_api_bloomberg_wide_and_long(tmp_path):
    dao_obj = UnifiedFixingDAO(cache_dir=tmp_path)
    dates = pd.bdate_range("2026-09-01", periods=5)
    tkrs = BBG_TICKER_MAP[BenchmarkId.HIBOR_ON]

    # Case 1: Wide MultiIndex DataFrame returned by api_bloomberg.bdh
    cols = pd.MultiIndex.from_tuples([(t, "PX_LAST") for t in [tkrs["fixing"], tkrs["policy"], tkrs["sofr"], tkrs["spot"], tkrs["fwd_on"]]])
    wide_df = pd.DataFrame(
        [[3.5, 4.75, 4.82, 7.78, -1.5]] * 5,
        index=dates,
        columns=cols,
    )
    with (
        patch("src.pricing.rates.fixing_predictor.dao._check_bbg_port", return_value=True),
        patch("src.core.api_bloomberg.bdh", return_value=wide_df) as mock_bdh,
    ):
        res_wide = dao_obj._fetch_bbg_history(BenchmarkId.HIBOR_ON, dates[0].date(), dates[-1].date())
    mock_bdh.assert_called_once()
    assert res_wide is not None
    assert res_wide.index.min() == dates[0]
    assert "fixing" in res_wide.columns and "us_sofr" in res_wide.columns

    # Case 2: Long-format DataFrame (date, ticker, field, value) must NOT corrupt index to 1970-01-01
    long_rows = []
    for dt in dates:
        for t, v in [(tkrs["fixing"], 3.55), (tkrs["policy"], 4.75), (tkrs["sofr"], 4.82), (tkrs["spot"], 7.79)]:
            long_rows.append({"date": dt.strftime("%Y-%m-%d"), "ticker": t, "field": "PX_LAST", "value": v})
    long_df = pd.DataFrame(long_rows)
    dao_obj._bbg_tested = False
    with (
        patch("src.pricing.rates.fixing_predictor.dao._check_bbg_port", return_value=True),
        patch("src.core.api_bloomberg.bdh", return_value=long_df),
    ):
        res_long = dao_obj._fetch_bbg_history(BenchmarkId.HIBOR_ON, dates[0].date(), dates[-1].date())
    assert res_long is not None
    assert res_long.index.min() == dates[0]
    assert abs(res_long["fixing"].iloc[0] - 3.55) < 1e-6


def test_get_market_observation_degraded_nan_tenor_and_missing_sofr(tmp_path):
    from src.data.access.types import DataResult, DataWarning

    dao_obj = UnifiedFixingDAO(cache_dir=tmp_path)
    dates = pd.bdate_range("2026-09-01", periods=12)
    as_of = datetime.datetime.combine(dates[-1].date(), datetime.time(10, 0))

    # Case 1: DEGRADED panel with NaN fwd_tenor_days and NaN optional fields
    panel_nan_opt = pd.DataFrame(
        {
            "fixing": [3.50] * 12,
            "policy_rate": [4.75] * 12,
            "us_sofr": [4.82] * 12,
            "spot_fx": [7.78] * 12,
            "fwd_points": [float("nan")] * 12,
            "fwd_tenor_days": [float("nan")] * 12,
            "liquidity_metric": [float("nan")] * 12,
            "spread": [-1.25] * 12,
            "is_month_end": [False] * 12,
            "is_quarter_end": [False] * 12,
        },
        index=dates,
    )
    degraded_res = DataResult(data=panel_nan_opt, status=DataStatus.DEGRADED, source="PARQUET_CACHE")
    with patch.object(dao_obj, "load_historical_panel", return_value=degraded_res):
        obs = dao_obj.get_market_observation(BenchmarkId.HIBOR_1M, as_of)
    assert obs is not None
    assert obs.forward_tenor_days == 30
    assert obs.forward_points == 0.0
    assert obs.liquidity_metric == 0.0

    # Case 2: Missing / all-NaN us_sofr must return None rather than substituting local fixing
    panel_no_sofr = panel_nan_opt.drop(columns=["us_sofr"])
    no_sofr_res = DataResult(
        data=panel_no_sofr,
        status=DataStatus.DEGRADED,
        missing=("us_sofr",),
        warnings=(DataWarning(code="PARTIAL_FEATURES", message="Missing us_sofr", severity="warning"),),
    )
    with patch.object(dao_obj, "load_historical_panel", return_value=no_sofr_res):
        assert dao_obj.get_market_observation(BenchmarkId.HIBOR_ON, as_of) is None


def test_source_attribution_and_null_json_feeds(tmp_path):
    dates = pd.bdate_range("2026-09-01", periods=15)
    sql_fx_only = pd.DataFrame({"spot_fx": [7.78] * 15}, index=dates)
    pq_with_fix = pd.DataFrame({"fixing": [3.50] * 15, "policy_rate": [4.75] * 15, "us_sofr": [4.82] * 15}, index=dates)
    dao_obj = UnifiedFixingDAO(cache_dir=tmp_path)
    with (
        patch.object(dao_obj, "_read_canonical_sql", return_value=sql_fx_only),
        patch.object(dao_obj, "_read_parquet_cache", return_value=pq_with_fix),
    ):
        res = dao_obj.load_historical_panel(BenchmarkId.HIBOR_ON, dates[0].date(), dates[-1].date())
    assert res.source == "PARQUET_CACHE"

    null_resp = MagicMock(status_code=200)
    null_resp.json.return_value = {"result": None}
    with patch("src.pricing.rates.fixing_predictor.public_feeds.requests.get", return_value=null_resp):
        assert fetch_hkma_daily_liquidity(dates[0].date(), dates[-1].date()).empty
        assert fetch_mas_sora_history(dates[0].date(), dates[-1].date()).empty
        assert fetch_bot_thor_history(dates[0].date(), dates[-1].date(), api_key="k").empty


def test_zero_mock_compliance_in_sources():
    root = Path(__file__).resolve().parents[4] / "src" / "pricing" / "rates" / "fixing_predictor"
    for fname in ("public_feeds.py", "dao.py", "dao_market_data.py"):
        src_text = (root / fname).read_text(encoding="utf-8")
        for forbidden in ("np.random", "RandomState", "np.sin", "_fixing_level_cache"):
            assert forbidden not in src_text, f"Forbidden token {forbidden!r} found in {fname}"


def test_joint_forward_fill_preserves_30d_tenor_on_gap_row(tmp_path):
    dao_obj = UnifiedFixingDAO(cache_dir=tmp_path)
    idx = pd.bdate_range("2026-09-01", periods=5)
    raw = pd.DataFrame(
        {
            "fixing": [3.50, 3.51, 3.52, 3.53, 3.54],
            "policy_rate": [4.75] * 5,
            "us_sofr": [4.82] * 5,
            "spot_fx": [7.78] * 5,
            "fwd_on": [float("nan"), float("nan"), float("nan"), -1.5, float("nan")],
            "fwd_1m": [float("nan"), -35.0, float("nan"), float("nan"), float("nan")],
        },
        index=idx,
    )
    assigned = dao_obj._assign_forward_points(BenchmarkId.HIBOR_ON, raw)
    assert pd.isna(assigned["fwd_tenor_days"].iloc[0])
    assert assigned["fwd_tenor_days"].iloc[1] == 30.0
    assert pd.isna(assigned["fwd_tenor_days"].iloc[2])
    assert assigned["fwd_tenor_days"].iloc[3] == 1.0
    assert pd.isna(assigned["fwd_tenor_days"].iloc[4])

    norm = dao_obj._normalize_panel(BenchmarkId.HIBOR_ON, raw)
    assert pd.isna(norm["fwd_points"].iloc[0])
    assert list(norm["fwd_tenor_days"]) == [1.0, 30.0, 30.0, 1.0, 1.0]
    assert list(norm["fwd_points"].iloc[1:]) == [-35.0, -35.0, -1.5, -1.5]

    norm_1m = dao_obj._normalize_panel(BenchmarkId.HIBOR_1M, raw)
    assert list(norm_1m["fwd_tenor_days"]) == [30.0] * 5


def test_get_market_observation_non_leakage_calendar_and_result(tmp_path):
    from src.data.access.types import DataResult, DataWarning
    from src.strategies.turn_detector import last_joint_business_day_of_month

    dao_obj = UnifiedFixingDAO(cache_dir=tmp_path)
    me_oct = last_joint_business_day_of_month(2026, 10, pair="USDHKD")
    dates = pd.bdate_range(end=me_oct, periods=15)
    base_fix = [3.40 + 0.01 * (i % 4) for i in range(15)]
    panel = pd.DataFrame(
        {
            "fixing": base_fix,
            "policy_rate": [4.75] * 15,
            "us_sofr": [4.82] * 15,
            "spot_fx": [7.78] * 15,
            "fwd_points": [-2.0] * 15,
            "fwd_tenor_days": [1.0] * 15,
            "liquidity_metric": [45.0] * 15,
            "spread": [f - 4.75 for f in base_fix],
        },
        index=dates,
    )
    shocked = panel.copy()
    shocked.iloc[-1, shocked.columns.get_loc("fixing")] = 55.0
    shocked.iloc[-1, shocked.columns.get_loc("spread")] = 50.25
    as_of = datetime.datetime.combine(me_oct, datetime.time(10, 0))

    res_base = DataResult(data=panel, status=DataStatus.VALID, source="PARQUET_CACHE")
    res_shock = DataResult(data=shocked, status=DataStatus.VALID, source="PARQUET_CACHE")
    with patch.object(dao_obj, "load_historical_panel", return_value=res_base):
        obs_base = dao_obj.get_market_observation(BenchmarkId.HIBOR_ON, as_of)
        assert dao_obj.get_market_observation(
            BenchmarkId.HIBOR_ON, datetime.datetime.combine(dates[0].date(), datetime.time(10, 0))
        ) is None
    with patch.object(dao_obj, "load_historical_panel", return_value=res_shock):
        obs_shock = dao_obj.get_market_observation(BenchmarkId.HIBOR_ON, as_of)

    assert obs_base is not None and obs_shock is not None
    assert obs_base.prior_fixing == pytest.approx(base_fix[-2])
    assert obs_shock.prior_fixing == pytest.approx(obs_base.prior_fixing)
    assert obs_shock.realized_vol_5d == pytest.approx(obs_base.realized_vol_5d, abs=1e-12)
    assert obs_shock.realized_vol_20d == pytest.approx(obs_base.realized_vol_20d, abs=1e-12)
    assert obs_base.is_month_end is True
    assert obs_base.days_to_month_end == 0

    warn = DataWarning(code="PARTIAL_FEATURES", message="Missing columns: fwd_points", severity="warning")
    deg_res = DataResult(data=panel, status=DataStatus.DEGRADED, source="PARQUET_CACHE", warnings=(warn,))
    with patch.object(dao_obj, "load_historical_panel", return_value=deg_res):
        obs_res = dao_obj.get_market_observation_result(BenchmarkId.HIBOR_ON, as_of)
    assert obs_res.status == DataStatus.DEGRADED
    assert obs_res.source == "PARQUET_CACHE"
    assert obs_res.warnings == (warn,)
    assert obs_res.data is not None and len(obs_res.data[1]) == 15
