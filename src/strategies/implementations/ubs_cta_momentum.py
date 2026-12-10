import numpy as np
import pandas as pd
from typing import Optional

def _ema_spread_rw_scale(span_short: int, span_long: int) -> float:
    """Exact stationary std ratio of (EMA_short - EMA_long) to 1-day diff std under a random walk."""
    lam_s = 1.0 - 2.0 / (float(span_short) + 1.0)
    lam_l = 1.0 - 2.0 / (float(span_long) + 1.0)
    var_ratio = (
        1.0 / (1.0 - lam_l * lam_l)
        + 1.0 / (1.0 - lam_s * lam_s)
        - 2.0 / (1.0 - lam_s * lam_l)
    )
    return float(np.sqrt(max(var_ratio, 1.0)))


def _calculate_momentum_score(prices: pd.Series) -> Optional[dict]:
    """
    Computes the UBS CTA momentum score (Baz et al. 2015 volatility-normalized EMA crossovers).
    Normalizes each EMA spread by its own 252-day rolling spread std (floored by the exact
    random-walk theoretical spread std sigma_dP * c(S, L) ~ sigma_dP * sqrt(L)) so slow
    crossovers do not saturate tanh() relative to fast crossovers.
    Returns a dict with 'raw_signal', 'fast_z', 'medium_z', 'slow_z' or None if insufficient data.
    """
    if len(prices) < 253:
        return None

    specs = (
        ("fast_z", 8, 24),
        ("medium_z", 16, 64),
        ("slow_z", 32, 128),
    )

    daily_diff = prices.diff()
    latest_daily_vol = float(daily_diff.rolling(window=252).std().iloc[-1])
    if pd.isna(latest_daily_vol) or latest_daily_vol <= 1e-12:
        return None

    z_scores = {}
    for key, s_short, s_long in specs:
        spread = prices.ewm(span=s_short).mean() - prices.ewm(span=s_long).mean()
        spread_std = float(spread.rolling(window=252, min_periods=63).std().iloc[-1])
        rw_scale = latest_daily_vol * _ema_spread_rw_scale(s_short, s_long)
        denom = max(spread_std, rw_scale) if (not pd.isna(spread_std) and spread_std > 0.0) else rw_scale
        if denom <= 1e-12 or pd.isna(spread.iloc[-1]):
            return None
        z_scores[key] = float(spread.iloc[-1] / denom)

    composite_z = (z_scores["fast_z"] + z_scores["medium_z"] + z_scores["slow_z"]) / 3.0
    raw_signal = float(np.tanh(composite_z))

    return {
        "raw_signal": raw_signal,
        "fast_z": z_scores["fast_z"],
        "medium_z": z_scores["medium_z"],
        "slow_z": z_scores["slow_z"],
    }

from src.strategies.signal_base import BaseStrategy, Signal

class UbsCtaMomentumSignal(BaseStrategy):
    name = "ubs_cta_momentum"
    required_days = 504  # 2 years

    def generate(self, asset: str) -> Optional[Signal]:
        df = self.load_data(asset, days=self.required_days)
        if df is None or len(df) < 253:
            return None

        # Determine correct price column
        price_col = 'close' if 'close' in df.columns else 'close_price'
        if price_col not in df.columns:
            return None

        prices = df[price_col].dropna()
        scores = _calculate_momentum_score(prices)
        if scores is None:
            return None

        raw_signal = scores["raw_signal"]
        
        # Threshold mapping
        if raw_signal > 0.3:
            direction = "long"
        elif raw_signal < -0.3:
            direction = "short"
        else:
            direction = "neutral"

        last_price = float(prices.iloc[-1])
        
        # Simple stop/target mapping (e.g. 2% away for demonstration)
        if direction == "long":
            target = last_price * 1.02
            stop = last_price * 0.98
        elif direction == "short":
            target = last_price * 0.98
            stop = last_price * 1.02
        else:
            target = 0.0
            stop = 0.0

        return Signal(
            asset=asset,
            direction=direction,
            strategy=self.name,
            confidence=round(abs(raw_signal), 4),
            entry_price=round(last_price, 4),
            target_price=round(target, 4),
            stop_price=round(stop, 4),
            rationale=f"UBS CTA Momentum: Score={raw_signal:.2f}",
            meta=scores
        )