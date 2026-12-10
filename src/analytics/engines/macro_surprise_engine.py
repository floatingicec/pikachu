from __future__ import annotations

import time
import pandas as pd

from src.risk.macro_surprise_monitor import (
    fetch_chinese_macro_momentum,
    fetch_breakeven_momentum,
    fetch_yield_curve_momentum,
    fetch_fx_sentiment_momentum,
    fetch_us_macro_momentum,
    fetch_vol_financial_conditions_momentum,
    fetch_commodity_cyclical_momentum,
    compute_composite_score,
    get_detailed_signals,
    classify_macro_indicator_tier,
    compute_hard_soft_surprise_breakdown,
    compute_china_cpi_ppi_dislocation,
)


class MacroSurpriseEngine:
    COMPOSITE_THRESHOLDS = [
        (-float("inf"), -1.5, "Strong Negative", "#ff1744"),
        (-1.5, -0.5, "Negative", "#ffa000"),
        (-0.5, 0.5, "Neutral", "#78909c"),
        (0.5, 1.5, "Positive", "#8bc34a"),
        (1.5, float("inf"), "Strong Positive", "#00c853"),
    ]
    _CACHE: tuple | None = None
    _CACHE_TS: float = 0.0
    _CACHE_TTL: float = 120.0

    classify_macro_indicator_tier = staticmethod(classify_macro_indicator_tier)
    compute_hard_soft_surprise_breakdown = staticmethod(compute_hard_soft_surprise_breakdown)
    compute_china_cpi_ppi_dislocation = staticmethod(compute_china_cpi_ppi_dislocation)

    @classmethod
    def clear_cache(cls) -> None:
        """Reset cached macro surprise bundle."""
        cls._CACHE = None
        cls._CACHE_TS = 0.0

    @classmethod
    def classify_composite(cls, z: float) -> tuple:
        """Return (label, color) for a composite z-score."""
        for lo, hi, label, color in cls.COMPOSITE_THRESHOLDS:
            if lo < z <= hi:
                return label, color
        return "Neutral", "#78909c"

    @classmethod
    def fetch_all_data(cls, force_refresh: bool = False) -> tuple:
        """Fetch all 7 macro momentum pillars once (with 120s TTL cache) and 3.0x Hard Data weighting."""
        now = time.monotonic()
        if not force_refresh and cls._CACHE is not None and (now - cls._CACHE_TS) < cls._CACHE_TTL:
            return cls._CACHE

        cn = fetch_chinese_macro_momentum()
        be = fetch_breakeven_momentum()
        yc = fetch_yield_curve_momentum()
        fx = fetch_fx_sentiment_momentum()
        us = fetch_us_macro_momentum()
        vol = fetch_vol_financial_conditions_momentum()
        cmd = fetch_commodity_cyclical_momentum()
        composite = compute_composite_score(
            cn_df=cn, be_df=be, yc_df=yc, fx_df=fx, us_df=us, vol_df=vol, cmd_df=cmd
        )
        details = get_detailed_signals(dfs=[cn, be, yc, fx, us, vol, cmd])
        bundle = (composite, details, cn, be, yc, fx)
        cls._CACHE = bundle
        cls._CACHE_TS = time.monotonic()
        return bundle
