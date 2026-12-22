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
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import numpy as np
import pandas as pd
import requests

def _resolve_ssl_verify() -> str | bool:
    """Resolve strictly verified TLS CA bundle, honoring standard CA env vars before certifi."""
    for env_key in ("REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE", "SSL_CERT_FILE"):
        ca_path = os.environ.get(env_key, "").strip()
        if ca_path and Path(ca_path).is_file():
            return ca_path
    try:
        import certifi
        return certifi.where()
    except ImportError:
        return True


_SSL_VERIFY = _resolve_ssl_verify()

from src.core.config import PROJECT_ROOT
from src.data.access.types import DataStatus

logger = logging.getLogger(__name__)

FRED_CSV_BASE_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id="
ALFRED_CSV_BASE_URL = "https://alfred.stlouisfed.org/graph/alfredgraph.csv?id="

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


def _get_alfred_cache_path(series_id: str) -> Path:
    """Resolve project-relative parquet cache path for ALFRED first-print MoM diffs."""
    cache_dir = PROJECT_ROOT / "data" / "cache" / "macro"
    cache_dir.mkdir(parents=True, exist_ok=True)
    return cache_dir / f"alfred_{series_id.upper()}_first_prints.parquet"


def _scale_adp_series_to_thousands(adp: pd.Series) -> pd.Series:
    """Normalize raw ADPMNUSNERSA levels from persons to thousands using series-level magnitude."""
    if adp is None or adp.empty:
        return pd.Series(dtype=float)
    num = pd.to_numeric(adp, errors="coerce").dropna().sort_index()
    if num.empty:
        return num
    if float(num.abs().median()) > 1e5:
        return num / 1000.0
    return num


def compute_causal_seasonal_adjusted_diff(
    series: Optional[pd.Series], min_month_obs: int = 2
) -> pd.Series:
    """Compute MoM diff in thousands with strictly causal expanding month-of-year seasonal adjustment."""
    if series is None or series.empty or not isinstance(series.index, pd.DatetimeIndex):
        return pd.Series(dtype=float)
    scaled = _scale_adp_series_to_thousands(series)
    diffs = scaled.diff().dropna()
    if diffs.empty:
        return diffs

    sa_vals = np.empty(len(diffs), dtype=float)
    months = diffs.index.month.to_numpy()
    raw_arr = diffs.to_numpy(dtype=float)
    for idx in range(len(raw_arr)):
        if idx < min_month_obs:
            sa_vals[idx] = raw_arr[idx]
            continue
        prior_vals = raw_arr[:idx]
        same_m = prior_vals[months[:idx] == months[idx]]
        if len(same_m) >= min_month_obs:
            sa_vals[idx] = raw_arr[idx] - (float(np.mean(same_m)) - float(np.mean(prior_vals)))
        else:
            sa_vals[idx] = raw_arr[idx]
    return pd.Series(sa_vals, index=diffs.index, name=series.name)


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


def _download_fred_csv(series_id: str, timeout_sec: int = 20) -> pd.Series:
    """Download genuine historical series directly from FRED CSV endpoint."""
    url = f"{FRED_CSV_BASE_URL}{series_id}"
    headers = {"User-Agent": "curl/8.4.0", "Accept": "*/*", "Connection": "close"}
    try:
        resp = requests.get(url, headers=headers, timeout=timeout_sec, verify=_resolve_ssl_verify())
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


def _load_dao_fred_series(series_id: str) -> pd.Series:
    """Query governed ``unified_dao.free.fred_history`` before falling back to local cache/HTTP."""
    try:
        from src.data import unified_dao
        res = unified_dao.free.fred_history(series_id=series_id, limit=25_000)
        frame = getattr(res, "data", res)
        if isinstance(frame, pd.DataFrame) and not frame.empty:
            dt_col = "report_date" if "report_date" in frame.columns else ("date" if "date" in frame.columns else None)
            val_col = "value" if "value" in frame.columns else frame.columns[-1]
            if dt_col is not None:
                s = pd.Series(
                    pd.to_numeric(frame[val_col], errors="coerce").values,
                    index=pd.to_datetime(frame[dt_col], errors="coerce"),
                    name=series_id,
                ).dropna()
            else:
                s = pd.to_numeric(frame[val_col], errors="coerce").dropna()
                s.index = pd.to_datetime(s.index, errors="coerce")
                s.name = series_id
            if not s.empty:
                return s.sort_index()
    except Exception as exc:
        logger.debug("DAO free.fred_history(%s) unavailable: %s", series_id, exc)
    return pd.Series(dtype=float, name=series_id)


def fetch_fred_series(series_id: str, use_cache: bool = True) -> pd.Series:
    """Fetch genuine public series via governed DAO FRED store first, then local parquet/HTTP."""
    if use_cache:
        dao_series = _load_dao_fred_series(series_id)
        if not dao_series.empty:
            return dao_series
    cache_path = _get_cache_path(series_id)
    if use_cache:
        cached = _read_series_cache(cache_path)
        if cached is not None and len(cached) > 0:
            return cached

    series = _download_fred_csv(series_id, timeout_sec=20)
    if not series.empty:
        _save_series_cache(series, cache_path)
        return series

    # Graceful LKG fallback when live FRED download fails during an on-demand refresh
    if not use_cache:
        lkg = _read_series_cache(cache_path)
        if lkg is not None and len(lkg) > 0:
            logger.warning(
                "Live FRED refresh failed for %s; falling back to LKG parquet cache (%d obs).",
                series_id,
                len(lkg),
            )
            return lkg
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


def _download_alfred_vintage_diff(
    series_id: str, m_date: date, timeout_sec: int = 8
) -> Optional[float]:
    """Download single ALFRED release-date vintage and extract exact unrevised MoM diff."""
    rel_date = get_nfp_release_date(m_date.year, m_date.month)
    url = f"{ALFRED_CSV_BASE_URL}{series_id}&vintage_date={rel_date.isoformat()}"
    headers = {"User-Agent": "curl/8.4.0", "Accept": "*/*", "Connection": "close"}
    try:
        resp = requests.get(url, headers=headers, timeout=timeout_sec, verify=_resolve_ssl_verify())
        resp.raise_for_status()
        df = pd.read_csv(io.StringIO(resp.text), parse_dates=["observation_date"], na_values=".")
        val_col = [c for c in df.columns if c != "observation_date"][0]
        df[val_col] = pd.to_numeric(df[val_col], errors="coerce")
        s = df.dropna(subset=["observation_date", val_col]).set_index("observation_date")[val_col].sort_index()
        return _extract_mom_diff(s, pd.Timestamp(m_date), allow_pad=False)
    except Exception as exc:
        logger.warning("ALFRED vintage fetch failed for %s (%s): %s", series_id, m_date, exc)
        return None


def fetch_alfred_first_prints(
    series_id: str, target_dates: Sequence[date], use_cache: bool = True
) -> pd.Series:
    """Fetch unrevised first-print MoM payroll changes from ALFRED with parquet caching."""
    cache_path = _get_alfred_cache_path(series_id)
    cached = _read_series_cache(cache_path) if use_cache else None
    out: Dict[pd.Timestamp, float] = (
        {pd.Timestamp(k): float(v) for k, v in cached.dropna().items()}
        if cached is not None
        else {}
    )
    today = date.today()
    missing = [
        d for d in target_dates
        if pd.Timestamp(d) not in out and get_nfp_release_date(d.year, d.month) <= today
    ]
    if missing:
        with ThreadPoolExecutor(max_workers=6) as pool:
            fetched = list(pool.map(lambda d: _download_alfred_vintage_diff(series_id, d), missing))
        updated = False
        for d, val in zip(missing, fetched):
            if val is not None:
                out[pd.Timestamp(d)] = float(val)
                updated = True
        if updated and out:
            _save_series_cache(pd.Series(out).sort_index(), cache_path)
    if not out:
        return pd.Series(dtype=float, index=pd.DatetimeIndex([]), name=series_id)
    return pd.Series(out, name=series_id).sort_index()


def _extract_actuals(
    payems: pd.Series,
    usgood: pd.Series,
    ces08: pd.Series,
    usgovt: pd.Series,
    ts: pd.Timestamp,
    is_diff_series: bool = False,
) -> Dict[str, Optional[float]]:
    """Extract first-print actual values across sectors ensuring exact accounting identity."""
    extractor = (
        (lambda s: _extract_point_value(s, ts, allow_pad=False))
        if is_diff_series
        else (lambda s: _extract_mom_diff(s, ts, allow_pad=False))
    )
    return {
        "actual_nfp_first_print": extractor(payems),
        "actual_goods_first_print": extractor(usgood),
        "actual_services_first_print": extractor(ces08),
        "actual_gov_first_print": extractor(usgovt),
    }


def _build_nfp_record(
    m_date: date, claims_df: pd.DataFrame, payems: pd.Series, usgood: pd.Series,
    ces08: pd.Series, usgovt: pd.Series, adp_sa: pd.Series, t10yie: pd.Series,
    jolts: pd.Series, unemp: pd.Series, biz_apps: pd.Series, cpi: pd.Series,
    ppi: pd.Series, philly: pd.Series, actuals_are_diffs: bool = False,
) -> NFPPublicDataset:
    """Build a single validated point-in-time NFPPublicDataset record for one month."""
    rel_date = get_nfp_release_date(m_date.year, m_date.month)
    ts, rel_ts = pd.Timestamp(m_date), pd.Timestamp(rel_date)
    pre_rel_ts = rel_ts - pd.Timedelta(days=1)
    prior_m, prior_2m = ts - pd.DateOffset(months=1), ts - pd.DateOffset(months=2)

    c_row = claims_df.iloc[0] if not claims_df.empty else {}
    j_val = _extract_point_value(jolts.loc[:rel_ts] if not jolts.empty else None, prior_2m)
    u_val = _extract_point_value(unemp.loc[:rel_ts] if not unemp.empty else None, prior_2m)

    adp_s = adp_sa.loc[:rel_ts] if not adp_sa.empty else None
    adp_val = _extract_point_value(adp_s, ts, allow_pad=False)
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
        **_extract_actuals(payems, usgood, ces08, usgovt, ts, is_diff_series=actuals_are_diffs),
    )


def _fetch_all_raw_series(use_cache: bool) -> Dict[str, pd.Series]:
    """Fetch core FRED series concurrently using a bounded thread pool."""
    keys = (
        "total_nonfarm", "goods_producing", "private_services", "government",
        "initial_claims", "adp_payrolls", "breakeven_10y", "job_openings",
        "unemployed", "business_apps", "cpi_core", "ppi", "philly_fed_emp",
    )
    with ThreadPoolExecutor(max_workers=6) as pool:
        return dict(zip(keys, pool.map(lambda k: fetch_fred_series(FRED_SERIES_MAP[k], use_cache), keys)))


def fetch_nfp_macro_features(
    start_date: date,
    end_date: date,
    use_cache: bool = True,
    use_first_print_vintages: bool = False,
) -> pd.DataFrame:
    """Fetch point-in-time macroeconomic dataset for NFP nowcasting between start and end dates."""
    dates = pd.date_range(start=start_date, end=end_date, freq="MS").date
    if len(dates) == 0:
        return pd.DataFrame()

    fetched = _fetch_all_raw_series(use_cache)
    if use_first_print_vintages:
        payems = fetch_alfred_first_prints(FRED_SERIES_MAP["total_nonfarm"], dates, use_cache=use_cache)
        usgood = fetch_alfred_first_prints(FRED_SERIES_MAP["goods_producing"], dates, use_cache=use_cache)
        ces08 = fetch_alfred_first_prints(FRED_SERIES_MAP["private_services"], dates, use_cache=use_cache)
        usgovt = fetch_alfred_first_prints(FRED_SERIES_MAP["government"], dates, use_cache=use_cache)
    else:
        payems, usgood = fetched["total_nonfarm"], fetched["goods_producing"]
        ces08, usgovt = fetched["private_services"], fetched["government"]

    adp_sa = compute_causal_seasonal_adjusted_diff(fetched["adp_payrolls"])
    records: List[Dict[str, Any]] = []
    for m_date in dates:
        c_df = align_jobless_claims_to_ref_week(m_date, fetched["initial_claims"])
        rec = _build_nfp_record(
            m_date, c_df, payems, usgood, ces08, usgovt, adp_sa,
            fetched["breakeven_10y"], fetched["job_openings"], fetched["unemployed"],
            fetched["business_apps"], fetched["cpi_core"], fetched["ppi"],
            fetched["philly_fed_emp"], actuals_are_diffs=use_first_print_vintages,
        )
        records.append(rec.to_dict())

    df = pd.DataFrame(records)
    if not df.empty:
        df.index = pd.to_datetime(df["target_date"])
    return df
