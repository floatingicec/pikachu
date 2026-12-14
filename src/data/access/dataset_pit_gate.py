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
_MACRO_LATEST_GROUP_KEYS: Mapping[str, tuple[str, ...]] = {
    "free.cftc_cot.latest": ("report_type", "contract_code"),
    "free.shiller.latest": (),
    "macro.china.property.latest": ("indicator_code",),
    "macro.china.fiscal.latest": ("indicator_code",),
    "macro.china.provincial_fiscal.latest": ("province_code", "metric_code"),
}
_BACKTEST_SQL_OVERRIDES: Mapping[str, str] = {
    "fx_forwards.records": """
        SELECT pair, COUNT(DISTINCT quote_date) AS snapshots,
               MAX(quote_date) AS latest_date
        FROM fx_forwards
        WHERE quote_date <= :pit_cutoff_date
        GROUP BY pair
        ORDER BY pair
    """,
    "market.daily_prices.probe": """
        SELECT COUNT(*) AS row_count,
               MAX(trade_date) AS latest_date,
               COUNT(DISTINCT symbol) AS symbol_count
        FROM daily_prices
        WHERE trade_date <= :pit_cutoff_date
    """,
    "curves.keys": """
        SELECT curve_key, currency, curve_type, bbg_ticker,
               COUNT(DISTINCT as_of_date) AS snapshots
        FROM curve_objects
        WHERE as_of_date <= :pit_cutoff_date
        GROUP BY curve_key, currency, curve_type, bbg_ticker
        ORDER BY currency, curve_type
    """,
    "curves.stats": """
        SELECT curve_key, MAX(as_of_date) AS max_date, COUNT(*) AS days_cached
        FROM curve_objects
        WHERE as_of_date <= :pit_cutoff_date
        GROUP BY curve_key
    """,
    "fx_forwards.latest_all": """
        WITH ranked AS (
            SELECT pair, tenor, quote_date, fwd_points, outright,
                   ROW_NUMBER() OVER (
                       PARTITION BY pair, tenor ORDER BY quote_date DESC
                   ) AS rn
            FROM fx_forwards
            WHERE quote_date <= :pit_cutoff_date
        )
        SELECT pair, tenor, quote_date,
               fwd_points AS forward_points, outright AS forward_rate
        FROM ranked
        WHERE rn = 1
        ORDER BY pair, tenor
    """,
    "analytics.fx_carry.latest": """
        WITH ranked AS (
            SELECT pair, analysis_date, carry_bps, carry_zscore,
                   fwd_zscore, basis_zscore,
                   ROW_NUMBER() OVER (
                       PARTITION BY pair ORDER BY analysis_date DESC
                   ) AS rn
            FROM fx_carry_analysis
            WHERE analysis_date <= :pit_cutoff_date
        )
        SELECT pair, analysis_date, carry_bps, carry_zscore,
               fwd_zscore, basis_zscore
        FROM ranked
        WHERE rn = 1
        ORDER BY carry_zscore DESC
    """,
    "pricing.swaption_vol_cube": """
        SELECT expiry AS Expiry, underlying_tenor AS Tenor,
               normal_vol_bps AS NormalVol_bps, as_of_date
        FROM swaption_vol_surfaces
        WHERE as_of_date = (
            SELECT MAX(as_of_date) FROM swaption_vol_surfaces
            WHERE as_of_date <= :pit_cutoff_date
        )
        ORDER BY expiry, underlying_tenor
    """,
    "rates.government_yields.latest": """
        WITH ranked AS (
            SELECT ccy, curve_date, tenor, discount_factor,
                   ROW_NUMBER() OVER (
                       PARTITION BY ccy, tenor ORDER BY curve_date DESC
                   ) AS rn
            FROM ir_curves
            WHERE curve_date <= :pit_cutoff_date
        )
        SELECT ccy, curve_date, tenor, discount_factor
        FROM ranked
        WHERE rn = 1 AND tenor = :tenor
        ORDER BY discount_factor DESC
    """,
    "free.us_treasury.latest": """
        SELECT report_date, tenor, yield_pct, unit, source, dataset_version
        FROM us_treasury_yield_curve
        WHERE report_date = (
            SELECT MAX(report_date) FROM us_treasury_yield_curve
            WHERE report_date <= :pit_cutoff_date
        )
        ORDER BY tenor
    """,
    "free.crypto.latest": """
        WITH ranked AS (
            SELECT symbol, exchange, trade_date, open_price, high_price,
                   low_price, close_price, volume, quote_volume, unit,
                   source, dataset_version,
                   ROW_NUMBER() OVER (
                       PARTITION BY symbol ORDER BY trade_date DESC
                   ) AS rn
            FROM crypto_ohlcv
            WHERE trade_date <= :pit_cutoff_date
        )
        SELECT symbol, exchange, trade_date, open_price, high_price,
               low_price, close_price, volume, quote_volume, unit,
               source, dataset_version
        FROM ranked
        WHERE rn = 1
        ORDER BY symbol
    """,
    "free.shiller.latest": """
        SELECT report_date, sp500_price, dividend, earnings, cpi, gs10,
               real_price, real_dividend, real_earnings, cape,
               excess_cape_yield, source, dataset_version
        FROM shiller_market_data
        WHERE report_date <= :pit_cutoff_date
        ORDER BY report_date ASC
    """,
    "free.cftc_cot.latest": """
        SELECT report_type, contract_code, contract_name, asset_class,
               report_date, open_interest,
               noncomm_long, noncomm_short, noncomm_net,
               comm_long, comm_short, comm_net,
               asset_mgr_long, asset_mgr_short, asset_mgr_net,
               lev_money_long, lev_money_short, lev_money_net,
               dealer_long, dealer_short, dealer_net,
               managed_money_long, managed_money_short, managed_money_net,
               prod_merc_long, prod_merc_short, prod_merc_net,
               unit, source, dataset_version
        FROM cftc_cot_reports
        WHERE (:report_type IS NULL OR report_type = :report_type)
          AND (:asset_class IS NULL OR asset_class = :asset_class)
          AND report_date <= :pit_cutoff_date
        ORDER BY report_date ASC, report_type, contract_code
    """,
    "macro.china.property.latest": """
        SELECT indicator_code, metric_name, category, tier, frequency,
               report_date, metric_value, unit, raw_value, raw_unit,
               scale_factor, vendor_ticker, source, dataset_version
        FROM china_property_data
        WHERE (:category IS NULL OR category = :category)
          AND (:frequency IS NULL OR frequency = :frequency)
          AND (:tier IS NULL OR tier = :tier)
          AND report_date <= :pit_cutoff_date
        ORDER BY report_date ASC, indicator_code
    """,
    "macro.china.fiscal.latest": """
        SELECT indicator_code, metric_name, govt_level, account_type, period_type,
               report_date, metric_value, unit, raw_value, raw_unit,
               scale_factor, vendor_ticker, source, dataset_version
        FROM china_fiscal_data
        WHERE (:govt_level IS NULL OR govt_level = :govt_level)
          AND (:account_type IS NULL OR account_type = :account_type)
          AND (:period_type IS NULL OR period_type = :period_type)
          AND report_date <= :pit_cutoff_date
        ORDER BY report_date ASC, indicator_code
    """,
    "macro.china.provincial_fiscal.latest": """
        SELECT province_code, province_name, region, metric_code, metric_name,
               frequency, period_type, report_date, metric_value, unit,
               raw_value, raw_unit, scale_factor, vendor_ticker, source,
               dataset_version
        FROM china_provincial_fiscal
        WHERE (:metric_code IS NULL OR metric_code = :metric_code)
          AND (:region IS NULL OR region = :region)
          AND (:frequency IS NULL OR frequency = :frequency)
          AND report_date <= :pit_cutoff_date
        ORDER BY report_date ASC, province_code, metric_code
    """,
}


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


def has_pit_vintages_for_series(
    engine: Engine,
    dataset_id: str,
    series_id: str,
) -> bool:
    """Return True if ``pit_vintages`` contains any row for ``(dataset_id, series_id)``."""
    if not has_pit_vintages_table(engine):
        return False
    try:
        with engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT 1 FROM pit_vintages "
                    "WHERE dataset_id = :ds AND series_id = :sid LIMIT 1"
                ),
                {"ds": dataset_id, "sid": series_id},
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
        df.attrs["pit_warning_code"] = warning.code
        df.attrs["pit_warning_message"] = warning.message
        df.attrs["pit_warning_details"] = dict(warning.details)
    return df


def try_load_fred_pit(
    engine: Engine,
    request: DatasetRequest,
    cutoff_utc: datetime,
) -> pd.DataFrame | None:
    """Load authentic ``pit_vintages`` rows for ``free.fred.history`` or ``free.fred.latest``."""
    if request.dataset_id == "free.fred.latest":
        return _load_fred_latest_pit(engine, request, cutoff_utc)
    if request.dataset_id != "free.fred.history":
        return None
    raw_sid = request.filters.get("series_id")
    if not isinstance(raw_sid, str) or not raw_sid.strip():
        return _load_fred_history_pit(engine, request, cutoff_utc)
    series_id = raw_sid.strip().upper()
    if not has_pit_vintages_for_series(engine, "free.fred", series_id):
        return None
    pit_df = query_pit_as_of(
        engine,
        "free.fred",
        series_id,
        cutoff_utc,
        start_date=_coerce_optional_date(request.filters.get("start_date")),
        end_date=_coerce_optional_date(request.filters.get("end_date")),
    )
    return _format_fred_pit_frame(pit_df, series_id, request.filters.get("limit"))


def _format_fred_pit_frame(
    pit_df: pd.DataFrame,
    series_id: str,
    limit: object = None,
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
    if out.empty or "grading" not in out.columns:
        return _tag_frame_attrs(out, grading=PIT_GRADE_AUTHENTIC, status=DataStatus.VALID)
    max_grade = int(out["grading"].max())
    if max_grade > PIT_GRADE_AUTHENTIC:
        warn = DataWarning(
            code="PIT_DEGRADED_GRADING",
            message=f"PIT vintages include grading={max_grade}",
            severity="warning",
        )
        return _tag_frame_attrs(out, grading=max_grade, status=DataStatus.DEGRADED, warning=warn)
    return _tag_frame_attrs(out, grading=PIT_GRADE_AUTHENTIC, status=DataStatus.VALID)


def _list_vintaged_fred_series(engine: Engine) -> set[str]:
    if not has_pit_vintages_table(engine):
        return set()
    try:
        with engine.connect() as conn:
            rows = conn.execute(
                text("SELECT DISTINCT series_id FROM pit_vintages WHERE dataset_id = 'free.fred'")
            ).fetchall()
        return {str(r[0]).strip().upper() for r in rows if r and r[0]}
    except Exception:
        return set()


def _load_fred_history_pit(
    engine: Engine,
    request: DatasetRequest,
    cutoff_utc: datetime,
) -> pd.DataFrame | None:
    vintaged_sids = _list_vintaged_fred_series(engine)
    if not vintaged_sids:
        return None
    category = request.filters.get("category")
    frequency = request.filters.get("frequency")
    start_date = _coerce_optional_date(request.filters.get("start_date"))
    end_date = _coerce_optional_date(request.filters.get("end_date"))
    meta = _load_fred_series_meta(engine)
    pit_frames = _query_pit_frames(
        engine, vintaged_sids, meta, category, frequency, cutoff_utc,
        start_date=start_date, end_date=end_date, latest_only=False,
    )
    proxy_df, proxy_warn = _query_fred_proxy_rows(
        engine, vintaged_sids, category, frequency, cutoff_utc,
        start_date=start_date, end_date=end_date,
    )
    return _combine_fred_frames(
        pit_frames, proxy_df, proxy_warn,
        sort_history=True, limit=request.filters.get("limit"),
    )


def _load_fred_latest_pit(
    engine: Engine,
    request: DatasetRequest,
    cutoff_utc: datetime,
) -> pd.DataFrame:
    category = request.filters.get("category")
    frequency = request.filters.get("frequency")
    vintaged_sids = _list_vintaged_fred_series(engine)
    meta = _load_fred_series_meta(engine)
    pit_frames = _query_pit_frames(
        engine, vintaged_sids, meta, category, frequency, cutoff_utc,
        latest_only=True,
    )
    proxied, proxy_warn = _query_fred_proxy_rows(
        engine, vintaged_sids, category, frequency, cutoff_utc,
    )
    latest_proxy = (
        _take_latest_per_group(proxied, "report_date", ("series_id",))
        if not proxied.empty
        else proxied
    )
    return _combine_fred_frames(
        pit_frames, latest_proxy, proxy_warn if not latest_proxy.empty else None
    )


def _load_fred_series_meta(engine: Engine) -> dict[str, tuple[str, str]]:
    from .free_sources.fred import FRED_DEFAULT_CATALOG

    meta = {s.series_id.upper(): (s.category, s.frequency) for s in FRED_DEFAULT_CATALOG}
    try:
        with engine.connect() as conn:
            rows = conn.execute(
                text("SELECT DISTINCT series_id, category, frequency FROM fred_series_data")
            ).fetchall()
        for sid, cat, freq in rows:
            if sid:
                meta[str(sid).strip().upper()] = (str(cat), str(freq))
    except Exception:
        pass
    return meta


def _fred_meta_matches(
    series_id: str,
    meta: Mapping[str, tuple[str, str]],
    category: object,
    frequency: object,
) -> bool:
    if category is None and frequency is None:
        return True
    pair = meta.get(series_id)
    if pair is None:
        return False
    if category is not None and pair[0] != category:
        return False
    if frequency is not None and pair[1] != frequency:
        return False
    return True


def _query_pit_frames(
    engine: Engine,
    vintaged_sids: set[str],
    meta: Mapping[str, tuple[str, str]],
    category: object,
    frequency: object,
    cutoff_utc: datetime,
    *,
    start_date: date | None = None,
    end_date: date | None = None,
    latest_only: bool = False,
) -> list[pd.DataFrame]:
    frames: list[pd.DataFrame] = []
    for sid in sorted(vintaged_sids):
        if not _fred_meta_matches(sid, meta, category, frequency):
            continue
        pit_df = query_pit_as_of(
            engine, "free.fred", sid, cutoff_utc,
            start_date=start_date, end_date=end_date,
        )
        if not pit_df.empty:
            selected = pit_df.iloc[[-1]] if latest_only else pit_df
            frames.append(_format_fred_pit_frame(selected, sid))
    return frames


_FRED_PROXY_SQL = text(
    """
    SELECT series_id, series_name, category, frequency, report_date,
           metric_value, unit, raw_value, raw_unit, scale_factor,
           source, dataset_version
    FROM fred_series_data
    WHERE (:category IS NULL OR category = :category)
      AND (:frequency IS NULL OR frequency = :frequency)
      AND (:start_date IS NULL OR report_date >= :start_date)
      AND (:end_date IS NULL OR report_date <= :end_date)
      AND report_date <= :pit_cutoff_date
    ORDER BY report_date ASC, series_id ASC
    """
)


def _query_fred_proxy_rows(
    engine: Engine,
    vintaged_sids: set[str],
    category: object,
    frequency: object,
    cutoff_utc: datetime,
    *,
    start_date: date | None = None,
    end_date: date | None = None,
) -> tuple[pd.DataFrame, DataWarning | None]:
    try:
        raw_df = pd.read_sql(
            _FRED_PROXY_SQL,
            engine,
            params={
                "category": category,
                "frequency": frequency,
                "start_date": start_date,
                "end_date": end_date,
                "pit_cutoff_date": cutoff_utc.date(),
            },
        )
    except Exception:
        return pd.DataFrame(), None
    if not raw_df.empty and vintaged_sids:
        mask = ~raw_df["series_id"].astype(str).str.strip().str.upper().isin(vintaged_sids)
        raw_df = raw_df.loc[mask].copy().reset_index(drop=True)
    if raw_df.empty:
        return pd.DataFrame(), None
    contract = default_contract_registry().get("free.fred")
    proxied, _, warnings = apply_lag_shifted_proxy(
        raw_df,
        date_col="report_date",
        eop_lag_days=contract.eop_lag_days or 1,
        release_time_local=contract.release_time_local or "08:30",
        tz_name=contract.timezone or "America/New_York",
        decision_ts_utc=cutoff_utc,
    )
    if proxied.empty:
        return proxied, None
    return proxied, (warnings[0] if warnings else None)


def _combine_fred_frames(
    pit_frames: list[pd.DataFrame],
    proxy_df: pd.DataFrame,
    proxy_warn: DataWarning | None,
    *,
    sort_history: bool = False,
    limit: object = None,
) -> pd.DataFrame:
    non_empty = [f for f in pit_frames if not f.empty]
    if not proxy_df.empty:
        non_empty.append(proxy_df)
    if not non_empty:
        return _tag_frame_attrs(pd.DataFrame(), grading=PIT_GRADE_AUTHENTIC, status=DataStatus.VALID)
    combined = non_empty[0].reset_index(drop=True) if len(non_empty) == 1 else pd.concat(non_empty, ignore_index=True)
    if sort_history and not combined.empty and "report_date" in combined.columns:
        combined = (
            combined.assign(_pit_dt=pd.to_datetime(combined["report_date"], errors="coerce"))
            .sort_values(["_pit_dt", "series_id"], kind="mergesort")
            .drop(columns=["_pit_dt"])
            .reset_index(drop=True)
        )
    if limit is not None:
        combined = combined.iloc[: int(limit)].reset_index(drop=True)  # type: ignore[arg-type]
    if combined.empty:
        return _tag_frame_attrs(combined, grading=PIT_GRADE_AUTHENTIC, status=DataStatus.VALID)
    has_proxy_rows = "grading" in combined.columns and bool((combined["grading"] == PIT_GRADE_LAG_PROXY).any())
    if has_proxy_rows and not proxy_df.empty:
        return _tag_frame_attrs(
            combined, grading=PIT_GRADE_LAG_PROXY, status=DataStatus.DEGRADED, warning=proxy_warn
        )
    max_grade = int(combined["grading"].max()) if "grading" in combined.columns else PIT_GRADE_AUTHENTIC
    status = DataStatus.DEGRADED if max_grade > PIT_GRADE_AUTHENTIC else DataStatus.VALID
    warn = (
        DataWarning(code="PIT_DEGRADED_GRADING", message=f"PIT vintages include grading={max_grade}", severity="warning")
        if status is DataStatus.DEGRADED
        else None
    )
    return _tag_frame_attrs(combined, grading=max_grade, status=status, warning=warn)


def _take_latest_per_group(
    df: pd.DataFrame,
    date_col: str,
    group_keys: tuple[str, ...],
) -> pd.DataFrame:
    if df.empty or date_col not in df.columns:
        return df
    ordered = df.assign(_pit_sort_dt=pd.to_datetime(df[date_col], errors="coerce"))
    ordered = ordered.sort_values("_pit_sort_dt", kind="mergesort").drop(columns=["_pit_sort_dt"])
    if not group_keys:
        return ordered.iloc[[-1]].reset_index(drop=True)
    keys = [k for k in group_keys if k in ordered.columns]
    if not keys:
        return ordered.iloc[[-1]].reset_index(drop=True)
    return ordered.groupby(keys, as_index=False, sort=False).tail(1).reset_index(drop=True)


def _is_market_series(dataset_id: str) -> bool:
    return dataset_id in _MARKET_EXACT_IDS or dataset_id.startswith(_MARKET_PREFIXES)


def _is_explicit_pit_series(dataset_id: str) -> bool:
    return dataset_id in {
        "free.sec_edgar.facts",
        "free.sec_edgar.filings",
        "macro.event_releases.history",
        "free.fred.history",
        "free.fred.latest",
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
    """Apply pre-LIMIT / pre-aggregation SQL cutoff overrides for backtest safety."""
    updated = dict(params)
    cutoff_date = cutoff_utc.date()
    if dataset_id in _BACKTEST_SQL_OVERRIDES:
        updated["pit_cutoff_date"] = cutoff_date
        return _BACKTEST_SQL_OVERRIDES[dataset_id], updated
    if dataset_id == "free.sec_edgar.facts":
        updated["pit_cutoff_date"] = cutoff_date
        return _inject_before_order(statement, "AND filed_date IS NOT NULL AND filed_date <= :pit_cutoff_date"), updated
    if dataset_id == "free.sec_edgar.filings":
        updated["pit_cutoff_date"] = cutoff_date
        return _inject_before_order(statement, "AND filing_date IS NOT NULL AND filing_date <= :pit_cutoff_date"), updated
    if dataset_id == "market.intraday.recent":
        updated["pit_cutoff_ts"] = cutoff_utc.replace(tzinfo=None)
        return _inject_before_order(statement, "AND trade_time <= :pit_cutoff_ts"), updated
    if dataset_id == "analytics.fx_signals.recent":
        updated["pit_cutoff_ts"] = cutoff_utc.replace(tzinfo=None)
        return _inject_before_order(statement, "WHERE timestamp <= :pit_cutoff_ts"), updated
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
    return _gate_contract_lag_proxy(df, dataset_id, cutoff_utc, registry)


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
    if dataset_id in _MACRO_LATEST_GROUP_KEYS and not filtered.empty:
        filtered = _take_latest_per_group(
            filtered, date_col, _MACRO_LATEST_GROUP_KEYS[dataset_id]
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
    "has_pit_vintages_for_series",
    "pit_unavailable_error",
    "prepare_backtest_sql_override",
    "resolve_backtest_cutoff",
    "resolve_dataset_contract",
    "try_load_fred_pit",
]
