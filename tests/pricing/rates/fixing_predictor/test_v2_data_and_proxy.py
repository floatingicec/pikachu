"""Tests for v2 multi-channel Zero-Mock data layer, manual CSV drop-ins, and research-only curve proxy."""

from __future__ import annotations

import datetime
import json
from unittest.mock import patch

import pandas as pd
import pytest
from sqlalchemy import create_engine, text

from src.data.access.types import AccessPolicy, DataResult, DataStatus
from src.pricing.rates.fixing_predictor.dao import UnifiedFixingDAO
from src.pricing.rates.fixing_predictor.public_feeds import (
    load_manual_dropin_csv,
    parse_mas_csv_text,
    parse_thaibma_thor_csv,
)
from src.pricing.rates.fixing_predictor.types import BenchmarkId


def test_parse_mas_and_thaibma_csv_exports():
    mas_csv = "End of Day,SORA,1-Month Compounded SORA\n2026-10-01,2.4512,2.5001\n2026-10-02,2.4600,2.5050\n"
    df_mas = parse_mas_csv_text(mas_csv)
    assert len(df_mas) == 2 and abs(df_mas.loc["2026-10-02", "fixing"] - 2.4600) < 1e-6
    assert abs(df_mas.loc["2026-10-02", "comp_sora_1m"] - 2.5050) < 1e-6

    mas_preamble = (
        "Domestic Interest Rates\n"
        "SORA Value Date,SORA,1-Month Compounded SORA,3-Month Compounded SORA,MAS 4W Bill\n"
        "2026-10-01,2.4512,2.5001,2.5200,2.6000\n"
    )
    df_mas_pre = parse_mas_csv_text(mas_preamble)
    assert len(df_mas_pre) == 1
    assert abs(df_mas_pre.loc["2026-10-01", "comp_sora_3m"] - 2.5200) < 1e-6
    assert abs(df_mas_pre.loc["2026-10-01", "mas_bill_4w"] - 2.6000) < 1e-6

    thor_csv = "Trade Date,THOR (%),Volume (THB mn)\n2026-10-01,2.2410,58200\n2026-10-02,2.2450,61500\n"
    df_thor = parse_thaibma_thor_csv(thor_csv)
    assert len(df_thor) == 2 and abs(df_thor.loc["2026-10-02", "fixing"] - 2.2450) < 1e-6
    assert abs(df_thor.loc["2026-10-02", "liquidity_metric"] - 61.5) < 1e-6


def test_manual_dropin_csv_loads_sora(tmp_path):
    csv_path = tmp_path / "sora_on.csv"
    dates = pd.bdate_range("2026-08-03", periods=15)
    pd.DataFrame({"date": dates.strftime("%Y-%m-%d"), "fixing": [2.4 + 0.01 * i for i in range(15)]}).to_csv(
        csv_path, index=False
    )
    df = load_manual_dropin_csv(
        BenchmarkId.SORA_ON, datetime.date(2026, 8, 1), datetime.date(2026, 9, 1), manual_dir=tmp_path
    )
    assert len(df) == 15 and "fixing" in df.columns

    # Missing file returns empty DataFrame cleanly
    df_missing = load_manual_dropin_csv(
        BenchmarkId.THOR_ON, datetime.date(2026, 8, 1), datetime.date(2026, 9, 1), manual_dir=tmp_path
    )
    assert df_missing.empty


def test_governed_fred_merges_sofr_and_liquidity_into_panel(tmp_path, rates_panel_factory):
    panel = rates_panel_factory(BenchmarkId.HIBOR_ON, n_days=40, seed=1).drop(
        columns=["us_sofr", "us_effr", "fed_on_rrp", "us_tga"], errors="ignore"
    )
    fred_df = pd.DataFrame(
        {"us_sofr": 4.35, "us_effr": 4.33, "fed_on_rrp": 120.0, "us_tga": 750000.0},
        index=panel.index,
    )
    dao_obj = UnifiedFixingDAO(cache_dir=tmp_path)
    with (
        patch.object(dao_obj, "_read_canonical_sql", return_value=panel),
        patch.object(dao_obj, "_read_governed_fred", return_value=fred_df),
        patch.object(dao_obj, "_read_manual_csv", return_value=None),
    ):
        res = dao_obj.load_historical_panel(
            BenchmarkId.HIBOR_ON, panel.index[0].date(), panel.index[-1].date(), policy=AccessPolicy.BACKTEST
        )
    assert res.status == DataStatus.VALID
    assert res.data is not None and res.data["us_sofr"].notna().all()
    assert "fed_on_rrp" in res.data.columns and "us_tga" in res.data.columns
    assert "us_effr" in res.data.columns


def test_read_governed_fred_pivots_and_handles_empty(tmp_path):
    dates = pd.bdate_range("2026-07-01", periods=5)
    frames = {
        "SOFR": pd.DataFrame({"series_id": "SOFR", "report_date": dates.date, "metric_value": 4.35}),
        "DFF": pd.DataFrame({"series_id": "DFF", "report_date": dates.date, "metric_value": 4.33}),
        "RRPONTSYD": pd.DataFrame({"series_id": "RRPONTSYD", "report_date": dates.date, "metric_value": 150.0}),
        "WTREGEN": pd.DataFrame({"series_id": "WTREGEN", "report_date": dates.date, "metric_value": 720000.0}),
    }

    def _fake_fred_history(series_id=None, start_date=None, end_date=None, **_kwargs):
        return DataResult(data=frames[series_id], status=DataStatus.DEGRADED, source="FRED_DB")

    dao_obj = UnifiedFixingDAO(cache_dir=tmp_path)
    with patch("src.data.access.facade._FreeSourcesNamespace.fred_history", side_effect=_fake_fred_history):
        out = dao_obj._read_governed_fred(dates[0].date(), dates[-1].date())
    assert out is not None
    assert list(out.columns) == ["us_sofr", "us_effr", "fed_on_rrp", "us_tga"]
    assert len(out) == 5
    assert out["us_sofr"].iloc[0] == pytest.approx(4.35)

    with patch("src.data.access.facade._FreeSourcesNamespace.fred_history", side_effect=RuntimeError("db down")):
        assert dao_obj._read_governed_fred(dates[0].date(), dates[-1].date()) is None


def test_canonical_sql_pulls_cnh_cnrr007_and_usd_ois(tmp_path):
    engine = create_engine("sqlite:///:memory:")
    dates = pd.bdate_range("2026-09-01", periods=15)
    with engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE daily_prices ("
                "symbol TEXT, field TEXT, trade_date DATE, close_price REAL, sett_price REAL)"
            )
        )
        conn.execute(text("CREATE TABLE curve_objects (curve_key TEXT, as_of_date DATE, tenor_rates TEXT)"))
        for i, dt in enumerate(dates):
            d_str = dt.date().isoformat()
            conn.execute(
                text("INSERT INTO daily_prices VALUES (:s, 'close_price', :d, :v, NULL)"),
                [
                    {"s": "HIHDO/N Index", "d": d_str, "v": 3.50 + 0.01 * i},
                    {"s": "HKBASE Index", "d": d_str, "v": 4.75},
                    {"s": "USDHKD Curncy", "d": d_str, "v": 7.78},
                    {"s": "CNRR007 Index", "d": d_str, "v": 1.85},
                ],
            )
            conn.execute(
                text("INSERT INTO curve_objects VALUES (:ck, :d, :r)"),
                [
                    {"ck": "HKD-OIS", "d": d_str, "r": json.dumps({"1M": 3.55, "3M": 3.70})},
                    {"ck": "USD-OIS", "d": d_str, "r": json.dumps({"1W": 4.30, "1M": 4.32})},
                ],
            )
    dao_obj = UnifiedFixingDAO(cache_dir=tmp_path)
    with patch("src.pricing.rates.fixing_predictor.dao.data_dao.canonical_connection", side_effect=lambda: engine.connect()):
        sql_df = dao_obj._read_canonical_sql(BenchmarkId.HIBOR_ON, dates[0].date(), dates[-1].date())
    assert sql_df is not None
    assert "cnh_cnrr007" in sql_df.columns and sql_df["cnh_cnrr007"].iloc[0] == pytest.approx(1.85)
    assert sql_df["usd_ois_1w"].iloc[0] == pytest.approx(4.30)
    assert sql_df["usd_ois_1m"].iloc[0] == pytest.approx(4.32)


def test_curve_proxy_requires_opt_in_and_tags_degraded(tmp_path):
    idx = pd.bdate_range("2026-07-01", periods=30)
    sql_only_curve = pd.DataFrame({"ois_1m": [2.10] * 30, "spot_fx": [1.32] * 30}, index=idx)
    dao_obj = UnifiedFixingDAO(cache_dir=tmp_path)
    with (
        patch.object(dao_obj, "_read_canonical_sql", return_value=sql_only_curve),
        patch.object(dao_obj, "_read_governed_fred", return_value=None),
        patch.object(dao_obj, "_read_manual_csv", return_value=None),
    ):
        strict_res = dao_obj.load_historical_panel(
            BenchmarkId.SORA_ON, idx[0].date(), idx[-1].date(), allow_curve_proxy=False
        )
        proxy_res = dao_obj.load_historical_panel(
            BenchmarkId.SORA_ON, idx[0].date(), idx[-1].date(), allow_curve_proxy=True
        )
    assert strict_res.status == DataStatus.UNAVAILABLE and strict_res.data is None
    assert proxy_res.status == DataStatus.DEGRADED and proxy_res.data is not None
    assert proxy_res.data.attrs.get("is_curve_proxy") is True
    assert any(w.code == "CURVE_PROXY_RESEARCH_ONLY" for w in proxy_res.warnings)

    # THOR_ON uses ois_1w with fallback to ois_1m
    thor_1w = pd.DataFrame({"ois_1w": [1.95] * 20, "ois_1m": [2.05] * 20}, index=idx[:20])
    thor_1m_only = pd.DataFrame({"ois_1m": [2.05] * 20}, index=idx[:20])
    with (
        patch.object(dao_obj, "_read_governed_fred", return_value=None),
        patch.object(dao_obj, "_read_manual_csv", return_value=None),
    ):
        with patch.object(dao_obj, "_read_canonical_sql", return_value=thor_1w):
            r_1w = dao_obj.load_historical_panel(BenchmarkId.THOR_ON, idx[0].date(), idx[19].date(), allow_curve_proxy=True)
        with patch.object(dao_obj, "_read_canonical_sql", return_value=thor_1m_only):
            r_1m = dao_obj.load_historical_panel(BenchmarkId.THOR_ON, idx[0].date(), idx[19].date(), allow_curve_proxy=True)
    assert r_1w.data is not None and r_1w.data["fixing"].iloc[0] == pytest.approx(1.95)
    assert r_1m.data is not None and r_1m.data["fixing"].iloc[0] == pytest.approx(2.05)
    assert r_1w.data.attrs.get("is_curve_proxy") is True
    assert any(w.code == "CURVE_PROXY_RESEARCH_ONLY" for w in r_1w.warnings)


def test_rates_panel_factory_includes_v2_columns(rates_panel_factory):
    df = rates_panel_factory(BenchmarkId.HIBOR_ON, n_days=30, seed=7)
    for col in (
        "opening_balance",
        "closing_balance",
        "us_effr",
        "fed_on_rrp",
        "us_tga",
        "cnh_cnrr007",
        "usd_ois_1m",
    ):
        assert col in df.columns
        assert df[col].notna().all()


def test_backfill_merges_manual_csv_and_governed_fred(tmp_path):
    dates = pd.bdate_range("2026-08-03", periods=15)
    manual_df = pd.DataFrame(
        {"fixing": [2.40 + 0.01 * i for i in range(15)], "policy_rate": [2.60] * 15},
        index=dates,
    )
    fred_df = pd.DataFrame(
        {"us_sofr": 4.35, "us_effr": 4.33, "fed_on_rrp": 110.0, "us_tga": 740000.0},
        index=dates,
    )
    sql_df = pd.DataFrame(
        {"spot_fx": [1.32] * 15, "fwd_on": [-1.2] * 15, "cnh_cnrr007": [1.82] * 15, "usd_ois_1m": [4.30] * 15},
        index=dates,
    )
    dao_obj = UnifiedFixingDAO(cache_dir=tmp_path)
    with (
        patch.object(dao_obj, "_fetch_public_benchmark_feed", return_value=pd.DataFrame()),
        patch.object(dao_obj, "_read_manual_csv", return_value=manual_df),
        patch("src.pricing.rates.fixing_predictor.dao.fetch_fred_rate_csv", return_value=pd.DataFrame()),
        patch.object(dao_obj, "_read_governed_fred", return_value=fred_df),
        patch.object(dao_obj, "_read_canonical_sql", return_value=sql_df),
    ):
        res = dao_obj.backfill(BenchmarkId.SORA_ON, dates[0].date(), dates[-1].date())
    assert res.status == DataStatus.VALID
    assert res.data is not None and len(res.data) == 15
    assert res.data["us_effr"].iloc[0] == pytest.approx(4.33)
    assert res.data["cnh_cnrr007"].iloc[0] == pytest.approx(1.82)
    assert res.data["usd_ois_1m"].iloc[0] == pytest.approx(4.30)
    assert (tmp_path / "sora_on.parquet").exists()


def test_ois_on_only_proxy_path_degraded_dao_source(tmp_path):
    from src.pricing.rates.fixing_predictor.dao import DataSourceType

    idx = pd.bdate_range("2026-07-01", periods=30)
    sql_df = pd.DataFrame({"_ois_on": [3.10] * 30, "spot_fx": [1.32] * 30}, index=idx)
    dao_obj = UnifiedFixingDAO(cache_dir=tmp_path)
    with (
        patch.object(dao_obj, "_read_canonical_sql", return_value=sql_df),
        patch.object(dao_obj, "_read_governed_fred", return_value=None),
        patch.object(dao_obj, "_read_manual_csv", return_value=None),
    ):
        res = dao_obj.load_historical_panel(
            BenchmarkId.HIBOR_ON, idx[0].date(), idx[-1].date(),
            policy=AccessPolicy.BACKTEST, allow_curve_proxy=True,
        )
    assert res.status == DataStatus.DEGRADED and res.data is not None
    assert res.source == DataSourceType.DAO_DATABASE.value
    assert "_ois_on" not in res.data.columns
    assert res.data["fixing"].iloc[0] == pytest.approx(3.10)


def test_csv_value_date_header_and_quoted_thousands():
    df = parse_mas_csv_text("SORA Value Date,SORA\n2026-10-01,2.4512\n")
    assert len(df) == 1 and abs(df.loc["2026-10-01", "fixing"] - 2.4512) < 1e-6
    thor = parse_thaibma_thor_csv('Trade Date,THOR (%),Volume (THB mn)\n2026-10-01,2.2410,"58,200"\n')
    assert abs(thor.loc["2026-10-01", "liquidity_metric"] - 58.2) < 1e-6
    thor_bn = parse_thaibma_thor_csv("Trade Date,THOR (%),Volume (THB bn)\n2026-10-01,2.2410,5200\n")
    assert abs(thor_bn.loc["2026-10-01", "liquidity_metric"] - 5200.0) < 1e-6


def test_partial_sora_spot_stitches_ois_proxy_while_full_spot_stays_valid(tmp_path):
    idx_180 = pd.bdate_range("2025-01-01", periods=180)
    partial_spot = pd.DataFrame(
        {
            "fixing": [2.75 + 0.005 * i for i in range(40)],
            "policy_rate": [2.90] * 40,
            "us_sofr": [4.35] * 40,
            "spot_fx": [1.33] * 40,
            "fwd_points": [-1.2] * 40,
        },
        index=idx_180[-40:],
    )
    sql_curve = pd.DataFrame(
        {
            "ois_1m": [2.50 + 0.001 * i for i in range(180)],
            "policy_rate": [2.90] * 180,
            "us_sofr": [4.35] * 180,
            "spot_fx": [1.33] * 180,
            "fwd_on": [-1.2] * 180,
        },
        index=idx_180,
    )
    dao_obj = UnifiedFixingDAO(cache_dir=tmp_path)
    dao_obj._write_parquet_cache(BenchmarkId.SORA_ON, partial_spot)
    with (
        patch.object(dao_obj, "_read_canonical_sql", return_value=sql_curve),
        patch.object(dao_obj, "_read_governed_fred", return_value=None),
        patch.object(dao_obj, "_read_manual_csv", return_value=None),
    ):
        stitched = dao_obj.load_historical_panel(
            BenchmarkId.SORA_ON, idx_180[0].date(), idx_180[-1].date(), allow_curve_proxy=True
        )
    assert stitched.status == DataStatus.DEGRADED
    assert stitched.data is not None and len(stitched.data) == 180
    assert stitched.data.attrs.get("is_curve_proxy") is True
    assert stitched.data.attrs.get("data_status") == DataStatus.DEGRADED.value
    assert any(w.code == "CURVE_PROXY_RESEARCH_ONLY" for w in stitched.warnings)
    # Real spot values on the last 40 dates are preserved verbatim
    for dt_i, expected_fix in partial_spot["fixing"].items():
        assert stitched.data.loc[dt_i, "fixing"] == pytest.approx(expected_fix)

    # Full 150-row authentic spot series (>= 120 rows) must remain untouched VALID / non-proxy
    full_spot = pd.DataFrame(
        {
            "fixing": [2.80 + 0.002 * i for i in range(150)],
            "policy_rate": [2.90] * 150,
            "us_sofr": [4.35] * 150,
            "spot_fx": [1.33] * 150,
            "fwd_points": [-1.2] * 150,
        },
        index=idx_180[-150:],
    )
    dao_full = UnifiedFixingDAO(cache_dir=tmp_path / "full")
    dao_full._write_parquet_cache(BenchmarkId.SORA_ON, full_spot)
    with (
        patch.object(dao_full, "_read_canonical_sql", return_value=sql_curve),
        patch.object(dao_full, "_read_governed_fred", return_value=None),
        patch.object(dao_full, "_read_manual_csv", return_value=None),
    ):
        authentic = dao_full.load_historical_panel(
            BenchmarkId.SORA_ON, idx_180[0].date(), idx_180[-1].date(), allow_curve_proxy=True
        )
    assert authentic.status == DataStatus.VALID
    assert authentic.data is not None and len(authentic.data) == 150
    assert authentic.data.attrs.get("is_curve_proxy") is False
    assert authentic.data.attrs.get("data_status") == DataStatus.VALID.value
