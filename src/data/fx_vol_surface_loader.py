"""Fail-closed canonical FX Options Volatility Surface loader (UnifiedDAO).

Reads historical FX spot, optional OHLC, implied volatility smile quotes
(ATM, 25D RR, 25D BF, 10D RR, 10D BF) from ``pikachu_v2.daily_prices`` first
and supplements missing historical gaps from ``vol_surfaces`` where available.
Computes live OIS / forward-implied interest rate differentials ``rd`` (quote)
and ``rf`` (base) without fabricating synthetic defaults.

All volatility and rate outputs are returned in **decimal** convention
(e.g., ``0.085`` for ``8.5%`` annualized vol or rate). Missing quotes strictly
remain ``NaN`` (zero ``.fillna(10.0)`` or silent ``0.0`` fallbacks).
"""

from __future__ import annotations

from dataclasses import dataclass, field
import datetime as dt
import logging
import math
from typing import Any, Sequence

import numpy as np
import pandas as pd

from src.data.access.types import AccessPolicy, DataStatus

logger = logging.getLogger(__name__)

TENOR_TO_YEARS: dict[str, float] = {
    "ON": 1.0 / 365.0,
    "1W": 7.0 / 365.0,
    "2W": 14.0 / 365.0,
    "1M": 30.0 / 365.0,
    "2M": 60.0 / 365.0,
    "3M": 91.0 / 365.0,
    "6M": 182.0 / 365.0,
    "9M": 273.0 / 365.0,
    "1Y": 1.0,
    "12M": 1.0,
}

DEFAULT_VOL_TENORS: tuple[str, ...] = ("ON", "1W", "2W", "1M", "2M", "3M", "6M", "1Y")

DEFAULT_FX_VOL_UNIVERSE: tuple[str, ...] = (
    "EURUSD",
    "USDJPY",
    "GBPUSD",
    "AUDUSD",
    "USDCAD",
    "USDCHF",
    "NZDUSD",
    "USDCNH",
    "USDKRW",
    "USDSGD",
    "USDINR",
    "USDIDR",
    "USDMYR",
    "USDPHP",
    "USDTHB",
    "USDTWD",
    "XAUUSD",
)

_QUOTE_TOKENS: dict[str, str] = {
    "atm": "V",
    "rr25": "25R",
    "bf25": "25B",
    "rr10": "10R",
    "bf10": "10B",
}

_CCY_OIS_CANDIDATES: dict[str, tuple[str, ...]] = {
    "USD": ("USOSFR1 Curncy", "USGG3M Index", "USOSFR2 Curncy"),
    "EUR": ("EESWE1 Curncy", "EESWE2 Curncy"),
    "JPY": ("JYSOA2 Curncy",),
    "GBP": ("BPSWS1 Curncy", "BPSWS2 Curncy"),
    "AUD": ("ADSW1 Curncy", "ADSW2 Curncy"),
    "SGD": ("SDSOA2 Curncy",),
}

_NDF_FWD_PREFIX: dict[str, str] = {
    "USDKRW": "KWN",
    "USDTWD": "NTN",
    "USDPHP": "PPN",
    "USDINR": "IRN",
    "USDIDR": "IHN",
    "USDMYR": "MRN",
}

_FWD_TENORS: tuple[str, ...] = ("1M", "3M", "1W")
_PIP_SCALE_1: frozenset[str] = frozenset({"KRW", "IDR", "TWD", "PHP", "CLP", "COP", "VND", "ARS"})
_PIP_SCALE_100: frozenset[str] = frozenset({"JPY", "THB", "INR", "HUF"})
_PIP_SCALE_1000: frozenset[str] = frozenset({"CZK"})
_TRADING_DAYS_PER_YEAR: float = 252.0


@dataclass
class FXVolSurfaceBundle:
    """Aligned historical FX volatility surface bundle (all vols & rates in decimal)."""

    pair: str
    spot: pd.Series
    ohlc: pd.DataFrame | None
    atm: pd.DataFrame
    rr25: pd.DataFrame
    bf25: pd.DataFrame
    rr10: pd.DataFrame
    bf10: pd.DataFrame
    rd: pd.Series
    rf: pd.Series
    data_status: str
    warnings: list[str] = field(default_factory=list)
    freshness_date: dt.date | None = None
    coverage_pct: float = 0.0
    provenance: dict[str, Any] = field(default_factory=dict)
    val_cut: str = "BGN"
    cut_used: str = "BGN"
    timestamp_matched: bool = True
    ohlc_coverage_pct: float = 0.0
    pit_warnings: list[str] = field(default_factory=list)
    snapshot_ids: list[str] = field(default_factory=list)


def normalize_fx_pair(pair: str) -> str:
    """Normalize FX pair notation (e.g. ``'USD/JPY'``, ``'EURUSD Curncy'``) to 6-char uppercase."""
    raw = str(pair or "").strip().upper()
    if raw.endswith(" CURNCY"):
        raw = raw[: -len(" CURNCY")].strip()
    token = raw.split()[0] if raw else ""
    clean = "".join(ch for ch in token if ch.isalpha())
    if clean in ("XAU", "GOLD"):
        return "XAUUSD"
    if clean in ("XAG", "SILVER"):
        return "XAGUSD"
    if len(clean) == 3 and clean != "USD":
        return f"{clean}USD" if clean in ("EUR", "GBP", "AUD", "NZD") else f"USD{clean}"
    return clean


def get_fx_pip_scale(pair: str) -> float:
    """Return Bloomberg ``FWD_SCALE`` divisor ``10 ** FWD_SCALE`` for ``pair``."""
    clean = normalize_fx_pair(pair)
    if clean in ("XAUUSD", "XAGUSD"):
        return 100.0 if clean == "XAUUSD" else 1000.0
    try:
        from src.pricing.fx_forward_pricer import FXForwardPricer

        return float(FXForwardPricer.pip_scale(clean))
    except Exception:
        quote = clean[3:6] if len(clean) >= 6 else clean
        if quote in _PIP_SCALE_1:
            return 1.0
        if quote in _PIP_SCALE_100:
            return 100.0
        if quote in _PIP_SCALE_1000:
            return 1000.0
        return 10000.0


def _coerce_date(value: dt.date | dt.datetime | str | None, default: dt.date) -> dt.date:
    if value is None:
        return default
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    return pd.Timestamp(value).date()


def _normalize_tenors(tenors: Sequence[str]) -> tuple[str, ...]:
    cleaned: list[str] = []
    for t in tenors:
        tu = str(t or "").strip().upper()
        if tu and tu not in cleaned:
            cleaned.append(tu)
    return tuple(cleaned) if cleaned else DEFAULT_VOL_TENORS


def _vol_prefixes(pair: str) -> tuple[str, ...]:
    prefixes = [pair]
    if len(pair) == 6:
        base, quote = pair[:3], pair[3:]
        if base == "USD" and quote != "USD":
            prefixes.append(quote)
        elif quote == "USD" and base != "USD":
            prefixes.append(base)
    return tuple(dict.fromkeys(prefixes))


def _tenor_aliases(tenor: str) -> tuple[str, ...]:
    if tenor == "1Y":
        return ("1Y", "12M")
    if tenor == "12M":
        return ("12M", "1Y")
    return (tenor,)


def _vol_node_candidates(pair: str, tenor: str, quote_key: str) -> list[str]:
    token = _QUOTE_TOKENS[quote_key]
    out: list[str] = []
    for t_alias in _tenor_aliases(tenor):
        for pfx in _vol_prefixes(pair):
            out.append(f"{pfx}{token}{t_alias} Curncy")
            out.append(f"{pfx}{token}{t_alias}")
    return list(dict.fromkeys(out))


def _spot_candidates(pair: str) -> tuple[str, ...]:
    cands = [f"{pair} Curncy", pair]
    if pair == "XAUUSD":
        cands.extend(["XAU Curncy"])
    elif pair == "XAGUSD":
        cands.extend(["XAG Curncy"])
    return tuple(dict.fromkeys(cands))


def _fwd_candidates(pair: str, tenor: str) -> tuple[str, ...]:
    """Return swap-point forward ticker candidates (strictly excluding NDF '+' outrights)."""
    prefixes: list[str] = []
    if pair in _NDF_FWD_PREFIX:
        prefixes.append(_NDF_FWD_PREFIX[pair])
    if len(pair) == 6:
        base, quote = pair[:3], pair[3:]
        short = quote if base == "USD" else (base if quote == "USD" else "")
        if short and pair not in _NDF_FWD_PREFIX:
            prefixes.append(short)
    if pair not in _NDF_FWD_PREFIX:
        prefixes.append(pair)
    return tuple(f"{p}{tenor} Curncy" for p in dict.fromkeys(prefixes))


def _empty_bundle(
    pair: str,
    tenors: tuple[str, ...],
    warnings: list[str],
    provenance: dict[str, Any] | None = None,
    *,
    val_cut: str = "BGN",
    cut_used: str = "UNAVAILABLE",
    timestamp_matched: bool = False,
) -> FXVolSurfaceBundle:
    empty_idx = pd.DatetimeIndex([], name="trade_date")
    empty_grid = lambda: pd.DataFrame(index=empty_idx, columns=list(tenors), dtype=float)
    return FXVolSurfaceBundle(
        pair=pair,
        spot=pd.Series(dtype=float, index=empty_idx, name=pair),
        ohlc=None,
        atm=empty_grid(),
        rr25=empty_grid(),
        bf25=empty_grid(),
        rr10=empty_grid(),
        bf10=empty_grid(),
        rd=pd.Series(dtype=float, index=empty_idx, name="rd"),
        rf=pd.Series(dtype=float, index=empty_idx, name="rf"),
        data_status=DataStatus.UNAVAILABLE.value,
        warnings=list(warnings),
        freshness_date=None,
        coverage_pct=0.0,
        provenance=dict(provenance or {}),
        val_cut=val_cut,
        cut_used=cut_used,
        timestamp_matched=timestamp_matched,
        ohlc_coverage_pct=0.0,
    )


def _resolve_utc_cutoff(end_dt: dt.date, knowledge_cutoff: dt.datetime | None) -> dt.datetime:
    if knowledge_cutoff is not None:
        if knowledge_cutoff.tzinfo is None or knowledge_cutoff.utcoffset() is None:
            return knowledge_cutoff.replace(tzinfo=dt.timezone.utc)
        return knowledge_cutoff.astimezone(dt.timezone.utc)
    return dt.datetime(end_dt.year, end_dt.month, end_dt.day, 23, 59, 59, tzinfo=dt.timezone.utc)


def _capture_dao_pit(res: Any, pit_sink: dict[str, list[str]] | None) -> None:
    if pit_sink is None or res is None:
        return
    snap = getattr(res, "snapshot_id", None)
    if snap and str(snap) not in pit_sink["snapshot_ids"]:
        pit_sink["snapshot_ids"].append(str(snap))
    for w in getattr(res, "warnings", ()) or ():
        code = str(getattr(w, "code", w) or "").strip()
        if code and code not in pit_sink["pit_warnings"]:
            pit_sink["pit_warnings"].append(code)


def _filter_existing_symbols(
    dao_client: Any,
    symbols: tuple[str, ...],
    start_dt: dt.date,
    end_dt: dt.date,
    *,
    knowledge_cutoff: dt.datetime | None = None,
) -> tuple[str, ...]:
    """Filter candidate aliases to tickers with PIT-visible rows inside ``[start_dt, end_dt]``."""
    cov: dict[str, Any] | None = None
    get_comps = getattr(dao_client, "_get_components", None)
    if callable(get_comps):
        try:
            store = getattr(getattr(get_comps(), "query", None), "_canonical_store", None)
            cov_fn = getattr(store, "symbol_coverage", None)
            if callable(cov_fn):
                cov = cov_fn(symbols, start=start_dt, end=end_dt, knowledge_cutoff=knowledge_cutoff)
        except Exception:
            cov = None
    if cov is None:
        avail_fn = getattr(getattr(dao_client, "market", None), "availability", None)
        if not callable(avail_fn):
            return symbols
        try:
            cov = avail_fn(symbols, start=start_dt, end=end_dt)
        except Exception:
            return symbols
    if not isinstance(cov, dict) or not cov:
        return symbols
    present: list[str] = []
    for s in symbols:
        info = cov.get(s) or {}
        if int(info.get("row_count", 0) or 0) <= 0:
            continue
        mx = info.get("max_date")
        mn = info.get("min_date")
        if mx is not None and mx < start_dt:
            continue
        if mn is not None and mn > end_dt:
            continue
        present.append(s)
    return tuple(present)


def _extract_close_frame(raw: Any) -> pd.DataFrame:
    if raw is None or getattr(raw, "empty", True):
        return pd.DataFrame()
    out = raw.copy()
    if isinstance(out.columns, pd.MultiIndex) and "close_price" in out.columns.get_level_values(1):
        out = out.xs("close_price", axis=1, level=1)
    out.index = pd.to_datetime(out.index, errors="coerce")
    return out[~out.index.isna()].sort_index()


def _query_close_wide(
    dao_client: Any,
    symbols: Sequence[str],
    start_dt: dt.date,
    end_dt: dt.date,
    *,
    allow_ingest: bool,
    knowledge_cutoff: dt.datetime | None = None,
    pit_sink: dict[str, list[str]] | None = None,
) -> pd.DataFrame:
    uniq = tuple(dict.fromkeys(s for s in symbols if s))
    if not uniq:
        return pd.DataFrame()
    cutoff_utc = _resolve_utc_cutoff(end_dt, knowledge_cutoff)
    if (not allow_ingest) and hasattr(dao_client.market, "history"):
        existing = _filter_existing_symbols(dao_client, uniq, start_dt, end_dt, knowledge_cutoff=cutoff_utc)
        if not existing:
            return pd.DataFrame()

        def _fetch_res(chunk: tuple[str, ...]) -> tuple[pd.DataFrame, tuple[str, ...]]:
            try:
                res = dao_client.market.history(
                    symbols=chunk, start=start_dt, end=end_dt, fields=("close_price",),
                    policy=AccessPolicy.BACKTEST, knowledge_cutoff=cutoff_utc,
                )
                _capture_dao_pit(res, pit_sink)
                return _extract_close_frame(getattr(res, "data", None)), tuple(getattr(res, "missing", ()) or ())
            except Exception:
                return pd.DataFrame(), ()

        raw_df, missing_syms = _fetch_res(existing)
        if not raw_df.empty:
            return raw_df
        if missing_syms:
            miss_set = set(missing_syms)
            pruned = tuple(s for s in existing if s not in miss_set)
            if pruned and len(pruned) < len(existing):
                raw_df, _ = _fetch_res(pruned)
                if not raw_df.empty:
                    return raw_df
            existing = pruned
        if len(existing) <= 1:
            return raw_df

        def _salvage(chunk: tuple[str, ...]) -> list[pd.DataFrame]:
            sub, _ = _fetch_res(chunk)
            if not sub.empty:
                return [sub]
            if len(chunk) <= 1:
                return []
            mid = len(chunk) // 2
            return _salvage(chunk[:mid]) + _salvage(chunk[mid:])

        parts = _salvage(existing)
        return pd.concat(parts, axis=1) if parts else pd.DataFrame()

    try:
        res = dao_client.market.ensure_history(
            uniq, start=start_dt, end=end_dt, fields=("close_price",),
            allow_ingest=allow_ingest, fresh_as_of=end_dt,
        )
        _capture_dao_pit(res, pit_sink)
        return _extract_close_frame(getattr(res, "data", None))
    except Exception as exc:
        logger.warning("DAO market read failed (%d symbols): %s", len(uniq), exc)
        return pd.DataFrame()


def _load_spot_ohlc_from_db(
    dao_client: Any,
    spot_sym: str,
    start_dt: dt.date,
    end_dt: dt.date,
    *,
    knowledge_cutoff: dt.datetime | None = None,
    pit_sink: dict[str, list[str]] | None = None,
) -> pd.DataFrame | None:
    """Load real positive OHLC rows for ``spot_sym`` strictly via UnifiedDAO (AccessPolicy.BACKTEST)."""
    if not hasattr(dao_client, "market") or not hasattr(dao_client.market, "history"):
        return None
    cutoff_utc = _resolve_utc_cutoff(end_dt, knowledge_cutoff)
    try:
        res = dao_client.market.history(
            symbols=(spot_sym,),
            start=start_dt,
            end=end_dt,
            fields=("open_price", "high_price", "low_price", "close_price"),
            policy=AccessPolicy.BACKTEST,
            knowledge_cutoff=cutoff_utc,
        )
        _capture_dao_pit(res, pit_sink)
        raw = getattr(res, "data", None)
    except Exception:
        return None
    if raw is None or getattr(raw, "empty", True):
        return None
    sym_df = raw[spot_sym].copy() if (isinstance(raw.columns, pd.MultiIndex) and spot_sym in raw.columns.get_level_values(0)) else raw.copy()
    rename_map = {"open_price": "open", "high_price": "high", "low_price": "low", "close_price": "close"}
    sym_df = sym_df.rename(columns=rename_map)
    if not {"high", "low", "close"}.issubset(sym_df.columns):
        return None
    if "open" not in sym_df.columns:
        sym_df["open"] = sym_df["close"]
    df = sym_df[["open", "high", "low", "close"]].copy()
    df.index = pd.to_datetime(df.index, errors="coerce")
    for col in ("open", "high", "low", "close"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df.loc[~df.index.isna()].dropna(subset=["high", "low", "close"])
    df = df[~df.index.duplicated(keep="last")].sort_index()
    valid = (df["high"] > 0.0) & (df["low"] > 0.0) & (df["close"] > 0.0) & (df["high"] >= df["low"])
    df = df.loc[valid]
    df.index.name = "trade_date"
    return df if not df.empty else None


def _load_bfix_spot_and_fwds(
    dao_client: Any,
    pair: str,
    start_dt: dt.date,
    end_dt: dt.date,
    bfix_cut: str | None,
    *,
    allow_ingest: bool,
) -> tuple[pd.Series, dict[str, pd.Series], dict[str, Any], list[str]]:
    """Load timestamp-matched Asia morning BFIX spot and forward points when requested."""
    from src.data.fx_bfix_windows import (
        aggregate_bfix_window_series,
        build_bfix_fwd_tickers,
        build_bfix_spot_ticker,
        get_bfix_hub_window,
        resolve_bfix_cuts,
    )

    warnings: list[str] = []
    meta: dict[str, Any] = {"bfix_hub": None, "bfix_cut_used": None, "bfix_cuts_loaded": (), "bfix_spot_used": False}
    try:
        hub = get_bfix_hub_window(pair)
        cuts = resolve_bfix_cuts(pair, bfix_cut or "ASIA_TN_WINDOW")
    except (KeyError, ValueError) as exc:
        warnings.append(f"{pair}: Asia BFIX unavailable ({exc}); using canonical daily spot.")
        return pd.Series(dtype=float), {}, meta, warnings

    if not cuts:
        return pd.Series(dtype=float), {}, meta, warnings

    meta["bfix_hub"] = hub.hub_name
    spot_tkrs = {c: build_bfix_spot_ticker(pair, c) for c in cuts}
    fwd_tkrs = {
        t: {c: build_bfix_fwd_tickers(pair, t, c, include_outright=False) for c in cuts}
        for t in _FWD_TENORS
    }
    syms = list(spot_tkrs.values()) + [
        sym for tm in fwd_tkrs.values() for cands in tm.values() for sym in cands
    ]
    wide = _query_close_wide(dao_client, syms, start_dt, end_dt, allow_ingest=allow_ingest)
    if wide.empty:
        warnings.append(f"{pair}: no canonical BFIX rows for cuts {list(cuts)}; falling back to daily spot.")
        return pd.Series(dtype=float), {}, meta, warnings

    spot_map = {
        c: pd.to_numeric(wide[tkr], errors="coerce").dropna()
        for c, tkr in spot_tkrs.items()
        if tkr in wide.columns and not pd.to_numeric(wide[tkr], errors="coerce").dropna().empty
    }
    if not spot_map:
        warnings.append(f"{pair}: no BFIX spot series loaded for cuts {list(cuts)}; falling back to daily spot.")
        return pd.Series(dtype=float), {}, meta, warnings

    spot_cuts = tuple(c for c in cuts if c in spot_map)
    pri = hub.primary_cut if hub.primary_cut in spot_cuts else spot_cuts[0]
    bfix_spot, _, active_cut = aggregate_bfix_window_series(spot_map, window_agg="median", primary_cut=pri)
    bfix_spot = bfix_spot[bfix_spot > 0.0]

    bfix_fwds: dict[str, pd.Series] = {}
    for t in _FWD_TENORS:
        f_map: dict[str, pd.Series] = {}
        for c in spot_cuts:
            for sym in fwd_tkrs[t].get(c, ()):
                if sym in wide.columns:
                    s = pd.to_numeric(wide[sym], errors="coerce").dropna()
                    if not s.empty:
                        f_map[c] = s
                        break
        if len(f_map) == len(spot_cuts):
            fs, _, _ = aggregate_bfix_window_series(f_map, window_agg="median", primary_cut=pri)
            bfix_fwds[t] = fs

    meta["bfix_cut_used"] = active_cut
    meta["bfix_cuts_loaded"] = spot_cuts
    meta["bfix_spot_used"] = not bfix_spot.empty
    warnings.append(
        f"{pair}: spot uses Asia BFIX ({active_cut}); implied vol quotes remain canonical daily snapshots."
    )
    return bfix_spot, bfix_fwds, meta, warnings


def _merge_best_aliases(
    wide: pd.DataFrame,
    candidates: Sequence[str],
    index: pd.DatetimeIndex,
    *,
    positive_only: bool = False,
) -> tuple[pd.Series, list[str]]:
    """Select deepest/freshest alias and fill NaN gaps from verified sibling aliases."""
    ranked: list[tuple[tuple[int, Any, int], str, pd.Series]] = []
    for pref_idx, sym in enumerate(candidates):
        if sym not in wide.columns:
            continue
        ser = pd.to_numeric(wide[sym], errors="coerce").replace([np.inf, -np.inf], np.nan)
        if positive_only:
            ser = ser.where(ser > 0.0)
        non_null = ser.dropna()
        if non_null.empty:
            continue
        ranked.append(((int(non_null.shape[0]), non_null.index.max(), -pref_idx), sym, ser))
    if not ranked:
        return pd.Series(np.nan, index=index, dtype=float), []
    ranked.sort(key=lambda item: item[0], reverse=True)
    merged = ranked[0][2].reindex(index)
    used = [ranked[0][1]]
    for _, sym, ser in ranked[1:]:
        before_na = int(merged.isna().sum())
        if before_na == 0:
            break
        candidate_aligned = ser.reindex(index)
        filled = merged.combine_first(candidate_aligned)
        if int(filled.isna().sum()) < before_na:
            merged = filled
            used.append(sym)
    return merged.astype(float), used


def _supplement_from_vol_surfaces(
    dao_client: Any,
    pair: str,
    tenors: tuple[str, ...],
    start_dt: dt.date,
    end_dt: dt.date,
    index: pd.DatetimeIndex,
    grids: dict[str, pd.DataFrame],
    *,
    knowledge_cutoff: dt.datetime | None = None,
    pit_sink: dict[str, list[str]] | None = None,
) -> list[str]:
    """Fill missing decimal vol gaps strictly via UnifiedDAO ``fx.vol_surfaces.history``."""
    if not hasattr(dao_client, "datasets") or not hasattr(dao_client.datasets, "load"):
        return []
    cutoff_utc = _resolve_utc_cutoff(end_dt, knowledge_cutoff)
    try:
        res = dao_client.datasets.load(
            "fx.vol_surfaces.history",
            filters={"tenor": None, "start_date": start_dt.isoformat()},
            policy=AccessPolicy.BACKTEST,
            knowledge_cutoff=cutoff_utc,
        )
        _capture_dao_pit(res, pit_sink)
        raw = getattr(res, "data", None)
    except Exception:
        return []
    if raw is None or getattr(raw, "empty", True):
        return []
    req_cols = {"pair", "surface_date", "tenor", "atm_vol"}
    if not req_cols.issubset(raw.columns):
        return []
    df = raw.copy()
    df = df[df["pair"].astype(str).map(normalize_fx_pair) == pair]
    df["surface_date"] = pd.to_datetime(df["surface_date"], errors="coerce")
    df = df[(df["surface_date"] >= pd.Timestamp(start_dt)) & (df["surface_date"] <= pd.Timestamp(end_dt))]
    if df.empty:
        return []
    df["tenor"] = df["tenor"].astype(str).str.strip().str.upper()
    for col in ("atm_vol", "rr_25_vol", "bf_25_vol"):
        df[col] = pd.to_numeric(df[col], errors="coerce") if col in df.columns else np.nan

    supplemented: list[str] = []
    for tenor in tenors:
        aliases = set(_tenor_aliases(tenor))
        sub = df[df["tenor"].isin(aliases)].dropna(subset=["surface_date"]).drop_duplicates("surface_date", keep="last")
        if sub.empty:
            continue
        sub = sub.set_index("surface_date").sort_index()
        atm_s = (sub["atm_vol"].where(sub["atm_vol"] > 0.0) / 100.0).reindex(index)
        before = int(grids["atm"][tenor].isna().sum())
        merged_atm = grids["atm"][tenor].combine_first(atm_s)
        if int(merged_atm.isna().sum()) < before:
            grids["atm"][tenor] = merged_atm
            supplemented.append(tenor)

        for db_col, g_key in (("rr_25_vol", "rr25"), ("bf_25_vol", "bf25")):
            raw_s = sub[db_col].dropna()
            if raw_s.empty or bool((raw_s.abs() < 1e-12).all()):
                continue
            dec_s = (sub[db_col] / 100.0).reindex(index)
            grids[g_key][tenor] = grids[g_key][tenor].combine_first(dec_s)
    return supplemented


def _load_fx_forwards_table(
    dao_client: Any,
    pair: str,
    start_dt: dt.date,
    end_dt: dt.date,
    pip_scale: float,
    *,
    knowledge_cutoff: dt.datetime | None = None,
    pit_sink: dict[str, list[str]] | None = None,
) -> dict[str, pd.Series]:
    """Read forward points (in pips) strictly via UnifiedDAO ``fx_forwards.history``."""
    if not hasattr(dao_client, "datasets") or not hasattr(dao_client.datasets, "load"):
        return {}
    cutoff_utc = _resolve_utc_cutoff(end_dt, knowledge_cutoff)
    try:
        res = dao_client.datasets.load(
            "fx_forwards.history",
            filters={"pair": pair, "start_date": start_dt.isoformat()},
            policy=AccessPolicy.BACKTEST,
            knowledge_cutoff=cutoff_utc,
        )
        _capture_dao_pit(res, pit_sink)
        raw = getattr(res, "data", None)
    except Exception:
        return {}
    if raw is None or getattr(raw, "empty", True) or not {"quote_date", "tenor", "fwd_points"}.issubset(raw.columns):
        return {}
    df = raw.copy()
    df["quote_date"] = pd.to_datetime(df["quote_date"], errors="coerce")
    df["fwd_points"] = pd.to_numeric(df["fwd_points"], errors="coerce")
    df["tenor_u"] = df["tenor"].astype(str).str.strip().str.upper()
    df = df.dropna(subset=["quote_date", "fwd_points"])
    df = df[(df["quote_date"] >= pd.Timestamp(start_dt)) & (df["quote_date"] <= pd.Timestamp(end_dt))]
    df = df[df["tenor_u"].isin({"1W", "1M", "3M"})]
    out: dict[str, pd.Series] = {}
    for tenor, grp in df.groupby("tenor_u"):
        ser = grp.drop_duplicates("quote_date", keep="last").set_index("quote_date")["fwd_points"].sort_index()
        out[str(tenor)] = ser * pip_scale
    return out


def _causal_ois_decimal(wide: pd.DataFrame, ccy: str, index: pd.DatetimeIndex) -> tuple[pd.Series, list[str]]:
    """Load strictly causal (ffill-only, no bfill) OIS rate series in decimal for ``ccy``."""
    cands = _CCY_OIS_CANDIDATES.get(ccy, ())
    combined = pd.Series(np.nan, index=index, dtype=float)
    used: list[str] = []
    for sym in cands:
        if sym not in wide.columns:
            continue
        ser = pd.to_numeric(wide[sym], errors="coerce").replace([np.inf, -np.inf], np.nan).dropna()
        if ser.empty:
            continue
        union_idx = index.union(ser.index).sort_values()
        causal = (ser.reindex(union_idx).ffill() / 100.0).reindex(index)
        before = int(combined.isna().sum())
        combined = combined.combine_first(causal)
        if int(combined.isna().sum()) < before:
            used.append(sym)
    return combined, used


def _compute_rd_rf(
    pair: str,
    spot: pd.Series,
    wide: pd.DataFrame,
    fwd_points: dict[str, pd.Series],
    pip_scale: float,
) -> tuple[pd.Series, pd.Series, str, list[str]]:
    """Derive aligned decimal ``(rd, rf)`` satisfying ``F = S * exp((rd - rf) * T)``."""
    idx = spot.index
    base = pair[:3] if len(pair) == 6 else pair
    quote = pair[3:6] if len(pair) == 6 else "USD"
    warnings: list[str] = []

    r_quote, q_syms = _causal_ois_decimal(wide, quote, idx)
    r_base, b_syms = _causal_ois_decimal(wide, base, idx)

    chosen_t = next((t for t in _FWD_TENORS if t in fwd_points and not fwd_points[t].dropna().empty), None)
    carry_diff = pd.Series(np.nan, index=idx, dtype=float)
    if chosen_t is not None:
        t_yr = TENOR_TO_YEARS[chosen_t]
        raw_pts = fwd_points[chosen_t].dropna()
        union_idx = idx.union(raw_pts.index).sort_values()
        pts = raw_pts.reindex(union_idx).ffill().reindex(idx)
        fwd = spot + pts / pip_scale
        valid = (spot > 0.0) & (fwd > 0.0) & np.isfinite(fwd)
        carry_vals = np.where(valid, np.log(fwd / spot) / t_yr, np.nan)
        carry_diff = pd.Series(carry_vals, index=idx, dtype=float)

    if chosen_t is not None and not r_quote.dropna().empty and quote == "USD":
        rd = r_quote
        rf = rd - carry_diff
        src = f"ois({','.join(q_syms)})+fwd_{chosen_t}"
    elif chosen_t is not None and not r_base.dropna().empty and base == "USD":
        rf = r_base
        rd = rf + carry_diff
        src = f"ois({','.join(b_syms)})+fwd_{chosen_t}"
    elif not r_quote.dropna().empty and not r_base.dropna().empty:
        rd, rf = r_quote, r_base
        src = f"ois_pair({','.join(q_syms)}/{','.join(b_syms)})"
    elif chosen_t is not None and not r_quote.dropna().empty:
        rd = r_quote
        rf = rd - carry_diff
        src = f"ois({','.join(q_syms)})+fwd_{chosen_t}"
    elif chosen_t is not None and not r_base.dropna().empty:
        rf = r_base
        rd = rf + carry_diff
        src = f"ois({','.join(b_syms)})+fwd_{chosen_t}"
    elif not r_quote.dropna().empty or not r_base.dropna().empty:
        rd = r_quote
        rf = r_base
        src = "partial_ois_missing_fwd"
        warnings.append(
            f"{pair}: missing forward points and counterpart OIS; incomplete rd/rf left as NaN (no silent 0.0)."
        )
    else:
        rd = pd.Series(np.nan, index=idx, dtype=float)
        rf = pd.Series(np.nan, index=idx, dtype=float)
        src = "unavailable"
        warnings.append(f"{pair}: OIS and FX forward curves unavailable; rd/rf left as NaN (no silent 0.0).")

    if src not in ("unavailable", "partial_ois_missing_fwd"):
        miss_pct = float(((rd.isna()) | (rf.isna())).mean() * 100.0)
        if miss_pct > 0.0:
            warnings.append(
                f"{pair}: rd/rf missing on {miss_pct:.1f}% of dates (pre-history before OIS/fwd coverage; left NaN)."
            )
    rd.name = "rd"
    rf.name = "rf"
    return rd, rf, src, warnings


def _classify_smile_tier(grids: dict[str, pd.DataFrame]) -> str:
    has = {k: bool(v.notna().any().any()) for k, v in grids.items()}
    if all(has.get(k) for k in ("atm", "rr25", "bf25", "rr10", "bf10")):
        return "Full 5-Pt Smile"
    if all(has.get(k) for k in ("atm", "rr25", "bf25")):
        return "3-Pt Smile"
    if has.get("atm") and has.get("rr25"):
        return "ATM+25R"
    if has.get("atm"):
        return "ATM Only"
    return "No Vol"


def _compute_ohlc_coverage_pct(ohlc_df: pd.DataFrame | None, n_dates: int) -> float:
    """Return percentage [0, 100] of aligned dates with genuine positive intraday range (high > low)."""
    if ohlc_df is None or ohlc_df.empty or n_dates <= 0:
        return 0.0
    if not {"high", "low"}.issubset(ohlc_df.columns):
        return 0.0
    h = pd.to_numeric(ohlc_df["high"], errors="coerce")
    l = pd.to_numeric(ohlc_df["low"], errors="coerce")
    valid_hl = (h > 0.0) & (l > 0.0) & (h > l)
    return round(100.0 * float(valid_hl.sum()) / float(n_dates), 2)


def _try_load_session_cut(
    dao_client: Any,
    clean_pair: str,
    target_cut: str,
    tenor_tuple: tuple[str, ...],
    start_dt: dt.date,
    end_dt: dt.date,
    query_start: dt.date,
    rate_syms: Sequence[str],
    fwd_cands: Sequence[str],
    *,
    allow_ingest: bool,
    knowledge_cutoff: dt.datetime | None = None,
    pit_sink: dict[str, list[str]] | None = None,
) -> dict[str, Any]:
    """Attempt strictly timestamp-matched spot + vol loading for ``target_cut`` (TKY_1500 / NYC_1000)."""
    from src.data.fx_vol_cuts import build_spot_cut_candidates, build_vol_cut_candidates

    cut_spot_cands = build_spot_cut_candidates(clean_pair, target_cut)
    cut_vol_cands = [
        sym
        for t in tenor_tuple
        for qk in _QUOTE_TOKENS
        for sym in build_vol_cut_candidates(clean_pair, t, qk, target_cut)
    ]
    cut_syms = list(dict.fromkeys([*cut_spot_cands, *cut_vol_cands, *fwd_cands, *rate_syms]))
    wide_cut = _query_close_wide(
        dao_client, cut_syms, query_start, end_dt,
        allow_ingest=allow_ingest, knowledge_cutoff=knowledge_cutoff, pit_sink=pit_sink,
    )

    ts_start, ts_end = pd.Timestamp(start_dt), pd.Timestamp(end_dt)
    cut_spot = pd.Series(dtype=float)
    spot_used: list[str] = []
    if not wide_cut.empty:
        win_cut = wide_cut.loc[(wide_cut.index >= ts_start) & (wide_cut.index <= ts_end)]
        s_merged, spot_used = _merge_best_aliases(win_cut, cut_spot_cands, win_cut.index, positive_only=True)
        cut_spot = s_merged.dropna().sort_index()

    has_spot = not cut_spot.empty
    grids: dict[str, pd.DataFrame] = {}
    resolved_cut: dict[str, Any] = {}
    has_atm = False
    if has_spot:
        idx = cut_spot.index
        resolved_cut["spot"] = spot_used
        grids = {
            qk: pd.DataFrame(np.nan, index=idx, columns=list(tenor_tuple), dtype=float)
            for qk in _QUOTE_TOKENS
        }
        for tenor in tenor_tuple:
            for qk in _QUOTE_TOKENS:
                cands = build_vol_cut_candidates(clean_pair, tenor, qk, target_cut)
                ser_pct, used_syms = _merge_best_aliases(wide_cut, cands, idx, positive_only=(qk == "atm"))
                if used_syms:
                    grids[qk][tenor] = ser_pct / 100.0
                    resolved_cut[f"{qk}:{tenor}"] = used_syms
        has_atm = bool(grids["atm"].notna().any().any())

    return {
        "matched": has_spot and has_atm,
        "has_spot": has_spot,
        "has_atm": has_atm,
        "spot": cut_spot,
        "primary_spot_sym": spot_used[0] if spot_used else None,
        "grids": grids,
        "wide": wide_cut,
        "resolved": resolved_cut,
    }


def load_fx_vol_surface_history(
    pair: str,
    start_date: dt.date | str | None = None,
    end_date: dt.date | str | None = None,
    tenors: tuple[str, ...] = DEFAULT_VOL_TENORS,
    use_asia_bfix: bool = False,
    bfix_cut: str | None = None,
    allow_ingest: bool = False,
    val_cut: str = "BGN",
    strict_cut: bool = False,
    knowledge_cutoff: dt.datetime | None = None,
) -> FXVolSurfaceBundle:
    """Load an aligned, fail-closed FX vol surface history bundle via ``UnifiedDAO``.

    Parameters
    ----------
    pair : str
        FX pair or precious metal cross (e.g. ``"USDJPY"``, ``"EURUSD"``, ``"XAUUSD"``).
    start_date, end_date : date | str | None
        Inclusive query window (defaults to trailing 2 years ending today).
    tenors : tuple[str, ...]
        Requested vol surface pillars (default ``("ON","1W","2W","1M","2M","3M","6M","1Y")``).
    use_asia_bfix : bool
        When True (or when ``bfix_cut`` is set), loads Asia morning BFIX spot & forwards
        from ``src.data.fx_bfix_windows`` where available.
    bfix_cut : str | None
        Optional explicit BFIX cut override (e.g. ``"T090"``, ``"T110"``, ``"ASIA_TN_WINDOW"``).
    allow_ingest : bool
        Passed to ``UnifiedDAO.market.ensure_history`` (default ``False`` for fast DB reads).
    val_cut : str
        Session valuation cut: ``"BGN"`` (default daily close), ``"TKY_1500"`` (Tokyo 15:00),
        ``"NYC_1000"`` (NY 10:00), or ``"AUTO"`` (resolves via ``resolve_default_cut_for_pair``).
    strict_cut : bool
        When True and ``val_cut != "BGN"``, fails closed (``DataStatus.UNAVAILABLE``,
        ``timestamp_matched=False``) if cut-matched spot or ATM vol is absent instead of
        falling back to ``BGN`` with ``DEGRADED`` status.
    """
    from src.data import dao
    from src.data.fx_vol_cuts import normalize_vol_cut

    clean_pair = normalize_fx_pair(pair)
    tenor_tuple = _normalize_tenors(tenors)
    requested_cut_raw = str(val_cut if val_cut is not None else "BGN").strip().upper() or "BGN"
    target_cut = normalize_vol_cut(requested_cut_raw, clean_pair)

    today = dt.date.today()
    end_dt = _coerce_date(end_date, today)
    start_dt = _coerce_date(start_date, end_dt - dt.timedelta(days=730))
    if start_dt > end_dt:
        return _empty_bundle(
            clean_pair,
            tenor_tuple,
            [f"{clean_pair}: invalid date range start_date={start_dt} > end_date={end_dt}."],
            val_cut=requested_cut_raw,
            cut_used="UNAVAILABLE",
            timestamp_matched=False,
        )

    pip_scale = get_fx_pip_scale(clean_pair)
    warnings_list: list[str] = []
    pit_sink: dict[str, list[str]] = {"pit_warnings": [], "snapshot_ids": []}
    eff_cutoff = _resolve_utc_cutoff(end_dt, knowledge_cutoff)
    resolved: dict[str, Any] = {}

    base_ccy = clean_pair[:3] if len(clean_pair) == 6 else clean_pair
    quote_ccy = clean_pair[3:6] if len(clean_pair) == 6 else "USD"
    rate_syms = list(_CCY_OIS_CANDIDATES.get(base_ccy, ())) + list(_CCY_OIS_CANDIDATES.get(quote_ccy, ()))
    fwd_cands = [sym for t in _FWD_TENORS for sym in _fwd_candidates(clean_pair, t)]
    query_start = start_dt - dt.timedelta(days=30)

    # ── Session Cut Resolution (TKY_1500 / NYC_1000 / AUTO) ──────────────
    cut_used = "BGN"
    timestamp_matched = True
    cut_fallback_degraded = False
    bfix_meta: dict[str, Any] = {
        "bfix_hub": None,
        "bfix_cut_used": None,
        "bfix_cuts_loaded": (),
        "bfix_spot_used": False,
    }
    bfix_fwds: dict[str, pd.Series] = {}
    vs_supp: list[str] = []
    spot = pd.Series(dtype=float)
    primary_spot_sym: str | None = None
    wide = pd.DataFrame()
    grids: dict[str, pd.DataFrame] = {}

    if target_cut != "BGN":
        cut_attempt = _try_load_session_cut(
            dao,
            clean_pair,
            target_cut,
            tenor_tuple,
            start_dt,
            end_dt,
            query_start,
            rate_syms,
            fwd_cands,
            allow_ingest=allow_ingest,
            knowledge_cutoff=eff_cutoff,
            pit_sink=pit_sink,
        )
        if cut_attempt["matched"]:
            spot = cut_attempt["spot"]
            primary_spot_sym = cut_attempt["primary_spot_sym"]
            grids = cut_attempt["grids"]
            wide = cut_attempt["wide"]
            resolved.update(cut_attempt["resolved"])
            cut_used = target_cut
            timestamp_matched = True
        elif strict_cut:
            msg = (
                f"{clean_pair}: strict_cut=True requested session cut {target_cut} (val_cut={requested_cut_raw}), "
                f"but cut-matched spot={cut_attempt['has_spot']} / atm={cut_attempt['has_atm']} unavailable "
                "in canonical DB; failing closed (DataStatus.UNAVAILABLE)."
            )
            return _empty_bundle(
                clean_pair,
                tenor_tuple,
                [msg],
                provenance={
                    "pip_scale": pip_scale,
                    "val_cut": requested_cut_raw,
                    "target_cut": target_cut,
                    "cut_used": "UNAVAILABLE",
                    "timestamp_matched": False,
                    "ohlc_coverage_pct": 0.0,
                    **bfix_meta,
                },
                val_cut=requested_cut_raw,
                cut_used="UNAVAILABLE",
                timestamp_matched=False,
            )
        else:
            cut_fallback_degraded = True
            timestamp_matched = False
            cut_used = "BGN"
            warnings_list.append(
                f"{clean_pair}: requested session cut {target_cut} (val_cut={requested_cut_raw}) unavailable "
                f"(cut_spot={cut_attempt['has_spot']}, cut_atm={cut_attempt['has_atm']}); "
                "fell back to BGN with timestamp_matched=False (DEGRADED)."
            )

    # ── Canonical BGN Path (or Non-Strict Fallback) ──────────────────────
    if spot.empty:
        spot_cands = _spot_candidates(clean_pair)
        vol_cands = [
            sym
            for t in tenor_tuple
            for qk in _QUOTE_TOKENS
            for sym in _vol_node_candidates(clean_pair, t, qk)
        ]
        all_syms = list(dict.fromkeys([*spot_cands, *fwd_cands, *vol_cands, *rate_syms]))
        wide = _query_close_wide(
            dao, all_syms, query_start, end_dt,
            allow_ingest=allow_ingest, knowledge_cutoff=eff_cutoff, pit_sink=pit_sink,
        )

        bfix_spot = pd.Series(dtype=float)
        bfix_requested = bool(use_asia_bfix) or (
            bfix_cut is not None and str(bfix_cut).strip().upper() not in ("", "BGN", "DAILY_CLOSE", "GENERIC")
        )
        if bfix_requested:
            bfix_spot, bfix_fwds, bfix_meta, b_warns = _load_bfix_spot_and_fwds(
                dao, clean_pair, start_dt, end_dt, bfix_cut, allow_ingest=allow_ingest
            )
            warnings_list.extend(b_warns)
            timestamp_matched = False

        ts_start, ts_end = pd.Timestamp(start_dt), pd.Timestamp(end_dt)
        daily_spot = pd.Series(dtype=float)
        if not wide.empty:
            win_wide = wide.loc[(wide.index >= ts_start) & (wide.index <= ts_end)]
            s_merged, s_used = _merge_best_aliases(win_wide, spot_cands, win_wide.index, positive_only=True)
            daily_spot = s_merged.dropna()
            if s_used:
                primary_spot_sym = s_used[0]
                resolved["spot"] = s_used

        if not bfix_spot.empty:
            bfix_win = bfix_spot.loc[(bfix_spot.index >= ts_start) & (bfix_spot.index <= ts_end)]
            if not daily_spot.empty:
                spot = bfix_win.combine_first(daily_spot).dropna().sort_index()
                if bfix_win.index.min() > daily_spot.index.min():
                    warnings_list.append(
                        f"{clean_pair}: BFIX spot starts {bfix_win.index.min().date()}; earlier rows backfilled from daily spot."
                    )
            else:
                spot = bfix_win.dropna().sort_index()
        else:
            spot = daily_spot.sort_index()

        if spot.empty:
            return _empty_bundle(
                clean_pair,
                tenor_tuple,
                warnings_list + [f"{clean_pair}: no valid positive spot history in [{start_dt}, {end_dt}]."],
                provenance={
                    "pip_scale": pip_scale,
                    "val_cut": requested_cut_raw,
                    "target_cut": target_cut,
                    "cut_used": "UNAVAILABLE",
                    "timestamp_matched": False,
                    "ohlc_coverage_pct": 0.0,
                    **bfix_meta,
                },
                val_cut=requested_cut_raw,
                cut_used="UNAVAILABLE",
                timestamp_matched=False,
            )

        idx = spot.index
        grids = {
            qk: pd.DataFrame(np.nan, index=idx, columns=list(tenor_tuple), dtype=float)
            for qk in _QUOTE_TOKENS
        }
        if not wide.empty:
            for tenor in tenor_tuple:
                for qk in _QUOTE_TOKENS:
                    cands = _vol_node_candidates(clean_pair, tenor, qk)
                    ser_pct, used_syms = _merge_best_aliases(wide, cands, idx, positive_only=(qk == "atm"))
                    if used_syms:
                        grids[qk][tenor] = ser_pct / 100.0
                        resolved[f"{qk}:{tenor}"] = used_syms

        vs_supp = _supplement_from_vol_surfaces(
            dao, clean_pair, tenor_tuple, start_dt, end_dt, idx, grids,
            knowledge_cutoff=eff_cutoff, pit_sink=pit_sink,
        )
        if vs_supp:
            warnings_list.append(f"{clean_pair}: supplemented ATM gaps from vol_surfaces for tenors {vs_supp}.")

    spot.name = clean_pair
    idx = spot.index
    ohlc_df = (
        _load_spot_ohlc_from_db(dao, primary_spot_sym, start_dt, end_dt, knowledge_cutoff=eff_cutoff, pit_sink=pit_sink)
        if primary_spot_sym
        else None
    )
    if ohlc_df is not None:
        ohlc_df = ohlc_df.reindex(idx)
        if ohlc_df[["high", "low"]].dropna().empty:
            ohlc_df = None
    ohlc_coverage_pct = _compute_ohlc_coverage_pct(ohlc_df, len(idx))

    fwd_points: dict[str, pd.Series] = dict(bfix_fwds)
    for t in _FWD_TENORS:
        if t in fwd_points and not fwd_points[t].dropna().empty:
            resolved[f"fwd:{t}"] = f"BFIX:{bfix_meta.get('bfix_cut_used')}"
            continue
        if not wide.empty:
            f_ser, f_used = _merge_best_aliases(wide, _fwd_candidates(clean_pair, t), wide.index)
            if f_used:
                fwd_points[t] = f_ser.dropna()
                resolved[f"fwd:{t}"] = f_used
    if not fwd_points:
        tbl_fwds = _load_fx_forwards_table(
            dao, clean_pair, query_start, end_dt, pip_scale,
            knowledge_cutoff=eff_cutoff, pit_sink=pit_sink,
        )
        if tbl_fwds:
            fwd_points.update(tbl_fwds)
            resolved["fwd:table"] = "fx_forwards"

    rd, rf, rates_source, rate_warns = _compute_rd_rf(clean_pair, spot, wide, fwd_points, pip_scale)
    warnings_list.extend(rate_warns)

    atm_df = grids["atm"]
    total_cells = max(1, atm_df.shape[0] * atm_df.shape[1])
    valid_atm_cells = int(atm_df.notna().sum().sum())
    coverage_pct = round(100.0 * valid_atm_cells / total_cells, 2)
    atm_tenors_present = [t for t in tenor_tuple if atm_df[t].notna().any()]
    missing_tenors = [t for t in tenor_tuple if t not in atm_tenors_present]
    if missing_tenors:
        warnings_list.append(f"{clean_pair}: missing ATM vol tenor(s) {missing_tenors} (kept as NaN).")

    fresh_dates: list[pd.Timestamp] = []
    for t in atm_tenors_present:
        last_valid = atm_df[t].last_valid_index()
        if last_valid is not None:
            fresh_dates.append(pd.Timestamp(last_valid))
    freshness_date = max(fresh_dates).date() if fresh_dates else None

    spot_end_dt = pd.Timestamp(idx.max()).date()
    stale_atm_days = (spot_end_dt - freshness_date).days if freshness_date is not None else None
    if valid_atm_cells == 0:
        status = DataStatus.UNAVAILABLE.value
        warnings_list.append(f"{clean_pair}: zero ATM implied vol observations in [{start_dt}, {end_dt}].")
    elif cut_fallback_degraded:
        status = DataStatus.DEGRADED.value
    elif coverage_pct < 10.0:
        status = DataStatus.DEGRADED.value
        warnings_list.append(
            f"{clean_pair}: sparse ATM vol coverage ({coverage_pct:.2f}% < 10.0%); status tagged DEGRADED."
        )
    elif stale_atm_days is not None and stale_atm_days > 14:
        status = DataStatus.DEGRADED.value
        warnings_list.append(
            f"{clean_pair}: latest ATM vol observation {freshness_date} is stale "
            f"({stale_atm_days}d behind spot date {spot_end_dt}); status tagged DEGRADED."
        )
    elif (
        rates_source in ("unavailable", "partial_ois_missing_fwd")
        or len(idx) < 20
        or ("1M" in tenor_tuple and "1M" not in atm_tenors_present)
    ):
        status = DataStatus.DEGRADED.value
    else:
        status = DataStatus.VALID.value

    provenance = {
        "pip_scale": pip_scale,
        "rates_source": rates_source,
        "smile_tier": _classify_smile_tier(grids),
        "atm_tenors_present": atm_tenors_present,
        "atm_tenors_missing": missing_tenors,
        "vol_surfaces_supplemented_tenors": vs_supp,
        "n_dates": int(len(idx)),
        "date_span": (str(idx.min().date()), str(idx.max().date())),
        "val_cut": requested_cut_raw,
        "target_cut": target_cut,
        "cut_used": cut_used,
        "timestamp_matched": timestamp_matched,
        "ohlc_coverage_pct": ohlc_coverage_pct,
        "resolved_tickers": resolved,
        **bfix_meta,
    }
    return FXVolSurfaceBundle(
        pair=clean_pair,
        spot=spot,
        ohlc=ohlc_df,
        atm=atm_df,
        rr25=grids["rr25"],
        bf25=grids["bf25"],
        rr10=grids["rr10"],
        bf10=grids["bf10"],
        rd=rd,
        rf=rf,
        data_status=status,
        warnings=warnings_list,
        freshness_date=freshness_date,
        coverage_pct=coverage_pct,
        provenance=provenance,
        val_cut=requested_cut_raw,
        cut_used=cut_used,
        timestamp_matched=timestamp_matched,
        ohlc_coverage_pct=ohlc_coverage_pct,
        pit_warnings=list(pit_sink["pit_warnings"]),
        snapshot_ids=list(pit_sink["snapshot_ids"]),
    )


def compute_realized_vol_21d(
    spot: pd.Series,
    ohlc: pd.DataFrame | None = None,
    window: int = 21,
    estimator: str = "close_to_close",
    causal_shift: int = 0,
) -> pd.Series:
    """Compute strictly causal annualized realized volatility (in **decimal**).

    Parameters
    ----------
    spot : pd.Series
        Historical spot close price series.
    ohlc : pd.DataFrame | None
        Optional DataFrame with ``open``, ``high``, ``low``, ``close`` columns
        (required for ``"garman_klass"`` and ``"parkinson"``; missing rows stay ``NaN``).
    window : int
        Rolling window in trading days (default ``21``; must be ``>= 2``).
    estimator : str
        One of ``"close_to_close"``, ``"garman_klass"``, ``"parkinson"``.
    causal_shift : int
        Non-negative shift applied after rolling calculation (use ``1`` to lag entry
        signals by one bar and guarantee zero same-bar look-ahead).
    """
    win = int(window)
    if win < 2:
        raise ValueError(f"window must be >= 2, got {window!r}")
    shift_n = int(causal_shift)
    if shift_n < 0:
        raise ValueError(f"causal_shift must be >= 0 to prevent look-ahead bias, got {causal_shift!r}")

    est = str(estimator or "close_to_close").strip().lower()
    if est not in ("close_to_close", "garman_klass", "parkinson"):
        raise ValueError(
            f"Unsupported estimator={estimator!r}. Expected 'close_to_close', 'garman_klass', or 'parkinson'."
        )

    s = pd.to_numeric(spot, errors="coerce").astype(float)
    if s.empty:
        return pd.Series(dtype=float, index=s.index, name=f"rv_{win}d")

    ann = math.sqrt(_TRADING_DAYS_PER_YEAR)
    if est == "close_to_close":
        pos = s.where(s > 0.0)
        log_ret = np.log(pos / pos.shift(1))
        rv = log_ret.rolling(win, min_periods=win).std(ddof=1) * ann
    elif ohlc is None or ohlc.empty:
        rv = pd.Series(np.nan, index=s.index, dtype=float)
    else:
        cols_lower = {str(c).strip().lower(): c for c in ohlc.columns}
        if est == "parkinson":
            if not {"high", "low"}.issubset(cols_lower):
                rv = pd.Series(np.nan, index=s.index, dtype=float)
            else:
                h = pd.to_numeric(ohlc[cols_lower["high"]], errors="coerce").reindex(s.index)
                l = pd.to_numeric(ohlc[cols_lower["low"]], errors="coerce").reindex(s.index)
                valid = (h > 0.0) & (l > 0.0) & (h >= l)
                hl = np.log(h.where(valid) / l.where(valid))
                var = (hl ** 2).rolling(win, min_periods=win).mean() / (4.0 * math.log(2.0))
                rv = np.sqrt(var.clip(lower=0.0)) * ann
        else:
            if not {"open", "high", "low", "close"}.issubset(cols_lower):
                rv = pd.Series(np.nan, index=s.index, dtype=float)
            else:
                o = pd.to_numeric(ohlc[cols_lower["open"]], errors="coerce").reindex(s.index)
                h = pd.to_numeric(ohlc[cols_lower["high"]], errors="coerce").reindex(s.index)
                l = pd.to_numeric(ohlc[cols_lower["low"]], errors="coerce").reindex(s.index)
                c = pd.to_numeric(ohlc[cols_lower["close"]], errors="coerce").reindex(s.index)
                valid = (o > 0.0) & (h > 0.0) & (l > 0.0) & (c > 0.0) & (h >= l)
                hl = np.log(h.where(valid) / l.where(valid))
                co = np.log(c.where(valid) / o.where(valid))
                var_t = 0.5 * (hl ** 2) - (2.0 * math.log(2.0) - 1.0) * (co ** 2)
                rv = np.sqrt(var_t.rolling(win, min_periods=win).mean().clip(lower=0.0)) * ann

    if shift_n > 0:
        rv = rv.shift(shift_n)
    rv.name = f"rv_{win}d"
    return rv.astype(float)


__all__ = [
    "DEFAULT_FX_VOL_UNIVERSE",
    "DEFAULT_VOL_TENORS",
    "FXVolSurfaceBundle",
    "TENOR_TO_YEARS",
    "compute_realized_vol_21d",
    "get_fx_pip_scale",
    "load_fx_vol_surface_history",
    "normalize_fx_pair",
]
