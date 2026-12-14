# -*- coding: utf-8 -*-
"""Regression tests for the 6 systematic error-log root causes & hygiene fixes."""
from __future__ import annotations

from datetime import date, datetime, timezone
import json
import logging
import os
import sqlite3
from types import SimpleNamespace

import pandas as pd
import pytest
from plotly.utils import PlotlyJSONEncoder

from src.data.access.providers.base import ProviderUnavailableError
from src.data.access.providers.bloomberg import BloombergProvider
from src.data.access.providers import public_market
from src.data.access.requests import HistoryRequest
from src.data.access.storage.mariadb import MariaDBMarketStore
from src.risk import cb_policy_monitor


@pytest.mark.real_bloomberg_wrapper
def test_bloomberg_provider_skips_cftc_imm_symbols_without_calling_bdh():
    """CFTC-only IMM0*/CFTC* symbols must never hit xbbg/bdh."""
    bdh_calls: list[list[str]] = []

    class _SpyBloombergClient:
        def bdh(self, tickers, fields, start, end, **kwargs):
            tick_list = [tickers] if isinstance(tickers, str) else list(tickers)
            bdh_calls.append(tick_list)
            return pd.DataFrame([
                {"trade_date": "2026-12-10", "symbol": tick_list[0], "close_price": 1.08},
                {"trade_date": "2026-12-11", "symbol": tick_list[0], "close_price": 1.09},
            ])

    provider = BloombergProvider(client=_SpyBloombergClient())

    # 1. All-CFTC request must raise ProviderUnavailableError without calling bdh
    cftc_req = HistoryRequest(
        symbols=("IMM0EN NCNG Index", "CFTCGCNL Index"),
        start=date(2026, 12, 1),
        end=date(2026, 12, 11),
        fields=("close_price",),
    )
    with pytest.raises(ProviderUnavailableError, match="public_market"):
        provider.fetch_history(cftc_req)
    assert bdh_calls == [], f"Expected zero bdh calls for CFTC-only symbols, got {bdh_calls}"

    # 2. Mixed request must filter out IMM0* and query Bloomberg ONLY for valid BBG tickers
    mixed_req = HistoryRequest(
        symbols=("IMM0EN NCNG Index", "EURUSD Curncy"),
        start=date(2026, 12, 1),
        end=date(2026, 12, 11),
        fields=("close_price",),
    )
    batch = provider.fetch_history(mixed_req)
    assert len(bdh_calls) == 1
    assert bdh_calls[0] == ["EURUSD Curncy"]
    assert not batch.frame.empty
    assert set(batch.frame["symbol"].unique()) == {"EURUSD Curncy"}


def test_public_market_cftc_uses_requests_verify_true_not_curl(monkeypatch):
    """_fetch_cftc_cot_series must use requests.get(..., verify=True) instead of curl.exe."""
    captured: dict = {}

    class _FakeResp:
        def raise_for_status(self):
            return None

        def json(self):
            return [
                {
                    "report_date_as_yyyy_mm_dd": "2026-12-01T00:00:00.000",
                    "noncomm_positions_long_all": "185000",
                    "noncomm_positions_short_all": "120000",
                    "open_interest_all": "650000",
                },
                {
                    "report_date_as_yyyy_mm_dd": "2026-12-08T00:00:00.000",
                    "noncomm_positions_long_all": "195000",
                    "noncomm_positions_short_all": "115000",
                    "open_interest_all": "670000",
                },
            ]

    def _fake_get(url, **kwargs):
        captured["url"] = url
        captured["kwargs"] = kwargs
        return _FakeResp()

    def _forbid_subprocess(*args, **kwargs):
        raise AssertionError("curl.exe subprocess must NOT be called for CFTC COT fetch")

    # Clear any prior cooldown state on cftc host
    with public_market._HOST_COOLDOWN_LOCK:
        public_market._HOST_UNAVAILABLE_UNTIL.pop("cftc", None)

    monkeypatch.setattr(public_market.requests, "get", _fake_get)
    monkeypatch.setattr(public_market.subprocess, "run", _forbid_subprocess)

    df = public_market._fetch_cftc_cot_series("099741", "net_long", "2026-12-01", "2026-12-11")
    assert not df.empty
    assert captured["kwargs"].get("verify") is True
    assert "publicreporting.cftc.gov/resource/6dca-aqww.json" in captured["url"]
    # Latest business day (2026-12-11) carries 2026-12-08 net long = 195000 - 115000 = 80000
    assert float(df.iloc[-1]["value"]) == pytest.approx(80000.0)


def test_mariadb_store_canonical_ordering_beats_higher_id_stale_ohlc():
    """MariaDB daily_prices SQL ordering must place canonical dataset_version/close_price rows last."""
    sql = MariaDBMarketStore._build_read_rows_sql(
        dialect="mysql",
        target_table="daily_prices",
        symbols=":symbol_0",
        fields=":field_0",
    )
    assert "CASE WHEN dp.dataset_version IS NOT NULL THEN 1 ELSE 0 END ASC" in sql
    assert "COALESCE(dp.ingested_at, dp.created_at) ASC" in sql
    assert "CASE WHEN dp.field IN ('close_price', 'PX_LAST') THEN 1 ELSE 0 END ASC" in sql
    assert sql.rstrip().endswith("dp.id ASC")

    # Prove ordering semantics on an actual SQL engine when corrupted OHLC row has HIGHER id
    conn = sqlite3.connect(":memory:")
    try:
        conn.execute(
            """
            CREATE TABLE daily_prices (
                id INTEGER PRIMARY KEY,
                symbol TEXT,
                trade_date TEXT,
                field TEXT,
                close_price REAL,
                dataset_version TEXT,
                ingested_at TEXT,
                created_at TEXT
            )
            """
        )
        conn.executemany(
            "INSERT INTO daily_prices VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (100, "USGG2YR Index", "2026-07-10", "close_price", 3.85, "v_2026_11_28", "2026-11-28 08:00:00", "2026-11-28 08:00:00"),
                (999, "USGG2YR Index", "2026-07-10", "OHLC", 99.50, None, "2026-07-25 02:00:00", "2026-07-25 02:00:00"),
            ],
        )
        ordered = pd.read_sql_query(
            """
            SELECT id, symbol, trade_date, field, close_price
            FROM daily_prices dp
            ORDER BY dp.trade_date, dp.symbol,
                     CASE WHEN dp.dataset_version IS NOT NULL THEN 1 ELSE 0 END ASC,
                     COALESCE(dp.ingested_at, dp.created_at) ASC,
                     CASE WHEN dp.field IN ('close_price', 'PX_LAST') THEN 1 ELSE 0 END ASC,
                     dp.id ASC
            """,
            conn,
        )
        deduped = ordered.drop_duplicates(subset=["symbol", "trade_date"], keep="last")
        assert len(deduped) == 1
        assert int(deduped.iloc[0]["id"]) == 100
        assert float(deduped.iloc[0]["close_price"]) == pytest.approx(3.85)
    finally:
        conn.close()


def test_signal_radar_never_queries_synthetic_basket_tickers(monkeypatch):
    """Signal Radar must skip synthetic basket targets when requesting prices from DAO."""
    from src.dash_app.tabs import signal_radar_tab

    requested_batches: list[tuple[str, ...]] = []

    def _fake_signals():
        return {
            "EM_FX_Carry_to_Vol": {
                "strategy_type": "cross_sectional_carry",
                "target_ticker": "EM_FX_BASKET",
                "params": {"rolling_window": 30, "z_threshold": 1.5},
            },
            "EM_Rates_US_Beta_Hedge": {
                "strategy_type": "macro_beta_overlay",
                "target_ticker": "EM_LOCAL_BOND_BASKET",
                "params": {"rolling_window": 30, "z_threshold": 1.5},
            },
            "SPX_Vol_Premium": {
                "strategy_type": "VolatilityRiskPremium",
                "target_ticker": "SPX Index",
                "params": {"rv_window": 20, "z_threshold": 1.5},
            },
        }

    def _fake_history(*args, **kwargs):
        syms = tuple(kwargs.get("symbols") or (args[0] if args else ()))
        requested_batches.append(syms)
        dates = pd.bdate_range("2026-08-01", periods=60)
        rows = []
        for s in syms:
            base = 100.0
            for i, d in enumerate(dates):
                val = base + 0.1 * i
                rows.append({"trade_date": d, "symbol": s, "high_price": val + 0.5, "low_price": val - 0.5, "close_price": val})
        return SimpleNamespace(data=pd.DataFrame(rows))

    monkeypatch.setattr(signal_radar_tab, "load_signals", _fake_signals)
    monkeypatch.setattr(
        signal_radar_tab,
        "unified_dao",
        SimpleNamespace(market=SimpleNamespace(history=_fake_history)),
    )
    with signal_radar_tab._PRICE_CACHE_LOCK:
        signal_radar_tab._PRICE_CACHE["key"] = None

    rendered = signal_radar_tab.render_live_signals(1)
    assert len(requested_batches) == 1
    sent = set(requested_batches[0])
    assert "EM_FX_BASKET Curncy" not in sent
    assert "EM_LOCAL_BOND_BASKET Curncy" not in sent
    assert "EM_FX_BASKET" not in sent
    assert "EM_LOCAL_BOND_BASKET" not in sent
    assert {"USDKRW Curncy", "USDMXN Curncy", "USDZAR Curncy", "USDSGD Curncy", "SPX Index"}.issubset(sent)
    # Strict JSON validation
    serialized = json.dumps(rendered, cls=PlotlyJSONEncoder, allow_nan=False)
    assert "EM_FX_Carry_to_Vol" in serialized


def test_cb_policy_fetch_ois_curve_falls_back_to_daily_prices_zero_warnings(monkeypatch, caplog):
    """fetch_ois_curve must fall back cleanly to canonical daily_prices USD OIS symbols with zero warnings."""
    def _broken_ois_dataset(*args, **kwargs):
        raise RuntimeError("Data access result is not usable")

    dates = pd.bdate_range("2026-11-01", periods=25)
    mock_wide = pd.DataFrame(
        {
            "USSO1Z Curncy": [4.15] * len(dates),
            "USSO2Z Curncy": [4.14] * len(dates),
            "USSO3Z Curncy": [4.13] * len(dates),
            "USSOF Curncy": [4.35] * len(dates),
            "USSO1 Curncy": [4.45] * len(dates),
            "USOSFR2 Curncy": [4.60] * len(dates),
            "USOSFR5 Curncy": [4.55] * len(dates),
            "USOSFR10 Curncy": [4.50] * len(dates),
        },
        index=dates,
    )

    captured_kwargs: dict = {}

    def _fake_market_history(*args, **kwargs):
        captured_kwargs.update(kwargs)
        return SimpleNamespace(data=mock_wide)

    monkeypatch.setattr(
        cb_policy_monitor,
        "dao",
        SimpleNamespace(
            datasets=SimpleNamespace(load=_broken_ois_dataset),
            market=SimpleNamespace(history=_fake_market_history),
        ),
    )

    with caplog.at_level(logging.WARNING, logger="src.risk.cb_policy_monitor"):
        df = cb_policy_monitor.fetch_ois_curve(days=60)

    assert not df.empty
    assert list(df.columns) == ["1M", "2M", "3M", "6M", "1Y", "2Y", "5Y", "10Y"]
    assert df.index.name == "trade_date"
    assert float(df["2Y"].iloc[-1]) == pytest.approx(4.60)
    assert float(df["10Y"].iloc[-1]) == pytest.approx(4.50)
    assert captured_kwargs.get("knowledge_cutoff") is not None
    assert len(caplog.records) == 0


def test_logging_setup_caps_noisy_third_party_loggers_and_defaults_info():
    """logging_setup must cap noisy third-party loggers at WARNING and default sinks to INFO."""
    import src.core.logging_setup as ls

    if "PIKACHU_STDERR_LOG_LEVEL" not in os.environ:
        assert ls.STDERR_LOG_LEVEL == "INFO"
    if "PIKACHU_LOG_LEVEL" not in os.environ:
        assert ls.FILE_LOG_LEVEL == "INFO"

    for noisy in ("matplotlib", "matplotlib.font_manager", "asyncio", "urllib3", "PIL", "httpcore", "httpx"):
        assert logging.getLogger(noisy).level == logging.WARNING, f"{noisy} was not capped at WARNING"

    assert isinstance(ls.get_recent_logs(5), str)


# ---------------------------------------------------------------------------
# Intraday unclosed-today calendar cap, empty-frame alert hygiene & FRED map
# ---------------------------------------------------------------------------


def _freeze_bootstrap_utc_now(monkeypatch, frozen: datetime) -> None:
    import src.data.access.bootstrap as bootstrap

    class _FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):  # noqa: D401 - test shim
            return frozen if tz is not None else frozen.replace(tzinfo=None)

    monkeypatch.setattr(bootstrap, "datetime", _FrozenDatetime)


def _cal_contract():
    return SimpleNamespace(frequency="business_daily")


def test_business_calendar_caps_unclosed_today_before_global_close(monkeypatch):
    from src.data.access.bootstrap import _business_calendar

    # Monday 2026-12-14 05:33 UTC: today's EOD bar is not closed yet
    _freeze_bootstrap_utc_now(monkeypatch, datetime(2026, 12, 14, 5, 33, tzinfo=timezone.utc))
    req = HistoryRequest(
        symbols=("SPX Index",), start=date(2026, 12, 7), end=date(2026, 12, 14), fields=("close_price",),
    )
    cal = _business_calendar(req, _cal_contract())
    dates = {d.date() for d in cal["SPX Index"]}
    assert date(2026, 12, 14) not in dates
    assert date(2026, 12, 11) in dates

    # Today-only window before close expects nothing at all
    today_only = HistoryRequest(
        symbols=("SPX Index", "EURUSD Curncy"), start=date(2026, 12, 14), end=date(2026, 12, 14), fields=("close_price",),
    )
    cal_today = _business_calendar(today_only, _cal_contract())
    assert all(len(v) == 0 for v in cal_today.values())


def test_business_calendar_includes_today_after_global_close(monkeypatch):
    from src.data.access.bootstrap import _business_calendar

    _freeze_bootstrap_utc_now(monkeypatch, datetime(2026, 12, 14, 22, 30, tzinfo=timezone.utc))
    req = HistoryRequest(
        symbols=("SPX Index",), start=date(2026, 12, 7), end=date(2026, 12, 14), fields=("close_price",),
    )
    cal = _business_calendar(req, _cal_contract())
    assert date(2026, 12, 14) in {d.date() for d in cal["SPX Index"]}


def test_business_calendar_historical_range_untouched(monkeypatch):
    from src.data.access.bootstrap import _business_calendar

    _freeze_bootstrap_utc_now(monkeypatch, datetime(2026, 12, 14, 5, 33, tzinfo=timezone.utc))
    req = HistoryRequest(
        symbols=("EURUSD Curncy",), start=date(2026, 12, 1), end=date(2026, 12, 11), fields=("close_price",),
    )
    cal = _business_calendar(req, _cal_contract())
    dates = {d.date() for d in cal["EURUSD Curncy"]}
    assert date(2026, 12, 11) in dates
    assert date(2026, 12, 1) in dates


def test_validate_frame_skips_empty_frame_alert_when_no_observations_expected():
    from src.data.access.query import QueryCoordinator, _calendar_expects_nothing

    assert _calendar_expects_nothing({"PCE CMOM Index": pd.DatetimeIndex(())}) is True
    assert _calendar_expects_nothing({"SPX Index": pd.DatetimeIndex(["2026-12-11"])}) is False

    recorded: list[str] = []
    empty_issue = SimpleNamespace(code="EMPTY_CANONICAL_FRAME")
    coordinator = QueryCoordinator.__new__(QueryCoordinator)
    coordinator._calendar = lambda req, contract: {s: pd.DatetimeIndex(()) for s in req.symbols}
    coordinator._quality = SimpleNamespace(validate=lambda *a, **k: SimpleNamespace(issues=(empty_issue,)))
    coordinator._alerts = SimpleNamespace(record=lambda issue: recorded.append(issue.code))

    req = HistoryRequest(
        symbols=("PCE CMOM Index",), start=date(2026, 12, 1), end=date(2026, 12, 11), fields=("close_price",),
    )
    report = coordinator._validate_frame(pd.DataFrame(), req, SimpleNamespace(), "cid")
    assert recorded == []
    assert report.issues == (empty_issue,)

    # Daily symbol with expected observations still records the alert
    coordinator._calendar = lambda req, contract: {s: pd.DatetimeIndex(["2026-12-11"]) for s in req.symbols}
    coordinator._validate_frame(pd.DataFrame(), req, SimpleNamespace(), "cid")
    assert recorded == ["EMPTY_CANONICAL_FRAME"]


def test_fred_ticker_map_covers_fed_funds_and_gdp():
    assert public_market.FRED_TICKER_MAP["FDTR INDEX"] == "DFEDTARU"
    assert public_market.FRED_TICKER_MAP["FDTRMID INDEX"] == "DFEDTARU"
    assert public_market.FRED_TICKER_MAP["FEDL01 INDEX"] == "DFF"
    assert public_market.FRED_TICKER_MAP["GDP CQOQ INDEX"] == "A191RL1Q225SBEA"
