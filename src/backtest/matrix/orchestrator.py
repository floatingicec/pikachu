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

from src.backtest.manifest import (
    CACHE_SCHEMA_VERSION,
    BacktestRunManifest,
    build_run_manifest,
    build_versioned_cache_key,
    compute_config_hash,
)
from src.backtest.matrix.data_loader import (
    _collect_candidate_symbols,
    load_matrix_market_bundle,
)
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
    is_em_fx_pair,
    sanitize_json_float,
)
from src.backtest.validation import (
    bootstrap_performance_ci,
    deflated_sharpe_ratio,
    export_html_tearsheet,
    hansen_spa_bootstrap,
    probability_of_backtest_overfitting,
)
from src.backtest.validation_pillars import (
    evaluate_strategy_promotion,
    run_crisis_and_regime_stress,
)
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


def _sanitize_json_obj(obj: Any) -> Any:
    """Recursively convert NaN/Inf floats to None for strict RFC-8259 JSON (allow_nan=False)."""
    if isinstance(obj, float):
        return obj if np.isfinite(obj) else None
    if isinstance(obj, (np.floating,)):
        val = float(obj)
        return val if np.isfinite(val) else None
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, dict):
        return {k: _sanitize_json_obj(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_sanitize_json_obj(v) for v in obj]
    return obj


def _serialize_detail(detail: StrategyDetail) -> dict[str, Any]:
    """Serialize StrategyDetail to a JSON-safe dictionary."""
    ledger_records: list[dict[str, Any]] = []
    if isinstance(detail.trade_ledger, pd.DataFrame) and not detail.trade_ledger.empty:
        ledger_records = _sanitize_json_obj(detail.trade_ledger.to_dict(orient="records"))
    return {
        "row_id": detail.row_id,
        "dates": list(detail.dates),
        "native_equity": [sanitize_json_float(v) for v in detail.native_equity],
        "vol_target_equity": [sanitize_json_float(v) for v in detail.vol_target_equity],
        "drawdown_pct": [sanitize_json_float(v) for v in detail.drawdown_pct],
        "daily_returns": [sanitize_json_float(v) for v in detail.daily_returns],
        "regime_stats": _sanitize_json_obj(detail.regime_stats),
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


_SNAPSHOT_MEMORY_CACHE: dict[str, MatrixRunResult] = {}


def _normalize_cache_key(cache_key: str) -> str:
    """Strip .json extension from a snapshot cache key."""
    key = str(cache_key)
    return key[:-5] if key.endswith(".json") else key


def _resolve_cache_path(cache_key: str, fallback: bool = False) -> Path:
    """Resolve JSON snapshot path for primary (.dash_background_cache) or temp fallback."""
    key = _normalize_cache_key(cache_key)
    filename = f"{key}.json"
    if fallback:
        return Path(tempfile.gettempdir()) / "dash_matrix_cache" / filename
    return PROJECT_ROOT / ".dash_background_cache" / "matrix" / filename


def _write_rows_parquet(path: Path, rows: list[StrategyWindowRow]) -> str | None:
    """Persist matrix summary rows to companion Parquet beside strict JSON metadata."""
    if not rows:
        return None
    pq_path = path.with_suffix(".rows.parquet")
    try:
        pd.DataFrame([r.to_dict() for r in rows]).to_parquet(pq_path, index=False)
        return pq_path.name
    except Exception as exc:
        logger.debug("Companion Parquet write skipped for %s: %s", pq_path, exc)
        return None


def _build_snapshot_payload(result: MatrixRunResult) -> dict[str, Any]:
    """Serialize MatrixRunResult into versioned strict-JSON snapshot payload."""
    cfg_hash = (
        result.manifest.config_hash
        if isinstance(result.manifest, BacktestRunManifest)
        else compute_config_hash(result.config)
    )
    pub_ts = str(result.generated_at or "")
    return {
        "schema_version": CACHE_SCHEMA_VERSION,
        "config_hash": cfg_hash,
        "dao_max_publish_ts": pub_ts,
        "versioned_cache_key": build_versioned_cache_key(cfg_hash, pub_ts, CACHE_SCHEMA_VERSION),
        "config": _serialize_config(result.config),
        "rows": [r.to_dict() for r in result.rows],
        "details": {k: _serialize_detail(v) for k, v in result.details.items()},
        "warnings": list(result.warnings),
        "n_trials": int(result.n_trials),
        "generated_at": pub_ts,
        "data_status": str(result.data_status),
        "data_snapshot_ids": list(result.data_snapshot_ids),
        "data_grading": int(result.data_grading),
        "pit_warnings": list(result.pit_warnings),
        "validation_report": _sanitize_json_obj(result.validation_report),
        "manifest": result.manifest.to_dict() if isinstance(result.manifest, BacktestRunManifest) else None,
    }


def save_matrix_snapshot(result: MatrixRunResult, cache_key: str = "default_snapshot") -> Path:
    """Save MatrixRunResult to memory cache, strict JSON metadata, and companion Parquet."""
    key = _normalize_cache_key(cache_key)
    _SNAPSHOT_MEMORY_CACHE[key] = result
    payload = _build_snapshot_payload(result)
    primary_path = _resolve_cache_path(key, fallback=False)
    for target in (primary_path, _resolve_cache_path(key, fallback=True)):
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            pq_name = _write_rows_parquet(target, result.rows)
            if pq_name:
                payload["rows_parquet"] = pq_name
            json_str = json.dumps(payload, indent=2, default=str, allow_nan=False)
            target.write_text(json_str, encoding="utf-8")
            return target
        except (OSError, IOError, PermissionError) as exc:
            if target == primary_path:
                logger.warning("Primary cache write failed at %s (%s); trying temp fallback", target, exc)
                continue
            raise
    return primary_path


def _load_rows_from_payload(payload: dict[str, Any], json_path: Path) -> list[StrategyWindowRow]:
    raw_rows = payload.get("rows")
    if isinstance(raw_rows, list) and raw_rows:
        return [StrategyWindowRow(**r) for r in raw_rows]
    pq_name = payload.get("rows_parquet")
    if pq_name:
        pq_path = json_path.parent / str(pq_name)
        if pq_path.is_file():
            df_rows = pd.read_parquet(pq_path)
            return [StrategyWindowRow(**_sanitize_json_obj(r)) for r in df_rows.to_dict(orient="records")]
    return []


def load_matrix_snapshot(cache_key: str = "default_snapshot") -> MatrixRunResult | None:
    """Load cached MatrixRunResult from memory cache or versioned Parquet+JSON snapshot."""
    key = _normalize_cache_key(cache_key)
    mem_hit = _SNAPSHOT_MEMORY_CACHE.get(key)
    if mem_hit is not None:
        return mem_hit
    for fallback in (False, True):
        path = _resolve_cache_path(key, fallback=fallback)
        if not path.is_file():
            continue
        try:
            with open(path, "r", encoding="utf-8") as f:
                payload = json.load(f)
            config = _deserialize_config(payload["config"])
            rows = _load_rows_from_payload(payload, path)
            details = {k: _deserialize_detail(v) for k, v in payload.get("details", {}).items()}
            raw_manifest = payload.get("manifest")
            manifest = BacktestRunManifest.model_validate(raw_manifest) if isinstance(raw_manifest, dict) else None
            res = MatrixRunResult(
                config=config,
                rows=rows,
                details=details,
                warnings=list(payload.get("warnings", [])),
                n_trials=int(payload.get("n_trials", 0)),
                generated_at=str(payload.get("generated_at", "")),
                data_status=str(payload.get("data_status", "VALID")),
                data_snapshot_ids=list(payload.get("data_snapshot_ids", [])),
                data_grading=int(payload.get("data_grading", 1)),
                pit_warnings=list(payload.get("pit_warnings", [])),
                validation_report=payload.get("validation_report"),
                manifest=manifest,
            )
            _SNAPSHOT_MEMORY_CACHE[key] = res
            return res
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
    """Recompute DSR honestly across all valid strategy rows using total trials and trial SR variance."""
    valid_rows = [r for r in rows if r.data_status == "VALID" and r.row_id in details]
    n_trials = max(1, len(valid_rows))
    sr_daily: list[float] = []
    for row in valid_rows:
        arr = np.asarray(details[row.row_id].daily_returns, dtype=float)
        arr = arr[np.isfinite(arr)]
        if len(arr) > 1:
            sd = float(np.std(arr, ddof=1))
            if sd > 1e-12:
                sr_daily.append(float(np.mean(arr)) / sd)
    trials_sr_var = float(np.var(sr_daily, ddof=1)) if len(sr_daily) > 1 else None
    for row in valid_rows:
        dsr_res = deflated_sharpe_ratio(
            details[row.row_id].daily_returns,
            n_trials=n_trials,
            annualization=252,
            trials_sr_var=trials_sr_var,
        )
        row.dsr = sanitize_json_float(float(dsr_res.get("dsr", 0.0)))
    return n_trials


def _detail_return_series(detail: StrategyDetail) -> pd.Series:
    n = min(len(detail.dates), len(detail.daily_returns))
    if n == 0:
        return pd.Series(dtype=float)
    idx = pd.to_datetime(detail.dates[:n], errors="coerce")
    s = pd.Series(np.asarray(detail.daily_returns[:n], dtype=float), index=idx)
    return s[s.index.notna()].dropna()


def _resolve_matrix_tc_bps(top_row: StrategyWindowRow, config: MatrixConfig) -> float:
    """Resolve baseline one-way transaction cost in bps by asset class and G10/EM currency."""
    if top_row.asset_class == "Rates":
        return float(config.rates_tc_bps)
    spot_bps = float(config.em_spot_tc_bps if is_em_fx_pair(top_row.instrument) else config.spot_tc_bps)
    if top_row.asset_class == "FX Options":
        return max(spot_bps, float(config.option_tc_vol_pts) * 20.0)
    return spot_bps


def _run_matrix_cost_stress(
    top_row: StrategyWindowRow,
    rets: pd.Series,
    config: MatrixConfig,
    multipliers: tuple[float, ...],
    n_trials: int,
) -> dict[str, Any]:
    from src.backtest.validation_pillars import _compute_slice_kpis, _estimate_breakeven_multiplier, _pick_2x_cost_row

    arr = rets.to_numpy(dtype=float)
    if len(arr) < 5:
        return {"data_status": "UNAVAILABLE", "rows": [], "survives_2x": False, "breakeven_cost_multiplier": None}
    base_bps = _resolve_matrix_tc_bps(top_row, config)
    base_drag = (base_bps / 10000.0) * (max(1, int(top_row.n_trades)) * 2.0 / float(len(arr)))
    rows_out: list[dict[str, Any]] = []
    for mult in multipliers:
        adj = arr - (float(mult) - 1.0) * base_drag
        kpi = _compute_slice_kpis(adj)
        dsr = deflated_sharpe_ratio(adj, n_trials=max(1, n_trials), annualization=252)
        rows_out.append({
            "multiplier": float(mult), "total_cost_bps": round(base_bps * float(mult), 2),
            "sharpe": kpi["sharpe"], "total_return": kpi["total_return"],
            "max_drawdown": kpi["max_drawdown"], "dsr": float(dsr.get("dsr", 0.0)),
        })
    row_2x = _pick_2x_cost_row(rows_out)
    return {
        "data_status": "VALID", "rows": rows_out,
        "survives_2x": bool(row_2x is not None and float(row_2x["sharpe"]) > 0.0),
        "breakeven_cost_multiplier": _estimate_breakeven_multiplier(rows_out),
    }


def _run_matrix_randomized_windows(
    panel: pd.DataFrame, *, n_draws: int = 60, seed: int = 42
) -> dict[str, Any]:
    from src.backtest.validation_pillars import _compute_slice_kpis, _summarize_distribution

    n_bars, n_cols = panel.shape
    min_win = min(126, max(20, n_bars // 3))
    if n_bars < min_win or n_cols < 1:
        return {"data_status": "UNAVAILABLE", "n_valid_draws": 0, "pct_positive_sharpe": 0.0, "draws": []}
    rng = np.random.default_rng(seed)
    hi_win = min(252, n_bars)
    draws: list[dict[str, Any]] = []
    for _ in range(max(1, int(n_draws))):
        k = int(rng.integers(1, n_cols + 1))
        cols = rng.choice(n_cols, size=k, replace=False)
        win_len = int(rng.integers(min_win, hi_win + 1))
        t0 = int(rng.integers(0, max(1, n_bars - win_len + 1)))
        sl = panel.iloc[t0 : t0 + win_len, cols].mean(axis=1).dropna()
        if len(sl) < 10:
            continue
        draws.append({"start_date": str(sl.index[0])[:10], "end_date": str(sl.index[-1])[:10], **_compute_slice_kpis(sl.to_numpy(dtype=float))})
    if not draws:
        return {"data_status": "UNAVAILABLE", "n_valid_draws": 0, "pct_positive_sharpe": 0.0, "draws": []}
    sh_v = np.asarray([d["sharpe"] for d in draws], dtype=float)
    return {
        "data_status": "VALID", "n_valid_draws": len(draws), "pct_positive_sharpe": float(np.mean(sh_v > 0.0)),
        "sharpe": _summarize_distribution(sh_v), "draws": draws,
    }


def _build_guarded_matrix_panel(
    valid_rows: list[StrategyWindowRow], details: dict[str, StrategyDetail]
) -> tuple[pd.DataFrame, list[str]]:
    """Build aligned matrix return panel, dropping short-history rows (<50% max_len) when >=2 remain."""
    series_map = {r.row_id: _detail_return_series(details[r.row_id]) for r in valid_rows}
    series_map = {k: s for k, s in series_map.items() if len(s) > 0}
    if not series_map:
        return pd.DataFrame(), []
    max_len = max(len(s) for s in series_map.values())
    min_req = max(20, int(0.5 * max_len))
    kept = {k: s for k, s in series_map.items() if len(s) >= min_req}
    panel_warnings: list[str] = []
    if len(kept) >= 2:
        dropped = [k for k in series_map if k not in kept]
        if dropped:
            msg = f"Dropped short-history rows from aligned panel (<{min_req} bars): {', '.join(dropped)}"
            logger.warning(msg)
            panel_warnings.append(msg)
        series_map = kept
    return pd.DataFrame(series_map).dropna(how="all").fillna(0.0), panel_warnings


def _run_tiered_matrix_validation(
    result: MatrixRunResult, config: MatrixConfig
) -> dict[str, Any]:
    """Run fast or full institutional validation across the matrix output."""
    from src.backtest.validation_pillars import _pick_2x_cost_row

    valid_rows = [r for r in result.rows if r.data_status == "VALID" and r.row_id in result.details]
    if not valid_rows:
        return {"tier": config.validation_tier, "data_status": "UNAVAILABLE", "warning": "No valid matrix rows."}
    top_row = max(valid_rows, key=lambda r: float(r.sharpe) if r.sharpe is not None else -1e9)
    top_rets = _detail_return_series(result.details[top_row.row_id])
    panel, panel_warnings = _build_guarded_matrix_panel(valid_rows, result.details)
    is_full = config.validation_tier == "full"
    boot = bootstrap_performance_ci(top_rets, method="stationary", n_bootstrap=1000 if is_full else 200, seed=42)
    crisis = run_crisis_and_regime_stress(top_rets)
    cost = _run_matrix_cost_stress(top_row, top_rets, config, (1.0, 2.0, 3.0, 5.0) if is_full else (1.0, 2.0, 3.0), result.n_trials)
    pbo = probability_of_backtest_overfitting(panel) if panel.shape[1] >= 2 else {"pbo": float("nan"), "gate_status": "UNAVAILABLE"}
    rand_wf = _run_matrix_randomized_windows(panel, n_draws=60, seed=42) if is_full else None
    spa = hansen_spa_bootstrap(-panel.to_numpy(dtype=float), np.zeros(len(panel)), n_bootstrap=300, seed=42) if is_full and len(panel) >= 10 else None
    row_2x = _pick_2x_cost_row(cost.get("rows", []))
    is_curve_proxy = any("CURVE_PROXY" in str(w) for w in list(result.pit_warnings or ()) + list(result.warnings or ()))
    decision = evaluate_strategy_promotion(
        data_status=result.data_status, grading=result.data_grading, n_obs=len(top_rets),
        sharpe=float(top_row.sharpe or 0.0), dsr=top_row.dsr,
        pbo=float(pbo["pbo"]) if np.isfinite(pbo.get("pbo", float("nan"))) else None,
        bootstrap_p_value=float(boot["p_value"]) if boot.get("data_status") == "VALID" else None,
        spa_p_value=float(spa["p_value"]) if spa is not None else None,
        randomized_wf_pct_positive=float(rand_wf["pct_positive_sharpe"]) if (rand_wf and rand_wf.get("data_status") == "VALID") else None,
        cost_stress_2x_sharpe=float(row_2x["sharpe"]) if row_2x is not None else None,
        is_curve_proxy=is_curve_proxy,
    )
    return _sanitize_json_obj({
        "tier": config.validation_tier, "data_status": "VALID", "top_row_id": top_row.row_id,
        "panel_warnings": panel_warnings,
        "bootstrap": boot, "crisis_stress": crisis, "cost_stress": cost, "pbo": pbo,
        "randomized_wf": rand_wf, "spa": spa, "promotion_decision": decision.model_dump(),
    })


def export_matrix_html_tearsheet(
    result: MatrixRunResult,
    *,
    row_id: str | None = None,
    output_path: Path | str | None = None,
) -> str:
    """Export standalone HTML5 tearsheet for a matrix row with PIT snapshots & PromotionDecision."""
    valid_rows = [r for r in result.rows if r.row_id in result.details]
    if not valid_rows:
        raise ValueError("MatrixRunResult has no rows with detail series to export.")
    target = next((r for r in valid_rows if r.row_id == row_id), None) if row_id else max(valid_rows, key=lambda r: float(r.sharpe) if r.sharpe is not None else -1e9)
    if target is None:
        raise ValueError(f"row_id={row_id!r} not found in MatrixRunResult.")
    detail = result.details[target.row_id]
    rets = _detail_return_series(detail)
    eq = pd.Series(np.cumprod(1.0 + rets.to_numpy(dtype=float)) * 100000.0, index=rets.index)
    rep = result.validation_report or {}
    return export_html_tearsheet(
        rets, equity_curve=eq, title=f"Strategy Matrix Tearsheet — {target.row_id}",
        dsr_result={"dsr": target.dsr, "n_trials": result.n_trials} if target.dsr is not None else None,
        pbo_result=rep.get("pbo"), bootstrap_result=rep.get("bootstrap"),
        data_snapshot_ids=result.data_snapshot_ids, data_grading=result.data_grading,
        promotion_decision=rep.get("promotion_decision"), stress_result=rep.get("crisis_stress"),
        randomized_wf_result=rep.get("randomized_wf"), pit_warnings=result.pit_warnings,
        manifest=result.manifest,
        output_path=output_path,
    )


def _latest_detail_date(result: MatrixRunResult) -> dt.date | None:
    """Return the latest observation date present across cached strategy details."""
    latest: dt.date | None = None
    for detail in result.details.values():
        if not detail.dates:
            continue
        raw = str(detail.dates[-1])[:10]
        try:
            parsed = dt.date.fromisoformat(raw)
        except ValueError:
            continue
        if latest is None or parsed > latest:
            latest = parsed
    return latest


def _has_new_market_data_since(
    dao_client: Any,
    config: MatrixConfig,
    after_date: dt.date,
) -> bool:
    """Return True if canonical DB has any matrix-relevant bar in (after_date, config.end_date]."""
    if not hasattr(dao_client, "canonical_connection"):
        return True
    symbols = _collect_candidate_symbols(config)
    if not symbols:
        return True
    try:
        from sqlalchemy import bindparam, text

        with dao_client.canonical_connection() as conn:
            dp_query = text(
                "SELECT 1 FROM daily_prices "
                "WHERE trade_date > :after_dt AND trade_date <= :end_dt "
                "AND symbol IN :syms LIMIT 1"
            ).bindparams(bindparam("syms", expanding=True))
            if (
                conn.execute(
                    dp_query,
                    {"after_dt": after_date, "end_dt": config.end_date, "syms": list(symbols)},
                ).first()
                is not None
            ):
                return True
            if "FX Spot" in config.asset_classes or "FX Options" in config.asset_classes:
                try:
                    fwd_query = text(
                        "SELECT 1 FROM fx_forwards "
                        "WHERE quote_date > :after_dt AND quote_date <= :end_dt LIMIT 1"
                    )
                    if conn.execute(fwd_query, {"after_dt": after_date, "end_dt": config.end_date}).first() is not None:
                        return True
                except Exception:
                    pass
        return False
    except Exception as exc:
        logger.debug("Matrix cache freshness probe failed closed (%s); re-running matrix", exc)
        return True


def _is_rollover_cache_equivalent(
    cached: MatrixRunResult,
    config: MatrixConfig,
    dao_client: Any,
) -> bool:
    """Return True iff only end_date rolled forward and DB has no newer market observations."""
    if not cached.rows or cached.data_status == "UNAVAILABLE":
        return False
    if config.end_date <= cached.config.end_date:
        return False
    if replace(cached.config, end_date=config.end_date) != config:
        return False
    data_horizon = _latest_detail_date(cached)
    if data_horizon is None:
        return False
    after_date = min(cached.config.end_date, data_horizon)
    return not _has_new_market_data_since(dao_client, config, after_date)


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
            if _is_rollover_cache_equivalent(cached, config, dao_client):
                logger.info(
                    "Cache key %r end_date rolled (%s -> %s) with no newer market bars; reusing snapshot",
                    cache_key,
                    cached.config.end_date,
                    config.end_date,
                )
                promoted = replace(cached, config=config)
                save_matrix_snapshot(promoted, cache_key=cache_key)
                return promoted
            logger.info("Cache key %r has mismatched config; re-running matrix", cache_key)

    bundle = load_matrix_market_bundle(config, dao_client=dao_client)
    rows, details = _run_asset_class_runners(bundle, config)
    n_trials = _recompute_cross_matrix_dsr(rows, details)

    valid_rows = [r for r in rows if r.data_status == "VALID"]
    if not rows or not valid_rows:
        data_status = "UNAVAILABLE"
    elif len(valid_rows) < len(rows) or int(bundle.data_grading) >= 2:
        data_status = "DEGRADED"
    else:
        data_status = "VALID"

    manifest = build_run_manifest(
        engine_tier="tier2_matrix",
        config=config,
        snapshot_ids=bundle.data_snapshot_ids,
        knowledge_cutoff=config.end_date,
        pit_warnings=bundle.pit_warnings,
        data_grading=int(bundle.data_grading),
        data_status=data_status,
        metadata={"n_trials": n_trials, "validation_tier": config.validation_tier},
    )
    result = MatrixRunResult(
        config=config,
        rows=rows,
        details=details,
        warnings=list(bundle.warnings),
        n_trials=n_trials,
        data_status=data_status,
        data_snapshot_ids=list(bundle.data_snapshot_ids),
        data_grading=int(bundle.data_grading),
        pit_warnings=list(bundle.pit_warnings),
        manifest=manifest,
    )
    if config.validation_tier != "none":
        result.validation_report = _run_tiered_matrix_validation(result, config)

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
