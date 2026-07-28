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
            changes = self._price_history[col].diff().dropna().abs().values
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
        """Convert empirical-sigma-unit factor shocks to actual price moves.

        Uses Cholesky decomposition to preserve correlation structure among
        factors. If correlation matrix is not available, shocks are independent.

        Args:
            scenario: Stress scenario with factor_shocks in empirical sigma units.

        Returns:
            Dict mapping factor name → actual shock value (e.g., "SPX": -0.12 means -12%).
        """
        if not self._empirical_sigma:
            self.compute_empirical_sigma()
        if self._correlation_matrix.empty:
            self.compute_correlation_matrix()

        factors = list(scenario.factor_shocks.keys())
        if not factors:
            return {}

        # Map to available factors
        available = [f for f in factors if f in self._empirical_sigma]
        result: Dict[str, float] = {}

        if not available:
            # Fallback: treat shocks as independent
            for f, shock_sigma in scenario.factor_shocks.items():
                sigma_val = self._empirical_sigma.get(f, 1.0)
                result[f] = shock_sigma * sigma_val
            return result

        # Build shock vector
        shock_vec = np.array([scenario.factor_shocks[f] for f in available], dtype=float)

        # Apply correlation via Cholesky
        if not self._correlation_matrix.empty:
            sub_corr = self._correlation_matrix.loc[
                [c for c in available if c in self._correlation_matrix.columns],
                [c for c in available if c in self._correlation_matrix.index],
            ]
            if not sub_corr.empty and sub_corr.shape[0] == len(available):
                try:
                    L = np.linalg.cholesky(sub_corr.values)
                    shock_vec = L @ shock_vec
                except np.linalg.LinAlgError:
                    try:
                        eigval, eigvec = np.linalg.eigh(sub_corr.values)
                        eigval = np.maximum(eigval, 0)
                        L = eigvec @ np.diag(np.sqrt(eigval))
                        shock_vec = L @ shock_vec
                    except Exception:
                        logger.warning("Cholesky failed — using independent shocks")

        # Scale by empirical sigma
        for i, f in enumerate(available):
            result[f] = float(shock_vec[i] * self._empirical_sigma[f])

        return result

    # ── Convexity Estimation ──────────────────────────────────────────────

    def compute_convexity_pnl(self, trade: TradeIdea, shock: float) -> float:
        """Estimate second-order (convexity) P&L for a trade given a shock.

        Gamma proxy by asset class:
        - rates: DV01 drift per bp^2
        - fx/equity/commodity: smile gamma

        Args:
            trade: Trade idea (contains direction, notional, sensitivity, asset_class).
            shock: Actual price shock (in natural units, e.g., 0.05 for 5% move).

        Returns:
            Estimated convexity P&L in USD.
        """
        gamma = CONVEXITY_FACTOR.get(trade.asset_class, 0.001)
        return float(trade.direction * gamma * trade.notional * shock ** 2)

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
                # Build a simple ScenarioShock with actual shock values
                actual_shocks = self.apply_correlated_shocks(scenario)
                # For the linear pricer, use the first matching factor value
                pnl_actual: float = 0.0
                for factor, shock_val in actual_shocks.items():
                    if trade.instrument == factor or factor in trade.instrument:
                        pnl_actual = trade.direction * trade.notional * shock_val
                        break

                # Also try standard scenario_pricer
                try:
                    ss = ScenarioShock(
                        name=scenario.name,
                        probability=scenario.probability,
                        shocks=actual_shocks,
                    )
                    result = price_trade(trade, [ss])
                    if result.expected_pnl != 0.0:
                        pnl_actual = result.expected_pnl
                except Exception:
                    pass

                linear_pnl = pnl_actual

                # Convexity correction — use largest shock magnitude
                max_shock = max(abs(v) for v in actual_shocks.values()) if actual_shocks else 0.0
                conv_pnl = self.compute_convexity_pnl(trade, max_shock)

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

        # Build weighted returns from factors
        factors = list(set(
            t.instrument for t in trades
            if t.instrument in self._price_history.columns
        ))
        if not factors:
            return {"VaR_99": 0.0, "CVaR_99": 0.0, "empirical_sigma": 0.0, "n_simulations": 0}

        returns_matrix = self._price_history[factors].pct_change().dropna().values.T
        if returns_matrix.shape[0] < 2 or returns_matrix.shape[1] < 60:
            return {"VaR_99": 0.0, "CVaR_99": 0.0, "empirical_sigma": 0.0, "n_simulations": 0}

        try:
            sim = simulate_portfolio_returns(
                returns_matrix,
                n_simulations=10000,
                time_horizon=21,  # 1-month horizon
                method="bootstrap",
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
