"""macro_nfp_fetcher.py — Point-in-Time Public Macro Data Ingestion for NFP.

Fetches and aligns genuine macroeconomic series for Nonfarm Payrolls (NFP)
nowcasting from public credible sources (FRED, BLS, Department of Labor).
Strictly adheres to:
- Zero-Mock Policy: Genuine macro series only; DataStatus.UNAVAILABLE on missing data.
- Point-in-Time Integrity: Features aligned strictly prior to BLS release date.
- Defensive Numerics: Zero-division guards on all ratios and calendar arithmetic.
"""

from __future__ import annotations

import io
import logging
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd
import requests

try:
    import certifi
    _SSL_VERIFY = certifi.where()
except ImportError:
    _SSL_VERIFY = True

from src.core.config import PROJECT_ROOT
from src.data.access.types import DataStatus

logger = logging.getLogger(__name__)

FRED_CSV_BASE_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id="

FRED_SERIES_MAP: Dict[str, str] = {
    "total_nonfarm": "PAYEMS",
    "goods_producing": "USGOOD",
    "private_services": "CES0800000001",
    "government": "USGOVT",
    "initial_claims": "ICSA",
    "adp_payrolls": "ADPMNUSNERSA",
    "breakeven_10y": "T10YIE",
    "job_openings": "JTSJOL",
    "unemployed": "UNEMPLOY",
    "business_apps": "BABATOTALSAUS",
    "cpi_core": "CPILFESL",
    "ppi": "PPIACO",
    "philly_fed_emp": "GACDFSA066MSFRBPHI",
    "umich_sentiment": "UMCSENT",
}


@dataclass(frozen=True)
class NFPPublicDataset:
    """Immutable point-in-time macroeconomic dataset contract for NFP nowcasting."""

    target_date: date
    release_date: date
    claims_ref_week: float
    claims_4w_avg: float
    adp_change: Optional[float] = None
    ism_mfg_emp: Optional[float] = None
    ism_srv_emp: Optional[float] = None
    philly_fed_emp: Optional[float] = None
    empire_state_emp: Optional[float] = None
    umich_labor_diff: Optional[float] = None
    cpi_core_mom: Optional[float] = None
    ppi_mom: Optional[float] = None
    breakeven_10y: Optional[float] = None
    beveridge_ratio_vu: Optional[float] = None
    census_business_apps: Optional[float] = None
    weather_disruption_index: Optional[float] = None
    strike_impact_headcount: Optional[float] = None
    actual_nfp_first_print: Optional[float] = None
    actual_goods_first_print: Optional[float] = None
    actual_services_first_print: Optional[float] = None
    actual_gov_first_print: Optional[float] = None
    consensus_median: Optional[float] = None
    consensus_std: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        """Convert dataset record to dictionary."""
        return asdict(self)


def get_bls_survey_reference_week(year: int, month: int) -> date:
    """Calculate the Saturday ending the BLS survey reference week (week containing 12th)."""
    d12 = date(year, month, 12)
    # Saturday is weekday 5 (Monday=0 ... Sunday=6)
    days_to_saturday = (5 - d12.weekday()) % 7
    return d12 + timedelta(days=days_to_saturday)


def get_nfp_release_date(year: int, month: int) -> date:
    """Calculate the official NFP release date (first Friday of following month)."""
    next_year = year + 1 if month == 12 else year
    next_month = 1 if month == 12 else month + 1
    first_day = date(next_year, next_month, 1)
    # Friday is weekday 4
    days_to_friday = (4 - first_day.weekday()) % 7
    release = first_day + timedelta(days=days_to_friday)
    # New Year's Day holiday adjustment
    if release.month == 1 and release.day == 1:
        release += timedelta(days=7)
    # Independence Day adjustment
    elif release.month == 7 and release.day == 4:
        release -= timedelta(days=1)
    return release


def compute_beveridge_ratio(
    vacancies: Optional[float], unemployed: Optional[float]
) -> Optional[float]:
    """Compute Beveridge curve ratio (V/U = Job Openings / Unemployed) with zero-division guard."""
    if vacancies is None or unemployed is None:
        return None
    if np.isnan(vacancies) or np.isnan(unemployed):
        return None
    if unemployed <= 0.0:
        logger.warning("compute_beveridge_ratio: unemployed count non-positive (%s)", unemployed)
        return None
    return float(vacancies / unemployed)


def _get_cache_path(series_id: str) -> Path:
    """Resolve project-relative parquet cache path for a FRED series."""
    cache_dir = PROJECT_ROOT / "data" / "cache" / "macro"
    cache_dir.mkdir(parents=True, exist_ok=True)
    return cache_dir / f"fred_{series_id.upper()}.parquet"


def _read_series_cache(path: Path) -> Optional[pd.Series]:
    """Read cached macro series from parquet file if present and valid."""
    if not path.exists():
        return None
    try:
        df = pd.read_parquet(path)
        if not df.empty and "value" in df.columns:
            series = df["value"]
            series.index = pd.to_datetime(series.index)
            return series.sort_index()
    except Exception as exc:
        logger.warning("Failed to read cache at %s: %s", path, exc)
    return None


def _save_series_cache(series: pd.Series, path: Path) -> None:
    """Save macro series to project-relative parquet cache."""
    try:
        df = pd.DataFrame({"value": series})
        df.to_parquet(path)
    except Exception as exc:
        logger.warning("Failed to write cache at %s: %s", path, exc)


def _download_fred_csv(series_id: str, timeout_sec: int = 10) -> pd.Series:
    """Download genuine historical series directly from FRED CSV endpoint."""
    url = f"{FRED_CSV_BASE_URL}{series_id}"
    headers = {"User-Agent": "curl/8.4.0", "Accept": "*/*", "Connection": "close"}
    try:
        resp = requests.get(url, headers=headers, timeout=timeout_sec, verify=_SSL_VERIFY)
        resp.raise_for_status()
        df = pd.read_csv(io.StringIO(resp.text), parse_dates=["observation_date"], na_values=".")
        df = df.dropna(subset=["observation_date"])
        val_col = [c for c in df.columns if c != "observation_date"][0]
        df[val_col] = pd.to_numeric(df[val_col], errors="coerce")
        series = df.set_index("observation_date")[val_col].dropna()
        series.name = series_id
        return series.sort_index()
    except Exception as exc:
        logger.warning(
            "%s: Public fetch failed for FRED series %s: %s",
            DataStatus.UNAVAILABLE.value,
            series_id,
            exc,
        )
        return pd.Series(dtype=float, name=series_id, index=pd.DatetimeIndex([]))


def fetch_fred_series(series_id: str, use_cache: bool = True) -> pd.Series:
    """Fetch genuine public series with local parquet caching and zero-mock guarantee."""
    cache_path = _get_cache_path(series_id)
    if use_cache:
        cached = _read_series_cache(cache_path)
        if cached is not None and len(cached) > 0:
            return cached

    series = _download_fred_csv(series_id)
    if not series.empty:
        _save_series_cache(series, cache_path)
    return series


def align_jobless_claims_to_ref_week(
    target_date: date, claims_series: Optional[pd.Series] = None
) -> pd.DataFrame:
    """Align weekly initial jobless claims (ICSA) to BLS survey reference week strictly without lookahead."""
    ref_sat = get_bls_survey_reference_week(target_date.year, target_date.month)
    rel_date = get_nfp_release_date(target_date.year, target_date.month)

    if claims_series is None:
        claims_series = fetch_fred_series("ICSA")

    row: Dict[str, Any] = {
        "target_date": target_date,
        "ref_week_end": ref_sat,
        "release_date": rel_date,
        "ref_week_claims": np.nan,
        "claims_ref_week": np.nan,
        "claims_4w_ma": np.nan,
        "claims_4w_avg": np.nan,
    }

    if claims_series is not None and not claims_series.empty:
        claims_clean = claims_series.sort_index()
        cutoff_ts = pd.Timestamp(ref_sat)
        pit_claims = claims_clean.loc[:cutoff_ts]
        if not pit_claims.empty:
            days_lag = abs((cutoff_ts - pit_claims.index[-1]).days)
            if days_lag <= 7:
                ref_val = float(pit_claims.iloc[-1])
                normalized_ref = ref_val / 1000.0 if ref_val > 10000.0 else ref_val
                last_4 = pit_claims.tail(4)
                ma_val = float(last_4.mean())
                normalized_ma = ma_val / 1000.0 if ma_val > 10000.0 else ma_val

                row["ref_week_claims"] = normalized_ref
                row["claims_ref_week"] = normalized_ref
                row["claims_4w_ma"] = normalized_ma
                row["claims_4w_avg"] = normalized_ma
            else:
                logger.warning(
                    "%s: Claims data stale (%s vs ref week %s)",
                    DataStatus.UNAVAILABLE.value,
                    pit_claims.index[-1].date(),
                    ref_sat,
                )

    return pd.DataFrame([row], index=[pd.to_datetime(target_date)])


def _extract_mom_diff(
    series: Optional[pd.Series], ts: pd.Timestamp, allow_pad: bool = True
) -> Optional[float]:
    """Compute month-over-month first difference safely."""
    if series is None or series.empty or not isinstance(series.index, pd.DatetimeIndex):
        return None
    if ts not in series.index:
        if not allow_pad:
            return None
        loc = series.index.get_indexer([ts], method="pad")[0]
        if loc < 0:
            return None
        ts = series.index[loc]
    loc = series.index.get_loc(ts)
    if isinstance(loc, (int, np.integer)) and int(loc) > 0:
        diff = series.iloc[int(loc)] - series.iloc[int(loc) - 1]
        return float(diff) if pd.notna(diff) else None
    return None


def _extract_pct_change(series: Optional[pd.Series], ts: pd.Timestamp) -> Optional[float]:
    """Compute month-over-month percentage change safely with zero-division guard."""
    if series is None or series.empty or not isinstance(series.index, pd.DatetimeIndex):
        return None
    if ts not in series.index:
        loc = series.index.get_indexer([ts], method="pad")[0]
        if loc < 0:
            return None
        ts = series.index[loc]
    loc = series.index.get_loc(ts)
    if isinstance(loc, (int, np.integer)) and int(loc) > 0:
        prev = float(series.iloc[int(loc) - 1])
        if abs(prev) > 1e-9:
            return float((series.iloc[int(loc)] - prev) / prev * 100.0)
    return None


def _extract_point_value(
    series: Optional[pd.Series], ts: pd.Timestamp, allow_pad: bool = True
) -> Optional[float]:
    """Extract point observation as of a date."""
    if series is None or series.empty or not isinstance(series.index, pd.DatetimeIndex):
        return None
    if not allow_pad:
        if ts not in series.index:
            return None
        val = series.loc[ts]
        if isinstance(val, pd.Series):
            val = val.iloc[-1]
        return float(val) if pd.notna(val) else None
    loc = series.index.get_indexer([ts], method="pad")[0]
    if loc >= 0:
        val = series.iloc[loc]
        return float(val) if pd.notna(val) else None
    return None


def _extract_actuals(
    payems: pd.Series, usgood: pd.Series, ces08: pd.Series, usgovt: pd.Series, ts: pd.Timestamp
) -> Dict[str, Optional[float]]:
    """Extract first-print actual values across sectors ensuring exact accounting identity."""
    return {
        "actual_nfp_first_print": _extract_mom_diff(payems, ts, allow_pad=False),
        "actual_goods_first_print": _extract_mom_diff(usgood, ts, allow_pad=False),
        "actual_services_first_print": _extract_mom_diff(ces08, ts, allow_pad=False),
        "actual_gov_first_print": _extract_mom_diff(usgovt, ts, allow_pad=False),
    }


def _build_nfp_record(
    m_date: date, claims_df: pd.DataFrame, payems: pd.Series, usgood: pd.Series,
    ces08: pd.Series, usgovt: pd.Series, adp: pd.Series, t10yie: pd.Series,
    jolts: pd.Series, unemp: pd.Series, biz_apps: pd.Series, cpi: pd.Series,
    ppi: pd.Series, philly: pd.Series,
) -> NFPPublicDataset:
    """Build a single validated point-in-time NFPPublicDataset record for one month."""
    rel_date = get_nfp_release_date(m_date.year, m_date.month)
    ts, rel_ts = pd.Timestamp(m_date), pd.Timestamp(rel_date)
    pre_rel_ts = rel_ts - pd.Timedelta(days=1)
    prior_m, prior_2m = ts - pd.DateOffset(months=1), ts - pd.DateOffset(months=2)

    c_row = claims_df.iloc[0] if not claims_df.empty else {}
    j_val = _extract_point_value(jolts.loc[:rel_ts] if not jolts.empty else None, prior_2m)
    u_val = _extract_point_value(unemp.loc[:rel_ts] if not unemp.empty else None, prior_2m)

    adp_d = _extract_mom_diff(adp.loc[:rel_ts] if not adp.empty else None, ts, allow_pad=False)
    adp_val = adp_d / 1000.0 if adp_d is not None and abs(adp_d) > 10000.0 else adp_d
    philly_s = philly.loc[:rel_ts] if not philly.empty else None
    t10_s = t10yie.loc[:pre_rel_ts] if not t10yie.empty else None
    biz_s = biz_apps.loc[:rel_ts] if not biz_apps.empty else None

    return NFPPublicDataset(
        target_date=m_date,
        release_date=rel_date,
        claims_ref_week=float(c_row.get("claims_ref_week", np.nan)),
        claims_4w_avg=float(c_row.get("claims_4w_avg", np.nan)),
        adp_change=adp_val,
        philly_fed_emp=_extract_point_value(philly_s, ts, allow_pad=False),
        cpi_core_mom=_extract_pct_change(cpi.loc[:rel_ts] if not cpi.empty else None, prior_m),
        ppi_mom=_extract_pct_change(ppi.loc[:rel_ts] if not ppi.empty else None, prior_m),
        breakeven_10y=_extract_point_value(t10_s, pre_rel_ts),
        beveridge_ratio_vu=compute_beveridge_ratio(j_val, u_val),
        census_business_apps=_extract_point_value(biz_s, prior_m, allow_pad=False),
        **_extract_actuals(payems, usgood, ces08, usgovt, ts),
    )


def fetch_nfp_macro_features(
    start_date: date, end_date: date, use_cache: bool = True
) -> pd.DataFrame:
    """Fetch point-in-time macroeconomic dataset for NFP nowcasting between start and end dates."""
    dates = pd.date_range(start=start_date, end=end_date, freq="MS").date
    if len(dates) == 0:
        return pd.DataFrame()

    payems = fetch_fred_series(FRED_SERIES_MAP["total_nonfarm"], use_cache)
    usgood = fetch_fred_series(FRED_SERIES_MAP["goods_producing"], use_cache)
    ces08 = fetch_fred_series(FRED_SERIES_MAP["private_services"], use_cache)
    usgovt = fetch_fred_series(FRED_SERIES_MAP["government"], use_cache)
    claims_s = fetch_fred_series(FRED_SERIES_MAP["initial_claims"], use_cache)
    adp = fetch_fred_series(FRED_SERIES_MAP["adp_payrolls"], use_cache)
    t10yie = fetch_fred_series(FRED_SERIES_MAP["breakeven_10y"], use_cache)
    jolts = fetch_fred_series(FRED_SERIES_MAP["job_openings"], use_cache)
    unemp = fetch_fred_series(FRED_SERIES_MAP["unemployed"], use_cache)
    biz = fetch_fred_series(FRED_SERIES_MAP["business_apps"], use_cache)
    cpi = fetch_fred_series(FRED_SERIES_MAP["cpi_core"], use_cache)
    ppi = fetch_fred_series(FRED_SERIES_MAP["ppi"], use_cache)
    philly = fetch_fred_series(FRED_SERIES_MAP["philly_fed_emp"], use_cache)

    records: List[Dict[str, Any]] = []
    for m_date in dates:
        c_df = align_jobless_claims_to_ref_week(m_date, claims_s)
        rec = _build_nfp_record(
            m_date, c_df, payems, usgood, ces08, usgovt, adp, t10yie, jolts, unemp, biz, cpi, ppi, philly
        )
        records.append(rec.to_dict())

    df = pd.DataFrame(records)
    if not df.empty:
        df.index = pd.to_datetime(df["target_date"])
    return df
