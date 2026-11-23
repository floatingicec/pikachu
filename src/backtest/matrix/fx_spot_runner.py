"""FX Spot & Carry Multi-Horizon Strategy Backtest Matrix Runner.

Evaluates 5 systematic FX spot and carry strategies:
1. Long Spot+Carry (direction="Long", base pos = +1)
2. Short Spot+Carry (direction="Short", base pos = -1)
3. TSMOM (direction="Dynamic", sign of trailing 20D/60D return at entry t0)
4. Mean Reversion (direction="Dynamic", -sign of 20D Z-score when |Z| >= 1.0, else 0)
5. Carry Direction (direction="Dynamic", sign of carry_diff at entry t0)

Supports:
- Non-overlapping (step H) and overlapping (daily cohorts weighted 1/H) sampling
- Unconditional vs signal-gated entry modes (via compute_causal_signal)
- Causal 3-state Gaussian HMM regime tagging
- G10 vs EM transaction cost differentiation
- Zero-mock UNAVAILABLE data status handling
"""

from __future__ import annotations

import logging
import math
from typing import Any

import numpy as np
import pandas as pd

from src.backtest.matrix.metrics_adapter import build_strategy_window_row
from src.backtest.matrix.signal_regime import (
    compute_causal_hmm_regimes,
    compute_causal_signal,
)
from src.backtest.matrix.types import (
    HORIZON_SPECS,
    FXPairDataset,
    MatrixConfig,
    StrategyDetail,
    StrategyWindowRow,
    is_em_fx_pair,
)

logger = logging.getLogger(__name__)

SPOT_STRATEGIES: tuple[tuple[str, str], ...] = (
    ("Long Spot+Carry", "Long"),
    ("Short Spot+Carry", "Short"),
    ("TSMOM", "Dynamic"),
    ("Mean Reversion", "Dynamic"),
    ("Carry Direction", "Dynamic"),
)


def _resolve_tc_pct(pair: str, is_em: bool, config: MatrixConfig) -> float:
    """Return one-way transaction cost in percentage points (1 bp = 0.01%)."""
    tc_bps = float(config.em_spot_tc_bps) if (is_em or is_em_fx_pair(pair)) else float(config.spot_tc_bps)
    return tc_bps * 0.01


def _resolve_carry_series(pair_ds: FXPairDataset, idx: pd.Index) -> pd.Series:
    """Resolve decimal annualized carry series (positive = long earns carry)."""
    if (
        pair_ds.rf is not None
        and pair_ds.rd is not None
        and not pair_ds.rf.dropna().empty
        and not pair_ds.rd.dropna().empty
    ):
        return (pair_ds.rf - pair_ds.rd).reindex(idx).ffill().fillna(0.0)
    if pair_ds.carry_diff is not None and not pair_ds.carry_diff.dropna().empty:
        # types.py: carry_diff = rd - rf. Long spot earns rf - rd = -carry_diff.
        return (-pair_ds.carry_diff).reindex(idx).ffill().fillna(0.0)
    return pd.Series(0.0, index=idx, dtype=float)


def _resolve_vol_series(pair_ds: FXPairDataset, spot: pd.Series) -> pd.Series:
    """Return volatility series in percentage points for HMM regime tagging."""
    if "1M" in pair_ds.vols and "ATM" in pair_ds.vols["1M"]:
        atm = pair_ds.vols["1M"]["ATM"]
        if atm is not None and not atm.dropna().empty:
            return atm.reindex(spot.index).ffill().fillna(10.0)
    pos_spot = spot.where(spot > 0.0)
    log_ret = np.log(pos_spot / pos_spot.shift(1))
    rv = log_ret.rolling(window=20, min_periods=2).std(ddof=1) * math.sqrt(252.0) * 100.0
    return rv.ffill().fillna(10.0)


def _compute_raw_position(strat: str, t0: int, horizon: int, spot: pd.Series, carry: pd.Series) -> float:
    """Determine un-gated strategy position (+1.0, -1.0, 0.0) at entry index t0."""
    if strat == "Long Spot+Carry":
        return 1.0
    if strat == "Short Spot+Carry":
        return -1.0
    if strat == "TSMOM":
        lookback = 60 if horizon >= 60 else 20
        if t0 < lookback:
            return 0.0
        s_prev = float(spot.iloc[t0 - lookback])
        if s_prev <= 0.0:
            return 0.0
        ret = float(spot.iloc[t0]) / s_prev - 1.0
        return float(np.sign(ret)) if math.isfinite(ret) else 0.0
    if strat == "Mean Reversion":
        if t0 < 20:
            return 0.0
        trailing = spot.iloc[t0 - 19 : t0 + 1]
        std = float(trailing.std(ddof=1))
        if std <= 1e-12:
            return 0.0
        z = (spot.iloc[t0] - float(trailing.mean())) / std
        return -float(np.sign(z)) if abs(z) >= 1.0 else 0.0
    if strat == "Carry Direction":
        c_val = float(carry.iloc[t0])
        return float(np.sign(c_val)) if math.isfinite(c_val) else 0.0
    return 0.0


def _is_signal_allowed(pos: float, sig_val: float, threshold: float) -> bool:
    """Evaluate whether an entry signal allows entering the proposed position."""
    if not math.isfinite(sig_val):
        return False
    if pos > 0:
        return sig_val > threshold
    if pos < 0:
        return sig_val < -threshold
    return False


def _simulate_cohort_trade(
    t_entry: int,
    t_exit: int,
    pos: float,
    spot: pd.Series,
    carry: pd.Series,
    vol: pd.Series,
    regimes: pd.Series,
    tc_pct: float,
) -> dict[str, Any]:
    """Calculate trade ledger entry metrics for one holding period [t_entry, t_exit]."""
    s_entry = float(spot.iloc[t_entry])
    s_exit = float(spot.iloc[t_exit])
    gross_pnl = (pos * (s_exit - s_entry) / s_entry * 100.0) if s_entry > 0.0 else 0.0
    carry_slice = carry.iloc[t_entry:t_exit].to_numpy(dtype=float)
    carry_pnl = float(pos * np.sum(carry_slice / 252.0) * 100.0)
    tc_cost = abs(pos) * tc_pct
    net_pnl = gross_pnl + carry_pnl - tc_cost
    return {
        "entry_date": spot.index[t_entry],
        "expiry_date": spot.index[t_exit],
        "entry_spot": s_entry,
        "expiry_spot": s_exit,
        "locked_strikes": "Spot",
        "entry_vol": float(vol.iloc[t_entry]),
        "entry_regime": str(regimes.iloc[t_entry]),
        "gross_pnl": gross_pnl,
        "carry_theta_pnl": carry_pnl,
        "hedge_pnl": 0.0,
        "tc_cost": tc_cost,
        "net_pnl": net_pnl,
    }


def _simulate_spot_strategy(
    strat: str,
    horizon: int,
    spot: pd.Series,
    carry: pd.Series,
    vol: pd.Series,
    regimes: pd.Series,
    tc_pct: float,
    config: MatrixConfig,
    gate_signal: pd.Series | None,
) -> tuple[pd.Series, pd.DataFrame]:
    """Simulate daily returns and trade ledger under non_overlapping or overlapping mode."""
    n_bars = len(spot)
    daily_pnl = pd.Series(0.0, index=spot.index, dtype=float)
    trades: list[dict[str, Any]] = []
    is_overlapping = config.sampling_mode == "overlapping"
    step = 1 if is_overlapping else horizon
    weight = (1.0 / horizon) if is_overlapping else 1.0

    for t0 in range(0, n_bars - horizon, step):
        pos = _compute_raw_position(strat, t0, horizon, spot, carry)
        if config.entry_mode == "signal" and gate_signal is not None and pos != 0.0:
            sig_v = float(gate_signal.iloc[t0])
            if not _is_signal_allowed(pos, sig_v, config.signal_threshold):
                pos = 0.0
        if pos == 0.0:
            continue
        trade_record = _simulate_cohort_trade(t0, t0 + horizon, pos, spot, carry, vol, regimes, tc_pct)
        trades.append(trade_record)
        for s in range(t0 + 1, t0 + horizon + 1):
            s_prev = float(spot.iloc[s - 1])
            s_ret = ((float(spot.iloc[s]) - s_prev) / s_prev * 100.0) if s_prev > 0.0 else 0.0
            c_ret = (float(carry.iloc[s - 1]) / 252.0) * 100.0
            day_tc = (abs(pos) * tc_pct) if s == t0 + 1 else 0.0
            daily_pnl.iloc[s] += weight * (pos * (s_ret + c_ret) - day_tc)

    return daily_pnl, pd.DataFrame(trades)


def _build_unavailable_artifacts(
    pair: str,
    strat_name: str,
    strat_dir: str,
    window: str,
    config: MatrixConfig,
    provenance: str,
) -> tuple[StrategyWindowRow, StrategyDetail]:
    """Build an UNAVAILABLE StrategyWindowRow and empty StrategyDetail."""
    row_id = f"FX_Spot_{pair}_{strat_name}_{window}_{config.sampling_mode}_{config.entry_mode}".replace(" ", "_")
    row = StrategyWindowRow(
        row_id=row_id,
        asset_class="FX Spot",
        instrument=pair,
        strategy=strat_name,
        direction=strat_dir,
        moneyness="Spot",
        strike_mode="N/A",
        hedge_mode="Unhedged",
        window=window,
        entry_mode=config.entry_mode,
        sampling_mode=config.sampling_mode,
        native_unit="%",
        data_status="UNAVAILABLE",
        data_provenance=provenance,
    )
    return row, StrategyDetail(row_id=row_id)


def _evaluate_single_window_strat(
    strat_name: str,
    strat_dir: str,
    window: str,
    pair_ds: FXPairDataset,
    spot: pd.Series,
    carry: pd.Series,
    vol: pd.Series,
    regimes: pd.Series,
    tc_pct: float,
    config: MatrixConfig,
    gate_signal: pd.Series | None,
    n_trials: int,
) -> tuple[StrategyWindowRow, StrategyDetail]:
    """Evaluate one strategy on one window and return row and detail artifacts."""
    h_bars = HORIZON_SPECS[window][0]
    daily_pnl, trades_df = _simulate_spot_strategy(
        strat_name, h_bars, spot, carry, vol, regimes, tc_pct, config, gate_signal
    )
    row_id = f"FX_Spot_{pair_ds.pair}_{strat_name}_{window}_{config.sampling_mode}_{config.entry_mode}".replace(
        " ", "_"
    )
    identity = {
        "row_id": row_id,
        "asset_class": "FX Spot",
        "instrument": pair_ds.pair,
        "strategy": strat_name,
        "direction": strat_dir,
        "moneyness": "Spot",
        "strike_mode": "N/A",
        "hedge_mode": "Unhedged",
        "window": window,
        "entry_mode": config.entry_mode,
        "sampling_mode": config.sampling_mode,
        "data_status": pair_ds.data_status,
    }
    return build_strategy_window_row(
        identity,
        daily_pnl,
        trades_df,
        target_vol=config.target_vol,
        n_trials=n_trials,
        native_unit="%",
        data_provenance=pair_ds.data_provenance,
    )


def _build_signal_series_map(
    spot: pd.Series,
    vol: pd.Series,
    carry: pd.Series,
    pair_ds: FXPairDataset,
) -> dict[str, pd.Series]:
    """Assemble series map for causal entry signal calculation including skew/fly if present."""
    s_map = {"spot": spot, "price": spot, "iv": vol, "carry": carry, "carry_diff": carry}
    vols_1m = pair_ds.vols.get("1M", {})
    skew_ser = vols_1m.get("25R") if "25R" in vols_1m else vols_1m.get("25D_RR")
    if skew_ser is not None and not skew_ser.dropna().empty:
        s_map["skew"] = skew_ser.reindex(spot.index).ffill().fillna(0.0)
        s_map["25R"] = s_map["skew"]
    fly_ser = vols_1m.get("25B") if "25B" in vols_1m else vols_1m.get("25D_BF")
    if fly_ser is not None and not fly_ser.dropna().empty:
        s_map["fly"] = fly_ser.reindex(spot.index).ffill().fillna(0.0)
        s_map["25B"] = s_map["fly"]
    return s_map


def run_fx_spot_matrix(
    pair_ds: FXPairDataset,
    config: MatrixConfig,
    n_trials: int = 1,
) -> tuple[list[StrategyWindowRow], dict[str, StrategyDetail]]:
    """Run all FX spot strategies across configured horizons for one currency pair."""
    rows: list[StrategyWindowRow] = []
    details: dict[str, StrategyDetail] = {}
    spot = pair_ds.spot.dropna()

    for window in config.windows:
        h_bars = HORIZON_SPECS[window][0]
        if pair_ds.data_status != "VALID" or len(spot) < max(20, h_bars):
            prov = pair_ds.data_provenance or f"Insufficient history (< {max(20, h_bars)} bars)"
            for strat_name, strat_dir in SPOT_STRATEGIES:
                row, detail = _build_unavailable_artifacts(pair_ds.pair, strat_name, strat_dir, window, config, prov)
                rows.append(row)
                details[row.row_id] = detail
            continue

        carry = _resolve_carry_series(pair_ds, spot.index)
        vol = _resolve_vol_series(pair_ds, spot)
        regimes = compute_causal_hmm_regimes(vol)
        tc_pct = _resolve_tc_pct(pair_ds.pair, pair_ds.is_em, config)

        gate_sig = None
        if config.entry_mode == "signal":
            s_map = _build_signal_series_map(spot, vol, carry, pair_ds)
            gate_sig = compute_causal_signal(s_map, config.signal_name, window=20)

        for strat_name, strat_dir in SPOT_STRATEGIES:
            row, detail = _evaluate_single_window_strat(
                strat_name, strat_dir, window, pair_ds, spot, carry, vol, regimes, tc_pct, config, gate_sig, n_trials
            )
            rows.append(row)
            details[row.row_id] = detail

    return rows, details
