# -*- coding: utf-8 -*-
"""Layer 1/3 Greek P&L Attribution & Cross-Asset Scenario P&L Engine.

Implements:
  1. Second-order Taylor Greek P&L Attribution (Delta, Gamma, Theta, Vega, Vanna,
     Volga, DV01, Cega, Unexplained Residual) — works identically on any instrument
     returning a ``ValuationResult``.
  2. Multi-scenario cross-asset book revaluation (``compute_book_scenario_pnl``)
     using ``MarketEnvironment.bump(...)`` + ``PricerRegistry``.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any, Dict, List, Mapping, Optional, Sequence

import pandas as pd

from src.pricing.common.contracts import BaseInstrument, ValuationResult
from src.pricing.common.market_env import MarketEnvironment


@dataclass(frozen=True)
class GreekPnLAttribution:
    """Exact second-order Taylor decomposition of mark-to-market P&L (in USD)."""

    instrument_id: str
    actual_pnl_usd: float
    delta_pnl: float
    gamma_pnl: float
    theta_pnl: float
    vega_pnl: float
    vanna_pnl: float
    volga_pnl: float
    rates_pnl: float
    cega_pnl: float
    explained_pnl: float
    unexplained_pnl: float
    explain_ratio: Optional[float]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "instrument_id": self.instrument_id,
            "actual_pnl_usd": round(self.actual_pnl_usd, 2),
            "delta_pnl": round(self.delta_pnl, 2),
            "gamma_pnl": round(self.gamma_pnl, 2),
            "theta_pnl": round(self.theta_pnl, 2),
            "vega_pnl": round(self.vega_pnl, 2),
            "vanna_pnl": round(self.vanna_pnl, 2),
            "volga_pnl": round(self.volga_pnl, 2),
            "rates_pnl": round(self.rates_pnl, 2),
            "cega_pnl": round(self.cega_pnl, 2),
            "explained_pnl": round(self.explained_pnl, 2),
            "unexplained_pnl": round(self.unexplained_pnl, 2),
            "explain_ratio": round(self.explain_ratio, 4) if self.explain_ratio is not None else None,
        }


def compute_greek_pnl_attribution(
    val_t0: ValuationResult,
    val_t1: ValuationResult,
    *,
    d_spot: float = 0.0,
    d_vol: float = 0.0,
    dt_years: float = 0.0,
    d_rate_bp: float = 0.0,
    d_rho: float = 0.0,
) -> GreekPnLAttribution:
    """Decompose ``val_t1.pv_usd - val_t0.pv_usd`` into 1st & 2nd order Greeks.

    Greek convention expected in ``val_t0.greeks`` (all in USD P&L units):
      - ``delta``: d(PV_USD) / dS
      - ``gamma``: d^2(PV_USD) / dS^2
      - ``theta``: d(PV_USD) / dt_years (annualized; negative for long option decay)
      - ``vega``: d(PV_USD) / d(sigma_decimal)
      - ``vanna``: d^2(PV_USD) / (dS * d(sigma_decimal))
      - ``volga``: d^2(PV_USD) / d(sigma_decimal)^2
      - ``dv01``: d(PV_USD) / d(1 bp rate move)
      - ``cega``: d(PV_USD) / d(rho)
    """
    actual = float(val_t1.pv_usd - val_t0.pv_usd)
    g = val_t0.greeks or {}

    def _g(key: str) -> float:
        v = g.get(key, 0.0)
        try:
            f = float(v)
            return f if math.isfinite(f) else 0.0
        except (TypeError, ValueError):
            return 0.0

    delta_pnl = _g("delta") * float(d_spot)
    gamma_pnl = 0.5 * _g("gamma") * (float(d_spot) ** 2)
    theta_pnl = _g("theta") * float(dt_years)
    vega_pnl = _g("vega") * float(d_vol)
    vanna_pnl = _g("vanna") * float(d_spot) * float(d_vol)
    volga_pnl = 0.5 * _g("volga") * (float(d_vol) ** 2)
    rates_pnl = _g("dv01") * float(d_rate_bp)
    cega_pnl = _g("cega") * float(d_rho)

    explained = delta_pnl + gamma_pnl + theta_pnl + vega_pnl + vanna_pnl + volga_pnl + rates_pnl + cega_pnl
    unexplained = actual - explained
    ratio = (explained / actual) if abs(actual) > 1e-6 else None

    return GreekPnLAttribution(
        instrument_id=val_t0.instrument_id,
        actual_pnl_usd=actual,
        delta_pnl=delta_pnl,
        gamma_pnl=gamma_pnl,
        theta_pnl=theta_pnl,
        vega_pnl=vega_pnl,
        vanna_pnl=vanna_pnl,
        volga_pnl=volga_pnl,
        rates_pnl=rates_pnl,
        cega_pnl=cega_pnl,
        explained_pnl=explained,
        unexplained_pnl=unexplained,
        explain_ratio=ratio,
    )


def compute_book_scenario_pnl(
    instruments: Sequence[BaseInstrument],
    env_base: MarketEnvironment,
    scenarios: Mapping[str, Dict[str, Any]],
    *,
    registry=None,
) -> pd.DataFrame:
    """Revalue a cross-asset book under named ``MarketEnvironment.bump(**kwargs)`` scenarios.

    Returns a tidy DataFrame with one row per instrument plus a ``TOTAL`` summary row,
    showing ``base_pv_usd`` and ``<scenario>_pnl_usd`` for each scenario.
    """
    from src.pricing.registry import default_pricer_registry

    reg = registry or default_pricer_registry()
    base_vals: Dict[str, ValuationResult] = {
        inst.instrument_id: reg.price(inst, env_base) for inst in instruments
    }

    shocked_envs: Dict[str, MarketEnvironment] = {
        name: env_base.bump(**params) for name, params in scenarios.items()
    }

    rows: List[Dict[str, Any]] = []
    for inst in instruments:
        bv = base_vals[inst.instrument_id]
        row: Dict[str, Any] = {
            "instrument_id": inst.instrument_id,
            "asset_class": inst.asset_class,
            "instrument_kind": inst.instrument_kind,
            "status": bv.status.value,
            "base_pv_usd": round(bv.pv_usd, 2) if bv.is_valid else None,
        }
        for s_name, s_env in shocked_envs.items():
            sv = reg.price(inst, s_env)
            if bv.is_valid and sv.is_valid:
                row[f"{s_name}_pnl_usd"] = round(sv.pv_usd - bv.pv_usd, 2)
            else:
                row[f"{s_name}_pnl_usd"] = None
        rows.append(row)

    df = pd.DataFrame(rows)
    if not df.empty:
        total_row: Dict[str, Any] = {
            "instrument_id": "TOTAL",
            "asset_class": "portfolio",
            "instrument_kind": "book",
            "status": "VALID",
            "base_pv_usd": round(float(df["base_pv_usd"].dropna().sum()), 2),
        }
        for s_name in scenarios.keys():
            col = f"{s_name}_pnl_usd"
            total_row[col] = round(float(df[col].dropna().sum()), 2)
        df = pd.concat([df, pd.DataFrame([total_row])], ignore_index=True)
    return df
