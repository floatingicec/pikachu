from typing import Optional
from src.strategies.signal_base import BaseStrategy, Signal

class EventPlaybookSignal(BaseStrategy):
    name = "event_playbook"
    
    def generate(self, asset: str) -> Optional[Signal]:
        try:
            from src.strategies.event_playbook import get_event_playbook, EVENT_CATALOG
            import re
            pb = get_event_playbook()
            
            best_signal = None
            best_win_rate = 0.0
            
            for event in EVENT_CATALOG.keys():
                df = pb.get_playbook_summary(event, [asset], lookback_years=3)
                if df.empty: continue
                row = df.iloc[0]
                rec = row["Recommendation"]
                
                if "NO CLEAR EDGE" not in rec:
                    match = re.search(r"WR: (\d+)%", rec)
                    wr = float(match.group(1))/100.0 if match else 0.65
                    
                    if wr > best_win_rate:
                        best_win_rate = wr
                        best_signal = (event, rec, wr, row)
                        
            if not best_signal:
                return None
                
            event, rec, wr, row = best_signal
            direction = "long" if "LONG" in rec else "short"
            
            prices = self.load_data(asset, days=5)
            p = prices.iloc[-1].item() if prices is not None and not prices.empty else 0.0
            
            return Signal(
                asset=asset,
                direction=direction,
                strategy=self.name,
                confidence=wr,
                entry_price=round(p, 4) if p else 0.0,
                target_price=round(p*1.02, 4) if direction=="long" else round(p*0.98, 4) if p else 0.0,
                stop_price=round(p*0.98, 4) if direction=="long" else round(p*1.02, 4) if p else 0.0,
                rationale=f"Event Playbook ({event}): {rec}",
                meta={"event": event, "win_rate": wr}
            )
        except Exception as e:
            return None
