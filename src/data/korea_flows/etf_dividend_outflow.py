# -*- coding: utf-8 -*-
"""Offshore Korea ETF Dividend & Capital-Gain Distribution Outflow Tracker.

Tracks live and historical cash distributions (regular income dividends + short/long-term
RIC capital-gain distributions) from offshore Korea-dedicated ETFs (``EWY``, ``FLKR``,
``KORU``, ``IKOR``) and major MSCI EM / Asia ETFs with material South Korea weights
(``IEMG``, ``EEM``, ``EMXC``, ``AAXJ``, ``EEMA``).

Why this matters for USD/KRW:
- Corporate Korean dividends concentrate in **April** (captured with a 5–6 week lag in
  BOK BPM6 ``301Y013 / 3B2X00`` Equity Dividends Debit).
- Offshore US/UCITS ETFs holding Korean equities distribute accumulated cash dividends
  and realized capital gains predominantly in **mid-December** (and semi-annually in June),
  creating concentrated KRW -> USD FX conversion & repatriation outflows between Ex-Date
  and Payable Date that occur well outside the April corporate dividend window and ahead
  of official BOK BoP publication.

Strictly Zero-Mock & Unified DAO Governed:
- Routes all Bloomberg reads exclusively through ``unified_dao.reference``
  (``snapshot`` / ``field_history(EQY_SH_OUT)`` / ``bulk(DVD_HIST_ALL)``), inheriting
  canonical MariaDB SQL caching (``dao_bloomberg_cache``), ``BloombergQuotaGovernor``
  enforcement, and ``AccessPolicy.BACKTEST`` isolation, and persists a fast Last-Known-Good
  (LKG) parquet cache under ``data/cache/korea_flows/``.
- Never imports ``src.core.api_bloomberg``, ``xbbg``, ``blpapi``, or ``pdblp`` directly.
- Never fabricates synthetic distributions when Bloomberg is offline and no cache exists.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import math
import os
from typing import Any, Mapping, Optional, Sequence

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
_CACHE_DIR = os.path.join(_PROJECT_ROOT, "data", "cache", "korea_flows")
_EVENTS_PARQUET = os.path.join(_CACHE_DIR, "etf_dividend_outflows.parquet")
_META_JSON = os.path.join(_CACHE_DIR, "etf_dividend_outflows.meta.json")

# Non-cash corporate action labels to exclude from DVD_HIST_ALL
_EXCLUDED_DIST_TYPES: frozenset[str] = frozenset({
    "stock split",
    "reverse split",
    "omitted",
    "spinoff",
    "spin-off",
    "rights",
    "rights issue",
    "bonus",
    "merger",
})

# Tracked offshore ETF universe with transparent MSCI/FTSE South Korea country weights
KOREA_DIVIDEND_ETFS: tuple[dict[str, Any], ...] = (
    {
        "ticker": "EWY US Equity",
        "short": "EWY",
        "name": "iShares MSCI South Korea ETF",
        "bucket": "Direct Korea",
        "korea_weight": 1.00,
        "typical_cycle": "Annual (Dec)",
    },
    {
        "ticker": "FLKR US Equity",
        "short": "FLKR",
        "name": "Franklin FTSE South Korea ETF",
        "bucket": "Direct Korea",
        "korea_weight": 1.00,
        "typical_cycle": "Semi-Annual (Jun/Dec)",
    },
    {
        "ticker": "KORU US Equity",
        "short": "KORU",
        "name": "Direxion MSCI South Korea Bull 3X",
        "bucket": "Direct Korea",
        "korea_weight": 1.00,
        "typical_cycle": "Quarterly",
    },
    {
        "ticker": "IKOR LN Equity",
        "short": "IKOR",
        "name": "iShares MSCI Korea UCITS (Dist)",
        "bucket": "Direct Korea",
        "korea_weight": 1.00,
        "typical_cycle": "Semi-Annual (Mar/Sep)",
    },
    {
        "ticker": "IEMG US Equity",
        "short": "IEMG",
        "name": "iShares Core MSCI EM ETF",
        "bucket": "EM / Asia Slice",
        "korea_weight": 0.120,
        "typical_cycle": "Semi-Annual (Jun/Dec)",
    },
    {
        "ticker": "EEM US Equity",
        "short": "EEM",
        "name": "iShares MSCI Emerging Markets ETF",
        "bucket": "EM / Asia Slice",
        "korea_weight": 0.120,
        "typical_cycle": "Semi-Annual (Jun/Dec)",
    },
    {
        "ticker": "EMXC US Equity",
        "short": "EMXC",
        "name": "iShares MSCI EM ex-China ETF",
        "bucket": "EM / Asia Slice",
        "korea_weight": 0.165,
        "typical_cycle": "Semi-Annual (Jun/Dec)",
    },
    {
        "ticker": "AAXJ US Equity",
        "short": "AAXJ",
        "name": "iShares MSCI AC Asia ex-Japan ETF",
        "bucket": "EM / Asia Slice",
        "korea_weight": 0.135,
        "typical_cycle": "Semi-Annual (Jun/Dec)",
    },
    {
        "ticker": "EEMA US Equity",
        "short": "EEMA",
        "name": "iShares MSCI EM Asia ETF",
        "bucket": "EM / Asia Slice",
        "korea_weight": 0.145,
        "typical_cycle": "Semi-Annual (Jun/Dec)",
    },
)

EVENT_COLUMNS: tuple[str, ...] = (
    "ticker",
    "short_ticker",
    "fund_name",
    "bucket",
    "korea_weight",
    "declared_date",
    "ex_date",
    "record_date",
    "pay_date",
    "dist_type",
    "dist_category",
    "frequency",
    "dvd_currency",
    "dividend_per_share_usd",
    "shares_out_mn",
    "aum_usd_mn",
    "gross_fund_outflow_usd_mn",
    "korea_outflow_usd_mn",
    "fx_flow_usd_mn",
    "source",
)


def classify_distribution_category(dist_type: str | None) -> str:
    """Classify a Bloomberg ``Dividend Type`` string into ``Capital Gain`` or ``Income``."""
    raw = str(dist_type or "").strip().lower()
    if any(tok in raw for tok in ("cap gain", "capital gain", "stcg", "ltcg", "return of capital")):
        return "Capital Gain"
    return "Income"


def is_cash_distribution(dist_type: str | None, amount: Any) -> bool:
    """Return True iff the row is a positive cash dividend / capital-gain distribution."""
    raw = str(dist_type or "").strip().lower()
    if raw in _EXCLUDED_DIST_TYPES or any(tok in raw for tok in ("split", "omitted", "spin", "right")):
        return False
    try:
        val = float(amount)
    except (TypeError, ValueError):
        return False
    return math.isfinite(val) and val > 1e-6


def classify_etf_distribution_window(
    ex_date: Any,
    pay_date: Any,
    ref_date: dt.date | pd.Timestamp | str | None = None,
) -> tuple[str, int]:
    """Classify a distribution event relative to ``ref_date``.

    Returns ``(status_label, sort_priority)`` where lower priority sorts first:
    - ``0``: ``Active Settlement`` (``ex_date <= ref <= pay_date``)
    - ``1``: ``Upcoming (Declared)`` (``ref < ex_date <= ref + 30d``)
    - ``2``: ``Settled (≤30d)`` (``pay_date < ref <= pay_date + 30d``)
    - ``3``: ``Historical`` (all older or far-dated events)
    """
    ref_ts = pd.Timestamp(ref_date).normalize() if ref_date is not None else pd.Timestamp(dt.date.today()).normalize()
    ex_ts = pd.to_datetime(ex_date, errors="coerce")
    pay_ts = pd.to_datetime(pay_date, errors="coerce")
    if pd.isna(ex_ts):
        return "Historical", 3
    ex_ts = pd.Timestamp(ex_ts).normalize()
    pay_ts = pd.Timestamp(pay_ts).normalize() if pd.notna(pay_ts) else (ex_ts + pd.Timedelta(days=4))
    if pay_ts < ex_ts:
        pay_ts = ex_ts

    if ex_ts <= ref_ts <= pay_ts:
        return "Active Settlement", 0
    if ref_ts < ex_ts <= ref_ts + pd.Timedelta(days=30):
        return "Upcoming (Declared)", 1
    if pay_ts < ref_ts <= pay_ts + pd.Timedelta(days=30):
        return "Settled (≤30d)", 2
    return "Historical", 3


def slice_etf_dividends_as_of(
    events_df: pd.DataFrame | None,
    as_of: dt.date | pd.Timestamp | str | None,
) -> pd.DataFrame:
    """Strictly PIT-slice ETF dividend events so no distribution declared/ex after ``as_of`` leaks."""
    if events_df is None or events_df.empty:
        return pd.DataFrame(columns=list(EVENT_COLUMNS))
    if as_of is None or (isinstance(as_of, str) and as_of.strip().upper() in ("", "LATEST")):
        return events_df.copy()
    cutoff = pd.Timestamp(as_of).normalize()
    df = events_df.copy()
    decl = pd.to_datetime(df["declared_date"], errors="coerce").dt.normalize()
    ex = pd.to_datetime(df["ex_date"], errors="coerce").dt.normalize()
    known_dt = decl.fillna(ex)
    mask = known_dt.notna() & (known_dt <= cutoff)
    return df.loc[mask].copy()


def _lookup_shares_at_date(
    sh_hist: pd.DataFrame,
    ticker: str,
    target_date: pd.Timestamp,
    fallback_shares_mn: float,
) -> float:
    """Look up exact historical ``EQY_SH_OUT`` (millions) on or immediately preceding ``target_date``."""
    if sh_hist is not None and not sh_hist.empty and ticker in sh_hist.columns:
        ser = pd.to_numeric(sh_hist[ticker], errors="coerce").dropna()
        if not ser.empty:
            ser = ser.sort_index()
            prior = ser.loc[ser.index <= target_date]
            if not prior.empty:
                val = float(prior.iloc[-1])
                if math.isfinite(val) and val > 0.0:
                    return val
            val0 = float(ser.iloc[0])
            if math.isfinite(val0) and val0 > 0.0:
                return val0
    return float(fallback_shares_mn) if (math.isfinite(fallback_shares_mn) and fallback_shares_mn > 0.0) else float("nan")


# Verified issuer distribution-type corrections where Bloomberg DVD_HIST_ALL differs from official
# issuer tax schedules (keyed by (UPPER_TICKER, YYYY-MM-DD ex_date, rounded 4-dec DPS USD)).
# Source: iShares.com official Dec 2026 EWY distribution notice (Income $5.981802, LT Cap Gain $10.099875, ST $0.00).
_ISSUER_DIST_TYPE_OVERRIDES: dict[tuple[str, str, float], str] = {
    ("EWY US EQUITY", "2026-12-15", 10.0999): "Long Term Cap Gain",
}


def _normalize_issuer_dist_type(ticker: str, ex_ts: pd.Timestamp, dps_usd: float, raw_dist_type: str) -> str:
    """Apply verified issuer-schedule tax classification overrides without altering payout amounts."""
    base = str(raw_dist_type or "").strip() or "Income"
    if pd.isna(ex_ts) or not math.isfinite(dps_usd):
        return base
    key = (str(ticker).strip().upper(), pd.Timestamp(ex_ts).strftime("%Y-%m-%d"), round(float(dps_usd), 4))
    return _ISSUER_DIST_TYPE_OVERRIDES.get(key, base)


def _parse_dvd_hist_records(
    spec: Mapping[str, Any],
    dvd_df: pd.DataFrame,
    sh_hist: pd.DataFrame,
    latest_shares_mn: float,
    latest_aum_mn: float,
    dvd_ccy: str,
    cutoff_start: pd.Timestamp,
) -> list[dict[str, Any]]:
    """Convert raw Bloomberg ``DVD_HIST_ALL`` rows for one ETF into normalized outflow records."""
    if dvd_df is None or dvd_df.empty:
        return []

    ticker = str(spec["ticker"])
    korea_wt = float(spec["korea_weight"])
    ccy = str(dvd_ccy or "USD").strip().upper() or "USD"

    rows: list[dict[str, Any]] = []
    for _, r in dvd_df.iterrows():
        dist_type = r.get("Dividend Type") or r.get("dividend_type") or ""
        amt = r.get("Dividend Amount") if "Dividend Amount" in r else r.get("dividend_amount")
        if not is_cash_distribution(dist_type, amt):
            continue
        ex_dt = pd.to_datetime(r.get("Ex-Date") or r.get("ex_date"), errors="coerce")
        if pd.isna(ex_dt):
            continue
        ex_ts = pd.Timestamp(ex_dt).normalize()
        if ex_ts < cutoff_start:
            continue
        decl_dt = pd.to_datetime(r.get("Declared Date") or r.get("declared_date"), errors="coerce")
        rec_dt = pd.to_datetime(r.get("Record Date") or r.get("record_date"), errors="coerce")
        pay_dt = pd.to_datetime(r.get("Payable Date") or r.get("payable_date"), errors="coerce")

        # Historical shares outstanding on or immediately before Ex-Date
        sh_mn = _lookup_shares_at_date(sh_hist, ticker, ex_ts, latest_shares_mn)
        if not math.isfinite(sh_mn) or sh_mn <= 0.0:
            continue

        dps_usd = float(amt)
        gross_mn = dps_usd * sh_mn
        kr_mn = gross_mn * korea_wt
        norm_dist_type = _normalize_issuer_dist_type(ticker, ex_ts, dps_usd, str(dist_type))
        rows.append({
            "ticker": ticker,
            "short_ticker": str(spec["short"]),
            "fund_name": str(spec["name"]),
            "bucket": str(spec["bucket"]),
            "korea_weight": korea_wt,
            "declared_date": pd.Timestamp(decl_dt).normalize() if pd.notna(decl_dt) else pd.NaT,
            "ex_date": ex_ts,
            "record_date": pd.Timestamp(rec_dt).normalize() if pd.notna(rec_dt) else ex_ts,
            "pay_date": pd.Timestamp(pay_dt).normalize() if pd.notna(pay_dt) else (ex_ts + pd.Timedelta(days=4)),
            "dist_type": norm_dist_type,
            "dist_category": classify_distribution_category(norm_dist_type),
            "frequency": str(r.get("Dividend Frequency") or spec.get("typical_cycle") or ""),
            "dvd_currency": ccy,
            "dividend_per_share_usd": round(dps_usd, 6),
            "shares_out_mn": round(sh_mn, 3),
            "aum_usd_mn": round(latest_aum_mn, 2) if math.isfinite(latest_aum_mn) else float("nan"),
            "gross_fund_outflow_usd_mn": round(gross_mn, 2),
            "korea_outflow_usd_mn": round(kr_mn, 2),
            "fx_flow_usd_mn": round(-kr_mn, 2),  # FX-clearing sign: negative = USD demand / KRW outflow
            "source": "DAO/Bloomberg DVD_HIST_ALL + EQY_SH_OUT",
        })
    return rows


def sync_korea_etf_dividends(
    force: bool = False,
    lookback_years: int = 5,
    etfs: Sequence[Mapping[str, Any]] = KOREA_DIVIDEND_ETFS,
    *,
    allow_ingest: bool = True,
    data_access: Any = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Sync offshore Korea ETF dividend/cap-gain distributions strictly via Unified DAO into LKG cache."""
    if not force:
        cached_df, cached_meta = load_korea_etf_dividends_with_meta()
        if not cached_df.empty:
            as_of_s = str(cached_meta.get("synced_at", ""))[:10]
            if as_of_s == dt.date.today().isoformat():
                return cached_df, cached_meta

    if data_access is None:
        try:
            from src.data import unified_dao as data_access
        except Exception as exc:
            logger.warning("Unified DAO unavailable for Korea ETF dividend sync: %s", exc)
            return load_korea_etf_dividends_with_meta()

    tickers = [str(e["ticker"]) for e in etfs]
    end_d = dt.date.today()
    start_d = dt.date(end_d.year - max(1, int(lookback_years)), 1, 1)
    cutoff_ts = pd.Timestamp(start_d)

    ref_ns = getattr(data_access, "reference", None)
    if ref_ns is None:
        logger.warning("Unified DAO missing reference namespace for Korea ETF dividend sync")
        return load_korea_etf_dividends_with_meta()

    try:
        meta_res = ref_ns.snapshot(
            tickers,
            ["NAME", "PX_LAST", "FUND_TOTAL_ASSETS", "EQY_SH_OUT", "DVD_EX_DT", "DVD_PAY_DT", "DVD_CRNCY", "EQY_DVD_YLD_12M"],
            allow_ingest=bool(allow_ingest),
            force_refresh=bool(force),
        )
        meta_df = meta_res.data if meta_res is not None else None
    except Exception as exc:
        logger.warning("Unified DAO reference.snapshot failed for Korea ETF dividends: %s", exc)
        return load_korea_etf_dividends_with_meta()

    if meta_df is None or meta_df.empty:
        return load_korea_etf_dividends_with_meta()

    sh_hist = pd.DataFrame()
    sh_source = "unavailable"
    try:
        sh_res = ref_ns.field_history(
            tickers,
            "EQY_SH_OUT",
            start=start_d,
            end=end_d,
            allow_ingest=bool(allow_ingest),
            force_refresh=bool(force),
        )
        sh_source = str(getattr(sh_res, "source", "unavailable"))
        if sh_res is not None and isinstance(sh_res.data, pd.DataFrame) and not sh_res.data.empty:
            sh_hist = sh_res.data.copy()
            if isinstance(sh_hist.columns, pd.MultiIndex):
                sh_hist = sh_hist.droplevel(1, axis=1)
            sh_hist.index = pd.to_datetime(sh_hist.index, errors="coerce")
            if getattr(sh_hist.index, "tz", None) is not None:
                sh_hist.index = sh_hist.index.tz_localize(None)
            sh_hist.index = sh_hist.index.normalize()
    except Exception as exc:
        logger.info("Unified DAO reference.field_history(EQY_SH_OUT) fallback to latest shares: %s", exc)
        sh_hist = pd.DataFrame()

    dvd_all = pd.DataFrame()
    dvd_source = "unavailable"
    try:
        dvd_res = ref_ns.bulk(
            tickers,
            "DVD_HIST_ALL",
            allow_ingest=bool(allow_ingest),
            force_refresh=bool(force),
        )
        dvd_source = str(getattr(dvd_res, "source", "unavailable"))
        if dvd_res is not None and isinstance(dvd_res.data, pd.DataFrame) and not dvd_res.data.empty:
            dvd_all = dvd_res.data.copy()
    except Exception as exc:
        logger.warning("Unified DAO reference.bulk(DVD_HIST_ALL) failed for Korea ETF dividends: %s", exc)
        return load_korea_etf_dividends_with_meta()

    if dvd_all.empty:
        return load_korea_etf_dividends_with_meta()

    # Build case-insensitive index/ticker lookups for resilient DAO response slicing
    meta_lookup: dict[str, pd.Series] = {
        str(idx).strip().upper(): meta_df.loc[idx] for idx in meta_df.index
    }
    if "ticker" in dvd_all.columns:
        dvd_all["_tkr_key"] = dvd_all["ticker"].astype(str).str.strip().str.upper()
    else:
        dvd_all["_tkr_key"] = tickers[0].strip().upper() if len(tickers) == 1 else ""

    all_rows: list[dict[str, Any]] = []
    for spec in etfs:
        tkr = str(spec["ticker"])
        tkr_key = tkr.strip().upper()
        row_meta = meta_lookup.get(tkr_key, pd.Series(dtype=object))
        latest_sh = pd.to_numeric(row_meta.get("EQY_SH_OUT"), errors="coerce")
        latest_aum = pd.to_numeric(row_meta.get("FUND_TOTAL_ASSETS"), errors="coerce")
        dvd_ccy = str(row_meta.get("DVD_CRNCY") or "USD").strip().upper()
        if dvd_ccy in ("NONE", "NAN", ""):
            dvd_ccy = "USD"
        dvd_df = dvd_all.loc[dvd_all["_tkr_key"] == tkr_key].drop(columns=["_tkr_key"], errors="ignore")

        parsed = _parse_dvd_hist_records(
            spec=spec,
            dvd_df=dvd_df,
            sh_hist=sh_hist,
            latest_shares_mn=float(latest_sh) if pd.notna(latest_sh) else float("nan"),
            latest_aum_mn=float(latest_aum) if pd.notna(latest_aum) else float("nan"),
            dvd_ccy=dvd_ccy,
            cutoff_start=cutoff_ts,
        )
        all_rows.extend(parsed)

    if not all_rows:
        return load_korea_etf_dividends_with_meta()

    out = pd.DataFrame(all_rows, columns=list(EVENT_COLUMNS))
    out = out.drop_duplicates(
        subset=["ticker", "ex_date", "dist_type", "dividend_per_share_usd"],
        keep="last",
    ).sort_values(["ex_date", "korea_outflow_usd_mn"], ascending=[False, False]).reset_index(drop=True)

    meta = {
        "synced_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "data_status": "VALID",
        "source": "DAO/Bloomberg DVD_HIST_ALL + EQY_SH_OUT",
        "dao_sources": {
            "snapshot": str(getattr(meta_res, "source", "unknown")),
            "field_history": sh_source,
            "bulk": dvd_source,
        },
        "n_events": int(len(out)),
        "n_funds": int(out["ticker"].nunique()),
        "max_ex_date": str(out["ex_date"].max().strftime("%Y-%m-%d")) if not out.empty else None,
        "max_pay_date": str(out["pay_date"].max().strftime("%Y-%m-%d")) if not out.empty else None,
    }
    try:
        os.makedirs(_CACHE_DIR, exist_ok=True)
        out.to_parquet(_EVENTS_PARQUET, index=False)
        with open(_META_JSON, "w", encoding="utf-8") as fh:
            json.dump(meta, fh, indent=2)
    except Exception as exc:
        logger.warning("Failed writing Korea ETF dividend LKG cache: %s", exc)

    return out, meta


def load_korea_etf_dividends_with_meta() -> tuple[pd.DataFrame, dict[str, Any]]:
    """Fast (<5ms) LKG parquet cache reader. Strict Zero-Mock fail-closed when cache is missing."""
    if not os.path.exists(_EVENTS_PARQUET):
        return pd.DataFrame(columns=list(EVENT_COLUMNS)), {"data_status": "UNAVAILABLE"}
    try:
        df = pd.read_parquet(_EVENTS_PARQUET)
        meta: dict[str, Any] = {"data_status": "VALID"}
        if os.path.exists(_META_JSON):
            with open(_META_JSON, "r", encoding="utf-8") as fh:
                meta = json.load(fh)
        for col in ("declared_date", "ex_date", "record_date", "pay_date"):
            if col in df.columns:
                df[col] = pd.to_datetime(df[col], errors="coerce")
        if not df.empty and {"ticker", "ex_date", "dividend_per_share_usd", "dist_type"}.issubset(df.columns):
            df["dist_type"] = [
                _normalize_issuer_dist_type(t, ex, float(dps) if pd.notna(dps) else float("nan"), str(dt_val))
                for t, ex, dps, dt_val in zip(df["ticker"], df["ex_date"], df["dividend_per_share_usd"], df["dist_type"])
            ]
            df["dist_category"] = [classify_distribution_category(dt_val) for dt_val in df["dist_type"]]
        return df, meta
    except Exception as exc:
        logger.warning("Failed reading Korea ETF dividend LKG cache: %s", exc)
        return pd.DataFrame(columns=list(EVENT_COLUMNS)), {"data_status": "UNAVAILABLE"}


def load_korea_etf_dividends(as_of: dt.date | pd.Timestamp | str | None = None) -> pd.DataFrame:
    """Load cached offshore Korea ETF dividend outflows strictly PIT-sliced <= ``as_of``."""
    df, _ = load_korea_etf_dividends_with_meta()
    return slice_etf_dividends_as_of(df, as_of)


def summarize_korea_etf_dividends(
    events_df: pd.DataFrame | None,
    ref_date: dt.date | pd.Timestamp | str | None = None,
) -> dict[str, Any]:
    """Compute Active/Upcoming settlement KPIs, monthly outflow series, YoY comparison, and sorted ledger."""
    ref_ts = pd.Timestamp(ref_date).normalize() if ref_date is not None else pd.Timestamp(dt.date.today()).normalize()
    empty_res: dict[str, Any] = {
        "available": False,
        "ref_date": ref_ts.strftime("%Y-%m-%d"),
        "active_outflow_usd_mn": 0.0,
        "upcoming_30d_outflow_usd_mn": 0.0,
        "recent_30d_outflow_usd_mn": 0.0,
        "active_direct_usd_mn": 0.0,
        "active_em_slice_usd_mn": 0.0,
        "active_income_usd_mn": 0.0,
        "active_capgain_usd_mn": 0.0,
        "focus_status": "none",
        "focus_outflow_usd_mn": 0.0,
        "focus_direct_usd_mn": 0.0,
        "focus_em_slice_usd_mn": 0.0,
        "focus_income_usd_mn": 0.0,
        "focus_capgain_usd_mn": 0.0,
        "ytd_outflow_usd_mn": 0.0,
        "trailing_12m_outflow_usd_mn": 0.0,
        "dec_current_yr_usd_mn": 0.0,
        "dec_prev_yr_usd_mn": 0.0,
        "latest_dec_year": None,
        "latest_dec_usd_mn": 0.0,
        "prior_dec_usd_mn": 0.0,
        "active_window_label": "None",
        "top_active_fund": "N/A",
        "top_active_fund_usd_mn": 0.0,
        "n_active_events": 0,
        "n_upcoming_events": 0,
        "monthly_df": pd.DataFrame(),
        "annual_df": pd.DataFrame(),
        "ledger_df": pd.DataFrame(),
    }
    if events_df is None or events_df.empty:
        return empty_res

    df = events_df.copy()
    df["ex_date"] = pd.to_datetime(df["ex_date"], errors="coerce")
    df["pay_date"] = pd.to_datetime(df["pay_date"], errors="coerce")
    df = df.dropna(subset=["ex_date", "korea_outflow_usd_mn"])
    if df.empty:
        return empty_res

    statuses = [
        classify_etf_distribution_window(ex, pay, ref_ts)
        for ex, pay in zip(df["ex_date"], df["pay_date"])
    ]
    df["window_status"] = [s[0] for s in statuses]
    df["status_priority"] = [s[1] for s in statuses]

    active = df[df["window_status"] == "Active Settlement"]
    upcoming = df[df["window_status"] == "Upcoming (Declared)"]
    recent = df[df["window_status"] == "Settled (≤30d)"]
    curr_yr = int(ref_ts.year)
    ytd = df[df["ex_date"].dt.year == curr_yr]
    dec_curr = df[(df["ex_date"].dt.year == curr_yr) & (df["ex_date"].dt.month == 12)]
    dec_prev = df[(df["ex_date"].dt.year == curr_yr - 1) & (df["ex_date"].dt.month == 12)]
    t12_cut = ref_ts - pd.Timedelta(days=365)
    t12 = df[(df["ex_date"] > t12_cut) & (df["ex_date"] <= ref_ts)]
    dec_years = sorted(
        df.loc[df["ex_date"].dt.month == 12, "ex_date"].dt.year.dropna().astype(int).unique().tolist()
    )
    latest_dec_yr = int(dec_years[-1]) if dec_years else curr_yr
    latest_dec = df[(df["ex_date"].dt.year == latest_dec_yr) & (df["ex_date"].dt.month == 12)]
    prior_dec = df[(df["ex_date"].dt.year == latest_dec_yr - 1) & (df["ex_date"].dt.month == 12)]

    # Top active fund (or upcoming/recent if none active)
    if not active.empty:
        focus = active
        focus_status = "active"
    elif not upcoming.empty:
        focus = upcoming
        focus_status = "upcoming"
    elif not recent.empty:
        focus = recent
        focus_status = "recent"
    else:
        focus = active
        focus_status = "none"
    top_fund = "N/A"
    top_fund_mn = 0.0
    active_window_lbl = "None"
    if not focus.empty:
        by_fund = focus.groupby("short_ticker")["korea_outflow_usd_mn"].sum().sort_values(ascending=False)
        top_fund = str(by_fund.index[0])
        top_fund_mn = float(by_fund.iloc[0])
        min_ex = focus["ex_date"].min().strftime("%b %d")
        max_pay = focus["pay_date"].max().strftime("%b %d, %Y")
        active_window_lbl = f"{min_ex} – {max_pay}"

    # Monthly stacked series (indexed by month-end report_date for clean alignment with BPM6!)
    m_df = df.copy()
    m_df["report_date"] = m_df["ex_date"].dt.to_period("M").dt.to_timestamp(how="end").dt.normalize()
    m_df["direct_income_mn"] = np.where(
        (m_df["bucket"] == "Direct Korea") & (m_df["dist_category"] == "Income"),
        m_df["korea_outflow_usd_mn"],
        0.0,
    )
    m_df["direct_capgain_mn"] = np.where(
        (m_df["bucket"] == "Direct Korea") & (m_df["dist_category"] == "Capital Gain"),
        m_df["korea_outflow_usd_mn"],
        0.0,
    )
    m_df["em_slice_mn"] = np.where(
        m_df["bucket"] != "Direct Korea",
        m_df["korea_outflow_usd_mn"],
        0.0,
    )
    monthly = (
        m_df.groupby("report_date", as_index=False)[
            ["direct_income_mn", "direct_capgain_mn", "em_slice_mn", "korea_outflow_usd_mn"]
        ]
        .sum()
        .rename(columns={"korea_outflow_usd_mn": "total_korea_outflow_mn"})
        .sort_values("report_date")
        .reset_index(drop=True)
    )
    monthly["fx_flow_usd_mn"] = -monthly["total_korea_outflow_mn"]

    # Annual YoY breakdown
    a_df = df.copy()
    a_df["year"] = a_df["ex_date"].dt.year.astype(int)
    a_df["income_mn"] = np.where(a_df["dist_category"] == "Income", a_df["korea_outflow_usd_mn"], 0.0)
    a_df["capgain_mn"] = np.where(a_df["dist_category"] == "Capital Gain", a_df["korea_outflow_usd_mn"], 0.0)
    a_df["dec_mn"] = np.where(a_df["ex_date"].dt.month == 12, a_df["korea_outflow_usd_mn"], 0.0)
    annual = (
        a_df.groupby("year", as_index=False)[["income_mn", "capgain_mn", "korea_outflow_usd_mn", "dec_mn"]]
        .sum()
        .rename(columns={"korea_outflow_usd_mn": "total_korea_outflow_mn", "dec_mn": "december_outflow_mn"})
        .sort_values("year")
        .reset_index(drop=True)
    )

    # Sorted ledger: Active Settlement -> Upcoming -> Settled <=30d -> Historical, then largest outflow first
    ledger = df.sort_values(
        ["status_priority", "ex_date", "korea_outflow_usd_mn"],
        ascending=[True, False, False],
        kind="mergesort",
    ).reset_index(drop=True)

    return {
        "available": True,
        "ref_date": ref_ts.strftime("%Y-%m-%d"),
        "active_outflow_usd_mn": round(float(active["korea_outflow_usd_mn"].sum()), 2),
        "upcoming_30d_outflow_usd_mn": round(float(upcoming["korea_outflow_usd_mn"].sum()), 2),
        "recent_30d_outflow_usd_mn": round(float(recent["korea_outflow_usd_mn"].sum()), 2),
        "active_direct_usd_mn": round(float(active.loc[active["bucket"] == "Direct Korea", "korea_outflow_usd_mn"].sum()), 2),
        "active_em_slice_usd_mn": round(float(active.loc[active["bucket"] != "Direct Korea", "korea_outflow_usd_mn"].sum()), 2),
        "active_income_usd_mn": round(float(active.loc[active["dist_category"] == "Income", "korea_outflow_usd_mn"].sum()), 2),
        "active_capgain_usd_mn": round(float(active.loc[active["dist_category"] == "Capital Gain", "korea_outflow_usd_mn"].sum()), 2),
        "focus_status": focus_status,
        "focus_outflow_usd_mn": round(float(focus["korea_outflow_usd_mn"].sum()), 2),
        "focus_direct_usd_mn": round(float(focus.loc[focus["bucket"] == "Direct Korea", "korea_outflow_usd_mn"].sum()), 2),
        "focus_em_slice_usd_mn": round(float(focus.loc[focus["bucket"] != "Direct Korea", "korea_outflow_usd_mn"].sum()), 2),
        "focus_income_usd_mn": round(float(focus.loc[focus["dist_category"] == "Income", "korea_outflow_usd_mn"].sum()), 2),
        "focus_capgain_usd_mn": round(float(focus.loc[focus["dist_category"] == "Capital Gain", "korea_outflow_usd_mn"].sum()), 2),
        "ytd_outflow_usd_mn": round(float(ytd["korea_outflow_usd_mn"].sum()), 2),
        "trailing_12m_outflow_usd_mn": round(float(t12["korea_outflow_usd_mn"].sum()), 2),
        "dec_current_yr_usd_mn": round(float(dec_curr["korea_outflow_usd_mn"].sum()), 2),
        "dec_prev_yr_usd_mn": round(float(dec_prev["korea_outflow_usd_mn"].sum()), 2),
        "latest_dec_year": latest_dec_yr,
        "latest_dec_usd_mn": round(float(latest_dec["korea_outflow_usd_mn"].sum()), 2),
        "prior_dec_usd_mn": round(float(prior_dec["korea_outflow_usd_mn"].sum()), 2),
        "active_window_label": active_window_lbl,
        "top_active_fund": top_fund,
        "top_active_fund_usd_mn": round(top_fund_mn, 2),
        "n_active_events": int(len(active)),
        "n_upcoming_events": int(len(upcoming)),
        "monthly_df": monthly,
        "annual_df": annual,
        "ledger_df": ledger,
    }


__all__ = [
    "EVENT_COLUMNS",
    "KOREA_DIVIDEND_ETFS",
    "classify_distribution_category",
    "classify_etf_distribution_window",
    "is_cash_distribution",
    "load_korea_etf_dividends",
    "load_korea_etf_dividends_with_meta",
    "slice_etf_dividends_as_of",
    "summarize_korea_etf_dividends",
    "sync_korea_etf_dividends",
]
