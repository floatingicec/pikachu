from __future__ import annotations

import pandas as pd

from src.risk.macro_surprise_monitor import (
    fetch_chinese_macro_momentum,
    fetch_breakeven_momentum,
    fetch_yield_curve_momentum,
    fetch_fx_sentiment_momentum,
    fetch_us_macro_momentum,
    compute_composite_score,
    get_detailed_signals,
    classify_macro_indicator_tier,
    compute_hard_soft_surprise_breakdown,
)

class MacroSurpriseEngine:
    COMPOSITE_THRESHOLDS = [
        (-float("inf"), -1.5, "Strong Negative", "#ff1744"),
        (-1.5, -0.5, "Negative", "#ffa000"),
        (-0.5, 0.5, "Neutral", "#78909c"),
        (0.5, 1.5, "Positive", "#8bc34a"),
        (1.5, float("inf"), "Strong Positive", "#00c853"),
    ]

    classify_macro_indicator_tier = staticmethod(classify_macro_indicator_tier)
    compute_hard_soft_surprise_breakdown = staticmethod(compute_hard_soft_surprise_breakdown)

    @classmethod
    def classify_composite(cls, z: float) -> tuple:
        """Return (label, color) for a composite z-score."""
        for lo, hi, label, color in cls.COMPOSITE_THRESHOLDS:
            if lo < z <= hi:
                return label, color
        return "Neutral", "#78909c"

    @classmethod
    def fetch_all_data(cls) -> tuple:
        """Fetch all macro momentum data with 3.0x Hard Data weighting."""
        cn = fetch_chinese_macro_momentum()
        be = fetch_breakeven_momentum()
        yc = fetch_yield_curve_momentum()
        fx = fetch_fx_sentiment_momentum()
        us = fetch_us_macro_momentum()
        composite = compute_composite_score(cn_df=cn, be_df=be, yc_df=yc, fx_df=fx, us_df=us)
        details = get_detailed_signals()
        return composite, details, cn, be, yc, fx
