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


def instructions_to_target_positions(
    instructions: pd.Series,
    *,
    allow_direct_flip: bool = False,
) -> pd.Series:
    """Convert BUY/SELL/CLOSE instructions into persistent signed positions.

    BUY (``1``) opens a long when flat and closes a short (or flips directly
    to ``+1`` when ``allow_direct_flip=True``). SELL (``-1``) closes a long
    and opens a short when flat (or flips directly to ``-1``). CLOSE_LONG
    (``-2``) and CLOSE_SHORT (``2``) only close the matching side. Zero means
    no new instruction, not a flat target.
    """

    signal = _datetime_series(pd.Series(instructions), name="instruction").fillna(0.0)
    state = 0.0
    targets: list[float] = []
    for raw in signal.to_numpy(dtype=float):
        if raw == 1.0:
            state = 1.0 if allow_direct_flip else (0.0 if state < 0.0 else 1.0)
        elif raw == -1.0:
            state = -1.0 if allow_direct_flip else (0.0 if state > 0.0 else -1.0)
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


def _compute_return_components(
    marks: pd.Series,
    target: pd.Series,
    held: pd.Series,
    roll_spec: RollSpec,
    commission_rate: float,
    slippage: float,
    base_returns: Optional[pd.Series],
    pre_shifted: bool,
    custom_turnover: Optional[pd.Series] = None,
) -> tuple[pd.Series, pd.Series, pd.Series]:
    """Compute aligned spot, roll, and execution-bar transaction cost returns."""
    roll_bps = interval_roll_bps(marks.index, target, roll_spec)
    if base_returns is None:
        spot_return = marks.pct_change().fillna(0.0).mul(held)
    else:
        supplied_returns = pd.Series(base_returns, copy=True)
        supplied_returns.index = pd.to_datetime(supplied_returns.index)
        aligned_base = pd.to_numeric(supplied_returns, errors="coerce").reindex(marks.index).fillna(0.0)
        spot_return = aligned_base if pre_shifted else aligned_base.mul(held)
    roll_return = roll_bps.div(10_000.0).mul(held)
    if custom_turnover is not None:
        ct = pd.Series(custom_turnover, copy=True)
        ct.index = pd.to_datetime(ct.index)
        turnover = pd.to_numeric(ct, errors="coerce").reindex(marks.index).fillna(0.0).abs()
    else:
        turnover = held.diff().abs()
        if not turnover.empty:
            turnover.iloc[0] = abs(float(held.iloc[0]))
    tc_return = turnover.mul(-(abs(float(commission_rate)) + abs(float(slippage))))
    return spot_return, roll_return, tc_return


def _assemble_return_frame(
    marks: pd.Series,
    target: pd.Series,
    spot_return: pd.Series,
    roll_return: pd.Series,
    tc_return: pd.Series,
    spec: RollSpec,
    instrument: str,
    initial_capital: float,
) -> pd.DataFrame:
    """Assemble the canonical P&L vector DataFrame from daily return streams."""
    total_return = spot_return + roll_return + tc_return
    equity = float(initial_capital) * (1.0 + total_return).cumprod()
    previous_equity = equity.shift(1).fillna(float(initial_capital))
    mode = spec.normalized_mode()
    frame = pd.DataFrame(
        {
            "date": marks.index,
            "instrument": str(instrument),
            "position": target,
            "mark": marks,
            "daily_spot_pnl": previous_equity.mul(spot_return),
            "daily_carry_pnl": 0.0,
            "daily_curve_pnl": 0.0,
            "daily_roll_pnl": previous_equity.mul(roll_return),
            "daily_transaction_cost": previous_equity.mul(tc_return),
            "daily_fx_conversion_pnl": 0.0,
            "daily_residual_pnl": 0.0,
            "daily_total_pnl": equity.diff().fillna(equity.iloc[0] - float(initial_capital)),
            "cumulative_total_pnl": equity - float(initial_capital),
            "equity": equity,
            "strategy_return": total_return,
            "data_status": "SPOT_ONLY" if mode == "none" else "COMPLETE",
            "roll_source": "none" if mode == "none" else str(spec.source or "manual"),
        },
        index=marks.index,
    )
    frame.index.name = "date_index"
    return frame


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
    pre_shifted: bool = False,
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
    spot_return, roll_return, tc_return = _compute_return_components(
        marks, target, held, spec, commission_rate, slippage, base_returns, pre_shifted, custom_turnover
    )
    return _assemble_return_frame(
        marks, target, spot_return, roll_return, tc_return, spec, instrument, initial_capital
    )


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


def _build_trade_record(
    frame: pd.DataFrame,
    open_trade: dict,
    exit_ts: pd.Timestamp,
    *,
    trade_num: int,
    instrument: str,
    cumulative: float,
    status: str,
) -> tuple[dict, float]:
    """Build a single round-trip trade row from an open trade and exit timestamp."""
    segment = frame.loc[open_trade["entry"]:exit_ts, "daily_total_pnl"]
    if open_trade.get("skip_entry_bar", False):
        segment = segment.iloc[1:]
    trade_pnl = float(segment.sum())
    new_cumulative = cumulative + trade_pnl
    entry_equity = open_trade["entry_equity"]
    return_dec = trade_pnl / entry_equity if entry_equity else 0.0
    duration_days = max(0, (pd.Timestamp(exit_ts) - pd.Timestamp(open_trade["entry"])).days)
    row = {
        "Trade #": trade_num,
        "Symbol": instrument,
        "Side": open_trade["side"],
        "Entry Date": pd.Timestamp(open_trade["entry"]).date().isoformat(),
        "Exit Date": pd.Timestamp(exit_ts).date().isoformat(),
        "Position Sizing ($)": entry_equity * open_trade["position"],
        "Trade PnL ($)": trade_pnl,
        "Return (%)": return_dec * 100.0,
        "return_dec": return_dec,
        "Duration": f"{duration_days}d",
        "Cumulative PnL ($)": new_cumulative,
        "Status": status,
    }
    return row, new_cumulative


def _open_trade_state(
    frame: pd.DataFrame, timestamp: pd.Timestamp, current: float, *, skip_entry_bar: bool
) -> dict:
    """Create initial tracking state for an opened or flipped round-trip trade."""
    return {
        "entry": timestamp,
        "side": "LONG" if current > 0 else "SHORT",
        "entry_equity": float(frame.loc[timestamp, "equity"]),
        "position": abs(float(current)),
        "skip_entry_bar": skip_entry_bar,
    }


def build_round_trip_trades(
    pnl_vector: pd.DataFrame,
    *,
    instrument: str,
) -> pd.DataFrame:
    """Build truthful round trips from position changes including direct flips."""
    columns = [
        "Trade #", "Symbol", "Side", "Entry Date", "Exit Date",
        "Position Sizing ($)", "Trade PnL ($)", "Return (%)", "return_dec",
        "Duration", "Cumulative PnL ($)", "Status",
    ]
    if pnl_vector is None or pnl_vector.empty:
        return pd.DataFrame(columns=columns)

    frame = pnl_vector.sort_index()
    position = pd.to_numeric(frame["position"], errors="coerce").fillna(0.0)
    prev_series = position.shift(1).fillna(0.0)
    rows: list[dict] = []
    open_trade = None
    cumulative = 0.0

    for timestamp, current in position.items():
        previous = float(prev_series.loc[timestamp])
        if previous == 0.0 and current != 0.0:
            open_trade = _open_trade_state(frame, timestamp, current, skip_entry_bar=False)
        elif previous * current < 0.0 and open_trade is not None:
            row, cumulative = _build_trade_record(
                frame, open_trade, timestamp,
                trade_num=len(rows) + 1, instrument=instrument, cumulative=cumulative, status="Closed",
            )
            rows.append(row)
            open_trade = _open_trade_state(frame, timestamp, current, skip_entry_bar=True)
        elif previous != 0.0 and current == 0.0 and open_trade is not None:
            row, cumulative = _build_trade_record(
                frame, open_trade, timestamp,
                trade_num=len(rows) + 1, instrument=instrument, cumulative=cumulative, status="Closed",
            )
            rows.append(row)
            open_trade = None

    if open_trade is not None:
        row, cumulative = _build_trade_record(
            frame, open_trade, frame.index[-1],
            trade_num=len(rows) + 1, instrument=instrument, cumulative=cumulative, status="Open / Marked",
        )
        rows.append(row)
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
