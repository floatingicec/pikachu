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
    assert BBG_TICKER_MAP[BenchmarkId.THOR_ON]["policy"] == "THRP1DAY Index"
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


def test_zero_mock_compliance_in_sources():
    root = Path(__file__).resolve().parents[4] / "src" / "pricing" / "rates" / "fixing_predictor"
    for fname in ("public_feeds.py", "dao.py", "dao_market_data.py"):
        src_text = (root / fname).read_text(encoding="utf-8")
        for forbidden in ("np.random", "RandomState", "np.sin", "_fixing_level_cache"):
            assert forbidden not in src_text, f"Forbidden token {forbidden!r} found in {fname}"
