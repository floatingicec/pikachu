"""Public central bank and FRED rate feed clients for APAC fixing benchmarks."""

from __future__ import annotations

import datetime
import io
import logging
from typing import Any, Dict, List, Mapping, Optional, Sequence
import os

import pandas as pd
import requests

logger = logging.getLogger(__name__)

_USER_AGENT = "APACRatesFixingPredictor/1.0"
HKMA_LIQUIDITY_URL = (
    "https://api.hkma.gov.hk/public/market-data-and-statistics/"
    "daily-monetary-statistics/daily-figures-interbank-liquidity"
)
MAS_SEARCH_URL = "https://eservices.mas.gov.sg/api/action/datastore/search.json"
MAS_SORA_RESOURCE_ID = "9a0bf149-308c-4bd2-832d-76c8e6cb47ed"
FRED_CSV_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv"
BOT_THOR_URL = "https://gateway.api.bot.or.th/Stat-InterbankTransactionRate/v2/INTRBNK_TXN_RATE"
BOT_POLICY_URL = "https://gateway.api.bot.or.th/PolicyRate/v3/policy_rate"

_OPEN_CIRCUITS: Dict[str, str] = {}


def _to_float(val: Any) -> Optional[float]:
    """Convert raw API string or number to float, returning None if missing."""
    if val is None:
        return None
    if isinstance(val, str):
        stripped = val.strip()
        if not stripped or stripped in {".", "N/A", "NA", "null", "-"}:
            return None
        val = stripped
    try:
        out = float(val)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(out) else out


def _finalize_date_df(rows: List[Dict[str, Any]]) -> pd.DataFrame:
    """Normalize parsed records into a sorted, deduplicated DatetimeIndex frame."""
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    df["date"] = pd.to_datetime(df["date"], errors="coerce").dt.normalize()
    df = df.dropna(subset=["date"])
    if df.empty:
        return pd.DataFrame()
    df = df.sort_values("date").drop_duplicates(subset=["date"], keep="last")
    return df.set_index("date")


def _filter_date_range(
    df: pd.DataFrame, start_date: datetime.date, end_date: datetime.date
) -> pd.DataFrame:
    """Slice a DatetimeIndex DataFrame to [start_date, end_date] inclusive."""
    if df.empty:
        return df
    s_ts, e_ts = pd.Timestamp(start_date), pd.Timestamp(end_date)
    return df.loc[(df.index >= s_ts) & (df.index <= e_ts)].copy()


def _http_get(
    url: str,
    params: Optional[Dict[str, Any]],
    headers: Optional[Dict[str, str]],
    timeout: float,
    source_name: str,
) -> Optional[requests.Response]:
    """Execute a single retry-free HTTP GET with timeout and circuit-breaker logging."""
    req_headers = {"User-Agent": _USER_AGENT}
    if headers:
        req_headers.update(headers)
    try:
        resp = requests.get(url, params=params, headers=req_headers, timeout=timeout)
    except Exception as exc:
        if _OPEN_CIRCUITS.get(source_name) != str(exc):
            _OPEN_CIRCUITS[source_name] = str(exc)
            logger.warning("%s feed request failed: %s", source_name, exc)
        return None
    if resp.status_code != 200:
        msg = f"HTTP {resp.status_code}"
        if _OPEN_CIRCUITS.get(source_name) != msg:
            _OPEN_CIRCUITS[source_name] = msg
            logger.warning("%s feed returned %s", source_name, msg)
        return None
    _OPEN_CIRCUITS.pop(source_name, None)
    return resp


def _get_json_payload(
    url: str,
    params: Optional[Dict[str, Any]],
    headers: Optional[Dict[str, str]],
    timeout: float,
    source_name: str,
) -> Optional[Dict[str, Any]]:
    """Fetch and decode JSON response without retries."""
    resp = _http_get(url, params, headers, timeout, source_name)
    if resp is None:
        return None
    try:
        payload = resp.json()
    except Exception as exc:
        logger.warning("%s returned invalid JSON: %s", source_name, exc)
        return None
    return payload if isinstance(payload, dict) else None


def parse_hkma_records(records: Sequence[Mapping[str, Any]]) -> pd.DataFrame:
    """Parse HKMA daily interbank liquidity records, scaling HK$ mn balances to HK$ bn."""
    rows: List[Dict[str, Any]] = []
    for rec in records:
        dt_val = rec.get("end_of_date")
        if not dt_val:
            continue
        row: Dict[str, Any] = {"date": dt_val}
        for key in ("hibor_overnight", "hibor_fixing_1m", "disc_win_base_rate", "cu_weakside", "cu_strongside"):
            num = _to_float(rec.get(key))
            if num is not None:
                row[key] = num
        close_mn = _to_float(rec.get("closing_balance"))
        if close_mn is not None:
            close_bn = close_mn / 1000.0
            row["closing_balance"] = close_bn
            row["liquidity_metric"] = close_bn
        open_mn = _to_float(rec.get("opening_balance"))
        if open_mn is not None:
            row["opening_balance"] = open_mn / 1000.0
        rows.append(row)
    return _finalize_date_df(rows)


def fetch_hkma_daily_liquidity(
    start_date: datetime.date,
    end_date: datetime.date,
    timeout: float = 15.0,
) -> pd.DataFrame:
    """Fetch HKMA daily HIBOR and aggregate balance history with pagination."""
    all_records: List[Mapping[str, Any]] = []
    page_size = 1000
    for page in range(50):
        params = {
            "pagesize": page_size,
            "offset": page * page_size,
            "choose": "end_of_date",
            "from": start_date.isoformat(),
            "to": end_date.isoformat(),
        }
        payload = _get_json_payload(HKMA_LIQUIDITY_URL, params, None, timeout, "HKMA")
        if payload is None:
            break
        recs = (payload.get("result") or {}).get("records", [])
        if not isinstance(recs, list) or not recs:
            break
        all_records.extend(recs)
        if len(recs) < page_size:
            break
    return _filter_date_range(parse_hkma_records(all_records), start_date, end_date)


def parse_mas_records(records: Sequence[Mapping[str, Any]]) -> pd.DataFrame:
    """Parse MAS SORA datastore records into canonical daily DataFrame."""
    rows: List[Dict[str, Any]] = []
    for rec in records:
        dt_val = rec.get("end_of_day")
        if not dt_val:
            continue
        row: Dict[str, Any] = {"date": dt_val}
        sora_val = _to_float(rec.get("sora"))
        if sora_val is not None:
            row["sora"] = sora_val
            row["fixing"] = sora_val
        for key in ("comp_sora_1m", "comp_sora_3m", "mas_bill_4w"):
            num = _to_float(rec.get(key))
            if num is not None:
                row[key] = num
        rows.append(row)
    return _finalize_date_df(rows)


def fetch_mas_sora_history(
    start_date: datetime.date,
    end_date: datetime.date,
    timeout: float = 15.0,
) -> pd.DataFrame:
    """Fetch paginated MAS SORA history from Data.gov/MAS datastore API."""
    all_records: List[Mapping[str, Any]] = []
    limit = 1000
    for page in range(50):
        params = {
            "resource_id": MAS_SORA_RESOURCE_ID,
            "limit": limit,
            "offset": page * limit,
            "sort": "end_of_day desc",
        }
        payload = _get_json_payload(MAS_SEARCH_URL, params, None, timeout, "MAS")
        if payload is None:
            break
        recs = (payload.get("result") or {}).get("records", [])
        if not isinstance(recs, list) or not recs:
            break
        all_records.extend(recs)
        dates = [pd.to_datetime(r.get("end_of_day"), errors="coerce") for r in recs]
        valid_dates = [d.date() for d in dates if pd.notna(d)]
        if len(recs) < limit or (valid_dates and min(valid_dates) < start_date):
            break
    return _filter_date_range(parse_mas_records(all_records), start_date, end_date)


def parse_fred_csv(csv_text: str, series_id: str) -> pd.DataFrame:
    """Parse FRED CSV text (e.g. SOFR or EFFR) into a DatetimeIndex DataFrame."""
    if not csv_text or "," not in csv_text:
        return pd.DataFrame()
    try:
        raw = pd.read_csv(io.StringIO(csv_text))
    except Exception as exc:
        logger.warning("Failed parsing FRED CSV for %s: %s", series_id, exc)
        return pd.DataFrame()
    if raw.empty or len(raw.columns) < 2:
        return pd.DataFrame()
    date_col = raw.columns[0]
    val_col = series_id if series_id in raw.columns else raw.columns[1]
    out_col = series_id.strip().lower() or "value"
    df = pd.DataFrame(
        {
            "date": pd.to_datetime(raw[date_col], errors="coerce").dt.normalize(),
            out_col: pd.to_numeric(raw[val_col], errors="coerce"),
        }
    ).dropna()
    if df.empty:
        return pd.DataFrame()
    return df.sort_values("date").drop_duplicates(subset=["date"], keep="last").set_index("date")


def fetch_fred_rate_csv(
    series_id: str,
    start_date: datetime.date,
    end_date: datetime.date,
    timeout: float = 15.0,
) -> pd.DataFrame:
    """Fetch keyless FRED CSV rate series (e.g. SOFR, EFFR) and filter date range."""
    resp = _http_get(FRED_CSV_URL, {"id": series_id}, None, timeout, f"FRED:{series_id}")
    if resp is None:
        return pd.DataFrame()
    return _filter_date_range(parse_fred_csv(resp.text, series_id), start_date, end_date)


def _extract_bot_detail(payload: Optional[Dict[str, Any]]) -> List[Mapping[str, Any]]:
    """Extract data_detail list from BOT gateway JSON response."""
    if not payload:
        return []
    detail = ((payload.get("result") or {}).get("data") or {}).get("data_detail", [])
    return detail if isinstance(detail, list) else []


def parse_bot_records(
    rate_records: Sequence[Mapping[str, Any]],
    policy_records: Sequence[Mapping[str, Any]] = (),
) -> pd.DataFrame:
    """Parse Bank of Thailand THOR and policy rate records into canonical columns."""
    rows: Dict[str, Dict[str, Any]] = {}
    for rec in rate_records:
        dt_val = rec.get("period") or rec.get("date")
        if not dt_val:
            continue
        entry = rows.setdefault(str(dt_val), {"date": dt_val})
        for field in ("thor", "rate", "avg_rate", "overnight_rate", "value"):
            num = _to_float(rec.get(field))
            if num is not None:
                entry["fixing"] = num
                break
        for v_field in ("vol", "volume", "txn_vol", "turnover"):
            vol = _to_float(rec.get(v_field))
            if vol is not None:
                entry["liquidity_metric"] = vol / 1000.0 if vol > 1000.0 else vol
                break
    for rec in policy_records:
        dt_val = rec.get("period") or rec.get("date")
        if not dt_val:
            continue
        entry = rows.setdefault(str(dt_val), {"date": dt_val})
        for p_field in ("policy_rate", "rate", "value"):
            num = _to_float(rec.get(p_field))
            if num is not None:
                entry["policy_rate"] = num
                break
    return _finalize_date_df(list(rows.values()))


def fetch_bot_thor_history(
    start_date: datetime.date,
    end_date: datetime.date,
    api_key: Optional[str] = None,
    timeout: float = 15.0,
) -> pd.DataFrame:
    """Fetch Bank of Thailand THOR and policy rate history using BOT_API_KEY."""
    key = api_key or os.getenv("BOT_API_KEY")
    if not key:
        logger.warning("BOT_API_KEY not configured; skipping BOT THOR public feed.")
        return pd.DataFrame()
    headers = {"Authorization": key, "Accept": "application/json"}
    params = {"start_period": start_date.isoformat(), "end_period": end_date.isoformat()}
    rate_payload = _get_json_payload(BOT_THOR_URL, params, headers, timeout, "BOT_THOR")
    pol_payload = _get_json_payload(BOT_POLICY_URL, params, headers, timeout, "BOT_POLICY")
    df = parse_bot_records(_extract_bot_detail(rate_payload), _extract_bot_detail(pol_payload))
    return _filter_date_range(df, start_date, end_date)
