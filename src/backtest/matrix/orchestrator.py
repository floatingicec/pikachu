"""Cross-Asset Multi-Horizon Strategy Backtest Matrix Orchestrator & Cache.

Coordinates single-batch market data loading, dispatches to asset-class runners
(FX Spot, FX Options, and Rates Flies), recomputes cross-matrix Deflated Sharpe
Ratio (DSR) with honest total-trial penalties, builds horizontal horizon pivots,
and provides disk-cached snapshot persistence.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import tempfile
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from src.backtest.matrix.data_loader import load_matrix_market_bundle
from src.backtest.matrix.fx_option_runner import run_fx_option_matrix
from src.backtest.matrix.fx_spot_runner import run_fx_spot_matrix
from src.backtest.matrix.metrics_adapter import slice_detail_by_regime
from src.backtest.matrix.rates_fly_runner import run_rates_fly_matrix
from src.backtest.matrix.types import (
    MatrixConfig,
    MatrixMarketBundle,
    MatrixRunResult,
    StrategyDetail,
    StrategyWindowRow,
    sanitize_json_float,
)
from src.backtest.validation import deflated_sharpe_ratio
from src.core.config import PROJECT_ROOT
from src.data import unified_dao

logger = logging.getLogger(__name__)

_DEFAULT_WINDOWS: tuple[str, ...] = ("1W", "2W", "1M", "3M")
_PIVOT_INDEX_COLS: tuple[str, ...] = (
    "asset_class",
    "instrument",
    "strategy",
    "direction",
    "moneyness",
    "strike_mode",
    "hedge_mode",
    "entry_mode",
    "sampling_mode",
)


def _serialize_config(config: MatrixConfig) -> dict[str, Any]:
    """Serialize MatrixConfig to a JSON-safe dictionary."""
    raw = asdict(config)
    raw["start_date"] = config.start_date.isoformat()
    raw["end_date"] = config.end_date.isoformat()
    return raw


def _deserialize_config(data: dict[str, Any]) -> MatrixConfig:
    """Reconstruct MatrixConfig from a serialized dictionary."""
    d = dict(data)
    if isinstance(d.get("start_date"), str):
        d["start_date"] = dt.date.fromisoformat(d["start_date"])
    if isinstance(d.get("end_date"), str):
        d["end_date"] = dt.date.fromisoformat(d["end_date"])
    return MatrixConfig(**d)


def _serialize_detail(detail: StrategyDetail) -> dict[str, Any]:
    """Serialize StrategyDetail to a JSON-safe dictionary."""
    ledger_records: list[dict[str, Any]] = []
    if isinstance(detail.trade_ledger, pd.DataFrame) and not detail.trade_ledger.empty:
        ledger_records = detail.trade_ledger.to_dict(orient="records")
    return {
        "row_id": detail.row_id,
        "dates": list(detail.dates),
        "native_equity": [sanitize_json_float(v) for v in detail.native_equity],
        "vol_target_equity": [sanitize_json_float(v) for v in detail.vol_target_equity],
        "drawdown_pct": [sanitize_json_float(v) for v in detail.drawdown_pct],
        "daily_returns": [sanitize_json_float(v) for v in detail.daily_returns],
        "regime_stats": detail.regime_stats,
        "trade_ledger": ledger_records,
    }


def _deserialize_detail(data: dict[str, Any]) -> StrategyDetail:
    """Reconstruct StrategyDetail from a serialized dictionary."""
    records = data.get("trade_ledger", [])
    ledger = pd.DataFrame.from_records(records) if records else pd.DataFrame()
    return StrategyDetail(
        row_id=str(data.get("row_id", "")),
        dates=list(data.get("dates", [])),
        native_equity=[float(v) if v is not None else 0.0 for v in data.get("native_equity", [])],
        vol_target_equity=[float(v) if v is not None else 0.0 for v in data.get("vol_target_equity", [])],
        drawdown_pct=[float(v) if v is not None else 0.0 for v in data.get("drawdown_pct", [])],
        daily_returns=[float(v) if v is not None else 0.0 for v in data.get("daily_returns", [])],
        regime_stats=dict(data.get("regime_stats", {})),
        trade_ledger=ledger,
    )


def _resolve_cache_path(cache_key: str, fallback: bool = False) -> Path:
    """Resolve JSON snapshot path for primary (.dash_background_cache) or temp fallback."""
    key = cache_key[:-5] if cache_key.endswith(".json") else cache_key
    filename = f"{key}.json"
    if fallback:
        return Path(tempfile.gettempdir()) / "dash_matrix_cache" / filename
    return PROJECT_ROOT / ".dash_background_cache" / "matrix" / filename


def save_matrix_snapshot(result: MatrixRunResult, cache_key: str = "default_snapshot") -> Path:
    """Save MatrixRunResult to JSON cache with tempdir fallback on IO/permission error."""
    payload = {
        "config": _serialize_config(result.config),
        "rows": [r.to_dict() for r in result.rows],
        "details": {k: _serialize_detail(v) for k, v in result.details.items()},
        "warnings": list(result.warnings),
        "n_trials": int(result.n_trials),
        "generated_at": str(result.generated_at),
        "data_status": str(result.data_status),
    }
    json_str = json.dumps(payload, indent=2, default=str)
    primary_path = _resolve_cache_path(cache_key, fallback=False)
    try:
        primary_path.parent.mkdir(parents=True, exist_ok=True)
        primary_path.write_text(json_str, encoding="utf-8")
        return primary_path
    except (OSError, IOError, PermissionError) as exc:
        logger.warning("Primary cache write failed at %s (%s); trying temp fallback", primary_path, exc)
        fallback_path = _resolve_cache_path(cache_key, fallback=True)
        fallback_path.parent.mkdir(parents=True, exist_ok=True)
        fallback_path.write_text(json_str, encoding="utf-8")
        return fallback_path


def load_matrix_snapshot(cache_key: str = "default_snapshot") -> MatrixRunResult | None:
    """Load cached MatrixRunResult from primary or fallback path if valid."""
    for fallback in (False, True):
        path = _resolve_cache_path(cache_key, fallback=fallback)
        if not path.is_file():
            continue
        try:
            with open(path, "r", encoding="utf-8") as f:
                payload = json.load(f)
            config = _deserialize_config(payload["config"])
            rows = [StrategyWindowRow(**r) for r in payload.get("rows", [])]
            details = {k: _deserialize_detail(v) for k, v in payload.get("details", {}).items()}
            return MatrixRunResult(
                config=config,
                rows=rows,
                details=details,
                warnings=list(payload.get("warnings", [])),
                n_trials=int(payload.get("n_trials", 0)),
                generated_at=str(payload.get("generated_at", "")),
                data_status=str(payload.get("data_status", "VALID")),
            )
        except Exception as exc:
            logger.warning("Failed loading snapshot at %s: %s", path, exc)
    return None


def _run_asset_class_runners(
    bundle: MatrixMarketBundle, config: MatrixConfig
) -> tuple[list[StrategyWindowRow], dict[str, StrategyDetail]]:
    """Dispatch configured asset classes to their respective matrix runners."""
    rows: list[StrategyWindowRow] = []
    details: dict[str, StrategyDetail] = {}
    asset_classes = set(config.asset_classes)

    fx_pairs = [p for p in config.fx_pairs if p in bundle.fx] + [p for p in bundle.fx if p not in config.fx_pairs]
    if "FX Spot" in asset_classes:
        for pair in fx_pairs:
            r_list, d_map = run_fx_spot_matrix(bundle.fx[pair], config)
            rows.extend(r_list)
            details.update(d_map)

    if "FX Options" in asset_classes:
        for pair in fx_pairs:
            r_list, d_map = run_fx_option_matrix(bundle.fx[pair], config)
            rows.extend(r_list)
            details.update(d_map)

    curves = [c for c in config.rates_curves if c in bundle.rates] + [
        c for c in bundle.rates if c not in config.rates_curves
    ]
    if "Rates" in asset_classes:
        for curve in curves:
            r_list, d_map = run_rates_fly_matrix(bundle.rates[curve], config)
            rows.extend(r_list)
            details.update(d_map)

    return rows, details


def _recompute_cross_matrix_dsr(
    rows: list[StrategyWindowRow], details: dict[str, StrategyDetail]
) -> int:
    """Recompute DSR honestly across all valid strategy rows using total trials."""
    valid_count = len([r for r in rows if r.data_status == "VALID"])
    n_trials = max(1, valid_count)
    for row in rows:
        if row.row_id in details and row.data_status == "VALID":
            daily_rets = details[row.row_id].daily_returns
            dsr_res = deflated_sharpe_ratio(daily_rets, n_trials=n_trials, annualization=252)
            row.dsr = sanitize_json_float(float(dsr_res.get("dsr", 0.0)))
    return n_trials


def run_strategy_matrix(
    config: MatrixConfig,
    *,
    dao_client: Any = unified_dao,
    use_cache: bool = False,
    cache_key: str = "default_snapshot",
) -> MatrixRunResult:
    """Execute cross-asset multi-horizon strategy matrix across FX spot, options, and rates."""
    if use_cache:
        cached = load_matrix_snapshot(cache_key)
        if cached is not None:
            if cached.config == config:
                return cached
            logger.info("Cache key %r has mismatched config; re-running matrix", cache_key)

    bundle = load_matrix_market_bundle(config, dao_client=dao_client)
    rows, details = _run_asset_class_runners(bundle, config)
    n_trials = _recompute_cross_matrix_dsr(rows, details)

    valid_rows = [r for r in rows if r.data_status == "VALID"]
    if not rows or not valid_rows:
        data_status = "UNAVAILABLE"
    elif len(valid_rows) < len(rows):
        data_status = "DEGRADED"
    else:
        data_status = "VALID"

    result = MatrixRunResult(
        config=config,
        rows=rows,
        details=details,
        warnings=list(bundle.warnings),
        n_trials=n_trials,
        data_status=data_status,
    )

    if use_cache:
        save_matrix_snapshot(result, cache_key=cache_key)

    return result


def build_horizon_pivot(summary_df: pd.DataFrame, metric: str = "sharpe") -> pd.DataFrame:
    """Pivot summary DataFrame to horizontal horizon format with 1W, 2W, 1M, 3M columns."""
    expected_windows = list(_DEFAULT_WINDOWS)
    if summary_df.empty or metric not in summary_df.columns:
        return pd.DataFrame(columns=expected_windows)

    index_cols = [c for c in _PIVOT_INDEX_COLS if c in summary_df.columns]
    if not index_cols or "window" not in summary_df.columns:
        return pd.DataFrame(columns=index_cols + expected_windows)

    pivot = summary_df.pivot_table(
        index=index_cols,
        columns="window",
        values=metric,
        aggfunc="first",
    ).reset_index()
    pivot.columns.name = None

    for w in expected_windows:
        if w not in pivot.columns:
            pivot[w] = np.nan

    lead_cols = [c for c in pivot.columns if c not in expected_windows]
    return pivot.reindex(columns=lead_cols + expected_windows)


def filter_result_by_regime(result: MatrixRunResult, regime: str) -> pd.DataFrame:
    """Return a DataFrame where each valid row's metrics are re-sliced by regime."""
    if not result.rows:
        return pd.DataFrame()
    sliced_rows: list[StrategyWindowRow] = []
    for row in result.rows:
        if row.row_id in result.details and row.data_status == "VALID":
            sliced_row = slice_detail_by_regime(result.details[row.row_id], row, regime)
            sliced_rows.append(sliced_row)
        else:
            sliced_rows.append(replace(row))
    return pd.DataFrame([r.to_dict() for r in sliced_rows])
