from typing import Optional
import logging
from src.strategies.signal_base import BaseStrategy, Signal

logger = logging.getLogger(__name__)

class KronosSignal(BaseStrategy):
    """
    Deep Learning Signal Strategy using the Kronos Foundation Model.
    Feeds 400 days of OHLC data into the model to predict the next 10 days.
    """
    name = "kronos_ai"
    required_days = 400

    def generate(self, asset: str) -> Optional[Signal]:
        prices = self.load_data(asset, days=self.required_days)
        if prices is None or len(prices) < 100:
            return None
            
        try:
            from src.dashboard.engines.kronos_engine import KronosEngine
            # Initialize with small model for speed in signal generation loop
            engine = KronosEngine(model_size="small", max_context=512)
            
            # Predict next 10 days
            res = engine.forecast(
                df_prices=prices, 
                lookback_days=self.required_days, 
                predict_days=10,
                temperature=1.0, 
                samples=3 # Average 3 paths for stability
            )
            
            if not res.get("success", False):
                logger.warning(f"Kronos AI failed for {asset}: {res.get('msg')}")
                return None
                
            last_price = res["last_price"]
            forecast_target = res["forecast_target"]
            
            if last_price <= 0:
                return None
                
            # Calculate predicted return
            expected_return = (forecast_target - last_price) / last_price
            
            # Use dynamically retrieved asset volatility or a static higher threshold (e.g., 3.5%) to reduce noise
            # Using 3.5% as a stricter filter instead of 2%
            threshold = 0.035 

            direction = "neutral"
            confidence = 0.0
            
            if expected_return > threshold:
                direction = "long"
                # Sharper confidence scaling
                confidence = min(0.95, 0.6 + ((expected_return - threshold) * 15)) 
            elif expected_return < -threshold:
                direction = "short"
                confidence = min(0.95, 0.6 + ((abs(expected_return) - threshold) * 15))
                
            if direction == "neutral":
                return None
                
            rationale = f"Kronos AI Forecast: Predicts {asset} to move from {last_price:.4f} to {forecast_target:.4f} ({expected_return*100:.1f}%) in 10 days."
            
            # Target and Stops based on AI prediction
            target_price = forecast_target
            # Tighter stop loss: 1/3 of the predicted distance (giving a 3:1 Reward/Risk ratio)
            stop_distance = abs(last_price - forecast_target) * 0.33
            stop_price = last_price - stop_distance if direction == "long" else last_price + stop_distance
            
            return Signal(
                asset=asset,
                direction=direction,
                strategy=self.name,
                confidence=round(confidence, 2),
                entry_price=round(last_price, 4),
                target_price=round(target_price, 4),
                stop_price=round(stop_price, 4),
                rationale=rationale,
                meta={
                    "model": "Kronos-small",
                    "expected_return": float(expected_return),
                    "forecast_days": 10
                }
            )
            
        except Exception as e:
            logger.error(f"KronosSignal generate error for {asset}: {e}")
            return None
