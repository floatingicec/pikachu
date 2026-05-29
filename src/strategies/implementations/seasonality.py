from typing import Optional
from datetime import datetime
from src.strategies.signal_base import BaseStrategy, Signal

class SeasonalitySignal(BaseStrategy):
    name = "seasonality"
    required_days = 365

    # Map: month number → directional bias for CNY month / FOMC weeks
    MONTH_BIAS = {
        1: None,     # neutral
        2: None,
        3: "short",  # CNY repatriation
        4: None,
        5: None,
        6: "long",   # CNY strength season
        7: None,
        8: None,
        9: "long",   # CNY month-end strength
        10: None,
        11: "long",  # pre-CNY month
        12: "short", # CNY outflows
    }

    # FOMC meeting months (approximate)
    FOMC_MONTHS = [1, 3, 5, 6, 7, 9, 10, 11, 12]
    FOMC_WEEKS = [2, 3]  # 2nd and 3rd week of those months

    def __init__(self, price_col='close', confidence_boost=0.65):
        self.price_col = price_col
        self.confidence_boost = confidence_boost

    def generate(self, asset: str) -> Optional[Signal]:
        df = self.load_data(asset)
        if df is None or len(df) < 365:
            return None

        now = datetime.now()
        month = now.month
        week = now.isocalendar()[1]

        # Check CNY month bias
        cny_bias = self.MONTH_BIAS.get(month, None)

        # Check FOMC week
        is_fomc_week = month in self.FOMC_MONTHS and week in self.FOMC_WEEKS

        direction = None
        rationale = None

        if cny_bias == "long":
            rationale = f"Seasonality long: CNY month (month={month})"
            direction = "long"
        elif cny_bias == "short":
            rationale = f"Seasonality short: CNY month (month={month})"
            direction = "short"
        elif is_fomc_week:
            rationale = f"Seasonality short: FOMC week (month={month}, week={week})"
            direction = "short"

        if direction is None:
            return None

        prices = df[self.price_col].dropna()
        p = prices.iloc[-1]

        if direction == "long":
            target = p * 1.02
            stop = p * 0.98
        else:
            target = p * 0.98
            stop = p * 1.02

        return Signal(
            asset=asset,
            direction=direction,
            strategy=self.name,
            confidence=self.confidence_boost,
            entry_price=round(p, 4),
            target_price=round(target, 4),
            stop_price=round(stop, 4),
            rationale=rationale,
            meta={"month": month, "week": week, "is_fomc_week": is_fomc_week}
        )
