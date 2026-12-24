"""FX Options Multi-Horizon Strategy Backtest Matrix Runner.

Evaluates fixed-strike, floating-strike roll, unhedged and daily delta-hedged
FX option structures across moneyness and horizons, plus Double No-Touch (DNT).
"""

from __future__ import annotations

import datetime as dt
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
    normalize_fx_pair,
)
from src.pricing.fx_forward_pricer import FXForwardPricer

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


def _extract_dates_array(idx: pd.Index) -> list[dt.date]:
    """Extract Python date objects aligned to idx for QuantLib evaluation dates."""
    if isinstance(idx, pd.DatetimeIndex):
        return [ts.date() for ts in idx]
    return [dt.date(2026, 1, 2)] * len(idx)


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
    t_curr: int, tau_curr: float, s0: float, is_usd_base: bool, struct: OptionStructure,
    strikes: list[float], w_eff: list[float], spot: pd.Series, rd: pd.Series,
    rf: pd.Series, v_dict: dict[str, pd.Series], opt_tc_pts: float, is_close_day: bool,
) -> tuple[float, float, float, float, float, float]:
    """Reprice all legs for one day using live st numeraire for USDXXX pairs."""
    st, rdt, rft, atmt, rr25_t, bf25_t, rr10_t, bf10_t = _get_market_state(t_curr, spot, rd, rf, v_dict)
    vtt = (atmt, rr25_t, bf25_t, rr10_t, bf10_t)
    num_t = st if is_usd_base else s0
    v_curr, d_curr, close_tc = 0.0, 0.0, 0.0
    for leg, k, w in zip(struct.legs, strikes, w_eff):
        px, dl, vg = _reprice_leg(leg.is_call, k, st, tau_curr, rdt, rft, vtt)
        v_curr += w * (px / num_t) * 100.0
        d_curr += (w * dl) if tau_curr > 0.0 else 0.0
        if is_close_day and tau_curr > 0.0:
            close_tc += abs(w) * (vg / num_t) * opt_tc_pts
    return v_curr, d_curr, close_tc, st, rdt, rft


def _reprice_structure_theta_step(
    t_prev: int, tau_curr: float, s0: float, is_usd_base: bool, struct: OptionStructure,
    strikes: list[float], w_eff: list[float], v_prev: float, spot: pd.Series,
    rd: pd.Series, rf: pd.Series, v_dict: dict[str, pd.Series],
) -> tuple[float, float, float]:
    """Compute true daily theta V(S_{t-1}, tau_t) - V(S_{t-1}, tau_{t-1}) and prev rd, rf."""
    sp, rdp, rfp, atmp, rr25p, bf25p, rr10p, bf10p = _get_market_state(t_prev, spot, rd, rf, v_dict)
    vtp = (atmp, rr25p, bf25p, rr10p, bf10p)
    num_p = sp if is_usd_base else s0
    v_tau_next = 0.0
    for leg, k, w in zip(struct.legs, strikes, w_eff):
        px, _, _ = _reprice_leg(leg.is_call, k, sp, tau_curr, rdp, rfp, vtp)
        v_tau_next += w * (px / num_p) * 100.0
    return v_tau_next - v_prev, rdp, rfp


def _compute_day_hedge(
    st: float, s_prev: float, num_curr: float, rfp: float, rdp: float, cal_days: float,
    base_basis: float, d_curr: float, prev_h_delta: float, d: int, n_days: int, spot_tc_pct: float,
) -> tuple[float, float]:
    """Compute daily delta-hedge PnL and TC (including closing unwind on every final bar)."""
    h_spot = -prev_h_delta * ((st - s_prev) / num_curr) * 100.0
    h_carry = -prev_h_delta * ((rfp - rdp) * (cal_days / base_basis)) * 100.0
    entry_turn = abs(prev_h_delta) if d == 1 else 0.0
    rebal_turn = abs(prev_h_delta) if d == n_days else abs(d_curr - prev_h_delta)
    h_tc = (entry_turn + rebal_turn) * spot_tc_pct
    return h_spot + h_carry - h_tc, h_tc


def _simulate_cohort_slice(
    t_start: int, t_end: int, horizon: int, tau_0: float, struct: OptionStructure,
    dir_mult: float, is_hedged: bool, spot: pd.Series, rd: pd.Series, rf: pd.Series,
    v_dict: dict[str, pd.Series], opt_tc_pts: float, spot_tc_pct: float, regimes: pd.Series,
    signal_regime: str | None = None, pair: str = "EURUSD",
) -> tuple[dict[str, Any], list[float]]:
    """Simulate one fixed-holding option cohort slice between t_start and t_end."""
    strikes, w_eff, s0, atm0, v_init, d_init, open_tc, _ = _init_cohort_state(
        t_start, tau_0, struct, dir_mult, spot, rd, rf, v_dict, opt_tc_pts
    )
    is_usd_base = _is_usd_base_pair(pair)
    base_basis, _ = FXForwardPricer.pair_day_count_bases(pair)
    cal_arr = _compute_cal_days(spot.index)
    v_prev, prev_h_delta, n_days = v_init, d_init, t_end - t_start
    tot_theta, tot_fund, tot_hedge, tot_tc, day_pnls = 0.0, 0.0, 0.0, open_tc, []

    for d in range(1, n_days + 1):
        t_curr = t_start + d
        tau_curr = 0.0 if (d == n_days and d == horizon) else max(0.0, tau_0 * (horizon - d) / horizon)
        theta_d, rdp, rfp = _reprice_structure_theta_step(
            t_curr - 1, tau_curr, s0, is_usd_base, struct, strikes, w_eff, v_prev, spot, rd, rf, v_dict
        )
        v_curr, d_curr, close_tc, st, _, _ = _reprice_structure_bar(
            t_curr, tau_curr, s0, is_usd_base, struct, strikes, w_eff, spot, rd, rf, v_dict, opt_tc_pts, d == n_days
        )
        cal_d = float(cal_arr[t_curr])
        fund_d = -(rfp if is_usd_base else rdp) * v_prev * (cal_d / 365.0)
        opt_tc_d = (open_tc if d == 1 else 0.0) + (close_tc if d == n_days else 0.0)
        h_pnl, h_tc = (0.0, 0.0)
        if is_hedged:
            s_prev = float(spot.iloc[t_curr - 1])
            h_pnl, h_tc = _compute_day_hedge(
                st, s_prev, st if is_usd_base else s0, rfp, rdp, cal_d, base_basis, d_curr, prev_h_delta, d, n_days, spot_tc_pct
            )
        day_pnls.append((v_curr - v_prev) + fund_d + h_pnl - opt_tc_d)
        tot_theta, tot_fund, tot_hedge, tot_tc = tot_theta + theta_d, tot_fund + fund_d, tot_hedge + h_pnl, tot_tc + (close_tc if d == n_days else 0.0) + h_tc
        v_prev, prev_h_delta = v_curr, d_curr

    gross_pnl, net_pnl = v_prev - v_init, sum(day_pnls)
    rec = {
        "entry_date": spot.index[t_start], "expiry_date": spot.index[t_end],
        "entry_spot": s0, "expiry_spot": float(spot.iloc[t_end]),
        "locked_strikes": _format_locked_strikes([(leg.is_call, k) for leg, k in zip(struct.legs, strikes)]),
        "entry_vol": atm0 * 100.0, "entry_premium_pct": v_init,
        "entry_regime": signal_regime if signal_regime is not None else str(regimes.iloc[t_start]),
        "gross_pnl": gross_pnl, "carry_theta_pnl": tot_theta + tot_fund, "theta_pnl": tot_theta,
        "funding_pnl": tot_fund, "hedge_pnl": tot_hedge, "tc_cost": tot_tc, "net_pnl": net_pnl,
    }
    return rec, day_pnls


def simulate_option_cohort(
    struct: OptionStructure, direction: str, hedge_mode: str, strike_mode: str,
    horizon: int, tau_0: float, roll_days: int | None, spot: pd.Series,
    rd: pd.Series, rf: pd.Series, v_dict: dict[str, pd.Series], config: MatrixConfig,
    regimes: pd.Series, gate_signal: pd.Series | None, pair: str = "EURUSD",
    is_em: bool = False,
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
    spot_tc = _resolve_tc_pct(target_pair, is_em, config)

    is_floating = (roll_days is not None and roll_days < horizon)
    slice_len = roll_days if is_floating else horizon
    is_over = (config.sampling_mode == "overlapping")
    step = 1 if is_over else slice_len
    weight = (1.0 / slice_len) if is_over else 1.0

    for t0 in range(0, max(0, n_bars - slice_len - lag), step):
        if config.entry_mode == "signal" and gate_signal is not None:
            if not _is_signal_allowed(dir_mult, float(gate_signal.iloc[t0]), config.signal_threshold):
                continue
        t_en = t0 + lag
        rec, day_pnls = _simulate_cohort_slice(
            t_en, t_en + slice_len, horizon, tau_0, struct, dir_mult, is_hedged,
            spot, rd, rf, v_dict, opt_tc, spot_tc, regimes,
            signal_regime=str(regimes.iloc[t0]), pair=target_pair,
        )
        trades.append(rec)
        for idx_step, pnl_val in enumerate(day_pnls, start=1):
            daily_pnl.iloc[t_en + idx_step] += weight * pnl_val

    return daily_pnl, pd.DataFrame(trades)


def _compute_dnt_entry_tc(
    s0: float, lb: float, ub: float, atm0: float, tau_0: float, rd0: float, rf0: float,
    as_of_d: dt.date, mon_mode: str, rr0: float | None, bf0: float | None,
    opt_tc: float, spot_tc: float,
) -> float:
    """Compute realistic DNT entry transaction cost from FD vega * option_tc_vol_pts."""
    if opt_tc <= 0.0:
        return 0.0
    v_hi, v_lo = min(atm0 + 0.005, 5.0), max(atm0 - 0.005, 0.005)
    p_hi = compute_ql_dnt_fair_value(
        s0, lb, ub, v_hi, tau_0, rd0, rf0, as_of_date=as_of_d, monitoring_mode=mon_mode, rr25=rr0, bf25=bf0
    ) * 100.0
    p_lo = compute_ql_dnt_fair_value(
        s0, lb, ub, v_lo, tau_0, rd0, rf0, as_of_date=as_of_d, monitoring_mode=mon_mode, rr25=rr0, bf25=bf0
    ) * 100.0
    vega_per_pt = abs(p_hi - p_lo) / max((v_hi - v_lo) * 100.0, 1e-6)
    return max(vega_per_pt * opt_tc, 0.25 * spot_tc)


def _evaluate_dnt_path(
    t_en: int, corridor: float, h_bars: int, tau_0: float, spot_arr: np.ndarray,
    high_arr: np.ndarray, low_arr: np.ndarray, rd_arr: np.ndarray, rf_arr: np.ndarray,
    atm_arr: np.ndarray, rr25_arr: np.ndarray | None, bf25_arr: np.ndarray | None,
    dates_arr: list[dt.date], mon_mode: str, opt_tc: float, spot_tc: float,
) -> tuple[float, int, float, np.ndarray]:
    """Evaluate DNT entry fair value, KO step, entry TC, and daily unsigned MTM vector."""
    s0 = float(spot_arr[t_en])
    lb, ub = s0 * (1.0 - corridor), s0 * (1.0 + corridor)
    rr0 = float(rr25_arr[t_en]) if (rr25_arr is not None and math.isfinite(rr25_arr[t_en])) else None
    bf0 = float(bf25_arr[t_en]) if (bf25_arr is not None and math.isfinite(bf25_arr[t_en])) else None
    v0 = compute_ql_dnt_fair_value(
        s0, lb, ub, float(atm_arr[t_en]), tau_0, float(rd_arr[t_en]), float(rf_arr[t_en]),
        as_of_date=dates_arr[t_en], monitoring_mode=mon_mode, rr25=rr0, bf25=bf0,
    ) * 100.0
    breach = np.flatnonzero((high_arr[t_en + 1 : t_en + h_bars + 1] >= ub) | (low_arr[t_en + 1 : t_en + h_bars + 1] <= lb))
    ko_step = int(breach[0]) + 1 if len(breach) > 0 else h_bars
    survived = len(breach) == 0
    vals = np.empty(ko_step + 1, dtype=float)
    vals[0], vals[ko_step] = v0, (100.0 if survived else 0.0)
    for d in range(1, ko_step):
        t = t_en + d
        rr_d = float(rr25_arr[t]) if (rr25_arr is not None and math.isfinite(rr25_arr[t])) else None
        bf_d = float(bf25_arr[t]) if (bf25_arr is not None and math.isfinite(bf25_arr[t])) else None
        vals[d] = compute_ql_dnt_fair_value(
            float(spot_arr[t]), lb, ub, float(atm_arr[t]), tau_0 * (h_bars - d) / h_bars,
            float(rd_arr[t]), float(rf_arr[t]), as_of_date=dates_arr[t], monitoring_mode=mon_mode, rr25=rr_d, bf25=bf_d,
        ) * 100.0
    dnt_tc = _compute_dnt_entry_tc(
        s0, lb, ub, float(atm_arr[t_en]), tau_0, float(rd_arr[t_en]), float(rf_arr[t_en]),
        dates_arr[t_en], mon_mode, rr0, bf0, opt_tc, spot_tc,
    )
    return v0, ko_step, dnt_tc, vals


def _eval_single_dnt_trade(
    t_entry: int, corridor: float, direction: str, horizon: int, tau_0: float,
    spot: pd.Series, high: pd.Series, low: pd.Series, rd: pd.Series, rf: pd.Series,
    v_dict: dict[str, pd.Series], regimes: pd.Series, signal_regime: str | None = None,
    mon_mode: str = "continuous", opt_tc: float = 0.0, spot_tc: float = 0.0,
) -> tuple[dict[str, Any], np.ndarray, int]:
    """Evaluate barrier first-passage, daily interim MTM, and TC for one DNT cohort."""
    rr25_ser, bf25_ser = v_dict.get("25R"), v_dict.get("25B")
    rr25_arr = pd.to_numeric(rr25_ser, errors="coerce").reindex(spot.index).to_numpy(dtype=float) * 0.01 if rr25_ser is not None and not rr25_ser.dropna().empty else None
    bf25_arr = pd.to_numeric(bf25_ser, errors="coerce").reindex(spot.index).to_numpy(dtype=float) * 0.01 if bf25_ser is not None and not bf25_ser.dropna().empty else None
    ql_fair, ko_step, dnt_tc, vals = _evaluate_dnt_path(
        t_entry, corridor, horizon, tau_0, spot.to_numpy(dtype=float), high.to_numpy(dtype=float), low.to_numpy(dtype=float),
        _align_opt_array(rd, spot.index), _align_opt_array(rf, spot.index), _align_opt_array(v_dict.get("ATM"), spot.index, 0.01, 0.10),
        rr25_arr, bf25_arr, _extract_dates_array(spot.index), mon_mode, opt_tc, spot_tc,
    )
    dir_mult = 1.0 if direction == "Long" else -1.0
    s0 = float(spot.iloc[t_entry])
    day_steps = dir_mult * np.diff(vals)
    day_steps[0] -= dnt_tc
    gross_pnl = dir_mult * (float(vals[-1]) - ql_fair)
    rec = {
        "entry_date": spot.index[t_entry], "expiry_date": spot.index[t_entry + ko_step],
        "entry_spot": s0, "expiry_spot": float(spot.iloc[t_entry + ko_step]),
        "locked_strikes": f"L:{s0 * (1.0 - corridor):.4f} U:{s0 * (1.0 + corridor):.4f}",
        "entry_vol": float(v_dict["ATM"].iloc[t_entry]), "entry_premium_pct": dir_mult * ql_fair,
        "entry_regime": signal_regime if signal_regime is not None else str(regimes.iloc[t_entry]),
        "gross_pnl": gross_pnl, "carry_theta_pnl": -dir_mult * ql_fair, "funding_pnl": 0.0,
        "hedge_pnl": 0.0, "tc_cost": dnt_tc, "net_pnl": gross_pnl - dnt_tc,
    }
    return rec, day_steps, ko_step


def _simulate_dnt_strategy(
    corridor: float, direction: str, horizon: int, tau_0: float,
    spot: pd.Series, high: pd.Series, low: pd.Series, rd: pd.Series,
    rf: pd.Series, v_dict: dict[str, pd.Series], config: MatrixConfig,
    regimes: pd.Series, gate_signal: pd.Series | None,
    pair: str = "EURUSD", is_em: bool = False, mon_mode: str = "continuous",
) -> tuple[pd.Series, pd.DataFrame]:
    """Simulate Double No-Touch (DNT) barrier trades with daily MTM and T+lag entry."""
    n_bars = len(spot)
    lag = int(getattr(config, "execution_lag_bars", 1))
    daily_pnl = pd.Series(0.0, index=spot.index, dtype=float)
    trades: list[dict[str, Any]] = []
    dir_mult = 1.0 if direction == "Long" else -1.0
    is_over = (config.sampling_mode == "overlapping")
    step, weight = (1 if is_over else horizon), ((1.0 / horizon) if is_over else 1.0)
    opt_tc, spot_tc = float(config.option_tc_vol_pts), _resolve_tc_pct(pair, is_em, config)

    for t0 in range(0, max(0, n_bars - horizon - lag), step):
        if config.entry_mode == "signal" and gate_signal is not None:
            if not _is_signal_allowed(dir_mult, float(gate_signal.iloc[t0]), config.signal_threshold):
                continue
        t_en = t0 + lag
        rec, day_steps, _ = _eval_single_dnt_trade(
            t_en, corridor, direction, horizon, tau_0, spot, high, low, rd, rf, v_dict,
            regimes, signal_regime=str(regimes.iloc[t0]), mon_mode=mon_mode, opt_tc=opt_tc, spot_tc=spot_tc,
        )
        trades.append(rec)
        for d_off, val in enumerate(day_steps, start=1):
            daily_pnl.iloc[t_en + d_off] += weight * float(val)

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
        spot, rd, rf, v_dict, config, regimes, gate_signal, pair=pair_ds.pair, is_em=pair_ds.is_em,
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
    gate_signal: pd.Series | None, n_trials: int, mon_mode: str = "continuous",
) -> tuple[StrategyWindowRow, StrategyDetail]:
    """Evaluate one DNT corridor on one window and return row and detail artifacts."""
    h_bars, tau_0 = HORIZON_SPECS[window]
    daily_pnl, trades_df = _simulate_dnt_strategy(
        corridor, strat_dir, h_bars, tau_0, spot, high, low, rd, rf, v_dict, config, regimes, gate_signal,
        pair=pair_ds.pair, is_em=pair_ds.is_em, mon_mode=mon_mode,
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
    """Align a series to idx as a 1D float NumPy array.

    When *default* is ``np.nan``, leading missing observations remain ``NaN`` (fail-closed)
    rather than being filled with synthetic values.
    """
    if ser is None or ser.dropna().empty:
        return np.full(len(idx), default, dtype=float)
    aligned = pd.to_numeric(ser, errors="coerce").reindex(idx).ffill().to_numpy(dtype=float) * scale
    if not math.isnan(default):
        aligned = np.where(np.isfinite(aligned), aligned, float(default))
    return aligned


def _build_tau_grid(slice_len: int, h_bars: int, tau_0: float) -> np.ndarray:
    """Build remaining time-to-maturity grid across cohort holding offsets."""
    offsets = np.arange(0, slice_len + 1, dtype=int)
    tau_vec = np.array([tau_0 * (h_bars - int(d)) / h_bars for d in offsets], dtype=float)
    if slice_len == h_bars:
        tau_vec[-1] = 0.0
    else:
        tau_vec = np.maximum(0.0, tau_vec)
    return tau_vec


def _solve_leg_strikes(
    key: tuple[bool, float | None, float | None], tau_0: float, t_en: np.ndarray,
    spot_arr: np.ndarray, rd_arr: np.ndarray, rf_arr: np.ndarray, atm_arr: np.ndarray,
    rr25_arr: np.ndarray, bf25_arr: np.ndarray, rr10_arr: np.ndarray | None, bf10_arr: np.ndarray | None,
) -> np.ndarray:
    """Solve entry strikes across all cohort entry bars for one OptionLeg."""
    is_call, target_delta, pct_otm = key
    s_0, rd_0, rf_0 = spot_arr[t_en], rd_arr[t_en], rf_arr[t_en]
    if target_delta is not None:
        return solve_strike_from_delta(
            s_0, tau_0, rd_0, rf_0, atm_arr[t_en], rr25_arr[t_en], bf25_arr[t_en],
            target_delta, is_call, rr10_arr[t_en] if rr10_arr is not None else None,
            bf10_arr[t_en] if bf10_arr is not None else None,
        )
    otm = pct_otm if pct_otm is not None else 0.0
    fwd_0 = s_0 * np.exp((rd_0 - rf_0) * tau_0)
    return fwd_0 * (1.0 + otm) if is_call else fwd_0 * (1.0 - otm)


def _solve_and_reprice_leg(
    key: tuple[bool, float | None, float | None], tau_0: float, tau_vec: np.ndarray,
    t_en: np.ndarray, t_mat: np.ndarray, spot_arr: np.ndarray, rd_arr: np.ndarray,
    rf_arr: np.ndarray, atm_arr: np.ndarray, rr25_arr: np.ndarray, bf25_arr: np.ndarray,
    rr10_arr: np.ndarray | None, bf10_arr: np.ndarray | None, zero_expiry: bool,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Solve entry strikes and compute vectorized MTM + theta price/delta/vega grids."""
    is_call = key[0]
    strikes = _solve_leg_strikes(key, tau_0, t_en, spot_arr, rd_arr, rf_arr, atm_arr, rr25_arr, bf25_arr, rr10_arr, bf10_arr)
    tau_mat = np.broadcast_to(tau_vec[None, :], t_mat.shape)
    res = reprice_fixed_strike_mtm(
        spot_arr[t_mat], strikes[:, None], tau_mat, rd_arr[t_mat], rf_arr[t_mat],
        atm_arr[t_mat], rr25_arr[t_mat], bf25_arr[t_mat], is_call,
        rr10_arr[t_mat] if rr10_arr is not None else None,
        bf10_arr[t_mat] if bf10_arr is not None else None,
    )
    t_prev_mat = t_mat[:, :-1]
    tau_next_mat = np.broadcast_to(tau_vec[1:][None, :], t_prev_mat.shape)
    res_theta = reprice_fixed_strike_mtm(
        spot_arr[t_prev_mat], strikes[:, None], tau_next_mat, rd_arr[t_prev_mat], rf_arr[t_prev_mat],
        atm_arr[t_prev_mat], rr25_arr[t_prev_mat], bf25_arr[t_prev_mat], is_call,
        rr10_arr[t_prev_mat] if rr10_arr is not None else None,
        bf10_arr[t_prev_mat] if bf10_arr is not None else None,
    )
    px_mat, dl_mat, vg_mat = res["price"], res["delta"], res["vega"]
    if zero_expiry:
        dl_mat, vg_mat = dl_mat.copy(), vg_mat.copy()
        dl_mat[:, -1] = 0.0
        vg_mat[:, -1] = 0.0
    return strikes, px_mat, dl_mat, vg_mat, res_theta["price"]


def _precompute_leg_tables(
    structs: list[OptionStructure], t_en_all: np.ndarray, slice_len: int, h_bars: int, tau_0: float,
    spot_arr: np.ndarray, rd_arr: np.ndarray, rf_arr: np.ndarray, atm_arr: np.ndarray,
    rr25_arr: np.ndarray, bf25_arr: np.ndarray, rr10_arr: np.ndarray | None, bf10_arr: np.ndarray | None,
) -> dict[tuple[bool, float | None, float | None], tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]]:
    """Precompute entry strikes and full cohort (M, L) price/delta/vega/theta grids."""
    if len(t_en_all) == 0:
        return {}
    offsets = np.arange(0, slice_len + 1, dtype=int)
    t_mat = t_en_all[:, None] + offsets[None, :]
    tau_vec = _build_tau_grid(slice_len, h_bars, tau_0)
    zero_exp = bool(tau_vec[-1] <= 0.0)
    unique_legs = {(leg.is_call, leg.target_delta, leg.pct_otm) for st in structs for leg in st.legs}
    return {
        key: _solve_and_reprice_leg(
            key, tau_0, tau_vec, t_en_all, t_mat, spot_arr, rd_arr, rf_arr,
            atm_arr, rr25_arr, bf25_arr, rr10_arr, bf10_arr, zero_exp,
        )
        for key in unique_legs
    }


def _accumulate_cached_legs(
    struct: OptionStructure, idx_m: np.ndarray, t_en_act: np.ndarray, t_mat: np.ndarray,
    slice_len: int, h_bars: int, dir_mult: float, opt_tc: float, is_usd_base: bool,
    spot_arr: np.ndarray,
    leg_cache: dict[tuple[bool, float | None, float | None], tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]],
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, list[tuple[bool, np.ndarray]]]:
    """Sum cached leg MTM values, theta steps, deltas, and TCs using live USDXXX numeraire."""
    s_mat = spot_arr[t_mat]
    num_mat = s_mat if is_usd_base else np.broadcast_to(spot_arr[t_en_act][:, None], s_mat.shape)
    num_prev = num_mat[:, :-1]
    v_mat = np.zeros((len(t_en_act), slice_len + 1), dtype=float)
    v_th_next = np.zeros((len(t_en_act), slice_len), dtype=float)
    d_mat = np.zeros((len(t_en_act), slice_len + 1), dtype=float)
    open_tc, close_tc = np.zeros(len(t_en_act), dtype=float), np.zeros(len(t_en_act), dtype=float)
    leg_strikes: list[tuple[bool, np.ndarray]] = []
    for leg in struct.legs:
        strikes_all, px_all, dl_all, vg_all, px_th_all = leg_cache[(leg.is_call, leg.target_delta, leg.pct_otm)]
        w = leg.weight * dir_mult
        v_mat += w * (px_all[idx_m] / num_mat) * 100.0
        v_th_next += w * (px_th_all[idx_m] / num_prev) * 100.0
        d_mat += w * dl_all[idx_m]
        open_tc += abs(w) * (vg_all[idx_m, 0] / num_mat[:, 0]) * opt_tc
        if slice_len < h_bars:
            close_tc += abs(w) * (vg_all[idx_m, -1] / num_mat[:, -1]) * opt_tc
        leg_strikes.append((leg.is_call, strikes_all[idx_m]))
    return v_mat, v_th_next - v_mat[:, :-1], d_mat, open_tc, close_tc, leg_strikes


def _compute_cached_hedge(
    d_mat: np.ndarray, t_mat: np.ndarray, s0_col: np.ndarray, is_usd_base: bool,
    base_basis: float, cal_arr: np.ndarray, spot_arr: np.ndarray, rd_arr: np.ndarray,
    rf_arr: np.ndarray, spot_tc: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Compute vectorized daily delta-hedge PnL, total hedge PnL, and total hedge TC."""
    prev_h, curr_d = d_mat[:, :-1], d_mat[:, 1:]
    s_curr, s_prev = spot_arr[t_mat[:, 1:]], spot_arr[t_mat[:, :-1]]
    num_curr = s_curr if is_usd_base else s0_col
    h_spot = -prev_h * ((s_curr - s_prev) / num_curr) * 100.0
    cal_mat = cal_arr[t_mat[:, 1:]]
    h_carry = -prev_h * ((rf_arr[t_mat[:, :-1]] - rd_arr[t_mat[:, :-1]]) * (cal_mat / base_basis)) * 100.0
    h_rebal = np.abs(curr_d - prev_h)
    h_rebal[:, -1] = np.abs(prev_h[:, -1])
    h_rebal[:, 0] += np.abs(prev_h[:, 0])
    h_tc = h_rebal * spot_tc
    h_pnl = h_spot + h_carry - h_tc
    return h_pnl, np.sum(h_pnl, axis=1), np.sum(h_tc, axis=1)


def _build_cached_trade_df(
    dates_idx: pd.Index, t0_act: np.ndarray, t_en_act: np.ndarray, t1_act: np.ndarray,
    spot_arr: np.ndarray, atm_arr: np.ndarray, reg_arr: np.ndarray, v_mat: np.ndarray,
    theta_arr: np.ndarray, fund_arr: np.ndarray, tot_hedge_arr: np.ndarray,
    tot_tc_arr: np.ndarray, day_pnls: np.ndarray, leg_strikes: list[tuple[bool, np.ndarray]],
) -> pd.DataFrame:
    """Assemble trade ledger DataFrame for vectorized cached option evaluation."""
    gross_arr, net_arr = v_mat[:, -1] - v_mat[:, 0], np.sum(day_pnls, axis=1)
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
        "entry_premium_pct": v_mat[:, 0], "entry_regime": reg_arr[t0_act],
        "gross_pnl": gross_arr, "carry_theta_pnl": theta_arr + fund_arr,
        "theta_pnl": theta_arr, "funding_pnl": fund_arr,
        "hedge_pnl": tot_hedge_arr, "tc_cost": tot_tc_arr, "net_pnl": net_arr,
    })


def _eval_struct_from_cache(
    struct: OptionStructure, strat_dir: str, hedge_label: str, strike_label: str,
    window: str, h_bars: int, slice_len: int, weight: float, t0_all: np.ndarray,
    t_en_all: np.ndarray, active_mask: np.ndarray,
    leg_cache: dict[tuple[bool, float | None, float | None], tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]],
    spot: pd.Series, spot_arr: np.ndarray, rd_arr: np.ndarray, rf_arr: np.ndarray,
    atm_arr: np.ndarray, reg_arr: np.ndarray, cal_arr: np.ndarray, opt_tc: float, spot_tc: float,
    pair_ds: FXPairDataset, config: MatrixConfig, n_trials: int,
) -> tuple[StrategyWindowRow, StrategyDetail]:
    """Evaluate one option structure rapidly using precomputed vectorized leg grids."""
    daily_pnl_arr = np.zeros(len(spot_arr), dtype=float)
    dir_mult = 1.0 if strat_dir == "Long" else -1.0
    is_usd_base = _is_usd_base_pair(pair_ds.pair)
    base_basis, _ = FXForwardPricer.pair_day_count_bases(pair_ds.pair)
    idx_m = np.flatnonzero(active_mask)
    trades_df = pd.DataFrame()
    if len(idx_m) > 0:
        t0_act, t_en_act = t0_all[idx_m], t_en_all[idx_m]
        t_mat = t_en_act[:, None] + np.arange(0, slice_len + 1, dtype=int)[None, :]
        v_mat, theta_mat, d_mat, open_tc, close_tc, leg_strikes = _accumulate_cached_legs(
            struct, idx_m, t_en_act, t_mat, slice_len, h_bars, dir_mult, opt_tc, is_usd_base, spot_arr, leg_cache
        )
        r_usd_arr = rf_arr if is_usd_base else rd_arr
        fund_mat = -r_usd_arr[t_mat[:, :-1]] * v_mat[:, :-1] * (cal_arr[t_mat[:, 1:]] / 365.0)
        day_tc = np.zeros((len(t_en_act), slice_len), dtype=float)
        day_tc[:, 0], day_tc[:, -1] = open_tc, day_tc[:, -1] + close_tc
        if hedge_label == "Delta-Hedged":
            h_pnl, tot_hedge_arr, tot_hedge_tc = _compute_cached_hedge(
                d_mat, t_mat, spot_arr[t_en_act][:, None], is_usd_base, base_basis, cal_arr, spot_arr, rd_arr, rf_arr, spot_tc
            )
        else:
            h_pnl, tot_hedge_arr, tot_hedge_tc = 0.0, np.zeros(len(t_en_act), dtype=float), np.zeros(len(t_en_act), dtype=float)
        day_pnls = (v_mat[:, 1:] - v_mat[:, :-1]) + fund_mat + h_pnl - day_tc
        np.add.at(daily_pnl_arr, t_mat[:, 1:], weight * day_pnls)
        trades_df = _build_cached_trade_df(
            spot.index, t0_act, t_en_act, t_en_act + slice_len, spot_arr, atm_arr, reg_arr, v_mat,
            np.sum(theta_mat, axis=1), np.sum(fund_mat, axis=1), tot_hedge_arr, open_tc + close_tc + tot_hedge_tc, day_pnls, leg_strikes,
        )
    row_id = f"FX_Opt_{pair_ds.pair}_{struct.name}_{strat_dir}_{strike_label}_{hedge_label}_{window}_{config.sampling_mode}_{config.entry_mode}".replace(" ", "_")
    identity = {
        "row_id": row_id, "asset_class": "FX Options", "instrument": pair_ds.pair, "strategy": struct.name,
        "direction": strat_dir, "moneyness": struct.moneyness, "strike_mode": strike_label, "hedge_mode": hedge_label,
        "window": window, "entry_mode": config.entry_mode, "sampling_mode": config.sampling_mode, "data_status": pair_ds.data_status,
    }
    return build_strategy_window_row(
        identity, pd.Series(daily_pnl_arr, index=spot.index, dtype=float), trades_df,
        target_vol=config.target_vol, n_trials=n_trials, native_unit="% notional", data_provenance=pair_ds.data_provenance,
    )


def _evaluate_dnt_window(
    window: str, h_bars: int, tau_0: float, is_over: bool,
    pair_ds: FXPairDataset, spot: pd.Series, high: pd.Series, low: pd.Series,
    spot_arr: np.ndarray, rd_arr: np.ndarray, rf_arr: np.ndarray, atm_arr: np.ndarray,
    rr25_arr: np.ndarray | None, bf25_arr: np.ndarray | None, reg_arr: np.ndarray,
    gate_sig: pd.Series | None, config: MatrixConfig, n_trials: int,
    dnt_prov: str, mon_mode: str, spot_tc: float,
    rows: list[StrategyWindowRow], details: dict[str, StrategyDetail],
) -> None:
    """Evaluate all configured DNT barrier corridors with daily interim MTM and TC."""
    lag = int(getattr(config, "execution_lag_bars", 1))
    dnt_t0_raw = np.arange(0, max(0, len(spot) - h_bars - lag), 1 if is_over else h_bars, dtype=int)
    dnt_en_raw = dnt_t0_raw + lag
    dnt_valid = (
        np.isfinite(atm_arr[dnt_en_raw]) & (atm_arr[dnt_en_raw] > 1e-4)
    ) if len(dnt_en_raw) > 0 else np.array([], dtype=bool)
    dnt_t0_all = dnt_t0_raw[dnt_valid]
    dnt_en_all = dnt_en_raw[dnt_valid]
    high_arr, low_arr = high.to_numpy(dtype=float), low.to_numpy(dtype=float)
    dnt_weight = (1.0 / h_bars) if is_over else 1.0
    gv_all = gate_sig.reindex(spot.index).to_numpy(dtype=float)[dnt_t0_all] if (config.entry_mode == "signal" and gate_sig is not None and len(dnt_t0_all) > 0) else None
    dates_arr = _extract_dates_array(spot.index)
    opt_tc = float(config.option_tc_vol_pts)

    for corridor in config.dnt_corridors:
        dnt_cache = _precompute_dnt_corridor(
            corridor, h_bars, tau_0, dnt_en_all, spot_arr, high_arr, low_arr,
            rd_arr, rf_arr, atm_arr, rr25_arr, bf25_arr, dates_arr, mon_mode, opt_tc, spot_tc,
        )
        for strat_dir in ("Long", "Short"):
            d_mask = np.ones(len(dnt_t0_all), dtype=bool) if gv_all is None else (
                np.isfinite(gv_all) & (gv_all > config.signal_threshold if strat_dir == "Long" else gv_all < -config.signal_threshold)
            )
            r, d = _build_dnt_dir_row(
                corridor, strat_dir, window, dnt_weight, dnt_t0_all, dnt_en_all, d_mask,
                dnt_cache, spot, spot_arr, atm_arr, reg_arr, pair_ds, config, n_trials, dnt_prov,
            )
            rows.append(r)
            details[r.row_id] = d


def _precompute_dnt_corridor(
    corridor: float, h_bars: int, tau_0: float, dnt_en_all: np.ndarray,
    spot_arr: np.ndarray, high_arr: np.ndarray, low_arr: np.ndarray,
    rd_arr: np.ndarray, rf_arr: np.ndarray, atm_arr: np.ndarray,
    rr25_arr: np.ndarray | None, bf25_arr: np.ndarray | None,
    dates_arr: list[dt.date], mon_mode: str, opt_tc: float, spot_tc: float,
) -> list[tuple[float, int, float, np.ndarray]]:
    """Precompute fair value, KO step, entry TC, and daily MTM vector per DNT cohort."""
    return [
        _evaluate_dnt_path(
            int(t_en_i), corridor, h_bars, tau_0, spot_arr, high_arr, low_arr,
            rd_arr, rf_arr, atm_arr, rr25_arr, bf25_arr, dates_arr, mon_mode, opt_tc, spot_tc,
        )
        for t_en_i in dnt_en_all
    ]


def _build_dnt_dir_row(
    corridor: float, strat_dir: str, window: str, dnt_weight: float,
    dnt_t0_all: np.ndarray, dnt_en_all: np.ndarray, d_mask: np.ndarray,
    dnt_cache: list[tuple[float, int, float, np.ndarray]], spot: pd.Series, spot_arr: np.ndarray,
    atm_arr: np.ndarray, reg_arr: np.ndarray, pair_ds: FXPairDataset,
    config: MatrixConfig, n_trials: int, dnt_prov: str,
) -> tuple[StrategyWindowRow, StrategyDetail]:
    """Simulate one DNT direction from precomputed daily MTM vectors and build row + detail."""
    dnt_pnl_arr = np.zeros(len(spot_arr), dtype=float)
    dnt_trades: list[dict[str, Any]] = []
    dir_mult = 1.0 if strat_dir == "Long" else -1.0
    for idx_k in np.flatnonzero(d_mask):
        t0, t_en = int(dnt_t0_all[idx_k]), int(dnt_en_all[idx_k])
        s0 = float(spot_arr[t_en])
        ql_fair, ko_step, dnt_tc, vals = dnt_cache[idx_k]
        day_steps = dir_mult * np.diff(vals)
        day_steps[0] -= dnt_tc
        dnt_pnl_arr[t_en + 1 : t_en + ko_step + 1] += dnt_weight * day_steps
        gross_pnl = dir_mult * (float(vals[-1]) - ql_fair)
        dnt_trades.append({
            "entry_date": spot.index[t_en], "expiry_date": spot.index[t_en + ko_step],
            "entry_spot": s0, "expiry_spot": float(spot_arr[t_en + ko_step]),
            "locked_strikes": f"L:{s0 * (1.0 - corridor):.4f} U:{s0 * (1.0 + corridor):.4f}",
            "entry_vol": float(atm_arr[t_en]) * 100.0, "entry_premium_pct": dir_mult * ql_fair,
            "entry_regime": str(reg_arr[t0]), "gross_pnl": gross_pnl,
            "carry_theta_pnl": -dir_mult * ql_fair, "funding_pnl": 0.0,
            "hedge_pnl": 0.0, "tc_cost": dnt_tc, "net_pnl": gross_pnl - dnt_tc,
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
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray | None, np.ndarray | None, bool, bool]:
    """Extract aligned NumPy market arrays and presence flags for 25D smile quotes."""
    rr10_raw, bf10_raw = w_vols.get("10R"), w_vols.get("10B")
    has_25r = "25R" in w_vols and w_vols["25R"] is not None and not w_vols["25R"].dropna().empty
    has_25b = "25B" in w_vols and w_vols["25B"] is not None and not w_vols["25B"].dropna().empty
    return (
        spot.to_numpy(dtype=float),
        _align_opt_array(pair_ds.rd, spot.index, scale=1.0, default=0.0),
        _align_opt_array(pair_ds.rf, spot.index, scale=1.0, default=0.0),
        _align_opt_array(w_vols.get("ATM"), spot.index, scale=0.01, default=np.nan),
        _align_opt_array(w_vols.get("25R"), spot.index, scale=0.01, default=0.0),
        _align_opt_array(w_vols.get("25B"), spot.index, scale=0.01, default=0.0),
        pd.to_numeric(rr10_raw, errors="coerce").reindex(spot.index).to_numpy(dtype=float) * 0.01 if rr10_raw is not None and not rr10_raw.dropna().empty else None,
        pd.to_numeric(bf10_raw, errors="coerce").reindex(spot.index).to_numpy(dtype=float) * 0.01 if bf10_raw is not None and not bf10_raw.dropna().empty else None,
        has_25r,
        has_25b,
    )


def _filter_valid_option_cohorts(
    t0_all: np.ndarray, t_en_all: np.ndarray, atm_arr: np.ndarray, slice_len: int
) -> tuple[np.ndarray, np.ndarray]:
    """Exclude cohorts with missing/non-positive ATM vol at entry or exit."""
    if len(t_en_all) == 0:
        return t0_all, t_en_all
    mask = (
        np.isfinite(atm_arr[t_en_all])
        & (atm_arr[t_en_all] > 1e-4)
        & np.isfinite(atm_arr[t_en_all + slice_len])
        & (atm_arr[t_en_all + slice_len] > 1e-4)
    )
    return t0_all[mask], t_en_all[mask]


def _run_single_window_options(
    window: str, pair_ds: FXPairDataset, spot: pd.Series, high: pd.Series, low: pd.Series,
    structs: list[OptionStructure], hedge_modes: Sequence[str], strike_label: str,
    roll_days: int | None, config: MatrixConfig, n_trials: int, dnt_prov: str,
    mon_mode: str, rows: list[StrategyWindowRow], details: dict[str, StrategyDetail],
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
    spot_arr, rd_arr, rf_arr, atm_arr, rr25_arr, bf25_arr, rr10_arr, bf10_arr, has_25r, has_25b = _extract_opt_arrays(
        pair_ds, spot, pair_ds.vols[window]
    )
    t0_all, t_en_all = _filter_valid_option_cohorts(t0_all, t_en_all, atm_arr, slice_len)
    if len(t0_all) == 0:
        prov = pair_ds.data_provenance or f"Insufficient valid {window} ATM vol observations"
        _emit_unavailable_window(pair_ds, structs, hedge_modes, strike_label, window, config, prov, rows, details)
        return
    leg_cache = _precompute_leg_tables(
        structs, t_en_all, slice_len, h_bars, tau_0, spot_arr, rd_arr, rf_arr, atm_arr, rr25_arr, bf25_arr, rr10_arr, bf10_arr
    )
    if config.entry_mode == "signal" and gate_sig is not None and len(t0_all) > 0:
        gv = gate_sig.reindex(spot.index).to_numpy(dtype=float)[t0_all]
        long_mask, short_mask = np.isfinite(gv) & (gv > config.signal_threshold), np.isfinite(gv) & (gv < -config.signal_threshold)
    else:
        long_mask = short_mask = np.ones(len(t0_all), dtype=bool)
    reg_arr, cal_arr = regimes.astype(str).to_numpy(), _compute_cal_days(spot.index)
    spot_tc, weight = _resolve_tc_pct(pair_ds.pair, pair_ds.is_em, config), (1.0 / slice_len) if is_over else 1.0
    for struct in structs:
        for strat_dir in ("Long", "Short"):
            for hm in hedge_modes:
                r, d = _eval_struct_from_cache(
                    struct, strat_dir, hm, strike_label, window, h_bars, slice_len, weight,
                    t0_all, t_en_all, long_mask if strat_dir == "Long" else short_mask, leg_cache,
                    spot, spot_arr, rd_arr, rf_arr, atm_arr, reg_arr, cal_arr, float(config.option_tc_vol_pts), spot_tc, pair_ds, config, n_trials,
                )
                rows.append(r)
                details[r.row_id] = d
    if config.include_dnt:
        _evaluate_dnt_window(
            window, h_bars, tau_0, is_over, pair_ds, spot, high, low, spot_arr, rd_arr, rf_arr, atm_arr,
            rr25_arr if has_25r else None, bf25_arr if has_25b else None, reg_arr, gate_sig, config, n_trials, dnt_prov, mon_mode, spot_tc, rows, details,
        )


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
    mon_mode = "close" if close_only_dnt else "continuous"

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
            strike_label, roll_days, config, n_trials, dnt_prov, mon_mode, rows, details, regime_cache=regime_cache,
        )

    return rows, details
