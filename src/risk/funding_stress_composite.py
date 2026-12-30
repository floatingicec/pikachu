from __future__ import annotations
"""
funding_stress_composite.py — Funding & Liquidity Stress Composite Index

Combines FX carry z-scores and yield differentials into a single
funding stress monitor. All data from SQL (no Bloomberg).

Components
----------
1. **Carry Z-score Stress** — cross-sectional |carry_zscore| average
   (higher = more extreme carry = funding stress)
2. **Carry Direction** — average carry_zscore (+ = long USD carry, - = short)
3. **Cross-sectional Dispersion** — std dev of carry_zscore
   (high = divergence = fragmentation stress)
4. **Composite Score** — equal-weight of all normalized components
"""

import logging
from datetime import date, datetime, timedelta
from typing import Dict, Optional, Tuple

import numpy as np
import pandas as pd

from src.data import dao
from src.data.access.types import DataAccessError

logger = logging.getLogger(__name__)


# ── Thresholds for stress categorisation ────────────────────────────────────
STRESS_THRESHOLDS = [
    (0.0, 0.5, "Low", "#00c853"),
    (0.5, 1.0, "Moderate", "#8bc34a"),
    (1.0, 1.5, "Elevated", "#ffa000"),
    (1.5, 2.0, "High", "#ff6b35"),
    (2.0, float("inf"), "Extreme", "#ff1744"),
]


def _classify_stress(value: float) -> Tuple[str, str]:
    """Return (label, color) for a stress score."""
    for lo, hi, label, color in STRESS_THRESHOLDS:
        if lo <= value < hi:
            return label, color
    return "Extreme", "#ff1744"


def fetch_carry_stress_history(days: int = 365) -> pd.DataFrame:
    """Fetch carry z-score history from fx_carry_analysis.

    Returns DataFrame indexed by date with columns per pair (carry_zscore).
    """
    min_date = date.today() - timedelta(days=days)
    try:
        df = dao.datasets.load(
            "analytics.fx_carry.history",
            filters={"start_date": min_date},
        ).require_usable()
    except DataAccessError as exc:
        logger.info("FX carry history unavailable for funding stress: %s", exc)
        return pd.DataFrame()
    df = df.dropna(subset=["carry_zscore"])

    pivot = df.pivot_table(
        index="analysis_date", columns="pair", values="carry_zscore",
        aggfunc="last",
    ).sort_index().ffill()

    return pivot


_QUOTE_USD_PAIRS: frozenset[str] = frozenset({"EURUSD", "GBPUSD", "AUDUSD", "NZDUSD"})


def _usd_signed_z(pair: str, z: float) -> float:
    """Convert quoted-pair carry z-score into Long-USD-positive convention."""
    clean = str(pair or "").upper().replace("/", "").replace(" CURNCY", "").strip()
    return -float(z) if clean in _QUOTE_USD_PAIRS else float(z)


def compute_composite_stress(carry_pivot: Optional[pd.DataFrame] = None) -> pd.DataFrame:
    """Compute composite funding stress index from carry z-scores.

    Parameters
    ----------
    carry_pivot : DataFrame, optional
        Date-indexed DataFrame with carry_zscore per pair column.
        If None, fetches fresh data.

    Returns
    -------
    DataFrame with columns:
        date, avg_carry_z, avg_abs_carry_z (stress), std_carry_z (dispersion),
        composite_score, stress_label, n_pairs
    """
    if carry_pivot is None or carry_pivot.empty:
        carry_pivot = fetch_carry_stress_history()

    if carry_pivot.empty:
        return pd.DataFrame()

    rows = []
    for dt in carry_pivot.index:
        day_vals = carry_pivot.loc[dt].dropna()
        if len(day_vals) < 2:
            continue

        signed_vals = pd.Series(
            {p: _usd_signed_z(str(p), float(v)) for p, v in day_vals.items()},
            dtype=float,
        )
        avg_z = float(signed_vals.mean())
        avg_abs_z = float(signed_vals.abs().mean())
        std_z = float(signed_vals.std())
        n = int(len(signed_vals))

        # Composite: 50% avg_abs_z + 50% std_z (both normalised to ~same scale)
        composite = 0.5 * min(avg_abs_z / 1.5, 2.0) + 0.5 * min(std_z / 1.0, 2.0)
        composite = round(composite, 3)

        label, _ = _classify_stress(composite)

        rows.append({
            "date": dt,
            "avg_carry_z": round(avg_z, 3),
            "avg_abs_carry_z": round(avg_abs_z, 3),
            "std_carry_z": round(std_z, 3),
            "composite_score": composite,
            "stress_label": label,
            "n_pairs": n,
            "n_long_usd": int((signed_vals > 0).sum()),
            "n_short_usd": int((signed_vals < 0).sum()),
        })

    result = pd.DataFrame(rows)
    if not result.empty:
        result = result.set_index("date")
    return result


def get_latest_stress() -> Dict[str, object]:
    """Return the latest funding stress snapshot as a dict."""
    composite = compute_composite_stress()
    if composite.empty:
        return {"available": False}

    latest = composite.iloc[-1]
    label, color = _classify_stress(latest["composite_score"])

    return {
        "available": True,
        "date": str(latest.name.date()) if hasattr(latest.name, "date") else str(latest.name),
        "composite_score": float(latest["composite_score"]),
        "stress_label": label,
        "stress_color": color,
        "avg_carry_z": float(latest["avg_carry_z"]),
        "avg_abs_carry_z": float(latest["avg_abs_carry_z"]),
        "std_carry_z": float(latest["std_carry_z"]),
        "n_pairs": int(latest["n_pairs"]),
        "n_long_usd": int(latest["n_long_usd"]),
        "n_short_usd": int(latest["n_short_usd"]),
        "carry_bias": "Long USD" if latest["avg_carry_z"] > 0.2 else (
            "Short USD" if latest["avg_carry_z"] < -0.2 else "Neutral"
        ),
    }


def get_latest_pair_stress() -> pd.DataFrame:
    """Return latest carry_zscore per pair with stress classification."""
    raw = fetch_carry_stress_history(days=30)
    # The canonical carry snapshot may be older than a calendar month (for
    # example over a publication outage).  Use its latest governed observation
    # rather than leaving the pair-exposure chart empty while the composite is
    # still available from longer history.
    if raw.empty:
        raw = fetch_carry_stress_history(days=365)
    if raw.empty:
        return pd.DataFrame()

    latest = raw.iloc[-1:].T.reset_index()
    latest.columns = ["pair", "carry_zscore"]
    latest = latest.sort_values("carry_zscore", ascending=False)

    def _classify_row(z: float) -> str:
        abs_z = abs(z)
        if abs_z > 2.0: return "Extreme"
        if abs_z > 1.5: return "High"
        if abs_z > 1.0: return "Elevated"
        if abs_z > 0.5: return "Moderate"
        return "Low"

    latest["stress"] = latest["carry_zscore"].apply(_classify_row)
    latest["direction"] = [
        "Long USD carry" if _usd_signed_z(p, z) > 0 else "Short USD carry"
        for p, z in zip(latest["pair"], latest["carry_zscore"])
    ]
    return latest


class FundingStressMonitor:
    """High-level interface for funding stress monitoring."""

    def __init__(self) -> None:
        self._cache: Dict[str, object] = {}

    def refresh(self) -> None:
        self._cache["history"] = fetch_carry_stress_history()
        self._cache["composite"] = compute_composite_stress(
            self._cache.get("history", pd.DataFrame())
        )
        self._cache["latest"] = get_latest_stress()
        self._cache["pairs"] = get_latest_pair_stress()

    def get_history(self) -> pd.DataFrame:
        return self._cache.get("history", pd.DataFrame())

    def get_composite(self) -> pd.DataFrame:
        if "composite" not in self._cache:
            self.refresh()
        return self._cache.get("composite", pd.DataFrame())

    def get_latest(self) -> Dict:
        if "latest" not in self._cache:
            self.refresh()
        return self._cache.get("latest", {"available": False})

    def get_pairs(self) -> pd.DataFrame:
        if "pairs" not in self._cache:
            self.refresh()
        return self._cache.get("pairs", pd.DataFrame())
