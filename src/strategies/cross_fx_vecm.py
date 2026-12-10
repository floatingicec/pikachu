from __future__ import annotations

import logging
from itertools import combinations
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd
import statsmodels.api as sm
from statsmodels.tsa.stattools import coint
from statsmodels.tsa.vector_ar.vecm import VECM, coint_johansen

logger = logging.getLogger(__name__)


def estimate_ou_half_life(spread: pd.Series) -> float:
    """Estimate Ornstein-Uhlenbeck mean-reversion half-life (in bars) via AR(1) regression.

    Fits delta_s_t = a + b * s_{t-1} + eps_t. Returns inf if the spread is not mean-reverting.
    """
    clean = pd.to_numeric(spread, errors="coerce").dropna()
    if len(clean) < 10:
        return float("inf")
    lag = clean.shift(1).dropna()
    delta = clean.diff().dropna()
    if float(lag.std()) <= 1e-12:
        return float("inf")
    x = sm.add_constant(lag.to_numpy(dtype=float))
    beta = float(sm.OLS(delta.to_numpy(dtype=float), x).fit().params[1])
    if beta >= 0.0:
        return float("inf")
    if beta <= -1.0:
        return 1.0
    return float(-np.log(2.0) / np.log(1.0 + beta))


def _fit_johansen_vecm(pair_df: pd.DataFrame) -> Dict[str, Any]:
    """Compute Johansen trace test (95% critical value) and rank-1 VECM error-correction alpha."""
    out: Dict[str, Any] = {
        "johansen_trace_stat": float("nan"),
        "johansen_crit_95": float("nan"),
        "johansen_cointegrated": False,
        "vecm_alpha": None,
    }
    if len(pair_df) < 30:
        return out
    try:
        jres = coint_johansen(pair_df.to_numpy(dtype=float), det_order=0, k_ar_diff=1)
        trace_stat = float(jres.lr1[0])
        crit_95 = float(jres.cvt[0, 1])
        out["johansen_trace_stat"] = trace_stat
        out["johansen_crit_95"] = crit_95
        out["johansen_cointegrated"] = bool(trace_stat > crit_95)
    except Exception as exc:
        logger.debug("Johansen test skipped: %s", exc)

    try:
        vecm_fit = VECM(pair_df.to_numpy(dtype=float), k_ar_diff=1, coint_rank=1, deterministic="ci").fit()
        out["vecm_alpha"] = [float(a) for a in np.ravel(vecm_fit.alpha)]
    except Exception as exc:
        logger.debug("VECM fit skipped: %s", exc)
    return out


class CrossFXCointegration:
    """Engle-Granger / Johansen VECM cointegration & OU half-life pair trading model."""

    def __init__(
        self,
        window: int = 90,
        z_threshold: float = 2.0,
        require_cointegration: bool = False,
        pvalue_threshold: float = 0.05,
        min_half_life: float = 1.0,
        max_half_life: float = 60.0,
    ) -> None:
        self.window = int(window)
        self.z_threshold = float(z_threshold)
        self.require_cointegration = bool(require_cointegration)
        self.pvalue_threshold = float(pvalue_threshold)
        self.min_half_life = float(min_half_life)
        self.max_half_life = float(max_half_life)

    def analyze_pair(
        self,
        df_prices: pd.DataFrame,
        leg1: str = "USDKRW",
        leg2: str = "USDTWD",
    ) -> Dict[str, Any]:
        """Run Engle-Granger ADF, Johansen trace, VECM alpha, and OU half-life diagnostics."""
        pair = df_prices[[leg1, leg2]].apply(pd.to_numeric, errors="coerce").dropna()
        if len(pair) < 30:
            return {
                "leg1": leg1,
                "leg2": leg2,
                "observations": len(pair),
                "is_cointegrated": False,
                "eg_tstat": float("nan"),
                "eg_pvalue": 1.0,
                "hedge_ratio": float("nan"),
                "intercept": float("nan"),
                "half_life": float("inf"),
                "current_z": float("nan"),
                "johansen_trace_stat": float("nan"),
                "johansen_crit_95": float("nan"),
                "johansen_cointegrated": False,
                "vecm_alpha": None,
            }

        y = pair[leg1].to_numpy(dtype=float)
        x = pair[leg2].to_numpy(dtype=float)
        eg_tstat, eg_pvalue, _ = coint(y, x)

        ols = sm.OLS(y, sm.add_constant(x)).fit()
        intercept = float(ols.params[0])
        hedge_ratio = float(ols.params[1])
        spread = pd.Series(y - (intercept + hedge_ratio * x), index=pair.index)
        half_life = estimate_ou_half_life(spread)

        sp_std = float(spread.tail(self.window).std())
        sp_mean = float(spread.tail(self.window).mean())
        current_z = float((spread.iloc[-1] - sp_mean) / sp_std) if sp_std > 1e-12 else 0.0

        joh = _fit_johansen_vecm(pair)
        is_coint = bool(
            float(eg_pvalue) <= self.pvalue_threshold
            and self.min_half_life <= half_life <= self.max_half_life
        )

        return {
            "leg1": leg1,
            "leg2": leg2,
            "observations": len(pair),
            "is_cointegrated": is_coint,
            "eg_tstat": float(eg_tstat),
            "eg_pvalue": float(eg_pvalue),
            "hedge_ratio": hedge_ratio,
            "intercept": intercept,
            "half_life": half_life,
            "current_z": current_z,
            **joh,
        }

    def _is_window_cointegrated(self, y_win: np.ndarray, x_win: np.ndarray) -> bool:
        """Evaluate Engle-Granger cointegration and OU half-life on a trailing window."""
        if len(y_win) < 30 or np.std(x_win) <= 1e-12 or np.std(y_win) <= 1e-12:
            return False
        try:
            _, eg_pvalue, _ = coint(y_win, x_win)
            ols = sm.OLS(y_win, sm.add_constant(x_win)).fit()
            resid = y_win - (float(ols.params[0]) + float(ols.params[1]) * x_win)
            hl = estimate_ou_half_life(pd.Series(resid))
            return bool(
                float(eg_pvalue) <= self.pvalue_threshold
                and self.min_half_life <= hl <= self.max_half_life
            )
        except Exception:
            return False

    def generate_signal(
        self,
        df_prices: pd.DataFrame,
        leg1: str = "USDKRW",
        leg2: str = "USDTWD",
    ) -> pd.DataFrame:
        """Generate strictly causal rolling OLS/VECM z-score mean-reversion signals."""
        spread = pd.Series(np.nan, index=df_prices.index, dtype=float)
        hedge_ratios = pd.Series(np.nan, index=df_prices.index, dtype=float)
        is_coint = pd.Series(
            not self.require_cointegration, index=df_prices.index, dtype=bool
        )
        y_all = pd.to_numeric(df_prices[leg1], errors="coerce")
        x_all = pd.to_numeric(df_prices[leg2], errors="coerce")
        last_coint = False

        for i in range(self.window, len(df_prices)):
            y_win = y_all.iloc[i - self.window : i].to_numpy(dtype=float)
            x_win = x_all.iloc[i - self.window : i].to_numpy(dtype=float)
            if np.isnan(y_win).any() or np.isnan(x_win).any() or np.std(x_win) <= 1e-12:
                last_coint = False
                continue
            model = sm.OLS(y_win, sm.add_constant(x_win)).fit()
            alpha_0, beta_1 = float(model.params[0]), float(model.params[1])
            hedge_ratios.iloc[i] = beta_1
            spread.iloc[i] = float(y_all.iloc[i]) - (alpha_0 + beta_1 * float(x_all.iloc[i]))
            if self.require_cointegration:
                if (i - self.window) % 5 == 0:
                    last_coint = self._is_window_cointegrated(y_win, x_win)
                is_coint.iloc[i] = last_coint

        min_p = max(10, self.window // 3)
        roll_mean = spread.rolling(self.window, min_periods=min_p).mean()
        roll_std = spread.rolling(self.window, min_periods=min_p).std().replace(0.0, np.nan)
        spread_z = (spread - roll_mean) / roll_std
        raw_pos = np.select(
            [spread_z > self.z_threshold, spread_z < -self.z_threshold],
            [-1, 1],
            default=0,
        )
        signal = pd.DataFrame(index=df_prices.index)
        signal["spread"] = spread
        signal["spread_z"] = spread_z
        signal["hedge_ratio"] = hedge_ratios
        signal["is_cointegrated"] = is_coint
        signal["target_position"] = np.where(is_coint.to_numpy(dtype=bool), raw_pos, 0)
        return signal


def scan_cointegrated_pairs(
    df_prices: pd.DataFrame,
    window: int = 90,
    pvalue_threshold: float = 0.05,
    min_half_life: float = 1.0,
    max_half_life: float = 60.0,
    only_cointegrated: bool = True,
) -> pd.DataFrame:
    """Scan all unique asset pairs in df_prices and rank cointegrated candidates."""
    model = CrossFXCointegration(
        window=window,
        pvalue_threshold=pvalue_threshold,
        min_half_life=min_half_life,
        max_half_life=max_half_life,
    )
    rows: List[Dict[str, Any]] = []
    cols = list(df_prices.columns)
    for leg1, leg2 in combinations(cols, 2):
        diag = model.analyze_pair(df_prices, leg1=leg1, leg2=leg2)
        if not only_cointegrated or diag["is_cointegrated"]:
            rows.append(diag)
    if not rows:
        return pd.DataFrame(columns=["leg1", "leg2", "eg_pvalue", "half_life", "hedge_ratio", "current_z", "is_cointegrated"])
    return pd.DataFrame(rows).sort_values(["eg_pvalue", "half_life"], ascending=[True, True]).reset_index(drop=True)
