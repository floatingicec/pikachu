import QuantLib as ql
import pandas as pd
import numpy as np
import plotly.graph_objects as go
from src.analytics.engines.base_ql_engine import BaseQuantLibEngine
import logging

logger = logging.getLogger(__name__)

class OptionPricingEngine(BaseQuantLibEngine):
    """
    Stateful QuantLib engine for pricing vanilla European options.
    Validates required inputs before allowing price computation.
    """
    
    @property
    def required_fields(self):
        return [
            'spot', 'strike', 'valuation_date', 'maturity_date', 
            'risk_free_rate', 'dividend_yield', 'volatility', 'option_type'
        ]
        
    def _to_ql_date(self, d) -> ql.Date:
        if isinstance(d, str):
            d = pd.to_datetime(d).date()
        elif hasattr(d, 'to_pydatetime'):
            d = d.to_pydatetime().date()
        return ql.Date(d.day, d.month, d.year)
        
    def price(self) -> dict:
        self._validate_ready()
        
        # 1. Extract parameters
        spot = float(self.get_data('spot'))
        strike = float(self.get_data('strike'))
        val_date = self._to_ql_date(self.get_data('valuation_date'))
        mat_date = self._to_ql_date(self.get_data('maturity_date'))
        rf_rate = float(self.get_data('risk_free_rate'))
        div_yield = float(self.get_data('dividend_yield'))
        vol = float(self.get_data('volatility'))
        opt_type_str = str(self.get_data('option_type')).lower()
        
        # 2. Setup QuantLib Environment
        ql.Settings.instance().evaluation_date = val_date
        day_count = ql.Actual365Fixed()
        calendar = ql.NullCalendar()
        
        # 3. Construct Process
        spot_handle = ql.QuoteHandle(ql.SimpleQuote(spot))
        flat_ts = ql.YieldTermStructureHandle(ql.FlatForward(val_date, rf_rate, day_count))
        div_ts = ql.YieldTermStructureHandle(ql.FlatForward(val_date, div_yield, day_count))
        flat_vol_ts = ql.BlackVolTermStructureHandle(ql.BlackConstantVol(val_date, calendar, vol, day_count))
        
        bsm_process = ql.BlackScholesMertonProcess(spot_handle, div_ts, flat_ts, flat_vol_ts)
        
        # 4. Construct Option
        ql_opt_type = ql.Option.Call if opt_type_str == 'call' else ql.Option.Put
        payoff = ql.PlainVanillaPayoff(ql_opt_type, strike)
        exercise = ql.EuropeanExercise(mat_date)
        
        option = ql.VanillaOption(payoff, exercise)
        
        # 5. Pricing Engine
        analytic_engine = ql.AnalyticEuropeanEngine(bsm_process)
        option.setPricingEngine(analytic_engine)
        
        # 6. Extract Results
        try:
            npv = option.NPV()
            delta = option.delta()
            gamma = option.gamma()
            vega = option.vega()
            theta = option.thetaPerDay()
            rho = option.rho()
            
            # Generate Payoff Chart
            spots = np.linspace(spot * 0.7, spot * 1.3, 100)
            payoffs = [max(0, s - strike) if ql_opt_type == ql.Option.Call else max(0, strike - s) for s in spots]
            fig = go.Figure(go.Scatter(x=spots, y=payoffs, name="Payoff at Expiry", line=dict(color="#00d2ff")))
            fig.add_vline(x=spot, line_dash="dash", line_color="yellow", annotation_text="Current Spot")
            fig.update_layout(title=f"Theoretical Payoff ({opt_type_str.capitalize()})", 
                              xaxis_title="Underlying Spot", yaxis_title="Payoff",
                              template="plotly_dark", height=300)
            
            return {
                'success': True,
                'npv': npv,
                'greeks': {
                    'delta': delta,
                    'gamma': gamma,
                    'vega': vega,
                    'theta': theta,
                    'rho': rho
                },
                'fig_payoff': fig
            }
        except Exception as e:
            logger.error(f"[OptionPricingEngine] Pricing failed: {e}")
            return {'success': False, 'msg': str(e)}
