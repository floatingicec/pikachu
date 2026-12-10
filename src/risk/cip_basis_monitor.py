from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from src.data import dao, unified_dao
from src.data.access.types import AccessPolicy, DataAccessError
from src.pricing.fx_forward_pricer import FXForwardPricer

logger = logging.getLogger(__name__)

_SWAP_RATE_CACHE: Dict[str, Tuple[float, pd.DataFrame]] = {}
_FWD_CACHE: Dict[str, Tuple[float, pd.DataFrame]] = {}

# Preferred OIS / IRS curve keys in CurveBrowserEngine (ordered newest/canonical first)
_CURVE_BROWSER_KEY_MAP: Dict[str, Tuple[str, ...]] = {
    "USD": ("USD_SOFR_OIS", "USD-IRS", "USD-OIS"),
    "EUR": ("EUR_ESTER_OIS", "EUR-OIS", "EUR-IRS"),
    "JPY": ("JPY_TONA_OIS", "JPY-OIS", "JPY-IRS"),
    "GBP": ("GBP_SONIA_OIS", "GBP-OIS", "GBP-IRS"),
    "AUD": ("AUD-OIS", "AUD-IRS"),
    "CAD": ("CAD-IRS", "CAD-OIS"),
    "CHF": ("CHF-IRS", "CHF-OIS"),
    "SGD": ("SGD-OIS", "SGD-OFFSHORE"),
    "CNH": ("CNH-OFFSHORE", "CNY-3m-Offsh"),
}

_FWD_PAIR_SWAP_PREFIX: Dict[str, str] = {
    "EURUSD": "EUR",
    "USDJPY": "JPY",
    "GBPUSD": "GBP",
    "AUDUSD": "AUD",
    "NZDUSD": "NZD",
    "USDCAD": "CAD",
    "USDCHF": "CHF",
    "USDCNH": "CNH",
    "USDSGD": "SGD",
    "USDKRW": "KWN",
    "USDINR": "IRN",
}


_CCY_DAY_COUNT: Dict[str, float] = {
    "USD": 360.0,
    "EUR": 360.0,
    "JPY": 360.0,
    "CHF": 360.0,
    "MXN": 360.0,
    "GBP": 365.0,
    "AUD": 365.0,
    "NZD": 365.0,
    "CAD": 365.0,
    "SGD": 365.0,
    "CNH": 365.0,
    "CNY": 365.0,
    "HKD": 365.0,
    "INR": 365.0,
    "KRW": 365.0,
    "TWD": 365.0,
    "MYR": 365.0,
    "THB": 365.0,
    "IDR": 360.0,
    "PHP": 360.0,
    "ZAR": 365.0,
}


def get_currency_day_count(ccy: str) -> float:
    """Return canonical money-market day-count denominator (ACT/365 vs ACT/360) for currency."""
    return _CCY_DAY_COUNT.get(str(ccy or "").strip().upper(), 360.0)


def implied_foreign_rate(
    spot: float,
    forward: float,
    usd_rate: float,
    days: float,
    day_count: float = 360.0,
    is_usd_base: bool = True,
    usd_day_count: float = 360.0,
) -> float:
    """
    Compute implied foreign rate from Covered Interest Parity (CIP) respecting pair orientation
    and per-currency money-market day-count conventions:
      - USDXXX (is_usd_base=True):  F / S = (1 + r_f * t_f) / (1 + r_d * t_d)
      - XXXUSD (is_usd_base=False): F / S = (1 + r_d * t_d) / (1 + r_f * t_f)
    """
    if spot is None or forward is None or usd_rate is None or days is None:
        return float("nan")
    try:
        s = float(spot)
        f = float(forward)
        r_d = float(usd_rate)
        d = float(days)
        if s <= 0 or f <= 0 or d <= 0:
            return float("nan")
        t_f = d / float(day_count)
        t_d = d / float(usd_day_count)
        ratio = (f / s) if is_usd_base else (s / f)
        r_f = (ratio * (1.0 + r_d * t_d) - 1.0) / t_f
        return float(r_f)
    except Exception:
        return float("nan")


def _load_swap_rates_from_curve_browser(ccy_clean: str) -> pd.DataFrame:
    """Load latest 1M/3M/6M/1Y OIS/IRS rates from CurveBrowserEngine snapshots."""
    candidate_keys = _CURVE_BROWSER_KEY_MAP.get(ccy_clean, (f"{ccy_clean}-OIS", f"{ccy_clean}-IRS"))
    try:
        from src.analytics.engines.curve_browser_engine import CurveBrowserEngine
        cbe = CurveBrowserEngine()
    except Exception:
        return pd.DataFrame()

    for ck in candidate_keys:
        try:
            dates = cbe.load_curve_dates(ck)
            if not dates:
                continue
            latest_dt = dates[0]
            snap = cbe.load_curve_snapshot(ck, latest_dt)
            tenor_rates = snap.get("tenor_rates", {}) if isinstance(snap, dict) else {}
            if not tenor_rates:
                continue
            # Normalize keys & interpolate 1Y if missing between 6M and 2Y
            normalized = {}
            for k, v in tenor_rates.items():
                if v is None or not np.isfinite(float(v)):
                    continue
                ku = str(k).upper().replace("12M", "1Y")
                normalized[ku] = float(v)
            if "1Y" not in normalized and "6M" in normalized and "2Y" in normalized:
                normalized["1Y"] = normalized["6M"] + (normalized["2Y"] - normalized["6M"]) * (0.5 / 1.5)
            rows = []
            for t in ("1M", "3M", "6M", "1Y"):
                if t in normalized:
                    rows.append({
                        "date": pd.Timestamp(latest_dt).date(),
                        "ccy": ccy_clean,
                        "tenor": t,
                        "rate": normalized[t],
                        "curve_key": ck,
                    })
            if rows:
                return pd.DataFrame(rows)
        except Exception:
            continue
    return pd.DataFrame()


def load_swap_rates(ccy: str) -> pd.DataFrame:
    """Load swap rates for a specific currency with fast caching & CurveBrowserEngine canonical snapshots."""
    if not ccy or not isinstance(ccy, str) or len(ccy) != 3 or not ccy.isalpha():
        return pd.DataFrame()
    ccy_clean = ccy.strip().upper()

    now_ts = time.monotonic()
    cached = _SWAP_RATE_CACHE.get(ccy_clean)
    if cached and (now_ts - cached[0]) < 300.0 and not cached[1].empty:
        return cached[1].copy()

    # 1. Primary: CurveBrowserEngine latest canonical OIS/IRS snapshots
    cb_df = _load_swap_rates_from_curve_browser(ccy_clean)
    if not cb_df.empty:
        _SWAP_RATE_CACHE[ccy_clean] = (now_ts, cb_df)
        return cb_df.copy()

    # 2. Fallback: governed rates.ois.history if populated
    try:
        df = dao.datasets.load(
            "rates.ois.history",
            filters={
                "ccy": ccy_clean,
                "start_date": date.today() - timedelta(days=756),
            },
        ).require_usable()
        if df is not None and not df.empty:
            out = df.rename(columns={"quote_date": "date"})
            _SWAP_RATE_CACHE[ccy_clean] = (now_ts, out)
            return out.copy()
    except Exception:
        pass

    return pd.DataFrame()


CIP_TENORS = ["1M", "3M", "6M", "12M"]
CIP_TENOR_DAYS = {"1M": 30, "3M": 91, "6M": 182, "12M": 365}

PAIR_TO_CCY = {
    "EURUSD": ("EUR", "USD"), "USDJPY": ("JPY", "USD"),
    "GBPUSD": ("GBP", "USD"), "USDCHF": ("CHF", "USD"),
    "AUDUSD": ("AUD", "USD"), "USDCAD": ("CAD", "USD"),
    "NZDUSD": ("NZD", "USD"), "USDCNH": ("CNH", "USD"),
    "USDMXN": ("MXN", "USD"), "USDSGD": ("SGD", "USD"),
    "USDINR": ("INR", "USD"), "USDKRW": ("KRW", "USD"),
    "USDTWD": ("TWD", "USD"), "USDMYR": ("MYR", "USD"),
    "USDIDR": ("IDR", "USD"), "USDTHB": ("THB", "USD"),
    "USDPHP": ("PHP", "USD"), "EURJPY": ("EUR", "JPY"),
    "GBPJPY": ("GBP", "JPY"),
}


@dataclass
class CIPSnapshot:
    """CIP deviation snapshot for one pair/tenor/date."""
    pair: str
    tenor: str
    quote_date: date
    spot: Optional[float]
    fwd_points: Optional[float]
    outright: Optional[float]
    fwd_implied_rate: Optional[float]
    usd_rate: Optional[float]
    foreign_rate: Optional[float]
    cip_basis_bps: Optional[float]
    ois_cut: Optional[str] = None


def _hydrate_fx_forwards_from_daily_prices(pairs: List[str], lookback_days: int = 120) -> pd.DataFrame:
    """Hydrate FX forward points & outrights from canonical daily_prices swap point series."""
    end_dt = date.today()
    start_dt = end_dt - timedelta(days=min(max(lookback_days, 45), 180))
    sym_set = set()
    for p in pairs:
        prefix = _FWD_PAIR_SWAP_PREFIX.get(p)
        if not prefix:
            continue
        sym_set.add(f"{p} Curncy")
        for t in CIP_TENORS:
            sym_set.add(f"{prefix}{t} Curncy")
    if not sym_set:
        return pd.DataFrame()

    try:
        res = unified_dao.market.history(
            symbols=tuple(sorted(sym_set)),
            start=start_dt,
            end=end_dt,
            fields=("close_price",),
            policy=AccessPolicy.BACKTEST,
            knowledge_cutoff=datetime.now(timezone.utc),
        )
        raw = getattr(res, "data", None)
    except Exception:
        return pd.DataFrame()

    if raw is None or raw.empty:
        return pd.DataFrame()

    if {"trade_date", "symbol", "close_price"}.issubset(raw.columns):
        wide = raw.assign(trade_date=pd.to_datetime(raw["trade_date"])).pivot_table(
            index="trade_date", columns="symbol", values="close_price", aggfunc="last"
        ).sort_index()
    else:
        wide = raw.copy()
        wide.index = pd.to_datetime(wide.index, errors="coerce")
        wide = wide[wide.index.notna()].sort_index()

    wide = wide.apply(pd.to_numeric, errors="coerce").ffill(limit=10)
    rows = []
    for p in pairs:
        prefix = _FWD_PAIR_SWAP_PREFIX.get(p)
        spot_sym = f"{p} Curncy"
        if not prefix or spot_sym not in wide.columns:
            continue
        spot_s = wide[spot_sym].dropna()
        if spot_s.empty:
            continue
        scale = FXForwardPricer.pip_scale(p)
        for t in CIP_TENORS:
            pts_sym = f"{prefix}{t} Curncy"
            if pts_sym not in wide.columns:
                continue
            pts_s = wide[pts_sym].dropna()
            if pts_s.empty:
                continue
            aligned = pd.concat([spot_s.rename("spot"), pts_s.rename("pts")], axis=1).dropna().tail(30)
            for idx_d, r in aligned.iterrows():
                sp = float(r["spot"])
                pts = float(r["pts"])
                outright = sp + (pts / scale)
                if sp > 0 and outright > 0:
                    rows.append({
                        "pair": p,
                        "tenor": t,
                        "quote_date": pd.Timestamp(idx_d).date(),
                        "spot": sp,
                        "fwd_points": pts,
                        "outright": outright,
                    })
    return pd.DataFrame(rows)


def load_fx_forwards(pair: str, lookback_days: int = 756) -> pd.DataFrame:
    """Load forward points for a pair (datasets first, canonical daily_prices swap points fallback)."""
    try:
        df = dao.datasets.load(
            "fx_forwards.history",
            filters={
                "pair": pair,
                "start_date": date.today() - timedelta(days=lookback_days),
            },
        ).require_usable()
        if df is not None and not df.empty:
            return df
    except Exception:
        pass

    now_ts = time.monotonic()
    cached = _FWD_CACHE.get(pair)
    if cached and (now_ts - cached[0]) < 180.0 and not cached[1].empty:
        return cached[1].copy()

    hyd = _hydrate_fx_forwards_from_daily_prices([pair], lookback_days=lookback_days)
    if not hyd.empty:
        _FWD_CACHE[pair] = (now_ts, hyd)
        return hyd.copy()
    return pd.DataFrame()


def load_spot_from_forwards(pair: str) -> Optional[pd.DataFrame]:
    """Infer spot from canonical daily_prices."""
    ticker = f"{pair} Curncy" if len(pair) == 6 else f"{pair[:3]} Curncy"
    try:
        frame = unified_dao.market.history(
            symbols=(ticker,),
            start=date.today() - timedelta(days=756),
            end=date.today(),
            fields=("close_price",),
            policy=AccessPolicy.BACKTEST,
            knowledge_cutoff=datetime.now(timezone.utc),
        ).require_usable()
        return frame.rename(columns={"trade_date": "date", "close_price": "spot"})
    except Exception:
        return pd.DataFrame()


def load_usd_swap_rates() -> pd.DataFrame:
    """Load USD SOFR OIS/IRS rates."""
    return load_swap_rates("USD")


def _match_rate_on_date(
    swap_df: pd.DataFrame,
    target_date: date,
    max_lag_days: int = 5,
) -> Optional[Tuple[float, date]]:
    """Find exact or most-recent prior OIS rate within max_lag_days of target_date."""
    if swap_df is None or swap_df.empty or "date" not in swap_df.columns:
        return None
    df_copy = swap_df.copy()
    df_copy["_d"] = pd.to_datetime(df_copy["date"], errors="coerce").dt.date
    df_copy = df_copy.dropna(subset=["_d", "rate"]).sort_values("_d")
    if df_copy.empty:
        return None
    target_d = pd.Timestamp(target_date).date()
    eligible = df_copy[df_copy["_d"] <= target_d]
    if eligible.empty:
        return None
    row = eligible.iloc[-1]
    matched_d = row["_d"]
    if (target_d - matched_d).days > max_lag_days:
        return None
    return float(row["rate"]) / 100.0, matched_d


def compute_cip_basis(
    pair: str,
    lookback_days: int = 756,
    pairs_data: Optional[pd.DataFrame] = None,
    max_date_lag_days: int = 5,
) -> List[CIPSnapshot]:
    """Compute CIP basis for all tenors of a pair with aligned quote dates and currency day-counts."""
    if pairs_data is None:
        try:
            pairs_data = load_fx_forwards(pair, lookback_days)
        except Exception as exc:
            logger.info("CIP forwards unavailable for %s: %s", pair, exc)
            return []
    if pairs_data is None or pairs_data.empty:
        return []

    ccy_pair = PAIR_TO_CCY.get(pair)
    if not ccy_pair:
        return []
    foreign_ccy, domestic_ccy = ccy_pair
    if domestic_ccy != "USD":
        return []

    usd_swaps = load_usd_swap_rates()
    if usd_swaps is None or usd_swaps.empty:
        logger.warning("No USD swap rates available for CIP basis")
        return []

    local_swaps = load_swap_rates(foreign_ccy)
    if local_swaps is None or local_swaps.empty:
        # Skip currencies without canonical swap/OIS curves instead of using synthetic constants
        return []

    snapshots: List[CIPSnapshot] = []
    scale = FXForwardPricer.pip_scale(pair)
    usd_dc = get_currency_day_count("USD")
    foreign_dc = get_currency_day_count(foreign_ccy)
    is_usd_base = pair.startswith("USD")

    for tenor in CIP_TENORS:
        tenor_data = pairs_data[pairs_data["tenor"] == tenor]
        if tenor_data.empty:
            continue

        latest = tenor_data.groupby("quote_date").last().reset_index()
        usd_tenor = {"1M": "1M", "3M": "3M", "6M": "6M", "12M": "1Y"}.get(tenor, tenor)
        usd_tenor_data = usd_swaps[usd_swaps["tenor"] == usd_tenor] if "tenor" in usd_swaps.columns else usd_swaps
        if usd_tenor_data.empty:
            continue

        f_sub = local_swaps[local_swaps["tenor"] == usd_tenor] if "tenor" in local_swaps.columns else local_swaps
        if f_sub.empty:
            continue

        days = CIP_TENOR_DAYS.get(tenor, 91)

        # Align onto FX forward dates within max_date_lag_days of an available OIS snapshot
        # (prevents stale OIS curves from dropping every pair when recent FX fwds exceed max_date_lag_days)
        latest_dates = pd.to_datetime(latest["quote_date"], errors="coerce").dt.date
        usd_max_d = pd.to_datetime(usd_tenor_data["date"], errors="coerce").dt.date.max()
        f_max_d = pd.to_datetime(f_sub["date"], errors="coerce").dt.date.max()
        if pd.notna(usd_max_d) and pd.notna(f_max_d):
            ois_ceiling = min(usd_max_d, f_max_d) + timedelta(days=max_date_lag_days)
            eligible_fwds = latest[latest_dates <= ois_ceiling]
            if eligible_fwds.empty:
                eligible_fwds = latest
        else:
            eligible_fwds = latest

        for _, fwd_row in eligible_fwds.tail(5).iterrows():
            qd = pd.Timestamp(fwd_row["quote_date"]).date()
            usd_match = _match_rate_on_date(usd_tenor_data, qd, max_lag_days=max_date_lag_days)
            f_match = _match_rate_on_date(f_sub, qd, max_lag_days=max_date_lag_days)
            if usd_match is None or f_match is None:
                continue

            usd_rate, usd_cut_d = usd_match
            foreign_rate_dec, f_cut_d = f_match
            if abs((usd_cut_d - f_cut_d).days) > max_date_lag_days:
                continue
            ois_cut_label = f"USD:{usd_cut_d.isoformat()} / {foreign_ccy}:{f_cut_d.isoformat()}"

            fwd_pts = fwd_row.get("fwd_points")
            outright = fwd_row.get("outright")
            spot_est = fwd_row.get("spot")
            if (spot_est is None or not np.isfinite(float(spot_est))) and outright and fwd_pts is not None:
                spot_est = float(outright) - float(fwd_pts) / scale

            if not outright or not spot_est or float(outright) <= 0 or float(spot_est) <= 0:
                continue

            outright_f = float(outright)
            spot_f = float(spot_est)

            fwd_implied_foreign = implied_foreign_rate(
                spot=spot_f,
                forward=outright_f,
                usd_rate=usd_rate,
                days=days,
                day_count=foreign_dc,
                is_usd_base=is_usd_base,
                usd_day_count=usd_dc,
            )
            if not np.isfinite(fwd_implied_foreign):
                continue
            cip_basis = float((fwd_implied_foreign - foreign_rate_dec) * 10000.0)

            snapshots.append(
                CIPSnapshot(
                    pair=pair,
                    tenor=tenor,
                    quote_date=qd,
                    spot=round(spot_f, 5),
                    fwd_points=round(float(fwd_pts), 4) if fwd_pts is not None else None,
                    outright=round(outright_f, 5),
                    fwd_implied_rate=round(fwd_implied_foreign * 100.0, 4),
                    usd_rate=round(usd_rate * 100.0, 4),
                    foreign_rate=round(foreign_rate_dec * 100.0, 4),
                    cip_basis_bps=round(cip_basis, 2),
                    ois_cut=ois_cut_label,
                )
            )

    return snapshots


def get_all_cip_basis(lookback_days: int = 365) -> pd.DataFrame:
    """Compute CIP basis across supported USD pairs & tenors using a single batch DAO fetch."""
    target_pairs = [p for p in _FWD_PAIR_SWAP_PREFIX if p in PAIR_TO_CCY]
    batch_fwds = _hydrate_fx_forwards_from_daily_prices(target_pairs, lookback_days=lookback_days)

    all_rows = []
    for pair in target_pairs:
        sub_fwds = batch_fwds[batch_fwds["pair"] == pair] if not batch_fwds.empty else None
        snapshots = compute_cip_basis(pair, lookback_days, pairs_data=sub_fwds)
        for s in snapshots:
            all_rows.append({
                "Pair": s.pair,
                "Tenor": s.tenor,
                "Date": s.quote_date,
                "Spot": s.spot,
                "Fwd Pts": s.fwd_points,
                "Outright": s.outright,
                "Fwd Implied Rate": s.fwd_implied_rate,
                "USD Rate": s.usd_rate,
                "Foreign Rate": s.foreign_rate,
                "CIP Basis (bps)": s.cip_basis_bps,
                "OIS Cut": s.ois_cut or "",
            })

    return pd.DataFrame(all_rows)


def get_latest_cip_summary() -> pd.DataFrame:
    """Get the latest CIP basis for each pair and tenor."""
    df = get_all_cip_basis(lookback_days=365)
    if df.empty:
        return df

    latest = df.loc[df.groupby(["Pair", "Tenor"])["Date"].idxmax()]
    return latest.sort_values(["Pair", "Tenor"]).reset_index(drop=True)


def get_cip_table(pairs: Optional[List[str]] = None, lookback_days: int = 365) -> pd.DataFrame:
    """Compute CIP basis table across requested pairs using per-currency swap/OIS rates."""
    target_pairs = pairs if pairs is not None else [p for p in _FWD_PAIR_SWAP_PREFIX if p in PAIR_TO_CCY]
    batch_fwds = _hydrate_fx_forwards_from_daily_prices(target_pairs, lookback_days=lookback_days)
    all_rows = []
    for pair in target_pairs:
        sub_fwds = batch_fwds[batch_fwds["pair"] == pair] if not batch_fwds.empty else None
        snapshots = compute_cip_basis(pair, lookback_days, pairs_data=sub_fwds)
        for s in snapshots:
            all_rows.append({
                "Pair": s.pair,
                "Tenor": s.tenor,
                "Date": s.quote_date,
                "Spot": s.spot,
                "Fwd Pts": s.fwd_points,
                "Outright": s.outright,
                "Fwd Implied Rate": s.fwd_implied_rate,
                "USD Rate": s.usd_rate,
                "Foreign Rate": s.foreign_rate,
                "CIP Basis (bps)": s.cip_basis_bps,
                "OIS Cut": s.ois_cut or "",
            })
    df = pd.DataFrame(all_rows)
    if df.empty:
        return df
    latest = df.loc[df.groupby(["Pair", "Tenor"])["Date"].idxmax()]
    return latest.sort_values("CIP Basis (bps)").reset_index(drop=True)
