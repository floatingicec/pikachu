import pandas as pd
import numpy as np
from typing import Dict, Optional, Tuple

class SwaptionPricer:
    """
    Prices Swaptions and builds volatility cubes (Normal/Bachelier or Lognormal/Black).
    """
    def __init__(self, vol_data: Optional[pd.DataFrame] = None):
        if vol_data is not None:
            self.vol_data = vol_data
        else:
            self.vol_data = self._load_vol_cube()

    def _load_vol_cube(self) -> pd.DataFrame:
        """Loads implied normal volatility surface from database.

        Note: vol_surfaces stores FX vol data (pair/tenor/atm_vol/rr_25/bf_25),
        not swaption cubes. Swaption vol storage is a future feature; for now
        we use the sample-data fallback below.
        """
        try:
            from src.core.db_pool import get_pooled_engine
            engine = get_pooled_engine('pikachu_v2', 'maria')
            query = "SELECT tenor AS Expiry, tenor AS Tenor, atm_vol AS NormalVol_bps FROM vol_surfaces LIMIT 1"
            df = pd.read_sql(query, engine)
            if not df.empty:
                return df
        except Exception:
            pass  # Fall through to sample-data fallback
            
        # Fallback to static structure if DB is unavailable
        expiries = ['1M', '3M', '6M', '1Y', '2Y', '5Y', '10Y']
        tenors = ['1Y', '2Y', '5Y', '10Y', '20Y', '30Y']
        
        data = []
        for e in expiries:
            for t in tenors:
                # Volatility generally increases with expiry but can invert
                base_vol = 80 + np.random.normal(0, 5) 
                data.append({"Expiry": e, "Tenor": t, "NormalVol_bps": round(base_vol, 2)})
        
        return pd.DataFrame(data)

    def get_vol(self, expiry: str, tenor: str) -> float:
        """Retrieves volatility for a given expiry and tenor."""
        try:
            vol = self.vol_data[(self.vol_data['Expiry'] == expiry) & (self.vol_data['Tenor'] == tenor)]['NormalVol_bps'].values[0]
            return float(vol)
        except IndexError:
            return 85.0 # default fallback

    def price_swaption(self, notional: float, strike: float, fwd_rate: float, 
                       expiry_years: float, tenor_years: float, 
                       payer: bool = True, vol_bps: Optional[float] = None) -> Dict:
        """
        Prices a European swaption using Bachelier (Normal) model.
        Returns premium and risk metrics.
        """
        vol = vol_bps if vol_bps is not None else 85.0
        vol_dec = vol / 10000.0
        
        # Extremely simplified Normal (Bachelier) pricing approximation
        # using standard normal CDF/PDF approximations
        from scipy.stats import norm
        
        d = (fwd_rate - strike) / (vol_dec * np.sqrt(expiry_years) + 1e-9)
        
        if payer:
            price_annuity = (fwd_rate - strike) * norm.cdf(d) + vol_dec * np.sqrt(expiry_years) * norm.pdf(d)
        else:
            price_annuity = (strike - fwd_rate) * norm.cdf(-d) + vol_dec * np.sqrt(expiry_years) * norm.pdf(d)
            
        # Annuity approx (assuming continuous discounting)
        annuity = tenor_years # Rough approx without curve
        premium = notional * price_annuity * annuity
        
        vega = notional * np.sqrt(expiry_years) * norm.pdf(d) * annuity * 10000 # per 1% vol

        return {
            "type": "Payer" if payer else "Receiver",
            "strike": strike,
            "fwd_rate": fwd_rate,
            "expiry": f"{expiry_years}Y",
            "tenor": f"{tenor_years}Y",
            "vol_bps": vol,
            "premium": premium,
            "vega": vega
        }
