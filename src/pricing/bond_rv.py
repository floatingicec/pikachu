import pandas as pd
import numpy as np
from typing import Dict, List, Optional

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
        ASW = (YTM_approx - Swap_Rate) * 10000
        """
        coupon_val = coupon * 100.0 if coupon < 1.0 else coupon
        swap_rate_val = swap_rate * 100.0 if swap_rate < 1.0 else swap_rate
        maturity = float(maturity_years) if maturity_years > 0 else 1.0
        
        ytm_approx_pct = (coupon_val + (100.0 - bond_price) / maturity) / ((100.0 + bond_price) / 2.0) * 100.0
        asw_bps = (ytm_approx_pct - swap_rate_val) * 100.0
        return float(asw_bps)

    def compute_z_spread(self, bond_price: float, cashflows: List[float], times: List[float], zero_rates: List[float], isin: str = None) -> float:
        """
        Iterative calculation for Z-spread in basis points using semi-annual compounding.
        """
        if bond_price is None or bond_price <= 0:
            raise ValueError("bond_price must be positive")
        if not cashflows or not times or not zero_rates:
            raise ValueError("cashflows, times, and zero_rates must not be empty")
        if len(cashflows) != len(times) or len(times) != len(zero_rates):
            raise ValueError("cashflows, times, and zero_rates must have identical length")

        from scipy.optimize import brentq
        def obj(z):
            pv = sum(cf / (1.0 + (r + z) / 2.0) ** (2.0 * t) for cf, t, r in zip(cashflows, times, zero_rates))
            return pv - bond_price

        try:
            z_sol = brentq(obj, -0.50, 0.50)
            return float(z_sol * 10000.0)
        except Exception:
            try:
                z_sol = brentq(obj, -0.99, 2.0)
                return float(z_sol * 10000.0)
            except Exception:
                return 0.0

    def analyze_ctd(self, futures_price: float, bonds: List[Dict], days_to_delivery: Optional[float] = 45.0) -> pd.DataFrame:
        """
        Analyzes a basket of bonds to find the Cheapest-to-Deliver (CTD) for a futures contract.
        """
        results = []
        days = float(days_to_delivery) if days_to_delivery is not None and days_to_delivery > 0 else 45.0
        
        for b in bonds:
            isin = b.get("isin", "Unknown")
            conversion_factor = float(b.get("cf", 0.9))
            clean_price = float(b.get("clean_price") if b.get("clean_price") is not None else b.get("price", futures_price))
            accrued = float(b.get("accrued", 0.0))
            raw_coupon = float(b.get("coupon", 0.0) or 0.0)
            coupon_pct = raw_coupon * 100.0 if (0.0 < abs(raw_coupon) < 0.25) else raw_coupon
            accrual_basis = float(b.get("day_count_basis", 365.0))
            if b.get("accrued_at_delivery") is not None:
                accrued_delivery = float(b["accrued_at_delivery"])
            elif b.get("accrued_delivery") is not None:
                accrued_delivery = float(b["accrued_delivery"])
            else:
                accrued_delivery = accrued + coupon_pct * (days / accrual_basis)
            interim_coupon = float(b.get("interim_coupon", 0.0) or 0.0)

            invoice_price = (futures_price * conversion_factor) + accrued_delivery + interim_coupon
            purchase_price = clean_price + accrued
            gross_basis = clean_price - (futures_price * conversion_factor)

            implied_repo = (
                ((invoice_price / purchase_price) - 1.0) * (360.0 / days) * 100.0
                if purchase_price > 0.0
                else float("nan")
            )
            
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
        if not df.empty:
            df = df.sort_values("Implied_Repo", ascending=False).reset_index(drop=True)
        return df
