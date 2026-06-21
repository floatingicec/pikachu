import pandas as pd
import numpy as np
from typing import Dict, List

class BondRVEngine:
    """
    Computes Bond Relative Value metrics: Asset Swap Spread (ASW), Z-spread, 
    Cheapest-to-Deliver (CTD) for futures, and Repo implied rates.
    """
    def __init__(self):
        pass

    def compute_asw(self, bond_price: float, coupon: float, maturity_years: float, swap_rate: float) -> float:
        """
        Mock Asset Swap Spread (ASW) calculation in basis points.
        Rough approx: ASW = Yield - Swap Rate
        """
        # Simplistic yield approx (current yield + capital gain/loss annualized)
        ytm_approx = (coupon + (100 - bond_price) / maturity_years) / ((100 + bond_price) / 2)
        asw_bps = (ytm_approx - swap_rate) * 10000
        return asw_bps

    def compute_z_spread(self, bond_price: float, cashflows: List[float], times: List[float], zero_rates: List[float], isin: str = None) -> float:
        """
        Iterative calculation for Z-spread. Fetches real Z-spread from Bloomberg if ISIN is provided,
        else falls back to a mock value.
        """
        if isin:
            import src.core.api_bloomberg as bw
            import logging
            logger = logging.getLogger(__name__)
            try:
                # Try both Corp and Govt formats for the ISIN
                tickers = [f"{isin} Corp", f"{isin} Govt"]
                df = bw.bdp_cached(tickers, ["YAS_Z_SPRD"])
                if df is not None and not df.empty and "YAS_Z_SPRD" in df.columns:
                    val = df["YAS_Z_SPRD"].dropna()
                    if not val.empty:
                        return float(val.iloc[0])
            except Exception as e:
                logger.warning(f"Failed to fetch Z-Spread from Bloomberg for {isin}: {e}. Using fallback.")

        # In reality this uses a solver (e.g. scipy.optimize.root) to find z
        # PV = sum(CF_i / (1 + z_rate_i + z)^t_i)
        
        base_z_spread = np.random.uniform(20, 60) # bps
        return base_z_spread

    def analyze_ctd(self, futures_price: float, bonds: List[Dict]) -> pd.DataFrame:
        """
        Analyzes a basket of bonds to find the Cheapest-to-Deliver (CTD) for a futures contract.
        Fetches real bond prices from Bloomberg if available, else falls back to mock values.
        """
        import src.core.api_bloomberg as bw
        import logging
        logger = logging.getLogger(__name__)

        results = []
        
        # Try to fetch real prices from Bloomberg for the bonds
        isins = [b.get("isin") for b in bonds if b.get("isin") and b.get("isin") != "Unknown"]
        bbg_prices = {}
        if isins:
            try:
                # Assuming Government bonds for futures delivery basket
                tickers = [f"{isin} Govt" for isin in isins]
                df_bbg = bw.bdp_cached(tickers, ["PX_LAST"])
                if df_bbg is not None and not df_bbg.empty:
                    for ticker in tickers:
                        if ticker in df_bbg.index and not pd.isna(df_bbg.loc[ticker, "PX_LAST"]):
                            isin_code = ticker.split(" ")[0]
                            bbg_prices[isin_code] = float(df_bbg.loc[ticker, "PX_LAST"])
            except Exception as e:
                logger.warning(f"Failed to fetch real bond prices from Bloomberg: {e}")

        for b in bonds:
            isin = b.get("isin", "Unknown")
            conversion_factor = b.get("cf", 0.9)
            
            # Use real Bloomberg price if available, else fallback to mock price
            clean_price = bbg_prices.get(isin, b.get("clean_price", 100.0))
            accrued = b.get("accrued", 0.0)
            
            # Gross Basis = Clean Price - (Futures Price * CF)
            gross_basis = clean_price - (futures_price * conversion_factor)
            
            # Implied Repo (simplistic)
            # IR = (Invoice Price - Purchase Price) / Purchase Price * (360/days)
            implied_repo = max(0, 0.05 - (gross_basis / 100)) # dummy logic
            
            results.append({
                "ISIN": isin,
                "Coupon": b.get("coupon", 0),
                "Maturity": b.get("maturity", "Unknown"),
                "Price": clean_price,
                "CF": conversion_factor,
                "Gross_Basis": gross_basis,
                "Implied_Repo": implied_repo * 100 # %
            })
            
        df = pd.DataFrame(results)
        df = df.sort_values("Implied_Repo", ascending=False)
        return df
