import pandas as pd
import datetime as dt
import uuid
import logging
from typing import List, Dict

from src.dashboard.engines.rates_rv_engine import RatesRVEngine
from src.backtest.portfolio_backtester import PortfolioBacktester

logger = logging.getLogger(__name__)

class RatesRVBacktester:
    """
    Bridges RatesRVEngine signals to the unified PortfolioBacktester.
    Runs generate_trade_ideas over a date range, converts abstract signals
    to executable Swap trades, and evaluates their PnL via PortfolioBacktester.
    """
    
    def __init__(self, start_date: dt.date, end_date: dt.date, ccy: str = "USD", curve_key: str = "us_swap_curve"):
        self.start_date = start_date
        self.end_date = end_date
        self.ccy = ccy
        self.curve_key = curve_key
        self.engine = RatesRVEngine()
        self.backtester = PortfolioBacktester(start_date, end_date)
        
    def _map_tenor_to_tickers(self, tenor_str: str) -> dict:
        """Map abstract tenor string (e.g. '10Y', '2s10s') to swap tickers."""
        tickers = {}
        if self.ccy == "USD":
            if tenor_str == "2Y":
                tickers = {'s2_ticker': 'USOSFR2 Curncy', 's10_ticker': 'USOSFR10 Curncy', 'tenor': 2.0}
            elif tenor_str == "5Y":
                tickers = {'s2_ticker': 'USOSFR2 Curncy', 's10_ticker': 'USOSFR10 Curncy', 'tenor': 5.0}
            elif tenor_str == "10Y":
                tickers = {'s2_ticker': 'USOSFR2 Curncy', 's10_ticker': 'USOSFR10 Curncy', 'tenor': 10.0}
            elif tenor_str == "2s10s":
                tickers = {'s2_ticker': 'USOSFR2 Curncy', 's10_ticker': 'USOSFR10 Curncy', 'tenor': 0.0}
            elif tenor_str == "5s30s":
                tickers = {'s2_ticker': 'USOSFR2 Curncy', 's10_ticker': 'USOSFR10 Curncy', 'tenor': 0.0}
        return tickers

    def run(self, rebalance_days: int = 30) -> pd.DataFrame:
        """Run signal generation and execute trades."""
        curr = self.start_date
        notional = 10_000_000.0
        
        while curr < self.end_date:
            try:
                ideas_df = self.engine.generate_trade_ideas(
                    currency=self.ccy,
                    curve_key=self.curve_key,
                    as_of_date=curr,
                    lookback_days=65
                )
            except Exception as e:
                logger.warning(f"Failed to generate ideas for {curr}: {e}")
                ideas_df = pd.DataFrame()
                
            if not ideas_df.empty:
                # Take highest conviction idea
                top_idea = ideas_df.iloc[0]
                
                strategy = top_idea["Strategy"]
                direction = top_idea["Direction"]
                tenor_str = top_idea["Tenor"]
                
                trade_id_base = f"{curr.strftime('%Y%m%d')}_{strategy}_{tenor_str}"
                tickers = self._map_tenor_to_tickers(tenor_str)
                
                if tickers:
                    if strategy == "Outright":
                        trade_type = 'payer' if direction == 'PAY' else 'receiver'
                        
                        specs = {
                            'fixed_rate': 4.0, 
                            'tenor': tickers['tenor'],
                            'notional': notional,
                            's2_ticker': tickers.get('s2_ticker', ''),
                            's10_ticker': tickers.get('s10_ticker', ''),
                            'entry_date': curr,
                            'type': trade_type,
                            'currency': self.ccy
                        }
                        self.backtester.add_trade(f"{trade_id_base}_{str(uuid.uuid4())[:4]}", 'Swap', specs)
                        
                    elif strategy == "Curve Trade":
                        # E.g. 2s10s STEEPENER -> Receive 2Y, Pay 10Y
                        if tenor_str == "2s10s":
                            leg1_tenor, leg2_tenor = 2.0, 10.0
                            if direction == "STEEPENER":
                                leg1_type, leg2_type = 'receiver', 'payer'
                            else: # FLATTENER
                                leg1_type, leg2_type = 'payer', 'receiver'
                        elif tenor_str == "5s30s":
                            leg1_tenor, leg2_tenor = 5.0, 30.0
                            if direction == "STEEPENER":
                                leg1_type, leg2_type = 'receiver', 'payer'
                            else: # FLATTENER
                                leg1_type, leg2_type = 'payer', 'receiver'
                        else:
                            # Fallback for unknown curve trades
                            leg1_tenor, leg2_tenor = 2.0, 10.0
                            leg1_type, leg2_type = 'receiver', 'payer'
                            
                        # Leg 1
                        leg1_specs = {
                            'fixed_rate': 4.0,
                            'tenor': leg1_tenor,
                            'notional': notional,
                            's2_ticker': tickers.get('s2_ticker', ''),
                            's10_ticker': tickers.get('s10_ticker', ''),
                            'entry_date': curr,
                            'type': leg1_type,
                            'currency': self.ccy
                        }
                        
                        # Leg 2: Simple DV01 weighting proxy (e.g., 2Y/10Y -> 10/2 = 5)
                        dv01_ratio = leg2_tenor / leg1_tenor if leg1_tenor > 0 else 1.0
                        leg2_notional = notional / dv01_ratio
                        leg2_specs = {
                            'fixed_rate': 4.0,
                            'tenor': leg2_tenor,
                            'notional': leg2_notional,
                            's2_ticker': tickers.get('s2_ticker', ''),
                            's10_ticker': tickers.get('s10_ticker', ''),
                            'entry_date': curr,
                            'type': leg2_type,
                            'currency': self.ccy
                        }
                        
                        self.backtester.add_trade(f"{trade_id_base}_leg1", 'Swap', leg1_specs)
                        self.backtester.add_trade(f"{trade_id_base}_leg2", 'Swap', leg2_specs)

            curr += dt.timedelta(days=rebalance_days)
            
        self.backtester.run_backtest()
        
        results = self.backtester.get_aggregated_results()
        if not results:
            return pd.DataFrame()
            
        return pd.DataFrame(results)
