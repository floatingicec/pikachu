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
    get_spot_lag,
    get_turns_in_interval,
    is_joint_business_day,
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
    ("EURUSD", "IMM"): 6.0,
    ("GBPUSD", "Year-End"): 80.0,
    ("GBPUSD", "Quarter-End-Q1"): 30.0,
    ("GBPUSD", "Quarter-End-Q2"): 30.0,
    ("GBPUSD", "Quarter-End-Q3"): 30.0,
    ("GBPUSD", "Month-End"): 12.0,
    ("USDCNH", "Year-End"): 110.0,
    ("USDCNH", "CN-Golden-Week"): 65.0,
    ("USDCNH", "Lunar-New-Year"): 80.0,
    ("USDCNH", "Quarter-End-Q1"): 45.0,
    ("USDCNH", "Quarter-End-Q2"): 45.0,
    ("USDCNH", "Quarter-End-Q3"): 65.0,
    ("USDCNH", "Month-End"): 20.0,
    ("USDKRW", "Year-End"): -90.0,
    ("USDKRW", "Lunar-New-Year"): -45.0,
    ("USDKRW", "KR-Chuseok"): -45.0,
    ("USDKRW", "Quarter-End-Q1"): -35.0,
    ("USDKRW", "Quarter-End-Q2"): -35.0,
    ("USDKRW", "Quarter-End-Q3"): -40.0,
    ("USDKRW", "Month-End"): -15.0,
    ("USDSGD", "Year-End"): -55.0,
    ("USDSGD", "Lunar-New-Year"): -25.0,
    ("USDHKD", "Year-End"): 70.0,
    ("USDHKD", "Quarter-End-Q1"): 35.0,
    ("USDHKD", "Quarter-End-Q2"): 40.0,
    ("USDHKD", "Quarter-End-Q3"): 35.0,
    ("AUDUSD", "Year-End"): 60.0,
    ("USDCAD", "Year-End"): -55.0,
    ("USDCHF", "Year-End"): -120.0,
}

GENERIC_TYPE_PRIORS_BPS: dict[str, float] = {
    "Year-End": 85.0,
    "JP-Fiscal-Year-End": -85.0,
    "JP-Fiscal-Half-Year": -50.0,
    "CN-Golden-Week": 65.0,
    "Lunar-New-Year": 60.0,
    "KR-Chuseok": -45.0,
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
    if (clean, turn_type) in DEFAULT_PAIR_SIGNATURE_PRIORS_BPS:
        return DEFAULT_PAIR_SIGNATURE_PRIORS_BPS[(clean, turn_type)]

    base_val = GENERIC_TYPE_PRIORS_BPS.get(signature, GENERIC_TYPE_PRIORS_BPS.get(turn_type, 15.0))
    # Orient sign by whether USD is base currency (except USDCNH/USDHKD where local squeeze dominates)
    if clean.startswith("USD") and clean not in ("USDCNH", "USDCNY", "USDHKD") and base_val > 0:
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

    _HIST_CACHE: dict[tuple[str, int], list[dict[str, Any]]] = {}

    @staticmethod
    def _to_date(val: dt.date | str) -> dt.date:
        if isinstance(val, dt.date) and not isinstance(val, dt.datetime):
            return val
        if isinstance(val, dt.datetime):
            return val.date()
        return dt.date.fromisoformat(str(val)[:10])

    @classmethod
    def _fetch_short_tenor_history(
        cls,
        pair: str,
        lookback_years: int = 5,
        ref_date: dt.date | None = None,
    ) -> tuple[pd.Series | None, pd.Series | None]:
        """Attempt to load historical daily TN (or ON/SN) and Spot series from canonical store or Bloomberg."""
        clean = _clean_pair_code(pair)
        end_dt = ref_date or dt.date.today()
        start_dt = end_dt - dt.timedelta(days=int(lookback_years * 366))

        try:
            from src.strategies.fwdscanner import FWD_TICKER_PREFIX
            prefix = FWD_TICKER_PREFIX.get(clean, clean[3:6] if len(clean) >= 6 else clean)
        except Exception:
            prefix = clean[3:6] if len(clean) >= 6 else clean

        candidate_tickers = [f"{prefix}TN Curncy", f"{prefix}ON Curncy", f"{prefix}SN Curncy"]
        spot_ticker = f"{clean} Curncy"

        try:
            from src.data import dao
            from src.data.access.requests import HistoryRequest
            comps = dao._get_components()
            store = comps.query._canonical_store
            req = HistoryRequest(
                symbols=tuple(candidate_tickers + [spot_ticker]),
                start=start_dt,
                end=end_dt,
                fields=("close_price",),
            )
            ver = store.read_history(req)
            if ver is not None and getattr(ver, "frame", None) is not None and not ver.frame.empty:
                df_p = ver.frame.pivot_table(
                    index="trade_date", columns="symbol", values="close_price", aggfunc="last"
                )
                spot_s = df_p[spot_ticker].dropna() if spot_ticker in df_p.columns else None
                for tkr in candidate_tickers:
                    if tkr in df_p.columns and not df_p[tkr].dropna().empty:
                        return df_p[tkr].dropna(), spot_s

            from src.data import bloomberg_wrapper as bw
            if bw.is_terminal_available():
                res = dao.market.history(
                    symbols=tuple(candidate_tickers + [spot_ticker]),
                    start=start_dt,
                    end=end_dt,
                    fields=("close_price",),
                )
                if res is not None and getattr(res, "data", None) is not None and not res.data.empty:
                    df = res.data
                    spot_s = df[spot_ticker].dropna() if spot_ticker in df.columns else None
                    for tkr in candidate_tickers:
                        if tkr in df.columns and not df[tkr].dropna().empty:
                            return df[tkr].dropna(), spot_s
        except Exception:
            pass
        return None, None

    @classmethod
    def measure_historical_turns(
        cls,
        pair: str,
        hist_tn: pd.Series | None = None,
        hist_spot: pd.Series | None = None,
        lookback_years: int = 5,
        ref_date: dt.date | None = None,
        types: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """
        Extracts realized turn jump premiums from historical TN/ON swap point series.

        For each historical turn window [turn_start, turn_end] in the lookback period:
        1. Identifies the trade date T_obs whose short-tenor value window [v_start, v_end] spans the turn.
        2. Estimates normal baseline daily carry c_hat (pts/day) from surrounding non-turn observations.
        3. Isolates excess turn points: points_turn = TN(T_obs) - c_hat * period_days.
        4. Converts points_turn into annualized jump_rate_bps using FXForwardPricer.points_to_turn_jump.
        """
        clean = _clean_pair_code(pair)
        end_dt = ref_date or dt.date.today()

        if hist_tn is None:
            cache_key = (clean, lookback_years)
            if cache_key in cls._HIST_CACHE:
                cached = cls._HIST_CACHE[cache_key]
                if types is not None:
                    return [a for a in cached if a["turn_type"] in set(types)]
                return list(cached)
            hist_tn, hist_spot = cls._fetch_short_tenor_history(clean, lookback_years=lookback_years, ref_date=end_dt)

        if hist_tn is None or hist_tn.empty:
            return []

        s_tn = hist_tn.dropna().sort_index()
        s_tn.index = pd.to_datetime(s_tn.index). normalize()
        s_spot = None
        if hist_spot is not None and not hist_spot.empty:
            s_spot = hist_spot.dropna().sort_index()
            s_spot.index = pd.to_datetime(s_spot.index).normalize()

        start_dt = s_tn.index[0].date()
        end_hist_dt = min(end_dt, s_tn.index[-1].date() + dt.timedelta(days=10))
        lag = get_spot_lag(clean)

        # Build per-observation value window table
        obs_records: list[dict[str, Any]] = []
        for ts, pts_val in s_tn.items():
            t_obs = ts.date()
            if lag >= 2:
                v_start = add_joint_business_days(t_obs, 1, pair=clean)
                v_end = add_joint_business_days(v_start, 1, pair=clean)
            else:
                v_start = t_obs
                v_end = add_joint_business_days(t_obs, 1, pair=clean)
            p_days = max(1, (v_end - v_start).days)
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
        all_turns = get_turns_in_interval(start_dt, end_hist_dt, pair=clean, types=types)
        turn_starts_set = {t["turn_start"] for t in all_turns}

        analogs: list[dict[str, Any]] = []
        for t in all_turns:
            t_start = t["turn_start"]
            t_end = t["turn_end"]
            # Find observation whose value window starts on t_start (or spans t_start -> t_end)
            matches = df_obs[df_obs["v_start"] == t_start]
            if matches.empty:
                matches = df_obs[(df_obs["v_start"] <= t_start) & (df_obs["v_end"] >= t_end)]
            if matches.empty:
                continue

            row = matches.iloc[0]
            obs_idx = matches.index[0]

            # Surrounding non-turn observations within [-15, -2] U [+2, +15] rows
            lo = max(0, obs_idx - 15)
            hi = min(len(df_obs), obs_idx + 16)
            window_df = df_obs.iloc[lo:hi]
            non_turn_df = window_df[
                (~window_df["v_start"].isin(turn_starts_set))
                & (window_df.index != obs_idx)
                & (window_df["period_days"] <= 3)
            ]
            if non_turn_df.empty:
                non_turn_df = window_df[window_df.index != obs_idx]

            baseline_daily = float(non_turn_df["pts_per_day"].median()) if not non_turn_df.empty else 0.0
            normal_pts = baseline_daily * float(row["period_days"])
            excess_pts = float(row["tn_points"]) - normal_pts

            jump_bps = FXForwardPricer.points_to_turn_jump(
                spot=float(row["spot"]),
                points_turn=excess_pts,
                pair=clean,
                turn_days=t["turn_days"],
            )

            analogs.append({
                "pair": clean,
                "trade_date": row["trade_date"],
                "turn_date": t["turn_date"],
                "turn_start": t_start,
                "turn_end": t_end,
                "turn_type": t["turn_type"],
                "signature": t.get("signature", t["turn_type"]),
                "accrual_days": t.get("accrual_days", row["period_days"]),
                "turn_days": t["turn_days"],
                "raw_tn_points": float(round(row["tn_points"], 4)),
                "baseline_daily_pts": float(round(baseline_daily, 4)),
                "jump_points": float(round(excess_pts, 4)),
                "jump_rate_bps": float(round(jump_bps, 2)),
                "spot": float(row["spot"]),
            })

        if hist_tn is None:
            cls._HIST_CACHE[(clean, lookback_years)] = analogs
        return analogs

    @classmethod
    def predict_turn(
        cls,
        pair: str,
        turn: dict[str, Any],
        spot: float,
        historical_turns: list[dict[str, Any]] | None = None,
        ref_date: dt.date | None = None,
        half_life_years: float = 2.0,
        use_default_priors: bool = True,
        day_count_basis: float | None = None,
    ) -> dict[str, Any]:
        """
        Predicts the turn jump rate (bps) and points for a future ``turn`` using
        recency-weighted similar past turns (half-life = 2.0 years) or calibrated priors.
        """
        clean = _clean_pair_code(pair)
        t_ref = ref_date or dt.date.today()
        sig = str(turn.get("signature") or turn.get("turn_type") or "Month-End")
        ttype = str(turn.get("turn_type") or "Month-End")
        t_days = turn.get("turn_days", 5)

        if historical_turns is None:
            historical_turns = cls.measure_historical_turns(clean, ref_date=t_ref)

        # Tier 1: exact (pair, signature)
        candidates = [
            a for a in historical_turns
            if _clean_pair_code(a.get("pair", clean)) == clean and a.get("signature") == sig
        ]
        match_tier = "pair_signature"

        # Tier 2: fallback (pair, turn_type)
        if not candidates:
            candidates = [
                a for a in historical_turns
                if _clean_pair_code(a.get("pair", clean)) == clean and a.get("turn_type") == ttype
            ]
            match_tier = "pair_type"

        if candidates:
            bps_arr = np.array([float(a["jump_rate_bps"]) for a in candidates], dtype=float)
            ages_years = np.array(
                [max(0.0, (t_ref - cls._to_date(a["turn_start"])).days / 365.25) for a in candidates],
                dtype=float,
            )
            hl = max(0.25, float(half_life_years))
            weights = np.power(2.0, -ages_years / hl)

            # Weighted median + weighted mean blend (50/50 for stability on small N)
            w_med = _weighted_quantile(bps_arr, weights, 0.5)
            w_mean = float(np.sum(bps_arr * weights) / np.sum(weights))
            pred_bps = 0.5 * (w_med + w_mean) if len(bps_arr) == 2 else w_med
            min_bps = float(np.min(bps_arr))
            max_bps = float(np.max(bps_arr))
            source = "historical_similar"
            n_obs = len(candidates)
        elif use_default_priors:
            pred_bps = _default_prior_bps(clean, sig, ttype)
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
    def resolve_turns(
        cls,
        pair: str,
        start_date: dt.date | str,
        end_date: dt.date | str,
        spot: float,
        types: list[str] | None = None,
        turn_overrides: dict[str, Any] | list[dict[str, Any]] | None = None,
        hist_tn: pd.Series | None = None,
        hist_spot: pd.Series | None = None,
        overrides_path: str | Path | None = None,
        use_default_priors: bool = True,
        day_count_basis: float | None = None,
    ) -> list[dict[str, Any]]:
        """
        Detects all market-specific turns in (start_date, end_date] and populates each turn's
        jump_rate_bps and jump_points according to the precedence hierarchy:
        1. call_override (passed via turn_overrides)
        2. config_date (config/turn_overrides.json -> by_date[pair])
        3. config_signature (config/turn_overrides.json -> by_signature[pair])
        4. historical_similar (recency-weighted TN/ON history match)
        5. model_default (market-specific baseline prior)
        """
        clean = _clean_pair_code(pair)
        raw_turns = get_turns_in_interval(start_date, end_date, pair=clean, types=types)
        if not raw_turns:
            return []

        hist_analogs = cls.measure_historical_turns(
            clean, hist_tn=hist_tn, hist_spot=hist_spot, ref_date=cls._to_date(start_date)
        )
        cfg = cls.load_overrides(overrides_path)
        cfg_by_date = cfg.get("by_date", {}).get(clean, {})
        cfg_by_sig = cfg.get("by_signature", {}).get(clean, {})

        # Normalize per-call overrides into date_map and sig_map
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

        resolved: list[dict[str, Any]] = []
        for t in raw_turns:
            pred = cls.predict_turn(
                pair=clean,
                turn=t,
                spot=spot,
                historical_turns=hist_analogs,
                ref_date=cls._to_date(start_date),
                use_default_priors=use_default_priors,
                day_count_basis=day_count_basis,
            )

            date_keys = [
                str(t.get("turn_start", ""))[:10],
                str(t.get("turn_date", ""))[:10],
                str(t.get("boundary_date", ""))[:10],
            ]
            sig_keys = [
                str(t.get("signature", "")),
                str(t.get("turn_type", "")),
            ]

            # Apply hierarchy from lowest override to highest override, or first match from highest:
            applied = None
            for dk in date_keys:
                if dk and dk in call_by_date:
                    applied = cls._apply_override_entry(pred, call_by_date[dk], "call_override", spot, clean, day_count_basis)
                    break
            if applied is None:
                for sk in sig_keys:
                    if sk and sk in call_by_sig:
                        applied = cls._apply_override_entry(pred, call_by_sig[sk], "call_override", spot, clean, day_count_basis)
                        break
            if applied is None:
                for dk in date_keys:
                    if dk and dk in cfg_by_date:
                        applied = cls._apply_override_entry(pred, cfg_by_date[dk], "config_date", spot, clean, day_count_basis)
                        break
            if applied is None:
                for sk in sig_keys:
                    if sk and sk in cfg_by_sig:
                        applied = cls._apply_override_entry(pred, cfg_by_sig[sk], "config_signature", spot, clean, day_count_basis)
                        break

            resolved.append(applied if applied is not None else pred)

        return resolved
