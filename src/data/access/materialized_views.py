"""Pre-computed Materialized Analytics Store (Pillar B) for <300ms UI reads.

Persists versioned, TTL-bounded, strict-JSON (``allow_nan=False``) analytics
snapshots into ``dao_materialized_views`` on MariaDB (or SQLite in tests).
Fail-open everywhere: if disabled (``PIKACHU_MATERIALIZED_VIEWS_ENABLED=0``),
expired, or unavailable, tabs transparently fall back to live computation.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timezone
import json
import logging
import math
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import text
from sqlalchemy.engine import Engine

from .smart_sync import _dt_to_str, _str_to_dt, _utc_now, is_materialized_views_enabled

logger = logging.getLogger(__name__)

VIEW_CB_POLICY = "cb_policy.overview"
VIEW_FX_CARRY = "fx_carry.overview"
VIEW_RATES_RV_XCCY = "rates_rv.xccy_summary"
DEFAULT_MATERIALIZED_VIEWS: tuple[str, ...] = (
    VIEW_CB_POLICY,
    VIEW_FX_CARRY,
    VIEW_RATES_RV_XCCY,
)
_SCHEMA_VERSION = 1


@dataclass(frozen=True)
class MaterializedViewRecord:
    """Immutable hydrated view snapshot returned to UI/service readers."""

    view_key: str
    as_of_date: str
    schema_version: int
    computed_at: datetime
    ttl_seconds: int
    payload: dict[str, Any]


def sanitize_json_value(obj: Any) -> Any:
    """Recursively sanitize NaN/Inf, IEEE -0.0, numpy scalars, and dates for strict JSON."""
    if obj is None or isinstance(obj, (bool, str)):
        return obj
    if isinstance(obj, (np.bool_,)):
        return bool(obj)
    if isinstance(obj, (int, np.integer)):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        fv = float(obj)
        if not math.isfinite(fv):
            return None
        return 0.0 if fv == 0.0 else fv
    if isinstance(obj, (pd.Timestamp, datetime)):
        return obj.isoformat()
    if isinstance(obj, date):
        return obj.isoformat()
    if isinstance(obj, Mapping):
        return {str(k): sanitize_json_value(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [sanitize_json_value(v) for v in obj]
    return str(obj)


def df_to_payload(df: pd.DataFrame | None) -> dict[str, Any]:
    """Losslessly serialize a pandas DataFrame (including DatetimeIndex) into JSON-safe dict."""
    if df is None or df.empty:
        return {"empty": True, "columns": [], "index": [], "index_is_dt": False, "index_name": None, "rows": []}
    is_dt = isinstance(df.index, pd.DatetimeIndex)
    idx_vals = [pd.Timestamp(v).isoformat() for v in df.index] if is_dt else [sanitize_json_value(v) for v in df.index]
    rows = [[sanitize_json_value(v) for v in row] for row in df.itertuples(index=False, name=None)]
    return {
        "empty": False,
        "columns": [str(c) for c in df.columns],
        "index": idx_vals,
        "index_is_dt": is_dt,
        "index_name": str(df.index.name) if df.index.name is not None else None,
        "rows": rows,
    }


def payload_to_df(obj: Mapping[str, Any] | None) -> pd.DataFrame:
    """Reconstruct a pandas DataFrame serialized by ``df_to_payload``."""
    if not isinstance(obj, Mapping) or obj.get("empty"):
        return pd.DataFrame()
    cols = list(obj.get("columns") or [])
    rows = list(obj.get("rows") or [])
    if not cols:
        return pd.DataFrame()
    df = pd.DataFrame(rows, columns=cols)
    idx_raw = obj.get("index")
    if isinstance(idx_raw, list) and len(idx_raw) == len(df):
        if obj.get("index_is_dt"):
            df.index = pd.to_datetime(idx_raw, errors="coerce")
        else:
            df.index = pd.Index(idx_raw)
        if obj.get("index_name"):
            df.index.name = str(obj["index_name"])
    return df


class MaterializedViewStore:
    """MariaDB / SQLite backing store for pre-computed analytics snapshots."""

    def __init__(
        self,
        engine: Engine,
        *,
        clock: Callable[[], datetime] = _utc_now,
        table_name: str = "dao_materialized_views",
    ) -> None:
        self._engine = engine
        self._clock = clock
        self._table = table_name
        self._ensure_table()

    def _ensure_table(self) -> None:
        dialect = getattr(getattr(self._engine, "dialect", None), "name", "")
        body_col = "TEXT" if dialect == "sqlite" else "LONGTEXT"
        ddl = f"""
        CREATE TABLE IF NOT EXISTS {self._table} (
            view_key VARCHAR(96) NOT NULL,
            as_of_date VARCHAR(16) NOT NULL,
            schema_version INTEGER NOT NULL DEFAULT 1,
            computed_at VARCHAR(32) NOT NULL,
            ttl_seconds INTEGER NOT NULL DEFAULT 43200,
            payload_json {body_col} NOT NULL,
            PRIMARY KEY (view_key, as_of_date)
        )
        """
        try:
            with self._engine.begin() as conn:
                conn.execute(text(ddl))
        except Exception as exc:
            logger.debug("Could not initialize %s: %s", self._table, exc)

    def save_view(
        self,
        view_key: str,
        payload: Mapping[str, Any],
        *,
        as_of_date: date | str | None = None,
        ttl_seconds: int = 43_200,
        schema_version: int = _SCHEMA_VERSION,
    ) -> MaterializedViewRecord:
        """Persist a sanitized strict-JSON snapshot idempotently for (view_key, as_of_date)."""
        now = self._clock()
        as_of_str = (
            as_of_date.isoformat()
            if isinstance(as_of_date, date)
            else (str(as_of_date)[:10] if as_of_date else now.date().isoformat())
        )
        clean_payload = sanitize_json_value(dict(payload))
        encoded = json.dumps(clean_payload, allow_nan=False)
        ts_str = _dt_to_str(now)
        with self._engine.begin() as conn:
            conn.execute(
                text(f"DELETE FROM {self._table} WHERE view_key = :vk AND as_of_date = :dt"),
                {"vk": view_key, "dt": as_of_str},
            )
            conn.execute(
                text(
                    f"INSERT INTO {self._table} (view_key, as_of_date, schema_version, computed_at, ttl_seconds, payload_json) "
                    "VALUES (:vk, :dt, :sv, :ca, :ttl, :pj)"
                ),
                {
                    "vk": view_key[:96], "dt": as_of_str, "sv": int(schema_version),
                    "ca": ts_str, "ttl": max(60, int(ttl_seconds)), "pj": encoded,
                },
            )
        return MaterializedViewRecord(
            view_key=view_key, as_of_date=as_of_str, schema_version=int(schema_version),
            computed_at=now, ttl_seconds=max(60, int(ttl_seconds)), payload=clean_payload,
        )

    def load_latest_view(
        self,
        view_key: str,
        *,
        max_age_seconds: float | None = None,
        schema_version: int = _SCHEMA_VERSION,
    ) -> MaterializedViewRecord | None:
        """Load newest non-expired materialized snapshot in <20ms, or None on miss/expiry."""
        if not is_materialized_views_enabled():
            return None
        try:
            with self._engine.connect() as conn:
                row = conn.execute(
                    text(
                        f"SELECT as_of_date, schema_version, computed_at, ttl_seconds, payload_json "
                        f"FROM {self._table} WHERE view_key = :vk "
                        "ORDER BY computed_at DESC LIMIT 1"
                    ),
                    {"vk": view_key},
                ).fetchone()
            if row is None or int(row[1]) != int(schema_version):
                return None
            computed_at = _str_to_dt(row[2])
            ttl_sec = int(row[3] or 43_200)
            eff_ttl = min(float(ttl_sec), float(max_age_seconds)) if max_age_seconds is not None else float(ttl_sec)
            if (self._clock() - computed_at).total_seconds() > eff_ttl:
                return None
            parsed = json.loads(str(row[4]))
            if not isinstance(parsed, dict):
                return None
            return MaterializedViewRecord(
                view_key=view_key, as_of_date=str(row[0]), schema_version=int(row[1]),
                computed_at=computed_at, ttl_seconds=ttl_sec, payload=parsed,
            )
        except Exception as exc:
            logger.debug("Materialized view read failed for %s: %s", view_key, exc)
            return None

    def invalidate_view(self, view_key: str) -> int:
        try:
            with self._engine.begin() as conn:
                res = conn.execute(text(f"DELETE FROM {self._table} WHERE view_key = :vk"), {"vk": view_key})
                return int(getattr(res, "rowcount", 0) or 0)
        except Exception:
            return 0

    def list_views(self) -> list[dict[str, Any]]:
        try:
            with self._engine.connect() as conn:
                rows = conn.execute(
                    text(
                        f"SELECT view_key, as_of_date, schema_version, computed_at, ttl_seconds, LENGTH(payload_json) "
                        f"FROM {self._table} ORDER BY computed_at DESC LIMIT 20"
                    )
                ).fetchall()
            return [
                {
                    "view_key": str(r[0]), "as_of_date": str(r[1]), "schema_version": int(r[2]),
                    "computed_at": str(r[3]), "ttl_seconds": int(r[4]), "bytes": int(r[5] or 0),
                }
                for r in rows
            ]
        except Exception:
            return []


# ---------------------------------------------------------------------------
# View Packagers, Hydrators & Batch Refresher
# ---------------------------------------------------------------------------

_CB_DF_KEYS: tuple[str, ...] = (
    "global_cb_snapshots", "policy_market_rates", "fomc_path",
    "ois_curve", "govt_yields", "breakeven", "real_yields",
    "yield_comparison", "divergence",
)
_CB_DICT_KEYS: tuple[str, ...] = ("fed_snapshot", "global_ois_curves", "ff_curve", "ff_curve_snapshots")


def pack_cb_policy_monitor(monitor: Any) -> dict[str, Any]:
    """Serialize all cached CBPolicyMonitor sections into a JSON-safe snapshot dict."""
    cache = getattr(monitor, "_cache", {}) or {}
    out: dict[str, Any] = {"dfs": {}, "dicts": {}}
    for k in _CB_DF_KEYS:
        val = cache.get(k)
        out["dfs"][k] = df_to_payload(val if isinstance(val, pd.DataFrame) else pd.DataFrame())
    for k in _CB_DICT_KEYS:
        val = cache.get(k)
        out["dicts"][k] = sanitize_json_value(val if isinstance(val, Mapping) else {})
    return out


def hydrate_cb_policy_monitor(payload: Mapping[str, Any]) -> Any:
    """Hydrate a CBPolicyMonitor directly from a materialized snapshot (<10ms)."""
    from src.risk.cb_policy_monitor import CBPolicyMonitor

    mon = CBPolicyMonitor()
    dfs = payload.get("dfs") if isinstance(payload, Mapping) else {}
    dicts = payload.get("dicts") if isinstance(payload, Mapping) else {}
    for k in _CB_DF_KEYS:
        mon._cache[k] = payload_to_df((dfs or {}).get(k))
    for k in _CB_DICT_KEYS:
        raw = (dicts or {}).get(k)
        mon._cache[k] = dict(raw) if isinstance(raw, Mapping) else {}
    mon._hydrated_from_snapshot = True
    return mon


def get_default_materialized_store(engine: Engine | None = None) -> MaterializedViewStore | None:
    """Resolve a MaterializedViewStore backed by the canonical DAO SQL engine (fail-open)."""
    if not is_materialized_views_enabled():
        return None
    try:
        if engine is not None:
            return MaterializedViewStore(engine)
        from src.data import unified_dao
        adm = unified_dao.admin._get_admin() if hasattr(unified_dao.admin, "_get_admin") else unified_dao.admin
        eng = getattr(getattr(adm, "_watchdog", None), "_engine", None)
        if eng is None:
            eng = getattr(getattr(adm, "_store", None), "_engine", None)
        return MaterializedViewStore(eng) if eng is not None else None
    except Exception as exc:
        logger.debug("Default MaterializedViewStore unavailable: %s", exc)
        return None


def _refresh_single_view(store: MaterializedViewStore, view_key: str) -> dict[str, Any]:
    if view_key == VIEW_CB_POLICY:
        from src.risk.cb_policy_monitor import CBPolicyMonitor
        mon = CBPolicyMonitor()
        mon.refresh()
        rec = store.save_view(VIEW_CB_POLICY, pack_cb_policy_monitor(mon), ttl_seconds=43_200)
        return {"view_key": view_key, "status": "COMPLETED", "as_of_date": rec.as_of_date}
    if view_key == VIEW_FX_CARRY:
        from src.analytics.engines.fx_carry_engine import FXCarryEngine
        df = FXCarryEngine.fetch_fx_carry_data()
        rec = store.save_view(VIEW_FX_CARRY, {"frame": df_to_payload(df)}, ttl_seconds=43_200)
        return {"view_key": view_key, "status": "COMPLETED", "rows": len(df), "as_of_date": rec.as_of_date}
    if view_key == VIEW_RATES_RV_XCCY:
        from src.analytics.engines.rates_rv_scanner_engine import compute_xccy_forward_basis_matrix
        pairs = ("USDKRW", "USDJPY", "EURUSD", "USDCNH")
        matrices = {p: compute_xccy_forward_basis_matrix(pair=p) for p in pairs}
        rec = store.save_view(VIEW_RATES_RV_XCCY, {"matrices": matrices}, ttl_seconds=43_200)
        return {"view_key": view_key, "status": "COMPLETED", "pairs": len(matrices), "as_of_date": rec.as_of_date}
    return {"view_key": view_key, "status": "UNKNOWN"}


def refresh_materialized_views(
    engine: Engine | None = None,
    *,
    view_keys: Sequence[str] = DEFAULT_MATERIALIZED_VIEWS,
) -> dict[str, Any]:
    """Recompute and persist materialized analytics views with per-view failure isolation."""
    store = get_default_materialized_store(engine)
    if store is None:
        return {"status": "DISABLED", "views": [], "records_updated": 0}
    results: list[dict[str, Any]] = []
    ok_cnt = 0
    for vk in view_keys:
        try:
            r = _refresh_single_view(store, vk)
            if r.get("status") == "COMPLETED":
                ok_cnt += 1
            results.append(r)
        except Exception as exc:
            logger.warning("Materialized view %s refresh failed: %s", vk, exc)
            results.append({"view_key": vk, "status": "FAILED", "error": str(exc)})
    status = "COMPLETED" if ok_cnt == len(results) else ("PARTIAL" if ok_cnt else "FAILED")
    return {"status": status, "records_updated": ok_cnt, "views": results}


__all__ = [
    "DEFAULT_MATERIALIZED_VIEWS",
    "MaterializedViewRecord",
    "MaterializedViewStore",
    "VIEW_CB_POLICY",
    "VIEW_FX_CARRY",
    "VIEW_RATES_RV_XCCY",
    "df_to_payload",
    "get_default_materialized_store",
    "hydrate_cb_policy_monitor",
    "pack_cb_policy_monitor",
    "payload_to_df",
    "refresh_materialized_views",
    "sanitize_json_value",
]
