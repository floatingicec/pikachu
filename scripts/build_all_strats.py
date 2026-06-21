import os

STRAT_DIR = "src/strategies/"
os.makedirs(STRAT_DIR, exist_ok=True)

# 2. Volatility Risk Premium
vrp_code = """import pandas as pd
import numpy as np

class VolatilityRiskPremium:
    def __init__(self, rv_window=20, z_threshold=1.5):
        self.rv_window = rv_window
        self.z_threshold = z_threshold

    def generate_signal(self, df_prices, df_implied_vol):
        # Calculate Realized Volatility (Annualized)
        returns = np.log(df_prices / df_prices.shift(1))
        realized_vol = returns.rolling(self.rv_window).std() * np.sqrt(252) * 100
        
        # Volatility Risk Premium = Implied Vol - Realized Vol
        vrp = df_implied_vol - realized_vol
        vrp_zscore = (vrp - vrp.rolling(252).mean()) / vrp.rolling(252).std()
        
        # Signal: Short Volatility if Premium is extremely high
        signal = pd.DataFrame(index=df_prices.index)
        signal['target_position'] = np.where(vrp_zscore > self.z_threshold, -1, 0)
        return signal
"""

# 3. Term Structure Carry
carry_code = """import pandas as pd
import numpy as np

class TermStructureCarry:
    def __init__(self, top_n=2):
        self.top_n = top_n

    def generate_signal(self, df_yields):
        # Rank cross-sectional yields daily
        ranks = df_yields.rank(axis=1, ascending=False)
        
        signals = pd.DataFrame(0, index=df_yields.index, columns=df_yields.columns)
        # Long highest yields
        signals[ranks <= self.top_n] = 1
        # Short lowest yields
        signals[ranks >= (len(df_yields.columns) - self.top_n + 1)] = -1
        
        return signals
"""

# 4. Cross-FX Cointegration (VECM)
vecm_code = """import pandas as pd
import numpy as np
import statsmodels.api as sm

class CrossFXCointegration:
    def __init__(self, window=90, z_threshold=2.0):
        self.window = window
        self.z_threshold = z_threshold

    def generate_signal(self, df_prices, leg1='USDKRW', leg2='USDTWD'):
        spread = pd.Series(index=df_prices.index, dtype=float)
        
        for i in range(self.window, len(df_prices)):
            y = df_prices[leg1].iloc[i-self.window:i]
            x = sm.add_constant(df_prices[leg2].iloc[i-self.window:i])
            model = sm.OLS(y, x).fit()
            spread.iloc[i] = df_prices[leg1].iloc[i] - model.predict([1, df_prices[leg2].iloc[i]])[0]
            
        spread_z = (spread - spread.rolling(self.window).mean()) / spread.rolling(self.window).std()
        
        signal = pd.DataFrame(index=df_prices.index)
        signal['target_position'] = np.select([spread_z > self.z_threshold, spread_z < -self.z_threshold], [-1, 1], default=0)
        return signal
"""

# 5. FX Skew Reversion
skew_code = """import pandas as pd
import numpy as np

class FXSkewReversion:
    def __init__(self, window=60, z_threshold=2.0):
        self.window = window
        self.z_threshold = z_threshold

    def generate_signal(self, df_risk_reversal):
        rr_zscore = (df_risk_reversal - df_risk_reversal.rolling(self.window).mean()) / df_risk_reversal.rolling(self.window).std()
        
        signal = pd.DataFrame(index=df_risk_reversal.index)
        # Fade the panic: if puts are extremely expensive (RR high), sell them / go long asset
        signal['target_position'] = np.select([rr_zscore > self.z_threshold, rr_zscore < -self.z_threshold], [1, -1], default=0)
        return signal
"""

# 6. Central Bank NLP
nlp_code = """import pandas as pd
import numpy as np

class CentralBankNLPDivergence:
    def __init__(self, window=5):
        self.window = window

    def generate_signal(self, df_nlp_scores, base_cb='FED', quote_cb='BOK'):
        # Scores: +1 Hawkish, -1 Dovish
        divergence = df_nlp_scores[base_cb].rolling(self.window).mean() - df_nlp_scores[quote_cb].rolling(self.window).mean()
        
        signal = pd.DataFrame(index=df_nlp_scores.index)
        # If Fed is more hawkish than BoK, Long USD/KRW
        signal['target_position'] = np.sign(divergence)
        return signal
"""

# 7. Positioning Exhaustion
pos_code = """import pandas as pd
import numpy as np

class SpeculativePositioningExhaustion:
    def __init__(self, window=156, z_threshold=2.5):
        self.window = window
        self.z_threshold = z_threshold

    def generate_signal(self, df_net_positioning):
        # 3-year rolling z-score of CFTC net spec length
        pos_zscore = (df_net_positioning - df_net_positioning.rolling(self.window).mean()) / df_net_positioning.rolling(self.window).std()
        
        signal = pd.DataFrame(index=df_net_positioning.index)
        # Fade crowded consensus
        signal['target_position'] = np.select([pos_zscore > self.z_threshold, pos_zscore < -self.z_threshold], [-1, 1], default=0)
        return signal
"""

# 8. Macro Regime Trend
trend_code = """import pandas as pd
import numpy as np

class MacroRegimeTrend:
    def __init__(self, fast=20, slow=120):
        self.fast = fast
        self.slow = slow

    def generate_signal(self, df_prices, df_macro_regime):
        ema_fast = df_prices.ewm(span=self.fast).mean()
        ema_slow = df_prices.ewm(span=self.slow).mean()
        
        trend = np.sign(ema_fast - ema_slow)
        
        # Only take trades aligned with macro regime (e.g. 1=Expansion, -1=Recession)
        # Assuming regime is aligned so that 1 supports the asset
        signal = pd.DataFrame(index=df_prices.index)
        signal['target_position'] = np.where(trend == df_macro_regime, trend, 0)
        return signal
"""

# 9. Tech Lead Lag
lead_lag_code = """import pandas as pd
import numpy as np

class TechLeadLag:
    def __init__(self):
        pass

    def generate_signal(self, df_us_tech, df_asian_fx):
        # US Tech return at T-1 predicts Asian FX open at T
        us_returns = np.log(df_us_tech / df_us_tech.shift(1)).shift(1)
        
        signal = pd.DataFrame(index=df_asian_fx.index)
        # If US Tech is strongly up, Short USD/AsianFX (Long Asian FX)
        signal['target_position'] = np.select([us_returns > 0.015, us_returns < -0.015], [-1, 1], default=0)
        return signal
"""

# 10. Basis Swap Arb
basis_code = """import pandas as pd
import numpy as np

class QuarterEndBasisArb:
    def __init__(self):
        pass

    def generate_signal(self, df_dates):
        signal = pd.DataFrame(0, index=df_dates, columns=['target_position'])
        
        # Execute 10 days before quarter end
        is_q_end_approaching = (df_dates.is_month_end) & (df_dates.month.isin([3, 6, 9, 12]))
        # In a real setup, shift logic to enter T-10 and exit T+1
        signal['target_position'] = np.where(is_q_end_approaching, 1, 0) 
        return signal
"""

files = {
    "vol_risk_premium.py": vrp_code,
    "term_structure_carry.py": carry_code,
    "cross_fx_vecm.py": vecm_code,
    "fx_skew_reversion.py": skew_code,
    "cb_nlp_divergence.py": nlp_code,
    "positioning_exhaustion.py": pos_code,
    "macro_regime_trend.py": trend_code,
    "tech_lead_lag.py": lead_lag_code,
    "basis_swap_arb.py": basis_code
}

for filename, content in files.items():
    with open(os.path.join(STRAT_DIR, filename), "w") as f:
        f.write(content)

print(f"Successfully generated {len(files)} quantitative strategies in {STRAT_DIR}")
