from typing import Optional
from src.strategies.signal_base import BaseStrategy, Signal

class PositioningSignal(BaseStrategy):
    name = "positioning"
    
    def generate(self, asset: str) -> Optional[Signal]:
        try:
            from src.risk.positioning_engine import PositioningEngine
            engine = PositioningEngine.get_instance()
            df = engine.get_positioning_heatmap()
            if df.empty: return None
            
            row = df[df["Pair"] == asset]
            if row.empty: return None
            row = row.iloc[0]
            
            signal_label = row["Signal"]
            if "EXTREME LONG" in signal_label or "CROWDED LONG" in signal_label:
                direction = "short"  # Fade the crowd
                confidence = 0.8
                rationale = f"Positioning fade: {asset} is {signal_label} (Z={row['Z-Score (3Y)']})"
            elif "EXTREME SHORT" in signal_label or "CROWDED SHORT" in signal_label:
                direction = "long"
                confidence = 0.8
                rationale = f"Positioning fade: {asset} is {signal_label} (Z={row['Z-Score (3Y)']})"
            else:
                return None
                
            prices = self.load_data(asset, days=5)
            p = prices.iloc[-1].item() if prices is not None and not prices.empty else 0.0
            
            return Signal(
                asset=asset,
                direction=direction,
                strategy=self.name,
                confidence=confidence,
                entry_price=round(p, 4) if p else 0.0,
                target_price=round(p*0.98, 4) if direction=="short" else round(p*1.02, 4) if p else 0.0,
                stop_price=round(p*1.02, 4) if direction=="short" else round(p*0.98, 4) if p else 0.0,
                rationale=rationale,
                meta={"zscore_1y": row["Z-Score (1Y)"], "zscore_3y": row["Z-Score (3Y)"]}
            )
        except Exception as e:
            return None
