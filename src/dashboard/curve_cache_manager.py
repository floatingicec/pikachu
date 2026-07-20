"""
curve_cache_manager.py — Preload logic for Curve Browser.

Provides functions to check curve status, fetch today's data from Bloomberg,
load history for the dashboard, and read/config preload settings.
"""
import json
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy import text

from src.core.api_bloomberg import bdp, bulkref

logger = logging.getLogger(__name__)


REGISTRY_PATH = Path(__file__).resolve().parent.parent.parent / "config" / "curve_registry.json"


# ── Config ─────────────────────────────────────────────────────────────


def load_registry(registry_path: str | Path = REGISTRY_PATH) -> dict[str, Any]:
    """Load the full curve_registry.json. Returns {} on error."""
    try:
        with open(registry_path, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError, PermissionError) as e:
        logger.warning("Failed to load registry from %s: %s", registry_path, e)
        return {}


def save_registry(registry: dict[str, Any], registry_path: str | Path = REGISTRY_PATH) -> None:
    """Write back to curve_registry.json. Logs warning on failure."""
    try:
        with open(registry_path, "w", encoding="utf-8") as f:
            json.dump(registry, f, indent=4, ensure_ascii=False)
    except (PermissionError, OSError) as e:
        logger.warning("Failed to save registry to %s: %s", registry_path, e)


def get_preloaded_curves(registry: dict[str, Any]) -> list[tuple[str, dict, int]]:
    """
    Return list of (curve_key, entry, priority) for curves with preload=true.
    Sorted by refresh_priority (lower = first).
    """
    curves = registry.get("curves", {})
    result = []
    for key, entry in curves.items():
        if entry.get("preload") and entry.get("bbg_ticker"):
            priority = entry.get("refresh_priority") or 999
            result.append((key, entry, priority))
    result.sort(key=lambda x: x[2])
    return result


def toggle_preload(curve_key: str, new_state: bool,
                   registry_path: str | Path = REGISTRY_PATH) -> None:
    """Set preload flag for a curve in curve_registry.json."""
    registry = load_registry(registry_path)
    if not registry:
        return
    if curve_key in registry.get("curves", {}):
        registry["curves"][curve_key]["preload"] = new_state
        save_registry(registry, registry_path)
    else:
        logger.warning("toggle_preload: curve_key '%s' not found in registry", curve_key)


# ── Database queries ────────────────────────────────────────────────────


def check_curve_status(curve_key: str) -> dict[str, Any]:
    """
    Query curve_objects for cache status of one curve.

    Returns:
        {
            "curve_key": str,
            "has_today": bool,
            "days_cached": int,
            "max_date": date | None,
            "staleness_days": int  # days since last snapshot (-1 if never)
        }
    """
    from src.core.dao import get_dashboard_dao
    with get_dashboard_dao()._engine().connect() as conn:
        row = conn.execute(text("""
            SELECT MAX(as_of_date), COUNT(*)
            FROM curve_objects
            WHERE curve_key = :ck
        """), {"ck": curve_key}).fetchone()

    max_date: date | None = row[0]
    days_cached: int = row[1] or 0
    today = date.today()

    if max_date is None:
        return {"curve_key": curve_key, "has_today": False,
                "days_cached": 0, "max_date": None, "staleness_days": -1}

    has_today = max_date >= today
    staleness = (today - max_date).days if not has_today else 0
    return {"curve_key": curve_key, "has_today": has_today,
            "days_cached": days_cached, "max_date": max_date,
            "staleness_days": staleness}


def get_curve_history(curve_key: str, start_date: date, end_date: date) -> pd.DataFrame:
    """
    Return DataFrame of (as_of_date, tenor_rates) for a curve over a date range.
    Wrapped in st.cache_data by the caller.
    """
    query = text("""
        SELECT as_of_date, tenor_rates
        FROM curve_objects
        WHERE curve_key = :key
          AND as_of_date BETWEEN :start AND :end
        ORDER BY as_of_date
    """)
    from src.core.dao import get_dashboard_dao
    with get_dashboard_dao()._engine().connect() as conn:
        rows = conn.execute(query, {"key": curve_key,
                                    "start": start_date, "end": end_date}).fetchall()

    records = []
    for r in rows:
        tenor_data = json.loads(r[1]) if isinstance(r[1], str) else r[1]
        records.append({"as_of_date": r[0], "tenor_rates": tenor_data})
    return pd.DataFrame(records)


def get_monitor_data(registry_path: str | Path = REGISTRY_PATH) -> pd.DataFrame:
    """
    Return one row per curve: preload, days_cached, max_date, staleness.
    Combines curve_registry.json with a GROUP BY on curve_objects.
    """
    registry = load_registry(registry_path)
    curves = registry.get("curves", {})

    from src.core.dao import get_dashboard_dao
    with get_dashboard_dao()._engine().connect() as conn:
        rows = conn.execute(text("""
            SELECT curve_key, MAX(as_of_date) AS max_date, COUNT(*) AS cnt
            FROM curve_objects
            GROUP BY curve_key
        """)).fetchall()

    db_map = {r[0]: {"max_date": r[1], "days_cached": r[2]} for r in rows}
    today = date.today()
    records = []

    for ck, entry in curves.items():
        db_info = db_map.get(ck, {})
        max_d = db_info.get("max_date")
        dc = db_info.get("days_cached", 0)
        has_today = max_d is not None and max_d >= today
        staleness = (today - max_d).days if max_d and not has_today else 0
        records.append({
            "curve_key": ck,
            "currency": entry.get("currency", ""),
            "type": entry.get("type", ""),
            "preload": entry.get("preload", False),
            "has_bbg_ticker": bool(entry.get("bbg_ticker")),
            "days_cached": dc,
            "max_date": max_d,
            "staleness_days": staleness if not has_today else 0,
            "up_to_date": has_today,
        })

    return pd.DataFrame(records)


# ── Bloomberg fetch ──────────────────────────────────────────────────────


def _parse_bulkref_result(result: pd.DataFrame) -> dict[str, float] | None:
    """
    Parse Bloomberg bulkref DataFrame into {tenor: rate} dict.

    Handles two data formats returned by pdblp:
    - **Row format** (has 'name'/'value' columns with 'position' grouping):
        Each tenor point is a group of rows sharing the same 'position':
        name="Tenor"  → tenor label, name="Mid Yield" → rate
    - **Column format** (has 'Tenor' as a column plus a yield column like 'Mid Yield'):
        Direct columnar layout used by some Bloomberg data sets.

    Returns None if no valid tenors parsed.
    """
    if result is None or result.empty:
        return None

    columns = list(result.columns)
    tenors: dict[str, float] = {}

    # ── Row format (name/value/position columns) ──
    if "name" in columns and "value" in columns and "position" in columns:
        groups = result.groupby("position")
        for _pos, group in groups:
            tenor_label: str | None = None
            mid_rate: float | None = None
            for _, row in group.iterrows():
                row_name = str(row.get("name", "")).strip()
                if row_name == "Tenor":
                    tenor_label = str(row.get("value", "")).strip()
                elif "MID" in row_name.upper() and \
                     ("YIELD" in row_name.upper() or "RT" in row_name.upper()):
                    val = row.get("value")
                    if val is not None:
                        try:
                            mid_rate = float(val)
                        except (ValueError, TypeError):
                            pass
            if tenor_label and mid_rate is not None:
                tenors[tenor_label] = round(mid_rate, 6)
        return tenors if tenors else None

    # ── Column format (Tenor + yield column) ──
    rate_col: str | None = None
    for col in columns:
        col_upper = col.strip().upper()
        if "MID" in col_upper and ("YIELD" in col_upper or "RT" in col_upper or "RATE" in col_upper):
            rate_col = col
            break
    if rate_col is None:
        for col in columns:
            if col not in ("Tenor", "Tenor Ticker", "Ticker"):
                rate_col = col
                break
    if rate_col is None:
        return None

    for _, row in result.iterrows():
        label = str(row.get("Tenor", "")).strip()
        rate = row.get(rate_col)
        if label and rate is not None:
            try:
                tenors[label] = round(float(rate), 6)
            except (ValueError, TypeError):
                continue
    return tenors if tenors else None


def fetch_curve_by_bdp_tenors(entry: dict) -> dict[str, float] | None:
    """
    Fetch curve tenor points via individual BDP tickers.

    Reads ``tenor_ticker_fallback`` from the curve entry dict, fetches all
    tickers in a single ``bdp(tickers, "PX_LAST")`` call, and returns a
    ``{tenor_label: rate}`` dict.

    Returns None if no fallback is configured or if Bloomberg returns no data.
    """
    fallback = entry.get("tenor_ticker_fallback")
    if not fallback:
        return None

    tickers = list(fallback.values())
    try:
        result = bdp(tickers, "PX_LAST")
    except Exception as e:
        logger.warning("BDP tenor fallback bdp() failed: %s", e)
        return None

    if result is None or result.empty:
        return None

    tenors: dict[str, float] = {}
    for tenor_label, ticker in fallback.items():
        if ticker not in result.index:
            continue
        row = result.loc[ticker]
        # Single-field bdp returns a DataFrame; extract the scalar
        if hasattr(row, "iloc"):
            val = row.iloc[0]
        else:
            val = row
        if val is not None and not (isinstance(val, float) and pd.isna(val)):
            tenors[tenor_label] = round(float(val), 6)

    return tenors if tenors else None

def fetch_curve_tenor_tickers(bbg_ticker: str) -> dict[str, str] | None:
    """Fetch the live map of tenor -> ticker for a curve from Bloomberg."""
    return None

def refresh_curve_keys() -> None:
    import streamlit as st
    st.cache_data.clear()

def update_registry_entry(curve_key: str, entry: dict) -> None:
    registry = load_registry()
    if not registry:
        return
    if "curves" not in registry:
        registry["curves"] = {}
    registry["curves"][curve_key] = entry
    save_registry(registry)

def fetch_and_store_curve(curve_key: str, bbg_ticker: str,
                          curve_id: int | None = None,
                          currency: str = "",
                          curve_type: str = "",
                          entry: dict | None = None) -> bool:
    """
    Fetch today's curve via Bloomberg and INSERT into curve_objects.

    Tries two strategies in order:
    1. ``bulkref(bbg_ticker, "CURVE_TENOR_RATES")``
    2. If that returns no data and ``entry`` contains ``tenor_ticker_fallback``,
       fetch individual tenor tickers via ``bdp()``.

    Returns True on success, False on failure (Bloomberg down, etc.).
    On conflict (already inserted today), does ON DUPLICATE KEY UPDATE.
    """
    today = date.today()

    # Strategy 1: bulkref
    try:
        result = bulkref(bbg_ticker, "CURVE_TENOR_RATES")
    except Exception as e:
        logger.warning("Bloomberg bulkref failed for %s (%s): %s",
                       curve_key, bbg_ticker, e)
        result = pd.DataFrame()  # fall through to BDP

    tenors = _parse_bulkref_result(result)

    # Strategy 2: BDP tenor fallback
    if not tenors and entry:
        tenors = fetch_curve_by_bdp_tenors(entry)
        if tenors:
            logger.info("BDP tenor fallback succeeded for %s (%d tenors)",
                        curve_key, len(tenors))

    if not tenors:
        logger.warning("No valid tenor data for %s", curve_key)
        return False

    tenor_json = json.dumps(tenors)

    # curve_id column is NOT NULL; use 0 when not provided
    safe_cid = 0 if curve_id is None else curve_id

    from src.core.dao import get_dashboard_dao
    with get_dashboard_dao()._engine().connect() as conn:
        conn.execute(text("""
            INSERT INTO curve_objects
                (curve_key, currency, curve_type, as_of_date, source,
                 bbg_ticker, curve_id, tenor_rates, created_at, updated_at)
            VALUES
                (:ck, :ccy, :ctype, :dt, 'bloomberg_swap_curve',
                 :bbg, :cid, :tenors, NOW(), NOW())
            ON DUPLICATE KEY UPDATE
                tenor_rates = VALUES(tenor_rates),
                updated_at = NOW()
        """), {
            "ck": curve_key,
            "ccy": currency or "",
            "ctype": curve_type or "",
            "dt": today,
            "bbg": bbg_ticker,
            "cid": safe_cid,
            "tenors": tenor_json,
        })
        conn.commit()

    logger.info("Stored curve %s @ %s (%d tenors)", curve_key, today, len(tenors))
    return True


def preload_curves(registry_path: str | Path = REGISTRY_PATH,
                   parallel: bool = True) -> list[str]:
    """
    For each preload=true curve with a bbg_ticker:
    1. Check MAX(as_of_date)
    2. If today missing → bulkref → INSERT

    Returns list of curve_keys that were actually fetched.
    """
    registry = load_registry(registry_path)
    preloaded = get_preloaded_curves(registry)
    fetched: list[str] = []

    def _process_one(curve_key: str, entry: dict) -> str | None:
        try:
            status = check_curve_status(curve_key)
            if status["has_today"]:
                logger.debug("Curve %s is up to date (latest: %s)",
                             curve_key, status["max_date"])
                return None
            ok = fetch_and_store_curve(
                curve_key=curve_key,
                bbg_ticker=entry["bbg_ticker"],
                curve_id=entry.get("curve_id"),
                currency=entry.get("currency", ""),
                curve_type=entry.get("type", ""),
                entry=entry,
            )
            return curve_key if ok else None
        except Exception as e:
            logger.error("Preload failed for curve %s: %s", curve_key, e)
            return None

    if parallel:
        with ThreadPoolExecutor(max_workers=3) as pool:
            futures = {pool.submit(_process_one, k, e): k for k, e, _ in preloaded}
            for future in as_completed(futures):
                result = future.result()
                if result:
                    fetched.append(result)
    else:
        for curve_key, entry, _ in preloaded:
            result = _process_one(curve_key, entry)
            if result:
                fetched.append(result)

    return fetched
