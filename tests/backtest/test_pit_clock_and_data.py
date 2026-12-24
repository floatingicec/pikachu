from datetime import date, datetime, timezone
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from src.backtest.data import BacktestData, DataIterator
from src.backtest.pit_clock import (
    CLOCK_ASIA_CLOSE,
    CLOCK_LONDON_CLOSE,
    CLOCK_NY_CLOSE,
    CLOCK_PRESETS,
    DecisionClock,
    MarketCloseSpec,
    align_cross_tz_panel,
    assert_pit_invariance,
    infer_market_close,
    needs_cross_tz_lag,
)
from src.data.access.context import DataAccessContext, snapshot_context
from src.data.access.types import AccessPolicy


def test_cross_tz_clock_shifts_ny_close_for_asia_decision_clock():
    assert needs_cross_tz_lag("SPY US Equity", CLOCK_ASIA_CLOSE) is True
    assert needs_cross_tz_lag("HI1 Index", CLOCK_ASIA_CLOSE) is False
    assert needs_cross_tz_lag("SPY US Equity", CLOCK_NY_CLOSE) is False
    assert needs_cross_tz_lag("HI1 Index", CLOCK_NY_CLOSE) is False

    idx = pd.bdate_range("2025-01-06", periods=10)
    raw = pd.DataFrame(
        {"HI1 Index": np.arange(10.0), "SPY US Equity": np.arange(100.0, 110.0)},
        index=idx,
    )
    aligned, lags = align_cross_tz_panel(raw, CLOCK_ASIA_CLOSE, max_stale_days=2)
    assert lags == {"HI1 Index": 0, "SPY US Equity": 1}
    assert pd.isna(aligned.iloc[0]["SPY US Equity"])
    assert aligned.iloc[5]["SPY US Equity"] == raw.iloc[4]["SPY US Equity"]
    assert aligned.iloc[5]["HI1 Index"] == raw.iloc[5]["HI1 Index"]


def test_align_cross_tz_panel_bounds_ffill_and_never_bfills():
    idx = pd.bdate_range("2025-01-06", periods=10)
    vals = [np.nan, 10.0, np.nan, np.nan, np.nan, np.nan, 20.0, 21.0, 22.0, 23.0]
    raw = pd.DataFrame({"HI1 Index": vals}, index=idx)
    aligned, _ = align_cross_tz_panel(raw, CLOCK_ASIA_CLOSE, max_stale_days=2)
    assert pd.isna(aligned.iloc[0]["HI1 Index"])  # No bfill!
    assert aligned.iloc[3]["HI1 Index"] == 10.0   # Within limit=2
    assert pd.isna(aligned.iloc[4]["HI1 Index"])  # Exceeds limit=2 -> stays NaN


def test_assert_pit_invariance_passes_causal_and_catches_lookahead():
    idx = pd.bdate_range("2025-01-06", periods=30)
    df = pd.DataFrame({"close": np.linspace(100.0, 130.0, 30)}, index=idx)
    assert_pit_invariance(lambda d: d["close"].rolling(5).mean(), df, probe_idx=15)
    try:
        assert_pit_invariance(lambda d: d["close"].shift(-1), df, probe_idx=15)
        assert False, "Should have detected look-ahead"
    except AssertionError:
        pass


def test_decision_clock_dst_awareness_and_validation():
    assert set(CLOCK_PRESETS) == {"ASIA_CLOSE", "LONDON_CLOSE", "NY_CLOSE"}
    assert CLOCK_ASIA_CLOSE.cutoff_utc(date(2025, 1, 15)) == datetime(
        2025, 1, 15, 8, 0, tzinfo=timezone.utc
    )
    # Winter EST (UTC-5) vs Summer EDT (UTC-4)
    assert CLOCK_NY_CLOSE.cutoff_utc(date(2025, 1, 15)) == datetime(
        2025, 1, 15, 22, 0, tzinfo=timezone.utc
    )
    assert CLOCK_NY_CLOSE.cutoff_utc(date(2025, 7, 15)) == datetime(
        2025, 7, 15, 21, 0, tzinfo=timezone.utc
    )
    # Winter GMT (UTC+0) vs Summer BST (UTC+1)
    assert CLOCK_LONDON_CLOSE.cutoff_utc(date(2025, 1, 15)) == datetime(
        2025, 1, 15, 16, 0, tzinfo=timezone.utc
    )
    assert CLOCK_LONDON_CLOSE.cutoff_utc(date(2025, 7, 15)) == datetime(
        2025, 7, 15, 15, 0, tzinfo=timezone.utc
    )

    with pytest.raises(ValueError):
        DecisionClock("BAD_HOUR", 24, 0, "UTC")
    with pytest.raises(ValueError):
        DecisionClock("BAD_MIN", 12, 60, "UTC")
    with pytest.raises(ValueError):
        DecisionClock("BAD_TZ", 12, 0, "Invalid/Timezone")


def test_infer_market_close_mapping():
    assert infer_market_close("NKY Index") == MarketCloseSpec("Asia/Tokyo", 15, 0)
    assert infer_market_close("TPX Index") == MarketCloseSpec("Asia/Tokyo", 15, 0)
    assert infer_market_close("KOSPI Index") == MarketCloseSpec("Asia/Seoul", 15, 30)
    assert infer_market_close("KRW Curncy") == MarketCloseSpec("Asia/Seoul", 15, 30)
    assert infer_market_close("HI1 Index") == MarketCloseSpec("Asia/Hong_Kong", 16, 0)
    assert infer_market_close("CNH Curncy") == MarketCloseSpec("Asia/Hong_Kong", 16, 0)
    assert infer_market_close("STI Index") == MarketCloseSpec("Asia/Singapore", 17, 0)
    assert infer_market_close("THB Curncy") == MarketCloseSpec("Asia/Singapore", 17, 0)
    assert infer_market_close("EURUSD Curncy") == MarketCloseSpec("Europe/London", 16, 0)
    assert infer_market_close("FTSE Index") == MarketCloseSpec("Europe/London", 16, 0)
    assert infer_market_close("USOSFR10 Curncy") == MarketCloseSpec("America/New_York", 17, 0)
    assert infer_market_close("VIX Index") == MarketCloseSpec("America/New_York", 17, 0)
    assert needs_cross_tz_lag("EURUSD Curncy", CLOCK_ASIA_CLOSE) is True
    assert needs_cross_tz_lag("NKY Index", CLOCK_ASIA_CLOSE) is False


def test_data_iterator_bounded_ffill_and_decision_clock_lag():
    idx = pd.bdate_range("2025-01-06", periods=8)
    hi_df = pd.DataFrame(
        {"close_price": [np.nan, 100.0, np.nan, np.nan, np.nan, np.nan, 105.0, 106.0]},
        index=idx,
    )
    spy_df = pd.DataFrame(
        {"close_price": [500.0, 501.0, 502.0, 503.0, 504.0, 505.0, 506.0, 507.0]},
        index=idx,
    )
    bt = BacktestData()
    bt.load_from_dataframe(hi_df, symbol="HI1 Index")
    bt.load_from_dataframe(spy_df, symbol="SPY US Equity")

    iterator = DataIterator(bt, max_stale_days=2, decision_clock=CLOCK_ASIA_CLOSE)
    assert iterator.lag_report == {"HI1 Index": 0, "SPY US Equity": 1}

    bars = list(iterator)
    # Row 0: HI1 is NaN (no bfill), SPY is lagged so row 0 is NaN -> neither present
    assert bars[0][1] == {}
    # Row 1: HI1=100, SPY sees row 0 close (500.0)
    assert bars[1][1]["HI1 Index"]["close_price"] == 100.0
    assert bars[1][1]["SPY US Equity"]["close_price"] == 500.0
    # Row 3: HI1 still within ffill limit=2 -> 100.0
    assert bars[3][1]["HI1 Index"]["close_price"] == 100.0
    # Row 4: HI1 exceeds ffill limit=2 -> omitted (NaN), SPY sees row 3 (503.0)
    assert "HI1 Index" not in bars[4][1]
    assert bars[4][1]["SPY US Equity"]["close_price"] == 503.0


def test_backtest_data_dao_passes_pit_params_retains_ohlcv_and_snapshot_ids():
    calls = []
    idx = pd.to_datetime(["2026-07-27", "2026-07-28"])
    cols = pd.MultiIndex.from_product(
        [("SPY US Equity",), ("open_price", "high_price", "low_price", "close_price", "volume")],
        names=["symbol", "field"],
    )
    frame = pd.DataFrame(
        [[550.0, 555.0, 549.0, 554.0, 1000.0], [554.0, 558.0, 553.0, 557.0, 1200.0]],
        index=idx,
        columns=cols,
    )

    class _SnapResult:
        def __init__(self, data, snapshot_id):
            self._data = data
            self.snapshot_id = snapshot_id

        def require_usable(self):
            return self._data

    fake = SimpleNamespace(
        market=SimpleNamespace(
            history=lambda **kwargs: calls.append(kwargs) or _SnapResult(frame, "snap_ohlcv_001")
        )
    )

    cutoff = datetime(2026, 7, 28, 21, 0, tzinfo=timezone.utc)
    bt = BacktestData(data_access=fake).load_from_sql(
        ["SPY US Equity"],
        "2026-07-27",
        "2026-07-28",
        knowledge_cutoff=cutoff,
        snapshot_id="snap_req_001",
        include_ohlcv=True,
        decision_clock=CLOCK_NY_CLOSE,
    )

    assert len(calls) == 1
    assert calls[0]["policy"] is AccessPolicy.BACKTEST
    assert calls[0]["knowledge_cutoff"] == cutoff
    assert calls[0]["snapshot_id"] == "snap_req_001"
    assert set(calls[0]["fields"]) == {
        "open_price",
        "high_price",
        "low_price",
        "close_price",
        "volume",
    }
    sym_df = bt.get_symbol_data("SPY US Equity")
    assert {"open_price", "high_price", "low_price", "close_price", "volume"}.issubset(
        set(sym_df.columns)
    )
    assert bt.data_snapshot_ids == ["snap_ohlcv_001"]
    assert bt.decision_clock == CLOCK_NY_CLOSE

    # Default knowledge_cutoff derivation from end_date when omitted, and context propagation
    calls.clear()
    ctx = DataAccessContext(policy=AccessPolicy.BACKTEST)
    with snapshot_context(ctx):
        bt_default = BacktestData(data_access=fake).load_from_sql(
            ["SPY US Equity"],
            "2026-07-27",
            "2026-07-28",
        )
    assert calls[0]["knowledge_cutoff"] == datetime(2026, 7, 28, 23, 59, 59, tzinfo=timezone.utc)
    assert bt_default.data_snapshot_ids == ["snap_ohlcv_001"]
    assert ctx.snapshot_ids["market.daily_prices"] == "snap_ohlcv_001"


def test_infer_market_close_exchange_code_precedence_and_underscored_tokens():
    assert infer_market_close("SPY5 LN Equity") == MarketCloseSpec("Europe/London", 16, 0)
    assert infer_market_close("EURN US Equity") == MarketCloseSpec("America/New_York", 17, 0)
    assert infer_market_close("CNHI US Equity") == MarketCloseSpec("America/New_York", 17, 0)
    assert infer_market_close("7203 JT Equity") == MarketCloseSpec("Asia/Tokyo", 15, 0)
    assert infer_market_close("HK_HSI") == MarketCloseSpec("Asia/Hong_Kong", 16, 0)


def test_backtest_data_merged_respects_bounded_ffill_and_decision_clock():
    idx = pd.bdate_range("2025-01-06", periods=8)
    hi_df = pd.DataFrame(
        {"close_price": [np.nan, 100.0, np.nan, np.nan, np.nan, np.nan, 105.0, 106.0]},
        index=idx,
    )
    spy_df = pd.DataFrame(
        {"close_price": [500.0, 501.0, 502.0, 503.0, 504.0, 505.0, 506.0, 507.0]},
        index=idx,
    )
    bt = BacktestData(decision_clock=CLOCK_ASIA_CLOSE, max_stale_days=2)
    bt.load_from_dataframe(hi_df, symbol="HI1 Index")
    bt.load_from_dataframe(spy_df, symbol="SPY US Equity")

    merged = bt.merged
    assert pd.isna(merged.iloc[0]["HI1 Index_close_price"])  # Never bfills
    assert merged.iloc[3]["HI1 Index_close_price"] == 100.0   # Within max_stale_days=2
    assert pd.isna(merged.iloc[4]["HI1 Index_close_price"])  # Exceeds max_stale_days=2
    assert pd.isna(merged.iloc[0]["SPY US Equity_close_price"])  # Cross-TZ lag
    assert merged.iloc[1]["SPY US Equity_close_price"] == 500.0


def test_data_iterator_ohlcv_shifting_and_zero_stale_days():
    idx = pd.bdate_range("2025-01-06", periods=4)
    spy_ohlcv = pd.DataFrame(
        {
            "open_price": [10.0, 20.0, np.nan, 40.0],
            "high_price": [11.0, 21.0, np.nan, 41.0],
            "low_price": [9.0, 19.0, np.nan, 39.0],
            "close_price": [10.5, 20.5, np.nan, 40.5],
            "volume": [100.0, 200.0, np.nan, 400.0],
        },
        index=idx,
    )
    hi_df = pd.DataFrame({"close_price": [1000.0, np.nan, 1002.0, 1003.0]}, index=idx)
    bt = BacktestData()
    bt.load_from_dataframe(spy_ohlcv, symbol="SPY US Equity")
    bt.load_from_dataframe(hi_df, symbol="HI1 Index")

    iterator = DataIterator(bt, max_stale_days=0, decision_clock=CLOCK_ASIA_CLOSE)
    bars = list(iterator)
    assert iterator.lag_report == {"SPY US Equity": 1, "HI1 Index": 0}
    # Row 0: SPY lagged -> absent; HI1 present
    assert "SPY US Equity" not in bars[0][1]
    assert bars[0][1]["HI1 Index"]["close_price"] == 1000.0
    # Row 1: HI1 NaN stays NaN (max_stale_days=0 -> no ffill); SPY sees row 0 full OHLCV
    assert "HI1 Index" not in bars[1][1]
    assert bars[1][1]["SPY US Equity"]["open_price"] == 10.0
    assert bars[1][1]["SPY US Equity"]["high_price"] == 11.0
    assert bars[1][1]["SPY US Equity"]["low_price"] == 9.0
    assert bars[1][1]["SPY US Equity"]["close_price"] == 10.5
    assert bars[1][1]["SPY US Equity"]["volume"] == 100.0
    # Row 3: SPY sees row 2 (NaN, not forward-filled when max_stale_days=0)
    assert "SPY US Equity" not in bars[3][1]


def test_load_from_sql_handles_tz_aware_simulation_date():
    frame = pd.DataFrame(
        {"SPY US Equity": [500.0, 501.0]},
        index=pd.to_datetime(["2026-07-27", "2026-07-28"]),
    )
    fake = SimpleNamespace(
        market=SimpleNamespace(
            history=lambda **kwargs: SimpleNamespace(require_usable=lambda: frame)
        )
    )
    bt = BacktestData(data_access=fake).load_from_sql(
        ["SPY US Equity"],
        "2026-07-27",
        "2026-07-28",
        simulation_date=datetime(2026, 7, 28, 17, 0, tzinfo=timezone.utc),
    )
    assert bt.get_symbol_data("SPY US Equity").iloc[-1]["close_price"] == 501.0

    with pytest.raises(ValueError, match="Look-ahead detected"):
        BacktestData(data_access=fake).load_from_sql(
            ["SPY US Equity"],
            "2026-07-27",
            "2026-07-29",
            simulation_date=datetime(2026, 7, 28, 17, 0, tzinfo=timezone.utc),
        )
