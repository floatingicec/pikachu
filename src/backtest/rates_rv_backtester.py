import pandas as pd
import datetime as dt
import uuid
import logging
from typing import List, Dict, Optional, Any

from src.dashboard.engines.rates_rv_engine import RatesRVEngine
from src.backtest.portfolio_backtester import PortfolioBacktester

logger = logging.getLogger(__name__)


def calculate_swap_annuity(tenor: float, fixed_rate: float = 4.0, frequency: int = 2) -> float:
    """
    Calculate the present value of a swap annuity factor (DV01 / 1bp per $1 notional).
    Using standard semi-annual fixed leg convention.
    """
    if tenor <= 0:
        return 0.0
    r = (fixed_rate / 100.0) if fixed_rate > 0.00001 else 0.0
    if r == 0.0:
        return float(tenor)
    freq = max(1, int(frequency))
    r_p = r / freq
    n_periods = tenor * freq
    return (1.0 - (1.0 + r_p) ** (-n_periods)) / r


def calculate_swap_dv01(tenor: float, notional: float = 10_000_000.0, fixed_rate: float = 4.0, frequency: int = 2) -> float:
    """
    Calculate swap dollar value of a basis point (DV01) in currency units.
    """
    annuity = calculate_swap_annuity(tenor, fixed_rate, frequency)
    return notional * annuity * 0.0001


def calculate_notional_for_target_dv01(tenor: float, target_dv01: float, fixed_rate: float = 4.0, frequency: int = 2) -> float:
    """
    Calculate required swap notional to achieve a target DV01.
    """
    annuity = calculate_swap_annuity(tenor, fixed_rate, frequency)
    if annuity <= 0.0:
        return 0.0
    dv01_per_unit = annuity * 0.0001
    return target_dv01 / dv01_per_unit


class RatesRVBacktester:
    """
    Bridges RatesRVEngine signals to the unified PortfolioBacktester.
    Runs generate_trade_ideas over a date range, converts abstract signals
    to executable Swap trades with DV01-targeted risk parity sizing,
    and evaluates their PnL via PortfolioBacktester.
    """
    
    def __init__(
        self,
        start_date: dt.date,
        end_date: dt.date,
        ccy: str = "USD",
        curve_key: str = "us_swap_curve",
        sizing_mode: str = "dv01_target",  # "dv01_target" or "fixed_notional"
        target_dv01: float = 10_000.0,
        fixed_notional: float = 10_000_000.0,
        max_notional: Optional[float] = None,
        conviction_weighted: bool = False,
    ):
        self.start_date = start_date
        self.end_date = end_date
        self.ccy = ccy
        self.curve_key = curve_key
        self.sizing_mode = sizing_mode.lower()
        self.target_dv01 = target_dv01
        self.fixed_notional = fixed_notional
        self.max_notional = max_notional
        self.conviction_weighted = conviction_weighted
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

    def _compute_trade_notional(
        self,
        tenor: float,
        fixed_rate: float = 4.0,
        conviction: Optional[float] = None
    ) -> float:
        """
        Compute trade notional according to sizing_mode and risk parameters.
        """
        if self.sizing_mode == "fixed_notional":
            notional = self.fixed_notional
        else:
            effective_target_dv01 = self.target_dv01
            if self.conviction_weighted and conviction is not None and conviction > 0:
                effective_target_dv01 *= (float(conviction) / 5.0)
            notional = calculate_notional_for_target_dv01(tenor, effective_target_dv01, fixed_rate)
            
        if self.max_notional is not None and self.max_notional > 0:
            notional = min(notional, self.max_notional)
            
        return float(notional)

    def run(self, rebalance_days: int = 30) -> pd.DataFrame:
        """Run signal generation and execute trades."""
        curr = self.start_date
        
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
                conviction = top_idea.get("Conviction", 5)
                
                trade_id_base = f"{curr.strftime('%Y%m%d')}_{strategy}_{tenor_str}"
                tickers = self._map_tenor_to_tickers(tenor_str)
                
                if tickers:
                    fixed_rate = 4.0
                    if strategy == "Outright":
                        trade_type = 'payer' if direction == 'PAY' else 'receiver'
                        notional = self._compute_trade_notional(tickers['tenor'], fixed_rate, conviction)
                        
                        specs = {
                            'fixed_rate': fixed_rate, 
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
                            
                        # Sizing for each leg
                        if self.sizing_mode == "fixed_notional":
                            leg1_notional = self.fixed_notional
                            dv01_ratio = leg2_tenor / leg1_tenor if leg1_tenor > 0 else 1.0
                            leg2_notional = self.fixed_notional / dv01_ratio
                            if self.max_notional is not None and self.max_notional > 0:
                                leg1_notional = min(leg1_notional, self.max_notional)
                                leg2_notional = min(leg2_notional, self.max_notional)
                        else:
                            # DV01 risk parity sizing: each leg matches target DV01
                            leg1_notional = self._compute_trade_notional(leg1_tenor, fixed_rate, conviction)
                            leg2_notional = self._compute_trade_notional(leg2_tenor, fixed_rate, conviction)

                        # Leg 1
                        leg1_specs = {
                            'fixed_rate': fixed_rate,
                            'tenor': leg1_tenor,
                            'notional': leg1_notional,
                            's2_ticker': tickers.get('s2_ticker', ''),
                            's10_ticker': tickers.get('s10_ticker', ''),
                            'entry_date': curr,
                            'type': leg1_type,
                            'currency': self.ccy
                        }
                        
                        # Leg 2
                        leg2_specs = {
                            'fixed_rate': fixed_rate,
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
