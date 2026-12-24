"""Canonical base-currency daily PnL attribution and reconciliation ledger."""

from __future__ import annotations

import datetime as dt
import math
from typing import Any, Dict, List, Optional

import pandas as pd
from pydantic import BaseModel, ConfigDict

RECONCILIATION_TOLERANCE: float = 1e-6

_PNL_COLUMNS: tuple[str, ...] = (
    "date",
    "base_currency",
    "mark",
    "realized_cashflow_base",
    "daily_spot_pnl",
    "daily_carry_pnl",
    "daily_curve_pnl",
    "daily_roll_pnl",
    "daily_hedge_pnl",
    "daily_funding_pnl",
    "daily_fx_conversion_pnl",
    "daily_transaction_cost",
    "daily_residual_pnl",
    "daily_total_pnl",
    "cumulative_total_pnl",
    "equity",
    "cash_collateral_base",
    "reconciled",
    "excess_residual_warning",
)


def _coerce_date(value: Any) -> dt.date:
    if isinstance(value, pd.Timestamp):
        return value.date()
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    if isinstance(value, str):
        return dt.date.fromisoformat(value.strip())
    raise TypeError(f"Expected date-like value, got {type(value).__name__}")


def _finite_float(name: str, value: float) -> float:
    numeric = float(value)
    if not math.isfinite(numeric):
        raise ValueError(f"{name} must be finite, got {value!r}")
    return numeric


class DailyAttributionRow(BaseModel):
    """Canonical daily base-currency PnL attribution and reconciliation record."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    date: dt.date
    base_currency: str = "USD"
    pv_base: float
    realized_cashflow_base: float = 0.0
    delta_equity_base: float
    spot_pnl: float = 0.0
    carry_pnl: float = 0.0
    curve_convexity_pnl: float = 0.0
    roll_pnl: float = 0.0
    hedge_pnl: float = 0.0
    funding_pnl: float = 0.0
    fx_translation_pnl: float = 0.0
    transaction_cost: float = 0.0
    residual_pnl: float = 0.0
    equity_base: float
    cash_collateral_base: float
    reconciled: bool
    excess_residual_warning: bool = False


class AccountingLedger:
    """Base-currency daily equity, collateral, and PnL attribution ledger."""

    def __init__(
        self,
        initial_capital: float = 0.0,
        base_currency: str = "USD",
        *,
        strict_full_reval: bool = True,
        tolerance: float = RECONCILIATION_TOLERANCE,
        analytical_warn_ratio: float = 0.05,
    ) -> None:
        self.initial_capital = _finite_float("initial_capital", initial_capital)
        self.base_currency = str(base_currency or "USD").strip().upper()
        self.strict_full_reval = bool(strict_full_reval)
        self.tolerance = _finite_float("tolerance", tolerance)
        self.analytical_warn_ratio = _finite_float(
            "analytical_warn_ratio", analytical_warn_ratio
        )
        if self.tolerance <= 0.0:
            raise ValueError("tolerance must be positive")
        if self.analytical_warn_ratio < 0.0:
            raise ValueError("analytical_warn_ratio must be non-negative")

        self._rows: List[DailyAttributionRow] = []
        self._equity_base: float = self.initial_capital
        self._cash_balance: float = self.initial_capital
        self._cash_collateral_base: float = max(0.0, self.initial_capital)
        self._prev_pv_base: float = 0.0
        self._pending_entry_tc: Dict[dt.date, float] = {}
        self._pending_collateral_delta: Dict[dt.date, float] = {}
        self._recorded_dates: set[dt.date] = set()
        self._last_date: Optional[dt.date] = None

    def _validate_new_date(self, day: dt.date) -> None:
        if day in self._recorded_dates:
            raise ValueError(f"Duplicate trade_date {day.isoformat()} already recorded.")
        if self._last_date is not None and day <= self._last_date:
            raise ValueError(
                f"Non-monotonic trade_date {day.isoformat()} <= {self._last_date.isoformat()}."
            )

    def _compute_excess_warning(
        self, residual_pnl: float, delta_equity_base: float, reconciled: bool
    ) -> bool:
        if self.strict_full_reval:
            return not reconciled
        threshold = max(
            self.tolerance,
            self.analytical_warn_ratio * max(abs(delta_equity_base), 1.0),
        )
        return abs(residual_pnl) > threshold

    def _flush_pending_before(self, target_day: dt.date) -> None:
        pending_dates = sorted(
            d
            for d in (set(self._pending_entry_tc) | set(self._pending_collateral_delta))
            if d < target_day
        )
        for pending_day in pending_dates:
            self.record_day(pending_day, pv_base=self._prev_pv_base)

    def book_entry_cost(
        self,
        trade_date: dt.date,
        tc_base: float,
        *,
        collateral_posted: float = 0.0,
    ) -> None:
        """Book Day-0/entry transaction cost and optional posted cash collateral."""
        day = _coerce_date(trade_date)
        if day in self._recorded_dates:
            raise ValueError(
                f"Date {day.isoformat()} is already recorded; book entry cost before record_day."
            )
        if self._last_date is not None and day < self._last_date:
            raise ValueError(
                f"Non-monotonic entry cost date {day.isoformat()} < {self._last_date.isoformat()}."
            )
        tc_amount = abs(_finite_float("tc_base", tc_base))
        collateral = _finite_float("collateral_posted", collateral_posted)
        if collateral < 0.0:
            raise ValueError("collateral_posted must be non-negative")
        self._pending_entry_tc[day] = self._pending_entry_tc.get(day, 0.0) + tc_amount
        self._pending_collateral_delta[day] = (
            self._pending_collateral_delta.get(day, 0.0) + collateral
        )

    def _validate_inputs(
        self,
        day: dt.date,
        day_count_days: int,
        floats: Dict[str, float],
    ) -> Dict[str, float]:
        self._validate_new_date(day)
        if isinstance(day_count_days, bool) or int(day_count_days) < 0:
            raise ValueError("day_count_days must be a non-negative integer")
        return {k: _finite_float(k, v) for k, v in floats.items()}

    def record_day(
        self,
        trade_date: dt.date,
        *,
        pv_base: float,
        realized_cashflow_base: float = 0.0,
        spot_pnl: float = 0.0,
        carry_pnl: float = 0.0,
        curve_convexity_pnl: float = 0.0,
        roll_pnl: float = 0.0,
        hedge_pnl: float = 0.0,
        funding_pnl: float = 0.0,
        fx_translation_pnl: float = 0.0,
        transaction_cost: float = 0.0,
        roll_cost: float = 0.0,
        cash_rate_annual: float = 0.0,
        day_count_days: int = 0,
    ) -> DailyAttributionRow:
        """Record daily valuation, cashflows, collateral funding, and PnL attribution."""
        day = _coerce_date(trade_date)
        vals = self._validate_inputs(day, day_count_days, {
            "pv_base": pv_base, "realized_cashflow_base": realized_cashflow_base,
            "spot_pnl": spot_pnl, "carry_pnl": carry_pnl,
            "curve_convexity_pnl": curve_convexity_pnl, "roll_pnl": roll_pnl,
            "hedge_pnl": hedge_pnl, "funding_pnl": funding_pnl,
            "fx_translation_pnl": fx_translation_pnl, "transaction_cost": transaction_cost,
            "roll_cost": roll_cost, "cash_rate_annual": cash_rate_annual,
        })
        self._flush_pending_before(day)
        return self._record_validated_day(day, vals, int(day_count_days))

    def _record_validated_day(
        self, day: dt.date, vals: Dict[str, float], days: int
    ) -> DailyAttributionRow:
        pending_tc = self._pending_entry_tc.pop(day, 0.0)
        pending_collat = self._pending_collateral_delta.pop(day, 0.0)
        total_tc = abs(vals["transaction_cost"]) + abs(vals["roll_cost"]) + pending_tc
        cash_funding = (
            self._cash_collateral_base * vals["cash_rate_annual"] * (days / 365.0)
            if days > 0 and vals["cash_rate_annual"] != 0.0
            else 0.0
        )
        delta_equity = (
            (vals["pv_base"] - self._prev_pv_base)
            + vals["realized_cashflow_base"] + cash_funding - total_tc
        )
        comp_keys = (
            "spot_pnl", "carry_pnl", "curve_convexity_pnl",
            "roll_pnl", "hedge_pnl", "fx_translation_pnl",
        )
        return self._build_and_commit_row(
            day=day, pv=vals["pv_base"], realized_cf=vals["realized_cashflow_base"],
            delta_equity=delta_equity, total_tc=total_tc, pending_collat=pending_collat,
            cash_funding=cash_funding, total_funding=vals["funding_pnl"] + cash_funding,
            components={k: vals[k] for k in comp_keys},
        )

    def _build_and_commit_row(
        self,
        *,
        day: dt.date,
        pv: float,
        realized_cf: float,
        delta_equity: float,
        total_tc: float,
        pending_collat: float,
        cash_funding: float,
        total_funding: float,
        components: Dict[str, float],
    ) -> DailyAttributionRow:
        explained = sum(components.values()) + total_funding - total_tc
        residual = delta_equity - explained
        reconciled = abs(residual) <= self.tolerance
        excess_warning = self._compute_excess_warning(residual, delta_equity, reconciled)

        self._cash_balance += pending_collat + realized_cf + cash_funding - total_tc
        self._equity_base += delta_equity
        self._prev_pv_base = pv
        self._cash_collateral_base = max(0.0, self._cash_balance + min(0.0, pv))
        self._recorded_dates.add(day)
        self._last_date = day

        row = DailyAttributionRow(
            date=day,
            base_currency=self.base_currency,
            pv_base=pv,
            realized_cashflow_base=realized_cf,
            delta_equity_base=delta_equity,
            spot_pnl=components["spot_pnl"],
            carry_pnl=components["carry_pnl"],
            curve_convexity_pnl=components["curve_convexity_pnl"],
            roll_pnl=components["roll_pnl"],
            hedge_pnl=components["hedge_pnl"],
            funding_pnl=total_funding,
            fx_translation_pnl=components["fx_translation_pnl"],
            transaction_cost=0.0 if total_tc == 0.0 else -total_tc,
            residual_pnl=residual,
            equity_base=self._equity_base,
            cash_collateral_base=self._cash_collateral_base,
            reconciled=reconciled,
            excess_residual_warning=excess_warning,
        )
        self._rows.append(row)
        return row

    def reconcile(self) -> Dict[str, Any]:
        """Return end-of-run reconciliation diagnostics and cumulative PnL."""
        if not self._rows:
            return {
                "max_abs_residual": 0.0,
                "all_reconciled": True,
                "cum_total_pnl": 0.0,
                "ending_equity_base": self._equity_base,
                "warning_dates": [],
            }
        return {
            "max_abs_residual": max(abs(r.residual_pnl) for r in self._rows),
            "all_reconciled": all(r.reconciled for r in self._rows),
            "cum_total_pnl": sum(r.delta_equity_base for r in self._rows),
            "ending_equity_base": self._rows[-1].equity_base,
            "warning_dates": [r.date for r in self._rows if r.excess_residual_warning],
        }

    def to_pnl_dataframe(self) -> pd.DataFrame:
        """Convert recorded rows into the canonical daily PnL schema DataFrame."""
        if not self._rows:
            empty_index = pd.DatetimeIndex([], name="date_index")
            return pd.DataFrame(columns=list(_PNL_COLUMNS), index=empty_index)
        idx = pd.DatetimeIndex([pd.Timestamp(r.date) for r in self._rows], name="date_index")
        cum_pnl = pd.Series([r.delta_equity_base for r in self._rows], index=idx).cumsum()
        frame = pd.DataFrame(
            {
                "date": idx,
                "base_currency": [r.base_currency for r in self._rows],
                "mark": [r.pv_base for r in self._rows],
                "realized_cashflow_base": [r.realized_cashflow_base for r in self._rows],
                "daily_spot_pnl": [r.spot_pnl for r in self._rows],
                "daily_carry_pnl": [r.carry_pnl for r in self._rows],
                "daily_curve_pnl": [r.curve_convexity_pnl for r in self._rows],
                "daily_roll_pnl": [r.roll_pnl for r in self._rows],
                "daily_hedge_pnl": [r.hedge_pnl for r in self._rows],
                "daily_funding_pnl": [r.funding_pnl for r in self._rows],
                "daily_fx_conversion_pnl": [r.fx_translation_pnl for r in self._rows],
                "daily_transaction_cost": [r.transaction_cost for r in self._rows],
                "daily_residual_pnl": [r.residual_pnl for r in self._rows],
                "daily_total_pnl": [r.delta_equity_base for r in self._rows],
                "cumulative_total_pnl": cum_pnl.to_numpy(dtype=float),
                "equity": [r.equity_base for r in self._rows],
                "cash_collateral_base": [r.cash_collateral_base for r in self._rows],
                "reconciled": [r.reconciled for r in self._rows],
                "excess_residual_warning": [r.excess_residual_warning for r in self._rows],
            },
            index=idx,
        )
        return frame


__all__ = [
    "AccountingLedger",
    "DailyAttributionRow",
    "RECONCILIATION_TOLERANCE",
]
