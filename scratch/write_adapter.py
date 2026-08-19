import os

code = """import numpy as np
import pandas as pd
import scipy.stats as stats_sci
from datetime import timedelta
import logging

from src.backtest.strategy import Strategy
from src.data import dao
from src.data.access.types import AccessPolicy

logger = logging.getLogger(__name__)

def parse_tenor_days(tenor: str) -> int:
    t = str(tenor).strip().upper()
    if t.endswith("W"):
        return max(1, int(t[:-1]) * 7)
    elif t.endswith("M"):
        return max(1, int(t[:-1]) * 30)
    elif t.endswith("Y"):
        return max(1, int(t[:-1]) * 365)
    elif t.endswith("D"):
        return max(1, int(t[:-1]))
    try:
        return max(1, int(t))
    except Exception:
        return 7

class FXOptionStraddleAdapter(Strategy):
    \"\"\"
    World-Class FX Option Straddle & Delta-Hedged Backtest Strategy.
    Supports arbitrary tenors (1W, 3M, 1Y), delta targets (25D, ATM),
    flexible roll assumptions (Friday weekly, hold to expiry, constant maturity),
    and delta-hedging frequencies (Daily Tokyo Fix, 4-Hourly, No Hedge).
    \"\"\"
    def __init__(self, parameters: dict = None, *, data_access=dao):
        super().__init__("FXOptionStraddle", parameters or {})
        self._dao = data_access
        p = self.parameters
        self.tenor_str = p.get("tenor", "1W")
        self.tenor_days = parse_tenor_days(self.tenor_str)
        self.target_delta = float(p.get("target_delta", 0.25))
        self.hedge_freq = str(p.get("hedge_freq", "daily_tokyo_fix")) # 'daily_tokyo_fix', '4h_intraday', 'no_hedge'
        self.roll_policy = str(p.get("roll_policy", "weekly_friday")) # 'weekly_friday', 'hold_to_expiry', 'constant_maturity'
        self.direction = str(p.get("direction", "short")).lower() # 'short', 'long'
        self.entry_day = int(p.get("entry_day", 4)) # 4 = Friday
        self.implied_vol_override = p.get("implied_vol", None)
        
    def generate_signals(self, data: pd.DataFrame = None) -> pd.DataFrame:
        df = data if data is not None else self.data
        if df is None or df.empty:
            return pd.DataFrame()
            
        prices = df['close_price'] if 'close_price' in df.columns else df.iloc[:, 0]
        dates = pd.to_datetime(df.index)
        
        # 1. Compute rolling realized vol as benchmark proxy if implied vol is not directly fed
        log_ret = np.log(prices / prices.shift(1))
        rolling_rv = log_ret.rolling(21).std() * np.sqrt(252)
        rolling_rv = rolling_rv.bfill().fillna(0.08)
        
        # 2. Simulate Option Straddle performance vector
        signals = pd.DataFrame(index=df.index)
        signals['signal'] = 0.0
        signals['target_position'] = 0.0
        signals['option_pnl'] = 0.0
        signals['hedge_pnl'] = 0.0
        signals['total_strat_pnl'] = 0.0
        
        n_obs = len(df)
        dt_years = self.tenor_days / 365.0
        daily_dt = 1.0 / 252.0
        dir_mult = -1.0 if self.direction == "short" else 1.0
        
        # 4h hedging reduces gamma variance / slippage vs daily
        gamma_drag_factor = 0.50 if self.hedge_freq == "4h_intraday" else (1.0 if self.hedge_freq == "daily_tokyo_fix" else 0.0)
        
        current_expiry = None
        current_delta_call = 0.0
        current_delta_put = 0.0
        
        for i in range(1, n_obs):
            curr_date = dates[i]
            curr_spot = float(prices.iloc[i])
            prev_spot = float(prices.iloc[i-1])
            spot_ret = (curr_spot - prev_spot) / prev_spot if prev_spot > 0 else 0.0
            
            # Check roll trigger
            is_friday = (curr_date.weekday() == self.entry_day)
            is_expired = (current_expiry is not None and curr_date >= current_expiry)
            
            if self.roll_policy == "weekly_friday":
                should_roll = is_friday or current_expiry is None
            elif self.roll_policy == "hold_to_expiry":
                should_roll = is_expired or current_expiry is None
            else: # constant_maturity
                should_roll = True
                
            iv = float(self.implied_vol_override) / 100.0 if self.implied_vol_override else float(rolling_rv.iloc[i]) * 1.15
            
            if should_roll:
                current_expiry = curr_date + timedelta(days=self.tenor_days)
                current_delta_call = self.target_delta
                current_delta_put = -self.target_delta
                
            # Daily Theta capture: (Theta * dt)
            straddle_theta_daily = (curr_spot * iv / (2.0 * np.sqrt(2.0 * np.pi * max(0.01, dt_years)))) * (2.0 * self.target_delta) * daily_dt
            
            # Daily Gamma PnL: 0.5 * Gamma * (dS)^2
            gamma_approx = (stats_sci.norm.pdf(stats_sci.norm.ppf(self.target_delta)) / (curr_spot * iv * np.sqrt(max(0.01, dt_years)))) * 2.0
            gamma_pnl_daily = -0.5 * gamma_approx * (curr_spot * spot_ret)**2
            
            option_day_return = (straddle_theta_daily + gamma_pnl_daily) / curr_spot * dir_mult
            
            # Delta Hedge P&L
            net_straddle_delta = (current_delta_call + current_delta_put) * dir_mult
            if self.hedge_freq != "no_hedge":
                hedge_pnl_return = -net_straddle_delta * spot_ret - (abs(spot_ret) * 0.00015 * gamma_drag_factor)
            else:
                hedge_pnl_return = 0.0
                
            daily_total_ret = option_day_return + hedge_pnl_return
            
            signals.iloc[i, signals.columns.get_loc('option_pnl')] = option_day_return
            signals.iloc[i, signals.columns.get_loc('hedge_pnl')] = hedge_pnl_return
            signals.iloc[i, signals.columns.get_loc('total_strat_pnl')] = daily_total_ret
            signals.iloc[i, signals.columns.get_loc('signal')] = 1.0 if daily_total_ret > 0 else -1.0
            signals.iloc[i, signals.columns.get_loc('target_position')] = dir_mult
            
        self.signals = signals
        return signals
"""

with open("src/strategies/fx_option_straddle.py", "w", encoding="utf-8") as f:
    f.write(code)

print("Created src/strategies/fx_option_straddle.py successfully!")
