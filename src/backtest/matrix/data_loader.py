"""Single-batch UnifiedDAO market data loader for the Strategy Matrix engine."""

from __future__ import annotations

import datetime as dt
import logging
from typing import Any, Sequence

import numpy as np
import pandas as pd

from src.data import unified_dao
from src.data.access.types import AccessPolicy

from .types import (
    FXPairDataset,
    HORIZON_SPECS,
    MatrixConfig,
    MatrixMarketBundle,
    RatesCurveDataset,
    is_em_fx_pair,
    normalize_fx_pair,
)

logger = logging.getLogger(__name__)

_VOL_TENORS: tuple[str, ...] = ("1W", "2W", "1M", "3M")
_VOL_QUOTE_TYPES: tuple[str, ...] = ("ATM", "25R", "25B", "10R", "10B")
_FWD_TENORS: tuple[str, ...] = ("1W", "1M", "3M")
_USD_OIS_CANDIDATES: tuple[str, ...] = (
    "SOFRRATE Index",
    "USOSFR1Z Curncy",
    "USOSFR1M Curncy",
    "USOSFR1 Curncy",
    "USGG3M Index",
)
_MIN_SERIES_OBS: int = 20

_PIP_SCALE_1: frozenset[str] = frozenset({"KRW", "IDR", "TWD", "PHP", "CLP", "COP", "VND", "ARS"})
_PIP_SCALE_100: frozenset[str] = frozenset({"JPY", "THB", "INR", "HUF"})
_PIP_SCALE_1000: frozenset[str] = frozenset({"CZK"})

_NDF_FWD_PREFIX: dict[str, str] = {
    "USDKRW": "KWN",
    "USDTWD": "NTN",
    "USDPHP": "PPN",
    "USDINR": "IRN",
    "USDIDR": "IHN",
    "USDMYR": "MRN",
}

RATES_CURVE_SPECS: dict[str, dict[str, Any]] = {
    "USD_SOFR": {
        "currency": "USD",
        "funding": ("USOSFR1 Curncy", "USGG3M Index"),
        "pillars": {
            1.0: "USOSFR1 Curncy", 2.0: "USOSFR2 Curncy", 3.0: "USOSFR3 Curncy",
            5.0: "USOSFR5 Curncy", 7.0: "USOSFR7 Curncy", 10.0: "USOSFR10 Curncy",
            20.0: "USOSFR20 Curncy", 30.0: "USOSFR30 Curncy",
        },
    },
    "USD_UST": {
        "currency": "USD",
        "funding": ("USGG3M Index", "USOSFR1 Curncy"),
        "pillars": {
            2.0: "USGG2YR Index", 3.0: "USGG3YR Index", 5.0: "USGG5YR Index",
            7.0: "USGG7YR Index", 10.0: "USGG10YR Index", 20.0: "USGG20YR Index",
            30.0: "USGG30YR Index",
        },
    },
    "USD_BEI": {
        "currency": "USD",
        "funding": ("USGG3M Index", "USOSFR1 Curncy"),
        "pillars": {
            2.0: "USGGBE02 Index", 3.0: "USGGBE03 Index", 5.0: "USGGBE05 Index",
            7.0: "USGGBE07 Index", 10.0: "USGGBE10 Index", 20.0: "USGGBE20 Index",
            30.0: "USGGBE30 Index",
        },
    },
    "EUR_ESTR": {
        "currency": "EUR",
        "funding": ("EESWE1 Curncy", "EESWE2 Curncy"),
        "pillars": {
            1.0: "EESWE1 Curncy", 2.0: "EESWE2 Curncy", 5.0: "EESWE5 Curncy",
            10.0: "EESWE10 Curncy", 30.0: "EESWE30 Curncy",
        },
    },
    "SGD_SORA": {
        "currency": "SGD",
        "funding": ("SDSOA2 Curncy",),
        "pillars": {2.0: "SDSOA2 Curncy", 5.0: "SDSOA5 Curncy", 10.0: "SDSOA10 Curncy"},
    },
    "JPY_TONA": {
        "currency": "JPY",
        "funding": ("JYSOA2 Curncy",),
        "pillars": {2.0: "JYSOA2 Curncy", 5.0: "JYSOA5 Curncy", 10.0: "JYSOA10 Curncy"},
    },
    "GBP_SONIA": {
        "currency": "GBP",
        "funding": ("BPSWS1 Curncy", "BPSWS2 Curncy"),
        "pillars": {
            1.0: "BPSWS1 Curncy", 2.0: "BPSWS2 Curncy", 3.0: "BPSWS3 Curncy",
            5.0: "BPSWS5 Curncy", 7.0: "BPSWS7 Curncy", 10.0: "BPSWS10 Curncy",
            30.0: "BPSWS30 Curncy",
        },
    },
    "AUD_SWAP": {
        "currency": "AUD",
        "funding": ("ADSW1 Curncy", "ADSW2 Curncy"),
        "pillars": {
            1.0: "ADSW1 Curncy", 2.0: "ADSW2 Curncy", 3.0: "ADSW3 Curncy",
            5.0: "ADSW5 Curncy", 10.0: "ADSW10 Curncy",
        },
    },
}


def _fx_pip_scale(pair: str) -> float:
    """Internal Bloomberg FWD_SCALE convention fallback when FXForwardPricer is absent."""
    clean = normalize_fx_pair(pair)
    quote = clean[3:6] if len(clean) >= 6 else clean
    if quote in _PIP_SCALE_1:
        return 1.0
    if quote in _PIP_SCALE_100:
        return 100.0
    if quote in _PIP_SCALE_1000:
        return 1000.0
    return 10000.0


def get_fx_pip_scale(pair: str) -> float:
    """Resolve Bloomberg FWD_SCALE via FXForwardPricer when available, else fallback."""
    clean = normalize_fx_pair(pair)
    try:
        from src.pricing.fx_forward_pricer import FXForwardPricer

        return float(FXForwardPricer.pip_scale(clean))
    except (ImportError, AttributeError):
        return _fx_pip_scale(clean)


def _fx_vol_prefixes(pair: str) -> tuple[str, ...]:
    """Return ordered Bloomberg vol ticker prefixes (full pair first, short ccy second)."""
    clean = normalize_fx_pair(pair)
    prefixes = [clean]
    if len(clean) == 6:
        base, quote = clean[:3], clean[3:]
        if base == "USD" and quote != "USD":
            prefixes.append(quote)
        elif quote == "USD" and base != "USD":
            prefixes.append(base)
    return tuple(dict.fromkeys(prefixes))


def _fx_vol_candidates_for_pair(pair: str) -> list[str]:
    """Generate all plausible Bloomberg vol smile ticker aliases for a pair."""
    candidates: list[str] = []
    prefixes = _fx_vol_prefixes(pair)
    for tenor in _VOL_TENORS:
        for quote_type in _VOL_QUOTE_TYPES:
            token = "V" if quote_type == "ATM" else quote_type
            for prefix in prefixes:
                candidates.append(f"{prefix}{token}{tenor} Curncy")
    return candidates


def _fx_vol_node_candidates(prefixes: tuple[str, ...], tenor: str, quote_type: str) -> list[str]:
    """Return ordered Bloomberg vol ticker aliases for one (tenor, quote_type) node."""
    token = "V" if quote_type == "ATM" else quote_type
    cands: list[str] = []
    for prefix in prefixes:
        cands.append(f"{prefix}{token}{tenor} Curncy")
        cands.append(f"{prefix}{token}{tenor}")
    return cands


def _select_best_vol_alias(
    candidates: Sequence[str],
    available_symbols: set[str],
    close_df: pd.DataFrame | None,
    end_date: dt.date | dt.datetime | pd.Timestamp | None = None,
) -> str | None:
    """Pick the deepest, freshest candidate up to ``end_date`` (or first available if close_df is None)."""
    present = [(idx, c) for idx, c in enumerate(candidates) if c in available_symbols]
    if not present:
        return None
    if close_df is None:
        return present[0][1]

    if end_date is not None:
        end_ts = pd.Timestamp(end_date)
        end_d = end_ts.tz_convert("UTC").date() if end_ts.tzinfo is not None else end_ts.date()
        dt_idx = pd.DatetimeIndex(close_df.index)
        idx_dates = dt_idx.tz_convert("UTC").date if dt_idx.tz is not None else dt_idx.date
        scoped_df = close_df.loc[idx_dates <= end_d]
    else:
        scoped_df = close_df
    best_key: tuple[int, Any, int] | None = None
    best_sym: str | None = None
    for pref_idx, sym in present:
        if sym not in scoped_df.columns:
            continue
        ser = pd.to_numeric(scoped_df[sym], errors="coerce").dropna()
        if ser.empty:
            continue
        key = (int(ser.shape[0]), ser.index.max(), -pref_idx)
        if best_key is None or key > best_key:
            best_key = key
            best_sym = sym
    return best_sym


def resolve_fx_vol_aliases(
    pair: str,
    available_symbols: set[str],
    close_df: pd.DataFrame | None = None,
    end_date: dt.date | dt.datetime | pd.Timestamp | None = None,
) -> dict[str, str]:
    """Map 'TENOR:QUOTE' keys to the best canonical Bloomberg ticker present in DB up to ``end_date``."""
    resolved: dict[str, str] = {}
    prefixes = _fx_vol_prefixes(pair)
    for tenor in _VOL_TENORS:
        for quote_type in _VOL_QUOTE_TYPES:
            cands = _fx_vol_node_candidates(prefixes, tenor, quote_type)
            chosen = _select_best_vol_alias(cands, available_symbols, close_df, end_date=end_date)
            if chosen is not None:
                resolved[f"{tenor}:{quote_type}"] = chosen
    return resolved


def _fx_spot_candidates(pair: str) -> tuple[str, ...]:
    clean = normalize_fx_pair(pair)
    cands = [f"{clean} Curncy", clean]
    if clean == "XAUUSD":
        cands.insert(0, "XAU Curncy")
    return tuple(dict.fromkeys(cands))


def _fx_fwd_candidates(pair: str, tenor: str) -> tuple[str, ...]:
    clean = normalize_fx_pair(pair)
    prefixes: list[str] = []
    if clean in _NDF_FWD_PREFIX:
        prefixes.append(_NDF_FWD_PREFIX[clean])
    if len(clean) == 6:
        base, quote = clean[:3], clean[3:]
        short = quote if base == "USD" else (base if quote == "USD" else "")
        if short:
            prefixes.append(short)
    prefixes.append(clean)
    return tuple(f"{p}{tenor} Curncy" for p in dict.fromkeys(prefixes))


def interpolate_2w_vol(vol_1w: pd.Series, vol_1m: pd.Series) -> tuple[pd.Series, pd.Series]:
    """Interpolate 2W ATM vol (pct pts) via total variance with calendar-inversion clamp."""
    t_1w = HORIZON_SPECS["1W"][1]
    t_2w = HORIZON_SPECS["2W"][1]
    t_1m = HORIZON_SPECS["1M"][1]
    alpha = (t_2w - t_1w) / (t_1m - t_1w)

    s_1w, s_1m = vol_1w.astype(float).align(vol_1m.astype(float), join="outer")
    w_1w = np.square(s_1w / 100.0) * t_1w
    w_1m = np.square(s_1m / 100.0) * t_1m
    valid = np.isfinite(w_1w) & np.isfinite(w_1m) & (s_1w > 0.0) & (s_1m > 0.0)

    clamped = pd.Series(False, index=s_1w.index, dtype=bool)
    clamped.loc[valid] = (w_1m.loc[valid] < w_1w.loc[valid])

    w_raw = w_1w + alpha * (w_1m - w_1w)
    w_2w = np.where(clamped, w_1w, w_raw)
    vol_2w_vals = np.where(valid, 100.0 * np.sqrt(np.maximum(w_2w, 0.0) / t_2w), np.nan)
    vol_2w = pd.Series(vol_2w_vals, index=s_1w.index, dtype=float)
    return vol_2w, clamped


def _interpolate_2w_linear(s_1w: pd.Series, s_1m: pd.Series) -> pd.Series:
    """Linearly interpolate 2W skew/butterfly quotes in calendar time T."""
    t_1w, t_2w, t_1m = HORIZON_SPECS["1W"][1], HORIZON_SPECS["2W"][1], HORIZON_SPECS["1M"][1]
    alpha = (t_2w - t_1w) / (t_1m - t_1w)
    a, b = s_1w.astype(float).align(s_1m.astype(float), join="outer")
    return a + alpha * (b - a)


def _collect_candidate_symbols(config: MatrixConfig) -> list[str]:
    """Collect every candidate DB symbol needed for discovery before querying history."""
    cands: list[str] = list(_USD_OIS_CANDIDATES)
    for pair in config.fx_pairs:
        cands.extend(_fx_spot_candidates(pair))
        cands.extend(_fx_vol_candidates_for_pair(pair))
        for tenor in _FWD_TENORS:
            cands.extend(_fx_fwd_candidates(pair, tenor))
    for curve_id in config.rates_curves:
        spec = RATES_CURVE_SPECS.get(curve_id)
        if spec:
            cands.extend(spec["funding"])
            cands.extend(spec["pillars"].values())
    return list(dict.fromkeys(cands))


def _discover_available_symbols(dao_client: Any, candidates: Sequence[str]) -> set[str]:
    """Query reference.instruments() (plus canonical daily_prices fallback) for candidate symbols."""
    found: set[str] = set()
    ref = getattr(dao_client, "reference", None)
    if ref is not None and hasattr(ref, "instruments"):
        try:
            res = ref.instruments(list(candidates))
        except TypeError:
            res = ref.instruments()
        except Exception as exc:
            logger.warning("DAO reference.instruments lookup failed: %s", exc)
            res = None
        frame = getattr(res, "data", None)
        if frame is not None and not getattr(frame, "empty", True) and "symbol" in frame.columns:
            found.update(frame["symbol"].dropna().astype(str).tolist())

    # If reference registry omitted symbols that exist in daily_prices, intersect directly
    if len(found) < len(candidates) and hasattr(dao_client, "_get_components"):
        try:
            from sqlalchemy import text
            with dao_client.canonical_connection() as conn:
                db_syms = {r[0] for r in conn.execute(text("SELECT DISTINCT symbol FROM daily_prices")).fetchall()}
            found.update(db_syms.intersection(set(candidates)))
        except Exception:
            pass
    return found


def _normalize_history_index(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()
    out = df.copy()
    if not isinstance(out.index, pd.DatetimeIndex):
        out.index = pd.to_datetime(out.index, errors="coerce")
    out = out[~out.index.isna()].sort_index()
    return out


def _config_knowledge_cutoff(config: MatrixConfig) -> dt.datetime:
    """Return end-of-day UTC knowledge cutoff derived strictly from ``config.end_date``."""
    end_d = config.end_date
    return dt.datetime(end_d.year, end_d.month, end_d.day, 23, 59, 59, tzinfo=dt.timezone.utc)


def _collect_pit_meta(res: Any, pit_sink: dict[str, Any] | None) -> None:
    """Capture snapshot_id, PIT grading, and PIT warning codes from a DAO DataResult."""
    if pit_sink is None or res is None:
        return
    snap = getattr(res, "snapshot_id", None)
    if snap:
        s_str = str(snap)
        if s_str not in pit_sink["snapshots"]:
            pit_sink["snapshots"].append(s_str)
    raw_status = getattr(res, "status", None)
    status_str = str(getattr(raw_status, "value", raw_status) or "").upper()
    raw_grading = getattr(res, "pit_grading", None)
    warn_codes: list[str] = []
    for w in getattr(res, "warnings", ()) or ():
        code = str(getattr(w, "code", w) or "").strip()
        if code:
            warn_codes.append(code)
            if code not in pit_sink["warnings"]:
                pit_sink["warnings"].append(code)
    if (
        status_str == "DEGRADED"
        or (raw_grading is not None and int(raw_grading) >= 2)
        or "REVISED_PROXY_LAG_SHIFTED" in warn_codes
    ):
        pit_sink["grading"] = max(int(pit_sink["grading"]), int(raw_grading) if raw_grading is not None else 2)


def _resilient_history_query(
    dao_client: Any,
    symbols: Sequence[str],
    config: MatrixConfig,
    fields: tuple[str, ...],
    pit_sink: dict[str, Any] | None = None,
) -> pd.DataFrame:
    """Fetch BACKTEST + knowledge_cutoff history with chunk split salvage on partial missing symbols."""
    clean_syms = list(dict.fromkeys(symbols))
    if not clean_syms:
        return pd.DataFrame()
    cutoff_utc = _config_knowledge_cutoff(config)

    def _fetch_chunk(chunk: Sequence[str]) -> pd.DataFrame:
        try:
            res = dao_client.market.history(
                symbols=tuple(chunk),
                start=config.start_date,
                end=config.end_date,
                fields=fields,
                policy=AccessPolicy.BACKTEST,
                knowledge_cutoff=cutoff_utc,
            )
            _collect_pit_meta(res, pit_sink)
            return _normalize_history_index(getattr(res, "data", None))
        except Exception:
            return pd.DataFrame()

    raw = _fetch_chunk(clean_syms)
    if not raw.empty or len(clean_syms) <= 1:
        return raw

    # Binary split salvage so missing symbols don't poison valid ones without N individual queries
    def _salvage(chunk: list[str]) -> list[pd.DataFrame]:
        df_c = _fetch_chunk(chunk)
        if not df_c.empty:
            return [df_c]
        if len(chunk) <= 1:
            return []
        mid = len(chunk) // 2
        return _salvage(chunk[:mid]) + _salvage(chunk[mid:])

    parts = _salvage(clean_syms)
    return pd.concat(parts, axis=1) if parts else pd.DataFrame()


def _fetch_close_matrix(
    dao_client: Any,
    symbols: Sequence[str],
    config: MatrixConfig,
    pit_sink: dict[str, Any] | None = None,
) -> pd.DataFrame:
    """Single-batch close_price query restricted strictly to existing DB symbols."""
    if not symbols:
        return pd.DataFrame()
    frame = _resilient_history_query(dao_client, symbols, config, ("close_price",), pit_sink=pit_sink)
    if not frame.empty and isinstance(frame.columns, pd.MultiIndex):
        frame = frame.xs("close_price", axis=1, level=1) if "close_price" in frame.columns.get_level_values(1) else frame
    return frame


def _fetch_spot_ohlc(
    dao_client: Any,
    spot_symbols: Sequence[str],
    config: MatrixConfig,
    pit_sink: dict[str, Any] | None = None,
) -> dict[str, dict[str, pd.Series]]:
    """Batch-load close/high/low for existing FX spot tickers."""
    if not spot_symbols:
        return {}
    raw = _resilient_history_query(dao_client, spot_symbols, config, ("close_price", "high_price", "low_price"), pit_sink=pit_sink)
    return _unpack_ohlc_frame(raw, spot_symbols)


def _unpack_ohlc_frame(raw: pd.DataFrame, spot_symbols: Sequence[str]) -> dict[str, dict[str, pd.Series]]:
    """Extract per-symbol close/high/low series from MultiIndex or flat DataFrame."""
    out: dict[str, dict[str, pd.Series]] = {}
    if raw.empty:
        return out
    is_multi = isinstance(raw.columns, pd.MultiIndex)
    for sym in spot_symbols:
        if is_multi and (sym, "close_price") in raw.columns:
            close = pd.to_numeric(raw[(sym, "close_price")], errors="coerce").dropna()
            high = pd.to_numeric(raw[(sym, "high_price")], errors="coerce") if (sym, "high_price") in raw.columns else close
            low = pd.to_numeric(raw[(sym, "low_price")], errors="coerce") if (sym, "low_price") in raw.columns else close
            out[sym] = {"close": close, "high": high.reindex(close.index), "low": low.reindex(close.index)}
        elif not is_multi and sym in raw.columns:
            close = pd.to_numeric(raw[sym], errors="coerce").dropna()
            out[sym] = {"close": close, "high": close.copy(), "low": close.copy()}
    return out


def _load_fx_forwards_dataset_fallback(
    dao_client: Any,
    missing_pairs: Sequence[str],
    config: MatrixConfig,
    pit_sink: dict[str, Any] | None = None,
) -> dict[str, dict[str, pd.Series]]:
    """Fallback loader using governed fx_forwards.history_all dataset with BACKTEST cutoff."""
    if not missing_pairs or not hasattr(dao_client, "datasets"):
        return {}
    cutoff_utc = _config_knowledge_cutoff(config)
    try:
        res = dao_client.datasets.load(
            "fx_forwards.history_all",
            filters={
                "start_date": config.start_date.isoformat(),
                "end_date": config.end_date.isoformat(),
            },
            policy=AccessPolicy.BACKTEST,
            knowledge_cutoff=cutoff_utc,
        )
        _collect_pit_meta(res, pit_sink)
    except Exception:
        return {}
    df = getattr(res, "data", None)
    if df is None or getattr(df, "empty", True) or "pair" not in df.columns:
        return {}
    return _pivot_fx_forwards_fallback(df, set(missing_pairs), config)


def _pivot_fx_forwards_fallback(
    df: pd.DataFrame,
    target_pairs: set[str],
    config: MatrixConfig,
) -> dict[str, dict[str, pd.Series]]:
    work = df.copy()
    work["pair_norm"] = work["pair"].astype(str).map(normalize_fx_pair)
    work = work[work["pair_norm"].isin(target_pairs)]
    if work.empty or "quote_date" not in work.columns or "fwd_points" not in work.columns:
        return {}
    work["quote_date"] = pd.to_datetime(work["quote_date"], errors="coerce")
    work = work[(work["quote_date"] >= pd.Timestamp(config.start_date)) & (work["quote_date"] <= pd.Timestamp(config.end_date))]
    out: dict[str, dict[str, pd.Series]] = {}
    for pair, grp in work.groupby("pair_norm"):
        out[pair] = {}
        for tenor, tgrp in grp.groupby("tenor"):
            ser = pd.to_numeric(tgrp.set_index("quote_date")["fwd_points"], errors="coerce").sort_index().dropna()
            if not ser.empty:
                out[pair][str(tenor).upper()] = ser
    return out


def _align_causal_rate(rate_series: pd.Series, target_index: pd.DatetimeIndex) -> pd.Series:
    """Align a rate series onto target_index using causal forward-fill only (leading gaps -> 0.0)."""
    if rate_series.empty:
        return pd.Series(0.0, index=target_index, dtype=float)
    clean = pd.to_numeric(rate_series, errors="coerce").dropna()
    if clean.empty:
        return pd.Series(0.0, index=target_index, dtype=float)
    clean = clean[~clean.index.duplicated(keep="last")].sort_index()
    union_idx = clean.index.union(target_index)
    return clean.reindex(union_idx).sort_index().ffill().reindex(target_index).fillna(0.0)


def _compute_implied_rates(
    pair: str,
    spot: pd.Series,
    fwd_points: dict[str, pd.Series],
    pip_scale: float,
    usd_ois_dec: pd.Series,
) -> tuple[pd.Series, pd.Series, pd.Series, str | None]:
    """Compute decimal (carry_diff = rd - rf, rd, rf) satisfying F = S * exp((rd - rf) * T)."""
    idx = spot.index
    r_usd = _align_causal_rate(usd_ois_dec, idx)
    clean = normalize_fx_pair(pair)
    is_usd_quote = len(clean) == 6 and clean[3:] == "USD"
    chosen_tenor = next((t for t in ("1M", "3M", "1W") if t in fwd_points and not fwd_points[t].dropna().empty), None)
    if chosen_tenor is None:
        nan_ser = pd.Series(np.nan, index=idx, dtype=float)
        rd, rf = (r_usd.copy(), nan_ser.copy()) if is_usd_quote else (nan_ser.copy(), r_usd.copy())
        return nan_ser, rd, rf, f"{pair}: no forward points found; carry_diff marked NaN (carry UNAVAILABLE)"

    t_yr = HORIZON_SPECS[chosen_tenor][1]
    pts = fwd_points[chosen_tenor].reindex(idx).ffill()
    fwd = spot + pts / pip_scale
    valid = (spot > 0.0) & (fwd > 0.0) & np.isfinite(fwd)
    carry_vals = np.where(valid, np.log(fwd / spot) / t_yr, np.nan)
    carry_diff = pd.Series(carry_vals, index=idx, dtype=float)
    rd, rf = (r_usd.copy(), r_usd - carry_diff) if is_usd_quote else (r_usd + carry_diff, r_usd.copy())
    return carry_diff, rd, rf, None


def _classify_smile_provenance(vols: dict[str, dict[str, pd.Series]], used_2w_interp: bool) -> str:
    """Tag FX vol surface richness matching institutional provenance tiers."""
    present_quotes: set[str] = set()
    for qmap in vols.values():
        for qtype, ser in qmap.items():
            if not ser.dropna().empty:
                present_quotes.add(qtype)
    if {"ATM", "25R", "25B", "10R", "10B"}.issubset(present_quotes):
        tier = "Full 5-Pt Smile"
    elif {"ATM", "25R", "25B"}.issubset(present_quotes):
        tier = "3-Pt Smile"
    elif {"ATM", "25R"}.issubset(present_quotes):
        tier = "ATM+25R"
    elif "ATM" in present_quotes:
        tier = "ATM Only"
    else:
        tier = "Spot Only (No Vol)"
    return f"{tier} + 2W Var-Interp" if used_2w_interp else tier


def _assemble_fx_vols(
    vol_map: dict[str, str],
    close_df: pd.DataFrame,
    spot_index: pd.DatetimeIndex,
) -> tuple[dict[str, dict[str, pd.Series]], pd.Series, bool]:
    """Extract smile quotes (pct pts) and derive 2W via variance interpolation if absent."""
    vols: dict[str, dict[str, pd.Series]] = {}
    for key, sym in vol_map.items():
        if sym in close_df.columns:
            tenor, qtype = key.split(":", 1)
            ser = pd.to_numeric(close_df[sym], errors="coerce").reindex(spot_index)
            if not ser.dropna().empty:
                vols.setdefault(tenor, {})[qtype] = ser

    clamped_2w = pd.Series(False, index=spot_index, dtype=bool)
    used_2w_interp = False
    has_direct_2w = "2W" in vols and "ATM" in vols["2W"] and not vols["2W"]["ATM"].dropna().empty
    if not has_direct_2w and "1W" in vols and "1M" in vols and "ATM" in vols["1W"] and "ATM" in vols["1M"]:
        v2w, clamped_2w = interpolate_2w_vol(vols["1W"]["ATM"], vols["1M"]["ATM"])
        vols.setdefault("2W", {})["ATM"] = v2w.reindex(spot_index)
        clamped_2w = clamped_2w.reindex(spot_index).fillna(False).astype(bool)
        used_2w_interp = True
    if "1W" in vols and "1M" in vols:
        for qtype in ("25R", "25B"):
            if qtype in vols["1W"] and qtype in vols["1M"] and qtype not in vols.get("2W", {}):
                vols.setdefault("2W", {})[qtype] = _interpolate_2w_linear(vols["1W"][qtype], vols["1M"][qtype]).reindex(spot_index)
    return vols, clamped_2w, used_2w_interp


def _extract_pair_forwards(
    pair: str, available: set[str], close_df: pd.DataFrame, fwd_fallback: dict[str, dict[str, pd.Series]],
) -> tuple[dict[str, pd.Series], dict[str, str]]:
    """Extract available forward point series for one FX pair with fallback."""
    fwd_points: dict[str, pd.Series] = {}
    resolved: dict[str, str] = {}
    for tenor in _FWD_TENORS:
        fsym = next((c for c in _fx_fwd_candidates(pair, tenor) if c in available), None)
        if fsym and fsym in close_df.columns:
            ser = pd.to_numeric(close_df[fsym], errors="coerce").dropna()
            if not ser.empty:
                fwd_points[tenor], resolved[f"fwd:{tenor}"] = ser, fsym
    if not fwd_points and pair in fwd_fallback:
        fwd_points, resolved["fwd:source"] = dict(fwd_fallback[pair]), "fx_forwards.history_all"
    return fwd_points, resolved


def _build_fx_dataset(
    pair: str, available: set[str], spot_ohlc: dict[str, dict[str, pd.Series]],
    close_df: pd.DataFrame, fwd_fallback: dict[str, dict[str, pd.Series]],
    usd_ois_dec: pd.Series, end_date: dt.date | None = None,
) -> FXPairDataset:
    """Assemble one FXPairDataset with strict Zero-Mock UNAVAILABLE semantics."""
    pip_scale = get_fx_pip_scale(pair)
    spot_sym = next((c for c in _fx_spot_candidates(pair) if c in available), None)
    ohlc = spot_ohlc.get(spot_sym, {}) if spot_sym else {}
    spot = ohlc.get("close", pd.Series(dtype=float))
    if spot.dropna().shape[0] < _MIN_SERIES_OBS:
        msg = f"{pair}: spot history missing or < {_MIN_SERIES_OBS} observations ({spot.dropna().shape[0]} rows)"
        return FXPairDataset(
            pair=pair, pip_scale=pip_scale, is_em=is_em_fx_pair(pair),
            data_status="UNAVAILABLE", data_provenance="Missing Spot", warnings=[msg],
        )

    fwd_points, fwd_res = _extract_pair_forwards(pair, available, close_df, fwd_fallback)
    carry_diff, rd, rf, carry_warn = _compute_implied_rates(pair, spot, fwd_points, pip_scale, usd_ois_dec)
    vol_map = resolve_fx_vol_aliases(pair, available, close_df=close_df, end_date=end_date)
    resolved: dict[str, str] = {"spot": spot_sym or "", **fwd_res, **{f"vol:{k}": v for k, v in vol_map.items()}}
    vols, clamped_2w, used_2w = _assemble_fx_vols(vol_map, close_df, spot.index)
    base_prov = _classify_smile_provenance(vols, used_2w)
    provenance = f"{base_prov} [No Forwards]" if carry_warn else base_prov
    warnings_list = [carry_warn] if carry_warn else []
    if int(clamped_2w.sum()) > 0:
        warnings_list.append(f"{pair}: 2W total variance clamped on {int(clamped_2w.sum())} inverted days")

    return FXPairDataset(
        pair=pair, spot=spot, high=ohlc["high"], low=ohlc["low"],
        forward_points=fwd_points, carry_diff=carry_diff, rd=rd, rf=rf,
        vols=vols, vol_clamped_2w=clamped_2w, pip_scale=pip_scale,
        is_em=is_em_fx_pair(pair), data_status="VALID",
        data_provenance=provenance, warnings=warnings_list, resolved_tickers=resolved,
    )


def _build_rates_dataset(
    curve_id: str,
    available: set[str],
    close_df: pd.DataFrame,
) -> RatesCurveDataset:
    """Assemble one RatesCurveDataset (yields in percentage points)."""
    spec = RATES_CURVE_SPECS.get(curve_id)
    if spec is None:
        return RatesCurveDataset(
            curve_id=curve_id, data_status="UNAVAILABLE",
            data_provenance="Unknown Curve", warnings=[f"{curve_id}: unsupported rates curve"],
        )

    pillars: dict[float, pd.Series] = {}
    resolved: dict[str, str] = {}
    for mat_yrs, sym in spec["pillars"].items():
        if sym in available and sym in close_df.columns:
            ser = pd.to_numeric(close_df[sym], errors="coerce").dropna()
            if ser.shape[0] >= _MIN_SERIES_OBS:
                pillars[mat_yrs] = ser
                resolved[f"{mat_yrs:g}Y"] = sym

    if len(pillars) < 2:
        msg = f"{curve_id}: fewer than 2 pillars with >= {_MIN_SERIES_OBS} observations (found {len(pillars)})"
        return RatesCurveDataset(
            curve_id=curve_id, currency=spec["currency"], pillars=pillars,
            data_status="UNAVAILABLE", data_provenance="Insufficient Pillars",
            warnings=[msg], resolved_tickers=resolved,
        )

    fund_sym = next((s for s in spec["funding"] if s in available and s in close_df.columns), None)
    if fund_sym is not None:
        funding = pd.to_numeric(close_df[fund_sym], errors="coerce").dropna()
        resolved["funding"] = fund_sym
    else:
        shortest_mat = min(pillars.keys())
        funding = pillars[shortest_mat].copy()
        resolved["funding"] = resolved[f"{shortest_mat:g}Y"]

    provenance = f"{len(pillars)} Pillars ({min(pillars):g}Y-{max(pillars):g}Y)"
    return RatesCurveDataset(
        curve_id=curve_id, currency=spec["currency"], pillars=pillars,
        funding_rate=funding, data_status="VALID",
        data_provenance=provenance, warnings=[], resolved_tickers=resolved,
    )


def _extract_usd_ois_decimal(available: set[str], close_df: pd.DataFrame) -> pd.Series:
    """Splice USD OIS anchor candidates in _USD_OIS_CANDIDATES order (SOFRRATE Index first, USGG3M fallback)."""
    spliced: pd.Series | None = None
    for sym in _USD_OIS_CANDIDATES:
        if sym in available and sym in close_df.columns:
            ser = pd.to_numeric(close_df[sym], errors="coerce").dropna()
            if ser.empty:
                continue
            ser = ser[~ser.index.duplicated(keep="last")].sort_index()
            dec = ser / 100.0
            spliced = dec if spliced is None else spliced.combine_first(dec)
    if spliced is None:
        return pd.Series(dtype=float)
    return spliced.sort_index()


def _select_existing_spot_symbols(pairs: Sequence[str], available: set[str]) -> list[str]:
    selected: list[str] = []
    for pair in pairs:
        match = next((cand for cand in _fx_spot_candidates(pair) if cand in available), None)
        if match is not None:
            selected.append(match)
    return list(dict.fromkeys(selected))


def load_matrix_market_bundle(
    config: MatrixConfig,
    *,
    dao_client: Any = unified_dao,
) -> MatrixMarketBundle:
    """Batch-load all FX spot, forwards, vol smiles, and rates curves via UnifiedDAO."""
    candidates = _collect_candidate_symbols(config)
    available = _discover_available_symbols(dao_client, candidates)

    pit_sink: dict[str, Any] = {"snapshots": [], "grading": 1, "warnings": []}
    spot_syms = _select_existing_spot_symbols(config.fx_pairs, available)
    close_syms = [s for s in candidates if s in available and s not in set(spot_syms)]
    spot_ohlc = _fetch_spot_ohlc(dao_client, spot_syms, config, pit_sink=pit_sink)
    close_df = _fetch_close_matrix(dao_client, close_syms, config, pit_sink=pit_sink)

    pairs_missing_dp_fwd = [
        p for p in config.fx_pairs
        if not any(c in available for t in _FWD_TENORS for c in _fx_fwd_candidates(p, t))
    ]
    fwd_fallback = _load_fx_forwards_dataset_fallback(dao_client, pairs_missing_dp_fwd, config, pit_sink=pit_sink)
    usd_ois_dec = _extract_usd_ois_decimal(available, close_df)

    warnings_list: list[str] = []
    fx_map: dict[str, FXPairDataset] = {}
    for pair in config.fx_pairs:
        ds = _build_fx_dataset(
            pair, available, spot_ohlc, close_df, fwd_fallback, usd_ois_dec, end_date=config.end_date
        )
        fx_map[pair] = ds
        warnings_list.extend(ds.warnings)

    rates_map: dict[str, RatesCurveDataset] = {}
    for curve_id in config.rates_curves:
        rds = _build_rates_dataset(curve_id, available, close_df)
        rates_map[curve_id] = rds
        warnings_list.extend(rds.warnings)
    for w in pit_sink["warnings"]:
        if any(tok in str(w) for tok in ("CURVE_PROXY", "REVISED_PROXY_LAG_SHIFTED")) and w not in warnings_list:
            warnings_list.append(w)

    return MatrixMarketBundle(
        config=config, fx=fx_map, rates=rates_map,
        usd_ois_rate=usd_ois_dec, warnings=warnings_list, available_symbols=available,
        data_snapshot_ids=list(pit_sink["snapshots"]),
        data_grading=int(pit_sink["grading"]),
        pit_warnings=list(pit_sink["warnings"]),
    )
