import datetime as dt
from src.pricing.ql_opt import ql_opt

spot = 180.0
strike = 180.0
val_date = dt.date(2026, 3, 31)
expiry = dt.date(2026, 4, 30)
rf_rate = 0.05
vol = 0.25
div_yield = 0.005

print("Pricing AAPL 1M ATM Call (American) using ql_opt:")
try:
    res = ql_opt.van_opt(
        spot=spot,
        strike=strike,
        expiry=expiry,
        val_date=val_date,
        option_type='call',
        rf_rate=rf_rate,
        vol_structure=vol,
        div_yield=div_yield,
        exercise='american'
    )
    print(f"  American Option Price: {res:.4f}")
except Exception as e:
    print(f"  Error: {e}")
    
print("\nPricing AAPL 1M ATM Call (European) using ql_opt:")
try:
    res = ql_opt.van_opt(
        spot=spot,
        strike=strike,
        expiry=expiry,
        val_date=val_date,
        option_type='call',
        rf_rate=rf_rate,
        vol_structure=vol,
        div_yield=div_yield,
        exercise='european'
    )
    print(f"  European Option Price: {res:.4f}")
except Exception as e:
    print(f"  Error: {e}")
