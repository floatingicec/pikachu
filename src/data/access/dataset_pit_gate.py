"""Point-in-time (PIT) gating and tiered Macrosynergy grading for dataset reads."""

from __future__ import annotations

from datetime import date, datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Mapping

import numpy as np
import pandas as pd
from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from .contracts import DatasetContract, DatasetRegistry
from .pit_vintages import (
    PIT_GRADE_AUTHENTIC,
    PIT_GRADE_LAG_PROXY,
    apply_lag_shifted_proxy,
    query_pit_as_of,
)
from .requests import DatasetRequest
from .storage.snapshots import SQLAlchemySnapshotManifestRepository
from .types import DataStatus, DataUnavailableError, DataWarning

_REVISED_EVENT_COLUMNS = (
    "actual_revised",
    "preliminary_revision",
    "final_revision",
)
_MARKET_PREFIXES = (
    "fx_forwards.",
    "fx.vol_surfaces.",
    "fx.bfix.",
    "curves.",
    "market.",
    "rates.",
    "pricing.",
    "analytics.",
    "positioning.gamma.",
    "equity.korea.",
)
_MARKET_EXACT_IDS = frozenset(
    {
        "free.us_treasury.history",
        "free.us_treasury.latest",
        "free.crypto.history",
        "free.crypto.latest",
    }
)
_STATIC_METADATA_IDS = frozenset(
    {"risk.limits.by_portfolio", "free.kaggle.registry"}
)
_CONTRACT_ALIASES: Mapping[str, str] = {
    "bop.korea.nps_flows": "macro.nps.flows",
    "equity.korea.seibro": "equity.seibro.outbound_flows",
    "rates.government_yields.history": "curves.ir_curves",
    "rates.government_yields.latest": "curves.ir_curves",
}
_VIEW_SUFFIXES = (
    ".history_all",
    ".latest_all",
    ".history",
    ".latest",
    ".snapshot",
    ".dates",
    ".records",
    ".facts",
    ".filings",
    ".probe",
    ".keys",
    ".stats",
    ".currencies",
)
_DATE_COLUMNS = (
    "quote_date",
    "surface_date",
    "curve_date",
    "trade_date",
    "as_of_date",
    "val_date",
    "analysis_date",
    "report_date",
    "settlement_date",
    "max_date",
)
_DATETIME_COLUMNS = ("trade_time", "timestamp")
_LAG_DATE_COLUMNS = (
    "report_date",
    "trade_date",
    "filing_date",
    "settlement_date",
    "as_of_date",
    "date",
)


class _PITDataUnavailableError(DataUnavailableError):
    """DataUnavailableError carrying a PIT warning tuple and readable message."""

    def __init__(self, code: str, message: str) -> None:
        warning = DataWarning(code=code, message=message, severity="critical")
        super().__init__((warning,))
        RuntimeError.__init__(self, f"{code}: {message}")


def pit_unavailable_error(code: str, message: str) -> DataUnavailableError:
    """Create a ``DataUnavailableError`` with structured warning and message."""
    return _PITDataUnavailableError(code, message)


@lru_cache(maxsize=1)
def default_contract_registry() -> DatasetRegistry:
    """Load and cache the repository's declarative dataset contracts."""
    contracts_dir = Path(__file__).resolve().parents[3] / "config" / "data_contracts"
    return DatasetRegistry.from_directory(contracts_dir)


def resolve_backtest_cutoff(
    request: DatasetRequest,
    engine: Engine,
    snapshot_store: object | None = None,
) -> datetime:
    """Resolve mandatory UTC knowledge cutoff for ``AccessPolicy.BACKTEST``."""
    if request.knowledge_cutoff is not None:
        return request.knowledge_cutoff.astimezone(timezone.utc)
    if request.snapshot_id is not None:
        cutoff = _resolve_snapshot_cutoff(request.snapshot_id, engine, snapshot_store)
        if cutoff is not None:
            return cutoff
        raise pit_unavailable_error(
            "BACKTEST_SNAPSHOT_REQUIRED",
            f"snapshot_id {request.snapshot_id!r} could not be resolved",
        )
    raise pit_unavailable_error(
        "BACKTEST_SNAPSHOT_REQUIRED",
        "knowledge_cutoff or snapshot_id is required under AccessPolicy.BACKTEST",
    )


def _resolve_snapshot_cutoff(
    snapshot_id: str,
    engine: Engine,
    snapshot_store: object | None,
) -> datetime | None:
    try:
        if snapshot_store is not None and hasattr(snapshot_store, "resolve"):
            manifest = snapshot_store.resolve(snapshot_id)  # type: ignore[union-attr]
        else:
            manifest = SQLAlchemySnapshotManifestRepository(engine).get(snapshot_id)
    except Exception:
        return None
    if manifest is None:
        return None
    return manifest.created_at.astimezone(timezone.utc)


def resolve_dataset_contract(
    dataset_id: str,
    registry: DatasetRegistry,
) -> DatasetContract | None:
    """Resolve a query ``dataset_id`` to its governing ``DatasetContract``."""
    candidates = [dataset_id]
    if dataset_id in _CONTRACT_ALIASES:
        candidates.append(_CONTRACT_ALIASES[dataset_id])
    for suffix in _VIEW_SUFFIXES:
        if dataset_id.endswith(suffix):
            candidates.append(dataset_id[: -len(suffix)])
    for candidate in candidates:
        try:
            return registry.get(candidate)
        except KeyError:
            continue
    return None


def has_pit_vintages_table(engine: Engine) -> bool:
    """Return True if ``pit_vintages`` exists on ``engine``."""
    try:
        return bool(inspect(engine).has_table("pit_vintages"))
    except Exception:
        return False


def has_pit_vintages_for_dataset(engine: Engine, dataset_id: str) -> bool:
    """Return True if ``pit_vintages`` contains any row for ``dataset_id``."""
    if not has_pit_vintages_table(engine):
        return False
    try:
        with engine.connect() as conn:
            row = conn.execute(
                text("SELECT 1 FROM pit_vintages WHERE dataset_id = :ds LIMIT 1"),
                {"ds": dataset_id},
            ).first()
        return row is not None
    except Exception:
        return False


def _coerce_optional_date(value: object) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text_val = str(value).strip()[:10]
    if not text_val:
        return None
    return date.fromisoformat(text_val)


def _tag_frame_attrs(
    df: pd.DataFrame,
    *,
    grading: int,
    status: DataStatus,
    warning: DataWarning | None = None,
) -> pd.DataFrame:
    df.attrs["pit_grading"] = grading
    df.attrs["data_status"] = status.value
    if warning is not None:
        # Store plain primitives/dicts so pandas __finalize__ deepcopy(attrs) never hits MappingProxyType.
        df.attrs["pit_warning_code"] = warning.code
        df.attrs["pit_warning_message"] = warning.message
        df.attrs["pit_warning_details"] = dict(warning.details)
    return df


def try_load_fred_pit(
    engine: Engine,
    request: DatasetRequest,
    cutoff_utc: datetime,
) -> pd.DataFrame | None:
    """Load authentic ``pit_vintages`` rows for ``free.fred.history`` when present."""
    if request.dataset_id != "free.fred.history":
        return None
    raw_sid = request.filters.get("series_id")
    if not isinstance(raw_sid, str) or not raw_sid.strip():
        return None
    if not has_pit_vintages_table(engine):
        return None
    series_id = raw_sid.strip().upper()
    pit_df = query_pit_as_of(
        engine,
        "free.fred",
        series_id,
        cutoff_utc,
        start_date=_coerce_optional_date(request.filters.get("start_date")),
        end_date=_coerce_optional_date(request.filters.get("end_date")),
    )
    if pit_df.empty:
        return None
    return _format_fred_pit_frame(pit_df, series_id, request.filters.get("limit"))


def _format_fred_pit_frame(
    pit_df: pd.DataFrame,
    series_id: str,
    limit: object,
) -> pd.DataFrame:
    out = pit_df.copy()
    out["series_id"] = series_id
    out["report_date"] = out["period_end"]
    out["metric_value"] = out["value"]
    cols = [
        "series_id", "report_date", "metric_value", "period_end",
        "real_date", "available_at", "vintage_id", "eop_lag",
        "mop_lag", "grading", "source",
    ]
    out = out[[c for c in cols if c in out.columns]]
    if limit is not None:
        out = out.iloc[: int(limit)].reset_index(drop=True)  # type: ignore[arg-type]
    max_grade = int(out["grading"].max()) if "grading" in out.columns else PIT_GRADE_AUTHENTIC
    if max_grade > PIT_GRADE_AUTHENTIC:
        warn = DataWarning(
            code="PIT_DEGRADED_GRADING",
            message=f"PIT vintages include grading={max_grade}",
            severity="warning",
        )
        return _tag_frame_attrs(
            out,
            grading=max_grade,
            status=DataStatus.DEGRADED,
            warning=warn,
        )
    return _tag_frame_attrs(out, grading=PIT_GRADE_AUTHENTIC, status=DataStatus.VALID)


def _is_market_series(dataset_id: str) -> bool:
    return dataset_id in _MARKET_EXACT_IDS or dataset_id.startswith(_MARKET_PREFIXES)


def _is_explicit_pit_series(dataset_id: str) -> bool:
    return dataset_id in {
        "free.sec_edgar.facts",
        "free.sec_edgar.filings",
        "macro.event_releases.history",
        "free.fred.history",
    }


def ensure_backtest_allowed(
    dataset_id: str,
    engine: Engine,
    registry: DatasetRegistry,
) -> None:
    """Fail closed before reading uncontracted macro/fundamental datasets."""
    if _is_explicit_pit_series(dataset_id) or _is_market_series(dataset_id):
        return
    if dataset_id in _STATIC_METADATA_IDS:
        return
    contract = resolve_dataset_contract(dataset_id, registry)
    if contract is not None and contract.eop_lag_days is not None:
        return
    if has_pit_vintages_for_dataset(engine, dataset_id):
        return
    raise pit_unavailable_error(
        "PIT_UNCONTRACTED_SERIES",
        f"Dataset {dataset_id!r} lacks contract eop_lag_days and pit_vintages.",
    )


def prepare_backtest_sql_override(
    dataset_id: str,
    statement: str,
    params: dict[str, object],
    cutoff_utc: datetime,
) -> tuple[str, dict[str, object]]:
    """Apply pre-LIMIT SQL cutoff filters for backtest safety without mutating defaults."""
    updated = dict(params)
    cutoff_date = cutoff_utc.date()
    if dataset_id == "free.sec_edgar.facts":
        updated["pit_cutoff_date"] = cutoff_date
        return _inject_before_order(statement, "AND filed_date IS NOT NULL AND filed_date <= :pit_cutoff_date"), updated
    if dataset_id == "free.sec_edgar.filings":
        updated["pit_cutoff_date"] = cutoff_date
        return _inject_before_order(statement, "AND filing_date IS NOT NULL AND filing_date <= :pit_cutoff_date"), updated
    if dataset_id == "market.intraday.recent":
        updated["pit_cutoff_ts"] = cutoff_utc.replace(tzinfo=None)
        return _inject_before_order(statement, "AND trade_time <= :pit_cutoff_ts"), updated
    if dataset_id in {"market.daily_prices", "macro.scores.latest"}:
        existing_end = _coerce_optional_date(updated.get("end_date"))
        updated["end_date"] = min(existing_end, cutoff_date) if existing_end else cutoff_date
    return statement, updated


def _inject_before_order(statement: str, clause: str) -> str:
    marker = "ORDER BY"
    idx = statement.rfind(marker)
    if idx == -1:
        return f"{statement}\n{clause}"
    return f"{statement[:idx]}  {clause}\n        {statement[idx:]}"


def apply_backtest_gate(
    df: pd.DataFrame,
    *,
    request: DatasetRequest,
    cutoff_utc: datetime,
    engine: Engine,
    registry: DatasetRegistry,
) -> pd.DataFrame:
    """Enforce dataset-specific PIT filtering and Macrosynergy grading on ``df``."""
    dataset_id = request.dataset_id
    if dataset_id in {"free.sec_edgar.facts", "free.sec_edgar.filings"}:
        return _gate_sec_edgar(df, dataset_id, cutoff_utc)
    if dataset_id == "macro.event_releases.history":
        return _gate_event_releases(df, cutoff_utc)
    if _is_market_series(dataset_id) or dataset_id in _STATIC_METADATA_IDS:
        return _gate_market_series(df, request, cutoff_utc)
    return _gate_contract_lag_proxy(df, dataset_id, cutoff_utc, engine, registry)


def _filter_date_column(df: pd.DataFrame, col: str, cutoff_date: date) -> pd.DataFrame:
    if df.empty or col not in df.columns:
        return df
    parsed = pd.to_datetime(df[col], errors="coerce").dt.date
    mask = parsed.notna() & (parsed <= cutoff_date)
    return df.loc[mask].copy().reset_index(drop=True)


def _filter_datetime_column(df: pd.DataFrame, col: str, cutoff_utc: datetime) -> pd.DataFrame:
    if df.empty or col not in df.columns:
        return df
    parsed = pd.to_datetime(df[col], errors="coerce", utc=True)
    mask = parsed.notna() & (parsed <= cutoff_utc)
    return df.loc[mask].copy().reset_index(drop=True)


def _gate_sec_edgar(df: pd.DataFrame, dataset_id: str, cutoff_utc: datetime) -> pd.DataFrame:
    col = "filed_date" if dataset_id == "free.sec_edgar.facts" else "filing_date"
    filtered = _filter_date_column(df, col, cutoff_utc.date())
    return _tag_frame_attrs(filtered, grading=PIT_GRADE_AUTHENTIC, status=DataStatus.VALID)


def _gate_event_releases(df: pd.DataFrame, cutoff_utc: datetime) -> pd.DataFrame:
    filtered = _filter_date_column(df, "release_date", cutoff_utc.date()).copy()
    for col in _REVISED_EVENT_COLUMNS:
        if col in filtered.columns:
            filtered[col] = np.nan
    return _tag_frame_attrs(filtered, grading=PIT_GRADE_AUTHENTIC, status=DataStatus.VALID)


def _gate_market_series(
    df: pd.DataFrame,
    request: DatasetRequest,
    cutoff_utc: datetime,
) -> pd.DataFrame:
    cutoff_date = cutoff_utc.date()
    for key in ("as_of_date", "target_date"):
        val = _coerce_optional_date(request.filters.get(key))
        if val is not None and val > cutoff_date:
            return _tag_frame_attrs(
                df.iloc[0:0].copy(), grading=PIT_GRADE_AUTHENTIC, status=DataStatus.VALID
            )
    out = df
    for col in _DATE_COLUMNS:
        out = _filter_date_column(out, col, cutoff_date)
    for col in _DATETIME_COLUMNS:
        out = _filter_datetime_column(out, col, cutoff_utc)
    return _tag_frame_attrs(out, grading=PIT_GRADE_AUTHENTIC, status=DataStatus.VALID)


def _gate_contract_lag_proxy(
    df: pd.DataFrame,
    dataset_id: str,
    cutoff_utc: datetime,
    engine: Engine,
    registry: DatasetRegistry,
) -> pd.DataFrame:
    contract = resolve_dataset_contract(dataset_id, registry)
    if contract is None or contract.eop_lag_days is None:
        raise pit_unavailable_error(
            "PIT_UNCONTRACTED_SERIES",
            f"Dataset {dataset_id!r} lacks contract eop_lag_days and pit_vintages.",
        )
    date_col = next((c for c in _LAG_DATE_COLUMNS if c in df.columns), "report_date")
    filtered, status, warnings = apply_lag_shifted_proxy(
        df,
        date_col=date_col,
        eop_lag_days=contract.eop_lag_days,
        release_time_local=contract.release_time_local or "17:00",
        tz_name=contract.timezone or "UTC",
        decision_ts_utc=cutoff_utc,
    )
    return _tag_frame_attrs(
        filtered,
        grading=PIT_GRADE_LAG_PROXY,
        status=status,
        warning=warnings[0] if warnings else None,
    )


__all__ = [
    "apply_backtest_gate",
    "default_contract_registry",
    "ensure_backtest_allowed",
    "pit_unavailable_error",
    "prepare_backtest_sql_override",
    "resolve_backtest_cutoff",
    "resolve_dataset_contract",
    "try_load_fred_pit",
]
