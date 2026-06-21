import pandas as pd
import numpy as np
import datetime
from typing import List, Dict, Any, Optional

class CommodityFundamentals:
    """
    Handles fetching and formatting of commodity fundamentals data like
    inventory levels (DOE, LME) and supply/demand balances.
    """
    
    def __init__(self):
        pass
        
    def get_inventory_data(self, commodity: str, source: str, weeks: int = 52) -> pd.DataFrame:
        """
        Mock data generator for historical inventory levels.
        source: 'DOE' (crude), 'LME' (metals), 'EIA' (gas)
        """
        end_date = datetime.date.today()
        # Weekly data
        dates = [end_date - datetime.timedelta(weeks=i) for i in range(weeks)]
        dates.reverse()
        
        np.random.seed(hash(f"{commodity}_{source}") % 2**32)
        
        # Base settings based on commodity
        if commodity == 'Copper' and source == 'LME':
            base_inv = 150000  # MT
            vol = 5000
            trend = -500  # Drawing down
        elif commodity == 'WTI' and source == 'DOE':
            base_inv = 420000  # k bbls
            vol = 4000
            trend = 200 # Building
        elif commodity == 'Natural Gas' and source == 'EIA':
            base_inv = 2500 # Bcf
            vol = 50
            # Seasonal trend
            trend = 0
        else:
            base_inv = 100000
            vol = 2000
            trend = 0
            
        inventory = np.zeros(weeks)
        inventory[0] = base_inv
        
        for i in range(1, weeks):
            # Base random walk + trend
            change = np.random.normal(trend, vol)
            
            # Add seasonality for Natural Gas
            if commodity == 'Natural Gas':
                # Injection season (Apr-Oct), Withdrawal (Nov-Mar)
                month = dates[i].month
                if 4 <= month <= 10:
                    change += 40 # Inject
                else:
                    change -= 80 # Withdraw
                    
            inventory[i] = max(0, inventory[i-1] + change)
            
        df = pd.DataFrame({
            'Date': dates,
            'Inventory': inventory
        })
        df.set_index('Date', inplace=True)
        
        # Add 5-year average mock
        df['5Yr_Avg'] = df['Inventory'].rolling(window=12, min_periods=1).mean() * (1 + np.random.normal(0, 0.05, weeks))
        
        return df

    def get_supply_demand_balance(self, commodity: str, year: int) -> Dict[str, Any]:
        """
        Mock data for annual supply/demand balance.
        """
        np.random.seed(hash(f"{commodity}_{year}") % 2**32)
        
        if commodity in ['WTI', 'Brent']:
            supply = np.random.normal(102.5, 1.0) # mbpd
            demand = np.random.normal(103.0, 1.0)
            unit = "mbpd"
        elif commodity == 'Copper':
            supply = np.random.normal(26.0, 0.5) # mn MT
            demand = np.random.normal(26.5, 0.5)
            unit = "mn MT"
        else:
            supply = np.random.normal(100, 5)
            demand = np.random.normal(100, 5)
            unit = "Units"
            
        balance = supply - demand
        
        return {
            'Commodity': commodity,
            'Year': year,
            'Supply': round(supply, 2),
            'Demand': round(demand, 2),
            'Balance': round(balance, 2),
            'Unit': unit,
            'Status': 'Deficit' if balance < 0 else 'Surplus'
        }
