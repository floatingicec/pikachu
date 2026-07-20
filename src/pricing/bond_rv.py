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
        Asset Swap Spread (ASW) calculation in basis points.
        Rough approx: ASW = Yield - Swap Rate
        """
        # Simplistic yield approx (current yield + capital gain/loss annualized)
        ytm_approx = (coupon + (100 - bond_price) / maturity_years) / ((100 + bond_price) / 2)
        asw_bps = (ytm_approx - swap_rate) * 10000
        return asw_bps

    def compute_z_spread(self, bond_price: float, cashflows: List[float], times: List[float], zero_rates: List[float], isin: str = None) -> float:
        """
        Iterative calculation for Z-spread. Fetches real Z-spread from Bloomberg if ISIN is provided.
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
                logger.error(f"Failed to fetch Z-Spread from Bloomberg for {isin}: {e}")
                
        return None

    def analyze_ctd(self, futures_price: float, bonds: List[Dict]) -> pd.DataFrame:
        """
        Analyzes a basket of bonds to find the Cheapest-to-Deliver (CTD) for a futures contract.
        Fetches real bond prices from Bloomberg.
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
                logger.error(f"Failed to fetch real bond prices from Bloomberg: {e}")

        for b in bonds:
            isin = b.get("isin", "Unknown")
            conversion_factor = b.get("cf", 0.9)
            
            clean_price = bbg_prices.get(isin)
            if clean_price is None:
                continue
                
            accrued = b.get("accrued", 0.0)
            
            # Gross Basis = Clean Price - (Futures Price * CF)
            gross_basis = clean_price - (futures_price * conversion_factor)
            
            # Implied Repo (simplistic)
            # IR = (Invoice Price - Purchase Price) / Purchase Price * (360/days)
            # Cannot compute without repo rates or proper dates, so we leave it as None
            implied_repo = None
            
            results.append({
                "ISIN": isin,
                "Coupon": b.get("coupon", 0),
                "Maturity": b.get("maturity", "Unknown"),
                "Price": clean_price,
                "CF": conversion_factor,
                "Gross_Basis": gross_basis,
                "Implied_Repo": implied_repo
            })
            
        df = pd.DataFrame(results)
        df = df.sort_values("Implied_Repo", ascending=False)
        return df
