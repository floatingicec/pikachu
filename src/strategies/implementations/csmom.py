import pandas as pd
from typing import Optional
from src.strategies.signal_base import BaseStrategy, Signal, UNIVERSES
from src.data.analytics.momentum import MomentumAnalytics

def _make_csmom_class(universe_name: str, assets: list) -> type:
    """Dynamically generates a Cross-Sectional Momentum strategy class for a specific universe."""
    
    clean_name = universe_name.replace(" ", "_").replace("-", "_").lower()
    
    class _CSMOM(BaseStrategy):
        name = f"csmom_{clean_name}"
        required_days = 1200  # Needs 524 days for long MA + 252 for Z-score + buffer
        universe_assets = assets

        def generate(self, asset: str) -> Optional[Signal]:
            # 1. Reject if asset is not in this specific universe
            if asset not in self.universe_assets:
                return None

            # 2. Load data for all peers
            dfs = []
            valid_assets = []
            asset_idx = -1
            
            for peer in self.universe_assets:
                df = self.load_data(peer, days=self.required_days)
                if df is not None and not df.empty and len(df) > 800:
                    dfs.append(df)
                    if peer == asset:
                        asset_idx = len(valid_assets)
                    valid_assets.append(peer)

            # If our target asset failed to load, or we have no peers to compare against
            if asset_idx == -1 or len(dfs) < 2:
                return None

            # 3. Compute cross-sectional momentum
            df_css, df_out_list = MomentumAnalytics.momentum(dfs)
            
            if df_css is None or df_css.empty:
                return None

            # 4. Extract target asset score
            col_name = f'csZ_{asset_idx}'
            if col_name not in df_css.columns:
                return None

            latest_csz = float(df_css[col_name].iloc[-1])
            
            # Fetch latest price from the raw df for the signal entry price
            target_df = dfs[asset_idx]
            price_col = 'close' if 'close' in target_df.columns else 'close_price'
            last_price = float(target_df[price_col].iloc[-1])

            # 5. Determine direction
            if latest_csz > 1.0:
                direction = "long"
                target = last_price * 1.02
                stop = last_price * 0.98
            elif latest_csz < -1.0:
                direction = "short"
                target = last_price * 0.98
                stop = last_price * 1.02
            else:
                direction = "neutral"
                target = 0.0
                stop = 0.0

            confidence = min(abs(latest_csz), 1.0) if direction != "neutral" else 0.0

            return Signal(
                asset=asset,
                direction=direction,
                strategy=self.name,
                confidence=round(confidence, 4),
                entry_price=round(last_price, 4),
                target_price=round(target, 4),
                stop_price=round(stop, 4),
                rationale=f"CSMOM vs {universe_name}: Z-Score = {latest_csz:.2f}",
                meta={
                    "csZ": round(latest_csz, 4),
                    "universe": universe_name,
                    "peers_evaluated": len(valid_assets)
                }
            )

    _CSMOM.__name__ = f"CSMOM_{universe_name.replace(' ', '')}"
    return _CSMOM

# Dynamically inject a strategy class for each universe into the module namespace
# so signal_registry.py discovers them.
for u_name, u_assets in UNIVERSES.items():
    cls = _make_csmom_class(u_name, u_assets)
    globals()[cls.__name__] = cls
