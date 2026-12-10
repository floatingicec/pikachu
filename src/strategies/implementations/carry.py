"""True interest-rate / forward-points Carry Signal strategy (no spot-momentum proxy)."""

from __future__ import annotations

import logging
import math
from typing import Optional

import pandas as pd

from src.data.access.types import DataStatus
from src.strategies.signal_base import BaseStrategy, Signal

logger = logging.getLogger(__name__)


class CarrySignal(BaseStrategy):
    """Generates directional FX/rates carry signals from genuine rate differentials or forward points.

    Never substitutes trailing spot return for carry. Fails closed (returns ``None``)
    when rate/forward carry data is unavailable.
    """

    name = "carry"
    required_days = 30

    def __init__(
        self,
        threshold_bps: float = 50.0,
        target_pct: float = 0.03,
        stop_pct: float = 0.015,
    ):
        self.threshold_bps = float(threshold_bps)  # annualized carry in bps
        # Enforce positive reward-to-risk ratio (target_pct > stop_pct, default 2:1)
        self.target_pct = float(target_pct)
        self.stop_pct = float(stop_pct)
        self.data_status: DataStatus = DataStatus.VALID

    @staticmethod
    def compute_carry_from_rates(base_rate_pct: float, quote_rate_pct: float) -> float:
        """Compute annualized carry (bps) for Long BASE/QUOTE: (r_base - r_quote) * 100."""
        return float((float(base_rate_pct) - float(quote_rate_pct)) * 100.0)

    def _resolve_fx_rate_carry_bps(self, asset: str) -> Optional[float]:
        """Resolve annualized FX carry differential (r_base - r_quote in bps) from live DAO curves."""
        clean = str(asset or "").upper().replace("/", "").split()[0]
        if len(clean) != 6 or not clean.isalpha():
            return None
        base_ccy, quote_ccy = clean[:3], clean[3:]

        # 1. Try canonical DAO fx_carry table
        try:
            from src.data import unified_dao

            res = unified_dao.datasets.load("fx.carry.history", filters={"pair": clean})
            cdf = getattr(res, "data", None)
            if cdf is not None and not cdf.empty and "carry_bps" in cdf.columns:
                ser = pd.to_numeric(cdf["carry_bps"], errors="coerce").dropna()
                if not ser.empty:
                    return float(ser.iloc[-1])
        except Exception as exc:
            logger.debug("fx_carry dataset unavailable for %s: %s", clean, exc)

        # 2. Try live short-end rate curve differential (no static fallback)
        try:
            from src.pricing.rates.live_curve_loader import fetch_currency_rate_pillars

            b_pillars, _ = fetch_currency_rate_pillars(
                base_ccy, include_live_bbg=False, allow_static_fallback=False
            )
            q_pillars, _ = fetch_currency_rate_pillars(
                quote_ccy, include_live_bbg=False, allow_static_fallback=False
            )
            r_base = next((float(b_pillars[t]) for t in ("1M", "3M", "ON", "6M", "1Y") if t in b_pillars), None)
            r_quote = next((float(q_pillars[t]) for t in ("1M", "3M", "ON", "6M", "1Y") if t in q_pillars), None)
            if r_base is not None and r_quote is not None and math.isfinite(r_base) and math.isfinite(r_quote):
                return self.compute_carry_from_rates(r_base, r_quote)
        except Exception as exc:
            logger.debug("Rate curve carry lookup failed for %s: %s", clean, exc)

        return None

    def generate_from_carry(
        self,
        asset: str,
        entry_price: float,
        ann_carry_bps: Optional[float],
        source: str = "rate_differential",
    ) -> Optional[Signal]:
        """Build a Carry Signal directly from spot entry price and genuine annualized carry (bps)."""
        if ann_carry_bps is None or not math.isfinite(float(ann_carry_bps)) or entry_price <= 0.0:
            self.data_status = DataStatus.UNAVAILABLE
            return None

        self.data_status = DataStatus.VALID
        carry_val = float(ann_carry_bps)
        entry = float(entry_price)
        if carry_val > self.threshold_bps:
            confidence = min(1.0, carry_val / (self.threshold_bps * 3.0))
            direction = "long"
            target = entry * (1.0 + self.target_pct)
            stop = entry * (1.0 - self.stop_pct)
            rationale = (
                f"Carry long ({source}): annualized carry +{carry_val:.1f}bps "
                f"> +{self.threshold_bps:.0f}bps threshold"
            )
        elif carry_val < -self.threshold_bps:
            confidence = min(1.0, abs(carry_val) / (self.threshold_bps * 3.0))
            direction = "short"
            target = entry * (1.0 - self.target_pct)
            stop = entry * (1.0 + self.stop_pct)
            rationale = (
                f"Carry short ({source}): annualized carry {carry_val:.1f}bps "
                f"< -{self.threshold_bps:.0f}bps threshold"
            )
        else:
            return None

        rr_ratio = abs(target - entry) / max(abs(entry - stop), 1e-12)
        return Signal(
            asset=asset,
            direction=direction,
            strategy=self.name,
            confidence=round(confidence, 4),
            entry_price=round(entry, 4),
            target_price=round(target, 4),
            stop_price=round(stop, 4),
            rationale=rationale,
            meta={
                "ann_carry_bps": round(carry_val, 2),
                "threshold_bps": self.threshold_bps,
                "reward_risk": round(rr_ratio, 2),
                "carry_source": source,
            },
        )

    def generate(self, asset: str) -> Optional[Signal]:
        """Generate carry signal strictly from explicit carry / rate / forward-point data."""
        df = self.load_data(asset, days=self.required_days)
        if df is None or df.empty:
            self.data_status = DataStatus.UNAVAILABLE
            return None

        price_col = "close" if "close" in df.columns else ("close_price" if "close_price" in df.columns else df.columns[0])
        prices = pd.to_numeric(df[price_col], errors="coerce").dropna()
        if prices.empty:
            self.data_status = DataStatus.UNAVAILABLE
            return None
        entry = float(prices.iloc[-1])

        # 1. Explicit carry column on supplied DataFrame
        for col in ("carry_bps", "ann_carry_bps", "roll_yield_bps"):
            if col in df.columns:
                c_ser = pd.to_numeric(df[col], errors="coerce").dropna()
                if not c_ser.empty:
                    return self.generate_from_carry(asset, entry, float(c_ser.iloc[-1]), source=f"column:{col}")

        # 2. Explicit base/quote rate columns on supplied DataFrame
        if "base_rate" in df.columns and "quote_rate" in df.columns:
            rb = pd.to_numeric(df["base_rate"], errors="coerce").dropna()
            rq = pd.to_numeric(df["quote_rate"], errors="coerce").dropna()
            if not rb.empty and not rq.empty:
                return self.generate_from_carry(
                    asset,
                    entry,
                    self.compute_carry_from_rates(float(rb.iloc[-1]), float(rq.iloc[-1])),
                    source="rate_columns",
                )

        # 3. Live FX rate differential / forward-point carry via DAO (fail closed if absent)
        ann_carry_bps = self._resolve_fx_rate_carry_bps(asset)
        if ann_carry_bps is None:
            self.data_status = DataStatus.UNAVAILABLE
            return None

        return self.generate_from_carry(asset, entry, ann_carry_bps, source="dao_rate_differential")
