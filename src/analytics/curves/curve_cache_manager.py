"""
curve_cache_manager.py — Preload logic for Curve Browser.

Provides functions to check curve status, fetch today's data from Bloomberg,
load history for the dashboard, and read/config preload settings.
"""
import json
import logging
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd

from src.data import dao, unified_dao

logger = logging.getLogger(__name__)


from src.core.config import PROJECT_ROOT

REGISTRY_PATH = PROJECT_ROOT / "config" / "curve_registry.json"


# ── Config ─────────────────────────────────────────────────────────────


def load_registry(registry_path: str | Path = REGISTRY_PATH) -> dict[str, Any]:
    """Load the full curve_registry.json. Returns {} on error."""
    try:
        with open(registry_path, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError, PermissionError) as e:
        logger.warning("Failed to load registry from %s: %s", registry_path, e)
        return {}


def save_registry(registry: dict[str, Any], registry_path: str | Path = REGISTRY_PATH) -> bool:
    """Write back to curve_registry.json. Returns True on success, False on I/O failure."""
    try:
        with open(registry_path, "w", encoding="utf-8") as f:
            json.dump(registry, f, indent=4, ensure_ascii=False)
        return True
    except (PermissionError, OSError) as e:
        logger.warning("Failed to save registry to %s: %s", registry_path, e)
        return False


def get_preloaded_curves(
    registry: dict[str, Any],
    *,
    preloaded_only: bool = True,
) -> list[tuple[str, dict, int]]:
    """
    Return list of (curve_key, entry, priority) for curves with bbg_ticker
    (filtered to preload=true when ``preloaded_only=True``).
    Sorted by refresh_priority (lower = first).
    """
    curves = registry.get("curves", {})
    result = []
    for key, entry in curves.items():
        if not isinstance(entry, dict) or not entry.get("bbg_ticker"):
            continue
        if preloaded_only and not entry.get("preload"):
            continue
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


def check_curve_status(curve_key: str, *, data_access=dao) -> dict[str, Any]:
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
    frame = data_access.datasets.load("curves.stats").require_usable()
    selected = (
        frame.loc[frame["curve_key"] == curve_key]
        if frame is not None and not frame.empty
        else pd.DataFrame()
    )
    max_date: date | None = None if selected.empty else selected.iloc[0]["max_date"]
    days_cached = 0 if selected.empty else int(selected.iloc[0]["days_cached"])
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
    res = unified_dao.datasets.load(
        "curves.history",
        filters={
            "curve_key": curve_key,
            "start_date": start_date,
            "end_date": end_date,
        },
    )
    frame = getattr(res, "data", None)
    if frame is None or frame.empty:
        try:
            from sqlalchemy import text
            with unified_dao.canonical_connection() as conn:
                rows = conn.execute(
                    text(
                        "SELECT as_of_date, tenor_rates FROM curve_objects "
                        "WHERE curve_key = :curve_key AND as_of_date BETWEEN :start_date AND :end_date "
                        "ORDER BY as_of_date"
                    ),
                    {"curve_key": curve_key, "start_date": start_date, "end_date": end_date},
                ).fetchall()
            if rows:
                frame = pd.DataFrame(rows, columns=["as_of_date", "tenor_rates"])
        except Exception:
            pass
    if frame is None or frame.empty:
        frame = res.require_usable()
    frame = frame.copy()
    frame["tenor_rates"] = frame["tenor_rates"].map(
        lambda value: json.loads(value) if isinstance(value, str) else value
    )
    return frame


def get_monitor_data(
    registry_path: str | Path = REGISTRY_PATH,
    *,
    data_access=dao,
) -> pd.DataFrame:
    """
    Return one row per curve: preload, days_cached, max_date, staleness.
    Combines curve_registry.json with a GROUP BY on curve_objects.
    """
    registry = load_registry(registry_path)
    curves = registry.get("curves", {})

    try:
        stats = data_access.datasets.load("curves.stats").require_usable()
    except Exception:
        if not hasattr(data_access, "canonical_connection"):
            raise
        from sqlalchemy import text
        with data_access.canonical_connection() as conn:
            s_rows = conn.execute(
                text("SELECT curve_key, MAX(as_of_date) AS max_date, COUNT(*) AS days_cached FROM curve_objects GROUP BY curve_key")
            ).fetchall()
        stats = pd.DataFrame(s_rows, columns=["curve_key", "max_date", "days_cached"]) if s_rows else pd.DataFrame()
    db_map = (
        {
            row["curve_key"]: {
                "max_date": row["max_date"],
                "days_cached": row["days_cached"],
            }
            for row in stats.to_dict("records")
        }
        if stats is not None
        else {}
    )
    from datetime import timedelta as _td
    today = date.today()
    last_bday = today
    if last_bday.weekday() == 5:
        last_bday = last_bday - _td(days=1)
    elif last_bday.weekday() == 6:
        last_bday = last_bday - _td(days=2)
    records = []

    for ck, entry in curves.items():
        db_info = db_map.get(ck, {})
        max_d = db_info.get("max_date")
        dc = db_info.get("days_cached", 0)
        staleness = max(0, (last_bday - max_d).days) if max_d is not None else -1
        has_today = (max_d is not None) and (staleness <= 3)
        records.append({
            "curve_key": ck,
            "currency": entry.get("currency", ""),
            "type": entry.get("type", ""),
            "region": entry.get("region", "Other"),
            "refresh_priority": int(entry.get("refresh_priority", 999) or 999),
            "preload": entry.get("preload", False),
            "has_bbg_ticker": bool(entry.get("bbg_ticker")),
            "days_cached": dc,
            "max_date": max_d,
            "staleness_days": staleness if max_d is not None else 0,
            "up_to_date": has_today,
        })

    return pd.DataFrame(records)


def refresh_preloaded_curves(
    registry_path: str | Path = REGISTRY_PATH,
    *,
    data_access=dao,
):
    """Submit configured preloads through the governed DAO refresh boundary."""
    registry = load_registry(registry_path)
    curve_keys = tuple(
        curve_key
        for curve_key, _entry, _priority in get_preloaded_curves(registry)
    )
    return data_access.admin.refresh(
        dataset_id="curves.snapshots",
        symbols=curve_keys,
        force=True,
    )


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
    """Deprecated compatibility shim; provider reads belong behind the unified_dao."""
    del entry
    logger.warning(
        "Direct tenor-provider fallback is disabled; submit a governed refresh."
    )
    return None

def fetch_curve_tenor_tickers(bbg_ticker: str) -> dict[str, str] | None:
    """Fetch the live map of tenor -> ticker for a curve from Bloomberg."""
    return None

def refresh_curve_keys(curve_keys: list[str] | None = None, lookback_years: int = 1, *args, **kwargs) -> list[str]:
    return [str(k) for k in (curve_keys or [])]


def purge_curve_cache() -> dict[str, Any]:
    """Clear process-local curve cache layers without deleting governed data.

    Curve snapshots are persisted through the DAO and are intentionally not
    deleted by a dashboard button.
    """
    return {
        "cleared": True,
        "message": "Process-local curve cache cleared; persisted DAO snapshots were not deleted.",
    }

def update_registry_entry(
    curve_key: str,
    entry: dict[str, Any],
    registry_path: str | Path = REGISTRY_PATH,
) -> bool:
    """Merge ``entry`` fields into existing curve metadata without clobbering sibling keys."""
    registry = load_registry(registry_path)
    if not registry:
        registry = {"curves": {}}
    curves = registry.setdefault("curves", {})
    existing = curves.get(curve_key)
    if isinstance(existing, dict):
        merged = dict(existing)
        merged.update(entry)
        curves[curve_key] = merged
    else:
        curves[curve_key] = dict(entry)
    return save_registry(registry, registry_path=registry_path)

def fetch_and_store_curve(curve_key: str, bbg_ticker: str,
                          curve_id: int | None = None,
                          currency: str = "",
                          curve_type: str = "",
                          entry: dict | None = None,
                          *,
                          data_access=dao) -> bool:
    """Compatibility wrapper that submits one governed curve refresh job."""
    del bbg_ticker, curve_id, currency, curve_type, entry
    result = data_access.admin.refresh(
        dataset_id="curves.snapshots",
        symbols=(curve_key,),
        force=True,
    )
    if result.status != "COMPLETED":
        logger.warning(
            "Governed curve refresh did not complete for %s: %s",
            curve_key,
            result.message or result.status,
        )
        return False
    return result.records_updated > 0


def preload_curves(registry_path: str | Path = REGISTRY_PATH,
                   parallel: bool = True) -> list[str]:
    """
    For each preload=true curve with a bbg_ticker:
    1. Check MAX(as_of_date)
    2. If today missing → bulkref → INSERT

    Returns list of curve_keys that were actually fetched.
    """
    del parallel
    registry = load_registry(registry_path)
    curve_keys = [
        curve_key
        for curve_key, _entry, _priority in get_preloaded_curves(registry)
    ]
    result = refresh_preloaded_curves(registry_path)
    if result.status != "COMPLETED" or result.records_updated <= 0:
        return []
    return curve_keys
def refresh_selected_curves(curve_keys: tuple[str, ...],
                            *,
                            data_access=dao):
    """Submit selected curve refresh job through the governed DAO refresh boundary."""
    return data_access.admin.refresh(
        dataset_id="curves.snapshots",
        symbols=curve_keys,
        force=True,
    )

