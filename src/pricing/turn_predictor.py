"""
Historical Similar-Turn Predictor & Manual Override Engine (LSEG Adfin FWDS / FxDatesAndRates).

Provides:
1. Extraction of realized turn jump premiums (in bps and pips) from historical TN / ON / SN swap point series.
2. Recency-weighted similar-turn prediction matching on (pair, signature) -> (pair, turn_type) -> market-specific priors.
3. Persistent manual override management (config/turn_overrides.json) and per-call override resolution with precedence:
   call_override > config_date > config_signature > historical_similar > model_default.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
from pathlib import Path
from typing import Any, Literal

import numpy as np
import pandas as pd

from src.pricing.fx_forward_pricer import FXForwardPricer
from src.strategies.turn_detector import (
    _clean_pair_code,
    add_joint_business_days,
    get_cb_dates_for_pair,
    get_short_tenor_value_window,
    get_spot_lag,
    get_tn_value_window,
    get_turns_in_interval,
    is_joint_business_day,
    last_joint_business_day_of_month,
)

logger = logging.getLogger(__name__)

DEFAULT_OVERRIDES_PATH = Path(__file__).resolve().parents[2] / "config" / "turn_overrides.json"

# Market-specific baseline priors (annualized jump rate in bps across the turn window)
# Signed in (quote - base) forward point direction:
# - Negative for USD-base / low-yield quote pairs experiencing USD year-end funding scarcity (e.g. USDJPY, USDKRW, USDTWD)
# - Positive for USD-quote pairs (EURUSD, GBPUSD, AUDUSD) or offshore CNH/EM liquidity squeezes (USDCNH)
DEFAULT_PAIR_SIGNATURE_PRIORS_BPS: dict[tuple[str, str], float] = {
    ("USDJPY", "Year-End"): -145.0,
    ("USDJPY", "JP-Fiscal-Year-End"): -85.0,
    ("USDJPY", "JP-Fiscal-Half-Year"): -50.0,
    ("USDJPY", "JP-Golden-Week"): -35.0,
    ("USDJPY", "JP-Silver-Week"): -25.0,
    ("USDJPY", "JP-Gotobi"): -8.0,
    ("USDJPY", "US-Corp-Tax"): -12.0,
    ("USDJPY", "Post-Month-End-Reset"): -6.0,
    ("USDJPY", "Quarter-End-Q1"): -85.0,
    ("USDJPY", "Quarter-End-Q2"): -40.0,
    ("USDJPY", "Quarter-End-Q3"): -50.0,
    ("USDJPY", "Month-End"): -18.0,
    ("USDJPY", "IMM"): -8.0,
    ("EURUSD", "Year-End"): 95.0,
    ("EURUSD", "Quarter-End-Q1"): 35.0,
    ("EURUSD", "Quarter-End-Q2"): 35.0,
    ("EURUSD", "Quarter-End-Q3"): 35.0,
    ("EURUSD", "Month-End"): 15.0,
    ("EURUSD", "US-Corp-Tax"): 12.0,
    ("EURUSD", "Post-Month-End-Reset"): 12.0,
    ("EURUSD", "IMM"): 6.0,
    ("GBPUSD", "Year-End"): 80.0,
    ("GBPUSD", "Quarter-End-Q1"): 30.0,
    ("GBPUSD", "Quarter-End-Q2"): 30.0,
    ("GBPUSD", "Quarter-End-Q3"): 30.0,
    ("GBPUSD", "Month-End"): 12.0,
    ("GBPUSD", "US-Corp-Tax"): 10.0,
    ("GBPUSD", "Post-Month-End-Reset"): 10.0,
    # China (Offshore CNH & Onshore CNY) — major liquidity-tightening holidays & Tax/LPR
    ("USDCNH", "Year-End"): 110.0,
    ("USDCNH", "Lunar-New-Year"): 80.0,
    ("USDCNH", "CN-Golden-Week"): 65.0,
    ("USDCNH", "CN-Labor-Day"): 45.0,
    ("USDCNH", "CN-Mid-Autumn"): 35.0,
    ("USDCNH", "CN-Qingming"): 25.0,
    ("USDCNH", "CN-Dragon-Boat"): 25.0,
    ("USDCNH", "CN-Tax-MLF"): 15.0,
    ("USDCNH", "CN-LPR-Liquidity"): 10.0,
    ("USDCNH", "US-Corp-Tax"): 10.0,
    ("USDCNH", "Quarter-End-Q1"): 45.0,
    ("USDCNH", "Quarter-End-Q2"): 45.0,
    ("USDCNH", "Quarter-End-Q3"): 65.0,
    ("USDCNH", "Month-End"): 20.0,
    ("USDCNY", "Year-End"): 90.0,
    ("USDCNY", "Lunar-New-Year"): 65.0,
    ("USDCNY", "CN-Golden-Week"): 55.0,
    ("USDCNY", "CN-Labor-Day"): 35.0,
    ("USDCNY", "CN-Mid-Autumn"): 25.0,
    ("USDCNY", "CN-Qingming"): 20.0,
    ("USDCNY", "CN-Dragon-Boat"): 20.0,
    ("USDCNY", "CN-Tax-MLF"): 12.0,
    ("USDCNY", "CN-LPR-Liquidity"): 8.0,
    ("USDCNY", "US-Corp-Tax"): 8.0,
    ("USDCNY", "Quarter-End-Q1"): 35.0,
    ("USDCNY", "Quarter-End-Q2"): 40.0,
    ("USDCNY", "Quarter-End-Q3"): 55.0,
    ("USDCNY", "Month-End"): 15.0,
    # Hong Kong & Singapore
    ("USDHKD", "Year-End"): 70.0,
    ("USDHKD", "Lunar-New-Year"): 45.0,
    ("USDHKD", "HK-Easter-Ching-Ming"): 30.0,
    ("USDHKD", "HK-Mid-Autumn"): 25.0,
    ("USDHKD", "Quarter-End-Q1"): 35.0,
    ("USDHKD", "Quarter-End-Q2"): 40.0,
    ("USDHKD", "Quarter-End-Q3"): 35.0,
    ("USDSGD", "Year-End"): -7.0,
    ("USDSGD", "Quarter-End"): 0.0,
    ("USDSGD", "Quarter-End-Q1"): 0.0,
    ("USDSGD", "Quarter-End-Q2"): 0.0,
    ("USDSGD", "Quarter-End-Q3"): 0.0,
    ("USDSGD", "Month-End"): 1.5,
    ("USDSGD", "IMM"): -1.5,
    ("USDSGD", "Lunar-New-Year"): 0.0,
    ("USDSGD", "SG-Hari-Raya"): 0.0,
    ("USDSGD", "SG-Deepavali"): 0.0,
    # Korea & Taiwan
    ("USDKRW", "Year-End"): -90.0,
    ("USDKRW", "Lunar-New-Year"): -45.0,
    ("USDKRW", "KR-Chuseok"): -45.0,
    ("USDKRW", "KR-Local-Holiday"): -25.0,
    ("USDKRW", "Quarter-End-Q1"): -35.0,
    ("USDKRW", "Quarter-End-Q2"): -35.0,
    ("USDKRW", "Quarter-End-Q3"): -40.0,
    ("USDKRW", "KR-Dividend-Season"): -20.0,
    ("USDKRW", "Month-End"): -15.0,
    ("USDTWD", "Year-End"): -65.0,
    ("USDTWD", "Lunar-New-Year"): -40.0,
    ("USDTWD", "TW-Tomb-Sweeping"): -20.0,
    ("USDTWD", "TW-Dragon-Boat"): -20.0,
    ("USDTWD", "TW-Mid-Autumn"): -25.0,
    ("USDTWD", "TW-Dividend-Season"): -15.0,
    # India & ASEAN
    ("USDINR", "Year-End"): 65.0,
    ("USDINR", "IN-Fiscal-Year-End"): 55.0,
    ("USDINR", "IN-Advance-Tax"): 25.0,
    ("USDINR", "IN-Diwali"): 35.0,
    ("USDINR", "IN-Holi"): 20.0,
    ("USDTHB", "Year-End"): -45.0,
    ("USDTHB", "TH-Songkran"): -30.0,
    ("USDTHB", "TH-Labor-Coronation"): -20.0,
    ("USDIDR", "Year-End"): 70.0,
    ("USDIDR", "ID-Lebaran"): 55.0,
    ("USDIDR", "Lunar-New-Year"): 20.0,
    ("USDMYR", "Year-End"): -40.0,
    ("USDMYR", "Lunar-New-Year"): -25.0,
    ("USDMYR", "MY-Hari-Raya"): -25.0,
    ("USDPHP", "Year-End"): 55.0,
    ("USDPHP", "PH-Holy-Week"): 35.0,
    ("USDPHP", "PH-Christmas"): 40.0,
    # G10 & Non-Asia
    ("AUDUSD", "Year-End"): 60.0,
    ("USDCAD", "Year-End"): -55.0,
    ("USDCHF", "Year-End"): -120.0,
}

GENERIC_TYPE_PRIORS_BPS: dict[str, float] = {
    "Year-End": 85.0,
    "JP-Fiscal-Year-End": -85.0,
    "JP-Fiscal-Half-Year": -50.0,
    "JP-Golden-Week": -35.0,
    "JP-Silver-Week": -25.0,
    "CN-Golden-Week": 65.0,
    "CN-Labor-Day": 45.0,
    "CN-Mid-Autumn": 35.0,
    "CN-Qingming": 25.0,
    "CN-Dragon-Boat": 25.0,
    "HK-Easter-Ching-Ming": 30.0,
    "HK-Mid-Autumn": 25.0,
    "SG-Hari-Raya": -15.0,
    "SG-Deepavali": -15.0,
    "TW-Tomb-Sweeping": -20.0,
    "TW-Dragon-Boat": -20.0,
    "TW-Mid-Autumn": -25.0,
    "IN-Fiscal-Year-End": 55.0,
    "IN-Diwali": 35.0,
    "IN-Holi": 20.0,
    "TH-Songkran": -30.0,
    "TH-Labor-Coronation": -20.0,
    "ID-Lebaran": 55.0,
    "MY-Hari-Raya": -25.0,
    "PH-Holy-Week": 35.0,
    "PH-Christmas": 40.0,
    "US-Corp-Tax": 12.0,
    "CN-Tax-MLF": 15.0,
    "IN-Advance-Tax": 25.0,
    "JP-Gotobi": -8.0,
    "CN-LPR-Liquidity": 10.0,
    "Post-Month-End-Reset": 10.0,
    "KR-Dividend-Season": -20.0,
    "TW-Dividend-Season": -15.0,
    "Tax-Fiscal": 12.0,
    "Seasonality": 8.0,
    "Lunar-New-Year": 60.0,
    "KR-Chuseok": -45.0,
    "KR-Local-Holiday": -25.0,
    "Quarter-End": 35.0,
    "Quarter-End-Q1": 35.0,
    "Quarter-End-Q2": 35.0,
    "Quarter-End-Q3": 35.0,
    "Month-End": 15.0,
    "IMM": 6.0,
    "Holiday": 25.0,
}


def _default_prior_bps(pair: str, signature: str, turn_type: str) -> float:
    clean = _clean_pair_code(pair)
    if (clean, signature) in DEFAULT_PAIR_SIGNATURE_PRIORS_BPS:
        return DEFAULT_PAIR_SIGNATURE_PRIORS_BPS[(clean, signature)]
    if signature.startswith("JP-Gotobi") and (clean, "JP-Gotobi") in DEFAULT_PAIR_SIGNATURE_PRIORS_BPS:
        return DEFAULT_PAIR_SIGNATURE_PRIORS_BPS[(clean, "JP-Gotobi")]
    if (clean, turn_type) in DEFAULT_PAIR_SIGNATURE_PRIORS_BPS:
        return DEFAULT_PAIR_SIGNATURE_PRIORS_BPS[(clean, turn_type)]

    sig_lookup = "JP-Gotobi" if signature.startswith("JP-Gotobi") else signature
    base_val = GENERIC_TYPE_PRIORS_BPS.get(sig_lookup, GENERIC_TYPE_PRIORS_BPS.get(turn_type, 15.0))
    # Orient sign by whether USD is base currency (except CNH/CNY/HKD/INR/IDR/PHP where local squeeze dominates)
    if (
        clean.startswith("USD")
        and clean not in ("USDCNH", "USDCNY", "USDHKD", "USDINR", "USDIDR", "USDPHP")
        and base_val > 0
    ):
        return -abs(base_val)
    return float(base_val)


def _weighted_quantile(values: np.ndarray, weights: np.ndarray, q: float) -> float:
    if len(values) == 0:
        return 0.0
    if len(values) == 1:
        return float(values[0])
    sorter = np.argsort(values)
    v_sorted = values[sorter]
    w_sorted = weights[sorter]
    cum_w = np.cumsum(w_sorted)
    total_w = cum_w[-1]
    if total_w <= 0:
        return float(np.median(v_sorted))
    norm_w = (cum_w - 0.5 * w_sorted) / total_w
    return float(np.interp(q, norm_w, v_sorted))


class TurnPredictor:
    """
    LSEG-aligned FX Turn Predictor and Override Resolver.
    """

    _HIST_CACHE: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    _MINOR_TURN_TYPES: frozenset[str] = frozenset({"Seasonality", "Tax-Fiscal"})

    @staticmethod
    def _select_best_short_tenor(
        series_by_tenor: dict[str, pd.Series | None],
        min_tn_obs: int = 500,
    ) -> tuple[str | None, pd.Series | None]:
        """Select best short cash tenor (TN/ON/SN), avoiding shallow TN shadowing deep ON."""
        order = ("TN", "ON", "SN")
        valid: dict[str, pd.Series] = {}
        for t in order:
            s = series_by_tenor.get(t)
            if s is not None:
                s_clean = pd.to_numeric(s, errors="coerce").dropna()
                if not s_clean.empty:
                    valid[t] = s_clean
        if not valid:
            return None, None
        chosen = max(order, key=lambda t: (len(valid[t]) if t in valid else -1, -order.index(t)))
        if "TN" in valid:
            n_tn = len(valid["TN"])
            if n_tn >= min_tn_obs or len(valid[chosen]) < 2 * n_tn:
                chosen = "TN"
        s_out = valid[chosen].copy()
        s_out.attrs["tenor_type"] = chosen
        return chosen, s_out

    @staticmethod
    def _estimate_baseline_daily(
        df_obs: pd.DataFrame,
        obs_idx: int,
        turn_starts_set: set[dt.date],
        baseline_mode: Literal["causal", "symmetric"] = "causal",
        window: int = 15,
    ) -> float:
        """Estimate baseline non-turn daily carry (pts/day) strictly backward or symmetrically."""
        if baseline_mode == "causal":
            lo = max(0, obs_idx - window)
            hi = max(0, obs_idx - 1)  # [-window, -2]
            win = df_obs.iloc[lo:hi]
            clean_win = win[(~win["v_start"].isin(turn_starts_set)) & (win["period_days"] <= 3)]
            if clean_win.empty:
                fallback = df_obs.iloc[lo:obs_idx]  # [-window, -1], still strictly causal
                clean_win = fallback[fallback["period_days"] <= 3]
                if clean_win.empty:
                    clean_win = fallback
            return float(clean_win["pts_per_day"].median()) if not clean_win.empty else 0.0

        lo = max(0, obs_idx - window)
        hi = min(len(df_obs), obs_idx + window + 1)
        win = df_obs.iloc[lo:hi]
        clean_win = win[
            (~win["v_start"].isin(turn_starts_set))
            & (np.abs(win.index.to_numpy() - obs_idx) > 1)
            & (win["period_days"] <= 3)
        ]
        if clean_win.empty:
            clean_win = win[win.index != obs_idx]
        return float(clean_win["pts_per_day"].median()) if not clean_win.empty else 0.0

    @staticmethod
    def _to_date(val: dt.date | str) -> dt.date:
        if isinstance(val, dt.date) and not isinstance(val, dt.datetime):
            return val
        if isinstance(val, dt.datetime):
            return val.date()
        return dt.date.fromisoformat(str(val)[:10])

    @staticmethod
    def _build_bfix_provenance(
        *,
        hub: Any = None,
        cuts_requested: tuple[str, ...] = (),
        cuts_loaded: tuple[str, ...] = (),
        active_cut: str | None = None,
        timestamp_matched: bool = True,
        window_dispersion_pts: float | None = None,
        close_cut_source: str = "daily_close_proxy",
        roll_tenor_used: str | None = None,
        roll_ticker_used: str | None = None,
        window_agg: str = "median",
        warning: str | None = None,
    ) -> dict[str, Any]:
        """Build canonical BFIX provenance metadata dict attached to short-tenor series."""
        return {
            "bfix_hub": hub.hub_name if hub is not None else None,
            "local_window": hub.local_window if hub is not None else None,
            "bfix_cuts_requested": tuple(cuts_requested),
            "bfix_cuts_loaded": tuple(cuts_loaded),
            "active_cut_used": active_cut,
            "bfix_cut_used": active_cut,
            "timestamp_matched": bool(timestamp_matched),
            "window_agg": str(window_agg or "median").strip().lower(),
            "window_dispersion_pts": window_dispersion_pts,
            "close_cut_source": close_cut_source,
            "roll_tenor_used": roll_tenor_used,
            "roll_ticker_used": roll_ticker_used,
            "roll_is_onshore_basis": bool(hub.roll_is_onshore_basis) if hub is not None else False,
            "warning": warning,
        }

    @classmethod
    def _fetch_generic_short_tenor(
        cls,
        clean: str,
        prefix: str,
        start_dt: dt.date,
        end_dt: dt.date,
        allow_ingest: bool = True,
    ) -> tuple[pd.Series | None, pd.Series | None]:
        """Load generic daily-close short tenor (preferring deep ON over shallow TN)."""
        tenor_tickers = {t: f"{prefix}{t} Curncy" for t in ("TN", "ON", "SN")}
        spot_ticker = f"{clean} Curncy"
        try:
            from src.data import dao

            res = dao.market.ensure_history(
                tuple(list(tenor_tickers.values()) + [spot_ticker]),
                start=start_dt,
                end=end_dt,
                fields=("close_price",),
                allow_ingest=allow_ingest,
                fresh_as_of=end_dt,
            )
            df = res.data if getattr(res, "data", None) is not None else pd.DataFrame()
            if not df.empty:
                spot_s = pd.to_numeric(df[spot_ticker], errors="coerce").dropna() if spot_ticker in df.columns else None
                by_tenor = {t: df[tkr] for t, tkr in tenor_tickers.items() if tkr in df.columns}
                chosen_t, chosen_s = cls._select_best_short_tenor(by_tenor)
                if chosen_s is not None and chosen_t is not None:
                    chosen_s.attrs["bfix_provenance"] = cls._build_bfix_provenance(
                        roll_tenor_used=chosen_t,
                        roll_ticker_used=tenor_tickers[chosen_t],
                    )
                    return chosen_s, (spot_s if spot_s is not None and not spot_s.empty else None)
        except Exception:
            pass
        return None, None

    @classmethod
    def _fallback_generic_short_tenor(
        cls,
        clean: str,
        prefix: str,
        start_dt: dt.date,
        end_dt: dt.date,
        *,
        allow_ingest: bool,
        hub: Any,
        cuts: tuple[str, ...],
        window_agg: str,
        warning: str,
    ) -> tuple[pd.Series | None, pd.Series | None]:
        """Fall back to generic daily-close short tenor and tag timestamp_matched=False."""
        s_tn, s_sp = cls._fetch_generic_short_tenor(clean, prefix, start_dt, end_dt, allow_ingest=allow_ingest)
        if s_tn is not None:
            s_tn = s_tn.copy()
            base_prov = dict(s_tn.attrs.get("bfix_provenance") or {})
            s_tn.attrs["bfix_provenance"] = cls._build_bfix_provenance(
                hub=hub,
                cuts_requested=cuts,
                timestamp_matched=False,
                close_cut_source="daily_close_proxy",
                roll_tenor_used=base_prov.get("roll_tenor_used") or s_tn.attrs.get("tenor_type"),
                roll_ticker_used=base_prov.get("roll_ticker_used"),
                window_agg=window_agg,
                warning=warning,
            )
        return s_tn, s_sp

    @staticmethod
    def _resolve_bfix_short_tenor_spec(
        clean: str,
        prefix: str,
        cut_arg_u: str,
    ) -> tuple[Any, tuple[str, ...], dict[str, str], dict[str, dict[str, list[str]]]]:
        """Resolve hub metadata, cut list, and BFIX spot/roll tickers (Asia hubs + arbitrary explicit cuts)."""
        from src.data.fx_bfix_windows import (
            build_bfix_fwd_tickers,
            build_bfix_spot_ticker,
            get_bfix_hub_window,
            is_explicit_bfix_cut,
            resolve_bfix_cuts,
        )

        hub = None
        try:
            hub = get_bfix_hub_window(clean)
            cuts = resolve_bfix_cuts(clean, close_cut=cut_arg_u)
        except KeyError:
            cuts = (cut_arg_u,) if is_explicit_bfix_cut(cut_arg_u) else ()

        spot_by_cut = {c: build_bfix_spot_ticker(clean, c) for c in cuts}
        roll_by_tenor: dict[str, dict[str, list[str]]] = {}
        for rt in ("TN", "ON", "SN"):
            by_cut: dict[str, list[str]] = {}
            for c in cuts:
                tkrs = build_bfix_fwd_tickers(clean, rt, c, include_outright=False) if hub is not None else [f"{prefix}{rt} {c} Curncy"]
                if tkrs:
                    by_cut[c] = tkrs
            if by_cut:
                roll_by_tenor[rt] = by_cut
        return hub, cuts, spot_by_cut, roll_by_tenor

    @staticmethod
    def _normalize_bfix_cut_request(
        clean: str,
        bfix_cut: str | None,
        use_asia_tn_window: bool,
    ) -> tuple[str | None, bool, bool]:
        """Return ``(normalized_cut, eff_use_asia_window, is_bfix_requested)``."""
        raw_cut = str(bfix_cut).strip().upper() if (bfix_cut is not None and str(bfix_cut).strip() != "") else None
        if raw_cut == "ACTIVE_WINDOW":
            from src.data.fx_bfix_windows import resolve_ui_bfix_cut
            raw_cut, win_flag = resolve_ui_bfix_cut(clean, raw_cut)
            use_asia_tn_window = bool(use_asia_tn_window or win_flag)
        requested = bool(use_asia_tn_window) or (raw_cut is not None and raw_cut not in ("BGN", "DAILY_CLOSE", "GENERIC"))
        return raw_cut, bool(use_asia_tn_window), requested

    @staticmethod
    def _collect_bfix_roll_candidates(
        df: pd.DataFrame,
        cuts: tuple[str, ...],
        spot_map: dict[str, pd.Series],
        roll_by_tenor: dict[str, dict[str, list[str]]],
        *,
        window_agg: str,
        primary_cut: str | None,
    ) -> tuple[dict[str, tuple[dict[str, pd.Series], dict[str, str]]], dict[str, pd.Series]]:
        """Extract non-empty per-cut roll series and preview aggregations per short tenor."""
        from src.data.fx_bfix_windows import aggregate_bfix_window_series

        per_tenor_meta: dict[str, tuple[dict[str, pd.Series], dict[str, str]]] = {}
        cand_series: dict[str, pd.Series] = {}
        for rt in ("TN", "ON", "SN"):
            tmp_s: dict[str, pd.Series] = {}
            tmp_t: dict[str, str] = {}
            for c in cuts:
                for tkr in roll_by_tenor.get(rt, {}).get(c, ()):
                    if tkr in df.columns:
                        ser = pd.to_numeric(df[tkr], errors="coerce").dropna()
                        if not ser.empty:
                            tmp_s[c], tmp_t[c] = ser, tkr
                            break
            if tmp_s:
                per_tenor_meta[rt] = (tmp_s, tmp_t)
                use_c = [c for c in cuts if c in tmp_s and c in spot_map] or list(tmp_s.keys())
                agg_tmp, _, _ = aggregate_bfix_window_series(
                    {c: tmp_s[c] for c in use_c}, window_agg=window_agg, primary_cut=primary_cut
                )
                if not agg_tmp.empty:
                    cand_series[rt] = agg_tmp
        return per_tenor_meta, cand_series

    @classmethod
    def _aggregate_bfix_short_tenor(
        cls, clean: str, prefix: str, df: pd.DataFrame, hub: Any, cuts: tuple[str, ...],
        spot_by_cut: dict[str, str], roll_by_tenor: dict[str, dict[str, list[str]]],
        *, is_single_explicit: bool, window_agg: str, strict_bfix: bool,
    ) -> tuple[pd.Series | None, pd.Series | None]:
        """Select deepest timestamp-matched BFIX short tenor and aggregate across cuts."""
        from src.data.fx_bfix_windows import aggregate_bfix_window_series

        spot_map = {c: s for c, tkr in spot_by_cut.items() if tkr in df.columns for s in (pd.to_numeric(df[tkr], errors="coerce").dropna(),) if not s.empty}
        primary = hub.primary_cut if hub is not None else None
        per_tenor_meta, cand_series = cls._collect_bfix_roll_candidates(
            df, cuts, spot_map, roll_by_tenor, window_agg=window_agg, primary_cut=primary
        )
        chosen_rt, _ = cls._select_best_short_tenor(cand_series)
        if chosen_rt is None:
            return None, None
        tn_map, tkr_map = per_tenor_meta[chosen_rt]
        common = [c for c in cuts if c in tn_map and c in spot_map]
        warning_msg: str | None = None
        if common:
            loaded, ts_matched = tuple(common), True
            tn_agg, tn_disp, active_cut = aggregate_bfix_window_series({c: tn_map[c] for c in loaded}, window_agg=window_agg, primary_cut=primary)
            spot_agg, _, _ = aggregate_bfix_window_series({c: spot_map[c] for c in loaded}, window_agg=window_agg, primary_cut=primary)
        elif strict_bfix:
            return None, None
        else:
            loaded, ts_matched = tuple(c for c in cuts if c in tn_map), False
            tn_agg, tn_disp, active_cut = aggregate_bfix_window_series({c: tn_map[c] for c in loaded}, window_agg=window_agg, primary_cut=primary)
            g_sym = f"{clean} Curncy"
            g_sp = pd.to_numeric(df[g_sym], errors="coerce").dropna() if g_sym in df.columns else pd.Series(dtype=float)
            spot_agg = g_sp if not g_sp.empty else (aggregate_bfix_window_series(spot_map, window_agg=window_agg, primary_cut=primary)[0] if spot_map else None)
            warning_msg = f"BFIX {chosen_rt} cuts {list(loaded)} loaded for {clean}, but matching BFIX spot cut was missing; using fallback spot (timestamp_matched=False)."
        if tn_agg.empty:
            return None, None
        pfx_lbl = (hub.roll_prefix or hub.fwd_prefix) if hub is not None else prefix
        roll_tkr_used = tkr_map[loaded[0]] if len(loaded) == 1 else f"{pfx_lbl}{chosen_rt} {loaded[0]}..{loaded[-1]} Curncy"
        disp_med = round(float(tn_disp.median()), 4) if (tn_disp is not None and not tn_disp.empty) else 0.0
        tn_out = tn_agg.copy()
        tn_out.attrs["tenor_type"] = chosen_rt
        tn_out.attrs["bfix_provenance"] = cls._build_bfix_provenance(
            hub=hub, cuts_requested=cuts, cuts_loaded=loaded, active_cut=active_cut,
            timestamp_matched=ts_matched, window_dispersion_pts=disp_med,
            close_cut_source="explicit_bfix_cut" if is_single_explicit else "explicit_bfix_window",
            roll_tenor_used=chosen_rt, roll_ticker_used=roll_tkr_used, window_agg=window_agg, warning=warning_msg,
        )
        return tn_out, (spot_agg if spot_agg is not None and not spot_agg.empty else None)

    @classmethod
    def _fetch_short_tenor_history(
        cls, pair: str, lookback_years: int = 5, ref_date: dt.date | None = None,
        allow_ingest: bool = True, bfix_cut: str | None = None,
        use_asia_tn_window: bool = False, window_agg: str = "median", strict_bfix: bool = False,
    ) -> tuple[pd.Series | None, pd.Series | None]:
        """Load historical daily TN (or deep ON/SN) and Spot via UnifiedDAO (optional BFIX cut/window)."""
        clean = _clean_pair_code(pair)
        end_dt = ref_date or dt.date.today()
        start_dt = end_dt - dt.timedelta(days=int(lookback_years * 366))
        try:
            from src.strategies.fwdscanner import FWD_TICKER_PREFIX
            prefix = FWD_TICKER_PREFIX.get(clean, clean[3:6] if len(clean) >= 6 else clean)
        except Exception:
            prefix = clean[3:6] if len(clean) >= 6 else clean

        raw_cut, _, bfix_req = cls._normalize_bfix_cut_request(clean, bfix_cut, use_asia_tn_window)
        if not bfix_req:
            return cls._fetch_generic_short_tenor(clean, prefix, start_dt, end_dt, allow_ingest=allow_ingest)

        from src.data import dao
        from src.data.fx_bfix_windows import is_explicit_bfix_cut

        cut_arg_u, agg_norm = raw_cut or "ASIA_TN_WINDOW", str(window_agg or "median").strip().lower()
        hub, cuts, spot_by_cut, roll_by_tenor = cls._resolve_bfix_short_tenor_spec(clean, prefix, cut_arg_u)
        if not cuts or not roll_by_tenor:
            warn = f"No BFIX hub/cuts configured for {clean} ({cut_arg_u}); fell back to daily close." if not cuts else f"Bloomberg publishes no BFIX ON/TN/SN roll series for {clean}; fell back to generic daily close (timestamp_matched=False)."
            return (None, None) if strict_bfix else cls._fallback_generic_short_tenor(
                clean, prefix, start_dt, end_dt, allow_ingest=allow_ingest, hub=hub, cuts=cuts, window_agg=agg_norm, warning=warn
            )
        syms = list(spot_by_cut.values()) + [t for by_c in roll_by_tenor.values() for c in cuts for t in by_c.get(c, ())] + ([] if strict_bfix else [f"{clean} Curncy"])
        try:
            res = dao.market.ensure_history(tuple(dict.fromkeys(syms)), start=start_dt, end=end_dt, fields=("close_price",), allow_ingest=allow_ingest, fresh_as_of=end_dt)
            df = res.data if getattr(res, "data", None) is not None else pd.DataFrame()
        except Exception:
            df = pd.DataFrame()
        tn_out, sp_out = cls._aggregate_bfix_short_tenor(
            clean, prefix, df, hub, cuts, spot_by_cut, roll_by_tenor,
            is_single_explicit=is_explicit_bfix_cut(cut_arg_u), window_agg=agg_norm, strict_bfix=strict_bfix,
        ) if not df.empty else (None, None)
        if tn_out is None:
            return (None, None) if strict_bfix else cls._fallback_generic_short_tenor(
                clean, prefix, start_dt, end_dt, allow_ingest=allow_ingest, hub=hub, cuts=cuts, window_agg=agg_norm,
                warning=f"Requested BFIX short-tenor cuts {list(cuts)} unavailable for {clean}; fell back to generic daily close (timestamp_matched=False).",
            )
        return tn_out, sp_out

    @classmethod
    def measure_historical_turns(
        cls,
        pair: str,
        hist_tn: pd.Series | None = None,
        hist_spot: pd.Series | None = None,
        lookback_years: int = 5,
        ref_date: dt.date | None = None,
        types: list[str] | None = None,
        tenor_type: str | None = None,
        baseline_mode: Literal["causal", "symmetric"] = "causal",
        day_count_norm: Literal["turn_days", "accrual_days"] = "turn_days",
        bfix_cut: str | None = None,
        use_asia_tn_window: bool = False,
        window_agg: str = "median",
        strict_bfix: bool = False,
        allow_ingest: bool = True,
    ) -> list[dict[str, Any]]:
        """
        Extracts realized turn jump premiums from historical TN/ON/SN swap point series.

        Parameters:
        - ``tenor_type``: Explicit ``"TN"``, ``"ON"``, or ``"SN"``; defaults to ``hist_tn.attrs["tenor_type"]`` or ``"TN"``.
        - ``baseline_mode``: ``"causal"`` (default, strictly backward ``[-15, -2]``) or ``"symmetric"`` (``[-15, -2] U [+2, +15]``).
        - ``day_count_norm``: Denominator for ``jump_rate_bps`` (``"turn_days"`` or ``"accrual_days"``).
          Both ``jump_rate_bps`` and ``accrual_jump_rate_bps`` are always recorded.
        - ``bfix_cut`` / ``use_asia_tn_window`` / ``window_agg`` / ``strict_bfix``: Optional Bloomberg BFIX cut controls.
        """
        clean = _clean_pair_code(pair)
        end_dt = ref_date or dt.date.today()
        fetched_from_dao = hist_tn is None
        cut_norm = str(bfix_cut).strip().upper() if (bfix_cut is not None and str(bfix_cut).strip() != "") else None
        agg_norm = str(window_agg or "median").strip().lower()
        bfix_mode = bool(use_asia_tn_window) or (cut_norm is not None and cut_norm not in ("BGN", "DAILY_CLOSE", "GENERIC"))
        cache_key = (
            clean,
            int(lookback_years),
            end_dt.isoformat(),
            baseline_mode,
            day_count_norm,
            str(tenor_type or "AUTO").upper().replace("/", "").strip(),
            cut_norm,
            bool(use_asia_tn_window),
            agg_norm,
            bool(strict_bfix),
        )

        if fetched_from_dao:
            if cache_key in cls._HIST_CACHE:
                cached = [
                    a for a in cls._HIST_CACHE[cache_key]
                    if cls._to_date(a.get("turn_end", a["turn_start"])) <= end_dt
                ]
                if types is not None:
                    return [a for a in cached if a["turn_type"] in set(types)]
                return list(cached)
            if bfix_mode or strict_bfix or not allow_ingest:
                hist_tn, hist_spot = cls._fetch_short_tenor_history(
                    clean,
                    lookback_years=lookback_years,
                    ref_date=end_dt,
                    allow_ingest=allow_ingest,
                    bfix_cut=cut_norm,
                    use_asia_tn_window=use_asia_tn_window,
                    window_agg=agg_norm,
                    strict_bfix=strict_bfix,
                )
            else:
                hist_tn, hist_spot = cls._fetch_short_tenor_history(clean, lookback_years=lookback_years, ref_date=end_dt)

        if hist_tn is None or hist_tn.empty:
            return []

        bfix_prov = dict(getattr(hist_tn, "attrs", {}).get("bfix_provenance") or {})
        if not bfix_prov:
            bfix_prov = cls._build_bfix_provenance(
                cuts_requested=(cut_norm,) if (cut_norm and bfix_mode) else (),
                active_cut=cut_norm if bfix_mode else None,
                close_cut_source="explicit_bfix_cut" if (cut_norm and bfix_mode) else "daily_close_proxy",
                window_agg=agg_norm,
            )
        if strict_bfix and bfix_mode and (hist_spot is None or hist_spot.empty or not bfix_prov.get("timestamp_matched", False)):
            return []

        raw_tenor = tenor_type or hist_tn.attrs.get("tenor_type") or bfix_prov.get("roll_tenor_used") or "TN"
        resolved_tenor = str(raw_tenor).upper().replace("/", "").strip()

        s_tn = hist_tn.dropna().sort_index()
        s_tn.index = pd.to_datetime(s_tn.index).normalize()
        s_spot = None
        if hist_spot is not None and not hist_spot.empty:
            s_spot = hist_spot.dropna().sort_index()
            s_spot.index = pd.to_datetime(s_spot.index).normalize()

        start_dt = s_tn.index[0].date()
        end_hist_dt = min(end_dt, s_tn.index[-1].date() + dt.timedelta(days=10))

        # Build per-observation value window table using tenor-aware settlement alignment
        obs_records: list[dict[str, Any]] = []
        for ts, pts_val in s_tn.items():
            t_obs = ts.date()
            v_start, v_end, p_days = get_short_tenor_value_window(t_obs, pair=clean, tenor=resolved_tenor)
            spot_at_obs = 1.0
            if s_spot is not None and not s_spot.empty:
                if ts in s_spot.index:
                    spot_at_obs = float(s_spot.loc[ts])
                else:
                    prior = s_spot.loc[:ts]
                    spot_at_obs = float(prior.iloc[-1]) if not prior.empty else float(s_spot.iloc[0])

            obs_records.append({
                "trade_date": t_obs,
                "v_start": v_start,
                "v_end": v_end,
                "period_days": p_days,
                "tn_points": float(pts_val),
                "pts_per_day": float(pts_val) / float(p_days),
                "spot": spot_at_obs if spot_at_obs > 0 else 1.0,
            })

        if not obs_records:
            return []

        df_obs = pd.DataFrame(obs_records)
        # Always compute full turn table so baseline exclusion & _HIST_CACHE stay unpolluted by caller types filter
        all_turns = get_turns_in_interval(start_dt, end_hist_dt, pair=clean, types=None)
        turn_starts_set = {t["turn_start"] for t in all_turns}
        allowed_types = set(types) if types is not None else None
        iter_turns = all_turns if fetched_from_dao else [
            t for t in all_turns if allowed_types is None or t["turn_type"] in allowed_types
        ]

        analogs: list[dict[str, Any]] = []
        for t in iter_turns:
            t_start = t["turn_start"]
            t_end = t["turn_end"]
            if t_end > end_dt:
                continue
            matches = df_obs[df_obs["v_start"] == t_start]
            if matches.empty:
                matches = df_obs[(df_obs["v_start"] > t_start) & (df_obs["v_end"] <= t_end)]
            if matches.empty:
                matches = df_obs[(df_obs["v_start"] <= t_start) & (df_obs["v_end"] >= t_end)]
            if matches.empty:
                continue

            row = matches.iloc[0]
            if row["trade_date"] > end_dt:
                continue
            obs_idx = int(matches.index[0])

            baseline_daily = cls._estimate_baseline_daily(
                df_obs, obs_idx, turn_starts_set, baseline_mode=baseline_mode
            )
            normal_pts = baseline_daily * float(row["period_days"])
            excess_pts = float(row["tn_points"]) - normal_pts

            eff_accrual_days = max(1, int(t.get("accrual_days") or row["period_days"]))
            turn_jump_bps = FXForwardPricer.points_to_turn_jump(
                spot=float(row["spot"]),
                points_turn=excess_pts,
                pair=clean,
                turn_days=t["turn_days"],
            )
            accrual_jump_bps = FXForwardPricer.points_to_turn_jump(
                spot=float(row["spot"]),
                points_turn=excess_pts,
                pair=clean,
                turn_days=eff_accrual_days,
            )
            jump_bps = accrual_jump_bps if day_count_norm == "accrual_days" else turn_jump_bps

            analog_entry: dict[str, Any] = {
                "pair": clean,
                "tenor_type": resolved_tenor,
                "trade_date": row["trade_date"],
                "turn_date": t["turn_date"],
                "turn_start": t_start,
                "turn_end": t_end,
                "turn_type": t["turn_type"],
                "signature": t.get("signature", t["turn_type"]),
                "accrual_days": eff_accrual_days,
                "turn_days": t["turn_days"],
                "raw_tn_points": float(round(row["tn_points"], 4)),
                "baseline_daily_pts": float(round(baseline_daily, 4)),
                "jump_points": float(round(excess_pts, 4)),
                "jump_rate_bps": float(round(jump_bps, 2)),
                "accrual_jump_rate_bps": float(round(accrual_jump_bps, 2)),
                "spot": float(row["spot"]),
                "bfix_cut_used": bfix_prov.get("active_cut_used"),
                "timestamp_matched": bool(bfix_prov.get("timestamp_matched", True)),
                "close_cut_source": bfix_prov.get("close_cut_source", "daily_close_proxy"),
                "bfix_hub": bfix_prov.get("bfix_hub"),
                "local_window": bfix_prov.get("local_window"),
                "bfix_cuts_loaded": list(bfix_prov.get("bfix_cuts_loaded") or ()),
                "window_dispersion_pts": bfix_prov.get("window_dispersion_pts"),
                "window_agg": bfix_prov.get("window_agg", agg_norm),
                "roll_ticker_used": bfix_prov.get("roll_ticker_used"),
            }
            if bfix_prov.get("warning"):
                analog_entry["bfix_warning"] = bfix_prov["warning"]
            analogs.append(analog_entry)

        if fetched_from_dao:
            cls._HIST_CACHE[cache_key] = list(analogs)
            if allowed_types is not None:
                return [a for a in analogs if a["turn_type"] in allowed_types]
        return analogs

    @classmethod
    def predict_turn(
        cls,
        pair: str,
        turn: dict[str, Any],
        spot: float,
        historical_turns: list[dict[str, Any]] | None = None,
        ref_date: dt.date | None = None,
        half_life_years: float = 3.0,
        prior_weight: float = 2.0,
        use_default_priors: bool = True,
        day_count_basis: float | None = None,
    ) -> dict[str, Any]:
        """
        Predicts the turn jump rate (bps) and points for a future ``turn`` using strictly
        causal recency-weighted past turns shrunk toward calibrated desk priors.
        """
        clean = _clean_pair_code(pair)
        t_ref = ref_date or dt.date.today()
        sig = str(turn.get("signature") or turn.get("turn_type") or "Month-End")
        ttype = str(turn.get("turn_type") or "Month-End")
        t_days = turn.get("turn_days", 5)
        hl = max(0.25, float(half_life_years))
        prior_bps = _default_prior_bps(clean, sig, ttype)
        eff_prior_weight = max(0.0, float(prior_weight)) if use_default_priors else 0.0

        if historical_turns is None:
            historical_turns = cls.measure_historical_turns(clean, ref_date=t_ref)

        # Strict causal guard: never allow in-flight or future turns into historical analogs
        causal_history = [
            a for a in historical_turns
            if cls._to_date(a["turn_start"]) < t_ref
            and cls._to_date(a.get("turn_end", a["turn_start"])) <= t_ref
            and (a.get("trade_date") is None or cls._to_date(a["trade_date"]) <= t_ref)
        ]

        # Tier 1: exact (pair, signature)
        candidates = [
            a for a in causal_history
            if _clean_pair_code(a.get("pair", clean)) == clean and a.get("signature") == sig
        ]
        match_tier = "pair_signature"

        # Tier 2: fallback (pair, turn_type) only for generic structural turn types
        if not candidates and (sig == ttype or sig.startswith("Quarter-End-Q")):
            candidates = [
                a for a in causal_history
                if _clean_pair_code(a.get("pair", clean)) == clean and a.get("turn_type") == ttype
            ]
            match_tier = "pair_type"

        raw_w_med_bps = np.nan
        if candidates:
            bps_arr = np.array([float(a["jump_rate_bps"]) for a in candidates], dtype=float)
            ages_years = np.array(
                [max(0.0, (t_ref - cls._to_date(a["turn_start"])).days / 365.25) for a in candidates],
                dtype=float,
            )
            weights = np.power(2.0, -ages_years / hl)
            w_med = _weighted_quantile(bps_arr, weights, 0.5)
            w_sum = float(np.sum(weights))
            raw_w_med_bps = w_med
            denom = w_sum + eff_prior_weight
            pred_bps = (w_sum * w_med + eff_prior_weight * prior_bps) / denom if denom > 0 else w_med
            min_bps = float(np.min(bps_arr))
            max_bps = float(np.max(bps_arr))
            source = "historical_similar"
            n_obs = len(candidates)
        elif use_default_priors:
            pred_bps = prior_bps
            min_bps = round(pred_bps * 0.7, 2) if pred_bps >= 0 else round(pred_bps * 1.3, 2)
            max_bps = round(pred_bps * 1.3, 2) if pred_bps >= 0 else round(pred_bps * 0.7, 2)
            source = "model_default"
            match_tier = "prior"
            n_obs = 0
        else:
            pred_bps = 0.0
            min_bps = 0.0
            max_bps = 0.0
            source = "none"
            match_tier = "none"
            n_obs = 0

        pred_pts = FXForwardPricer.turn_jump_to_points(
            spot=spot,
            jump_rate_bps=pred_bps,
            pair=clean,
            turn_days=t_days,
            day_count_basis=day_count_basis,
        )

        return {
            **turn,
            "pair": clean,
            "signature": sig,
            "predicted_rate_bps": float(round(pred_bps, 2)),
            "predicted_points": float(round(pred_pts, 4)),
            "jump_rate_bps": float(round(pred_bps, 2)),
            "jump_points": float(round(pred_pts, 4)),
            "raw_w_med_bps": float(round(raw_w_med_bps, 2)) if np.isfinite(raw_w_med_bps) else None,
            "prior_bps": float(round(prior_bps, 2)),
            "prior_weight": float(eff_prior_weight),
            "half_life_years": float(hl),
            "min_bps": float(round(min_bps, 2)),
            "max_bps": float(round(max_bps, 2)),
            "n_obs": int(n_obs),
            "match_tier": match_tier,
            "source": source,
            "note": f"Predicted from {n_obs} historical {sig} turns" if n_obs > 0 else f"Market baseline prior ({sig})",
            "historical_analogs": candidates,
        }

    # =========================================================================
    # Manual Overrides CRUD & Resolution
    # =========================================================================

    @classmethod
    def load_overrides(cls, path: str | Path | None = None) -> dict[str, Any]:
        target = Path(path) if path is not None else DEFAULT_OVERRIDES_PATH
        if not target.exists():
            return {"by_date": {}, "by_signature": {}}
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return {"by_date": {}, "by_signature": {}}
            return {
                "by_date": data.get("by_date", {}) if isinstance(data.get("by_date"), dict) else {},
                "by_signature": data.get("by_signature", {}) if isinstance(data.get("by_signature"), dict) else {},
            }
        except Exception as e:
            logger.warning(f"Failed to read turn overrides from {target}: {e}")
            return {"by_date": {}, "by_signature": {}}

    @classmethod
    def save_overrides(cls, data: dict[str, Any], path: str | Path | None = None) -> dict[str, Any]:
        target = Path(path) if path is not None else DEFAULT_OVERRIDES_PATH
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "by_date": data.get("by_date", {}),
            "by_signature": data.get("by_signature", {}),
        }
        target.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
        return payload

    @classmethod
    def set_override(
        cls,
        pair: str,
        key: str,
        jump_rate_bps: float | None = None,
        jump_points: float | None = None,
        mode: Literal["date", "signature"] = "date",
        note: str = "",
        path: str | Path | None = None,
    ) -> dict[str, Any]:
        """Persist a manual turn override by specific turn date or by turn signature."""
        if jump_rate_bps is None and jump_points is None:
            raise ValueError("Either jump_rate_bps or jump_points must be provided for set_override")
        clean = _clean_pair_code(pair)
        data = cls.load_overrides(path)
        bucket = "by_date" if mode == "date" else "by_signature"
        pair_map = data.setdefault(bucket, {}).setdefault(clean, {})

        entry: dict[str, Any] = {"note": str(note or "")}
        if jump_rate_bps is not None:
            entry["jump_rate_bps"] = float(jump_rate_bps)
        if jump_points is not None:
            entry["jump_points"] = float(jump_points)

        norm_key = str(key)[:10] if mode == "date" else str(key).strip()
        pair_map[norm_key] = entry
        return cls.save_overrides(data, path)

    @classmethod
    def remove_override(
        cls,
        pair: str,
        key: str,
        mode: Literal["date", "signature"] = "date",
        path: str | Path | None = None,
    ) -> dict[str, Any]:
        """Remove a manual turn override from persistent storage."""
        clean = _clean_pair_code(pair)
        data = cls.load_overrides(path)
        bucket = "by_date" if mode == "date" else "by_signature"
        norm_key = str(key)[:10] if mode == "date" else str(key).strip()
        if clean in data.get(bucket, {}) and norm_key in data[bucket][clean]:
            del data[bucket][clean][norm_key]
        return cls.save_overrides(data, path)

    @classmethod
    def _apply_override_entry(
        cls,
        turn_rec: dict[str, Any],
        override_spec: dict[str, Any] | float | int,
        source_label: str,
        spot: float,
        pair: str,
        day_count_basis: float | None = None,
    ) -> dict[str, Any]:
        t_days = turn_rec.get("turn_days", 5)
        if isinstance(override_spec, (int, float)):
            override_spec = {"jump_rate_bps": float(override_spec)}

        note = override_spec.get("note", turn_rec.get("note", ""))
        if "jump_points" in override_spec and override_spec["jump_points"] is not None:
            j_pts = float(override_spec["jump_points"])
            j_bps = FXForwardPricer.points_to_turn_jump(
                spot=spot,
                points_turn=j_pts,
                pair=pair,
                turn_days=t_days,
                day_count_basis=day_count_basis,
            )
        elif "jump_rate_bps" in override_spec and override_spec["jump_rate_bps"] is not None:
            j_bps = float(override_spec["jump_rate_bps"])
            j_pts = FXForwardPricer.turn_jump_to_points(
                spot=spot,
                jump_rate_bps=j_bps,
                pair=pair,
                turn_days=t_days,
                day_count_basis=day_count_basis,
            )
        else:
            return turn_rec

        return {
            **turn_rec,
            "jump_rate_bps": float(round(j_bps, 2)),
            "jump_points": float(round(j_pts, 4)),
            "source": source_label,
            "note": str(note) if note else f"Manual override ({source_label})",
        }

    @classmethod
    def _build_pillar_brackets(
        cls,
        pillar_dates: list[dt.date | str],
        pillar_points: list[float],
        turns: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        pairs = sorted(
            ((cls._to_date(d), float(p)) for d, p in zip(pillar_dates, pillar_points)),
            key=lambda kv: kv[0],
        )
        dedup: list[tuple[dt.date, float]] = []
        for d_val, p_val in pairs:
            if dedup and dedup[-1][0] == d_val:
                dedup[-1] = (d_val, p_val)
            else:
                dedup.append((d_val, p_val))
        brackets: list[dict[str, Any]] = []
        for idx in range(len(dedup) - 1):
            p_near, pts_near = dedup[idx]
            p_far, pts_far = dedup[idx + 1]
            delta_days = (p_far - p_near).days
            if delta_days <= 0:
                continue
            b_turns = []
            for t in turns:
                tau = FXForwardPricer._resolve_turn_accrual_date(
                    t, cls._to_date(t.get("turn_end") or t["turn_start"])
                )
                if p_near < tau <= p_far:
                    b_turns.append(t)
            brackets.append({
                "p_near": p_near, "p_far": p_far, "pts_near": pts_near, "pts_far": pts_far,
                "delta_days": delta_days, "slope": (pts_far - pts_near) / float(delta_days),
                "turns": b_turns,
            })
        return brackets

    @staticmethod
    def _bracket_ref_slope(
        brackets: list[dict[str, Any]],
        idx: int,
        max_ref_days: int,
        horizon_end: dt.date | None = None,
    ) -> float | None:
        def _is_clean(bracket: dict[str, Any]) -> bool:
            if horizon_end is not None and bracket["p_far"] > horizon_end:
                return False
            return len(bracket["turns"]) == 0 and 3 <= bracket["delta_days"] <= max_ref_days

        before = next((brackets[j]["slope"] for j in range(idx - 1, -1, -1) if _is_clean(brackets[j])), None)
        after = next((brackets[j]["slope"] for j in range(idx + 1, len(brackets)) if _is_clean(brackets[j])), None)
        if before is not None and after is not None:
            return 0.5 * (before + after)
        return before if before is not None else after

    @staticmethod
    def _select_bracket_target(b_turns: list[dict[str, Any]]) -> tuple[dict[str, Any], float] | None:
        if len(b_turns) == 1:
            return b_turns[0], 0.0
        priors = [abs(float(t.get("jump_points", 0.0) or 0.0)) for t in b_turns]
        total_abs = sum(priors)
        if total_abs <= 1e-12:
            return None
        top_i = int(np.argmax(priors))
        if priors[top_i] / total_abs < 0.75:
            return None
        minor_pts = sum(float(b_turns[j].get("jump_points", 0.0) or 0.0) for j in range(len(b_turns)) if j != top_i)
        return b_turns[top_i], minor_pts

    @classmethod
    def strip_live_market_turns(
        cls,
        pair: str,
        spot: float,
        turns: list[dict[str, Any]],
        pillar_dates: list[dt.date | str],
        pillar_points: list[float],
        *,
        day_count_basis: float | None = None,
        max_bracket_days: int = 45,
        max_ref_days: int = 65,
        horizon_end: dt.date | str | None = None,
    ) -> dict[str, dict[str, Any]]:
        """Strip live market-implied turn premiums from short-dated bracketing FX forward pillars."""
        clean = _clean_pair_code(pair)
        if spot <= 0 or not turns or not pillar_dates or not pillar_points or len(pillar_dates) != len(pillar_points) or len(pillar_dates) < 3:
            return {}
        horizon_dt = cls._to_date(horizon_end) if horizon_end is not None else None
        stripped: dict[str, dict[str, Any]] = {}
        brackets = cls._build_pillar_brackets(pillar_dates, pillar_points, turns)
        for idx, br in enumerate(brackets):
            if not br["turns"] or br["delta_days"] > max_bracket_days:
                continue
            ref_slope = cls._bracket_ref_slope(brackets, idx, max_ref_days, horizon_end=horizon_dt)
            selected = cls._select_bracket_target(br["turns"]) if ref_slope is not None else None
            if selected is None or ref_slope is None:
                continue
            target, minor_pts = selected
            excess_pts = (br["pts_far"] - br["pts_near"]) - ref_slope * float(br["delta_days"]) - minor_pts
            jump_bps = FXForwardPricer.points_to_turn_jump(
                spot=spot, points_turn=excess_pts, pair=clean,
                turn_days=target.get("turn_days", 5), day_count_basis=day_count_basis,
            )
            t_key = str(target.get("turn_start") or target.get("turn_date"))[:10]
            stripped[t_key] = {
                "jump_rate_bps": round(float(jump_bps), 2), "jump_points": round(float(excess_pts), 4),
                "bracket_start": str(br["p_near"]), "bracket_end": str(br["p_far"]),
                "baseline_slope": round(float(ref_slope), 4),
                "note": f"Market-implied from {br['p_near']}->{br['p_far']} ({br['delta_days']}d) vs baseline {ref_slope:+.2f} pts/d",
            }
        return stripped

    @staticmethod
    def _normalize_call_overrides(
        turn_overrides: dict[str, Any] | list[dict[str, Any]] | None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        call_by_date: dict[str, Any] = {}
        call_by_sig: dict[str, Any] = {}
        if isinstance(turn_overrides, dict):
            for k, v in turn_overrides.items():
                k_str = str(k).strip()
                if len(k_str) >= 10 and k_str[:4].isdigit() and k_str[4] == "-":
                    call_by_date[k_str[:10]] = v
                else:
                    call_by_sig[k_str] = v
        elif isinstance(turn_overrides, list):
            for item in turn_overrides:
                if isinstance(item, dict):
                    d_key = item.get("turn_start") or item.get("turn_date") or item.get("boundary_date")
                    s_key = item.get("signature") or item.get("turn_type")
                    if d_key is not None:
                        call_by_date[str(d_key)[:10]] = item
                    elif s_key is not None:
                        call_by_sig[str(s_key)] = item
        return call_by_date, call_by_sig

    @classmethod
    def classify_turn_trade_idea(
        cls,
        turn_rec: dict[str, Any],
        *,
        spot: float | None = None,
        pair: str | None = None,
        day_count_basis: float | None = None,
        high_conviction_bps: float = 50.0,
        watch_bps: float = 25.0,
    ) -> dict[str, Any]:
        """Classify a resolved turn's Rich/Cheap spread into a desk-ready trade signal.

        Convention:
          rich_cheap_bps = market_implied_bps - prior_rate_bps.
          - rich_cheap_bps >= +50 bps: market prices the turn too high vs historical prior -> SELL TURN
          - rich_cheap_bps <= -50 bps: market prices the turn too negative/low vs prior -> BUY TURN
          - 25 <= |rich_cheap_bps| < 50 bps: WATCH SELL / WATCH BUY
          - < 25 bps or no live strip: NEUTRAL
        """
        rc_raw = turn_rec.get("rich_cheap_bps")
        implied_raw = turn_rec.get("market_implied_bps")
        if rc_raw is None or implied_raw is None:
            return {
                "trade_signal": "NEUTRAL",
                "trade_conviction": "NONE",
                "trade_action": "Model Prior Only (no live strip)",
                "expected_edge_bps": None,
                "expected_edge_pips": None,
            }

        rc = float(rc_raw)
        abs_rc = abs(rc)
        clean = _clean_pair_code(pair or turn_rec.get("pair") or "USDJPY")
        eff_spot = float(spot) if (spot is not None and float(spot) > 0) else float(turn_rec.get("spot") or 0.0)
        t_days = int(turn_rec.get("turn_days") or turn_rec.get("accrual_days") or 1)
        edge_pips: float | None = None
        if eff_spot > 0:
            edge_pips = round(
                abs(
                    FXForwardPricer.turn_jump_to_points(
                        spot=eff_spot,
                        jump_rate_bps=abs_rc,
                        pair=clean,
                        turn_days=t_days,
                        day_count_basis=day_count_basis,
                    )
                ),
                4,
            )

        if abs_rc >= high_conviction_bps:
            if rc > 0:
                sig = "SELL TURN"
                action = f"Fade Rich Turn (+{abs_rc:.1f} bps vs prior)"
            else:
                sig = "BUY TURN"
                action = f"Fade Cheap Turn (-{abs_rc:.1f} bps vs prior)"
            conviction = "HIGH"
        elif abs_rc >= watch_bps:
            if rc > 0:
                sig = "WATCH SELL"
                action = f"Monitor Rich Turn (+{abs_rc:.1f} bps vs prior)"
            else:
                sig = "WATCH BUY"
                action = f"Monitor Cheap Turn (-{abs_rc:.1f} bps vs prior)"
            conviction = "WATCH"
        else:
            sig = "NEUTRAL"
            action = "Fairly Priced vs Prior"
            conviction = "NONE"

        return {
            "trade_signal": sig,
            "trade_conviction": conviction,
            "trade_action": action,
            "expected_edge_bps": round(abs_rc, 2),
            "expected_edge_pips": edge_pips,
        }

    @classmethod
    def _apply_turn_tiers(
        cls,
        pred: dict[str, Any],
        tiers: dict[str, tuple[str, dict[str, Any]]],
        live_entry: dict[str, Any] | None,
        spot: float,
        clean: str,
        day_count_basis: float | None,
    ) -> dict[str, Any]:
        date_keys = [str(pred.get("turn_start", ""))[:10], str(pred.get("turn_date", ""))[:10], str(pred.get("boundary_date", ""))[:10]]
        sig_keys = [str(pred.get("signature", "")), str(pred.get("turn_type", ""))]
        applied = None
        for keys, map_obj, label in (
            (date_keys, tiers["call_date"], "call_override"),
            (sig_keys, tiers["call_sig"], "call_override"),
            (date_keys, tiers["cfg_date"], "config_date"),
            (sig_keys, tiers["cfg_sig"], "config_signature"),
        ):
            for k in keys:
                if k and k in map_obj:
                    applied = cls._apply_override_entry(pred, map_obj[k], label, spot, clean, day_count_basis)
                    break
            if applied is not None:
                break
        if applied is None and live_entry is not None:
            applied = cls._apply_override_entry(pred, live_entry, "market_implied_live", spot, clean, day_count_basis)
        out = applied if applied is not None else dict(pred)
        prior_bps = float(pred["jump_rate_bps"])
        implied_bps = float(live_entry["jump_rate_bps"]) if live_entry is not None else None
        out["prior_rate_bps"] = round(prior_bps, 2)
        out["prior_points"] = round(float(pred["jump_points"]), 4)
        out["prior_source"] = str(pred.get("source", ""))
        out["market_implied_bps"] = implied_bps
        out["rich_cheap_bps"] = round(implied_bps - prior_bps, 2) if implied_bps is not None else None
        out.update(
            cls.classify_turn_trade_idea(
                out,
                spot=spot,
                pair=clean,
                day_count_basis=day_count_basis,
            )
        )
        return out

    @classmethod
    def resolve_turns(
        cls, pair: str, start_date: dt.date | str, end_date: dt.date | str, spot: float,
        types: list[str] | None = None, turn_overrides: dict[str, Any] | list[dict[str, Any]] | None = None,
        hist_tn: pd.Series | None = None, hist_spot: pd.Series | None = None,
        overrides_path: str | Path | None = None, use_default_priors: bool = True,
        day_count_basis: float | None = None, turn_profile: str | None = None,
        pillar_dates: list[dt.date | str] | None = None, pillar_points: list[float] | None = None,
        historical_turns: list[dict[str, Any]] | None = None,
        half_life_years: float = 3.0, prior_weight: float = 2.0,
        baseline_mode: Literal["causal", "symmetric"] = "causal",
        day_count_norm: Literal["turn_days", "accrual_days"] = "turn_days",
        bfix_cut: str | None = None, use_asia_tn_window: bool = False,
        window_agg: str = "median", strict_bfix: bool = False,
        allow_ingest: bool = True,
    ) -> list[dict[str, Any]]:
        """Resolve turns: call_override > config_date > config_signature > market_implied_live > historical_similar > model_default."""
        clean = _clean_pair_code(pair)
        end_dt = cls._to_date(end_date)
        raw_turns = get_turns_in_interval(start_date, end_dt, pair=clean, types=types, turn_profile=turn_profile)
        if not raw_turns:
            return []
        hist_analogs = (
            historical_turns
            if historical_turns is not None
            else cls.measure_historical_turns(
                clean, hist_tn=hist_tn, hist_spot=hist_spot, ref_date=cls._to_date(start_date),
                baseline_mode=baseline_mode, day_count_norm=day_count_norm,
                bfix_cut=bfix_cut, use_asia_tn_window=use_asia_tn_window,
                window_agg=window_agg, strict_bfix=strict_bfix, allow_ingest=allow_ingest,
            )
        )
        preds = [
            cls.predict_turn(
                pair=clean, turn=t, spot=spot, historical_turns=hist_analogs,
                ref_date=cls._to_date(start_date), half_life_years=half_life_years,
                prior_weight=prior_weight, use_default_priors=use_default_priors, day_count_basis=day_count_basis,
            )
            for t in raw_turns
        ]
        live_stripped = (
            cls.strip_live_market_turns(
                clean, spot, preds, pillar_dates, pillar_points,
                day_count_basis=day_count_basis, horizon_end=end_dt,
            )
            if pillar_dates and pillar_points
            else {}
        )
        cfg = cls.load_overrides(overrides_path)
        call_by_date, call_by_sig = cls._normalize_call_overrides(turn_overrides)
        tiers = {"call_date": call_by_date, "call_sig": call_by_sig, "cfg_date": cfg.get("by_date", {}).get(clean, {}), "cfg_sig": cfg.get("by_signature", {}).get(clean, {})}
        return [
            cls._apply_turn_tiers(
                pred, tiers,
                next((live_stripped[k] for k in (str(pred.get("turn_start", ""))[:10], str(pred.get("turn_date", ""))[:10]) if k in live_stripped), None),
                spot, clean, day_count_basis,
            )
            for pred in preds
        ]

    # =========================================================================
    # Historical Empirical Turn Validity & Countdown Evolution Tracker
    # =========================================================================

    @staticmethod
    def _is_synthetic_fx_forwards(
        fx_wide: pd.DataFrame,
        out: dict[str, pd.Series],
        ref_ratios: pd.DataFrame | None = None,
    ) -> tuple[bool, str]:
        """Detect smooth constant-ratio or sign-inverted synthetic fx_forwards rows."""
        if ref_ratios is not None and not ref_ratios.empty:
            valid_rows = ref_ratios.dropna(thresh=2)
            if len(valid_rows) >= 5:
                med_std = float(valid_rows.std(axis=1, ddof=1).median())
                if np.isfinite(med_std) and med_std < 0.01:
                    return True, f"cross_pair_constant_ratio(med_std={med_std:.2e})"

        if {"1W", "1M"}.issubset(fx_wide.columns):
            pair_df = fx_wide[["1W", "1M"]].dropna()
            pair_df = pair_df[pair_df["1W"].abs() > 1e-6]
            if len(pair_df) >= 10:
                r_std = float((pair_df["1M"] / pair_df["1W"]).std(ddof=1))
                if np.isfinite(r_std) and r_std < 1e-3:
                    return True, f"within_pair_constant_ratio(std={r_std:.2e})"

        if "1M" in fx_wide.columns:
            m1 = fx_wide["1M"].dropna()
            for short_k in ("TN", "ON", "SN"):
                short_s = out.get(short_k)
                if short_s is None or short_s.empty:
                    continue
                joined = pd.concat({"s": short_s, "m1": m1}, axis=1).dropna()
                joined = joined[(joined["s"].abs() > 1e-3) & (joined["m1"].abs() > 1e-2)]
                if len(joined) >= 10:
                    opp_rate = float(np.mean(np.sign(joined["s"]) != np.sign(joined["m1"])))
                    if opp_rate >= 0.70:
                        return True, f"sign_inverted_vs_short_tenor({short_k},opp={opp_rate:.0%})"
        return False, ""

    @classmethod
    def _supplement_fx_forwards_history(
        cls,
        clean: str,
        start_dt: dt.date,
        end_dt: dt.date,
        out: dict[str, pd.Series],
    ) -> bool:
        """Supplement missing 1W-3M pillars from fx_forwards ONLY if quotes pass authenticity checks."""
        from sqlalchemy import text
        from src.data import dao

        peer_pairs = [p for p in ("EURUSD", "USDJPY", "AUDUSD") if p != clean][:2]
        check_pairs = [clean, *peer_pairs]
        with dao.canonical_connection() as conn:
            fx_rows = conn.execute(
                text(
                    "SELECT quote_date, tenor, fwd_points, outright FROM fx_forwards "
                    "WHERE pair = :pair AND quote_date BETWEEN :start_dt AND :end_dt ORDER BY quote_date ASC"
                ),
                {"pair": clean, "start_dt": start_dt, "end_dt": end_dt},
            ).fetchall()
            if not fx_rows:
                return False
            peer_rows = conn.execute(
                text(
                    "SELECT quote_date, pair, tenor, fwd_points FROM fx_forwards "
                    "WHERE pair IN (:p0, :p1, :p2) AND tenor IN ('1W', '1M') "
                    "AND quote_date BETWEEN :start_dt AND :end_dt"
                ),
                {"p0": check_pairs[0], "p1": check_pairs[1], "p2": check_pairs[2], "start_dt": start_dt, "end_dt": end_dt},
            ).fetchall()

        df_fx = pd.DataFrame(fx_rows, columns=["quote_date", "tenor", "fwd_points", "outright"])
        df_fx["fwd_points"] = pd.to_numeric(df_fx["fwd_points"], errors="coerce")
        df_fx["outright"] = pd.to_numeric(df_fx["outright"], errors="coerce")
        df_fx = df_fx.dropna(subset=["fwd_points", "outright"])
        if df_fx.empty:
            return False
        scale = FXForwardPricer.pip_scale(clean)
        df_fx["quote_date"] = pd.to_datetime(df_fx["quote_date"]).dt.normalize()
        df_fx["pips"] = df_fx["fwd_points"] * scale
        df_fx["spot_implied"] = df_fx["outright"] - df_fx["fwd_points"]
        fx_wide = df_fx.pivot_table(index="quote_date", columns="tenor", values="pips", aggfunc="last").sort_index()

        ref_ratios = None
        if peer_rows:
            df_p = pd.DataFrame(peer_rows, columns=["quote_date", "pair", "tenor", "fwd_points"])
            df_p["fwd_points"] = pd.to_numeric(df_p["fwd_points"], errors="coerce")
            piv_p = df_p.pivot_table(index=["quote_date", "pair"], columns="tenor", values="fwd_points", aggfunc="last").dropna()
            if {"1W", "1M"}.issubset(piv_p.columns):
                piv_p = piv_p[piv_p["1W"].abs() > 1e-9]
                if not piv_p.empty:
                    ref_ratios = (piv_p["1M"] / piv_p["1W"]).unstack("pair")

        is_synth, reason = cls._is_synthetic_fx_forwards(fx_wide, out, ref_ratios=ref_ratios)
        if is_synth:
            logger.warning("Rejecting synthetic fx_forwards fallback for %s: %s", clean, reason)
            return False

        if "spot" not in out:
            out["spot"] = df_fx.groupby("quote_date")["spot_implied"].median().sort_index().astype(float)
        added = False
        for t in ("1W", "2W", "1M", "2M", "3M"):
            if t not in out and t in fx_wide.columns and not fx_wide[t].dropna().empty:
                out[t] = fx_wide[t].dropna().astype(float)
                added = True
        return added

    @staticmethod
    def _extract_data_bfix_provenance(data: dict[str, pd.Series]) -> dict[str, Any]:
        """Extract BFIX provenance metadata from ``_fetch_multi_tenor_history`` series attrs."""
        for key in ("TN", "ON", "SN", "spot", "1W", "1M"):
            ser = data.get(key)
            if ser is not None and isinstance(getattr(ser, "attrs", None), dict):
                prov = ser.attrs.get("bfix_provenance")
                if isinstance(prov, dict) and prov:
                    return dict(prov)
        return {}

    @staticmethod
    def _aggregate_bfix_tenor_panel(
        wide: pd.DataFrame,
        t_by_cut: dict[str, dict[str, list[str]]],
        target_cuts: tuple[str, ...],
        *,
        window_agg: str,
        primary: str | None,
        pfx_lbl: str,
    ) -> tuple[dict[str, pd.Series], str | None, float | None, str | None]:
        """Aggregate each tenor across ``target_cuts`` from normalized ``wide`` DataFrame."""
        from src.data.fx_bfix_windows import aggregate_bfix_window_series

        out: dict[str, pd.Series] = {}
        act: str | None = None
        disp_val: float | None = None
        roll_tkr: str | None = None
        for t in ("ON", "TN", "SN", "1W", "2W", "1M", "2M", "3M"):
            cm = {}
            for c in target_cuts:
                for sym in t_by_cut.get(t, {}).get(c, ()):
                    if sym in wide.columns and not wide[sym].dropna().empty:
                        cm[c] = pd.to_numeric(wide[sym], errors="coerce").dropna().astype(float)
                        if t in ("TN", "ON", "SN") and roll_tkr is None:
                            roll_tkr = sym if len(target_cuts) == 1 else f"{pfx_lbl}{t} {target_cuts[0]}..{target_cuts[-1]} Curncy"
                        break
            if cm:
                s_agg, s_disp, s_act = aggregate_bfix_window_series(cm, window_agg=window_agg, primary_cut=primary)
                if not s_agg.empty:
                    out[t] = s_agg.astype(float)
                    act = act or s_act
                    if t == "TN" or (disp_val is None and t in ("ON", "SN", "1M")):
                        disp_val = round(float(s_disp.median()), 4) if not s_disp.empty else 0.0
        return out, act, disp_val, roll_tkr

    @classmethod
    def _fetch_bfix_multi_tenor_history(
        cls, clean: str, prefix: str, start_dt: dt.date, end_dt: dt.date,
        *, cut_arg_u: str, window_agg: str, strict_bfix: bool, allow_ingest: bool,
    ) -> dict[str, pd.Series]:
        """Load timestamp-matched BFIX multi-tenor history (Spot, ON/TN/SN, 1W..3M)."""
        from src.data import dao
        from src.data.fx_bfix_windows import aggregate_bfix_window_series, build_bfix_fwd_tickers, is_explicit_bfix_cut

        hub, cuts, spot_by_cut, roll_by_tenor = cls._resolve_bfix_short_tenor_spec(clean, prefix, cut_arg_u)
        if not cuts:
            return {}
        t_by_cut: dict[str, dict[str, list[str]]] = dict(roll_by_tenor)
        for ft in ("1W", "2W", "1M", "2M", "3M"):
            t_by_cut[ft] = {c: (build_bfix_fwd_tickers(clean, ft, c, include_outright=False) if hub else [f"{prefix}{ft} {c} Curncy"]) for c in cuts}
        all_syms = tuple(dict.fromkeys(list(spot_by_cut.values()) + [s for m in t_by_cut.values() for c in cuts for s in m.get(c, ())]))
        res = dao.market.ensure_history(all_syms, start=start_dt, end=end_dt, fields=("close_price",), allow_ingest=allow_ingest, fresh_as_of=end_dt)
        wide = res.data if getattr(res, "data", None) is not None else pd.DataFrame()
        if wide.empty:
            return {}
        wide = wide.copy()
        wide.index = pd.to_datetime(wide.index).normalize()
        wide = wide.sort_index()
        spot_map = {c: s for c, tkr in spot_by_cut.items() if tkr in wide.columns for s in (pd.to_numeric(wide[tkr], errors="coerce").dropna().astype(float),) if not s.empty}
        loaded_cuts = tuple(c for c in cuts if c in spot_map)
        if strict_bfix and not loaded_cuts:
            return {}
        primary = hub.primary_cut if hub is not None else None
        pfx_lbl = (hub.roll_prefix or hub.fwd_prefix) if hub is not None else prefix
        out, act_t, disp_val, roll_tkr = cls._aggregate_bfix_tenor_panel(
            wide, t_by_cut, loaded_cuts or cuts, window_agg=window_agg, primary=primary, pfx_lbl=pfx_lbl
        )
        act_sp = None
        if spot_map:
            sp_agg, _, act_sp = aggregate_bfix_window_series(spot_map, window_agg=window_agg, primary_cut=primary)
            if not sp_agg.empty:
                out["spot"] = sp_agg.astype(float)
        prov = cls._build_bfix_provenance(
            hub=hub, cuts_requested=cuts, cuts_loaded=loaded_cuts, active_cut=act_sp or act_t,
            timestamp_matched=bool(loaded_cuts), window_dispersion_pts=disp_val,
            close_cut_source="explicit_bfix_cut" if is_explicit_bfix_cut(cut_arg_u) else "explicit_bfix_window",
            roll_ticker_used=roll_tkr, window_agg=window_agg,
        )
        for ser in out.values():
            ser.attrs["bfix_provenance"] = dict(prov)
        return out

    @classmethod
    def _fetch_multi_tenor_history(
        cls,
        pair: str,
        lookback_years: int = 5,
        ref_date: dt.date | None = None,
        bfix_cut: str | None = None,
        use_asia_tn_window: bool = False,
        window_agg: str = "median",
        strict_bfix: bool = False,
        allow_ingest: bool = False,
    ) -> dict[str, pd.Series]:
        """Load historical daily Spot, ON, TN, SN, 1W, 2W, 1M, 2M, and 3M series via UnifiedDAO."""
        clean = _clean_pair_code(pair)
        end_dt = ref_date or dt.date.today()
        start_dt = end_dt - dt.timedelta(days=int(lookback_years * 366))
        try:
            from src.strategies.fwdscanner import FWD_TICKER_PREFIX
            prefix = FWD_TICKER_PREFIX.get(clean, clean[3:6] if len(clean) >= 6 else clean)
        except Exception:
            prefix = clean[3:6] if len(clean) >= 6 else clean

        raw_cut, _, bfix_req = cls._normalize_bfix_cut_request(clean, bfix_cut, use_asia_tn_window)
        agg_norm = str(window_agg or "median").strip().lower()
        if bfix_req:
            try:
                bfix_out = cls._fetch_bfix_multi_tenor_history(
                    clean, prefix, start_dt, end_dt,
                    cut_arg_u=raw_cut or "ASIA_TN_WINDOW", window_agg=agg_norm,
                    strict_bfix=strict_bfix, allow_ingest=allow_ingest,
                )
                if bfix_out or strict_bfix:
                    return bfix_out
            except Exception as exc:
                logger.debug("BFIX multi-tenor history fetch failed for %s: %s", clean, exc)
                if strict_bfix:
                    return {}

        spot_ticker = f"{clean} Curncy"
        tenors = ("ON", "TN", "SN", "1W", "2W", "1M", "2M", "3M")
        candidates = {t: [f"{prefix}{t} Curncy", f"{prefix}+{t} Curncy"] for t in tenors}
        all_syms = sorted({spot_ticker, *(sym for cands in candidates.values() for sym in cands)})
        out: dict[str, pd.Series] = {}
        try:
            from src.data import dao

            res = dao.market.ensure_history(
                tuple(all_syms), start=start_dt, end=end_dt, fields=("close_price",), allow_ingest=allow_ingest
            )
            wide = res.data if getattr(res, "data", None) is not None else pd.DataFrame()
            if not wide.empty:
                wide = wide.copy()
                wide.index = pd.to_datetime(wide.index).normalize()
                wide = wide.sort_index()
                if spot_ticker in wide.columns and not wide[spot_ticker].dropna().empty:
                    out["spot"] = pd.to_numeric(wide[spot_ticker], errors="coerce").dropna().astype(float)
                for t in tenors:
                    for sym in candidates[t]:
                        if sym in wide.columns and not wide[sym].dropna().empty:
                            out[t] = pd.to_numeric(wide[sym], errors="coerce").dropna().astype(float)
                            break
            if not {"1W", "1M"}.issubset(out.keys()):
                cls._supplement_fx_forwards_history(clean, start_dt, end_dt, out)
        except Exception as exc:
            logger.debug("Multi-tenor history fetch failed for %s: %s", clean, exc)
        if out and bfix_req:
            fb_prov = cls._build_bfix_provenance(
                timestamp_matched=False,
                close_cut_source="daily_close_proxy",
                window_agg=agg_norm,
                warning=f"Requested BFIX cut {raw_cut or 'ASIA_TN_WINDOW'} unavailable for {clean}; fell back to generic daily close.",
            )
            for ser in out.values():
                ser.attrs["bfix_provenance"] = dict(fb_prov)
        return out

    @staticmethod
    def _two_sided_t_pvalue(t_stat: float, n_obs: int) -> float:
        """Compute exact two-sided Student-t p-value with normal asymptotic fallback."""
        import math

        if n_obs <= 1 or not np.isfinite(t_stat):
            return 1.0
        try:
            from scipy import stats

            return float(2.0 * stats.t.sf(abs(t_stat), df=n_obs - 1))
        except Exception:
            return float(math.erfc(abs(t_stat) / math.sqrt(2.0)))

    @classmethod
    def _aggregate_validity_stats(
        cls,
        df_events: pd.DataFrame,
        group_cols: list[str],
        bps_col: str,
        pts_col: str,
        z_col: str,
    ) -> pd.DataFrame:
        """Aggregate per-event turn deviations into statistical validity metrics."""
        import math

        if df_events.empty:
            return pd.DataFrame()

        rows: list[dict[str, Any]] = []
        for keys, grp in df_events.groupby(group_cols):
            if not isinstance(keys, tuple):
                keys = (keys,)
            key_dict = dict(zip(group_cols, keys))
            vals_bps = pd.to_numeric(grp[bps_col], errors="coerce").dropna().to_numpy(dtype=float)
            vals_pts = pd.to_numeric(grp[pts_col], errors="coerce").dropna().to_numpy(dtype=float)
            vals_z = pd.to_numeric(grp[z_col], errors="coerce").dropna().to_numpy(dtype=float)
            n = len(vals_bps)
            if n == 0:
                continue
            med_bps = float(np.median(vals_bps))
            mean_bps = float(np.mean(vals_bps))
            med_pts = float(np.median(vals_pts)) if len(vals_pts) else 0.0
            mean_pts = float(np.mean(vals_pts)) if len(vals_pts) else 0.0
            std_bps = float(np.std(vals_bps, ddof=1)) if n > 1 else 0.0
            t_stat = (mean_bps / (std_bps / math.sqrt(n))) if (n > 1 and std_bps > 1e-9) else 0.0
            p_val = cls._two_sided_t_pvalue(t_stat, n)
            sign_ref = 1.0 if med_bps >= 0 else -1.0
            sign_consist = float(np.mean((vals_bps * sign_ref) > 0) * 100.0)
            med_z = float(np.median(vals_z)) if len(vals_z) else 0.0

            if (n >= 3 and p_val < 0.05) or (n >= 3 and abs(t_stat) >= 2.0):
                status = "VALID_SIGNIFICANT"
            elif (sign_consist >= 70.0 and abs(med_bps) >= 10.0) or (n == 1 and abs(med_z) >= 2.0):
                status = "DIRECTIONAL"
            else:
                status = "WEAK_OR_NOISE"

            rows.append({
                **key_dict,
                "n_obs": int(n),
                "median_pts": round(med_pts, 4),
                "mean_pts": round(mean_pts, 4),
                "median_bps": round(med_bps, 2),
                "mean_bps": round(mean_bps, 2),
                "std_bps": round(std_bps, 2),
                "t_stat": round(t_stat, 2),
                "p_value": round(p_val, 4),
                "sign_consistency_pct": round(sign_consist, 1),
                "median_event_z": round(med_z, 2),
                "validity_status": status,
            })

        df_out = pd.DataFrame(rows)
        if not df_out.empty:
            sort_col = "median_event_z"
            df_out["_abs_sort"] = df_out["t_stat"].abs() + df_out[sort_col].abs() * 0.25
            df_out = df_out.sort_values(["n_obs", "_abs_sort"], ascending=[False, False]).drop(columns=["_abs_sort"]).reset_index(drop=True)
        return df_out

    @classmethod
    def _build_pillar_calendar_table(
        cls,
        dates_idx: pd.DatetimeIndex,
        pair: str,
        tenors: tuple[str, ...] = ("Spot", "1W", "1M"),
    ) -> dict[dt.date, dict[str, dt.date]]:
        """Precompute LSEG settlement value dates for unique trade dates once for fast cross-horizon analysis."""
        from src.strategies.turn_detector import get_standard_pillar_dates

        out: dict[dt.date, dict[str, dt.date]] = {}
        req = list(tenors)
        for ts in dates_idx:
            d = ts.date()
            if d not in out:
                out[d] = get_standard_pillar_dates(d, pair, tenors=req)
        return out

    @classmethod
    def validate_historical_turns(
        cls,
        pair: str,
        lookback_years: int = 5,
        ref_date: dt.date | None = None,
        turn_profile: str | None = None,
        neighbor_window: int = 15,
        hist_data: dict[str, pd.Series] | None = None,
        bfix_cut: str | None = None,
        use_asia_tn_window: bool = False,
        window_agg: str = "median",
        strict_bfix: bool = False,
        allow_ingest: bool = False,
    ) -> dict[str, Any]:
        """
        Test empirical validity of detected turns by measuring special-date deviations
        against neighboring baseline dates on both T/N and 1W/1M entry steps.
        """
        clean = _clean_pair_code(pair)
        end_dt = ref_date or dt.date.today()
        if hist_data is not None:
            data = hist_data
        elif bfix_cut is not None or use_asia_tn_window or strict_bfix or allow_ingest:
            data = cls._fetch_multi_tenor_history(
                clean, lookback_years=lookback_years, ref_date=end_dt,
                bfix_cut=bfix_cut, use_asia_tn_window=use_asia_tn_window,
                window_agg=window_agg, strict_bfix=strict_bfix, allow_ingest=allow_ingest,
            )
        else:
            data = cls._fetch_multi_tenor_history(clean, lookback_years=lookback_years, ref_date=end_dt)
        bfix_prov = cls._extract_data_bfix_provenance(data)
        spot_s = data.get("spot")
        short_tenor, tn_s = cls._select_best_short_tenor(data)

        # ── A. Short-Tenor (TN/ON/SN) Direct Special-Date vs Neighboring-Dates Test ──
        tn_events_rows: list[dict[str, Any]] = []
        if tn_s is not None and not tn_s.empty and short_tenor is not None:
            s_tn = tn_s.dropna().sort_index()
            s_tn.index = pd.to_datetime(s_tn.index).normalize()
            start_h = s_tn.index[0].date()
            end_h = min(end_dt, s_tn.index[-1].date() + dt.timedelta(days=10))

            obs_list: list[dict[str, Any]] = []
            for ts, val in s_tn.items():
                t_obs = ts.date()
                v_start, v_end, p_days = get_short_tenor_value_window(t_obs, pair=clean, tenor=short_tenor)
                sp_val = 1.0
                if spot_s is not None and not spot_s.empty:
                    prior = spot_s.loc[:ts].dropna()
                    sp_val = float(prior.iloc[-1]) if not prior.empty else float(spot_s.iloc[0])
                obs_list.append({
                    "trade_date": t_obs,
                    "v_start": v_start,
                    "v_end": v_end,
                    "period_days": p_days,
                    "tn_points": float(val),
                    "pts_per_day": float(val) / float(p_days),
                    "spot": sp_val if sp_val > 0 else 1.0,
                })

            df_obs = pd.DataFrame(obs_list)
            turns_in_hist = get_turns_in_interval(start_h, end_h, pair=clean, turn_profile=turn_profile)
            turn_starts = {t["turn_start"] for t in turns_in_hist}

            for t in turns_in_hist:
                t_start, t_end = t["turn_start"], t["turn_end"]
                matches = df_obs[df_obs["v_start"] == t_start]
                if matches.empty:
                    matches = df_obs[(df_obs["v_start"] > t_start) & (df_obs["v_end"] <= t_end)]
                if matches.empty:
                    matches = df_obs[(df_obs["v_start"] <= t_start) & (df_obs["v_end"] >= t_end)]
                if matches.empty:
                    continue
                row = matches.iloc[0]
                obs_idx = int(matches.index[0])

                lo = max(0, obs_idx - neighbor_window)
                hi = min(len(df_obs), obs_idx + neighbor_window + 1)
                win = df_obs.iloc[lo:hi]
                neigh = win[
                    (~win["v_start"].isin(turn_starts))
                    & (win.index != obs_idx)
                    & (win["period_days"] <= 3)
                ]
                if neigh.empty:
                    neigh = win[win.index != obs_idx]

                neigh_rates = neigh["pts_per_day"].to_numpy(dtype=float) if not neigh.empty else np.array([0.0])
                base_daily = float(np.median(neigh_rates))
                mad = float(np.median(np.abs(neigh_rates - base_daily))) * 1.4826
                std_n = float(np.std(neigh_rates, ddof=1)) if len(neigh_rates) > 1 else 0.0
                scale_n = max(mad, std_n, 1e-6)
                event_z = (float(row["pts_per_day"]) - base_daily) / scale_n

                excess_pts = float(row["tn_points"]) - base_daily * float(row["period_days"])
                eff_turn_days = int(t.get("accrual_days") or row["period_days"])
                jump_bps = FXForwardPricer.points_to_turn_jump(
                    spot=float(row["spot"]),
                    points_turn=excess_pts,
                    pair=clean,
                    turn_days=eff_turn_days,
                )
                tn_events_rows.append({
                    "pair": clean,
                    "trade_date": row["trade_date"],
                    "turn_date": t["turn_date"],
                    "turn_start": t_start,
                    "turn_end": t_end,
                    "turn_type": t["turn_type"],
                    "turn_driver": t.get("turn_driver", ""),
                    "signature": t.get("signature", t["turn_type"]),
                    "turn_days": int(t["turn_days"]),
                    "tn_points": round(float(row["tn_points"]), 4),
                    "neighbor_baseline_daily": round(base_daily, 4),
                    "jump_points": round(excess_pts, 4),
                    "jump_rate_bps": round(jump_bps, 2),
                    "event_z": round(event_z, 2),
                    "spot": round(float(row["spot"]), 4),
                })

        tn_events_df = pd.DataFrame(tn_events_rows)
        tn_validity_df = cls._aggregate_validity_stats(
            tn_events_df,
            group_cols=["signature", "turn_type"],
            bps_col="jump_rate_bps",
            pts_col="jump_points",
            z_col="event_z",
        )

        # ── B. Multi-Horizon (1M & 1W) Entry-Step Validity Test ──────────
        tenor_events_rows: list[dict[str, Any]] = []
        avail_horizons = [h for h in ("1M", "1W") if h in data and not data[h].dropna().empty]
        if avail_horizons:
            union_idx = pd.DatetimeIndex(sorted({ts for h in avail_horizons for ts in data[h].dropna().index}))
            pillar_cal = cls._build_pillar_calendar_table(union_idx, clean, tenors=("Spot", "1W", "1M"))

            start_t = union_idx[0].date()
            end_t = min(end_dt + dt.timedelta(days=40), union_idx[-1].date() + dt.timedelta(days=40))
            turns_t = get_turns_in_interval(start_t, end_t, pair=clean, turn_profile=turn_profile)

            for horizon in avail_horizons:
                s_h = data[horizon].dropna().sort_index()
                s_h.index = pd.to_datetime(s_h.index).normalize()
                dates_arr = [ts.date() for ts in s_h.index]
                pts_arr = s_h.to_numpy(dtype=float)
                m_dates = [pillar_cal[d][horizon] for d in dates_arr]
                sp_dates = [pillar_cal[d]["Spot"] for d in dates_arr]
                days_arr = np.array([max(1, (md - sd).days) for md, sd in zip(m_dates, sp_dates)], dtype=float)
                daily_arr = pts_arr / days_arr

                for turn in turns_t:
                    t_start = turn["turn_start"]
                    # Locate first entry index where horizon crosses t_start
                    enter_idx = None
                    for i in range(1, len(dates_arr)):
                        if sp_dates[i] <= t_start < m_dates[i] and m_dates[i - 1] <= t_start:
                            enter_idx = i
                            break
                    if enter_idx is None or enter_idx < 3:
                        continue

                    pre_lo = max(0, enter_idx - 5)
                    pre_rates = daily_arr[pre_lo:enter_idx]
                    post_hi = min(len(dates_arr), enter_idx + 3)
                    post_indices = [j for j in range(enter_idx, post_hi) if sp_dates[j] <= t_start < m_dates[j]]
                    if not len(pre_rates) or not post_indices:
                        continue

                    pre_daily = float(np.median(pre_rates))
                    pre_resid = pts_arr[pre_lo:enter_idx] - pre_daily * days_arr[pre_lo:enter_idx]
                    resid_std = max(float(np.std(pre_resid, ddof=1)) if len(pre_resid) > 1 else 0.0, 1e-4)

                    post_jumps = pts_arr[post_indices] - pre_daily * days_arr[post_indices]
                    entry_jump_pts = float(np.median(post_jumps))
                    entry_z = entry_jump_pts / resid_std

                    ts_enter = s_h.index[enter_idx]
                    sp_enter = 1.0
                    if spot_s is not None and not spot_s.empty:
                        prior = spot_s.loc[:ts_enter].dropna()
                        sp_enter = float(prior.iloc[-1]) if not prior.empty else float(spot_s.iloc[0])

                    entry_jump_bps = FXForwardPricer.points_to_turn_jump(
                        spot=sp_enter if sp_enter > 0 else 1.0,
                        points_turn=entry_jump_pts,
                        pair=clean,
                        turn_days=int(turn.get("accrual_days") or turn["turn_days"]),
                    )
                    tenor_events_rows.append({
                        "pair": clean,
                        "horizon": horizon,
                        "enter_date": dates_arr[enter_idx],
                        "turn_start": t_start,
                        "turn_type": turn["turn_type"],
                        "signature": turn.get("signature", turn["turn_type"]),
                        "entry_jump_pts": round(entry_jump_pts, 4),
                        "entry_jump_bps": round(entry_jump_bps, 2),
                        "entry_z": round(entry_z, 2),
                    })

        tenor_events_df = pd.DataFrame(tenor_events_rows)
        tenor_validity_df = cls._aggregate_validity_stats(
            tenor_events_df,
            group_cols=["horizon", "signature", "turn_type"],
            bps_col="entry_jump_bps",
            pts_col="entry_jump_pts",
            z_col="entry_z",
        )

        return {
            "pair": clean,
            "source_tenor": short_tenor or "",
            "bfix_provenance": bfix_prov,
            "tn_events_df": tn_events_df,
            "tn_validity_df": tn_validity_df,
            "tenor_events_df": tenor_events_df,
            "tenor_validity_df": tenor_validity_df,
        }

    @classmethod
    def track_turn_evolution(
        cls,
        pair: str,
        signature: str | None = None,
        turn_date: dt.date | str | None = None,
        lookback_years: int = 5,
        ref_date: dt.date | None = None,
        turn_profile: str | None = "core",
        max_bdays_before: int = 25,
        hist_data: dict[str, pd.Series] | None = None,
        strip_minor_turns: bool = False,
        bfix_cut: str | None = None,
        use_asia_tn_window: bool = False,
        window_agg: str = "median",
        strict_bfix: bool = False,
        allow_ingest: bool = False,
    ) -> dict[str, Any]:
        """
        Track how a turn evolves in forward pricing across horizons:
        1M implied -> 1W implied -> daily countdown into the turn -> S/N, T/N, O/N cash realization.
        """
        clean = _clean_pair_code(pair)
        end_dt = ref_date or dt.date.today()
        if hist_data is not None:
            data = hist_data
        elif bfix_cut is not None or use_asia_tn_window or strict_bfix or allow_ingest:
            data = cls._fetch_multi_tenor_history(
                clean, lookback_years=lookback_years, ref_date=end_dt,
                bfix_cut=bfix_cut, use_asia_tn_window=use_asia_tn_window,
                window_agg=window_agg, strict_bfix=strict_bfix, allow_ingest=allow_ingest,
            )
        else:
            data = cls._fetch_multi_tenor_history(clean, lookback_years=lookback_years, ref_date=end_dt)
        bfix_prov = cls._extract_data_bfix_provenance(data)

        spot_s = data.get("spot")
        tn_s = data.get("TN")
        sn_s = data.get("SN")
        on_s = data.get("ON")
        s_1w = data.get("1W")
        s_2w = data.get("2W")
        s_1m = data.get("1M")
        s_2m = data.get("2M")
        s_3m = data.get("3M")

        all_series = [
            s for s in (spot_s, tn_s, sn_s, on_s, s_1w, s_2w, s_1m, s_2m, s_3m)
            if s is not None and not s.empty
        ]
        if not all_series:
            return {
                "pair": clean,
                "n_events": 0,
                "bfix_provenance": bfix_prov,
                "daily_evolution_df": pd.DataFrame(),
                "checkpoints_df": pd.DataFrame(),
                "signature_evolution_df": pd.DataFrame(),
            }

        df_market = pd.DataFrame({k: s for k, s in data.items() if s is not None and not s.empty}).sort_index()
        df_market.index = pd.to_datetime(df_market.index).normalize()
        trade_dates = [ts.date() for ts in df_market.index]
        pillar_cal = cls._build_pillar_calendar_table(
            df_market.index,
            clean,
            tenors=("Spot", "ON", "TN", "SN", "1W", "2W", "1M", "2M", "3M"),
        )

        start_h = trade_dates[0]
        end_h = min(end_dt, trade_dates[-1] + dt.timedelta(days=5))
        all_turns = get_turns_in_interval(start_h, end_h, pair=clean, turn_profile=turn_profile)
        all_turn_starts = {t["turn_start"] for t in all_turns}
        core_turns = get_turns_in_interval(start_h, end_h + dt.timedelta(days=45), pair=clean, turn_profile="core")
        core_turn_starts = {t["turn_start"] for t in core_turns}
        major_turn_starts = {
            t["turn_start"]
            for t in core_turns
            if t.get("turn_type") in ("Year-End", "Quarter-End", "Holiday")
        }
        cb_dates = get_cb_dates_for_pair(clean)

        # Precompute non-turn baseline daily rates for short cash tenors (TN / SN / ON)
        short_vstarts: dict[int, dt.date] = {}
        short_vends: dict[int, dt.date] = {}
        short_days: dict[int, int] = {}
        for idx, td in enumerate(trade_dates):
            vs, ve, p_d = get_tn_value_window(td, pair=clean)
            short_vstarts[idx] = vs
            short_vends[idx] = ve
            short_days[idx] = p_d

        # Filter target turns by signature and/or turn_date
        target_td = cls._to_date(turn_date) if turn_date else None
        selected_turns = []
        for t in all_turns:
            if signature and t.get("signature") != signature and t.get("turn_type") != signature:
                continue
            if target_td and t["turn_start"] != target_td and t["turn_date"] != target_td:
                continue
            selected_turns.append(t)

        evo_rows: list[dict[str, Any]] = []
        checkpoint_rows: list[dict[str, Any]] = []

        for turn in selected_turns:
            t_start = turn["turn_start"]
            t_end = turn["turn_end"]
            accrual_days = max(1, int(turn.get("accrual_days") or (t_end - t_start).days))
            sig = str(turn.get("signature") or turn["turn_type"])
            is_minor_turn = turn["turn_type"] in cls._MINOR_TURN_TYPES
            allow_strip = (not is_minor_turn) or strip_minor_turns

            # Anchor index (bdays_to_turn == 0 = T/N crossing date)
            anchor_idx = None
            for idx in range(len(trade_dates)):
                if short_vstarts[idx] == t_start:
                    anchor_idx = idx
                    break
            if anchor_idx is None:
                for idx in range(len(trade_dates)):
                    if t_start < short_vstarts[idx] and short_vends[idx] <= t_end:
                        anchor_idx = idx
                        break
            if anchor_idx is None:
                for idx in range(len(trade_dates)):
                    if short_vstarts[idx] <= t_start <= short_vends[idx]:
                        anchor_idx = idx
                        break
            if anchor_idx is None:
                continue

            # Neighborhood non-turn baselines around anchor_idx (excluding turn & anchor dates)
            def _neighbor_daily_rate(col_name: str, vstart_shift: int = 0, half_win: int = 10) -> float:
                if col_name not in df_market.columns:
                    return 0.0
                for hw in (half_win, 15):
                    rates = []
                    for j in range(max(0, anchor_idx - hw), min(len(trade_dates), anchor_idx + hw + 1)):
                        if j == anchor_idx:
                            continue
                        v_idx = min(max(j + vstart_shift, 0), len(trade_dates) - 1)
                        if (
                            short_vstarts.get(v_idx) in all_turn_starts
                            or short_vstarts.get(v_idx) in core_turn_starts
                            or short_days.get(v_idx, 1) > 3
                        ):
                            continue
                        val = df_market[col_name].iloc[j]
                        if pd.notna(val):
                            rates.append(float(val) / float(short_days.get(v_idx, 1)))
                    if rates:
                        return float(np.median(rates))
                return 0.0

            base_tn_daily = _neighbor_daily_rate("TN", 0, half_win=10)
            base_on_daily = _neighbor_daily_rate("ON", -1, half_win=10)

            def _has_other_major_turn(lo_d: dt.date, hi_d: dt.date) -> bool:
                return any(mt_s != t_start and lo_d <= mt_s < hi_d for mt_s in major_turn_starts)

            event_series: list[dict[str, Any]] = []
            lo_i = max(0, anchor_idx - max_bdays_before)
            hi_i = min(len(trade_dates), anchor_idx + 2)

            for i in range(lo_i, hi_i):
                b_to = i - anchor_idx
                td = trade_dates[i]
                ts_i = df_market.index[i]
                row = df_market.iloc[i]
                p_i = pillar_cal[td]
                sp_d = p_i["Spot"]

                sp_i = float(row["spot"]) if ("spot" in row and pd.notna(row["spot"]) and row["spot"] > 0) else 1.0
                if sp_i == 1.0 and spot_s is not None and not spot_s.empty:
                    prior_s = spot_s.loc[:ts_i].dropna()
                    if not prior_s.empty:
                        sp_i = float(prior_s.iloc[-1])

                # Helper for tenor days Spot -> M_tenor
                def _tdays(h_name: str) -> int:
                    return max(1, (p_i[h_name] - sp_d).days) if h_name in p_i else 0

                # ── 1W Stage (Spot <= turn_start < 1W): strip using same-day post-turn carry (prefer 1M) ──
                imp_1w_pts = np.nan
                imp_1w_bps = np.nan
                c_post_1w = np.nan
                overlap_1w = False
                m_1w_active = p_i.get("1W")
                if allow_strip and "1W" in row and pd.notna(row["1W"]) and m_1w_active is not None and sp_d <= t_start < m_1w_active:
                    d_1w = _tdays("1W")
                    v_1w = float(row["1W"])
                    overlap_1w = _has_other_major_turn(sp_d, m_1w_active)
                    next_col = None
                    if (
                        "1M" in row
                        and pd.notna(row["1M"])
                        and "1M" in p_i
                        and (_tdays("1M") - d_1w) >= 10
                    ):
                        next_col = "1M"
                    elif (
                        "2W" in row
                        and pd.notna(row["2W"])
                        and "2W" in p_i
                        and (_tdays("2W") - d_1w) >= 5
                        and not _has_other_major_turn(m_1w_active, p_i["2W"])
                    ):
                        next_col = "2W"

                    if next_col is not None:
                        d_next = _tdays(next_col)
                        if _has_other_major_turn(m_1w_active, p_i[next_col]):
                            overlap_1w = True
                        if d_next > d_1w:
                            c_post_1w = (float(row[next_col]) - v_1w) / float(d_next - d_1w)
                    c_1w_base = c_post_1w if np.isfinite(c_post_1w) else base_tn_daily
                    imp_1w_pts = v_1w - c_1w_base * float(d_1w)
                    imp_1w_bps = FXForwardPricer.points_to_turn_jump(
                        sp_i, imp_1w_pts, clean, turn_days=accrual_days
                    )

                # ── 2W Stage (if 2W present and 1W <= turn_start < 2W) ───────────────────────
                imp_2w_pts = np.nan
                imp_2w_bps = np.nan
                overlap_2w = False
                m_2w_active = p_i.get("2W")
                if (
                    allow_strip
                    and "2W" in row
                    and pd.notna(row["2W"])
                    and m_2w_active is not None
                    and "1W" in p_i
                    and p_i["1W"] <= t_start < m_2w_active
                ):
                    d_2w = _tdays("2W")
                    v_2w = float(row["2W"])
                    overlap_2w = _has_other_major_turn(sp_d, m_2w_active)
                    c_post_2w = np.nan
                    if "1M" in row and pd.notna(row["1M"]) and "1M" in p_i and p_i["1M"] > m_2w_active:
                        d_1m_loc = _tdays("1M")
                        if (d_1m_loc - d_2w) >= 10:
                            if _has_other_major_turn(m_2w_active, p_i["1M"]):
                                overlap_2w = True
                            c_post_2w = (float(row["1M"]) - v_2w) / float(d_1m_loc - d_2w)
                    c_pre_2w = np.nan
                    if (
                        "1W" in row
                        and pd.notna(row["1W"])
                        and not _has_other_major_turn(sp_d, p_i["1W"])
                    ):
                        d_1w_loc = _tdays("1W")
                        if d_1w_loc > 0:
                            c_pre_2w = float(row["1W"]) / float(d_1w_loc)

                    if np.isfinite(c_pre_2w) and np.isfinite(c_post_2w):
                        d_pre = max(0, (t_start - sp_d).days)
                        d_post = max(1, (m_2w_active - t_start).days)
                        imp_2w_pts = v_2w - (c_pre_2w * float(d_pre) + c_post_2w * float(d_post))
                    elif np.isfinite(c_post_2w):
                        imp_2w_pts = v_2w - c_post_2w * float(d_2w)
                    elif np.isfinite(c_pre_2w):
                        imp_2w_pts = v_2w - c_pre_2w * float(d_2w)
                    else:
                        imp_2w_pts = v_2w - base_tn_daily * float(d_2w)
                    imp_2w_bps = FXForwardPricer.points_to_turn_jump(
                        sp_i, imp_2w_pts, clean, turn_days=accrual_days
                    )

                # ── 1M Stage (1W <= turn_start < 1M): strip using same-day turn-free 1W or 2M/3M-1M carry ──
                imp_1m_pts = np.nan
                imp_1m_bps = np.nan
                overlap_1m = False
                m_1m_active = p_i.get("1M")
                if (
                    allow_strip
                    and "1M" in row
                    and pd.notna(row["1M"])
                    and m_1m_active is not None
                    and "1W" in p_i
                    and sp_d <= t_start < m_1m_active
                    and p_i["1W"] <= t_start
                ):
                    d_1m = _tdays("1M")
                    v_1m = float(row["1M"])
                    overlap_1m = _has_other_major_turn(sp_d, m_1m_active)
                    if (
                        "1W" in row
                        and pd.notna(row["1W"])
                        and not _has_other_major_turn(sp_d, p_i["1W"])
                    ):
                        d_1w = _tdays("1W")
                        c_1w = float(row["1W"]) / float(d_1w)
                        imp_1m_pts = v_1m - c_1w * float(d_1m)
                    else:
                        c_1m_fallback = np.nan
                        for far_col in ("2M", "3M"):
                            if far_col in row and pd.notna(row[far_col]) and far_col in p_i:
                                d_far = _tdays(far_col)
                                if d_far > d_1m:
                                    if _has_other_major_turn(m_1m_active, p_i[far_col]):
                                        overlap_1m = True
                                    c_1m_fallback = (float(row[far_col]) - v_1m) / float(d_far - d_1m)
                                    break
                        if not np.isfinite(c_1m_fallback):
                            c_1m_fallback = base_tn_daily
                        imp_1m_pts = v_1m - c_1m_fallback * float(d_1m)
                    imp_1m_bps = FXForwardPricer.points_to_turn_jump(
                        sp_i, imp_1m_pts, clean, turn_days=accrual_days
                    )

                # ── Cash Realizations: S/N (-1bd), T/N (0bd), O/N (+1bd) ───────────────────────
                real_sn_pts = np.nan
                real_sn_bps = np.nan
                if b_to == -1 and "SN" in row and pd.notna(row["SN"]):
                    c_sn = base_tn_daily
                    if "TN" in row and pd.notna(row["TN"]) and short_vends[i] <= t_start and short_days[i] <= 3:
                        c_tn_today = float(row["TN"]) / float(short_days[i])
                        if abs(c_tn_today - base_tn_daily) <= max(0.35 * abs(base_tn_daily), 0.15):
                            c_sn = c_tn_today
                        elif np.isfinite(c_post_1w):
                            c_sn = c_post_1w
                    elif np.isfinite(c_post_1w):
                        c_sn = c_post_1w
                    sn_days = accrual_days if sp_d == t_start else max(1, (p_i["SN"] - sp_d).days)
                    real_sn_pts = float(row["SN"]) - c_sn * float(sn_days)
                    real_sn_bps = FXForwardPricer.points_to_turn_jump(
                        sp_i, real_sn_pts, clean, turn_days=sn_days
                    )

                real_tn_pts = np.nan
                real_tn_bps = np.nan
                if b_to == 0 and "TN" in row and pd.notna(row["TN"]):
                    tn_days = short_days[i]
                    real_tn_pts = float(row["TN"]) - base_tn_daily * float(tn_days)
                    real_tn_bps = FXForwardPricer.points_to_turn_jump(
                        sp_i, real_tn_pts, clean, turn_days=tn_days
                    )

                real_on_pts = np.nan
                real_on_bps = np.nan
                if b_to == 1 and "ON" in row and pd.notna(row["ON"]):
                    on_days = max(1, (p_i["ON"] - td).days)
                    real_on_pts = float(row["ON"]) - base_on_daily * float(on_days)
                    real_on_bps = FXForwardPricer.points_to_turn_jump(
                        sp_i, real_on_pts, clean, turn_days=on_days
                    )

                # Primary tracked signal across countdown horizons
                m_active_end = None
                multi_turn_overlap = False
                if b_to == 0 and np.isfinite(real_tn_pts):
                    active_pts, active_bps, active_src = real_tn_pts, real_tn_bps, "T/N_REALIZED"
                    m_active_end = short_vends[i]
                elif b_to == 1 and np.isfinite(real_on_pts):
                    active_pts, active_bps, active_src = real_on_pts, real_on_bps, "O/N_REALIZED"
                    m_active_end = p_i.get("ON")
                elif b_to == -1 and np.isfinite(real_sn_pts):
                    active_pts, active_bps, active_src = real_sn_pts, real_sn_bps, "S/N_REALIZED"
                    m_active_end = p_i.get("SN")
                    multi_turn_overlap = overlap_1w
                elif np.isfinite(imp_1w_pts):
                    active_pts, active_bps, active_src = imp_1w_pts, imp_1w_bps, "1W_IMPLIED"
                    m_active_end = m_1w_active
                    multi_turn_overlap = overlap_1w
                elif np.isfinite(imp_1m_pts):
                    active_pts, active_bps, active_src = imp_1m_pts, imp_1m_bps, "1M_IMPLIED"
                    m_active_end = m_1m_active
                    multi_turn_overlap = overlap_1m
                elif np.isfinite(imp_2w_pts):
                    active_pts, active_bps, active_src = imp_2w_pts, imp_2w_bps, "2W_IMPLIED"
                    m_active_end = m_2w_active
                    multi_turn_overlap = overlap_2w
                else:
                    active_pts, active_bps, active_src = np.nan, np.nan, ""

                cb_in_tenor = bool(
                    m_active_end is not None and any(sp_d < cbd <= m_active_end for cbd in cb_dates)
                )

                rec = {
                    "pair": clean,
                    "turn_start": t_start,
                    "turn_end": t_end,
                    "accrual_days": accrual_days,
                    "turn_type": turn["turn_type"],
                    "signature": sig,
                    "trade_date": td,
                    "bdays_to_turn": b_to,
                    "days_to_turn_cal": int((t_start - td).days),
                    "spot": round(sp_i, 4),
                    "active_source": active_src,
                    "is_minor_turn": bool(is_minor_turn),
                    "slope_contaminated": bool(is_minor_turn and b_to < -1),
                    "multi_turn_overlap": bool(multi_turn_overlap),
                    "cb_meeting_in_tenor": cb_in_tenor,
                    "active_implied_pts": round(float(active_pts), 4) if np.isfinite(active_pts) else np.nan,
                    "active_implied_bps": round(float(active_bps), 2) if np.isfinite(active_bps) else np.nan,
                    "implied_1m_pts": round(float(imp_1m_pts), 4) if np.isfinite(imp_1m_pts) else np.nan,
                    "implied_1m_bps": round(float(imp_1m_bps), 2) if np.isfinite(imp_1m_bps) else np.nan,
                    "implied_2w_pts": round(float(imp_2w_pts), 4) if np.isfinite(imp_2w_pts) else np.nan,
                    "implied_2w_bps": round(float(imp_2w_bps), 2) if np.isfinite(imp_2w_bps) else np.nan,
                    "implied_1w_pts": round(float(imp_1w_pts), 4) if np.isfinite(imp_1w_pts) else np.nan,
                    "implied_1w_bps": round(float(imp_1w_bps), 2) if np.isfinite(imp_1w_bps) else np.nan,
                    "realized_sn_pts": round(float(real_sn_pts), 4) if np.isfinite(real_sn_pts) else np.nan,
                    "realized_sn_bps": round(float(real_sn_bps), 2) if np.isfinite(real_sn_bps) else np.nan,
                    "realized_tn_pts": round(float(real_tn_pts), 4) if np.isfinite(real_tn_pts) else np.nan,
                    "realized_tn_bps": round(float(real_tn_bps), 2) if np.isfinite(real_tn_bps) else np.nan,
                    "realized_on_pts": round(float(real_on_pts), 4) if np.isfinite(real_on_pts) else np.nan,
                    "realized_on_bps": round(float(real_on_bps), 2) if np.isfinite(real_on_bps) else np.nan,
                }
                evo_rows.append(rec)
                event_series.append(rec)

            # Build per-event checkpoint summary row (both pts & bps)
            if event_series:
                ev_df = pd.DataFrame(event_series).set_index("bdays_to_turn")

                def _cp_val(
                    b_target: int,
                    col: str = "active_implied_bps",
                    offsets: tuple[int, ...] = (-1, 1, -2, 2),
                ) -> float:
                    if b_target in ev_df.index and pd.notna(ev_df.loc[b_target, col]):
                        return float(ev_df.loc[b_target, col])
                    for off in offsets:
                        b_alt = b_target + off
                        if b_alt < 0 and b_alt in ev_df.index and pd.notna(ev_df.loc[b_alt, col]):
                            return float(ev_df.loc[b_alt, col])
                    return np.nan

                def _cp_1m(col: str) -> float:
                    for bt in (-20, -19, -21, -18, -17):
                        if bt in ev_df.index and pd.notna(ev_df.loc[bt, col]):
                            return float(ev_df.loc[bt, col])
                    return np.nan

                def _cp_1w(col: str) -> float:
                    for bt in (-5, -4, -3, -6):
                        if bt in ev_df.index and pd.notna(ev_df.loc[bt, col]):
                            return float(ev_df.loc[bt, col])
                    return np.nan

                v_1m_bps = _cp_1m("implied_1m_bps")
                v_1m_pts = _cp_1m("implied_1m_pts")
                v_2w_bps = _cp_val(-10, "active_implied_bps")
                v_2w_pts = _cp_val(-10, "active_implied_pts")
                v_1w_bps = _cp_1w("implied_1w_bps")
                v_1w_pts = _cp_1w("implied_1w_pts")
                v_3d_bps = _cp_val(-3, "active_implied_bps")
                v_3d_pts = _cp_val(-3, "active_implied_pts")
                v_2d_bps = _cp_val(-2, "active_implied_bps")
                v_2d_pts = _cp_val(-2, "active_implied_pts")
                v_1d_bps = _cp_val(-1, "active_implied_bps", offsets=(0,))
                v_1d_pts = _cp_val(-1, "active_implied_pts", offsets=(0,))
                v_sn_bps = float(ev_df.loc[-1, "realized_sn_bps"]) if (-1 in ev_df.index and pd.notna(ev_df.loc[-1, "realized_sn_bps"])) else np.nan
                v_sn_pts = float(ev_df.loc[-1, "realized_sn_pts"]) if (-1 in ev_df.index and pd.notna(ev_df.loc[-1, "realized_sn_pts"])) else np.nan
                v_tn_bps = float(ev_df.loc[0, "realized_tn_bps"]) if (0 in ev_df.index and pd.notna(ev_df.loc[0, "realized_tn_bps"])) else np.nan
                v_tn_pts = float(ev_df.loc[0, "realized_tn_pts"]) if (0 in ev_df.index and pd.notna(ev_df.loc[0, "realized_tn_pts"])) else np.nan

                def _rnd(x: float, nd: int) -> float:
                    return round(float(x), nd) if np.isfinite(x) else np.nan

                checkpoint_rows.append({
                    "pair": clean,
                    "turn_start": t_start,
                    "turn_type": turn["turn_type"],
                    "signature": sig,
                    "accrual_days": accrual_days,
                    "is_minor_turn": bool(is_minor_turn),
                    "slope_contaminated": bool(is_minor_turn),
                    "1M Out (-20bd)": _rnd(v_1m_bps, 2),
                    "2W Out (-10bd)": _rnd(v_2w_bps, 2),
                    "1W Out (-5bd)": _rnd(v_1w_bps, 2),
                    "3D Out (-3bd)": _rnd(v_3d_bps, 2),
                    "2D Out (-2bd)": _rnd(v_2d_bps, 2),
                    "1D Out (-1bd)": _rnd(v_1d_bps, 2),
                    "Realized S/N (-1bd)": _rnd(v_sn_bps, 2),
                    "Realized T/N (0bd)": _rnd(v_tn_bps, 2),
                    "Drift 1M->TN (bps)": _rnd(v_tn_bps - v_1m_bps, 2) if (np.isfinite(v_tn_bps) and np.isfinite(v_1m_bps)) else np.nan,
                    "Drift 1W->TN (bps)": _rnd(v_tn_bps - v_1w_bps, 2) if (np.isfinite(v_tn_bps) and np.isfinite(v_1w_bps)) else np.nan,
                    "1M Out (pts)": _rnd(v_1m_pts, 4),
                    "2W Out (pts)": _rnd(v_2w_pts, 4),
                    "1W Out (pts)": _rnd(v_1w_pts, 4),
                    "3D Out (pts)": _rnd(v_3d_pts, 4),
                    "2D Out (pts)": _rnd(v_2d_pts, 4),
                    "1D Out (pts)": _rnd(v_1d_pts, 4),
                    "S/N (pts)": _rnd(v_sn_pts, 4),
                    "T/N (pts)": _rnd(v_tn_pts, 4),
                    "Drift 1M->TN (pts)": _rnd(v_tn_pts - v_1m_pts, 4) if (np.isfinite(v_tn_pts) and np.isfinite(v_1m_pts)) else np.nan,
                    "Drift 1W->TN (pts)": _rnd(v_tn_pts - v_1w_pts, 4) if (np.isfinite(v_tn_pts) and np.isfinite(v_1w_pts)) else np.nan,
                })

        daily_evo_df = pd.DataFrame(evo_rows)
        checkpoints_df = pd.DataFrame(checkpoint_rows)

        sig_evo_rows: list[dict[str, Any]] = []
        if not daily_evo_df.empty:
            for (sig_k, b_k), grp in daily_evo_df.groupby(["signature", "bdays_to_turn"]):
                act = pd.to_numeric(grp["active_implied_bps"], errors="coerce").dropna()
                act_p = pd.to_numeric(grp["active_implied_pts"], errors="coerce").dropna()
                m1 = pd.to_numeric(grp["implied_1m_bps"], errors="coerce").dropna()
                m1_p = pd.to_numeric(grp["implied_1m_pts"], errors="coerce").dropna()
                w2 = pd.to_numeric(grp["implied_2w_bps"], errors="coerce").dropna()
                w2_p = pd.to_numeric(grp["implied_2w_pts"], errors="coerce").dropna()
                w1 = pd.to_numeric(grp["implied_1w_bps"], errors="coerce").dropna()
                w1_p = pd.to_numeric(grp["implied_1w_pts"], errors="coerce").dropna()
                sn = pd.to_numeric(grp["realized_sn_bps"], errors="coerce").dropna()
                sn_p = pd.to_numeric(grp["realized_sn_pts"], errors="coerce").dropna()
                tn = pd.to_numeric(grp["realized_tn_bps"], errors="coerce").dropna()
                tn_p = pd.to_numeric(grp["realized_tn_pts"], errors="coerce").dropna()
                sig_evo_rows.append({
                    "signature": sig_k,
                    "bdays_to_turn": int(b_k),
                    "n_events": int(len(grp)),
                    "median_active_pts": round(float(act_p.median()), 4) if not act_p.empty else np.nan,
                    "mean_active_pts": round(float(act_p.mean()), 4) if not act_p.empty else np.nan,
                    "median_active_bps": round(float(act.median()), 2) if not act.empty else np.nan,
                    "mean_active_bps": round(float(act.mean()), 2) if not act.empty else np.nan,
                    "median_1m_pts": round(float(m1_p.median()), 4) if not m1_p.empty else np.nan,
                    "median_1m_bps": round(float(m1.median()), 2) if not m1.empty else np.nan,
                    "median_2w_pts": round(float(w2_p.median()), 4) if not w2_p.empty else np.nan,
                    "median_2w_bps": round(float(w2.median()), 2) if not w2.empty else np.nan,
                    "median_1w_pts": round(float(w1_p.median()), 4) if not w1_p.empty else np.nan,
                    "median_1w_bps": round(float(w1.median()), 2) if not w1.empty else np.nan,
                    "median_sn_pts": round(float(sn_p.median()), 4) if not sn_p.empty else np.nan,
                    "median_sn_bps": round(float(sn.median()), 2) if not sn.empty else np.nan,
                    "median_tn_pts": round(float(tn_p.median()), 4) if not tn_p.empty else np.nan,
                    "median_tn_bps": round(float(tn.median()), 2) if not tn.empty else np.nan,
                })
        sig_evo_df = pd.DataFrame(sig_evo_rows)

        return {
            "pair": clean,
            "n_events": int(len(checkpoint_rows)),
            "bfix_provenance": bfix_prov,
            "daily_evolution_df": daily_evo_df,
            "checkpoints_df": checkpoints_df,
            "signature_evolution_df": sig_evo_df,
        }

    @classmethod
    def discover_empirical_turns(
        cls,
        pair: str,
        lookback_years: int = 5,
        ref_date: dt.date | None = None,
        min_obs: int = 4,
        min_abs_t: float = 1.8,
        min_sign_consistency: float = 65.0,
        hist_data: dict[str, pd.Series] | None = None,
        bfix_cut: str | None = None,
        use_asia_tn_window: bool = False,
        window_agg: str = "median",
        strict_bfix: bool = False,
        allow_ingest: bool = False,
    ) -> dict[str, Any]:
        """
        Bottom-up empirical discovery of recurring non-holiday FX forward turns
        (regulatory EOM/post-EOM resets, corporate tax remittances, Gotobi/LPR seasonality,
        and ad-hoc high-sigma anomalies) directly from historical T/N (or 1W fallback) series.
        """
        clean = _clean_pair_code(pair)
        end_dt = ref_date or dt.date.today()
        if hist_data is not None:
            data = hist_data
        elif bfix_cut is not None or use_asia_tn_window or strict_bfix or allow_ingest:
            data = cls._fetch_multi_tenor_history(
                clean, lookback_years=lookback_years, ref_date=end_dt,
                bfix_cut=bfix_cut, use_asia_tn_window=use_asia_tn_window,
                window_agg=window_agg, strict_bfix=strict_bfix, allow_ingest=allow_ingest,
            )
        else:
            data = cls._fetch_multi_tenor_history(clean, lookback_years=lookback_years, ref_date=end_dt)
        bfix_prov = cls._extract_data_bfix_provenance(data)

        spot_s = data.get("spot")
        chosen_short, tn_s = cls._select_best_short_tenor(data)
        source_tenor = chosen_short or "TN"
        if tn_s is None or tn_s.empty:
            tn_s = data.get("1W")
            source_tenor = "1W_STEP"

        empty_res = {
            "pair": clean,
            "source_tenor": source_tenor,
            "bfix_provenance": bfix_prov,
            "n_obs_total": 0,
            "eom_offset_df": pd.DataFrame(),
            "dom_seasonality_df": pd.DataFrame(),
            "discovered_turns_df": pd.DataFrame(),
            "top_anomalies_df": pd.DataFrame(),
        }
        if tn_s is None or tn_s.dropna().empty:
            return empty_res

        s_val = tn_s.dropna().sort_index()
        s_val.index = pd.to_datetime(s_val.index).normalize()
        start_h = s_val.index[0].date()
        end_h = min(end_dt, s_val.index[-1].date() + dt.timedelta(days=10))

        # Tag known turns (including holidays, regulatory, tax-fiscal, and seasonality)
        known_turns = get_turns_in_interval(start_h, end_h, pair=clean, turn_profile="seasonality")
        known_by_start: dict[dt.date, dict[str, Any]] = {t["turn_start"]: t for t in known_turns}
        holiday_starts = {t["turn_start"] for t in known_turns if t.get("turn_driver") == "Holiday"}

        # Precompute joint bdays inside [start_h, end_h] for EOM offset calculation
        bdays_by_ym: dict[tuple[int, int], list[dt.date]] = {}
        cur_d = start_h - dt.timedelta(days=10)
        limit_d = end_h + dt.timedelta(days=35)
        while cur_d <= limit_d:
            if is_joint_business_day(cur_d, pair=clean):
                bdays_by_ym.setdefault((cur_d.year, cur_d.month), []).append(cur_d)
            cur_d += dt.timedelta(days=1)

        def _eom_offset(v_d: dt.date) -> int | None:
            ym_list = bdays_by_ym.get((v_d.year, v_d.month), [])
            if not ym_list:
                return None
            if v_d in ym_list:
                idx_m = ym_list.index(v_d)
                from_end = idx_m - (len(ym_list) - 1)  # 0 on EOM, -1 on EOM-1...
                if -5 <= from_end <= 0:
                    return from_end
                if idx_m < 3:
                    return idx_m + 1  # +1 on 1st bday, +2 on 2nd bday, +3 on 3rd bday
            return None

        rows: list[dict[str, Any]] = []
        for ts, px in s_val.items():
            td = ts.date()
            if source_tenor == "1W_STEP":
                vs = td
                pdays = 7
            else:
                vs, _, pdays = get_short_tenor_value_window(td, pair=clean, tenor=source_tenor)
            sp = 1.0
            if spot_s is not None and not spot_s.empty:
                prior = spot_s.loc[:ts].dropna()
                sp = float(prior.iloc[-1]) if not prior.empty else float(spot_s.iloc[0])
            known_rec = known_by_start.get(vs)
            is_holiday_win = (vs in holiday_starts) or (pdays >= 4 and known_rec is None)
            rows.append({
                "trade_date": td,
                "v_start": vs,
                "pdays": pdays,
                "raw_pts": float(px),
                "rate": float(px) / float(max(1, pdays)),
                "spot": sp if sp > 0 else 1.0,
                "v_dom": vs.day,
                "eom_offset": _eom_offset(vs),
                "known_driver": known_rec.get("turn_driver", "None") if known_rec else "None",
                "known_signature": known_rec.get("signature", "") if known_rec else "",
                "is_holiday": is_holiday_win,
            })

        df = pd.DataFrame(rows)
        rates = df["rate"].to_numpy(dtype=float)
        pdays_arr = df["pdays"].to_numpy(dtype=float)
        ex_pts, ex_bps, z_vals = [], [], []
        n_rows = len(df)
        for i in range(n_rows):
            lo, hi = max(0, i - 15), min(n_rows, i + 16)
            mask = np.ones(hi - lo, dtype=bool)
            for k in range(max(0, i - 1 - lo), min(hi - lo, i + 2 - lo)):
                mask[k] = False
            neigh = rates[lo:hi][mask]
            med = float(np.median(neigh)) if len(neigh) else 0.0
            mad = float(np.median(np.abs(neigh - med))) * 1.4826 if len(neigh) else 0.0
            sd = float(np.std(neigh, ddof=1)) if len(neigh) > 1 else 0.0
            sc = max(mad, sd, 1e-6)
            ep = float(df["raw_pts"].iloc[i]) - med * float(pdays_arr[i])
            eb = FXForwardPricer.points_to_turn_jump(float(df["spot"].iloc[i]), ep, clean, turn_days=pdays_arr[i])
            ex_pts.append(round(ep, 4))
            ex_bps.append(round(eb, 2))
            z_vals.append(round((rates[i] - med) / sc, 2))

        df["excess_pts"] = ex_pts
        df["excess_bps"] = ex_bps
        df["z"] = z_vals

        non_hol = df[~df["is_holiday"]].copy()

        def _summarize_group(sub_df: pd.DataFrame, label_name: str, extra: dict[str, Any]) -> dict[str, Any] | None:
            import math
            arr = sub_df["excess_bps"].to_numpy(dtype=float)
            n = len(arr)
            if n == 0:
                return None
            med_b = float(np.median(arr))
            mean_b = float(np.mean(arr))
            sd_b = float(np.std(arr, ddof=1)) if n > 1 else 0.0
            t_st = (mean_b / (sd_b / math.sqrt(n))) if (n > 1 and sd_b > 1e-9) else 0.0
            p_v = cls._two_sided_t_pvalue(t_st, n)
            cons = float(np.mean((arr * (1.0 if med_b >= 0 else -1.0)) > 0) * 100.0)
            is_sig = bool(
                n >= min_obs and (
                    abs(t_st) >= min_abs_t
                    or (cons >= min_sign_consistency and abs(med_b) >= 5.0)
                )
            )
            return {
                **extra,
                "pattern": label_name,
                "n_obs": int(n),
                "median_bps": round(med_b, 2),
                "mean_bps": round(mean_b, 2),
                "std_bps": round(sd_b, 2),
                "t_stat": round(t_st, 2),
                "p_value": round(p_v, 4),
                "sign_consistency_pct": round(cons, 1),
                "is_significant": is_sig,
            }

        # 1. Business-day offset around month-end (Regulatory EOM + Post-EOM reset)
        eom_rows = []
        offset_labels = {
            -5: "EOM-5bd", -4: "EOM-4bd", -3: "EOM-3bd", -2: "EOM-2bd", -1: "EOM-1bd",
            0: "EOM (Regulatory)", 1: "EOM+1bd (Reset)", 2: "EOM+2bd", 3: "EOM+3bd",
        }
        eom_sub = non_hol[non_hol["eom_offset"].notna()]
        for off_val in sorted(offset_labels.keys()):
            grp = eom_sub[eom_sub["eom_offset"] == off_val]
            rec = _summarize_group(
                grp,
                offset_labels[off_val],
                {"eom_offset": int(off_val), "driver_category": "Regulatory" if off_val == 0 else "Seasonality"},
            )
            if rec:
                eom_rows.append(rec)
        eom_offset_df = pd.DataFrame(eom_rows)

        # 2. Non-holiday Day-of-Month (Tax-Fiscal, Gotobi, LPR, corporate flows)
        non_hol_non_eom = non_hol[non_hol["eom_offset"] != 0]
        dom_rows = []
        for dom_val, grp in non_hol_non_eom.groupby("v_dom"):
            d_int = int(dom_val)
            if d_int == 1:
                driver = "Seasonality (Post-EOM Reset)"
            elif d_int in (14, 15, 16):
                driver = "Tax-Fiscal (Corp Tax / MLF)"
            elif d_int in (5, 10, 20, 25):
                driver = "Seasonality (Gotobi / LPR / Fixing)"
            else:
                driver = "Empirical Seasonality"
            rec = _summarize_group(grp, f"DOM={d_int:02d}", {"dom": d_int, "likely_driver": driver})
            if rec:
                dom_rows.append(rec)
        dom_seasonality_df = pd.DataFrame(dom_rows)
        if not dom_seasonality_df.empty:
            dom_seasonality_df = dom_seasonality_df.sort_values(
                "t_stat", key=lambda s: s.abs(), ascending=False
            ).reset_index(drop=True)

        # 3. Consolidated discovered statistically significant patterns
        disc_parts = []
        if not eom_offset_df.empty:
            sig_eom = eom_offset_df[eom_offset_df["is_significant"]].copy()
            if not sig_eom.empty:
                sig_eom["source"] = "EOM_OFFSET"
                sig_eom = sig_eom.rename(columns={"driver_category": "driver"})
                disc_parts.append(sig_eom[["source", "pattern", "driver", "n_obs", "median_bps", "mean_bps", "t_stat", "p_value", "sign_consistency_pct"]])
        if not dom_seasonality_df.empty:
            sig_dom = dom_seasonality_df[dom_seasonality_df["is_significant"]].copy()
            if not sig_dom.empty:
                sig_dom["source"] = "DAY_OF_MONTH"
                sig_dom = sig_dom.rename(columns={"likely_driver": "driver"})
                disc_parts.append(sig_dom[["source", "pattern", "driver", "n_obs", "median_bps", "mean_bps", "t_stat", "p_value", "sign_consistency_pct"]])
        discovered_turns_df = (
            pd.concat(disc_parts, ignore_index=True).sort_values("t_stat", key=lambda s: s.abs(), ascending=False).reset_index(drop=True)
            if disc_parts
            else pd.DataFrame(columns=["source", "pattern", "driver", "n_obs", "median_bps", "mean_bps", "t_stat", "p_value", "sign_consistency_pct"])
        )

        # 4. Top ad-hoc non-holiday anomalies (|z| >= 3.0)
        anom = non_hol[non_hol["z"].abs() >= 3.0].sort_values("z", key=lambda s: s.abs(), ascending=False).head(20)
        anom_cols = ["trade_date", "v_start", "pdays", "raw_pts", "excess_pts", "excess_bps", "z", "known_driver", "known_signature"]
        top_anomalies_df = anom[anom_cols].reset_index(drop=True) if not anom.empty else pd.DataFrame(columns=anom_cols)

        return {
            "pair": clean,
            "source_tenor": source_tenor,
            "bfix_provenance": bfix_prov,
            "n_obs_total": int(len(df)),
            "eom_offset_df": eom_offset_df,
            "dom_seasonality_df": dom_seasonality_df,
            "discovered_turns_df": discovered_turns_df,
            "top_anomalies_df": top_anomalies_df,
        }
