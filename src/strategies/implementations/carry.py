from typing import Optional
from src.strategies.signal_base import BaseStrategy, Signal, BBG_TICKERS

class CarrySignal(BaseStrategy):
    name = "carry"
    required_days = 30

    def __init__(self, threshold_bps=50):
        self.threshold_bps = threshold_bps  # annualized carry in bps

    def generate(self, asset: str) -> Optional[Signal]:
        # Carry requires interest rate data — use simple short-term rate proxy
        # For FX: use 1M fwd points as proxy for carry
        try:
            import src.core.api_bloomberg as bw
            import datetime as dt
            ticker = BBG_TICKERS.get(asset, asset)
            
            end = dt.datetime.now()
            start = end - dt.timedelta(days=30)

            df = bw.bdh([ticker], ['PX_LAST'], start, end)
            if df is None or df.empty:
                return None

            prices = df['PX_LAST'].dropna() if 'PX_LAST' in df.columns else df.iloc[:, 0].dropna()
            if len(prices) < 5:
                return None

            # Simple carry approximation: change in price over 1M
            # For FX, carry ≈ interest rate differential
            # Use 20-day price change as proxy (annualized)
            if len(prices) < 20:
                return None

            ret_20d = (prices.iloc[-1] / prices.iloc[-20]) - 1
            ann_ret = ret_20d * (252 / 20) * 10000  # annualized bps

            if ann_ret > self.threshold_bps:
                confidence = min(1.0, ann_ret / (self.threshold_bps * 3))
                rationale = f"Carry long: annualized return {ann_ret:.0f}bps > {self.threshold_bps}bps threshold"
                direction = "long"
                entry = prices.iloc[-1]
                target = prices.iloc[-1] * 1.01
                stop = prices.iloc[-1] * 0.98
            elif ann_ret < -self.threshold_bps:
                confidence = min(1.0, abs(ann_ret) / (self.threshold_bps * 3))
                rationale = f"Carry short: annualized return {ann_ret:.0f}bps < -{self.threshold_bps}bps threshold"
                direction = "short"
                entry = prices.iloc[-1]
                target = prices.iloc[-1] * 0.99
                stop = prices.iloc[-1] * 1.02
            else:
                return None

            return Signal(
                asset=asset,
                direction=direction,
                strategy=self.name,
                confidence=round(confidence, 4),
                entry_price=round(entry, 4),
                target_price=round(target, 4),
                stop_price=round(stop, 4),
                rationale=rationale,
                meta={"ann_return_bps": round(ann_ret, 2), "threshold_bps": self.threshold_bps}
            )
        except Exception:
            return None
