"""
Contract-Driven Canonical Multi-Source Resolver for Unified DAO.

Callers request *canonical* datasets (e.g. ``positioning.canonical.latest``,
``research.chart_catalog``, ``research.documents.latest``, ``research.macro_themes.latest``)
without specifying which upstream vendor to display. The DAO consults the dataset's
versioned JSON contract (``config/data_contracts/*.v1.json`` → ``provider_priority``),
selects the highest-priority available & non-empty source, normalizes the schema,
and stamps the exact winning source name into both ``df.attrs["dao_source"]``
(surfaced as ``DataResult.source``) and the DataFrame's ``source`` column.
"""
from __future__ import annotations

from datetime import datetime, timezone
import logging
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Sequence

import pandas as pd
from sqlalchemy import text

from .contracts import DatasetRegistry
from .dataset_pit_gate import default_contract_registry
from .types import DataStatus

logger = logging.getLogger(__name__)

CANONICAL_DATASET_IDS = frozenset({
    "positioning.canonical.latest",
    "positioning.vanda.latest",
    "research.chart_catalog",
    "research.documents.latest",
    "research.macro_themes.latest",
})

_CANONICAL_CONTRACT_MAP: dict[str, str] = {
    "positioning.canonical.latest": "positioning.canonical",
    "positioning.vanda.latest": "positioning.canonical",
    "research.chart_catalog": "research.chart_catalog",
    "research.documents.latest": "research.documents",
    "research.macro_themes.latest": "research.macro_themes",
}

_CANONICAL_POSITIONING_COLS = (
    "series_id",
    "series_label",
    "name",
    "asset_type",
    "as_of_date",
    "value",
    "unit",
    "signal",
    "direction",
    "source",
)


def _resolve_priority(
    dataset_id: str,
    registry: Optional[DatasetRegistry] = None,
) -> tuple[str, ...]:
    """Read authoritative source priority list from the DAO contract registry."""
    if dataset_id == "positioning.vanda.latest":
        return ("vanda",)
    contract_id = _CANONICAL_CONTRACT_MAP.get(dataset_id, dataset_id)
    reg = registry or default_contract_registry()
    if reg is not None:
        try:
            contract = reg.get(contract_id)
            if contract.provider_priority:
                return tuple(contract.provider_priority)
        except Exception:
            pass
    if contract_id == "positioning.canonical":
        return ("vanda", "cftc")
    if contract_id == "research.chart_catalog":
        return ("vanda",)
    return ("research_rag",)


def _apply_limit(df: pd.DataFrame, limit: object, default: int = 500, max_limit: int = 10_000) -> pd.DataFrame:
    try:
        cap = max(1, min(int(limit if limit is not None else default), max_limit))
    except (TypeError, ValueError):
        cap = default
    return df.head(cap).reset_index(drop=True)


# ---------------------------------------------------------------------------
# Individual Source Readers (invoked ONLY by the DAO resolver)
# ---------------------------------------------------------------------------

def _read_vanda_positioning(
    filters: Mapping[str, object],
    *,
    engine: Any = None,
    data_dir: Optional[Path] = None,
) -> pd.DataFrame:
    from .providers.vanda import VandaStructuredAdapter

    adapter = VandaStructuredAdapter(data_dir=data_dir)
    df = adapter.load_latest_positioning()
    if df is None or df.empty:
        return pd.DataFrame()

    out = pd.DataFrame({
        "series_id": df.get("series_id", df.get("series_label", "")).astype(str),
        "series_label": df.get("series_label", "").astype(str),
        "name": df.get("name", df.get("series_label", "")).astype(str),
        "asset_type": df.get("asset_type", "UNKNOWN").astype(str),
        "as_of_date": df.get("as_of_date", "").astype(str).str[:10],
        "value": pd.to_numeric(df.get("zscore"), errors="coerce"),
        "unit": df.get("unit", "zscore").astype(str),
        "signal": df.get("signal", "").astype(str),
        "direction": df.get("direction", "").astype(str),
        "source": "vanda",
    }).dropna(subset=["value"])

    asset_type = filters.get("asset_type")
    if asset_type:
        out = out[out["asset_type"].str.upper() == str(asset_type).strip().upper()]
    signal = filters.get("signal")
    if signal:
        out = out[out["signal"].str.lower() == str(signal).strip().lower()]
    if out.empty:
        return pd.DataFrame()
    out = out.sort_values("value", ascending=False).reset_index(drop=True)
    return _apply_limit(out, filters.get("limit"), default=500)


def _read_cftc_positioning(
    filters: Mapping[str, object],
    *,
    engine: Any = None,
    data_dir: Optional[Path] = None,
) -> pd.DataFrame:
    if engine is None:
        return pd.DataFrame()
    try:
        sql = text(
            """
            SELECT report_type, contract_code, contract_name, asset_class,
                   report_date, noncomm_net, open_interest, unit, source
            FROM cftc_cot_reports
            WHERE report_date = (SELECT MAX(report_date) FROM cftc_cot_reports)
            """
        )
        df = pd.read_sql(sql, engine)
    except Exception:
        return pd.DataFrame()
    if df is None or df.empty:
        return pd.DataFrame()

    net_vals = pd.to_numeric(df["noncomm_net"], errors="coerce")
    oi_vals = pd.to_numeric(df["open_interest"], errors="coerce").replace(0, pd.NA)
    pct_oi = (net_vals / oi_vals * 100.0).where(oi_vals.notna(), net_vals)
    direction = net_vals.apply(lambda v: "LONG" if v > 0 else ("SHORT" if v < 0 else "FLAT"))
    signal = pct_oi.apply(
        lambda v: "crowded_long" if pd.notna(v) and v >= 25.0 else ("crowded_short" if pd.notna(v) and v <= -25.0 else "")
    )
    out = pd.DataFrame({
        "series_id": df["report_type"].astype(str) + ":" + df["contract_code"].astype(str),
        "series_label": df["contract_code"].astype(str),
        "name": df["contract_name"].astype(str),
        "asset_type": df["asset_class"].astype(str),
        "as_of_date": pd.to_datetime(df["report_date"], errors="coerce").dt.strftime("%Y-%m-%d").fillna(""),
        "value": pd.to_numeric(pct_oi, errors="coerce"),
        "unit": "net_pct_oi",
        "signal": signal,
        "direction": direction,
        "source": "cftc",
    }).dropna(subset=["value"])

    asset_type = filters.get("asset_type")
    if asset_type:
        out = out[out["asset_type"].str.upper() == str(asset_type).strip().upper()]
    sig = filters.get("signal")
    if sig:
        out = out[out["signal"].str.lower() == str(sig).strip().lower()]
    if out.empty:
        return pd.DataFrame()
    out = out.sort_values("value", ascending=False).reset_index(drop=True)
    return _apply_limit(out, filters.get("limit"), default=500)


def _read_vanda_chart_catalog(
    filters: Mapping[str, object],
    *,
    engine: Any = None,
    data_dir: Optional[Path] = None,
) -> pd.DataFrame:
    from .providers.vanda import VandaStructuredAdapter

    adapter = VandaStructuredAdapter(data_dir=data_dir)
    df = adapter.load_chart_catalog()
    if df is None or df.empty:
        return pd.DataFrame()

    out = df.copy()
    if "updated_at" in out.columns:
        out["as_of_date"] = out["updated_at"].astype(str).str[:10]
    elif "captured_at" in out.columns:
        out["as_of_date"] = out["captured_at"].astype(str).str[:10]
    else:
        out["as_of_date"] = ""
    out["source"] = "vanda"

    chart_type = filters.get("chart_type")
    if chart_type and "chart_type" in out.columns:
        out = out[out["chart_type"].astype(str).str.lower() == str(chart_type).strip().lower()]
    if out.empty:
        return pd.DataFrame()
    return _apply_limit(out, filters.get("limit"), default=50, max_limit=500)


def _resolve_processed_root(data_dir: Optional[Path] = None) -> Path:
    if data_dir is not None:
        return Path(data_dir) / "processed"
    try:
        from src.core.config import PROCESSED_RESEARCH_DIR
        return Path(PROCESSED_RESEARCH_DIR)
    except Exception:
        return Path("data/processed")


def _read_rag_documents(
    filters: Mapping[str, object],
    *,
    engine: Any = None,
    data_dir: Optional[Path] = None,
) -> pd.DataFrame:
    from src.rag.synthesis.sidecar_store import SidecarStore

    store = SidecarStore(processed_root=_resolve_processed_root(data_dir))
    docs = store.list_documents()
    if not docs:
        return pd.DataFrame()

    df = pd.DataFrame(docs)
    if "publication_date" in df.columns:
        df["as_of_date"] = df["publication_date"].astype(str).str[:10]
    region = filters.get("region")
    if region and str(region) not in ("All", ""):
        df = df[df["region"].astype(str).str.lower() == str(region).strip().lower()]
    topic = filters.get("topic")
    if topic and str(topic) not in ("All", ""):
        df = df[df["topic"].astype(str).str.lower() == str(topic).strip().lower()]
    source = filters.get("source")
    if source and str(source) not in ("All", ""):
        df = df[df["source"].astype(str).str.lower() == str(source).strip().lower()]
    if df.empty:
        return pd.DataFrame()
    return _apply_limit(df, filters.get("limit"), default=500, max_limit=5_000)


def _read_rag_macro_themes(
    filters: Mapping[str, object],
    *,
    engine: Any = None,
    data_dir: Optional[Path] = None,
) -> pd.DataFrame:
    from src.rag.synthesis.macro_themes import MacroThemesAggregator
    from src.rag.synthesis.sidecar_store import SidecarStore

    store = SidecarStore(processed_root=_resolve_processed_root(data_dir))
    agg = MacroThemesAggregator(store)
    try:
        window_days = max(1, int(filters.get("window_days") or 10))
    except (TypeError, ValueError):
        window_days = 10
    digests = agg.build_themes_digest(window_days=window_days)
    if not digests:
        return pd.DataFrame()

    as_of_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    rows = [
        {
            "theme_name": d.theme_name,
            "mention_count": int(d.mention_count),
            "consensus_sentiment": d.consensus_sentiment,
            "dealers_contributing": list(d.dealers_contributing),
            "recent_quotes": list(d.recent_quotes),
            "synthesis_summary": d.synthesis_summary,
            "as_of_date": as_of_date,
            "source": "research_rag",
        }
        for d in digests
    ]
    df = pd.DataFrame(rows)
    min_mentions = filters.get("min_mentions")
    if min_mentions is not None:
        try:
            df = df[df["mention_count"] >= int(min_mentions)]
        except (TypeError, ValueError):
            pass
    if df.empty:
        return pd.DataFrame()
    return _apply_limit(df, filters.get("limit"), default=50, max_limit=200)


_SOURCE_READERS: dict[tuple[str, str], Callable[..., pd.DataFrame]] = {
    ("positioning.canonical.latest", "vanda"): _read_vanda_positioning,
    ("positioning.canonical.latest", "cftc"): _read_cftc_positioning,
    ("positioning.vanda.latest", "vanda"): _read_vanda_positioning,
    ("research.chart_catalog", "vanda"): _read_vanda_chart_catalog,
    ("research.documents.latest", "research_rag"): _read_rag_documents,
    ("research.macro_themes.latest", "research_rag"): _read_rag_macro_themes,
}


def load_canonical_dataset(
    dataset_id: str,
    filters: Mapping[str, object] | None = None,
    *,
    engine: Any = None,
    registry: Optional[DatasetRegistry] = None,
    data_dir: Optional[Path] = None,
    source_readers: Optional[Mapping[tuple[str, str], Callable[..., pd.DataFrame]]] = None,
) -> pd.DataFrame:
    """
    Resolve a canonical multi-source dataset strictly according to the DAO contract's
    ``provider_priority``. The winning source name is written to ``df.attrs["dao_source"]``
    (which ``_read_result()`` promotes to ``DataResult.source``).
    """
    filt = dict(filters or {})
    priority = _resolve_priority(dataset_id, registry=registry)
    readers = source_readers if source_readers is not None else _SOURCE_READERS
    attempted: list[str] = []

    for idx, source_name in enumerate(priority):
        reader = readers.get((dataset_id, source_name))
        if reader is None:
            continue
        attempted.append(source_name)
        try:
            df = reader(filt, engine=engine, data_dir=data_dir)
        except Exception as exc:
            logger.debug("Canonical source '%s' failed for '%s': %s", source_name, dataset_id, exc)
            continue
        if df is not None and not df.empty:
            out = df.copy()
            out.attrs["dao_source"] = source_name
            out.attrs["source_priority"] = list(priority)
            out.attrs["source_attempted"] = list(attempted)
            if idx > 0:
                out.attrs["data_status"] = DataStatus.DEGRADED.value
                out.attrs["pit_warning_code"] = "CANONICAL_SOURCE_FALLBACK"
                out.attrs["pit_warning_message"] = (
                    f"DAO served fallback source {source_name!r} for {dataset_id!r} "
                    f"(higher-priority source(s) unavailable: {', '.join(priority[:idx])})."
                )
                out.attrs["pit_warning_details"] = {
                    "dataset_id": dataset_id,
                    "selected_source": source_name,
                    "skipped_sources": list(priority[:idx]),
                    "priority": list(priority),
                }
            return out

    return pd.DataFrame()


def inspect_canonical_sources(
    dataset_id: str,
    *,
    engine: Any = None,
    registry: Optional[DatasetRegistry] = None,
    data_dir: Optional[Path] = None,
) -> dict[str, Any]:
    """Return DAO contract priority & per-source availability for transparency/ops."""
    priority = _resolve_priority(dataset_id, registry=registry)
    selected: Optional[str] = None
    statuses: list[dict[str, Any]] = []
    for source_name in priority:
        reader = _SOURCE_READERS.get((dataset_id, source_name))
        row_count = 0
        available = False
        if reader is not None:
            try:
                probe = reader({"limit": 1000}, engine=engine, data_dir=data_dir)
                row_count = int(len(probe)) if probe is not None else 0
                available = row_count > 0
            except Exception:
                available = False
        if available and selected is None:
            selected = source_name
        statuses.append({
            "source": source_name,
            "available": available,
            "row_count": row_count,
        })
    return {
        "dataset_id": dataset_id,
        "provider_priority": list(priority),
        "selected_source": selected,
        "sources": statuses,
    }
