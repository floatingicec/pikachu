# -*- coding: utf-8 -*-
"""Orchestration engine for timestamp-aware Lead-Lag discovery and universe screening."""
from __future__ import annotations

import math
import time
from pathlib import Path
from typing import Any, Optional, Sequence

import pandas as pd

from src.analytics.lead_lag.adapters import load_pair_panel, load_series
from src.analytics.lead_lag.registry import (
    AlignmentInfo,
    PRESET_UNIVERSES,
    SERIES_CATALOG,
    SeriesSpec,
    classify_pair_alignment,
)
from src.analytics.lead_lag.statistics import (
    compute_bidirectional_granger,
    compute_ccf,
    compute_local_projections,
    compute_rolling_lead_lag,
    compute_vecm_price_discovery,
    make_stationary,
)
from src.analytics.lead_lag.validation import (
    benjamini_hochberg_fdr,
    block_bootstrap_ccf_ci,
    classify_verdict,
    expanding_oos_lag_test,
    lag_neighborhood_plateau,
    purged_kfold_lag_r2,
    regime_conditional_lead_lag,
)
from src.data.access.types import DataStatus

_VERDICT_RANK: dict[str, int] = {
    "CONFIRMED_LEAD": 0,
    "WEAK_UNCONFIRMED": 1,
    "REVERSE_LEAD": 2,
    "TZ_GAP_ONLY": 3,
    "STALE_INDEX_LAG": 4,
    "NO_SIGNAL": 5,
    "INSUFFICIENT_DATA": 6,
}


def _default_windows(eff_freq: str, n_obs: int) -> tuple[int, int, int]:
    """Return ``(min_train, rolling_window, block_size)`` scaled safely to ``eff_freq`` & ``n_obs``."""
    if eff_freq == "M":
        return max(12, min(24, n_obs // 2)), max(15, min(24, n_obs // 2)), 3
    if eff_freq == "W":
        return max(18, min(52, n_obs // 2)), max(20, min(52, n_obs // 2)), 4
    return max(25, min(252, n_obs // 2)), max(30, min(252, n_obs // 2)), 10


def _pick_best_lag(ccf_df: pd.DataFrame, lag_mask: pd.Series) -> dict[str, Any]:
    """Pick row with largest ``|hac_t|`` (fallback ``|corr|``) matching ``lag_mask``."""
    sub = ccf_df.loc[lag_mask].dropna(subset=["corr"])
    if sub.empty:
        return {"lag": None, "corr": float("nan"), "hac_t": float("nan"), "hac_p": float("nan")}
    key_col = "hac_t" if sub["hac_t"].notna().any() else "corr"
    best = sub.loc[sub[key_col].abs().idxmax()]
    return {
        "lag": int(best["lag"]),
        "corr": float(best["corr"]),
        "hac_t": float(best["hac_t"]),
        "hac_p": float(best["hac_p"]),
    }


def _extract_ccf_highlights(ccf_df: pd.DataFrame, min_tradable_lag: int) -> dict[str, Any]:
    """Extract raw positive, tradable positive, lag-1, reverse peaks, and searched-lag counts."""
    tr_mask = ccf_df["lag"] >= int(min_tradable_lag)
    rev_mask = ccf_df["lag"] <= -1
    best_raw = _pick_best_lag(ccf_df, ccf_df["lag"] >= 1)
    best_tr = _pick_best_lag(ccf_df, tr_mask)
    best_rev = _pick_best_lag(ccf_df, rev_mask)
    l1 = ccf_df[ccf_df["lag"] == 1]
    l1_t = float(l1["hac_t"].iloc[0]) if not l1.empty else float("nan")
    l1_p = float(l1["hac_p"].iloc[0]) if not l1.empty else float("nan")
    l1_c = float(l1["corr"].iloc[0]) if not l1.empty else float("nan")
    n_tr = max(1, int(ccf_df.loc[tr_mask, "hac_p"].notna().sum()))
    n_rev = max(1, int(ccf_df.loc[rev_mask, "hac_p"].notna().sum()))
    return {"raw": best_raw, "tr": best_tr, "rev": best_rev, "l1_c": l1_c, "l1_t": l1_t, "l1_p": l1_p, "n_tr": n_tr, "n_rev": n_rev}


def _build_unavailable_result(x_id: str, y_id: str, align: Optional[AlignmentInfo], warn: str, eff_freq: str, bfix_cut: Optional[str]) -> dict[str, Any]:
    """Construct fail-closed UNAVAILABLE pair analysis dictionary."""
    summary = {
        "pair": f"{x_id} -> {y_id}", "x_id": x_id, "y_id": y_id, "effective_freq": eff_freq,
        "bfix_cut": bfix_cut or "EOD", "n_obs": 0, "data_status": DataStatus.UNAVAILABLE.value,
        "alignment_status": align.status if align else "UNKNOWN",
        "tradable_min_lag": align.tradable_min_lag if align else 1,
        "best_raw_lag": None, "best_raw_corr": float("nan"),
        "best_tradable_lag": None, "best_tradable_corr": float("nan"),
        "best_tradable_t": float("nan"), "best_tradable_p": float("nan"),
        "lag1_corr": float("nan"), "lag1_hac_t": float("nan"), "lag1_p": float("nan"),
        "best_rev_lag": None, "best_rev_abs_t": float("nan"), "best_rev_p": float("nan"),
        "granger_xy_p": float("nan"), "granger_yx_p": float("nan"),
        "oos_r2": float("nan"), "cw_p": float("nan"), "purged_r2": float("nan"),
        "boot_low": float("nan"), "boot_high": float("nan"),
        "plateau": 0.0, "gg_share_x": float("nan"), "q_fdr": float("nan"),
        "verdict": "INSUFFICIENT_DATA", "warning": warn,
    }
    return {
        "data_status": DataStatus.UNAVAILABLE, "warnings": [warn],
        "x_id": x_id, "y_id": y_id, "x_label": x_id, "y_label": y_id,
        "effective_freq": eff_freq, "bfix_cut": bfix_cut, "alignment": align,
        "stationarity": {}, "summary": summary,
        "ccf_df": pd.DataFrame(), "granger": {}, "irf_df": pd.DataFrame(),
        "vecm": {}, "rolling_df": pd.DataFrame(), "oos": {},
        "boot_ci": (float("nan"), float("nan")), "purged_r2": float("nan"),
        "regime": {}, "plateau": 0.0, "verdict": "INSUFFICIENT_DATA",
    }


def _assemble_summary(
    spec_x: SeriesSpec, spec_y: SeriesSpec, align: AlignmentInfo, eff_freq: str,
    bfix_cut: Optional[str], n_obs: int, hi: dict[str, Any], granger: dict[str, Any],
    oos: dict[str, Any], boot_ci: tuple[float, float], purged_r2: float,
    plateau: float, vecm: dict[str, Any],
) -> dict[str, Any]:
    """Build flat AG-Grid-friendly summary row and assign verdict."""
    row: dict[str, Any] = {
        "pair": f"{spec_x.series_id} -> {spec_y.series_id}",
        "x_id": spec_x.series_id, "y_id": spec_y.series_id,
        "effective_freq": eff_freq, "bfix_cut": bfix_cut or "EOD",
        "n_obs": int(n_obs), "data_status": DataStatus.VALID.value,
        "alignment_status": align.status, "tradable_min_lag": int(align.tradable_min_lag),
        "best_raw_lag": hi["raw"]["lag"], "best_raw_corr": hi["raw"]["corr"],
        "best_tradable_lag": hi["tr"]["lag"], "best_tradable_corr": hi["tr"]["corr"],
        "best_tradable_t": hi["tr"]["hac_t"], "best_tradable_p": hi["tr"]["hac_p"],
        "n_tradable_lags": hi["n_tr"], "n_rev_lags": hi["n_rev"],
        "best_tradable_p_adj": (
            float(1.0 - (1.0 - max(0.0, min(1.0, hi["tr"]["hac_p"]))) ** hi["n_tr"])
            if math.isfinite(hi["tr"]["hac_p"]) else float("nan")
        ),
        "lag1_corr": hi["l1_c"], "lag1_hac_t": hi["l1_t"], "lag1_p": hi["l1_p"],
        "best_rev_lag": hi["rev"]["lag"],
        "best_rev_abs_t": abs(hi["rev"]["hac_t"]) if math.isfinite(hi["rev"]["hac_t"]) else float("nan"),
        "best_rev_p": hi["rev"]["hac_p"],
        "granger_xy_p": granger["x_to_y"]["min_p"], "granger_yx_p": granger["y_to_x"]["min_p"],
        "oos_r2": oos["oos_r2"], "cw_p": oos["cw_p"], "purged_r2": purged_r2,
        "boot_low": boot_ci[0], "boot_high": boot_ci[1],
        "plateau": plateau, "gg_share_x": vecm.get("gg_share_x", float("nan")),
        "q_fdr": float("nan"), "warning": align.warning,
    }
    row["verdict"] = classify_verdict(row)
    return row


class LeadLagEngine:
    """Timestamp-aware multi-method Lead-Lag discovery engine with bounded TTL cache."""

    def __init__(
        self,
        engine: Any | None = None,
        korea_db_path: str | Path | None = None,
        cache_ttl_sec: float = 600.0,
        max_cache_entries: int = 32,
    ) -> None:
        self._engine = engine
        self._korea_db_path = korea_db_path
        self._ttl = float(cache_ttl_sec)
        self._max_entries = max(1, int(max_cache_entries))
        self._cache: dict[tuple[Any, ...], tuple[float, Any]] = {}

    def _cache_get(self, key: tuple[Any, ...]) -> Optional[Any]:
        entry = self._cache.get(key)
        if entry is None:
            return None
        ts, payload = entry
        if (time.time() - ts) > self._ttl:
            self._cache.pop(key, None)
            return None
        return payload

    def _cache_put(self, key: tuple[Any, ...], payload: Any) -> None:
        now = time.time()
        expired = [k for k, (ts, _) in self._cache.items() if (now - ts) > self._ttl]
        for k in expired:
            self._cache.pop(k, None)
        while len(self._cache) >= self._max_entries:
            oldest = min(self._cache.items(), key=lambda kv: kv[1][0])[0]
            self._cache.pop(oldest, None)
        self._cache[key] = (now, payload)

    @staticmethod
    def list_series() -> list[dict[str, Any]]:
        """Return catalog metadata records for UI/API discovery."""
        return [
            {
                "series_id": s.series_id, "label": s.label, "source": s.source,
                "frequency": s.frequency, "transform": s.transform,
                "close_clock_utc": s.close_clock_utc, "pub_lag_days": s.pub_lag_days,
                "category": s.category, "bfix_prefix": s.bfix_prefix,
            }
            for s in SERIES_CATALOG.values()
        ]

    @staticmethod
    def preset_universes() -> dict[str, dict[str, Any]]:
        """Return configured preset universe definitions."""
        return dict(PRESET_UNIVERSES)

    def _load_vix_optional(self, start: Any, as_of: Any) -> Optional[pd.Series]:
        """Attempt read-only VIX load for regime split; fail softly to None."""
        try:
            ser = load_series(SERIES_CATALOG["VIX"], start=start, as_of=as_of, engine=self._engine)
            return ser if not ser.empty else None
        except Exception:
            return None

    def _compute_pair_bundle(
        self, spec_x: SeriesSpec, spec_y: SeriesSpec, panel: pd.DataFrame,
        align: AlignmentInfo, max_lag: int, bfix_cut: Optional[str],
        vix_series: Optional[pd.Series], warnings_list: list[str],
    ) -> dict[str, Any]:
        """Run full econometric and 5-method validation battery on aligned ``panel``."""
        eff_freq = str(panel.attrs.get("effective_freq", "D"))
        st_x = make_stationary(panel["x"], spec_x.transform)
        st_y = make_stationary(panel["y"], spec_y.transform)
        sdf = pd.concat([st_x.series.rename("x"), st_y.series.rename("y")], axis=1, join="inner").dropna()
        n_obs = len(sdf)
        if n_obs < 25:
            return _build_unavailable_result(spec_x.series_id, spec_y.series_id, align, f"Insufficient stationary obs ({n_obs} < 25).", eff_freq, bfix_cut)
        eff_lag = max(align.tradable_min_lag, min(int(max_lag), max(2, n_obs // 6)))
        ccf_df = compute_ccf(sdf["x"], sdf["y"], max_lag=eff_lag)
        hi = _extract_ccf_highlights(ccf_df, align.tradable_min_lag)
        eval_lag = int(hi["tr"]["lag"]) if hi["tr"]["lag"] is not None else int(align.tradable_min_lag)
        granger = compute_bidirectional_granger(sdf["x"], sdf["y"], max_lag=min(5, eff_lag), level_x=panel["x"], level_y=panel["y"])
        irf_df = compute_local_projections(sdf["x"], sdf["y"], max_horizon=eff_lag, control_lags=min(2, max(1, eff_lag - 1)))
        vecm = compute_vecm_price_discovery(panel["x"], panel["y"])
        min_tr, roll_w, blk = _default_windows(eff_freq, n_obs)
        rolling_df = compute_rolling_lead_lag(sdf["x"], sdf["y"], lag=eval_lag, window=roll_w, step=max(1, roll_w // 40))
        oos = expanding_oos_lag_test(sdf["x"], sdf["y"], min_lag=eval_lag, max_lag=eval_lag, min_train=min_tr, refit_step=5 if eff_freq == "D" else 1)
        boot_ci = block_bootstrap_ccf_ci(sdf["x"], sdf["y"], lag=eval_lag, n_boot=300, block_size=blk, seed=42)
        purged_r2 = purged_kfold_lag_r2(sdf["x"], sdf["y"], min_lag=eval_lag, max_lag=eval_lag, n_splits=5, purge=blk, embargo=blk)
        regime = regime_conditional_lead_lag(sdf["x"], sdf["y"], vix_series, lag=eval_lag)
        plateau = lag_neighborhood_plateau(ccf_df, eval_lag, t_thresh=1.5)
        summary = _assemble_summary(spec_x, spec_y, align, eff_freq, bfix_cut, n_obs, hi, granger, oos, boot_ci, purged_r2, plateau, vecm)
        return {
            "data_status": DataStatus.VALID, "warnings": warnings_list,
            "x_id": spec_x.series_id, "y_id": spec_y.series_id, "x_label": spec_x.label, "y_label": spec_y.label,
            "effective_freq": eff_freq, "bfix_cut": bfix_cut, "alignment": align,
            "stationarity": {"x": st_x, "y": st_y}, "summary": summary,
            "ccf_df": ccf_df, "granger": granger, "irf_df": irf_df, "vecm": vecm,
            "rolling_df": rolling_df, "oos": oos, "boot_ci": boot_ci,
            "purged_r2": purged_r2, "regime": regime, "plateau": plateau, "verdict": summary["verdict"],
        }

    def analyze_pair(
        self,
        x_id: str,
        y_id: str,
        *,
        freq: str = "D",
        max_lag: int = 10,
        lookback_days: int = 1825,
        bfix_cut: Optional[str] = None,
        as_of: Any | None = None,
        vix_series: Optional[pd.Series] = None,
        sync_only: bool = False,
    ) -> dict[str, Any]:
        """Analyze lead-lag relationship from ``x_id`` (leader) to ``y_id`` (follower)."""
        cut_norm = None if (bfix_cut is None or str(bfix_cut).strip().upper() in ("", "EOD", "BGN")) else str(bfix_cut).strip().upper()
        ckey = ("pair", x_id, y_id, freq, int(max_lag), int(lookback_days), cut_norm, str(as_of), bool(sync_only), vix_series is not None)
        if vix_series is None:
            cached = self._cache_get(ckey)
            if cached is not None:
                return cached
        if x_id not in SERIES_CATALOG or y_id not in SERIES_CATALOG:
            return _build_unavailable_result(x_id, y_id, None, f"Unknown series_id: {x_id!r} or {y_id!r}.", freq, cut_norm)
        spec_x, spec_y = SERIES_CATALOG[x_id], SERIES_CATALOG[y_id]
        align = classify_pair_alignment(spec_x, spec_y, bfix_cut=cut_norm)
        anchor = pd.Timestamp(as_of).normalize() if as_of is not None else pd.Timestamp.now().normalize()
        start = (anchor - pd.Timedelta(days=int(lookback_days))) if int(lookback_days) > 0 else None
        try:
            panel = load_pair_panel(spec_x, spec_y, freq=freq, start=start, as_of=as_of, bfix_cut=cut_norm, engine=self._engine, korea_db_path=self._korea_db_path)
        except Exception as exc:
            return _build_unavailable_result(x_id, y_id, align, f"Adapter error: {exc}", freq, cut_norm)
        if panel.empty:
            return _build_unavailable_result(x_id, y_id, align, f"No overlapping observations for {x_id} vs {y_id}.", freq, cut_norm)
        warns = [align.warning] if align.warning else []
        eff_freq = str(panel.attrs.get("effective_freq", freq))
        if eff_freq != str(freq).upper():
            warns.append(f"Auto-aligned mixed frequencies to '{eff_freq}' (zero daily ffill).")
        vix = vix_series if vix_series is not None else (self._load_vix_optional(start, as_of) if eff_freq == "D" else None)
        result = self._compute_pair_bundle(spec_x, spec_y, panel, align, max_lag, cut_norm, vix, warns)
        if vix_series is None:
            self._cache_put(ckey, result)
        return result

    @staticmethod
    def _build_kpis(rows: list[dict[str, Any]]) -> dict[str, int]:
        """Compute summary KPI counts across screened pairs."""
        verdicts = [str(r.get("verdict") or "") for r in rows]
        return {
            "total": len(rows),
            "valid": sum(1 for r in rows if r.get("data_status") == DataStatus.VALID.value),
            "confirmed": sum(1 for v in verdicts if v == "CONFIRMED_LEAD"),
            "tz_gap": sum(1 for v in verdicts if v == "TZ_GAP_ONLY"),
            "stale_index": sum(1 for v in verdicts if v == "STALE_INDEX_LAG"),
            "reverse": sum(1 for v in verdicts if v == "REVERSE_LEAD"),
        }

    def screen_universe(
        self,
        preset_key: str,
        *,
        pairs: Optional[Sequence[tuple[str, str]]] = None,
        freq: Optional[str] = None,
        max_lag: Optional[int] = None,
        lookback_days: int = 1825,
        bfix_cut: Optional[str] = None,
        as_of: Any | None = None,
        sync_only: bool = True,
    ) -> dict[str, Any]:
        """Screen a preset or custom list of pairs with BH-FDR across the universe."""
        preset = PRESET_UNIVERSES.get(preset_key, {})
        pair_list = list(pairs) if pairs is not None else list(preset.get("pairs") or [])
        use_freq = str(freq or preset.get("default_freq") or "D").upper()
        use_lag = int(max_lag if max_lag is not None else preset.get("default_max_lag", 10))
        use_cut = bfix_cut if bfix_cut is not None else preset.get("default_bfix_cut")
        if not pair_list:
            return {"data_status": DataStatus.UNAVAILABLE, "warnings": [f"Unknown or empty preset: {preset_key!r}"], "preset_key": preset_key, "bfix_cut": use_cut, "leaderboard_df": pd.DataFrame(), "rows": [], "pair_results": {}, "kpis": self._build_kpis([])}

        pair_results: dict[str, dict[str, Any]] = {}
        rows: list[dict[str, Any]] = []
        all_warnings: list[str] = []
        for x_id, y_id in pair_list:
            res = self.analyze_pair(x_id, y_id, freq=use_freq, max_lag=use_lag, lookback_days=lookback_days, bfix_cut=use_cut, as_of=as_of, sync_only=sync_only)
            pk = f"{x_id} -> {y_id}"
            pair_results[pk] = res
            rows.append(dict(res["summary"]))
            if res["data_status"] == DataStatus.UNAVAILABLE:
                all_warnings.append(f"{pk}: {res['warnings'][0]}")

        q_vals = benjamini_hochberg_fdr([r.get("best_tradable_p_adj", r["best_tradable_p"]) for r in rows])
        for r, qv in zip(rows, q_vals):
            r["q_fdr"] = qv
            r["verdict"] = classify_verdict(r)
            pair_results[r["pair"]]["summary"]["q_fdr"] = qv
            pair_results[r["pair"]]["summary"]["verdict"] = r["verdict"]
            pair_results[r["pair"]]["verdict"] = r["verdict"]

        rows.sort(key=lambda r: (_VERDICT_RANK.get(r["verdict"], 9), -(abs(r["best_tradable_t"]) if math.isfinite(r.get("best_tradable_t", float("nan"))) else -1.0)))
        kpis = self._build_kpis(rows)
        status = DataStatus.UNAVAILABLE if kpis["valid"] == 0 else (DataStatus.VALID if kpis["valid"] == kpis["total"] else DataStatus.DEGRADED)
        return {
            "data_status": status, "warnings": all_warnings, "preset_key": preset_key,
            "bfix_cut": use_cut, "leaderboard_df": pd.DataFrame(rows),
            "rows": rows, "pair_results": pair_results, "kpis": kpis,
        }
