from __future__ import annotations
"""
nonlinear_stress_engine.py — Nonlinear Multi-Factor Stress Testing

Extends the existing scenario engine (scenario_engine.py / scenario_pricer.py)
with:
- Correlated multi-factor shocks via Cholesky decomposition
- Empirical (fat-tail) sigma using 99th percentile of |changes|
- P&L convexity (second-order) correction per asset class
- Blow-up detection (PnL < 50% of notional)
- Auto-generated tail scenarios based on historical analogies

Usage:
    engine = NonlinearStressEngine(price_history=df)
    scenarios = engine.generate_tail_scenarios()
    results = engine.run_stress_test(trades, scenarios)
    blows = engine.find_blow_up_scenarios(results)
"""

import logging
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from src.risk.scenario_engine import ScenarioShock, TradeIdea, ScenarioResult
from src.risk.scenario_pricer import price_trade
from src.risk.mc_portfolio_risk import simulate_portfolio_returns, compute_var_cvar

logger = logging.getLogger(__name__)

# Convexity factors by asset class (gamma proxy per unit of notional)
CONVEXITY_FACTOR: Dict[str, float] = {
    "rates": 0.0001,      # DV01 drift per bp^2
    "fx": 0.005,          # FX smile effect
    "equity": 0.01,       # Equity smile effect
    "commodity": 0.008,   # Commodity skew
}

# Tail scenario multipliers (in empirical sigma units)
TAIL_SCENARIOS: Dict[str, Dict[str, float]] = {
    "2008 GFC Analog": {
        "US10Y_bps": -1.5, "SPX": -3.5, "USD_CNH": 2.0,
        "XAU": 1.5, "VIX": 4.0,
    },
    "2020 COVID Crash": {
        "US10Y_bps": -2.0, "SPX": -4.0, "USD_CNH": 1.0,
        "XAU": 2.5, "VIX": 5.0,
    },
    "2022 Rate Shock": {
        "US10Y_bps": 4.0, "SPX": -2.5, "USD_CNH": 2.5,
        "XAU": -1.5, "VIX": 3.0,
    },
    "2013 Taper Tantrum": {
        "US10Y_bps": 2.0, "SPX": -1.5, "USD_CNH": 1.5,
        "XAU": -1.0, "VIX": 1.5,
    },
    "FX Liquidity Crisis": {
        "US10Y_bps": 0.5, "SPX": -3.0, "USD_CNH": 4.0,
        "XAU": 2.0, "VIX": 3.5,
    },
}

TAIL_PROBABILITY: float = 0.10


@dataclass
class StressScenario:
    """Multi-factor stress scenario with correlated shocks in empirical sigma units.

    Attributes:
        name: Human-readable scenario name.
        probability: Subjective probability of this scenario (0-1).
        factor_shocks: Dict mapping factor name → shock in EMPIRICAL sigma units.
            E.g. {"SPX": -3.0} means a 3-empirical-sigma selloff.
        correlation_override: Optional override of pairwise factor correlations.
        is_tail: True = tail scenario (3+ sigma shocks), affects probability weighting.
    """
    name: str
    probability: float
    factor_shocks: Dict[str, float] = field(default_factory=dict)
    correlation_override: Optional[Dict[Tuple[str, str], float]] = None
    is_tail: bool = False


@dataclass
class ConvexityResult:
    """P&L including second-order (convexity) effects for one trade in one scenario.

    Attributes:
        trade: The trade idea.
        scenario: The stress scenario applied.
        linear_pnl: First-order P&L from standard scenario_pricer.
        convexity_pnl: Second-order correction (gamma effect).
        total_pnl: linear_pnl + convexity_pnl.
        convexity_pct: convexity as % of |linear_pnl| (inf if linear ~0).
        blow_up_risk: True if total_pnl < -0.5 * trade.notional.
    """
    trade: TradeIdea
    scenario: StressScenario
    linear_pnl: float = 0.0
    convexity_pnl: float = 0.0
    total_pnl: float = 0.0
    convexity_pct: float = 0.0
    blow_up_risk: bool = False


class NonlinearStressEngine:
    """Extend existing scenario engine with multi-factor correlated stress testing.

    Args:
        price_history: DataFrame indexed by date, columns = factor names
            (e.g. 'US10Y_bps', 'SPX', 'USD_CNH', 'XAU', 'VIX').
            If empty, engine uses empirical fallback values for sigma.
    """

    def __init__(self, price_history: Optional[pd.DataFrame] = None):
        self._price_history = price_history if price_history is not None else pd.DataFrame()
        self._empirical_sigma: Dict[str, float] = {}
        self._correlation_matrix: pd.DataFrame = pd.DataFrame()

    # ── Core Computations ─────────────────────────────────────────────────

    def compute_empirical_sigma(self) -> Dict[str, float]:
        """Compute empirical (fat-tail) sigma for each factor.

        Uses the 99th percentile of absolute daily changes, which is more
        robust than Gaussian std dev for fat-tailed financial data.
        Taleb: use the data's own tails, not the Gaussian assumption.

        Returns:
            Dict mapping factor name → empirical sigma in natural units.
        """
        if self._price_history.empty:
            # Fallback: typical daily 99th pctile moves for common factors
            fallback: Dict[str, float] = {
                "US10Y_bps": 12.0, "SPX": 3.5, "USD_CNH": 0.8,
                "XAU": 2.5, "VIX": 5.0, "EURUSD": 0.01, "USDJPY": 1.0,
            }
            self._empirical_sigma = {k: v for k, v in fallback.items()}
            return dict(self._empirical_sigma)

        sigma: Dict[str, float] = {}
        for col in self._price_history.columns:
            series = pd.to_numeric(self._price_history[col], errors="coerce").dropna()
            if len(series) < 21:
                continue
            # Yield/vol-point factors use absolute differences; price factors use percentage moves (%)
            if col.endswith("_bps") or col.endswith("_pts") or col.upper() == "VIX":
                changes = series.diff().dropna().abs().values
            else:
                changes = (series.pct_change().dropna().abs() * 100.0).values
            if len(changes) < 20:
                continue
            # 99th percentile of absolute changes = empirical tail size
            p99 = float(np.percentile(changes, 99))
            if p99 > 0:
                sigma[col] = p99
        self._empirical_sigma = sigma
        return dict(sigma)

    def compute_correlation_matrix(
        self, window: int = 252,
    ) -> pd.DataFrame:
        """Compute rolling Spearman rank correlation matrix.

        Spearman is more robust to outliers than Pearson.
        Only factors present in price_history and empirical_sigma are included.

        Args:
            window: Rolling window for correlation estimation.

        Returns:
            DataFrame of pairwise correlations (factorname × factorname).
        """
        if self._price_history.empty or len(self._price_history) < 60:
            self._correlation_matrix = pd.DataFrame()
            return self._correlation_matrix

        available = [c for c in self._price_history.columns if c in self._empirical_sigma]
        if not available:
            self._correlation_matrix = pd.DataFrame()
            return self._correlation_matrix

        corr = self._price_history[available].diff().dropna().tail(window).corr(method="spearman")
        self._correlation_matrix = corr
        return corr

    # ── Shock Application ─────────────────────────────────────────────────

    def _factor_to_base_shock(
        self, factor: str, empirical_sigma: float, norm_sigma: float,
    ) -> float:
        """Convert a factor shock to a base factor (e.g., US10Y_bps to rates).

        Falls back to empirical sigma if mapping is unknown.
        """
        return factor  # default: use factor directly

    def apply_correlated_shocks(
        self, scenario: StressScenario,
    ) -> Dict[str, float]:
        """Convert empirical-sigma-unit factor shocks to actual scenario moves.

        Pre-specified joint historical scenarios (e.g., TAIL_SCENARIOS) already encode
        cross-factor co-movement and signs; scaling them directly preserves historical
        sign/magnitude without double-correlating via Cholesky.
        """
        if not self._empirical_sigma:
            self.compute_empirical_sigma()

        factors = list(scenario.factor_shocks.keys())
        if not factors:
            return {}

        result: Dict[str, float] = {}
        for f, shock_sigma in scenario.factor_shocks.items():
            sigma_val = self._empirical_sigma.get(f, 1.0)
            result[f] = float(shock_sigma) * float(sigma_val)

        return result

    # ── Convexity Estimation ──────────────────────────────────────────────

    def compute_convexity_pnl(self, trade: TradeIdea, shock: float) -> float:
        """Estimate second-order (convexity) P&L for a trade given its matched factor shock.

        - Linear delta-1 spot/forward FX, equity, and commodity trades have ZERO gamma/convexity.
        - Fixed-income / rates trades have positive duration convexity:
              0.5 * C * Notional * (dy)^2, where dy = shock_bps / 10000, C ≈ D * (D + 1)
        - Option trades use asset-class gamma proxy on decimal return shock (shock_pct / 100)^2.
        """
        inst_type = str(getattr(trade, "instrument_type", "Spot") or "Spot").strip().lower()
        asset_class = str(trade.asset_class or "").strip().lower()

        if asset_class == "rates":
            # Bond/swap convexity: dy in decimal (bps / 10000), C ≈ D*(D+1)
            dur = max(float(trade.sensitivity) if np.isfinite(trade.sensitivity) else 5.0, 0.0)
            convexity = dur * (dur + 1.0)
            dy = float(shock) / 10_000.0
            return float(trade.direction * 0.5 * convexity * trade.notional * (dy ** 2))

        if inst_type == "option":
            gamma = CONVEXITY_FACTOR.get(asset_class, 0.005)
            ret_dec = float(shock) / 100.0
            return float(trade.direction * 0.5 * gamma * trade.notional * (ret_dec ** 2))

        # Delta-1 linear spot/forward instruments have zero second-order convexity
        return 0.0

    # ── Scenario Generation ───────────────────────────────────────────────

    def generate_tail_scenarios(self) -> List[StressScenario]:
        """Auto-generate 5 tail stress scenarios from historical analogies.

        Uses hard-coded factor shocks (in empirical sigma units) from the
        TAIL_SCENARIOS constant at module level.

        Returns:
            List of 5 StressScenario objects.
        """
        if not self._empirical_sigma:
            self.compute_empirical_sigma()

        scenarios: List[StressScenario] = []
        prob = TAIL_PROBABILITY / max(len(TAIL_SCENARIOS), 1)

        for name, shocks in TAIL_SCENARIOS.items():
            scenarios.append(StressScenario(
                name=name,
                probability=prob,
                factor_shocks=dict(shocks),
                is_tail=True,
            ))

        return scenarios

    # ── Main Stress Test ──────────────────────────────────────────────────

    def run_stress_test(
        self,
        trades: List[TradeIdea],
        scenarios: List[StressScenario],
    ) -> pd.DataFrame:
        """Run all trades against all scenarios with convexity corrections.

        Each trade is priced with the existing linear scenario_pricer, then
        a second-order convexity adjustment is added.

        Args:
            trades: List of trade ideas to evaluate.
            scenarios: List of stress scenarios to apply.

        Returns:
            DataFrame with columns: Trade, Asset Class, Direction, Notional,
            plus one column per scenario (total_pnl), plus 'Blow Up Risk',
            'Worst Scenario', 'Worst PnL', 'Best Scenario', 'Best PnL'.
        """
        if not trades or not scenarios:
            return pd.DataFrame()

        # Ensure sigma is computed
        if not self._empirical_sigma:
            self.compute_empirical_sigma()

        rows: List[Dict[str, Any]] = []
        for trade in trades:
            row: Dict[str, Any] = {
                "Trade": trade.name,
                "Asset Class": trade.asset_class,
                "Direction": "Long" if trade.direction > 0 else "Short",
                "Notional": trade.notional,
                "Blow Up Risk": False,
            }

            scenario_pnls: Dict[str, float] = {}
            for scenario in scenarios:
                # Build a ScenarioShock with actual un-weighted shock values
                actual_shocks = self.apply_correlated_shocks(scenario)
                ss = ScenarioShock(
                    name=scenario.name,
                    probability=scenario.probability,
                    shocks=actual_shocks,
                )
                result = price_trade(trade, [ss])
                # Use un-weighted scenario P&L (NOT probability-weighted expected_pnl)
                linear_pnl = float(result.pnl_by_scenario.get(scenario.name, 0.0))

                # Match ONLY this trade's own factor shock for convexity (never max across unrelated units)
                matched_shock = actual_shocks.get(trade.instrument)
                if matched_shock is None:
                    fallback_key = {
                        "equity": "SPX",
                        "fx": "EURUSD",
                        "rates": "US10Y_bps",
                        "commodity": "XAU",
                        "vol": "VIX_pts",
                        "credit": "HY_OAS_bps",
                    }.get(trade.asset_class)
                    matched_shock = actual_shocks.get(fallback_key, 0.0) if fallback_key else 0.0
                conv_pnl = self.compute_convexity_pnl(trade, float(matched_shock))

                total_pnl = linear_pnl + conv_pnl
                row[scenario.name] = round(total_pnl, 2)
                scenario_pnls[scenario.name] = total_pnl

                if total_pnl < -0.5 * trade.notional:
                    row["Blow Up Risk"] = True

            row["Worst Scenario"] = min(scenario_pnls, key=scenario_pnls.get)
            row["Worst PnL"] = round(min(scenario_pnls.values()), 2)
            row["Best Scenario"] = max(scenario_pnls, key=scenario_pnls.get)
            row["Best PnL"] = round(max(scenario_pnls.values()), 2)
            rows.append(row)

        result_df = pd.DataFrame(rows)
        if not result_df.empty:
            result_df = result_df.sort_values("Worst PnL").reset_index(drop=True)
        return result_df

    def find_blow_up_scenarios(
        self, results: pd.DataFrame,
    ) -> List[Tuple[str, str, float]]:
        """Identify blow-up cases: trades × scenarios where PnL < -50% of notional.

        Args:
            results: DataFrame from run_stress_test().

        Returns:
            List of (trade_name, scenario_name, pnl) tuples for blow-ups.
        """
        blows: List[Tuple[str, str, float]] = []
        if results.empty:
            return blows

        scenario_cols = [c for c in results.columns if c not in (
            "Trade", "Asset Class", "Direction", "Notional",
            "Blow Up Risk", "Worst Scenario", "Worst PnL",
            "Best Scenario", "Best PnL",
        )]

        for _, row in results.iterrows():
            trade_name = str(row.get("Trade", ""))
            notional = float(row.get("Notional", 1_000_000))
            for sc in scenario_cols:
                pnl = float(row.get(sc, 0.0))
                if pnl < -0.5 * notional:
                    blows.append((trade_name, sc, pnl))

        return blows

    # ── Portfolio VaR (Fat-Tail) ──────────────────────────────────────────

    def compute_portfolio_var_fat_tail(
        self,
        trades: List[TradeIdea],
        confidence: float = 0.99,
    ) -> Dict[str, float]:
        """Compute VaR using historical bootstrap (NOT Gaussian parametric).

        Reuses mc_portfolio_risk.simulate_portfolio_returns with method='bootstrap'.

        Args:
            trades: List of trade ideas to simulate.
            confidence: VaR confidence level (default 0.99).

        Returns:
            Dict with keys: VaR_99, CVaR_99, empirical_sigma, n_simulations.
        """
        if not trades or self._price_history.empty:
            return {"VaR_99": 0.0, "CVaR_99": 0.0, "empirical_sigma": 0.0, "n_simulations": 0}

        # Build signed notional-weighted exposure per factor
        factor_exposures: Dict[str, float] = {}
        for t in trades:
            if t.instrument not in self._price_history.columns:
                continue
            signed_exp = float(t.direction) * float(t.notional) * (float(t.sensitivity) if np.isfinite(t.sensitivity) else 1.0)
            factor_exposures[t.instrument] = factor_exposures.get(t.instrument, 0.0) + signed_exp

        factors = [f for f, exp in factor_exposures.items() if abs(exp) > 0.0]
        if not factors:
            return {"VaR_99": 0.0, "CVaR_99": 0.0, "empirical_sigma": 0.0, "n_simulations": 0}

        aligned_returns = self._price_history[factors].pct_change().dropna(how="any")
        returns_matrix = aligned_returns.to_numpy(dtype=float).T
        if returns_matrix.shape[0] < 1 or returns_matrix.shape[1] < 60:
            return {"VaR_99": 0.0, "CVaR_99": 0.0, "empirical_sigma": 0.0, "n_simulations": 0}

        signed_weights = np.array([factor_exposures[f] for f in factors], dtype=float)
        gross_exposure = float(np.sum(np.abs(signed_weights)))
        weights = signed_weights / gross_exposure if gross_exposure > 0.0 else None

        try:
            sim = simulate_portfolio_returns(
                returns_matrix,
                n_simulations=10000,
                time_horizon=21,  # 1-month horizon
                method="bootstrap",
                weights=weights,
            )
            var_cvar = compute_var_cvar(sim, [confidence])
            emp_sigma = float(np.std(sim.flatten()))
            return {
                f"VaR_{int(confidence*100)}": float(var_cvar.get(f"VaR_{int(confidence*100)}", 0.0)),
                f"CVaR_{int(confidence*100)}": float(var_cvar.get(f"CVaR_{int(confidence*100)}", 0.0)),
                "empirical_sigma": round(emp_sigma, 6),
                "n_simulations": int(sim.shape[0]),
            }
        except Exception as exc:
            logger.warning(f"Portfolio VaR failed: {exc}")
            return {"VaR_99": 0.0, "CVaR_99": 0.0, "empirical_sigma": 0.0, "n_simulations": 0}
