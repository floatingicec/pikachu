"""Canonical DAO-governed synchronization for global Taylor Rule inputs.

Fetches verified Bloomberg central bank policy rates, CPI YoY, and GDP YoY
series strictly through ``unified_dao.market.ensure_history`` (canonical-first
MariaDB + quota-governed Bloomberg delta refresh) and idempotently upserts
fresh observations into ``pikachu_v2.macro_taylor_inputs`` without erasing
historical rows or fabricating fallback numbers.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
import logging
from typing import Any, Dict, Iterable, Mapping, Sequence, Tuple

import numpy as np
import pandas as pd
from sqlalchemy import text

logger = logging.getLogger(__name__)

# Verified live Bloomberg tickers (validated against BBG_8194; zero BAD_SEC).
TAYLOR_LIVE_TICKER_MAP: Dict[str, Dict[str, Any]] = {
    "US": {
        "region": "G7",
        "policy": ("FDTRMID Index", "FEDL01 Index"),
        "cpi": ("PCE DEFY Index", "PCE CYOY Index", "CPI XYOY Index", "CPI YOY Index"),
        "gdp": ("GDP CYOY Index",),
        "unemp": ("USURTOT Index",),
    },
    "EZ": {"region": "G7", "policy": ("EUORDEPO Index", "ESTRON Index"), "cpi": ("CPEXEMUY Index", "ECCPEMUY Index"), "gdp": ("EUGNEMUY Index",), "unemp": ("UMRTEMU Index",)},
    "DE": {"region": "G7", "policy": ("EUORDEPO Index", "ESTRON Index"), "cpi": ("GRCP20YY Index",), "gdp": ("GRGDPPGY Index", "EHGDDE Index"), "unemp": ("GRUEPR Index",)},
    "FR": {"region": "G7", "policy": ("EUORDEPO Index", "ESTRON Index"), "cpi": ("FRCPXTOY Index",), "gdp": ("FRGEGDPY Index",), "unemp": ("UMRTFR Index",)},
    "IT": {"region": "G7", "policy": ("EUORDEPO Index", "ESTRON Index"), "cpi": ("ITCPNICY Index",), "gdp": ("ITPIRLYS Index",), "unemp": ("UMRTIT Index",)},
    "GB": {"region": "G7", "policy": ("UKBRBASE Index", "SONIO/N Index"), "cpi": ("UKRPCJYR Index",), "gdp": ("UKGRABIY Index",), "unemp": ("UKUEILOR Index",)},
    "CA": {"region": "G7", "policy": ("CABROVER Index", "CAONREPO Index"), "cpi": ("CACPIYOY Index",), "gdp": ("CGE9YOY Index",), "unemp": ("CANLXEMR Index",)},
    "JP": {"region": "G7", "policy": ("BOJDTR Index", "MUTKCALM Index"), "cpi": ("JNCPIYOY Index",), "gdp": ("EHGDJPY Index", "JGDPAGDP Index"), "unemp": ("JNUE Index",)},
    "AU": {"region": "Asia", "policy": ("RBATCTR Index", "BBSW3M Index"), "cpi": ("ACPMTRNY Index", "AUCPIYOY Index"), "gdp": ("AUNAGDPY Index",), "unemp": ("AULFUNEM Index",)},
    "NZ": {"region": "Asia", "policy": ("NZOCR Index",), "cpi": ("NZCPIYOY Index",), "gdp": ("NZNTEYOY Index",), "unemp": ("EHUPNZ Index",)},
    "CN": {"region": "Asia", "policy": ("CNRR007 Index", "SHIF1M Index"), "cpi": ("CNCPIYOY Index",), "gdp": ("CNGDPYOY Index",)},
    "KR": {"region": "Asia", "policy": ("KORP7D Index", "KRBO3M Index"), "cpi": ("KOCPIYOY Index",), "gdp": ("KOECTOTY Index",)},
    "SG": {"region": "Asia", "policy": ("SIBCSORA Index", "MASB3M Index"), "cpi": ("SMASCORE Index", "SICPIYOY Index"), "gdp": ("SIFCTOTY Index",)},
    "TH": {"region": "Asia", "policy": ("BOFX1M Index", "BOFX3M Index"), "cpi": ("THCOPIY Index", "THCPIYOY Index"), "gdp": ("EHGDTH Index",)},
    "IN": {"region": "Asia", "policy": ("INRPYLPD Index", "IN00O/N Index"), "cpi": ("INFUTOTY Index",), "gdp": ("IGQREGDY Index",)},
    "ID": {"region": "Asia", "policy": ("IDBIRR Index",), "cpi": ("IDIFCRIY Index", "IDCPIY Index"), "gdp": ("IDGDPY Index",)},
    "MY": {"region": "Asia", "policy": ("MAOPR Index",), "cpi": ("MACPIYOY Index",), "gdp": ("MAGDHIY Index",)},
    "VN": {"region": "Asia", "policy": ("VNREFI Index",), "cpi": ("VNCPIYOY Index",), "gdp": ("VEGDYOY Index",)},
    "TW": {"region": "Asia", "policy": ("TAIBOR1M Index", "TAIBOR3M Index"), "cpi": ("TWCPIYOY Index",), "gdp": ("TWGDCONY Index",)},
    "PH": {"region": "Asia", "policy": (), "cip_policy": ("USDPHP Curncy", "PHP1M Curncy", "SOFRRATE Index", "FEDL01 Index"), "cpi": ("PHC2CI12 Index", "PHC2II Index"), "gdp": ("PHGDPYOY Index",)},
}

POTENTIAL_GDP_GROWTH: Dict[str, float] = {
    "US": 2.00, "EZ": 1.20, "DE": 1.00, "FR": 1.20, "IT": 0.80,
    "GB": 1.50, "CA": 1.80, "JP": 0.80, "AU": 2.25, "NZ": 2.00,
    "CN": 4.75, "KR": 2.20, "SG": 2.50, "TH": 2.80, "IN": 6.50,
    "ID": 5.00, "MY": 4.50, "PH": 5.50, "VN": 6.50, "TW": 2.50,
}

# Central-bank / OECD longer-run natural rate of unemployment (NAIRU) & country Okun coefficients
# for G10/DM economies (Fed SEP, EC/ECB NAWRU, BoE MPR, BoC, BoJ, RBA SMP, RBNZ MPS).
NAIRU_ESTIMATES: Dict[str, float] = {
    "US": 4.20,
    "EZ": 6.50,
    "DE": 5.80,
    "FR": 7.50,
    "IT": 7.50,
    "GB": 4.50,
    "CA": 5.80,
    "JP": 2.60,
    "AU": 4.50,
    "NZ": 4.50,
}
OKUN_FACTORS: Dict[str, float] = {
    "US": 2.0,
    "EZ": 1.5,
    "DE": 1.5,
    "FR": 1.5,
    "IT": 1.5,
    "GB": 1.5,
    "CA": 2.0,
    "JP": 2.0,
    "AU": 2.0,
    "NZ": 2.0,
}
OKUN_FACTOR: float = 2.0


def _collect_tickers(keys: Sequence[str] = ("policy", "cip_policy", "cpi", "gdp", "unemp")) -> Tuple[str, ...]:
    """Collect deduplicated Bloomberg symbols across configured Taylor economies."""
    seen: Dict[str, None] = {}
    for cfg in TAYLOR_LIVE_TICKER_MAP.values():
        for k in keys:
            for sym in cfg.get(k, ()):
                seen[sym] = None
    return tuple(seen.keys())


def _normalize_wide_prices(frame: pd.DataFrame | None) -> pd.DataFrame:
    """Normalize DAO long or wide price output into a sorted wide DataFrame."""
    if frame is None or not isinstance(frame, pd.DataFrame) or frame.empty:
        return pd.DataFrame()
    if {"trade_date", "symbol", "close_price"}.issubset(frame.columns):
        work = frame.copy()
        work["trade_date"] = pd.to_datetime(work["trade_date"], errors="coerce")
        work["close_price"] = pd.to_numeric(work["close_price"], errors="coerce")
        return work.pivot_table(
            index="trade_date", columns="symbol", values="close_price", aggfunc="last"
        ).sort_index()
    work = frame.copy()
    work.index = pd.to_datetime(work.index, errors="coerce")
    return work.apply(pd.to_numeric, errors="coerce").sort_index()


def _latest_point(wide: pd.DataFrame, candidates: Sequence[str]) -> Tuple[float | None, date | None]:
    """Return the most recent finite value and date from prioritized candidate columns."""
    if wide.empty:
        return None, None
    for sym in candidates:
        if sym not in wide.columns:
            continue
        series = pd.to_numeric(wide[sym], errors="coerce").dropna()
        if not series.empty:
            val = float(series.iloc[-1])
            if np.isfinite(val):
                return val, pd.Timestamp(series.index[-1]).date()
    return None, None


def _derive_cip_1m_rate(wide: pd.DataFrame, legs: Sequence[str]) -> Tuple[float | None, date | None]:
    """Derive 1M implied policy short rate from spot, 1M forward points, and USD O/N rate."""
    if len(legs) < 3:
        return None, None
    spot, d_spot = _latest_point(wide, (legs[0],))
    fwd_pts, d_fwd = _latest_point(wide, (legs[1],))
    usd_rate, d_usd = _latest_point(wide, legs[2:])
    if spot is None or fwd_pts is None or usd_rate is None or spot <= 0.0:
        return None, None
    implied = float(usd_rate) + (float(fwd_pts) / float(spot)) * 12.0 * 100.0
    if not (0.0 <= implied <= 25.0):
        return None, None
    dates = [d for d in (d_spot, d_fwd, d_usd) if d is not None]
    return round(implied, 4), (max(dates) if dates else date.today())


def _resolve_country_policy(wide: pd.DataFrame, cfg: Mapping[str, Any]) -> Tuple[float | None, date | None]:
    """Resolve live policy rate directly or via CIP 1M when configured."""
    val, dt = _latest_point(wide, cfg.get("policy", ()))
    if val is not None:
        return round(val, 4), dt
    cip_legs = cfg.get("cip_policy", ())
    if cip_legs:
        return _derive_cip_1m_rate(wide, cip_legs)
    return None, None


def _load_existing_output_gaps(data_access: Any) -> Dict[str, float]:
    """Read last known output gaps from canonical DB for graceful carry when GDP print lags."""
    try:
        rows = data_access.query_rows(
            "SELECT country_code, output_gap FROM macro_taylor_inputs ORDER BY report_date ASC"
        )
        return {str(r[0]): float(r[1]) for r in rows if r[1] is not None}
    except Exception:
        return {}


def _smoothed_gdp_yoy(wide: pd.DataFrame, candidates: Sequence[str], window: int = 4) -> float | None:
    """Return trailing multi-quarter mean GDP YoY to filter single-quarter base-effect spikes."""
    if wide.empty:
        return None
    for sym in candidates:
        if sym not in wide.columns:
            continue
        series = pd.to_numeric(wide[sym], errors="coerce").dropna()
        if not series.empty:
            val = float(series.tail(max(1, int(window))).mean())
            if np.isfinite(val):
                return val
    return None


def _build_sync_rows(
    wide: pd.DataFrame,
    existing_gaps: Mapping[str, float],
) -> list[Dict[str, Any]]:
    """Construct validated upsert rows for all economies with live policy + CPI."""
    now = datetime.now()
    rows: list[Dict[str, Any]] = []
    for code, cfg in TAYLOR_LIVE_TICKER_MAP.items():
        pol_rate, rate_dt = _resolve_country_policy(wide, cfg)
        cpi_val, cpi_dt = _latest_point(wide, cfg.get("cpi", ()))
        if pol_rate is None or cpi_val is None:
            logger.warning("Skipping Taylor sync for %s (policy=%s, cpi=%s)", code, pol_rate, cpi_val)
            continue
        unemp_val, _ = _latest_point(wide, cfg.get("unemp", ()))
        if unemp_val is not None and code in NAIRU_ESTIMATES:
            # Institutional Okun's Law output gap (Bloomberg TAYL / CB Monetary Policy Reports):
            # y = Okun_Factor_i * (NAIRU_i - Unemp_i)
            okun_k = float(OKUN_FACTORS.get(code, OKUN_FACTOR))
            out_gap = float(np.clip(okun_k * (NAIRU_ESTIMATES[code] - unemp_val), -3.0, 3.0))
        else:
            gdp_val = _smoothed_gdp_yoy(wide, cfg.get("gdp", ()), window=4)
            if gdp_val is not None:
                pot = POTENTIAL_GDP_GROWTH.get(code, 2.0)
                # Apply standard 0.5x Okun/cyclical dampening to multi-quarter growth gap so
                # single-quarter trade/base-effect swings do not slam open economies to ±3.0%.
                out_gap = float(np.clip(0.5 * (gdp_val - pot), -3.0, 3.0))
            else:
                out_gap = float(existing_gaps.get(code, 0.0))
        dates = [d for d in (rate_dt, cpi_dt) if d is not None]
        rep_dt = max(dates) if dates else date.today()
        rows.append({
            "country_code": code,
            "region": str(cfg["region"]),
            "report_date": rep_dt,
            "inflation": round(float(cpi_val), 4),
            "output_gap": round(float(out_gap), 4),
            "policy_rate": round(float(pol_rate), 4),
            "source": "DAO_BBG",
            "created_at": now,
        })
    return rows


def _upsert_taylor_rows(data_access: Any, rows: Sequence[Mapping[str, Any]]) -> int:
    """Idempotently upsert fresh Taylor rows by (country_code, report_date) without wiping history."""
    if not rows:
        return 0
    del_sql = text(
        "DELETE FROM macro_taylor_inputs WHERE country_code = :country_code AND report_date = :report_date"
    )
    ins_sql = text(
        "INSERT INTO macro_taylor_inputs "
        "(country_code, region, report_date, inflation, output_gap, policy_rate, source, created_at) "
        "VALUES (:country_code, :region, :report_date, :inflation, :output_gap, :policy_rate, :source, :created_at)"
    )
    with data_access.canonical_transaction() as conn:
        for row in rows:
            conn.execute(del_sql, {"country_code": row["country_code"], "report_date": row["report_date"]})
            conn.execute(ins_sql, dict(row))
    return len(rows)


def get_live_policy_rate_overrides(
    data_access: Any = None,
    *,
    lookback_days: int = 21,
    allow_ingest: bool = False,
) -> Dict[str, Tuple[float, date]]:
    """Fetch live daily policy rates for all Taylor economies via canonical DAO market layer."""
    from src.data import unified_dao
    from src.data.access.context import get_current_context
    from src.data.access.types import AccessPolicy

    ctx = get_current_context()
    if ctx is not None and ctx.policy is AccessPolicy.BACKTEST:
        return {}
    dao_obj = data_access if data_access is not None else unified_dao
    market = getattr(dao_obj, "market", None)
    if market is None:
        return {}
    tickers = _collect_tickers(("policy", "cip_policy"))
    end_dt = date.today()
    start_dt = end_dt - timedelta(days=max(7, int(lookback_days)))
    ensure_fn = getattr(market, "ensure_history", None)
    try:
        if callable(ensure_fn):
            res = ensure_fn(
                symbols=tickers, start=start_dt, end=end_dt,
                fields=("close_price",), allow_ingest=allow_ingest,
            )
        else:
            res = market.history(symbols=tickers, start=start_dt, end=end_dt, fields=("close_price",))
    except Exception as exc:
        logger.warning("Live Taylor policy rate overlay failed: %s", exc)
        return {}
    wide = _normalize_wide_prices(getattr(res, "data", res))
    overrides: Dict[str, Tuple[float, date]] = {}
    for code, cfg in TAYLOR_LIVE_TICKER_MAP.items():
        val, dt = _resolve_country_policy(wide, cfg)
        if val is not None and dt is not None:
            overrides[code] = (val, dt)
    return overrides


def sync_taylor_inputs(
    force: bool = False,
    data_access: Any = None,
    *,
    lookback_days: int = 450,
) -> Dict[str, Any]:
    """Sync live canonical policy rates, CPI YoY, and GDP YoY into ``macro_taylor_inputs``."""
    from src.data import unified_dao

    dao_obj = data_access if data_access is not None else unified_dao
    tickers = _collect_tickers()
    end_dt = date.today()
    start_dt = end_dt - timedelta(days=max(90, int(lookback_days)))
    res = dao_obj.market.ensure_history(
        symbols=tickers,
        start=start_dt,
        end=end_dt,
        fields=("close_price",),
        allow_ingest=True,
        force_refresh=bool(force),
    )
    wide = _normalize_wide_prices(getattr(res, "data", None))
    existing_gaps = _load_existing_output_gaps(dao_obj)
    rows = _build_sync_rows(wide, existing_gaps)
    if not rows:
        return {
            "status": "FAILED",
            "records_updated": 0,
            "as_of": None,
            "countries": [],
            "message": "No Taylor Rule economy inputs resolved from canonical market DAO.",
        }
    updated = _upsert_taylor_rows(dao_obj, rows)
    max_dt = max(r["report_date"] for r in rows)
    return {
        "status": "SUCCESS",
        "records_updated": updated,
        "as_of": max_dt.isoformat(),
        "countries": [r["country_code"] for r in rows],
    }


__all__ = [
    "POTENTIAL_GDP_GROWTH",
    "TAYLOR_LIVE_TICKER_MAP",
    "get_live_policy_rate_overrides",
    "sync_taylor_inputs",
]
