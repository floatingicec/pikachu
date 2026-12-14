"""Deprecated legacy intraday breakout prototype (quarantined; use src.backtest.engine)."""

from __future__ import annotations

import logging
import warnings

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

PIPS = 40
PIP_SIZE_EURUSD = 1
BREAKOUT_THRESHOLD = PIPS * PIP_SIZE_EURUSD


def compute_causal_intraday_first_signal(df: pd.DataFrame) -> pd.Series:
    """Causally latch each day's first non-zero breakout ``Signal`` forward only.

    Bars prior to the first breakout on a calendar date remain ``0``, preventing
    full-day backward leakage onto earlier morning bars of the same session.
    """
    if df is None or df.empty or "Signal" not in df.columns:
        return pd.Series(dtype=int, index=getattr(df, "index", None))

    if df.index.is_monotonic_increasing:
        order = None
        ordered = df
    else:
        idx_keys = df.index.asi8 if isinstance(df.index, pd.DatetimeIndex) else df.index.to_numpy()
        order = np.argsort(idx_keys, kind="mergesort")
        ordered = df.iloc[order]
    dates = ordered["Date"] if "Date" in ordered.columns else pd.Index(pd.DatetimeIndex(ordered.index).date)
    sig_vals = pd.to_numeric(ordered["Signal"], errors="coerce").fillna(0).astype(int).to_numpy()

    out = np.zeros(len(sig_vals), dtype=int)
    current_date = None
    locked = 0
    for pos, (bar_date, val) in enumerate(zip(dates, sig_vals)):
        if bar_date != current_date:
            current_date = bar_date
            locked = 0
        if locked == 0 and val != 0:
            locked = int(val)
        out[pos] = locked

    if order is None:
        return pd.Series(out, index=df.index, name="Position", dtype=int)
    restored = np.empty_like(out)
    restored[order] = out
    return pd.Series(restored, index=df.index, name="Position", dtype=int)


def _compute_causal_prev_close(df: pd.DataFrame) -> pd.Series:
    """Map each intraday bar to strictly prior calendar day's closing price."""
    daily_close = df["Close"].resample("D").last().dropna()
    prev_day_close_daily = daily_close.shift(1).dropna()
    if prev_day_close_daily.empty:
        return pd.Series(np.nan, index=df.index, dtype=float)
    return prev_day_close_daily.reindex(df.index, method="ffill")


def _compute_breakout_metrics(work: pd.DataFrame) -> dict[str, str | int]:
    """Compute summary performance metrics from a backtested intraday DataFrame."""
    total_returns = float(work["Cumulative_Returns"].iloc[-1] - 1.0)
    num_days = (work.index.max() - work.index.min()).days
    annualization_factor = 252 * 60 * 8
    if num_days > 0 and len(work) > 0:
        annualized_returns = (1.0 + total_returns) ** (annualization_factor / len(work)) - 1.0
    else:
        annualized_returns = np.nan
    return {
        "Total Return": f"{total_returns * 100:.2f}%",
        "Annualized Return": f"{annualized_returns * 100:.2f}%" if not np.isnan(annualized_returns) else "N/A",
        "Number of Trades": int((work["Position"].diff().abs() != 0).sum() // 2),
        "Final Position Value": f"{work['Cumulative_Returns'].iloc[-1]:.4f}",
        "PDC Breakout Level": f"{BREAKOUT_THRESHOLD:.4f}",
    }


def run_backtest(df: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, str | int]]:
    """Run causal 40-pip intraday breakout strategy from previous day close."""
    work = df.copy().sort_index()
    work["Prev_Close"] = _compute_causal_prev_close(work)
    work.dropna(subset=["Prev_Close"], inplace=True)
    if work.empty:
        return work, {}

    work["Long_Entry_Level"] = work["Prev_Close"] + BREAKOUT_THRESHOLD
    work["Short_Entry_Level"] = work["Prev_Close"] - BREAKOUT_THRESHOLD
    work["Signal"] = 0
    work.loc[work["Close"] > work["Long_Entry_Level"], "Signal"] = 1
    work.loc[work["Close"] < work["Short_Entry_Level"], "Signal"] = -1

    work["Date"] = pd.DatetimeIndex(work.index).date
    work["Position"] = compute_causal_intraday_first_signal(work)

    work["Market_Returns"] = work["Close"].pct_change().fillna(0.0)
    same_day = pd.Series(work["Date"], index=work.index).eq(
        pd.Series(work["Date"], index=work.index).shift(1)
    )
    lagged_pos = work["Position"].shift(1).where(same_day, 0).fillna(0)
    work["Strategy_Returns"] = lagged_pos * work["Market_Returns"]
    work["Cumulative_Returns"] = (1.0 + work["Strategy_Returns"]).cumprod()
    return work, _compute_breakout_metrics(work)


def load_data() -> pd.DataFrame:
    """Generate synthetic demonstration minute bars for manual CLI testing."""
    start_date = pd.to_datetime("2024-01-01 00:00:00")
    end_date = pd.to_datetime("2024-01-05 23:59:00")
    date_range = pd.date_range(start=start_date, end=end_date, freq="min")
    rng = np.random.default_rng(42)
    minute_changes = (
        rng.normal(0, 0.00005, len(date_range)).cumsum()
        + np.sin(np.linspace(0, 50, len(date_range))) * 0.001
    )
    df = pd.DataFrame(1.0800 + minute_changes, index=date_range, columns=["Close"])
    df.loc[pd.to_datetime("2024-01-03 08:00:00") : pd.to_datetime("2024-01-03 10:00:00"), "Close"] += 0.0050
    logger.info("Loaded synthetic data from %s to %s", df.index.min(), df.index.max())
    return df


def main() -> None:
    """Deprecated CLI entry point for legacy ``gptbt`` prototype."""
    warnings.warn(
        "src.backtest.gptbt is deprecated and quarantined; "
        "use src.backtest.engine / BacktestData",
        DeprecationWarning,
        stacklevel=2,
    )
    from src.pricing.c_vari import c_vari

    hsim = c_vari("HI1 Index", period="m")
    hsim.ref(update=True)
    if hsim.df_raw is None or hsim.df_raw.empty or "close_price" not in hsim.df_raw.columns:
        logger.warning("No HI1 Index intraday data returned; skipping legacy gptbt run.")
        return
    raw_df = hsim.df_raw.loc[:, ["close_price"]].rename(columns={"close_price": "Close"})
    _, performance = run_backtest(raw_df)
    for key, value in performance.items():
        logger.info("%s: %s", key, value)


if __name__ == "__main__":
    main()
