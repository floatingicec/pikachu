"""macro_inflation_nfp_bridge.py — Inflation-Labor Macro Linkage Classifier for NFP Nowcasting."""

from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import Optional

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class InflationLaborLinkage:
    """Point-in-time macro linkage telemetry between inflation and labor tightness."""

    inflation_regime: str
    real_wage_growth: float
    beveridge_ratio_vu: float
    consensus_dispersion_iqr: float = 0.0
    core_cpi_mom: float = float("nan")
    breakeven_10y: float = float("nan")
    ppi_mom: float = float("nan")


def _last_finite(series: Optional[pd.Series]) -> float:
    if series is None or len(series) == 0:
        return float("nan")
    clean = pd.to_numeric(series, errors="coerce").dropna()
    if clean.empty:
        return float("nan")
    val = float(clean.iloc[-1])
    return val if np.isfinite(val) else float("nan")


def _compute_real_wage_growth(
    wages_series: Optional[pd.Series],
    cpi_series: Optional[pd.Series],
) -> float:
    """Compute annualized real wage growth (%) from monthly AHE and Core CPI MoM series."""
    if wages_series is None or cpi_series is None:
        return float("nan")
    w = pd.to_numeric(wages_series, errors="coerce").dropna()
    c = pd.to_numeric(cpi_series, errors="coerce").dropna()
    if w.empty or c.empty:
        return float("nan")

    aligned = pd.concat([w.rename("w"), c.rename("c")], axis=1, join="inner").dropna()
    if len(aligned) >= 12:
        tail12 = aligned.tail(12)
        return float((tail12["w"] - tail12["c"]).sum())
    if not aligned.empty:
        return float((aligned["w"].iloc[-1] - aligned["c"].iloc[-1]) * 12.0)
    return float((w.iloc[-1] - c.iloc[-1]) * 12.0)


def _compute_beveridge_vu(
    jolts_series: Optional[pd.Series],
    unemp_series: Optional[pd.Series],
) -> float:
    """Compute Beveridge V/U ratio with strict zero-division guard."""
    j_val = _last_finite(jolts_series)
    u_val = _last_finite(unemp_series)
    if not (np.isfinite(j_val) and np.isfinite(u_val)) or u_val <= 0.0:
        return float("nan")
    return float(j_val / u_val)


def evaluate_inflation_labor_linkage(
    cpi_series: Optional[pd.Series],
    wages_series: Optional[pd.Series],
    breakeven_series: Optional[pd.Series],
    *,
    jolts_series: Optional[pd.Series] = None,
    unemp_series: Optional[pd.Series] = None,
    ppi_series: Optional[pd.Series] = None,
    consensus_iqr: Optional[float] = None,
) -> InflationLaborLinkage:
    """Classify macro inflation-labor regime from point-in-time CPI, AHE, TIPS, and JOLTS V/U."""
    cpi_mom = _last_finite(cpi_series)
    be_10y = _last_finite(breakeven_series)
    ppi_mom = _last_finite(ppi_series)
    real_wage = _compute_real_wage_growth(wages_series, cpi_series)
    vu_ratio = _compute_beveridge_vu(jolts_series, unemp_series)

    hot_inflation = (
        (np.isfinite(cpi_mom) and cpi_mom >= 0.30)
        or (np.isfinite(be_10y) and be_10y >= 2.50)
    )
    tight_labor = (
        (np.isfinite(vu_ratio) and vu_ratio >= 1.0)
        or (not np.isfinite(vu_ratio) and np.isfinite(real_wage) and real_wage >= 0.0)
    )

    if hot_inflation and not tight_labor:
        regime = "Stagflationary"
    elif hot_inflation and tight_labor:
        regime = "Reflationary"
    elif not hot_inflation and tight_labor:
        regime = "Goldilocks"
    else:
        regime = "Disinflationary"

    iqr_val = float(consensus_iqr) if (consensus_iqr is not None and np.isfinite(consensus_iqr)) else 0.0
    return InflationLaborLinkage(
        inflation_regime=regime,
        real_wage_growth=real_wage,
        beveridge_ratio_vu=vu_ratio,
        consensus_dispersion_iqr=iqr_val,
        core_cpi_mom=cpi_mom,
        breakeven_10y=be_10y,
        ppi_mom=ppi_mom,
    )


__all__ = ["InflationLaborLinkage", "evaluate_inflation_labor_linkage"]
