import pandas as pd
import numpy as np
from typing import Dict, Optional, Tuple

from src.data import dao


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
        """Load the latest validated normal-volatility cube."""
        return dao.datasets.load("pricing.swaption_vol_cube").require_usable()

    def get_vol(self, expiry: str, tenor: str) -> float:
        """Retrieves volatility for a given expiry and tenor."""
        try:
            vol = self.vol_data[(self.vol_data['Expiry'] == expiry) & (self.vol_data['Tenor'] == tenor)]['NormalVol_bps'].values[0]
            return float(vol)
        except IndexError as exc:
            raise LookupError(
                f"No swaption volatility for expiry={expiry!r}, tenor={tenor!r}"
            ) from exc

    def price_swaption(self, notional: float, strike: float, fwd_rate: float, 
                       expiry_years: float, tenor_years: float, 
                       payer: bool = True, vol_bps: Optional[float] = None) -> Dict:
        """
        Prices a European swaption using Bachelier (Normal) model.
        Returns premium and risk metrics.
        """
        vol = (
            float(vol_bps)
            if vol_bps is not None
            else self.get_vol(_year_tenor(expiry_years), _year_tenor(tenor_years))
        )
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


def _year_tenor(years: float) -> str:
    if years <= 0:
        raise ValueError("tenor must be positive")
    if years < 1:
        months = years * 12
        if not months.is_integer():
            raise ValueError("sub-year tenor must resolve to a whole number of months")
        return f"{int(months)}M"
    if not float(years).is_integer():
        raise ValueError("year tenor must be a whole number")
    return f"{int(years)}Y"
