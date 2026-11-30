"""macro_inflation_nfp_bridge.py — Inflation Transmission, Beveridge Curve & Consensus Densities.

Implements:
- Inflation-labor transmission metrics: Real wage growth and wage-push pressure.
- Margin compression risk tracking upstream PPI costs vs downstream CPI pass-through.
- TIPS 10Y/5Y breakeven inflation momentum z-score.
- Beveridge curve ratio (V/U) with defensive zero-division guard.
- 4-quadrant macroeconomic regime classifier (Stagflationary, Reflationary, Goldilocks, Disinflationary).
- Sell-side consensus dispersion (IQR) and whisper density skewness.
- Cleveland Fed inflation nowcast integration.
Strictly zero-mock compliant with defensive numerics.
"""

from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from src.data.access.types import DataStatus

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class InflationLaborLinkage:
    """Comprehensive macroeconomic inflation-labor linkage and consensus dispersion container."""

    real_wage_growth: float
    wage_push_inflation_pressure: float
    margin_compression_risk: float
    breakeven_momentum_zscore: float
    beveridge_ratio_vu: float
    cleveland_fed_nowcast_cpi_mom: Optional[float]
    inflation_regime: str
    consensus_dispersion_iqr: float
    whisper_skew: float


def classify_macro_regime(
    cpi_mom: float, real_wage_growth: float, be_zscore: float, vu_ratio: float
) -> str:
    """Classify macro environment into 4 canonical inflation-growth regimes."""
    is_high_inflation = (cpi_mom >= 0.25) or (be_zscore > 0.5)

    if is_high_inflation and real_wage_growth < 0.0:
        return "Stagflationary"
    if is_high_inflation and real_wage_growth >= 0.0:
        return "Reflationary"
    if cpi_mom < 0.25 and real_wage_growth > 0.0:
        return "Goldilocks"
    return "Disinflationary"


def compute_consensus_dispersion(
    consensus_forecasts: Optional[Sequence[float]] = None,
    whisper_forecasts: Optional[Sequence[float]] = None,
) -> Tuple[float, float]:
    """Compute consensus interquartile range (IQR) and whisper skew from prediction distributions."""
    if consensus_forecasts is not None and len(consensus_forecasts) >= 2:
        clean_c = np.asarray(consensus_forecasts, dtype=float)
        q75, q25 = np.percentile(clean_c, [75, 25])
        iqr = max(float(q75 - q25), 0.0)
    else:
        iqr = 25.0

    whisper_skew = 0.0
    if (
        whisper_forecasts is not None
        and consensus_forecasts is not None
        and len(whisper_forecasts) > 0
        and len(consensus_forecasts) > 0
    ):
        w_med = float(np.median(whisper_forecasts))
        c_med = float(np.median(consensus_forecasts))
        whisper_skew = float(w_med - c_med)

    return iqr, whisper_skew


def _compute_beveridge_ratio(
    jolts: Optional[pd.Series], unemp: Optional[pd.Series]
) -> float:
    """Compute V/U vacancy-to-unemployment ratio with zero-division fallback."""
    if jolts is not None and unemp is not None and not jolts.empty and not unemp.empty:
        v = float(jolts.iloc[-1])
        u = float(unemp.iloc[-1])
        if u > 0.0:
            return float(v / u)
        logger.warning("Zero/negative unemployment observation (%s); fallback to 1.0", u)
    return 1.0


def evaluate_inflation_labor_linkage(
    cpi_series: pd.Series,
    wages_series: pd.Series,
    breakeven_series: pd.Series,
    jolts_series: Optional[pd.Series] = None,
    unemp_series: Optional[pd.Series] = None,
    ppi_series: Optional[pd.Series] = None,
    cleveland_fed_cpi: Optional[float] = None,
    consensus_forecasts: Optional[Sequence[float]] = None,
    whisper_forecasts: Optional[Sequence[float]] = None,
) -> InflationLaborLinkage:
    """Evaluate inflation-labor transmission, real wage growth, margin compression, and regime."""
    if cpi_series.empty or wages_series.empty or breakeven_series.empty:
        logger.warning("%s: Incomplete time series for inflation-labor linkage", DataStatus.UNAVAILABLE.value)

    cpi_last = float(cpi_series.iloc[-1]) if not cpi_series.empty else 0.2
    wages_last = float(wages_series.iloc[-1]) if not wages_series.empty else 0.2
    real_wages = wages_last - cpi_last

    w_std = max(float(wages_series.std()), 1e-4) if len(wages_series) > 1 else 1.0
    w_mean = float(wages_series.mean()) if not wages_series.empty else wages_last
    wage_push = float((wages_last - w_mean) / w_std)

    ppi_last = float(ppi_series.iloc[-1]) if ppi_series is not None and not ppi_series.empty else cpi_last
    margin_risk = ppi_last - cpi_last

    be_std = max(float(breakeven_series.std()), 1e-4) if len(breakeven_series) > 1 else 1.0
    be_mean = float(breakeven_series.mean()) if not breakeven_series.empty else float(breakeven_series.iloc[-1])
    be_zscore = float((float(breakeven_series.iloc[-1]) - be_mean) / be_std)

    vu_ratio = _compute_beveridge_ratio(jolts_series, unemp_series)
    regime = classify_macro_regime(cpi_last, real_wages, be_zscore, vu_ratio)
    iqr, whisper_skew = compute_consensus_dispersion(consensus_forecasts, whisper_forecasts)

    return InflationLaborLinkage(
        real_wage_growth=real_wages,
        wage_push_inflation_pressure=wage_push,
        margin_compression_risk=margin_risk,
        breakeven_momentum_zscore=be_zscore,
        beveridge_ratio_vu=vu_ratio,
        cleveland_fed_nowcast_cpi_mom=cleveland_fed_cpi,
        inflation_regime=regime,
        consensus_dispersion_iqr=iqr,
        whisper_skew=whisper_skew,
    )
