# -*- coding: utf-8 -*-
"""
Signal Engine — Quantitative Signal Generation Framework
Generates systematic trading signals across multiple strategies and asset classes.
"""

from __future__ import annotations

import logging
from typing import List

from src.strategies.signal_base import UNIVERSES, Signal
from src.strategies.signal_registry import get_all_strategies
from src.strategies.implementations.correlation import CorrelationSignal

logger = logging.getLogger(__name__)

# =============================================================================
# Signal Engine — Master Generator
# =============================================================================

class SignalEngine:
    """
    Master signal generator that runs all dynamically loaded strategies across all universes.
    """

    def __init__(self, min_confidence: float = 0.6):
        self.min_confidence = min_confidence
        # Load all strategies using our dynamic registry pattern
        self.strategies = get_all_strategies()

    def run_all_strategies(self, universes: dict = None) -> List[Signal]:
        """
        Run all strategies across specified universes.
        Returns list of Signal objects meeting min_confidence threshold.
        """
        if universes is None:
            universes = UNIVERSES

        all_signals = []

        # Standard strategies (can run on any asset); deduplicate assets across overlapping universes
        std_strategies = [s for s in self.strategies if s.name not in ('correlation', 'kronos_ai', 'event_playbook')]
        seen_assets = set()

        for universe_name, assets in universes.items():
            for asset in assets:
                if asset in seen_assets:
                    continue
                seen_assets.add(asset)
                for strategy in std_strategies:
                    try:
                        sig = strategy.generate(asset)
                        if sig is not None and strategy.validate(sig) and sig.confidence >= self.min_confidence:
                            all_signals.append(sig)
                    except Exception as e:
                        logger.error(f"Strategy {strategy.name} failed on {asset}: {e}")

        # Correlation strategy — special pairs (pass explicit asset_a/asset_b and avoid duplicate asset scans)
        corr_pairs = [
            ("EURUSD", "USDJPY"),    # risk-on/risk-off pair
            ("XAUUSD", "SPX Index"), # gold vs equity
            ("USDCNH", "USDKRW"),    # Asia FX risk (distinct from USDJPY pair above)
        ]
        seen_corr_keys = set()
        for a, b in corr_pairs:
            try:
                corr_strat = CorrelationSignal(asset_a=a, asset_b=b)
                for asset in (a, b):
                    corr_key = (asset, f"{a}/{b}")
                    if corr_key in seen_corr_keys:
                        continue
                    seen_corr_keys.add(corr_key)
                    sig = corr_strat.generate(asset)
                    if sig is not None and corr_strat.validate(sig) and sig.confidence >= self.min_confidence:
                        all_signals.append(sig)
            except Exception as e:
                logger.error(f"Strategy correlation failed on {a}/{b}: {e}")

        return all_signals

    def get_signals_df(self, signals: List[Signal]) -> 'pd.DataFrame':
        """Convert list of Signals to DataFrame for display."""
        import pandas as pd
        if not signals:
            return pd.DataFrame()
            
        data = []
        for s in signals:
            d = s.to_dict()
            meta_str = ", ".join([f"{k}:{v}" for k,v in s.meta.items()]) if s.meta else ""
            d['meta'] = meta_str
            data.append(d)
            
        df = pd.DataFrame(data)
        cols = ['timestamp', 'asset', 'direction', 'strategy', 'confidence', 
                'entry_price', 'target_price', 'stop_price', 'rationale', 'meta']
        return df[cols].sort_values('confidence', ascending=False)
