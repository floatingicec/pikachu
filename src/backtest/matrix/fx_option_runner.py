"""FX Options Multi-Horizon Strategy Backtest Matrix Runner.

Evaluates fixed-strike, floating-strike roll, unhedged and daily delta-hedged
FX option structures across moneyness and horizons, plus Double No-Touch (DNT).
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from typing import Any, Sequence

import numpy as np
import pandas as pd

from src.backtest.dnt_barrier_backtester import compute_ql_dnt_fair_value
from src.backtest.matrix.gk_pricer import (
    EXPIRY_TAU_EPS,
    reprice_fixed_strike_mtm,
    solve_strike_from_delta,
)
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


@dataclass
class OptionLeg:
    """Specification of a single option leg in a multi-leg structure."""

    is_call: bool
    target_delta: float | None = None
    pct_otm: float | None = None
    weight: float = 1.0


@dataclass
class OptionStructure:
    """Named option structure (e.g. 25D Strangle, ATM Straddle)."""

    name: str
    moneyness: str
    legs: tuple[OptionLeg, ...]


def _resolve_tc_pct(pair: str, is_em: bool, config: MatrixConfig) -> float:
    """Return one-way spot transaction cost in percentage points (1 bp = 0.01%)."""
    tc_bps = float(config.em_spot_tc_bps) if (is_em or is_em_fx_pair(pair)) else float(config.spot_tc_bps)
    return tc_bps * 0.01


def _resolve_vol_series(pair_ds: FXPairDataset, spot: pd.Series, window: str) -> pd.Series:
    """Extract ATM vol series in percentage points for HMM regime tagging."""
    w_vols = pair_ds.vols.get(window, {})
    if "ATM" in w_vols and w_vols["ATM"] is not None and not w_vols["ATM"].dropna().empty:
        return w_vols["ATM"].reindex(spot.index).ffill().fillna(10.0)
    if "1M" in pair_ds.vols and "ATM" in pair_ds.vols["1M"]:
        atm = pair_ds.vols["1M"]["ATM"]
        if atm is not None and not atm.dropna().empty:
            return atm.reindex(spot.index).ffill().fillna(10.0)
    pos_spot = spot.where(spot > 0.0)
    log_ret = np.log(pos_spot / pos_spot.shift(1))
    rv = log_ret.rolling(window=20, min_periods=2).std(ddof=1) * math.sqrt(252.0) * 100.0
    return rv.ffill().fillna(10.0)


def _build_signal_series_map(
    spot: pd.Series, vol: pd.Series, carry: pd.Series, pair_ds: FXPairDataset, window: str
) -> dict[str, pd.Series]:
    """Assemble series map for causal entry signal calculation."""
    s_map = {"spot": spot, "price": spot, "iv": vol, "carry": carry, "carry_diff": carry}
    w_vols = pair_ds.vols.get(window, pair_ds.vols.get("1M", {}))
    skew_ser = w_vols.get("25R") if "25R" in w_vols else w_vols.get("25D_RR")
    if skew_ser is not None and not skew_ser.dropna().empty:
        s_map["skew"] = skew_ser.reindex(spot.index).ffill().fillna(0.0)
        s_map["25R"] = s_map["skew"]
    fly_ser = w_vols.get("25B") if "25B" in w_vols else w_vols.get("25D_BF")
    if fly_ser is not None and not fly_ser.dropna().empty:
        s_map["fly"] = fly_ser.reindex(spot.index).ffill().fillna(0.0)
        s_map["25B"] = s_map["fly"]
    return s_map


def _is_signal_allowed(pos: float, sig_val: float, threshold: float) -> bool:
    """Evaluate whether an entry signal allows entering the proposed position."""
    if not math.isfinite(sig_val):
        return False
    if pos > 0:
        return sig_val > threshold
    if pos < 0:
        return sig_val < -threshold
    return False


def _build_delta_structures(delta_grid: Sequence[float]) -> list[OptionStructure]:
    """Construct delta-anchored option structures."""
    d_set = set(delta_grid)
    strats = [
        OptionStructure("ATM Straddle", "ATM", (OptionLeg(True, 0.50, None, 1.0), OptionLeg(False, 0.50, None, 1.0))),
        OptionStructure("25D Strangle", "25D", (OptionLeg(True, 0.25, None, 1.0), OptionLeg(False, 0.25, None, 1.0))),
        OptionStructure("10D Strangle", "10D", (OptionLeg(True, 0.10, None, 1.0), OptionLeg(False, 0.10, None, 1.0))),
    ]
    if 0.35 in d_set:
        strats.append(OptionStructure("35D Strangle", "35D", (OptionLeg(True, 0.35, None, 1.0), OptionLeg(False, 0.35, None, 1.0))))
    if 0.15 in d_set:
        strats.append(OptionStructure("15D Strangle", "15D", (OptionLeg(True, 0.15, None, 1.0), OptionLeg(False, 0.15, None, 1.0))))
    strats.extend([
        OptionStructure("25D Risk Reversal", "25D", (OptionLeg(True, 0.25, None, 1.0), OptionLeg(False, 0.25, None, -1.0))),
        OptionStructure("25D Butterfly", "25D", (
            OptionLeg(True, 0.25, None, 1.0), OptionLeg(False, 0.25, None, 1.0),
            OptionLeg(True, 0.50, None, -1.0), OptionLeg(False, 0.50, None, -1.0)
        )),
        OptionStructure("50D/25D Call Spread", "50D/25D", (OptionLeg(True, 0.50, None, 1.0), OptionLeg(True, 0.25, None, -1.0))),
        OptionStructure("50D/25D Put Spread", "50D/25D", (OptionLeg(False, 0.50, None, 1.0), OptionLeg(False, 0.25, None, -1.0))),
        OptionStructure("ATM Call", "ATM", (OptionLeg(True, 0.50, None, 1.0),)),
        OptionStructure("25D Call", "25D", (OptionLeg(True, 0.25, None, 1.0),)),
        OptionStructure("10D Call", "10D", (OptionLeg(True, 0.10, None, 1.0),)),
        OptionStructure("ATM Put", "ATM", (OptionLeg(False, 0.50, None, 1.0),)),
        OptionStructure("25D Put", "25D", (OptionLeg(False, 0.25, None, 1.0),)),
        OptionStructure("10D Put", "10D", (OptionLeg(False, 0.10, None, 1.0),)),
    ])
    return strats


def _build_pct_otm_structures(pct_otm_grid: Sequence[float]) -> list[OptionStructure]:
    """Construct fixed % OTM option structures."""
    strats = [
        OptionStructure("ATM Straddle", "ATM", (OptionLeg(True, None, 0.0, 1.0), OptionLeg(False, None, 0.0, 1.0))),
        OptionStructure("ATM Call", "ATM", (OptionLeg(True, None, 0.0, 1.0),)),
        OptionStructure("ATM Put", "ATM", (OptionLeg(False, None, 0.0, 1.0),)),
    ]
    for m in pct_otm_grid:
        if m <= 0.0:
            continue
        pct_lbl = f"{m * 100:.1f}%"
        strats.extend([
            OptionStructure(f"±{pct_lbl} Strangle", f"±{pct_lbl}", (OptionLeg(True, None, m, 1.0), OptionLeg(False, None, m, 1.0))),
            OptionStructure(f"±{pct_lbl} Risk Reversal", f"±{pct_lbl}", (OptionLeg(True, None, m, 1.0), OptionLeg(False, None, m, -1.0))),
            OptionStructure(f"±{pct_lbl} Butterfly", f"±{pct_lbl}", (
                OptionLeg(True, None, m, 1.0), OptionLeg(False, None, m, 1.0),
                OptionLeg(True, None, 0.0, -1.0), OptionLeg(False, None, 0.0, -1.0)
            )),
            OptionStructure(f"+{pct_lbl} Call Spread", f"+{pct_lbl}", (OptionLeg(True, None, 0.0, 1.0), OptionLeg(True, None, m, -1.0))),
            OptionStructure(f"-{pct_lbl} Put Spread", f"-{pct_lbl}", (OptionLeg(False, None, 0.0, 1.0), OptionLeg(False, None, m, -1.0))),
            OptionStructure(f"+{pct_lbl} Call", f"+{pct_lbl}", (OptionLeg(True, None, m, 1.0),)),
            OptionStructure(f"-{pct_lbl} Put", f"-{pct_lbl}", (OptionLeg(False, None, m, 1.0),)),
        ])
    return strats


def _get_market_state(
    t: int, spot: pd.Series, rd: pd.Series, rf: pd.Series, v_dict: dict[str, pd.Series]
) -> tuple[float, float, float, float, float, float, float | None, float | None]:
    """Return decimal market rates and smile volatilities for bar t."""
    s = float(spot.iloc[t])
    r_d = float(rd.iloc[t]) if rd is not None and not rd.empty else 0.0
    r_f = float(rf.iloc[t]) if rf is not None and not rf.empty else 0.0
    atm = float(v_dict["ATM"].iloc[t]) / 100.0
    rr25 = float(v_dict["25R"].iloc[t]) / 100.0 if "25R" in v_dict and not pd.isna(v_dict["25R"].iloc[t]) else 0.0
    bf25 = float(v_dict["25B"].iloc[t]) / 100.0 if "25B" in v_dict and not pd.isna(v_dict["25B"].iloc[t]) else 0.0
    rr10 = float(v_dict["10R"].iloc[t]) / 100.0 if "10R" in v_dict and not pd.isna(v_dict["10R"].iloc[t]) else None
    bf10 = float(v_dict["10B"].iloc[t]) / 100.0 if "10B" in v_dict and not pd.isna(v_dict["10B"].iloc[t]) else None
    return s, r_d, r_f, atm, rr25, bf25, rr10, bf10


def _solve_strike_for_leg(leg: OptionLeg, s: float, tau: float, r_d: float, r_f: float, v_tuple: tuple) -> float:
    """Solve locked strike K for one option leg."""
    atm, rr25, bf25, rr10, bf10 = v_tuple
    if leg.target_delta is not None:
        return float(
            solve_strike_from_delta(s, tau, r_d, r_f, atm, rr25, bf25, leg.target_delta, leg.is_call, rr10, bf10)
        )
    fwd = s * math.exp((r_d - r_f) * tau)
    otm = leg.pct_otm if leg.pct_otm is not None else 0.0
    return fwd * (1.0 + otm) if leg.is_call else fwd * (1.0 - otm)


def _reprice_leg(
    is_call: bool, strike: float, s: float, tau: float, r_d: float, r_f: float, v_tuple: tuple
) -> tuple[float, float, float]:
    """Reprice one leg, returning (price, delta, vega). Exact intrinsic payoff at expiry."""
    if tau <= EXPIRY_TAU_EPS:
        px = max(s - strike, 0.0) if is_call else max(strike - s, 0.0)
        dl = 1.0 if s > strike else (0.5 if s == strike else 0.0)
        if not is_call:
            dl = -1.0 if s < strike else (-0.5 if s == strike else 0.0)
        return float(px), float(dl), 0.0
    atm, rr25, bf25, rr10, bf10 = v_tuple
    res = reprice_fixed_strike_mtm(s, strike, tau, r_d, r_f, atm, rr25, bf25, is_call, rr10, bf10)
    return float(res["price"]), float(res["delta"]), float(res["vega"])


def _format_locked_strikes(strikes: list[tuple[bool, float]]) -> str:
    """Format call/put strikes into a consistent identifier string (e.g. 'P:1.0850 C:1.1150')."""
    puts = [f"P:{k:.4f}" for is_c, k in strikes if not is_c]
    calls = [f"C:{k:.4f}" for is_c, k in strikes if is_c]
    tokens = puts + calls
    return " ".join(tokens) if tokens else "None"


def _init_cohort_state(
    t_start: int, tau_0: float, struct: OptionStructure, dir_mult: float,
    spot: pd.Series, rd: pd.Series, rf: pd.Series, v_dict: dict[str, pd.Series], opt_tc_pts: float,
) -> tuple[list[float], list[float], float, float, float, float, float, tuple]:
    """Initialize strikes, weights, entry MTM value, net delta, and opening transaction cost."""
    s0, rd0, rf0, atm0, rr25_0, bf25_0, rr10_0, bf10_0 = _get_market_state(t_start, spot, rd, rf, v_dict)
    vt0 = (atm0, rr25_0, bf25_0, rr10_0, bf10_0)
    strikes = [_solve_strike_for_leg(leg, s0, tau_0, rd0, rf0, vt0) for leg in struct.legs]
    w_eff = [leg.weight * dir_mult for leg in struct.legs]
    v_init, d_init, open_tc = 0.0, 0.0, 0.0
    for leg, k, w in zip(struct.legs, strikes, w_eff):
        px, dl, vg = _reprice_leg(leg.is_call, k, s0, tau_0, rd0, rf0, vt0)
        v_init += w * (px / s0) * 100.0
        d_init += w * dl
        open_tc += abs(w) * (vg / s0) * opt_tc_pts
    return strikes, w_eff, s0, atm0, v_init, d_init, open_tc, vt0


def _reprice_structure_bar(
    t_curr: int, tau_curr: float, s0: float, struct: OptionStructure,
    strikes: list[float], w_eff: list[float], spot: pd.Series, rd: pd.Series,
    rf: pd.Series, v_dict: dict[str, pd.Series], opt_tc_pts: float, is_close_day: bool,
) -> tuple[float, float, float, float, float, float]:
    """Reprice all legs for one day, returning (v_curr, d_curr, close_tc, st, rdt, rft)."""
    st, rdt, rft, atmt, rr25_t, bf25_t, rr10_t, bf10_t = _get_market_state(t_curr, spot, rd, rf, v_dict)
    vtt = (atmt, rr25_t, bf25_t, rr10_t, bf10_t)
    v_curr, d_curr, close_tc = 0.0, 0.0, 0.0
    for leg, k, w in zip(struct.legs, strikes, w_eff):
        px, dl, vg = _reprice_leg(leg.is_call, k, st, tau_curr, rdt, rft, vtt)
        v_curr += w * (px / s0) * 100.0
        d_curr += (w * dl) if tau_curr > 0.0 else 0.0
        if is_close_day and tau_curr > 0.0:
            close_tc += abs(w) * (vg / s0) * opt_tc_pts
    return v_curr, d_curr, close_tc, st, rdt, rft


def _compute_day_hedge(
    st: float, s_prev: float, s0: float, rft: float, rdt: float,
    d_curr: float, prev_h_delta: float, d: int, n_days: int, tau_curr: float, spot_tc_pct: float,
) -> float:
    """Compute daily delta hedge PnL including spot move, carry, and rebalance cost."""
    h_spot = -prev_h_delta * ((st - s_prev) / s0) * 100.0
    h_carry = -prev_h_delta * ((rft - rdt) / 252.0) * 100.0
    h_rebal = (abs(prev_h_delta) if d == 1 else 0.0) + abs(d_curr - prev_h_delta)
    if d == n_days and tau_curr <= 0.0:
        h_rebal += abs(d_curr)
    return h_spot + h_carry - (h_rebal * spot_tc_pct)


def _simulate_cohort_slice(
    t_start: int, t_end: int, horizon: int, tau_0: float, struct: OptionStructure,
    dir_mult: float, is_hedged: bool, spot: pd.Series, rd: pd.Series, rf: pd.Series,
    v_dict: dict[str, pd.Series], opt_tc_pts: float, spot_tc_pct: float, regimes: pd.Series,
    signal_regime: str | None = None,
) -> tuple[dict[str, Any], list[float]]:
    """Simulate one fixed-holding option cohort slice between t_start and t_end."""
    strikes, w_eff, s0, atm0, v_init, d_init, open_tc, _ = _init_cohort_state(
        t_start, tau_0, struct, dir_mult, spot, rd, rf, v_dict, opt_tc_pts
    )
    v_prev, prev_h_delta = v_init, d_init
    tot_hedge_pnl, day_pnls = 0.0, []
    n_days = t_end - t_start

    for d in range(1, n_days + 1):
        t_curr = t_start + d
        is_expiry = (d == n_days and d == horizon)
        tau_curr = 0.0 if is_expiry else max(0.0, tau_0 * (horizon - d) / horizon)
        v_curr, d_curr, close_tc, st, rdt, rft = _reprice_structure_bar(
            t_curr, tau_curr, s0, struct, strikes, w_eff, spot, rd, rf, v_dict, opt_tc_pts, d == n_days
        )
        opt_pnl = v_curr - v_prev
        day_tc = (open_tc if d == 1 else 0.0) + (close_tc if d == n_days else 0.0)
        h_pnl = 0.0
        if is_hedged:
            s_prev = float(spot.iloc[t_curr - 1])
            h_pnl = _compute_day_hedge(st, s_prev, s0, rft, rdt, d_curr, prev_h_delta, d, n_days, tau_curr, spot_tc_pct)
            tot_hedge_pnl += h_pnl

        day_pnls.append(opt_pnl + h_pnl - day_tc)
        v_prev, prev_h_delta = v_curr, d_curr

    gross_pnl = v_prev - v_init
    net_pnl = sum(day_pnls)
    strike_tuples = [(leg.is_call, k) for leg, k in zip(struct.legs, strikes)]
    rec = {
        "entry_date": spot.index[t_start], "expiry_date": spot.index[t_end],
        "entry_spot": s0, "expiry_spot": float(spot.iloc[t_end]),
        "locked_strikes": _format_locked_strikes(strike_tuples),
        "entry_vol": atm0 * 100.0,
        "entry_regime": signal_regime if signal_regime is not None else str(regimes.iloc[t_start]),
        "gross_pnl": gross_pnl, "carry_theta_pnl": abs(v_init) * (-1.0 if dir_mult > 0 else 1.0),
        "hedge_pnl": tot_hedge_pnl, "tc_cost": gross_pnl + tot_hedge_pnl - net_pnl,
        "net_pnl": net_pnl,
    }
    return rec, day_pnls


def simulate_option_cohort(
    struct: OptionStructure, direction: str, hedge_mode: str, strike_mode: str,
    horizon: int, tau_0: float, roll_days: int | None, spot: pd.Series,
    rd: pd.Series, rf: pd.Series, v_dict: dict[str, pd.Series], config: MatrixConfig,
    regimes: pd.Series, gate_signal: pd.Series | None, pair: str = "EURUSD",
) -> tuple[pd.Series, pd.DataFrame]:
    """Simulate daily returns and trade ledger across the full series with T+lag entry."""
    n_bars = len(spot)
    lag = int(getattr(config, "execution_lag_bars", 1))
    daily_pnl = pd.Series(0.0, index=spot.index, dtype=float)
    trades: list[dict[str, Any]] = []
    dir_mult = 1.0 if direction == "Long" else -1.0
    is_hedged = (hedge_mode == "Delta-Hedged")
    opt_tc = float(config.option_tc_vol_pts)
    target_pair = pair or (config.fx_pairs[0] if config.fx_pairs else "EURUSD")
    spot_tc = _resolve_tc_pct(target_pair, False, config)

    is_floating = (roll_days is not None and roll_days < horizon)
    slice_len = roll_days if is_floating else horizon
    is_over = (config.sampling_mode == "overlapping")
    step = 1 if is_over else slice_len
    weight = (1.0 / horizon) if is_over else 1.0

    for t0 in range(0, max(0, n_bars - slice_len - lag), step):
        if config.entry_mode == "signal" and gate_signal is not None:
            if not _is_signal_allowed(dir_mult, float(gate_signal.iloc[t0]), config.signal_threshold):
                continue
        t_en = t0 + lag
        rec, day_pnls = _simulate_cohort_slice(
            t_en, t_en + slice_len, horizon, tau_0, struct, dir_mult, is_hedged,
            spot, rd, rf, v_dict, opt_tc, spot_tc, regimes, signal_regime=str(regimes.iloc[t0]),
        )
        trades.append(rec)
        for idx_step, pnl_val in enumerate(day_pnls, start=1):
            daily_pnl.iloc[t_en + idx_step] += weight * pnl_val

    return daily_pnl, pd.DataFrame(trades)


def _eval_single_dnt_trade(
    t_entry: int, corridor: float, direction: str, horizon: int, tau_0: float,
    spot: pd.Series, high: pd.Series, low: pd.Series, rd: pd.Series, rf: pd.Series,
    v_dict: dict[str, pd.Series], regimes: pd.Series, signal_regime: str | None = None,
) -> tuple[dict[str, Any], float, int]:
    """Evaluate barrier first-passage and fair pricing for one DNT cohort."""
    s0 = float(spot.iloc[t_entry])
    lb, ub = s0 * (1.0 - corridor), s0 * (1.0 + corridor)
    atm = float(v_dict["ATM"].iloc[t_entry]) / 100.0
    r_d = float(rd.iloc[t_entry]) if rd is not None and not rd.empty else 0.0
    r_f = float(rf.iloc[t_entry]) if rf is not None and not rf.empty else 0.0
    ql_fair = compute_ql_dnt_fair_value(s0, lb, ub, atm, tau_0, r_d, r_f) * 100.0

    ko_step, survived = horizon, True
    for d in range(1, horizon + 1):
        if float(high.iloc[t_entry + d]) >= ub or float(low.iloc[t_entry + d]) <= lb:
            ko_step, survived = d, False
            break

    payoff = 100.0 if survived else 0.0
    gross_pnl = (payoff - ql_fair) if direction == "Long" else (ql_fair - payoff)
    rec = {
        "entry_date": spot.index[t_entry], "expiry_date": spot.index[t_entry + ko_step],
        "entry_spot": s0, "expiry_spot": float(spot.iloc[t_entry + ko_step]),
        "locked_strikes": f"L:{lb:.4f} U:{ub:.4f}", "entry_vol": atm * 100.0,
        "entry_regime": signal_regime if signal_regime is not None else str(regimes.iloc[t_entry]),
        "gross_pnl": gross_pnl,
        "carry_theta_pnl": ql_fair if direction == "Short" else -ql_fair,
        "hedge_pnl": 0.0, "tc_cost": 0.0, "net_pnl": gross_pnl,
    }
    return rec, gross_pnl, ko_step


def _simulate_dnt_strategy(
    corridor: float, direction: str, horizon: int, tau_0: float,
    spot: pd.Series, high: pd.Series, low: pd.Series, rd: pd.Series,
    rf: pd.Series, v_dict: dict[str, pd.Series], config: MatrixConfig,
    regimes: pd.Series, gate_signal: pd.Series | None,
) -> tuple[pd.Series, pd.DataFrame]:
    """Simulate Double No-Touch (DNT) barrier trades with T+lag entry."""
    n_bars = len(spot)
    lag = int(getattr(config, "execution_lag_bars", 1))
    daily_pnl = pd.Series(0.0, index=spot.index, dtype=float)
    trades: list[dict[str, Any]] = []
    dir_mult = 1.0 if direction == "Long" else -1.0
    is_over = (config.sampling_mode == "overlapping")
    step = 1 if is_over else horizon
    weight = (1.0 / horizon) if is_over else 1.0

    for t0 in range(0, max(0, n_bars - horizon - lag), step):
        if config.entry_mode == "signal" and gate_signal is not None:
            if not _is_signal_allowed(dir_mult, float(gate_signal.iloc[t0]), config.signal_threshold):
                continue
        t_en = t0 + lag
        rec, gross_pnl, ko_step = _eval_single_dnt_trade(
            t_en, corridor, direction, horizon, tau_0, spot, high, low, rd, rf,
            v_dict, regimes, signal_regime=str(regimes.iloc[t0]),
        )
        trades.append(rec)
        daily_pnl.iloc[t_en + ko_step] += weight * gross_pnl

    return daily_pnl, pd.DataFrame(trades)


def _build_unavailable_artifacts(
    pair: str, strat_name: str, strat_dir: str, moneyness: str,
    strike_mode: str, hedge_mode: str, window: str, config: MatrixConfig, provenance: str,
) -> tuple[StrategyWindowRow, StrategyDetail]:
    """Build an UNAVAILABLE StrategyWindowRow and empty StrategyDetail."""
    row_id = f"FX_Opt_{pair}_{strat_name}_{strat_dir}_{strike_mode}_{hedge_mode}_{window}_{config.sampling_mode}_{config.entry_mode}".replace(" ", "_")
    row = StrategyWindowRow(
        row_id=row_id, asset_class="FX Options", instrument=pair, strategy=strat_name,
        direction=strat_dir, moneyness=moneyness, strike_mode=strike_mode, hedge_mode=hedge_mode,
        window=window, entry_mode=config.entry_mode, sampling_mode=config.sampling_mode,
        native_unit="% notional", data_status="UNAVAILABLE", data_provenance=provenance,
    )
    return row, StrategyDetail(row_id=row_id)


def _evaluate_option_item(
    struct: OptionStructure, strat_dir: str, hedge_label: str, strike_label: str,
    window: str, pair_ds: FXPairDataset, spot: pd.Series, rd: pd.Series, rf: pd.Series,
    v_dict: dict[str, pd.Series], regimes: pd.Series, config: MatrixConfig,
    roll_days: int | None, gate_signal: pd.Series | None, n_trials: int,
) -> tuple[StrategyWindowRow, StrategyDetail]:
    """Evaluate one option structure on one window and return row and detail artifacts."""
    h_bars, tau_0 = HORIZON_SPECS[window]
    daily_pnl, trades_df = simulate_option_cohort(
        struct, strat_dir, hedge_label, strike_label, h_bars, tau_0, roll_days,
        spot, rd, rf, v_dict, config, regimes, gate_signal, pair=pair_ds.pair
    )
    row_id = (
        f"FX_Opt_{pair_ds.pair}_{struct.name}_{strat_dir}_{strike_label}_{hedge_label}_"
        f"{window}_{config.sampling_mode}_{config.entry_mode}"
    ).replace(" ", "_")
    identity = {
        "row_id": row_id, "asset_class": "FX Options", "instrument": pair_ds.pair,
        "strategy": struct.name, "direction": strat_dir, "moneyness": struct.moneyness,
        "strike_mode": strike_label, "hedge_mode": hedge_label, "window": window,
        "entry_mode": config.entry_mode, "sampling_mode": config.sampling_mode,
        "data_status": pair_ds.data_status,
    }
    return build_strategy_window_row(
        identity, daily_pnl, trades_df, target_vol=config.target_vol,
        n_trials=n_trials, native_unit="% notional", data_provenance=pair_ds.data_provenance,
    )


def _evaluate_dnt_item(
    corridor: float, strat_dir: str, window: str, pair_ds: FXPairDataset,
    spot: pd.Series, high: pd.Series, low: pd.Series, rd: pd.Series, rf: pd.Series,
    v_dict: dict[str, pd.Series], regimes: pd.Series, config: MatrixConfig,
    gate_signal: pd.Series | None, n_trials: int,
) -> tuple[StrategyWindowRow, StrategyDetail]:
    """Evaluate one DNT corridor on one window and return row and detail artifacts."""
    h_bars, tau_0 = HORIZON_SPECS[window]
    daily_pnl, trades_df = _simulate_dnt_strategy(
        corridor, strat_dir, h_bars, tau_0, spot, high, low, rd, rf, v_dict, config, regimes, gate_signal
    )
    strat_name = f"DNT ±{corridor * 100:.1f}%"
    row_id = f"FX_Opt_{pair_ds.pair}_{strat_name}_{strat_dir}_Barrier_Unhedged_{window}_{config.sampling_mode}_{config.entry_mode}".replace(" ", "_")
    identity = {
        "row_id": row_id, "asset_class": "FX Options", "instrument": pair_ds.pair,
        "strategy": strat_name, "direction": strat_dir, "moneyness": f"±{corridor * 100:.1f}%",
        "strike_mode": "Barrier", "hedge_mode": "Unhedged", "window": window,
        "entry_mode": config.entry_mode, "sampling_mode": config.sampling_mode,
        "data_status": pair_ds.data_status,
    }
    return build_strategy_window_row(
        identity, daily_pnl, trades_df, target_vol=config.target_vol,
        n_trials=n_trials, native_unit="% notional", data_provenance=pair_ds.data_provenance,
    )


def _emit_unavailable_window(
    pair_ds: FXPairDataset, structs: list[OptionStructure], hedge_modes: Sequence[str],
    strike_label: str, window: str, config: MatrixConfig, prov: str,
    rows: list[StrategyWindowRow], details: dict[str, StrategyDetail],
) -> None:
    """Populate UNAVAILABLE rows and details when data prerequisites fail."""
    for struct in structs:
        for strat_dir in ("Long", "Short"):
            for hm in hedge_modes:
                r, d = _build_unavailable_artifacts(
                    pair_ds.pair, struct.name, strat_dir, struct.moneyness, strike_label, hm, window, config, prov
                )
                rows.append(r)
                details[r.row_id] = d

    if config.include_dnt:
        for corridor in config.dnt_corridors:
            strat_name = f"DNT ±{corridor * 100:.1f}%"
            m_lbl = f"±{corridor * 100:.1f}%"
            for strat_dir in ("Long", "Short"):
                r, d = _build_unavailable_artifacts(
                    pair_ds.pair, strat_name, strat_dir, m_lbl, "Barrier", "Unhedged", window, config, prov
                )
                rows.append(r)
                details[r.row_id] = d


def _align_opt_array(ser: pd.Series | None, idx: pd.Index, scale: float = 1.0, default: float = 0.0) -> np.ndarray:
    """Align a series to idx as a 1D float NumPy array with finite fallback."""
    if ser is None or ser.dropna().empty:
        return np.full(len(idx), default, dtype=float)
    return pd.to_numeric(ser, errors="coerce").reindex(idx).ffill().fillna(default).to_numpy(dtype=float) * scale


def _build_tau_grid(slice_len: int, h_bars: int, tau_0: float) -> np.ndarray:
    """Build remaining time-to-maturity grid across cohort holding offsets."""
    offsets = np.arange(0, slice_len + 1, dtype=int)
    tau_vec = np.array([tau_0 * (h_bars - int(d)) / h_bars for d in offsets], dtype=float)
    if slice_len == h_bars:
        tau_vec[-1] = 0.0
    else:
        tau_vec = np.maximum(0.0, tau_vec)
    return tau_vec


def _solve_and_reprice_leg(
    key: tuple[bool, float | None, float | None], tau_0: float, tau_mat: np.ndarray,
    t_en: np.ndarray, t_mat: np.ndarray, spot_arr: np.ndarray, rd_arr: np.ndarray,
    rf_arr: np.ndarray, atm_arr: np.ndarray, rr25_arr: np.ndarray, bf25_arr: np.ndarray,
    rr10_arr: np.ndarray | None, bf10_arr: np.ndarray | None, zero_expiry: bool,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Solve entry strikes and compute vectorized MTM price/delta/vega grids for one leg."""
    is_call, target_delta, pct_otm = key
    s_0, rd_0, rf_0 = spot_arr[t_en], rd_arr[t_en], rf_arr[t_en]
    if target_delta is not None:
        strikes = solve_strike_from_delta(
            s_0, tau_0, rd_0, rf_0, atm_arr[t_en], rr25_arr[t_en], bf25_arr[t_en],
            target_delta, is_call, rr10_arr[t_en] if rr10_arr is not None else None,
            bf10_arr[t_en] if bf10_arr is not None else None,
        )
    else:
        otm = pct_otm if pct_otm is not None else 0.0
        fwd_0 = s_0 * np.exp((rd_0 - rf_0) * tau_0)
        strikes = fwd_0 * (1.0 + otm) if is_call else fwd_0 * (1.0 - otm)

    res = reprice_fixed_strike_mtm(
        spot_arr[t_mat], strikes[:, None], tau_mat, rd_arr[t_mat], rf_arr[t_mat],
        atm_arr[t_mat], rr25_arr[t_mat], bf25_arr[t_mat], is_call,
        rr10_arr[t_mat] if rr10_arr is not None else None,
        bf10_arr[t_mat] if bf10_arr is not None else None,
    )
    px_mat, dl_mat, vg_mat = res["price"], res["delta"], res["vega"]
    if zero_expiry:
        dl_mat, vg_mat = dl_mat.copy(), vg_mat.copy()
        dl_mat[:, -1] = 0.0
        vg_mat[:, -1] = 0.0
    return strikes, px_mat, dl_mat, vg_mat


def _precompute_leg_tables(
    structs: list[OptionStructure], t_en_all: np.ndarray, slice_len: int, h_bars: int, tau_0: float,
    spot_arr: np.ndarray, rd_arr: np.ndarray, rf_arr: np.ndarray, atm_arr: np.ndarray,
    rr25_arr: np.ndarray, bf25_arr: np.ndarray, rr10_arr: np.ndarray | None, bf10_arr: np.ndarray | None,
) -> dict[tuple[bool, float | None, float | None], tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]]:
    """Precompute entry strikes and full cohort (M, L) price/delta/vega grids per unique OptionLeg."""
    if len(t_en_all) == 0:
        return {}
    offsets = np.arange(0, slice_len + 1, dtype=int)
    t_mat = t_en_all[:, None] + offsets[None, :]
    tau_vec = _build_tau_grid(slice_len, h_bars, tau_0)
    tau_mat = np.broadcast_to(tau_vec[None, :], t_mat.shape)
    zero_exp = bool(tau_vec[-1] <= 0.0)
    unique_legs = {(leg.is_call, leg.target_delta, leg.pct_otm) for st in structs for leg in st.legs}
    return {
        key: _solve_and_reprice_leg(
            key, tau_0, tau_mat, t_en_all, t_mat, spot_arr, rd_arr, rf_arr,
            atm_arr, rr25_arr, bf25_arr, rr10_arr, bf10_arr, zero_exp,
        )
        for key in unique_legs
    }


def _accumulate_cached_legs(
    struct: OptionStructure, idx_m: np.ndarray, t_en_act: np.ndarray, slice_len: int,
    h_bars: int, dir_mult: float, opt_tc: float, spot_arr: np.ndarray,
    leg_cache: dict[tuple[bool, float | None, float | None], tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]],
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, list[tuple[bool, np.ndarray]]]:
    """Sum cached leg MTM values, deltas, and TCs for active cohorts."""
    s0_act = spot_arr[t_en_act]
    s0_col = s0_act[:, None]
    n_act = len(t_en_act)
    v_mat = np.zeros((n_act, slice_len + 1), dtype=float)
    d_mat = np.zeros((n_act, slice_len + 1), dtype=float)
    open_tc = np.zeros(n_act, dtype=float)
    close_tc = np.zeros(n_act, dtype=float)
    leg_strikes: list[tuple[bool, np.ndarray]] = []
    for leg in struct.legs:
        strikes_all, px_all, dl_all, vg_all = leg_cache[(leg.is_call, leg.target_delta, leg.pct_otm)]
        w = leg.weight * dir_mult
        v_mat += w * (px_all[idx_m] / s0_col) * 100.0
        d_mat += w * dl_all[idx_m]
        open_tc += abs(w) * (vg_all[idx_m, 0] / s0_act) * opt_tc
        if slice_len < h_bars:
            close_tc += abs(w) * (vg_all[idx_m, -1] / s0_act) * opt_tc
        leg_strikes.append((leg.is_call, strikes_all[idx_m]))
    return v_mat, d_mat, open_tc, close_tc, leg_strikes


def _compute_cached_hedge(
    d_mat: np.ndarray, t_mat: np.ndarray, s0_col: np.ndarray, spot_arr: np.ndarray,
    rd_arr: np.ndarray, rf_arr: np.ndarray, spot_tc: float,
) -> tuple[np.ndarray, np.ndarray]:
    """Compute vectorized daily delta-hedge PnL and total per-trade hedge PnL."""
    prev_h, curr_d = d_mat[:, :-1], d_mat[:, 1:]
    h_spot = -prev_h * ((spot_arr[t_mat[:, 1:]] - spot_arr[t_mat[:, :-1]]) / s0_col) * 100.0
    h_carry = -prev_h * ((rf_arr[t_mat[:, 1:]] - rd_arr[t_mat[:, 1:]]) / 252.0) * 100.0
    h_rebal = np.abs(curr_d - prev_h)
    h_rebal[:, 0] += np.abs(prev_h[:, 0])
    h_pnl = h_spot + h_carry - (h_rebal * spot_tc)
    return h_pnl, np.sum(h_pnl, axis=1)


def _build_cached_trade_df(
    dates_idx: pd.Index, t0_act: np.ndarray, t_en_act: np.ndarray, t1_act: np.ndarray,
    spot_arr: np.ndarray, atm_arr: np.ndarray, reg_arr: np.ndarray, v_mat: np.ndarray,
    tot_hedge_arr: np.ndarray, day_pnls: np.ndarray, dir_mult: float,
    leg_strikes: list[tuple[bool, np.ndarray]],
) -> pd.DataFrame:
    """Assemble trade ledger DataFrame for vectorized cached option evaluation."""
    gross_arr = v_mat[:, -1] - v_mat[:, 0]
    net_arr = np.sum(day_pnls, axis=1)
    ordered = [item for item in leg_strikes if not item[0]] + [item for item in leg_strikes if item[0]]
    if ordered:
        tokens = [[f"{'C' if isc else 'P'}:{k:.4f}" for k in k_arr.tolist()] for isc, k_arr in ordered]
        strike_strs = [" ".join(parts) for parts in zip(*tokens)]
    else:
        strike_strs = ["None"] * len(t_en_act)
    return pd.DataFrame({
        "entry_date": dates_idx[t_en_act], "expiry_date": dates_idx[t1_act],
        "entry_spot": spot_arr[t_en_act], "expiry_spot": spot_arr[t1_act],
        "locked_strikes": strike_strs, "entry_vol": atm_arr[t_en_act] * 100.0,
        "entry_regime": reg_arr[t0_act], "gross_pnl": gross_arr,
        "carry_theta_pnl": np.abs(v_mat[:, 0]) * (-1.0 if dir_mult > 0 else 1.0),
        "hedge_pnl": tot_hedge_arr, "tc_cost": gross_arr + tot_hedge_arr - net_arr, "net_pnl": net_arr,
    })


def _eval_struct_from_cache(
    struct: OptionStructure, strat_dir: str, hedge_label: str, strike_label: str,
    window: str, h_bars: int, slice_len: int, weight: float, t0_all: np.ndarray,
    t_en_all: np.ndarray, active_mask: np.ndarray,
    leg_cache: dict[tuple[bool, float | None, float | None], tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]],
    spot: pd.Series, spot_arr: np.ndarray, rd_arr: np.ndarray, rf_arr: np.ndarray,
    atm_arr: np.ndarray, reg_arr: np.ndarray, opt_tc: float, spot_tc: float,
    pair_ds: FXPairDataset, config: MatrixConfig, n_trials: int,
) -> tuple[StrategyWindowRow, StrategyDetail]:
    """Evaluate one option structure rapidly using precomputed vectorized leg grids."""
    daily_pnl_arr = np.zeros(len(spot_arr), dtype=float)
    dir_mult = 1.0 if strat_dir == "Long" else -1.0
    idx_m = np.flatnonzero(active_mask)
    trades_df = pd.DataFrame()
    if len(idx_m) > 0:
        t0_act, t_en_act = t0_all[idx_m], t_en_all[idx_m]
        t1_act = t_en_act + slice_len
        t_mat = t_en_act[:, None] + np.arange(0, slice_len + 1, dtype=int)[None, :]
        v_mat, d_mat, open_tc, close_tc, leg_strikes = _accumulate_cached_legs(
            struct, idx_m, t_en_act, slice_len, h_bars, dir_mult, opt_tc, spot_arr, leg_cache
        )
        day_tc = np.zeros((len(t_en_act), slice_len), dtype=float)
        day_tc[:, 0] += open_tc
        day_tc[:, -1] += close_tc
        if hedge_label == "Delta-Hedged":
            h_pnl, tot_hedge_arr = _compute_cached_hedge(d_mat, t_mat, spot_arr[t_en_act][:, None], spot_arr, rd_arr, rf_arr, spot_tc)
        else:
            h_pnl, tot_hedge_arr = 0.0, np.zeros(len(t_en_act), dtype=float)
        day_pnls = (v_mat[:, 1:] - v_mat[:, :-1]) + h_pnl - day_tc
        np.add.at(daily_pnl_arr, t_mat[:, 1:], weight * day_pnls)
        trades_df = _build_cached_trade_df(
            spot.index, t0_act, t_en_act, t1_act, spot_arr, atm_arr, reg_arr, v_mat,
            tot_hedge_arr, day_pnls, dir_mult, leg_strikes,
        )

    row_id = f"FX_Opt_{pair_ds.pair}_{struct.name}_{strat_dir}_{strike_label}_{hedge_label}_{window}_{config.sampling_mode}_{config.entry_mode}".replace(" ", "_")
    identity = {
        "row_id": row_id, "asset_class": "FX Options", "instrument": pair_ds.pair,
        "strategy": struct.name, "direction": strat_dir, "moneyness": struct.moneyness,
        "strike_mode": strike_label, "hedge_mode": hedge_label, "window": window,
        "entry_mode": config.entry_mode, "sampling_mode": config.sampling_mode, "data_status": pair_ds.data_status,
    }
    return build_strategy_window_row(
        identity, pd.Series(daily_pnl_arr, index=spot.index, dtype=float), trades_df,
        target_vol=config.target_vol, n_trials=n_trials, native_unit="% notional", data_provenance=pair_ds.data_provenance,
    )


def _evaluate_dnt_window(
    window: str, h_bars: int, tau_0: float, is_over: bool, is_floating: bool,
    pair_ds: FXPairDataset, spot: pd.Series, high: pd.Series, low: pd.Series,
    spot_arr: np.ndarray, rd_arr: np.ndarray, rf_arr: np.ndarray, atm_arr: np.ndarray,
    reg_arr: np.ndarray, gate_sig: pd.Series | None, config: MatrixConfig, n_trials: int,
    dnt_prov: str, rows: list[StrategyWindowRow], details: dict[str, StrategyDetail],
) -> None:
    """Evaluate all configured DNT barrier corridors for one valid horizon window."""
    lag = int(getattr(config, "execution_lag_bars", 1))
    dnt_step = 1 if is_over else h_bars
    dnt_t0_all = np.arange(0, max(0, len(spot) - h_bars - lag), dnt_step, dtype=int)
    dnt_en_all = dnt_t0_all + lag
    high_arr, low_arr = high.to_numpy(dtype=float), low.to_numpy(dtype=float)
    dnt_weight = (1.0 / h_bars) if is_over else 1.0
    gv_all = gate_sig.reindex(spot.index).to_numpy(dtype=float)[dnt_t0_all] if (config.entry_mode == "signal" and gate_sig is not None and len(dnt_t0_all) > 0) else None

    for corridor in config.dnt_corridors:
        ql_fairs, ko_steps = _precompute_dnt_corridor(
            corridor, h_bars, tau_0, dnt_en_all, spot_arr, high_arr, low_arr, rd_arr, rf_arr, atm_arr
        )
        for strat_dir in ("Long", "Short"):
            d_mask = np.ones(len(dnt_t0_all), dtype=bool) if gv_all is None else (
                np.isfinite(gv_all) & (gv_all > config.signal_threshold if strat_dir == "Long" else gv_all < -config.signal_threshold)
            )
            r, d = _build_dnt_dir_row(
                corridor, strat_dir, window, h_bars, dnt_weight, dnt_t0_all, dnt_en_all, d_mask,
                ql_fairs, ko_steps, spot, spot_arr, high_arr, low_arr, atm_arr, reg_arr,
                pair_ds, config, n_trials, dnt_prov,
            )
            rows.append(r)
            details[r.row_id] = d


def _precompute_dnt_corridor(
    corridor: float, h_bars: int, tau_0: float, dnt_en_all: np.ndarray,
    spot_arr: np.ndarray, high_arr: np.ndarray, low_arr: np.ndarray,
    rd_arr: np.ndarray, rf_arr: np.ndarray, atm_arr: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Compute QuantLib fair value and barrier knockout step for each DNT cohort."""
    ql_fairs = np.empty(len(dnt_en_all), dtype=float)
    ko_steps = np.full(len(dnt_en_all), h_bars, dtype=int)
    for idx_k, t_en_i in enumerate(dnt_en_all):
        t_en = int(t_en_i)
        s0 = float(spot_arr[t_en])
        lb, ub = s0 * (1.0 - corridor), s0 * (1.0 + corridor)
        ql_fairs[idx_k] = compute_ql_dnt_fair_value(
            s0, lb, ub, float(atm_arr[t_en]), tau_0, float(rd_arr[t_en]), float(rf_arr[t_en])
        ) * 100.0
        breach = np.flatnonzero((high_arr[t_en + 1 : t_en + h_bars + 1] >= ub) | (low_arr[t_en + 1 : t_en + h_bars + 1] <= lb))
        if len(breach) > 0:
            ko_steps[idx_k] = int(breach[0]) + 1
    return ql_fairs, ko_steps


def _build_dnt_dir_row(
    corridor: float, strat_dir: str, window: str, h_bars: int, dnt_weight: float,
    dnt_t0_all: np.ndarray, dnt_en_all: np.ndarray, d_mask: np.ndarray,
    ql_fairs: np.ndarray, ko_steps: np.ndarray, spot: pd.Series, spot_arr: np.ndarray,
    high_arr: np.ndarray, low_arr: np.ndarray, atm_arr: np.ndarray, reg_arr: np.ndarray,
    pair_ds: FXPairDataset, config: MatrixConfig, n_trials: int, dnt_prov: str,
) -> tuple[StrategyWindowRow, StrategyDetail]:
    """Simulate one DNT direction from precomputed KO steps and build row + detail."""
    dnt_pnl_arr = np.zeros(len(spot_arr), dtype=float)
    dnt_trades: list[dict[str, Any]] = []
    for idx_k in np.flatnonzero(d_mask):
        t0, t_en = int(dnt_t0_all[idx_k]), int(dnt_en_all[idx_k])
        s0 = float(spot_arr[t_en])
        lb, ub = s0 * (1.0 - corridor), s0 * (1.0 + corridor)
        ko_step = int(ko_steps[idx_k])
        survived = (ko_step == h_bars) and not ((high_arr[t_en + h_bars] >= ub) or (low_arr[t_en + h_bars] <= lb))
        ql_fair = float(ql_fairs[idx_k])
        gross_pnl = ((100.0 if survived else 0.0) - ql_fair) if strat_dir == "Long" else (ql_fair - (100.0 if survived else 0.0))
        dnt_pnl_arr[t_en + ko_step] += dnt_weight * gross_pnl
        dnt_trades.append({
            "entry_date": spot.index[t_en], "expiry_date": spot.index[t_en + ko_step],
            "entry_spot": s0, "expiry_spot": float(spot_arr[t_en + ko_step]),
            "locked_strikes": f"L:{lb:.4f} U:{ub:.4f}", "entry_vol": float(atm_arr[t_en]) * 100.0,
            "entry_regime": str(reg_arr[t0]), "gross_pnl": gross_pnl,
            "carry_theta_pnl": ql_fair if strat_dir == "Short" else -ql_fair,
            "hedge_pnl": 0.0, "tc_cost": 0.0, "net_pnl": gross_pnl,
        })
    strat_name = f"DNT ±{corridor * 100:.1f}%"
    row_id = f"FX_Opt_{pair_ds.pair}_{strat_name}_{strat_dir}_Barrier_Unhedged_{window}_{config.sampling_mode}_{config.entry_mode}".replace(" ", "_")
    identity = {
        "row_id": row_id, "asset_class": "FX Options", "instrument": pair_ds.pair,
        "strategy": strat_name, "direction": strat_dir, "moneyness": f"±{corridor * 100:.1f}%",
        "strike_mode": "Barrier", "hedge_mode": "Unhedged", "window": window,
        "entry_mode": config.entry_mode, "sampling_mode": config.sampling_mode, "data_status": pair_ds.data_status,
    }
    return build_strategy_window_row(
        identity, pd.Series(dnt_pnl_arr, index=spot.index, dtype=float), pd.DataFrame(dnt_trades),
        target_vol=config.target_vol, n_trials=n_trials, native_unit="% notional", data_provenance=dnt_prov,
    )


def _compute_window_regimes_and_signal(
    window: str, pair_ds: FXPairDataset, spot: pd.Series, config: MatrixConfig,
    regime_cache: dict[bytes, pd.Series] | None,
) -> tuple[pd.Series, pd.Series | None]:
    """Compute causal HMM regimes (cached per vol array) and optional causal gate signal."""
    vol_ser = _resolve_vol_series(pair_ds, spot, window)
    vol_key = vol_ser.to_numpy(dtype=float).tobytes()
    if regime_cache is not None and vol_key in regime_cache:
        regimes = regime_cache[vol_key]
    else:
        regimes = compute_causal_hmm_regimes(vol_ser, refit_step=63)
        if regime_cache is not None:
            regime_cache[vol_key] = regimes
    gate_sig = None
    if config.entry_mode == "signal":
        carry_ser = (pair_ds.rf - pair_ds.rd).reindex(spot.index).ffill().fillna(0.0) if pair_ds.rf is not None and pair_ds.rd is not None else pd.Series(0.0, index=spot.index)
        gate_sig = compute_causal_signal(_build_signal_series_map(spot, vol_ser, carry_ser, pair_ds, window), config.signal_name, window=20)
    return regimes, gate_sig


def _extract_opt_arrays(
    pair_ds: FXPairDataset, spot: pd.Series, w_vols: dict[str, pd.Series]
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray | None, np.ndarray | None]:
    """Extract aligned NumPy market arrays for vectorized option repricing."""
    rr10_raw, bf10_raw = w_vols.get("10R"), w_vols.get("10B")
    return (
        spot.to_numpy(dtype=float),
        _align_opt_array(pair_ds.rd, spot.index, scale=1.0, default=0.0),
        _align_opt_array(pair_ds.rf, spot.index, scale=1.0, default=0.0),
        _align_opt_array(w_vols.get("ATM"), spot.index, scale=0.01, default=0.10),
        _align_opt_array(w_vols.get("25R"), spot.index, scale=0.01, default=0.0),
        _align_opt_array(w_vols.get("25B"), spot.index, scale=0.01, default=0.0),
        pd.to_numeric(rr10_raw, errors="coerce").reindex(spot.index).to_numpy(dtype=float) * 0.01 if rr10_raw is not None and not rr10_raw.dropna().empty else None,
        pd.to_numeric(bf10_raw, errors="coerce").reindex(spot.index).to_numpy(dtype=float) * 0.01 if bf10_raw is not None and not bf10_raw.dropna().empty else None,
    )


def _run_single_window_options(
    window: str, pair_ds: FXPairDataset, spot: pd.Series, high: pd.Series, low: pd.Series,
    structs: list[OptionStructure], hedge_modes: Sequence[str], strike_label: str,
    roll_days: int | None, config: MatrixConfig, n_trials: int, dnt_prov: str,
    rows: list[StrategyWindowRow], details: dict[str, StrategyDetail],
    regime_cache: dict[bytes, pd.Series] | None = None,
) -> None:
    """Run all option structures and DNT corridors for one valid window."""
    h_bars, tau_0 = HORIZON_SPECS[window]
    regimes, gate_sig = _compute_window_regimes_and_signal(window, pair_ds, spot, config, regime_cache)
    lag = int(getattr(config, "execution_lag_bars", 1))
    is_floating, is_over = (roll_days is not None and roll_days < h_bars), (config.sampling_mode == "overlapping")
    slice_len = roll_days if is_floating else h_bars
    t0_all = np.arange(0, max(0, len(spot) - slice_len - lag), 1 if is_over else slice_len, dtype=int)
    t_en_all = t0_all + lag

    spot_arr, rd_arr, rf_arr, atm_arr, rr25_arr, bf25_arr, rr10_arr, bf10_arr = _extract_opt_arrays(
        pair_ds, spot, pair_ds.vols[window]
    )
    leg_cache = _precompute_leg_tables(
        structs, t_en_all, slice_len, h_bars, tau_0, spot_arr, rd_arr, rf_arr, atm_arr, rr25_arr, bf25_arr, rr10_arr, bf10_arr
    )
    if config.entry_mode == "signal" and gate_sig is not None and len(t0_all) > 0:
        gv = gate_sig.reindex(spot.index).to_numpy(dtype=float)[t0_all]
        long_mask, short_mask = np.isfinite(gv) & (gv > config.signal_threshold), np.isfinite(gv) & (gv < -config.signal_threshold)
    else:
        long_mask = short_mask = np.ones(len(t0_all), dtype=bool)

    reg_arr, spot_tc = regimes.astype(str).to_numpy(), _resolve_tc_pct(pair_ds.pair, False, config)
    for struct in structs:
        for strat_dir in ("Long", "Short"):
            for hm in hedge_modes:
                r, d = _eval_struct_from_cache(
                    struct, strat_dir, hm, strike_label, window, h_bars, slice_len, (1.0 / h_bars) if is_over else 1.0,
                    t0_all, t_en_all, long_mask if strat_dir == "Long" else short_mask, leg_cache,
                    spot, spot_arr, rd_arr, rf_arr, atm_arr, reg_arr, float(config.option_tc_vol_pts), spot_tc, pair_ds, config, n_trials,
                )
                rows.append(r)
                details[r.row_id] = d
    if config.include_dnt:
        _evaluate_dnt_window(window, h_bars, tau_0, is_over, is_floating, pair_ds, spot, high, low, spot_arr, rd_arr, rf_arr, atm_arr, reg_arr, gate_sig, config, n_trials, dnt_prov, rows, details)


def _resolve_dnt_ohlc_bounds(pair_ds: FXPairDataset, spot: pd.Series) -> tuple[pd.Series, pd.Series, bool]:
    """Return real OHLC high/low bounds if present, else close-only with explicit warning."""
    has_high = pair_ds.high is not None and not pair_ds.high.dropna().empty
    has_low = pair_ds.low is not None and not pair_ds.low.dropna().empty
    if has_high and has_low:
        high = pd.to_numeric(pair_ds.high, errors="coerce").reindex(spot.index).fillna(spot)
        low = pd.to_numeric(pair_ds.low, errors="coerce").reindex(spot.index).fillna(spot)
        return np.maximum(high, spot), np.minimum(low, spot), False
    logger.warning("%s: real high/low OHLC missing; falling back to close-only DNT barrier monitoring", pair_ds.pair)
    return spot.copy(), spot.copy(), True


def run_fx_option_matrix(
    pair_ds: FXPairDataset, config: MatrixConfig, n_trials: int = 1
) -> tuple[list[StrategyWindowRow], dict[str, StrategyDetail]]:
    """Run all FX option strategies and DNT corridors across configured horizons."""
    rows: list[StrategyWindowRow] = []
    details: dict[str, StrategyDetail] = {}
    spot = pair_ds.spot.dropna()
    high, low, close_only_dnt = _resolve_dnt_ohlc_bounds(pair_ds, spot)
    base_prov = pair_ds.data_provenance or ""
    dnt_prov = f"{base_prov} [Close-Only DNT]".strip() if close_only_dnt else base_prov

    structs = _build_delta_structures(config.delta_grid) if config.moneyness_mode == "delta" else _build_pct_otm_structures(config.pct_otm_grid)
    hedge_modes = ("Unhedged", "Delta-Hedged") if config.hedge_mode == "both" else (("Unhedged",) if config.hedge_mode == "unhedged" else ("Delta-Hedged",))
    regime_cache: dict[bytes, pd.Series] = {}

    for window in config.windows:
        h_bars = HORIZON_SPECS[window][0]
        w_vols = pair_ds.vols.get(window, {})
        has_atm = "ATM" in w_vols and w_vols["ATM"] is not None and not w_vols["ATM"].dropna().empty
        is_float_cand = (config.strike_mode == "floating")
        roll_days = config.floating_roll_days if (is_float_cand and config.floating_roll_days < h_bars) else None
        strike_label = f"Float-{config.floating_roll_days}D" if roll_days is not None else "Fixed"

        if pair_ds.data_status != "VALID" or len(spot) < max(20, h_bars) or not has_atm:
            prov = pair_ds.data_provenance or (f"Missing {window} ATM vol" if not has_atm else f"Insufficient history (< {max(20, h_bars)})")
            _emit_unavailable_window(pair_ds, structs, hedge_modes, strike_label, window, config, prov, rows, details)
            continue

        _run_single_window_options(
            window, pair_ds, spot, high, low, structs, hedge_modes,
            strike_label, roll_days, config, n_trials, dnt_prov, rows, details, regime_cache=regime_cache,
        )

    return rows, details
