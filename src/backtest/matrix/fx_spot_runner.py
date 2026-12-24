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
    normalize_fx_pair,
)
from src.pricing.fx_forward_pricer import FXForwardPricer

logger = logging.getLogger(__name__)

SPOT_STRATEGIES: tuple[tuple[str, str], ...] = (
    ("Long Spot+Carry", "Long"),
    ("Short Spot+Carry", "Short"),
    ("TSMOM", "Dynamic"),
    ("Mean Reversion", "Dynamic"),
    ("Carry Direction", "Dynamic"),
)


def _is_usd_base_pair(pair: str) -> bool:
    """Return True if USD is the base currency (USDXXX quote convention)."""
    clean = normalize_fx_pair(pair)
    return len(clean) >= 6 and clean[:3] == "USD"


def _compute_cal_days(idx: pd.Index) -> np.ndarray:
    """Return calendar-day step array aligned to idx (entry step = 1, weekends >= 3)."""
    n = len(idx)
    if n == 0:
        return np.array([], dtype=float)
    cal = np.ones(n, dtype=float)
    if isinstance(idx, pd.DatetimeIndex) and n > 1:
        diffs = (idx[1:] - idx[:-1]).days.to_numpy(dtype=float)
        cal[1:] = np.maximum(diffs, 1.0)
    return cal


def _resolve_tc_pct(pair: str, is_em: bool, config: MatrixConfig) -> float:
    """Return one-way transaction cost in percentage points (1 bp = 0.01%)."""
    tc_bps = float(config.em_spot_tc_bps) if (is_em or is_em_fx_pair(pair)) else float(config.spot_tc_bps)
    return tc_bps * 0.01


def _resolve_carry_series(pair_ds: FXPairDataset, idx: pd.Index) -> pd.Series:
    """Resolve decimal annualized carry series (NaN if forwards/rates are absent)."""
    if (
        pair_ds.rf is not None
        and pair_ds.rd is not None
        and not pair_ds.rf.dropna().empty
        and not pair_ds.rd.dropna().empty
    ):
        diff = (pair_ds.rf - pair_ds.rd).reindex(idx).ffill()
        if not diff.dropna().empty:
            return diff
    if pair_ds.carry_diff is not None and not pair_ds.carry_diff.dropna().empty:
        # types.py: carry_diff = rd - rf. Long spot earns rf - rd = -carry_diff.
        return (-pair_ds.carry_diff).reindex(idx).ffill()
    return pd.Series(np.nan, index=idx, dtype=float)


def _resolve_vol_series(pair_ds: FXPairDataset, spot: pd.Series) -> pd.Series:
    """Return volatility series in percentage points for HMM regime tagging (causal, no synthetic 10.0 fill)."""
    if "1M" in pair_ds.vols and "ATM" in pair_ds.vols["1M"]:
        atm = pair_ds.vols["1M"]["ATM"]
        if atm is not None and not atm.dropna().empty:
            return pd.to_numeric(atm, errors="coerce").reindex(spot.index).ffill()
    pos_spot = spot.where(spot > 0.0)
    log_ret = np.log(pos_spot / pos_spot.shift(1))
    rv = log_ret.rolling(window=20, min_periods=2).std(ddof=1) * math.sqrt(252.0) * 100.0
    return rv.ffill()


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


def _compute_daily_spot_carry_arrays(
    pair: str, idx: pd.Index, spot_arr: np.ndarray, carry_arr: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Compute daily USD-numeraire spot returns (%) and calendar-day carry (%)."""
    s_prev = np.concatenate(([spot_arr[0]], spot_arr[:-1]))
    if _is_usd_base_pair(pair):
        valid = (spot_arr > 0.0) & (s_prev > 0.0)
        s_ret = np.where(valid, (spot_arr - s_prev) / np.where(spot_arr > 0.0, spot_arr, 1.0) * 100.0, 0.0)
    else:
        valid = (spot_arr > 0.0) & (s_prev > 0.0)
        s_ret = np.where(valid, (spot_arr - s_prev) / np.where(s_prev > 0.0, s_prev, 1.0) * 100.0, 0.0)
    cal_days = _compute_cal_days(idx)
    base_basis, _ = FXForwardPricer.pair_day_count_bases(pair)
    c_ret = np.concatenate(([0.0], carry_arr[:-1] * (cal_days[1:] / base_basis) * 100.0))
    return s_ret, c_ret


def _simulate_cohort_trade(
    t_entry: int,
    t_exit: int,
    pos: float,
    spot: pd.Series,
    carry: pd.Series,
    vol: pd.Series,
    regimes: pd.Series,
    tc_pct: float,
    pair: str = "EURUSD",
) -> dict[str, Any]:
    """Calculate trade ledger entry metrics for one holding period [t_entry, t_exit]."""
    spot_arr = spot.to_numpy(dtype=float)
    carry_arr = carry.to_numpy(dtype=float)
    s_ret, c_ret = _compute_daily_spot_carry_arrays(pair, spot.index, spot_arr, carry_arr)
    gross_pnl = float(pos * np.sum(s_ret[t_entry + 1 : t_exit + 1]))
    carry_pnl = float(pos * np.sum(c_ret[t_entry + 1 : t_exit + 1]))
    tc_cost = abs(pos) * tc_pct
    net_pnl = gross_pnl + carry_pnl - tc_cost
    return {
        "entry_date": spot.index[t_entry],
        "expiry_date": spot.index[t_exit],
        "entry_spot": float(spot_arr[t_entry]),
        "expiry_spot": float(spot_arr[t_exit]),
        "locked_strikes": "Spot",
        "entry_vol": float(vol.iloc[t_entry]),
        "entry_regime": str(regimes.iloc[t_entry]),
        "gross_pnl": gross_pnl,
        "carry_theta_pnl": carry_pnl,
        "hedge_pnl": 0.0,
        "tc_cost": tc_cost,
        "net_pnl": net_pnl,
    }


def _compute_vectorized_positions(
    strat: str,
    horizon: int,
    spot: pd.Series,
    spot_arr: np.ndarray,
    carry_arr: np.ndarray,
    t0_all: np.ndarray,
    config: MatrixConfig,
    gate_arr: np.ndarray | None,
) -> np.ndarray:
    """Evaluate causal strategy positions and entry gate strictly at signal bars ``t0_all``."""
    pos_arr = np.zeros(len(t0_all), dtype=float)
    if strat == "Long Spot+Carry":
        pos_arr[:] = 1.0
    elif strat == "Short Spot+Carry":
        pos_arr[:] = -1.0
    elif strat == "TSMOM":
        lookback = 60 if horizon >= 60 else 20
        ok = t0_all >= lookback
        t_ok = t0_all[ok]
        s_prev = spot_arr[t_ok - lookback]
        ret = np.where(s_prev > 0.0, spot_arr[t_ok] / np.where(s_prev > 0.0, s_prev, 1.0) - 1.0, np.nan)
        pos_arr[ok] = np.where(np.isfinite(ret), np.sign(ret), 0.0)
    elif strat == "Mean Reversion":
        roll_mean = spot.rolling(20, min_periods=20).mean().to_numpy(dtype=float)
        roll_std = spot.rolling(20, min_periods=20).std(ddof=1).to_numpy(dtype=float)
        ok = (t0_all >= 20) & np.isfinite(roll_std[t0_all]) & (roll_std[t0_all] > 1e-12)
        z = np.zeros(len(t0_all), dtype=float)
        z[ok] = (spot_arr[t0_all[ok]] - roll_mean[t0_all[ok]]) / roll_std[t0_all[ok]]
        pos_arr = np.where(ok & (np.abs(z) >= 1.0), -np.sign(z), 0.0)
    elif strat == "Carry Direction":
        c_v = carry_arr[t0_all]
        pos_arr = np.where(np.isfinite(c_v), np.sign(c_v), 0.0)

    if config.entry_mode == "signal" and gate_arr is not None:
        g_vals = gate_arr[t0_all]
        allowed = np.isfinite(g_vals) & (
            ((pos_arr > 0) & (g_vals > config.signal_threshold))
            | ((pos_arr < 0) & (g_vals < -config.signal_threshold))
        )
        pos_arr = np.where(allowed, pos_arr, 0.0)
    return pos_arr


def _build_spot_trade_records(
    t0_act: np.ndarray,
    t_en_act: np.ndarray,
    t_ex_act: np.ndarray,
    dates_idx: pd.Index,
    spot_arr: np.ndarray,
    vol_arr: np.ndarray,
    reg_arr: np.ndarray,
    gross_arr: np.ndarray,
    carry_pnl_arr: np.ndarray,
    tc_arr: np.ndarray,
    net_arr: np.ndarray,
) -> list[dict[str, Any]]:
    """Build trade ledger records with entry at ``t_en_act`` and signal regime at ``t0_act``."""
    return [
        {
            "entry_date": dates_idx[int(t_en)],
            "expiry_date": dates_idx[int(t_ex)],
            "entry_spot": float(spot_arr[int(t_en)]),
            "expiry_spot": float(spot_arr[int(t_ex)]),
            "locked_strikes": "Spot",
            "entry_vol": float(vol_arr[int(t_en)]),
            "entry_regime": str(reg_arr[int(t0)]),
            "gross_pnl": float(gross_arr[i]),
            "carry_theta_pnl": float(carry_pnl_arr[i]),
            "hedge_pnl": 0.0,
            "tc_cost": float(tc_arr[i]),
            "net_pnl": float(net_arr[i]),
        }
        for i, (t0, t_en, t_ex) in enumerate(zip(t0_act, t_en_act, t_ex_act))
    ]


def _simulate_spot_strategy(
    strat: str, horizon: int, spot: pd.Series, carry: pd.Series, vol: pd.Series,
    regimes: pd.Series, tc_pct: float, config: MatrixConfig, gate_signal: pd.Series | None,
    pair: str = "EURUSD",
) -> tuple[pd.Series, pd.DataFrame]:
    """Simulate daily returns and trade ledger under T+lag execution."""
    n_bars, lag = len(spot), int(getattr(config, "execution_lag_bars", 1))
    daily_pnl_arr = np.zeros(n_bars, dtype=float)
    if n_bars <= horizon + lag:
        return pd.Series(daily_pnl_arr, index=spot.index, dtype=float), pd.DataFrame()

    spot_arr, carry_arr = spot.to_numpy(dtype=float), carry.to_numpy(dtype=float)
    gate_arr = gate_signal.reindex(spot.index).to_numpy(dtype=float) if gate_signal is not None else None
    is_overlapping = config.sampling_mode == "overlapping"
    step, weight = (1 if is_overlapping else horizon), ((1.0 / horizon) if is_overlapping else 1.0)
    t0_all = np.arange(0, n_bars - horizon - lag, step, dtype=int)
    pos_arr = _compute_vectorized_positions(strat, horizon, spot, spot_arr, carry_arr, t0_all, config, gate_arr)
    active = pos_arr != 0.0
    t0_act, pos_act = t0_all[active], pos_arr[active]
    if len(t0_act) == 0:
        return pd.Series(daily_pnl_arr, index=spot.index, dtype=float), pd.DataFrame()

    t_en_act, t_ex_act = t0_act + lag, t0_act + lag + horizon
    s_ret_daily, c_ret_daily = _compute_daily_spot_carry_arrays(pair, spot.index, spot_arr, carry_arr)
    idx_mat = t_en_act[:, None] + np.arange(1, horizon + 1)[None, :]
    valid_c = np.all(np.isfinite(c_ret_daily[idx_mat]), axis=1)
    t0_act, pos_act, t_en_act, t_ex_act, idx_mat = t0_act[valid_c], pos_act[valid_c], t_en_act[valid_c], t_ex_act[valid_c], idx_mat[valid_c]
    if len(t0_act) == 0:
        return pd.Series(daily_pnl_arr, index=spot.index, dtype=float), pd.DataFrame()

    spot_mat, carry_mat = pos_act[:, None] * s_ret_daily[idx_mat], pos_act[:, None] * c_ret_daily[idx_mat]
    tc_arr = np.abs(pos_act) * tc_pct
    day_mat = spot_mat + carry_mat
    day_mat[:, 0] -= tc_arr
    np.add.at(daily_pnl_arr, idx_mat, weight * day_mat)
    gross_arr, carry_pnl_arr, net_arr = np.sum(spot_mat, axis=1), np.sum(carry_mat, axis=1), np.sum(day_mat, axis=1)
    trades = _build_spot_trade_records(
        t0_act, t_en_act, t_ex_act, spot.index, spot_arr, vol.to_numpy(dtype=float),
        regimes.astype(str).to_numpy(), gross_arr, carry_pnl_arr, tc_arr, net_arr,
    )
    return pd.Series(daily_pnl_arr, index=spot.index, dtype=float), pd.DataFrame(trades)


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
        strat_name, h_bars, spot, carry, vol, regimes, tc_pct, config, gate_signal, pair=pair_ds.pair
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


def _emit_unavailable_spot_window(
    pair: str, window: str, config: MatrixConfig, prov: str,
    rows: list[StrategyWindowRow], details: dict[str, StrategyDetail],
) -> None:
    """Append UNAVAILABLE artifacts for all 5 spot strategies in one window."""
    for strat_name, strat_dir in SPOT_STRATEGIES:
        row, detail = _build_unavailable_artifacts(pair, strat_name, strat_dir, window, config, prov)
        rows.append(row)
        details[row.row_id] = detail


def run_fx_spot_matrix(
    pair_ds: FXPairDataset,
    config: MatrixConfig,
    n_trials: int = 1,
) -> tuple[list[StrategyWindowRow], dict[str, StrategyDetail]]:
    """Run all FX spot strategies across configured horizons for one currency pair."""
    rows: list[StrategyWindowRow] = []
    details: dict[str, StrategyDetail] = {}
    spot = pair_ds.spot.dropna()
    min_required = min((max(20, HORIZON_SPECS[w][0]) for w in config.windows), default=20)
    carry = vol = regimes = gate_sig = None
    tc_pct = 0.0
    if pair_ds.data_status == "VALID" and len(spot) >= min_required:
        carry = _resolve_carry_series(pair_ds, spot.index)
        vol = _resolve_vol_series(pair_ds, spot)
        regimes = compute_causal_hmm_regimes(vol, refit_step=63)
        tc_pct = _resolve_tc_pct(pair_ds.pair, pair_ds.is_em, config)
        if config.entry_mode == "signal":
            gate_sig = compute_causal_signal(_build_signal_series_map(spot, vol, carry, pair_ds), config.signal_name, window=20)

    has_valid_carry = carry is not None and not carry.dropna().empty
    for window in config.windows:
        h_bars = HORIZON_SPECS[window][0]
        if pair_ds.data_status != "VALID" or len(spot) < max(20, h_bars) or regimes is None or not has_valid_carry or vol is None:
            prov = "Missing Forwards (Carry UNAVAILABLE)" if (pair_ds.data_status == "VALID" and not has_valid_carry) else (
                pair_ds.data_provenance or f"Insufficient history (< {max(20, h_bars)} bars)"
            )
            _emit_unavailable_spot_window(pair_ds.pair, window, config, prov, rows, details)
            continue

        for strat_name, strat_dir in SPOT_STRATEGIES:
            row, detail = _evaluate_single_window_strat(
                strat_name, strat_dir, window, pair_ds, spot, carry, vol, regimes, tc_pct, config, gate_sig, n_trials
            )
            rows.append(row)
            details[row.row_id] = detail

    return rows, details
