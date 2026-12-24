"""Unit & integration tests for Global Equity Index Tracker (Asia + USA + Europe)."""

from __future__ import annotations

import json
import time

import pandas as pd
from plotly.utils import PlotlyJSONEncoder
import pytest

from src.dash_app.tabs import equity_tab
from src.data.access.providers.public_market import (
    _reset_host_cooldowns,
    _resolve_yahoo_ticker,
    register_yahoo_symbol_overrides,
)


@pytest.fixture(autouse=True)
def _clear_public_market_cooldowns():
    _reset_host_cooldowns()
    yield
from src.pricing.equity_index_tracker import (
    compute_global_index_overview,
    get_index_bloomberg_ticker,
    get_index_yahoo_symbol_map,
    list_available_indices,
    load_index_registry,
)


def test_list_available_indices_covers_all_three_regions():
    load_index_registry.cache_clear()
    list_available_indices.cache_clear()

    all_idx = list_available_indices()
    asia_idx = list_available_indices("Asia")
    usa_idx = list_available_indices("USA")
    eu_idx = list_available_indices("Europe")

    assert len(all_idx) == 19, f"Expected 19 indices, got {len(all_idx)}: {[x['index_code'] for x in all_idx]}"
    assert len(asia_idx) == 10, f"Expected 10 Asia indices, got {[x['index_code'] for x in asia_idx]}"
    assert len(usa_idx) == 4, f"Expected 4 USA indices, got {[x['index_code'] for x in usa_idx]}"
    assert len(eu_idx) == 5, f"Expected 5 Europe indices, got {[x['index_code'] for x in eu_idx]}"

    for m in all_idx:
        reg = load_index_registry(m["index_code"])
        assert reg.get("region") in {"Asia", "USA", "Europe"}
        assert reg.get("currency")
        assert str(reg.get("bloomberg_ticker", "")).endswith("Index")
        cs = reg.get("constituents", [])
        assert len(cs) >= 15, f"{m['index_code']} has too few constituents: {len(cs)}"
        assert all(float(c.get("weight_pct", 0.0)) > 0 for c in cs)
        assert not any("MidCap Component" in str(c.get("name", "")) for c in cs)


def test_resolve_yahoo_ticker_global_exchanges_and_overrides():
    cases = {
        "AAPL UW Equity": "AAPL",
        "MSFT UW Equity": "MSFT",
        "BRK/B UN Equity": "BRK-B",
        "SAP GY Equity": "SAP.DE",
        "MC FP Equity": "MC.PA",
        "RR/ LN Equity": "RR.L",
        "BT/A LN Equity": "BT-A.L",
        "ASML NA Equity": "ASML.AS",
        "NESN SE Equity": "NESN.SW",
        "SAN SQ Equity": "SAN.MC",
        "ISP IM Equity": "ISP.MI",
        "ABI BB Equity": "ABI.BR",
        "7203 JT Equity": "7203.T",
        "2330 TT Equity": "2330.TW",
        "CBA AT Equity": "CBA.AX",
        "D05 SP Equity": "D05.SI",
        "RELIANCE IS Equity": "RELIANCE.NS",
        "700 HK Equity": "0700.HK",
        "005930 KS Equity": "005930.KS",
        "600519 CH Equity": "600519.SS",
        "000858 CH Equity": "000858.SZ",
    }
    for bbg_sym, expected_yf in cases.items():
        assert _resolve_yahoo_ticker(bbg_sym) == expected_yf, f"{bbg_sym} -> {_resolve_yahoo_ticker(bbg_sym)} != {expected_yf}"

    # Verify explicit override registration wins over naive exchange suffix rule
    register_yahoo_symbol_overrides({
        "ADE IS Equity": "ADANIENT.NS",
        "CICT SP Equity": "C38U.SI",
    })
    assert _resolve_yahoo_ticker("ADE IS Equity") == "ADANIENT.NS"
    assert _resolve_yahoo_ticker("CICT SP Equity") == "C38U.SI"


def test_index_aliases_and_ticker_helpers():
    assert get_index_bloomberg_ticker("SPX") == "SPX Index"
    assert get_index_bloomberg_ticker("S&P 500") == "SPX Index"
    assert get_index_bloomberg_ticker("EURO STOXX 50") == "SX5E Index"
    assert get_index_bloomberg_ticker("Nikkei 225") == "NKY Index"
    assert get_index_bloomberg_ticker("Dow Jones") == "INDU Index"
    assert get_index_bloomberg_ticker("FTSE 100") == "UKX Index"
    assert get_index_bloomberg_ticker("DAX 40") == "DAX Index"
    assert get_index_bloomberg_ticker("KOSPI 200") == "KOSPI2 Index"

    ymap = get_index_yahoo_symbol_map("NKY")
    assert ymap.get("NKY Index") == "^N225"
    assert any(v.endswith(".T") for v in ymap.values())


def test_currency_prefixes_global():
    assert equity_tab._currency_prefix_for_ticker("SPX Index") == ""
    assert equity_tab._currency_prefix_for_ticker("SX5E Index") == ""
    assert equity_tab._currency_prefix_for_ticker("NKY Index") == ""
    assert equity_tab._currency_prefix_for_ticker("ASML NA Equity") == "€"
    assert equity_tab._currency_prefix_for_ticker("SAP GY Equity") == "€"
    assert equity_tab._currency_prefix_for_ticker("MC FP Equity") == "€"
    assert equity_tab._currency_prefix_for_ticker("AZN LN Equity") == "£"
    assert equity_tab._currency_prefix_for_ticker("NESN SE Equity") == "CHF "
    assert equity_tab._currency_prefix_for_ticker("2330 TT Equity") == "NT$"
    assert equity_tab._currency_prefix_for_ticker("CBA AT Equity") == "A$"
    assert equity_tab._currency_prefix_for_ticker("RELIANCE IS Equity") == "₹"
    assert equity_tab._currency_prefix_for_ticker("D05 SP Equity") == "S$"
    assert equity_tab._currency_prefix_for_ticker("7203 JT Equity") == "¥"
    assert equity_tab._currency_prefix_for_ticker("005930 KS Equity") == "₩"
    assert equity_tab._currency_prefix_for_ticker("700 HK Equity") == "HK$"


def test_global_pulse_strict_json_and_live_db():
    pulse_component = equity_tab.render_global_benchmarks_pulse("All", None)
    rendered = str(pulse_component)
    assert "eq-global-pulse-grid" in rendered
    assert "SPX" in rendered
    assert "SX5E" in rendered
    assert "NKY" in rendered
    assert "HSI" in rendered

    meta = list_available_indices()
    dates = pd.date_range("2025-01-01", periods=300, freq="B")
    fake_df = pd.DataFrame(
        {m["bloomberg_ticker"]: 100.0 + pd.Series(range(len(dates)), index=dates) * 0.1 for m in meta},
        index=dates,
    )
    rows = compute_global_index_overview(meta, fake_df)
    assert len(rows) == 19
    encoded = json.dumps(rows, allow_nan=False)
    assert "SPX Index" in encoded
    assert "SX5E Index" in encoded


@pytest.mark.parametrize("code", ["HSI", "SPX", "SX5E", "NKY"])
def test_tracker_end_to_end_multi_region_strict_json(code):
    t0 = time.perf_counter()
    kpi, wf, tm, br, rows = equity_tab.update_equity_index_tracker(
        code, "2026-11-24", "2026-12-23", None, None, None, "movers"
    )
    elapsed = time.perf_counter() - t0
    assert elapsed < 30.0, f"{code} attribution took {elapsed:.1f}s"
    assert len(rows) >= 15, f"{code} constituent rows empty/short: {len(rows)}"
    assert "DataStatus.UNAVAILABLE" not in str(kpi)

    # Strict JSON validation (zero NaN/Inf)
    json.dumps(rows, allow_nan=False)
    json.dumps(wf.to_dict(), cls=PlotlyJSONEncoder, allow_nan=False)
    json.dumps(tm.to_dict(), cls=PlotlyJSONEncoder, allow_nan=False)
    json.dumps(br.to_dict(), cls=PlotlyJSONEncoder, allow_nan=False)

    # What-if simulator
    wi = equity_tab.update_what_if_simulator(code, 2.0, -1.0, 0.0, 0.0, 0.0)
    assert "Simulated Point Impact" in str(wi)


def test_fetch_yahoo_chart_deduplicates_same_utc_date(monkeypatch):
    import datetime as dt
    from unittest.mock import MagicMock
    from src.data.access.providers import public_market

    public_market._reset_host_cooldowns()
    ts1 = int(dt.datetime(2026, 12, 22, 14, 30, tzinfo=dt.timezone.utc).timestamp())
    ts2 = int(dt.datetime(2026, 12, 22, 21, 0, tzinfo=dt.timezone.utc).timestamp())
    ts3 = int(dt.datetime(2026, 12, 23, 21, 0, tzinfo=dt.timezone.utc).timestamp())
    payload = {
        "chart": {
            "result": [
                {
                    "timestamp": [ts1, ts2, ts3],
                    "indicators": {
                        "quote": [
                            {
                                "open": [100.0, 100.5, 102.0],
                                "high": [101.0, 102.0, 103.0],
                                "low": [99.0, 100.0, 101.5],
                                "close": [100.5, 101.8, 102.9],
                                "volume": [1000, 2000, 2500],
                            }
                        ]
                    },
                }
            ]
        }
    }
    mock_resp = MagicMock(status_code=200, text="{}")
    mock_resp.json.return_value = payload
    monkeypatch.setattr(public_market.requests, "get", lambda *a, **kw: mock_resp)

    df = public_market._fetch_yahoo_chart("TEST_DEDUP", start="2026-12-20", end="2026-12-24")
    assert len(df) == 2
    assert list(df["date"]) == ["2026-12-22", "2026-12-23"]
    assert float(df.loc[df["date"] == "2026-12-22", "close"].iloc[0]) == pytest.approx(101.8)


def test_constituents_route_through_unified_dao_zero_bbg_and_pit_backtest():
    import datetime as dt
    from pathlib import Path
    from src.data import unified_dao
    from src.data.access.live_helpers import load_live_history

    # Record Bloomberg usage baseline BEFORE constituent DAO load
    bbg_before = unified_dao.query_rows(
        "SELECT COUNT(*) AS rows_cnt, COALESCE(SUM(request_count), 0) AS reqs FROM dao_bloomberg_usage"
    )[0]
    bbg_rows_before, bbg_reqs_before = int(bbg_before[0]), int(bbg_before[1])

    # Load a small 3-stock sample through UnifiedDAO with public_market-only priority
    sample_syms = ("AAPL UW Equity", "MSFT UW Equity", "NVDA UW Equity")
    start_d = dt.date(2026, 11, 24)
    end_d = dt.date(2026, 12, 23)
    res1 = load_live_history(
        unified_dao,
        symbols=sample_syms,
        start=start_d,
        end=end_d,
        fields=("close_price", "volume"),
        allow_ingest=True,
        provider_priority=("public_market",),
    )
    assert res1.data is not None and not res1.data.empty
    assert res1.source is not None and "bloomberg" not in str(res1.source).lower()

    # Confirm persisted in MariaDB daily_prices with source='public_market'
    ph = ", ".join(f"'{s}'" for s in sample_syms)
    db_rows = unified_dao.query_rows(
        f"SELECT symbol, source, COUNT(*) FROM daily_prices WHERE symbol IN ({ph}) AND trade_date >= '2026-11-24' GROUP BY symbol, source"
    )
    found_syms = {str(r[0]) for r in db_rows if int(r[2]) >= 10}
    assert set(sample_syms).issubset(found_syms), f"Expected all sample symbols persisted, got {db_rows}"

    # Confirm ZERO Bloomberg API usage increase
    bbg_after = unified_dao.query_rows(
        "SELECT COUNT(*) AS rows_cnt, COALESCE(SUM(request_count), 0) AS reqs FROM dao_bloomberg_usage"
    )[0]
    assert int(bbg_after[0]) == bbg_rows_before
    assert int(bbg_after[1]) == bbg_reqs_before

    # Second read with allow_ingest=False serves directly from canonical_db
    res2 = load_live_history(
        unified_dao,
        symbols=sample_syms,
        start=start_d,
        end=end_d,
        fields=("close_price", "volume"),
        allow_ingest=False,
    )
    assert res2.data is not None and not res2.data.empty
    assert "canonical" in str(res2.source).lower()

    # Offline ANALYSIS read returns canonical rows bounded by end date (zero network calls)
    res_hist = load_live_history(
        unified_dao,
        symbols=sample_syms,
        start=start_d,
        end=dt.date(2026, 12, 18),
        fields=("close_price",),
        allow_ingest=False,
    )
    assert res_hist.data is not None and not res_hist.data.empty
    assert "canonical" in str(res_hist.source).lower()
    assert pd.to_datetime(res_hist.data.index).max().date() <= dt.date(2026, 12, 18)

    # Unpinned historical as_of strictly enforces BACKTEST_SNAPSHOT_REQUIRED
    res_bt = load_live_history(
        unified_dao,
        symbols=sample_syms,
        start=start_d,
        end=dt.date(2026, 12, 18),
        fields=("close_price",),
        as_of=dt.date(2026, 12, 18),
    )
    assert any(w.code == "BACKTEST_SNAPSHOT_REQUIRED" for w in res_bt.warnings)

    # Confirm equity_tab._get_index_tracker_dataset populates dao_source without creating v3 disk side-cache
    with equity_tab._INDEX_DATASET_CACHE_LOCK:
        equity_tab._INDEX_DATASET_CACHE.clear()
    reg_spx = load_index_registry("SPX")
    p_df, v_df, base_lvl, r_idx = equity_tab._get_index_tracker_dataset(reg_spx, "2026-11-24", "2026-12-23")
    assert not p_df.empty
    assert p_df.attrs.get("dao_source")
    assert not list(Path(".dash_cache").glob("equity_index_v3_SPX_*.json"))
    # Clean up older v3 cache files aren't created by the new DAO path
    assert "dao_source" in p_df.attrs
