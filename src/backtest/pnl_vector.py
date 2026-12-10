"""Shared daily P&L-vector accounting for the active backtesting tabs.

This module deliberately contains no data-access or UI dependencies.  Callers
must provide market marks and, when requested, an explicit roll assumption or
dated roll series.  Missing requested roll is an error rather than zero P&L.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import numpy as np
import pandas as pd


class RollDataRequiredError(ValueError):
    """Raised when a requested roll treatment cannot be valued completely."""


@dataclass(frozen=True)
class RollSpec:
    """Roll input contract.

    ``annualized_bps`` values are annualized basis points. ``daily_bps``
    values are basis points per calendar day.  A scalar ``value_bps`` is a
    manual assumption; ``series`` is a dated market-data input.
    """

    mode: str = "none"
    value_bps: Optional[float] = None
    series: Optional[pd.Series] = None
    source: str = "none"
    strict: bool = True
    time_cut: Optional[str] = None

    @classmethod
    def none(cls) -> "RollSpec":
        return cls(mode="none", source="none", strict=False)

    def normalized_mode(self) -> str:
        mode = str(self.mode or "none").strip().lower()
        aliases = {
            "spot_only": "none",
            "manual_annualized_bps": "annualized_bps",
            "canonical_annualized_bps": "annualized_bps",
            "manual_daily_bps": "daily_bps",
        }
        mode = aliases.get(mode, mode)
        if mode not in {"none", "annualized_bps", "daily_bps"}:
            raise ValueError(f"Unsupported roll mode: {self.mode}")
        return mode


def _datetime_series(values: pd.Series, *, name: str) -> pd.Series:
    series = pd.Series(values, copy=True)
    series.index = pd.to_datetime(series.index)
    series = pd.to_numeric(series, errors="coerce").sort_index()
    if series.index.has_duplicates:
        series = series.groupby(level=0).last()
    series.name = name
    return series


def instructions_to_target_positions(instructions: pd.Series) -> pd.Series:
    """Convert BUY/SELL/CLOSE instructions into persistent signed positions.

    BUY (``1``) opens a long when flat and closes a short. SELL (``-1``)
    closes a long and opens a short when flat. CLOSE_LONG (``-2``) and
    CLOSE_SHORT (``2``) only close the matching side. Zero means no new
    instruction, not a flat target.
    """

    signal = _datetime_series(pd.Series(instructions), name="instruction").fillna(0.0)
    state = 0.0
    targets: list[float] = []
    for raw in signal.to_numpy(dtype=float):
        if raw == 1.0:
            state = 0.0 if state < 0.0 else 1.0
        elif raw == -1.0:
            state = 0.0 if state > 0.0 else -1.0
        elif raw == -2.0 and state > 0.0:
            state = 0.0
        elif raw == 2.0 and state < 0.0:
            state = 0.0
        targets.append(state)
    return pd.Series(targets, index=signal.index, name="target_position", dtype=float)


def interval_roll_bps(
    index: pd.DatetimeIndex,
    target_positions: pd.Series,
    roll_spec: Optional[RollSpec],
) -> pd.Series:
    """Return roll earned over each preceding calendar interval in basis points."""

    idx = pd.DatetimeIndex(pd.to_datetime(index))
    spec = roll_spec or RollSpec.none()
    mode = spec.normalized_mode()
    result = pd.Series(0.0, index=idx, name="interval_roll_bps")
    if mode == "none" or len(idx) < 2:
        return result

    positions = pd.Series(target_positions, copy=True)
    positions.index = pd.to_datetime(positions.index)
    positions = positions.reindex(idx).fillna(0.0)

    if spec.value_bps is not None:
        rates = pd.Series(float(spec.value_bps), index=idx, dtype=float)
    elif spec.series is not None:
        supplied = _datetime_series(spec.series, name="roll_bps")
        rates = supplied.reindex(idx)
    else:
        raise RollDataRequiredError(
            f"Roll mode '{mode}' requires a manual value or dated roll series."
        )

    active_previous = positions.iloc[:-1].abs() > 0.0
    missing_previous = rates.iloc[:-1].isna() & active_previous
    if spec.strict and missing_previous.any():
        missing_dates = rates.iloc[:-1].index[missing_previous]
        preview = ", ".join(ts.strftime("%Y-%m-%d") for ts in missing_dates[:5])
        raise RollDataRequiredError(
            f"Requested roll data is missing for active holding date(s): {preview}."
        )

    previous_rate = rates.shift(1).fillna(0.0)
    calendar_days = pd.Series(idx, index=idx).diff().dt.total_seconds().div(86400.0).fillna(0.0)
    if mode == "annualized_bps":
        result = previous_rate.mul(calendar_days).div(365.0)
    else:
        result = previous_rate.mul(calendar_days)
    result.name = "interval_roll_bps"
    return result.astype(float)


def build_return_pnl_vector(
    prices: pd.Series,
    target_positions: pd.Series,
    *,
    instrument: str,
    initial_capital: float,
    commission_rate: float = 0.0,
    slippage: float = 0.0,
    roll_spec: Optional[RollSpec] = None,
    base_returns: Optional[pd.Series] = None,
    custom_turnover: Optional[pd.Series] = None,
) -> pd.DataFrame:
    """Build a cash P&L vector from close returns and target positions."""

    marks = _datetime_series(prices, name="mark")
    if marks.empty or marks.isna().any():
        raise ValueError("A complete non-empty mark series is required for P&L calculation.")
    if float(initial_capital) <= 0.0:
        raise ValueError("initial_capital must be positive.")

    target = pd.Series(target_positions, copy=True)
    target.index = pd.to_datetime(target.index)
    target = pd.to_numeric(target, errors="coerce").reindex(marks.index).fillna(0.0)
    target.name = "position"
    held = target.shift(1).fillna(0.0)

    spec = roll_spec or RollSpec.none()
    roll_bps = interval_roll_bps(marks.index, target, spec)
    if base_returns is None:
        spot_return = marks.pct_change().fillna(0.0).mul(held)
    else:
        supplied_returns = pd.Series(base_returns, copy=True)
        supplied_returns.index = pd.to_datetime(supplied_returns.index)
        spot_return = pd.to_numeric(supplied_returns, errors="coerce").reindex(marks.index).fillna(0.0)
    roll_return = roll_bps.div(10_000.0).mul(held)
    if custom_turnover is not None:
        turnover = pd.Series(custom_turnover, copy=True)
        turnover.index = pd.to_datetime(turnover.index)
        turnover = pd.to_numeric(turnover, errors="coerce").reindex(marks.index).fillna(0.0).abs()
    else:
        turnover = target.diff().abs()
        if not turnover.empty:
            turnover.iloc[0] = abs(float(target.iloc[0]))
    transaction_cost_return = turnover.mul(-(abs(float(commission_rate)) + abs(float(slippage))))
    total_return = spot_return + roll_return + transaction_cost_return

    equity = float(initial_capital) * (1.0 + total_return).cumprod()
    previous_equity = equity.shift(1).fillna(float(initial_capital))
    spot_pnl = previous_equity.mul(spot_return)
    roll_pnl = previous_equity.mul(roll_return)
    transaction_cost = previous_equity.mul(transaction_cost_return)
    total_pnl = equity.diff().fillna(equity.iloc[0] - float(initial_capital))

    mode = spec.normalized_mode()
    status = "SPOT_ONLY" if mode == "none" else "COMPLETE"
    source = "none" if mode == "none" else str(spec.source or "manual")

    frame = pd.DataFrame(
        {
            "date": marks.index,
            "instrument": str(instrument),
            "position": target,
            "mark": marks,
            "daily_spot_pnl": spot_pnl,
            "daily_carry_pnl": 0.0,
            "daily_curve_pnl": 0.0,
            "daily_roll_pnl": roll_pnl,
            "daily_transaction_cost": transaction_cost,
            "daily_fx_conversion_pnl": 0.0,
            "daily_residual_pnl": 0.0,
            "daily_total_pnl": total_pnl,
            "cumulative_total_pnl": equity - float(initial_capital),
            "equity": equity,
            "strategy_return": total_return,
            "data_status": status,
            "roll_source": source,
        },
        index=marks.index,
    )
    frame.index.name = "date_index"
    return frame


def build_equity_pnl_vector(
    equity: pd.Series,
    *,
    instrument: str,
    initial_capital: float,
    positions: Optional[pd.Series] = None,
    marks: Optional[pd.Series] = None,
    roll_pnl: Optional[pd.Series] = None,
    transaction_cost: Optional[pd.Series] = None,
    roll_spec: Optional[RollSpec] = None,
) -> pd.DataFrame:
    """Normalize an event-equity/cost ledger into the canonical schema."""

    eq = _datetime_series(equity, name="equity")
    idx = eq.index

    def aligned(values, default=0.0):
        if values is None:
            return pd.Series(default, index=idx, dtype=float)
        result = _datetime_series(values, name="value").reindex(idx)
        return result.fillna(default)

    pos = aligned(positions)
    mark = aligned(marks, np.nan)
    roll = aligned(roll_pnl)
    costs = aligned(transaction_cost)
    total = eq.diff().fillna(eq.iloc[0] - float(initial_capital))
    spot = total - roll - costs
    spec = roll_spec or RollSpec.none()
    mode = spec.normalized_mode()

    frame = pd.DataFrame(
        {
            "date": idx,
            "instrument": str(instrument),
            "position": pos,
            "mark": mark,
            "daily_spot_pnl": spot,
            "daily_carry_pnl": 0.0,
            "daily_curve_pnl": 0.0,
            "daily_roll_pnl": roll,
            "daily_transaction_cost": costs,
            "daily_fx_conversion_pnl": 0.0,
            "daily_residual_pnl": 0.0,
            "daily_total_pnl": total,
            "cumulative_total_pnl": eq - float(initial_capital),
            "equity": eq,
            "strategy_return": eq.pct_change().fillna(eq.iloc[0] / float(initial_capital) - 1.0),
            "data_status": "SPOT_ONLY" if mode == "none" else "COMPLETE",
            "roll_source": "none" if mode == "none" else str(spec.source or "manual"),
        },
        index=idx,
    )
    frame.index.name = "date_index"
    return frame


def build_round_trip_trades(
    pnl_vector: pd.DataFrame,
    *,
    instrument: str,
) -> pd.DataFrame:
    """Build truthful round trips from position changes; never invent trades."""

    columns = [
        "Trade #", "Symbol", "Side", "Entry Date", "Exit Date",
        "Position Sizing ($)", "Trade PnL ($)", "Return (%)",
        "Duration", "Cumulative PnL ($)", "Status",
    ]
    if pnl_vector is None or pnl_vector.empty:
        return pd.DataFrame(columns=columns)

    frame = pnl_vector.sort_index()
    position = pd.to_numeric(frame["position"], errors="coerce").fillna(0.0)
    prev_position = position.shift(1).fillna(0.0)
    daily_pnl = pd.to_numeric(frame["daily_total_pnl"], errors="coerce").fillna(0.0)
    equity_col = pd.to_numeric(frame["equity"], errors="coerce").fillna(0.0)

    rows = []
    open_trade = None
    cumulative = 0.0

    def _close_trade(trade: dict, exit_ts: pd.Timestamp, end_pos_inclusive: int, status: str) -> None:
        nonlocal cumulative
        start_pos = int(trade["pnl_start"])
        if start_pos <= end_pos_inclusive:
            trade_pnl = float(daily_pnl.iloc[start_pos : end_pos_inclusive + 1].sum())
        else:
            trade_pnl = 0.0
        cumulative += trade_pnl
        entry_equity = float(trade["entry_equity"])
        rows.append({
            "Trade #": len(rows) + 1,
            "Symbol": instrument,
            "Side": trade["side"],
            "Entry Date": pd.Timestamp(trade["entry"]).date().isoformat(),
            "Exit Date": pd.Timestamp(exit_ts).date().isoformat(),
            "Position Sizing ($)": entry_equity * float(trade["position"]),
            "Trade PnL ($)": trade_pnl,
            "Return (%)": trade_pnl / entry_equity if entry_equity else 0.0,
            "Duration": f"{max(0, (pd.Timestamp(exit_ts) - pd.Timestamp(trade['entry'])).days)}d",
            "Cumulative PnL ($)": cumulative,
            "Status": status,
        })

    for pos_idx, (timestamp, current_val) in enumerate(position.items()):
        current = float(current_val)
        previous = float(prev_position.iloc[pos_idx])
        if previous == 0.0 and current != 0.0:
            open_trade = {
                "entry": timestamp,
                "pnl_start": pos_idx,
                "side": "LONG" if current > 0 else "SHORT",
                "entry_equity": float(equity_col.iloc[pos_idx]),
                "position": abs(current),
            }
        elif previous != 0.0 and current == 0.0 and open_trade is not None:
            _close_trade(open_trade, timestamp, pos_idx, "Closed")
            open_trade = None
        elif previous * current < 0.0:
            # Direct sign flip (+1 -> -1 or -1 -> +1): close prior leg at timestamp
            # and immediately open opposite-side leg without double-counting bar pos_idx PnL.
            if open_trade is not None:
                _close_trade(open_trade, timestamp, pos_idx, "Closed")
            open_trade = {
                "entry": timestamp,
                "pnl_start": pos_idx + 1,
                "side": "LONG" if current > 0 else "SHORT",
                "entry_equity": float(equity_col.iloc[pos_idx]),
                "position": abs(current),
            }

    if open_trade is not None:
        last_pos = len(frame) - 1
        _close_trade(open_trade, frame.index[last_pos], last_pos, "Open / Marked")
    return pd.DataFrame(rows, columns=columns)


__all__ = [
    "RollDataRequiredError",
    "RollSpec",
    "build_equity_pnl_vector",
    "build_return_pnl_vector",
    "build_round_trip_trades",
    "instructions_to_target_positions",
    "interval_roll_bps",
]
