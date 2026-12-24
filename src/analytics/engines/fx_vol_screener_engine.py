"""Institutional FX Options Volatility Mispricing & Event-Gamma Screener.

Implements cross-pair VRP (``IV - HV``), 1Y causal IV/skew/fly percentile &
z-score diagnostics, exact Garman-Kohlhagen ATM delta-neutral straddle (DNS)
breakevens, realized move beat rates, and forward-variance macro event implied
volatility extraction.

Strict Zero-Mock / Fail-Closed contract: missing spot, implied vol, or rates
remain ``NaN`` and surface ``UNAVAILABLE`` / ``DEGRADED`` status with explicit
warnings — never substitutes hardcoded volatility or rate fallbacks.
"""

from __future__ import annotations

import datetime as dt
import logging
import math
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd

from src.backtest.matrix.gk_pricer import reprice_fixed_strike_mtm, solve_strike_from_delta
from src.data.access.types import DataStatus
from src.data.fx_vol_surface_loader import (
    DEFAULT_FX_VOL_UNIVERSE,
    FXVolSurfaceBundle,
    TENOR_TO_YEARS,
    compute_realized_vol_21d,
    get_fx_pip_scale,
    load_fx_vol_surface_history,
    normalize_fx_pair,
)

logger = logging.getLogger(__name__)

SCREENER_COLUMNS: tuple[str, ...] = (
    "pair",
    "tenor",
    "spot",
    "iv_pct",
    "hv21_pct",
    "vrp_pts",
    "iv_hv_ratio",
    "iv_pctile_1y",
    "iv_zscore_1y",
    "rr25_pct",
    "rr25_zscore_1y",
    "bf25_pct",
    "bf25_zscore_1y",
    "straddle_be_pct",
    "straddle_be_pips",
    "hist_median_move_pct",
    "be_beat_rate_pct",
    "next_event",
    "days_to_event",
    "event_implied_vol_pct",
    "opportunity_score",
    "signal_label",
    "suggested_structure",
    "data_status",
)

PAIR_RV_COLUMNS: tuple[str, ...] = (
    "long_pair",
    "short_pair",
    "tenor",
    "long_iv",
    "short_iv",
    "long_vrp",
    "short_vrp",
    "vrp_spread_diff",
    "iv_ratio",
    "iv_ratio_zscore_1y",
    "be_beat_diff",
    "rv_score",
    "signal_label",
    "suggested_structure",
    "val_cut",
    "data_status",
)

TRIANGLE_RV_COLUMNS: tuple[str, ...] = (
    "triangle",
    "cross_pair",
    "leg1_pair",
    "leg2_pair",
    "relation",
    "tenor",
    "cross_iv_pct",
    "leg1_iv_pct",
    "leg2_iv_pct",
    "implied_corr",
    "realized_corr_21d",
    "corr_spread",
    "corr_zscore_1y",
    "signal_label",
    "suggested_legs",
    "val_cut",
    "data_status",
)

DEFAULT_FX_TRIANGLES: tuple[tuple[str, str, str], ...] = (
    ("EURJPY", "EURUSD", "USDJPY"),
    ("EURGBP", "EURUSD", "GBPUSD"),
    ("AUDJPY", "AUDUSD", "USDJPY"),
    ("GBPJPY", "GBPUSD", "USDJPY"),
    ("EURCHF", "EURUSD", "USDCHF"),
    ("CHFJPY", "USDJPY", "USDCHF"),
    ("EURAUD", "EURUSD", "AUDUSD"),
)

_TRIANGLE_LOOKUP: dict[str, tuple[str, str, str]] = {t[0]: t for t in DEFAULT_FX_TRIANGLES}

_CCY_EVENTS: dict[str, tuple[str, ...]] = {
    "USD": ("FOMC", "NFP", "CPI", "PCE"),
    "EUR": ("ECB",),
    "JPY": ("BOJ",),
    "GBP": ("BOE",),
    "AUD": ("RBA",),
    "NZD": ("RBNZ",),
    "CAD": ("BOC",),
    "CNH": ("PBOC", "CN_DATA", "CN_PMI"),
    "CNY": ("PBOC", "CN_DATA", "CN_PMI"),
    "KRW": ("BOK",),
    "SGD": ("MAS",),
    "INR": ("RBI",),
    "THB": ("BOT",),
    "IDR": ("BI",),
    "MYR": ("BNM",),
    "PHP": ("BSP",),
    "XAU": ("FOMC", "NFP", "CPI", "PCE"),
    "XAG": ("FOMC", "NFP", "CPI", "PCE"),
    "BRL": ("BCB",),
    "MXN": ("BANXICO",),
    "TRY": ("CBRT",),
    "ZAR": ("SARB",),
}

_MIN_STATS_OBS: int = 20


def compute_event_implied_vol(
    sigma_short: float,
    t_short_yr: float,
    sigma_base: float,
    t_event_yr: float = 1.0 / 365.0,
) -> float:
    """Extract implied volatility of a discrete macro event via variance decomposition.

    .. math::
        \\sigma_{\\text{event}} =
        \\sqrt{\\max\\!\\left(0,\\;
        \\frac{\\sigma_{\\text{short}}^2 T_{\\text{short}}
              - \\sigma_{\\text{base}}^2 (T_{\\text{short}} - T_{\\text{ev}})}
             {T_{\\text{ev}}}\\right)}

    Returns ``NaN`` when inputs are non-finite or non-positive, or ``0.0`` when
    the term structure is inverted (event variance clamps at zero).
    """
    vals = (sigma_short, t_short_yr, sigma_base, t_event_yr)
    if any(v is None or not math.isfinite(float(v)) for v in vals):
        return float("nan")
    s_sh, t_sh, s_ba, t_ev = (float(v) for v in vals)
    if s_sh <= 0.0 or s_ba <= 0.0 or t_sh <= 0.0 or t_ev <= 0.0 or t_sh <= t_ev:
        return float("nan")
    event_var = (s_sh * s_sh * t_sh - s_ba * s_ba * (t_sh - t_ev)) / t_ev
    return math.sqrt(max(0.0, event_var))


def compute_gk_atm_straddle_breakeven(
    spot: float,
    tau_yr: float,
    rd: float,
    rf: float,
    iv_atm_dec: float,
    pip_scale: float,
) -> tuple[float, float]:
    """Return exact GK ATM DNS straddle premium as ``(pct_of_spot, pips)``."""
    vals = (spot, tau_yr, rd, rf, iv_atm_dec, pip_scale)
    if any(v is None or not math.isfinite(float(v)) for v in vals):
        return float("nan"), float("nan")
    s, t, r_d, r_f, sig, scale = (float(v) for v in vals)
    if s <= 0.0 or t <= 0.0 or sig <= 0.0 or scale <= 0.0:
        return float("nan"), float("nan")
    k_dns = float(solve_strike_from_delta(s, t, r_d, r_f, sig, 0.0, 0.0, 0.50, True))
    call_px = float(reprice_fixed_strike_mtm(s, k_dns, t, r_d, r_f, sig, 0.0, 0.0, True)["price"])
    put_px = float(reprice_fixed_strike_mtm(s, k_dns, t, r_d, r_f, sig, 0.0, 0.0, False)["price"])
    prem = call_px + put_px
    return (prem / s) * 100.0, prem * scale


def _latest_causal_stats(series: pd.Series, lookback: int) -> tuple[float, float, float]:
    """Return ``(latest, pctile_0_100, zscore)`` over trailing ``lookback`` non-null obs."""
    clean = pd.to_numeric(series, errors="coerce").replace([np.inf, -np.inf], np.nan).dropna()
    if clean.empty:
        return float("nan"), float("nan"), float("nan")
    win = clean.tail(max(1, int(lookback)))
    latest = float(win.iloc[-1])
    if len(win) < _MIN_STATS_OBS:
        return latest, float("nan"), float("nan")
    pctile = float((win <= latest).mean() * 100.0)
    std = float(win.std(ddof=1))
    z = (latest - float(win.mean())) / std if std > 1e-12 else float("nan")
    return latest, pctile, z


def _find_next_event(
    pair: str,
    ref_date: dt.date,
    event_types: Sequence[str] | None,
    horizon_days: int = 60,
) -> tuple[str | None, float]:
    """Find earliest upcoming macro event for ``pair`` on or after ``ref_date``."""
    try:
        from src.core.economic_calendar import KNOWN_EVENT_TYPES, get_events
    except Exception:
        return None, float("nan")

    known = set(KNOWN_EVENT_TYPES)
    if event_types is not None:
        wanted = [str(e).strip().upper() for e in event_types if str(e).strip().upper() in known]
    else:
        base, quote = (pair[:3], pair[3:6]) if len(pair) == 6 else (pair, "USD")
        raw_types = list(_CCY_EVENTS.get(base, ())) + list(_CCY_EVENTS.get(quote, ()))
        wanted = [e for e in dict.fromkeys(raw_types) if e in known]
    if not wanted:
        return None, float("nan")

    try:
        events = get_events(
            start=ref_date,
            end=ref_date + dt.timedelta(days=horizon_days),
            types=wanted,
            try_bloomberg=False,
        )
    except TypeError:
        try:
            events = get_events(start=ref_date, end=ref_date + dt.timedelta(days=horizon_days), types=wanted)
        except Exception:
            return None, float("nan")
    except Exception:
        return None, float("nan")

    upcoming: list[tuple[int, int, str]] = []
    for ev in events:
        ev_dt = ev.dt.date() if isinstance(ev.dt, dt.datetime) else ev.dt
        delta_d = (ev_dt - ref_date).days
        if delta_d >= 0:
            upcoming.append((delta_d, int(getattr(ev, "importance", 3)), str(ev.event_type)))
    if not upcoming:
        return None, float("nan")
    upcoming.sort(key=lambda x: (x[0], x[1], x[2]))
    return upcoming[0][2], float(upcoming[0][0])


def _extract_pair_event_vol_pct(atm_df: pd.DataFrame, days_to_event: float) -> float:
    """Select tightest published ATM bracket covering ``days_to_event`` and compute event vol (%)."""
    if not math.isfinite(days_to_event) or days_to_event > 30.0 or atm_df.empty:
        return float("nan")
    latest_atm: dict[str, float] = {}
    for col in atm_df.columns:
        ser = pd.to_numeric(atm_df[col], errors="coerce").dropna()
        if not ser.empty and float(ser.iloc[-1]) > 0.0:
            latest_atm[str(col).upper()] = float(ser.iloc[-1])

    brackets: list[tuple[str, str, float]] = [
        ("1W", "1M", 7.0),
        ("2W", "1M", 14.0),
        ("1W", "3M", 7.0),
        ("1M", "3M", 30.0),
    ]
    for short_t, base_t, max_d in brackets:
        if days_to_event <= max_d and short_t in latest_atm and base_t in latest_atm:
            ev_dec = compute_event_implied_vol(
                latest_atm[short_t],
                TENOR_TO_YEARS[short_t],
                latest_atm[base_t],
                t_event_yr=1.0 / 365.0,
            )
            return ev_dec * 100.0 if math.isfinite(ev_dec) else float("nan")
    return float("nan")


def _classify_and_score(metrics: dict[str, float]) -> tuple[float, str, str]:
    """Compute composite opportunity score [0, 100], signal label, and desk structure."""
    iv = metrics["iv_pct"]
    vrp = metrics["vrp_pts"]
    ratio = metrics["iv_hv_ratio"]
    iv_z = metrics["iv_zscore_1y"]
    rr_z = metrics["rr25_zscore_1y"]
    bf_z = metrics["bf25_zscore_1y"]
    beat = metrics["be_beat_rate_pct"]
    d_ev = metrics["days_to_event"]
    ev_v = metrics["event_implied_vol_pct"]

    if not math.isfinite(iv) or iv <= 0.0:
        return float("nan"), "NEUTRAL", "Unavailable"

    score = 0.0
    if math.isfinite(vrp):
        score += min(30.0, abs(vrp) * 8.0)
    if math.isfinite(iv_z):
        score += min(25.0, abs(iv_z) * 10.0)
    if math.isfinite(rr_z):
        score += min(15.0, abs(rr_z) * 6.0)
    if math.isfinite(bf_z):
        score += min(10.0, abs(bf_z) * 5.0)
    if math.isfinite(beat):
        score += min(10.0, abs(beat - 50.0) * 0.4)
    if math.isfinite(d_ev) and d_ev <= 10.0 and math.isfinite(ev_v) and ev_v > iv:
        score += min(10.0, (ev_v / iv - 1.0) * 10.0)
    score = round(float(np.clip(score, 0.0, 100.0)), 1)

    if math.isfinite(d_ev) and d_ev <= 7.0 and math.isfinite(ev_v) and ev_v >= iv * 1.4:
        cheap_ev = (math.isfinite(vrp) and vrp <= 1.0) or (math.isfinite(beat) and beat >= 50.0)
        return score, "EVENT GAMMA", ("Long 1W ATM Straddle" if cheap_ev else "Calendar Spread (Short 1W / Long 1M)")

    is_cheap_vrp = (math.isfinite(vrp) and vrp <= -1.0) or (math.isfinite(ratio) and ratio <= 0.88)
    is_cheap_ctx = (math.isfinite(iv_z) and iv_z <= -0.5) or (math.isfinite(beat) and beat >= 55.0)
    if is_cheap_vrp and is_cheap_ctx:
        struct = "Long 25D Strangle" if (math.isfinite(bf_z) and bf_z <= -0.75) else "Long ATM Straddle"
        return score, "CHEAP VOL", struct

    is_rich_vrp = (math.isfinite(vrp) and vrp >= 1.5) or (math.isfinite(ratio) and ratio >= 1.18)
    is_rich_ctx = (math.isfinite(iv_z) and iv_z >= 0.5) or (math.isfinite(beat) and beat <= 40.0)
    if is_rich_vrp and is_rich_ctx:
        struct = "Short ATM Straddle" if (math.isfinite(bf_z) and bf_z <= 0.0) else "Short 25D Strangle"
        return score, "RICH VOL", struct

    # Low-vol rich-VRP carry setup (e.g., USDJPY low IV percentile but wide positive IV-HV carry)
    if (
        is_rich_vrp
        and math.isfinite(vrp)
        and vrp >= 1.8
        and math.isfinite(ratio)
        and ratio >= 1.25
        and (not math.isfinite(beat) or beat <= 50.0)
    ):
        return score, "RICH VOL", "Long DNT / Tight Short Strangle (Low-Vol Carry)"

    if math.isfinite(rr_z) and abs(rr_z) >= 1.5:
        struct = "Short 25D Risk Reversal" if rr_z > 0.0 else "Long 25D Risk Reversal"
        return score, "SKEW EXTREME", struct

    if math.isfinite(bf_z) and abs(bf_z) >= 1.5:
        struct = (
            "Long DNT / Short 25D Fly (Rich Wings)"
            if bf_z > 0.0
            else "Long 15D Strangle / One-Touch (Cheap Wings)"
        )
        return score, "SKEW EXTREME", struct

    return score, "NEUTRAL", "Wait / Monitor"


def _round_opt(val: float, digits: int) -> float:
    return round(float(val), digits) if (val is not None and math.isfinite(float(val))) else float("nan")


def _truncate_as_of(obj: pd.Series | pd.DataFrame, as_of_ts: pd.Timestamp | None) -> Any:
    """Safely truncate a Series/DataFrame strictly to ``index <= as_of_ts``.

    Guards against empty or non-``DatetimeIndex`` (e.g. default ``RangeIndex``)
    inputs and tz-aware vs tz-naive timestamp mismatches without raising ``TypeError``.
    """
    if as_of_ts is None or obj is None or obj.empty:
        return obj
    idx = obj.index
    if not isinstance(idx, pd.DatetimeIndex):
        if pd.api.types.is_numeric_dtype(idx):
            return obj.iloc[0:0]
        parsed = pd.to_datetime(idx, errors="coerce")
        if parsed.isna().all():
            return obj.iloc[0:0]
        valid_mask = ~parsed.isna()
        obj = obj.loc[valid_mask].copy()
        idx = pd.DatetimeIndex(parsed[valid_mask])
        obj.index = idx
    cutoff = as_of_ts
    if idx.tz is not None and cutoff.tzinfo is None:
        cutoff = cutoff.tz_localize(idx.tz)
    elif idx.tz is None and cutoff.tzinfo is not None:
        cutoff = cutoff.tz_convert("UTC").tz_localize(None)
    elif idx.tz is not None and cutoff.tzinfo is not None:
        cutoff = cutoff.tz_convert(idx.tz)
    return obj.loc[idx <= cutoff]


def _extract_last_date(index: pd.Index) -> dt.date | None:
    """Return ``datetime.date`` of the latest DatetimeIndex entry, or ``None``."""
    if len(index) == 0 or not isinstance(index, pd.DatetimeIndex):
        return None
    mx = index.max()
    if pd.isna(mx):
        return None
    return pd.Timestamp(mx).date()


def _select_tenor_col(df: pd.DataFrame, tenor_u: str) -> pd.Series:
    """Select ``tenor_u`` column (resolving ``12M`` <-> ``1Y`` alias) or empty float Series."""
    if df is None or df.empty:
        return pd.Series(dtype=float)
    candidates = (tenor_u, "1Y") if tenor_u == "12M" else ((tenor_u, "12M") if tenor_u == "1Y" else (tenor_u,))
    for col in candidates:
        if col in df.columns:
            return df[col]
    return pd.Series(dtype=float)


def _evaluate_pair_row(
    bundle: FXVolSurfaceBundle,
    tenor_u: str,
    as_of_ts: pd.Timestamp | None,
    lookback_days: int,
    hv_window: int,
    causal_shift: int,
    event_types: Sequence[str] | None,
) -> tuple[dict[str, Any], list[str], dt.date | None]:
    """Compute one causal screener row from ``bundle`` truncated strictly to ``<= as_of_ts``."""
    warns = list(bundle.warnings)
    pair = bundle.pair

    spot = _truncate_as_of(bundle.spot, as_of_ts)
    atm_df = _truncate_as_of(bundle.atm, as_of_ts)
    rr25_df = _truncate_as_of(bundle.rr25, as_of_ts)
    bf25_df = _truncate_as_of(bundle.bf25, as_of_ts)
    rd_s = _truncate_as_of(bundle.rd, as_of_ts)
    rf_s = _truncate_as_of(bundle.rf, as_of_ts)

    spot_clean = pd.to_numeric(spot, errors="coerce").dropna()
    spot_clean = spot_clean[spot_clean > 0.0]
    iv_col = _select_tenor_col(atm_df, tenor_u)
    iv_latest_dec, iv_pctile, iv_z = _latest_causal_stats(iv_col, lookback_days)

    if spot_clean.empty or not math.isfinite(iv_latest_dec):
        if iv_col.dropna().empty:
            warns.append(f"{pair}: ATM implied vol unavailable for tenor {tenor_u}.")
        empty_row = {col: np.nan for col in SCREENER_COLUMNS}
        empty_row.update({
            "pair": pair,
            "tenor": tenor_u,
            "spot": _round_opt(float(spot_clean.iloc[-1]), 4) if not spot_clean.empty else np.nan,
            "next_event": None,
            "signal_label": "NEUTRAL",
            "suggested_structure": "Unavailable",
            "data_status": DataStatus.UNAVAILABLE.value,
        })
        return empty_row, warns, _extract_last_date(spot_clean.index)

    pair_date = _extract_last_date(spot_clean.index)
    latest_spot = float(spot_clean.iloc[-1])
    iv_pct = iv_latest_dec * 100.0

    rv_dec_s = compute_realized_vol_21d(
        spot_clean, window=hv_window, estimator="close_to_close", causal_shift=causal_shift
    )
    rv_valid = rv_dec_s.dropna()
    hv_pct = float(rv_valid.iloc[-1]) * 100.0 if not rv_valid.empty else float("nan")
    vrp_pts = iv_pct - hv_pct if math.isfinite(hv_pct) else float("nan")
    iv_hv_ratio = iv_pct / hv_pct if (math.isfinite(hv_pct) and hv_pct > 1e-8) else float("nan")

    rr_col = _select_tenor_col(rr25_df, tenor_u)
    bf_col = _select_tenor_col(bf25_df, tenor_u)
    rr_dec, _, rr_z = _latest_causal_stats(rr_col, lookback_days)
    bf_dec, _, bf_z = _latest_causal_stats(bf_col, lookback_days)
    rr_pct = rr_dec * 100.0 if math.isfinite(rr_dec) else float("nan")
    bf_pct = bf_dec * 100.0 if math.isfinite(bf_dec) else float("nan")

    rd_clean = pd.to_numeric(rd_s, errors="coerce").dropna()
    rf_clean = pd.to_numeric(rf_s, errors="coerce").dropna()
    rd_val = float(rd_clean.iloc[-1]) if not rd_clean.empty else float("nan")
    rf_val = float(rf_clean.iloc[-1]) if not rf_clean.empty else float("nan")
    tau_yr = TENOR_TO_YEARS.get(tenor_u, 30.0 / 365.0)
    pip_scale = float(bundle.provenance.get("pip_scale") or get_fx_pip_scale(pair))
    be_pct, be_pips = compute_gk_atm_straddle_breakeven(
        latest_spot, tau_yr, rd_val, rf_val, iv_latest_dec, pip_scale
    )

    h_bdays = max(1, int(round(tau_yr * 252.0)))
    realized_moves = (spot_clean / spot_clean.shift(h_bdays) - 1.0).abs().dropna().tail(max(1, int(lookback_days))) * 100.0
    hist_med_move = float(realized_moves.median()) if len(realized_moves) >= 10 else float("nan")
    be_beat_rate = (
        float((realized_moves > be_pct).mean() * 100.0)
        if (len(realized_moves) >= 10 and math.isfinite(be_pct))
        else float("nan")
    )

    ref_ev_date = as_of_ts.date() if as_of_ts is not None else pair_date
    next_ev, days_to_ev = _find_next_event(pair, ref_ev_date, event_types) if ref_ev_date is not None else (None, float("nan"))
    ev_vol_pct = _extract_pair_event_vol_pct(atm_df, days_to_ev)

    score, label, structure = _classify_and_score({
        "iv_pct": iv_pct,
        "vrp_pts": vrp_pts,
        "iv_hv_ratio": iv_hv_ratio,
        "iv_zscore_1y": iv_z,
        "rr25_zscore_1y": rr_z,
        "bf25_zscore_1y": bf_z,
        "be_beat_rate_pct": be_beat_rate,
        "days_to_event": days_to_ev,
        "event_implied_vol_pct": ev_vol_pct,
    })

    iv_last_date = _extract_last_date(iv_col.dropna().index)
    row_status = bundle.data_status
    if iv_last_date is not None and pair_date is not None and (pair_date - iv_last_date).days > 14:
        warns.append(
            f"{pair}: {tenor_u} ATM vol last updated {iv_last_date} "
            f"(>{14}d behind spot date {pair_date})."
        )
        if row_status == DataStatus.VALID.value:
            row_status = DataStatus.DEGRADED.value
    if row_status == DataStatus.VALID.value and (not math.isfinite(be_pct) or not math.isfinite(hv_pct)):
        row_status = DataStatus.DEGRADED.value

    row = {
        "pair": pair,
        "tenor": tenor_u,
        "spot": _round_opt(latest_spot, 4),
        "iv_pct": _round_opt(iv_pct, 3),
        "hv21_pct": _round_opt(hv_pct, 3),
        "vrp_pts": _round_opt(vrp_pts, 3),
        "iv_hv_ratio": _round_opt(iv_hv_ratio, 3),
        "iv_pctile_1y": _round_opt(iv_pctile, 1),
        "iv_zscore_1y": _round_opt(iv_z, 2),
        "rr25_pct": _round_opt(rr_pct, 3),
        "rr25_zscore_1y": _round_opt(rr_z, 2),
        "bf25_pct": _round_opt(bf_pct, 3),
        "bf25_zscore_1y": _round_opt(bf_z, 2),
        "straddle_be_pct": _round_opt(be_pct, 3),
        "straddle_be_pips": _round_opt(be_pips, 2),
        "hist_median_move_pct": _round_opt(hist_med_move, 3),
        "be_beat_rate_pct": _round_opt(be_beat_rate, 1),
        "next_event": next_ev,
        "days_to_event": int(days_to_ev) if math.isfinite(days_to_ev) else np.nan,
        "event_implied_vol_pct": _round_opt(ev_vol_pct, 2),
        "opportunity_score": score,
        "signal_label": label,
        "suggested_structure": structure,
        "data_status": row_status,
    }
    return row, warns, pair_date


def screen_fx_vol_mispricing(
    pairs: Sequence[str] | None = None,
    as_of_date: dt.date | str | None = None,
    tenor: str = "1M",
    lookback_days: int = 252,
    event_types: Sequence[str] | None = None,
    hv_window: int = 21,
    use_asia_bfix: bool = False,
    *,
    bfix_cut: str | None = None,
    val_cut: str = "BGN",
    strict_cut: bool = False,
    causal_shift: int = 0,
    bundles: Mapping[str, FXVolSurfaceBundle] | None = None,
) -> dict[str, Any]:
    """Screen FX pairs (+ ``XAUUSD``) for volatility mispricing, skew extremes, and event gamma.

    Strictly causal: all calculations truncate spot, vol, and rate histories at
    ``as_of_date`` (never peeks past ``as_of_date``).
    """
    tenor_u = str(tenor or "1M").strip().upper()
    if tenor_u not in TENOR_TO_YEARS:
        raise ValueError(f"Unsupported tenor={tenor!r}. Expected one of {sorted(TENOR_TO_YEARS)}.")

    target_pairs = [normalize_fx_pair(p) for p in (pairs if pairs is not None else DEFAULT_FX_VOL_UNIVERSE)]
    target_pairs = [p for p in dict.fromkeys(target_pairs) if p]
    if not target_pairs:
        return {
            "df_screener": pd.DataFrame(columns=list(SCREENER_COLUMNS)),
            "status": DataStatus.UNAVAILABLE.value,
            "warnings": ["No FX pairs supplied to screen_fx_vol_mispricing."],
            "as_of_date": None,
        }

    as_of_ts = pd.Timestamp(as_of_date) if as_of_date is not None else None
    end_dt = as_of_ts.date() if as_of_ts is not None else dt.date.today()
    cal_pad = max(120, int(round(max(int(lookback_days), int(hv_window)) * 1.6)) + 90)
    start_dt = end_dt - dt.timedelta(days=cal_pad)
    req_tenors = tuple(dict.fromkeys(("1W", "2W", "1M", "3M", tenor_u)))

    rows: list[dict[str, Any]] = []
    all_warnings: list[str] = []
    seen_dates: list[dt.date] = []
    bundle_map = {normalize_fx_pair(k): v for k, v in bundles.items()} if bundles is not None else {}

    for pair in target_pairs:
        bundle = bundle_map.get(pair)
        if bundle is None:
            bundle = load_fx_vol_surface_history(
                pair=pair,
                start_date=start_dt,
                end_date=end_dt,
                tenors=req_tenors,
                use_asia_bfix=use_asia_bfix,
                bfix_cut=bfix_cut,
                allow_ingest=False,
                val_cut=val_cut,
                strict_cut=strict_cut,
            )
        row, p_warns, p_date = _evaluate_pair_row(
            bundle=bundle,
            tenor_u=tenor_u,
            as_of_ts=as_of_ts,
            lookback_days=lookback_days,
            hv_window=hv_window,
            causal_shift=causal_shift,
            event_types=event_types,
        )
        rows.append(row)
        all_warnings.extend(p_warns)
        if p_date is not None:
            seen_dates.append(p_date)

    df = pd.DataFrame(rows, columns=list(SCREENER_COLUMNS))
    df = df.sort_values("opportunity_score", ascending=False, na_position="last").reset_index(drop=True)

    statuses = set(df["data_status"].dropna().astype(str))
    if not statuses or statuses == {DataStatus.UNAVAILABLE.value}:
        overall_status = DataStatus.UNAVAILABLE.value
    elif DataStatus.UNAVAILABLE.value in statuses or DataStatus.DEGRADED.value in statuses:
        overall_status = DataStatus.DEGRADED.value
    else:
        overall_status = DataStatus.VALID.value

    resolved_as_of = str(as_of_ts.date()) if as_of_ts is not None else (str(max(seen_dates)) if seen_dates else None)
    return {
        "df_screener": df,
        "status": overall_status,
        "warnings": list(dict.fromkeys(all_warnings)),
        "as_of_date": resolved_as_of,
    }


def compute_triangle_implied_correlation(
    vol_cross: float,
    vol_1: float,
    vol_2: float,
    is_product: bool,
) -> float:
    """Exact FX cross-pair implied correlation from ATM vols (product vs ratio triangle).

    - Product (``cross = leg1 * leg2``, e.g. ``EURJPY = EURUSD * USDJPY``):
      ``rho = (vol_cross^2 - vol_1^2 - vol_2^2) / (2 * vol_1 * vol_2)``
    - Ratio (``cross = leg1 / leg2``, e.g. ``EURGBP = EURUSD / GBPUSD``):
      ``rho = (vol_1^2 + vol_2^2 - vol_cross^2) / (2 * vol_1 * vol_2)``
    """
    vals = (vol_cross, vol_1, vol_2)
    if any(v is None or not math.isfinite(float(v)) for v in vals):
        return float("nan")
    vc, v1, v2 = (float(v) for v in vals)
    if vc <= 0.0 or v1 <= 0.0 or v2 <= 0.0:
        return float("nan")
    num = (vc * vc - v1 * v1 - v2 * v2) if is_product else (v1 * v1 + v2 * v2 - vc * vc)
    rho = num / (2.0 * v1 * v2)
    return float(np.clip(rho, -1.0, 1.0))


def _resolve_triangle_is_product(cross: str, leg1: str, leg2: str) -> bool:
    """Determine whether ``cross`` is a product (``leg1 * leg2``) or ratio (``leg1 / leg2``)."""
    from src.analytics.fxvol_correlation import _find_cross_pair

    found, is_prod = _find_cross_pair(leg1, leg2, [cross])
    if found == cross:
        return bool(is_prod)
    if len(leg1) == 6 and len(leg2) == 6:
        if leg1[3:] == leg2[:3] or leg2[3:] == leg1[:3]:
            return True
    return False


def _load_or_reuse_bundles(
    pairs: Sequence[str],
    *,
    as_of_ts: pd.Timestamp | None,
    tenor_u: str,
    lookback_days: int,
    hv_window: int,
    val_cut: str,
    strict_cut: bool,
    bundles: Mapping[str, FXVolSurfaceBundle] | None,
) -> dict[str, FXVolSurfaceBundle]:
    end_dt = as_of_ts.date() if as_of_ts is not None else dt.date.today()
    cal_pad = max(120, int(round(max(int(lookback_days), int(hv_window)) * 1.6)) + 90)
    start_dt = end_dt - dt.timedelta(days=cal_pad)
    req_tenors = tuple(dict.fromkeys(("1W", "2W", "1M", "3M", tenor_u)))
    provided = {normalize_fx_pair(k): v for k, v in bundles.items()} if bundles is not None else {}
    out: dict[str, FXVolSurfaceBundle] = {}
    for p in dict.fromkeys(normalize_fx_pair(x) for x in pairs if x):
        if p in provided:
            out[p] = provided[p]
        else:
            out[p] = load_fx_vol_surface_history(
                pair=p,
                start_date=start_dt,
                end_date=end_dt,
                tenors=req_tenors,
                allow_ingest=False,
                val_cut=val_cut,
                strict_cut=strict_cut,
            )
    return out


def screen_pair_rv_vrp(
    pairs: Sequence[str] | None = None,
    as_of_date: dt.date | str | None = None,
    tenor: str = "1M",
    lookback_days: int = 252,
    val_cut: str = "BGN",
    strict_cut: bool = False,
    bundles: Mapping[str, FXVolSurfaceBundle] | None = None,
    *,
    hv_window: int = 21,
) -> pd.DataFrame:
    """Rank Long-Cheap vs Short-Rich FX vol RV pairs by VRP spread, IV-ratio z-score, and BE beat diff."""
    tenor_u = str(tenor or "1M").strip().upper()
    if tenor_u not in TENOR_TO_YEARS:
        raise ValueError(f"Unsupported tenor={tenor!r}. Expected one of {sorted(TENOR_TO_YEARS)}.")

    cut_norm = str(val_cut or "BGN").strip().upper() or "BGN"
    target_pairs = [normalize_fx_pair(p) for p in (pairs if pairs is not None else DEFAULT_FX_VOL_UNIVERSE)]
    target_pairs = [p for p in dict.fromkeys(target_pairs) if p]
    as_of_ts = pd.Timestamp(as_of_date) if as_of_date is not None else None
    if len(target_pairs) < 2:
        empty_df = pd.DataFrame(columns=list(PAIR_RV_COLUMNS))
        empty_df.attrs.update({
            "status": DataStatus.UNAVAILABLE.value,
            "warnings": ["Need at least 2 FX pairs to screen pair RV VRP spreads."],
            "as_of_date": str(as_of_ts.date()) if as_of_ts is not None else None,
            "val_cut": cut_norm,
        })
        return empty_df

    bmap = _load_or_reuse_bundles(
        target_pairs,
        as_of_ts=as_of_ts,
        tenor_u=tenor_u,
        lookback_days=lookback_days,
        hv_window=hv_window,
        val_cut=cut_norm,
        strict_cut=strict_cut,
        bundles=bundles,
    )
    single = screen_fx_vol_mispricing(
        pairs=target_pairs,
        as_of_date=as_of_date,
        tenor=tenor_u,
        lookback_days=lookback_days,
        hv_window=hv_window,
        val_cut=cut_norm,
        strict_cut=strict_cut,
        bundles=bmap,
    )
    df_s = single["df_screener"]
    usable = df_s[df_s["iv_pct"].notna() & (df_s["data_status"] != DataStatus.UNAVAILABLE.value)].copy()
    if len(usable) < 2:
        empty_df = pd.DataFrame(columns=list(PAIR_RV_COLUMNS))
        empty_df.attrs.update({
            "status": DataStatus.UNAVAILABLE.value,
            "warnings": list(single["warnings"]) + ["Fewer than 2 usable pairs for pair RV VRP screening."],
            "as_of_date": single["as_of_date"],
            "val_cut": cut_norm,
        })
        return empty_df

    by_pair = {str(r["pair"]): r for _, r in usable.iterrows()}
    pair_list = list(by_pair.keys())
    atm_series: dict[str, pd.Series] = {}
    for p in pair_list:
        atm_t = _select_tenor_col(_truncate_as_of(bmap[p].atm, as_of_ts), tenor_u)
        atm_series[p] = pd.to_numeric(atm_t, errors="coerce").where(lambda s: s > 0.0).dropna()

    rv_rows: list[dict[str, Any]] = []
    for i, pa in enumerate(pair_list):
        for pb in pair_list[i + 1 :]:
            ra, rb = by_pair[pa], by_pair[pb]
            vrp_a, vrp_b = float(ra["vrp_pts"]), float(rb["vrp_pts"])
            iv_a, iv_b = float(ra["iv_pct"]), float(rb["iv_pct"])
            # Orient Long = cheaper VRP (lower IV - HV); tie-break by lower IV
            if math.isfinite(vrp_a) and math.isfinite(vrp_b):
                long_p, short_p = (pa, pb) if vrp_a <= vrp_b else (pb, pa)
            else:
                long_p, short_p = (pa, pb) if iv_a <= iv_b else (pb, pa)
            rl, rs = by_pair[long_p], by_pair[short_p]

            l_vrp, s_vrp = float(rl["vrp_pts"]), float(rs["vrp_pts"])
            vrp_diff = (s_vrp - l_vrp) if (math.isfinite(s_vrp) and math.isfinite(l_vrp)) else float("nan")
            l_be, s_be = float(rl["be_beat_rate_pct"]), float(rs["be_beat_rate_pct"])
            be_diff = (l_be - s_be) if (math.isfinite(l_be) and math.isfinite(s_be)) else float("nan")

            s_l, s_s = atm_series[long_p].align(atm_series[short_p], join="inner")
            ratio_s = (s_l / s_s).replace([np.inf, -np.inf], np.nan).dropna()
            iv_ratio_latest, _, iv_ratio_z = _latest_causal_stats(ratio_s, lookback_days)
            if not math.isfinite(iv_ratio_latest) and float(rs["iv_pct"]) > 0.0:
                iv_ratio_latest = float(rl["iv_pct"]) / float(rs["iv_pct"])

            score = 0.0
            if math.isfinite(vrp_diff) and vrp_diff > 0.0:
                score += min(45.0, vrp_diff * 12.0)
            if math.isfinite(iv_ratio_z) and iv_ratio_z < 0.0:
                score += min(35.0, abs(iv_ratio_z) * 15.0)
            if math.isfinite(be_diff) and be_diff > 0.0:
                score += min(20.0, be_diff * 0.6)
            score = round(float(np.clip(score, 0.0, 100.0)), 1)

            if score >= 50.0 and math.isfinite(vrp_diff) and vrp_diff >= 1.5:
                sig = "STRONG PAIR RV"
            elif score >= 30.0:
                sig = "PAIR RV"
            else:
                sig = "NEUTRAL"

            st = (
                DataStatus.DEGRADED.value
                if DataStatus.DEGRADED.value in (str(rl["data_status"]), str(rs["data_status"]))
                else DataStatus.VALID.value
            )
            eff_cut = str(bmap[long_p].cut_used) if bmap[long_p].cut_used == bmap[short_p].cut_used else cut_norm
            rv_rows.append({
                "long_pair": long_p,
                "short_pair": short_p,
                "tenor": tenor_u,
                "long_iv": _round_opt(float(rl["iv_pct"]), 3),
                "short_iv": _round_opt(float(rs["iv_pct"]), 3),
                "long_vrp": _round_opt(l_vrp, 3),
                "short_vrp": _round_opt(s_vrp, 3),
                "vrp_spread_diff": _round_opt(vrp_diff, 3),
                "iv_ratio": _round_opt(iv_ratio_latest, 4),
                "iv_ratio_zscore_1y": _round_opt(iv_ratio_z, 2),
                "be_beat_diff": _round_opt(be_diff, 1),
                "rv_score": score,
                "signal_label": sig,
                "suggested_structure": f"Long {long_p} / Short {short_p} {tenor_u} Vega-Neutral Straddle",
                "val_cut": eff_cut,
                "data_status": st,
            })

    df_rv = pd.DataFrame(rv_rows, columns=list(PAIR_RV_COLUMNS))
    df_rv = df_rv.sort_values(["rv_score", "vrp_spread_diff"], ascending=[False, False], na_position="last").reset_index(drop=True)
    df_rv.attrs.update({
        "status": single["status"],
        "warnings": list(single["warnings"]),
        "as_of_date": single["as_of_date"],
        "val_cut": cut_norm,
    })
    return df_rv


def _parse_triangles(triangles: Sequence[Any] | None) -> list[tuple[str, str, str]]:
    if triangles is None:
        return list(DEFAULT_FX_TRIANGLES)
    out: list[tuple[str, str, str]] = []
    for item in triangles:
        if isinstance(item, str):
            key = normalize_fx_pair(item)
            if key in _TRIANGLE_LOOKUP:
                out.append(_TRIANGLE_LOOKUP[key])
            else:
                raise ValueError(f"Unknown triangle cross {item!r}. Pass (cross, leg1, leg2) tuple.")
        elif isinstance(item, (tuple, list)) and len(item) == 3:
            out.append((normalize_fx_pair(item[0]), normalize_fx_pair(item[1]), normalize_fx_pair(item[2])))
        else:
            raise ValueError(f"Invalid triangle spec {item!r}; expected cross str or (cross, leg1, leg2) tuple.")
    return out


def screen_triangle_correlation_rv(
    triangles: Sequence[Any] | None = None,
    as_of_date: dt.date | str | None = None,
    tenor: str = "1M",
    lookback_days: int = 252,
    val_cut: str = "BGN",
    strict_cut: bool = False,
    bundles: Mapping[str, FXVolSurfaceBundle] | None = None,
    *,
    hv_window: int = 21,
) -> pd.DataFrame:
    """Screen G10/Asia FX vol triangles: implied correlation vs causal 21D realized spot correlation."""
    tenor_u = str(tenor or "1M").strip().upper()
    if tenor_u not in TENOR_TO_YEARS:
        raise ValueError(f"Unsupported tenor={tenor!r}. Expected one of {sorted(TENOR_TO_YEARS)}.")

    cut_norm = str(val_cut or "BGN").strip().upper() or "BGN"
    tri_specs = _parse_triangles(triangles)
    as_of_ts = pd.Timestamp(as_of_date) if as_of_date is not None else None
    if not tri_specs:
        empty_df = pd.DataFrame(columns=list(TRIANGLE_RV_COLUMNS))
        empty_df.attrs.update({
            "status": DataStatus.UNAVAILABLE.value,
            "warnings": ["No FX triangles supplied to screen_triangle_correlation_rv."],
            "as_of_date": str(as_of_ts.date()) if as_of_ts is not None else None,
            "val_cut": cut_norm,
        })
        return empty_df

    needed = [p for tri in tri_specs for p in tri]
    bmap = _load_or_reuse_bundles(
        needed,
        as_of_ts=as_of_ts,
        tenor_u=tenor_u,
        lookback_days=lookback_days,
        hv_window=hv_window,
        val_cut=cut_norm,
        strict_cut=strict_cut,
        bundles=bundles,
    )

    rows: list[dict[str, Any]] = []
    all_warnings: list[str] = []
    seen_dates: list[dt.date] = []

    for cross, leg1, leg2 in tri_specs:
        is_prod = _resolve_triangle_is_product(cross, leg1, leg2)
        bc, b1, b2 = bmap[cross], bmap[leg1], bmap[leg2]
        for b in (bc, b1, b2):
            all_warnings.extend(b.warnings)
        eff_cut = bc.cut_used if (bc.cut_used == b1.cut_used == b2.cut_used) else cut_norm

        vc_s = pd.to_numeric(_select_tenor_col(_truncate_as_of(bc.atm, as_of_ts), tenor_u), errors="coerce").where(lambda s: s > 0.0).dropna()
        v1_s = pd.to_numeric(_select_tenor_col(_truncate_as_of(b1.atm, as_of_ts), tenor_u), errors="coerce").where(lambda s: s > 0.0).dropna()
        v2_s = pd.to_numeric(_select_tenor_col(_truncate_as_of(b2.atm, as_of_ts), tenor_u), errors="coerce").where(lambda s: s > 0.0).dropna()

        aligned_iv = pd.concat({"c": vc_s, "l1": v1_s, "l2": v2_s}, axis=1, join="inner").dropna().sort_index()
        if aligned_iv.empty:
            all_warnings.append(f"{cross}/{leg1}/{leg2}: missing aligned {tenor_u} ATM vol for triangle implied correlation.")
            rows.append({
                "triangle": f"{cross} ({leg1}/{leg2})",
                "cross_pair": cross,
                "leg1_pair": leg1,
                "leg2_pair": leg2,
                "relation": "product" if is_prod else "ratio",
                "tenor": tenor_u,
                "cross_iv_pct": np.nan,
                "leg1_iv_pct": np.nan,
                "leg2_iv_pct": np.nan,
                "implied_corr": np.nan,
                "realized_corr_21d": np.nan,
                "corr_spread": np.nan,
                "corr_zscore_1y": np.nan,
                "signal_label": "NEUTRAL",
                "suggested_legs": [],
                "val_cut": eff_cut,
                "data_status": DataStatus.UNAVAILABLE.value,
            })
            continue

        last_d = _extract_last_date(aligned_iv.index)
        if last_d is not None:
            seen_dates.append(last_d)

        vc_a = aligned_iv["c"].to_numpy(dtype=float)
        v1_a = aligned_iv["l1"].to_numpy(dtype=float)
        v2_a = aligned_iv["l2"].to_numpy(dtype=float)
        num = (vc_a**2 - v1_a**2 - v2_a**2) if is_prod else (v1_a**2 + v2_a**2 - vc_a**2)
        rho_series = pd.Series(np.clip(num / (2.0 * v1_a * v2_a), -1.0, 1.0), index=aligned_iv.index)
        impl_corr, _, corr_z = _latest_causal_stats(rho_series, lookback_days)

        # Strictly causal 21D realized log-return correlation between leg1 and leg2 spot
        s1 = pd.to_numeric(_truncate_as_of(b1.spot, as_of_ts), errors="coerce").where(lambda s: s > 0.0).dropna()
        s2 = pd.to_numeric(_truncate_as_of(b2.spot, as_of_ts), errors="coerce").where(lambda s: s > 0.0).dropna()
        spot_pair = pd.concat({"s1": s1, "s2": s2}, axis=1, join="inner").dropna().sort_index()
        real_corr = float("nan")
        if len(spot_pair) > int(hv_window):
            rets = np.log(spot_pair / spot_pair.shift(1)).dropna()
            win = max(2, int(hv_window))
            if len(rets) >= win:
                rc = rets["s1"].rolling(win, min_periods=win).corr(rets["s2"]).dropna()
                if not rc.empty and math.isfinite(float(rc.iloc[-1])):
                    real_corr = float(np.clip(rc.iloc[-1], -1.0, 1.0))

        corr_spread = (impl_corr - real_corr) if (math.isfinite(impl_corr) and math.isfinite(real_corr)) else float("nan")

        if math.isfinite(corr_spread) and (corr_spread >= 0.15 or (math.isfinite(corr_z) and corr_z >= 1.25 and corr_spread > 0.0)):
            sig = "SELL CORR (RICH)"
            cross_dir = "short" if is_prod else "long"
            legs_dir = "long" if is_prod else "short"
            suggested_legs = [
                {"pair": cross, "direction": cross_dir, "structure": "ATM Straddle", "tenor": tenor_u},
                {"pair": leg1, "direction": legs_dir, "structure": "ATM Straddle", "tenor": tenor_u},
                {"pair": leg2, "direction": legs_dir, "structure": "ATM Straddle", "tenor": tenor_u},
            ]
        elif math.isfinite(corr_spread) and (corr_spread <= -0.15 or (math.isfinite(corr_z) and corr_z <= -1.25 and corr_spread < 0.0)):
            sig = "BUY CORR (CHEAP)"
            cross_dir = "long" if is_prod else "short"
            legs_dir = "short" if is_prod else "long"
            suggested_legs = [
                {"pair": cross, "direction": cross_dir, "structure": "ATM Straddle", "tenor": tenor_u},
                {"pair": leg1, "direction": legs_dir, "structure": "ATM Straddle", "tenor": tenor_u},
                {"pair": leg2, "direction": legs_dir, "structure": "ATM Straddle", "tenor": tenor_u},
            ]
        else:
            sig = "NEUTRAL"
            suggested_legs = []

        leg_statuses = {bc.data_status, b1.data_status, b2.data_status}
        if DataStatus.UNAVAILABLE.value in leg_statuses:
            row_st = DataStatus.UNAVAILABLE.value
        elif DataStatus.DEGRADED.value in leg_statuses or not math.isfinite(real_corr):
            row_st = DataStatus.DEGRADED.value
        else:
            row_st = DataStatus.VALID.value

        rows.append({
            "triangle": f"{cross} ({leg1}/{leg2})",
            "cross_pair": cross,
            "leg1_pair": leg1,
            "leg2_pair": leg2,
            "relation": "product" if is_prod else "ratio",
            "tenor": tenor_u,
            "cross_iv_pct": _round_opt(float(aligned_iv["c"].iloc[-1]) * 100.0, 3),
            "leg1_iv_pct": _round_opt(float(aligned_iv["l1"].iloc[-1]) * 100.0, 3),
            "leg2_iv_pct": _round_opt(float(aligned_iv["l2"].iloc[-1]) * 100.0, 3),
            "implied_corr": _round_opt(impl_corr, 4),
            "realized_corr_21d": _round_opt(real_corr, 4),
            "corr_spread": _round_opt(corr_spread, 4),
            "corr_zscore_1y": _round_opt(corr_z, 2),
            "signal_label": sig,
            "suggested_legs": suggested_legs,
            "val_cut": eff_cut,
            "data_status": row_st,
        })

    df_tri = pd.DataFrame(rows, columns=list(TRIANGLE_RV_COLUMNS))
    df_tri["_sort_key"] = df_tri["corr_spread"].abs()
    df_tri = df_tri.sort_values("_sort_key", ascending=False, na_position="last").drop(columns=["_sort_key"]).reset_index(drop=True)

    statuses = set(df_tri["data_status"].dropna().astype(str))
    if not statuses or statuses == {DataStatus.UNAVAILABLE.value}:
        overall = DataStatus.UNAVAILABLE.value
    elif DataStatus.UNAVAILABLE.value in statuses or DataStatus.DEGRADED.value in statuses:
        overall = DataStatus.DEGRADED.value
    else:
        overall = DataStatus.VALID.value

    resolved_as_of = str(as_of_ts.date()) if as_of_ts is not None else (str(max(seen_dates)) if seen_dates else None)
    df_tri.attrs.update({
        "status": overall,
        "warnings": list(dict.fromkeys(all_warnings)),
        "as_of_date": resolved_as_of,
        "val_cut": cut_norm,
    })
    return df_tri


__all__ = [
    "DEFAULT_FX_TRIANGLES",
    "PAIR_RV_COLUMNS",
    "SCREENER_COLUMNS",
    "TRIANGLE_RV_COLUMNS",
    "compute_event_implied_vol",
    "compute_gk_atm_straddle_breakeven",
    "compute_triangle_implied_correlation",
    "screen_fx_vol_mispricing",
    "screen_pair_rv_vrp",
    "screen_triangle_correlation_rv",
]
