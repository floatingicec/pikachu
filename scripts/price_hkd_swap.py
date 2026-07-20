import os
import sys

# Ensure project root is in sys.path at the very beginning
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import json
import datetime as dt
import math
import QuantLib as ql

def get_fixing_rate(ticker, date_val):
    print("Debug: entering get_fixing_rate")
    date_str = date_val.strftime("%Y-%m-%d")
    
    # Tier 1: Local Parquet cache check (fast, no pandas dependency)
    parquet_path = f"cache/tickers/{ticker}.parquet"
    print(f"Debug: checking if path exists: {parquet_path}")
    if os.path.exists(parquet_path):
        print("Debug: path exists. Importing duckdb...")
        try:
            import duckdb
            print("Debug: duckdb imported. Connecting...")
            conn = duckdb.connect()
            print("Debug: connected. Querying...")
            res = conn.execute(f"SELECT * FROM '{parquet_path}' WHERE CAST(datetime AS DATE) = '{date_str}'").fetchall()
            print("Debug: query complete.")
            conn.close()
            if res:
                # Value is typically in the first non-date column
                val = float(res[0][0]) if not isinstance(res[0][0], (dt.date, dt.datetime)) else float(res[0][1])
                fixing = val / 100.0 if val > 0.1 else val
                print(f"L2 Cache Hit: Retrieved {ticker} fixing for {date_str} from local Parquet: {fixing * 100:.4f}%")
                return fixing
        except Exception as e:
            print(f"L2 cache check failed: {e}")
            
    # Tier 2: Lazy import DataHub to check SQL DB and query Bloomberg
    print(f"Fixing for {ticker} on {date_str} not in local cache. Loading DataHub...")
    try:
        print("Debug: importing s_data_load to patch it...")
        from src.data.s_data_load import s_data_load as sdl_instance
        print("Debug: s_data_load imported. Patching methods...")
        sdl_instance.load_sql_bulk = lambda *args, **kwargs: {}
        sdl_instance.load_bbg_bulk = lambda *args, **kwargs: {}
        sdl_instance.load_bbg = lambda *args, **kwargs: None
        
        print("Debug: importing DataHub from s_data_hub...")
        from src.data.s_data_hub import hub
        print("Debug: DataHub imported. Querying...")
        df = hub.get(ticker, start_date=date_val, end_date=date_val)
        print("Debug: DataHub query complete.")
        if df is not None and not df.empty:
            col = "close_price" if "close_price" in df.columns else df.columns[0]
            val = float(df[col].iloc[0])
            fixing = val / 100.0 if val > 0.1 else val
            print(f"DataHub Hit: Retrieved {ticker} fixing for {date_str}: {fixing * 100:.4f}%")
            return fixing
    except Exception as e:
        print(f"DataHub load/query failed: {e}")
        
    return None

def price_hkd_swap():
    print("=" * 80)
    print("                      HKD INTEREST RATE SWAP VALUATION")
    print("=" * 80)
    
    # Swap specifications
    notional = 100_000_000.0  # 100M HKD
    fixed_rate = 0.03         # 3.0%
    tenor_years = 3
    
    # Dates
    val_date = dt.date(2026, 7, 10)  # Today
    entry_date = dt.date(2026, 4, 10)  # 3 months ago
    
    # QuantLib date setup
    ql_val_date = ql.Date(val_date.day, val_date.month, val_date.year)
    ql_entry_date = ql.Date(entry_date.day, entry_date.month, entry_date.year)
    
    cal = ql.HongKong()
    ql.Settings.instance().evaluationDate = ql_val_date
    
    # Spot start date (2 business days after entry)
    settlement_date = cal.advance(ql_entry_date, 2, ql.Days)
    maturity_date = cal.advance(settlement_date, tenor_years, ql.Years)
    
    print(f"Trade Date:      {entry_date.strftime('%Y-%m-%d')}")
    print(f"Settlement Date: {settlement_date.ISO()}")
    print(f"Maturity Date:   {maturity_date.ISO()}")
    print(f"Valuation Date:  {val_date.strftime('%Y-%m-%d')}")
    print(f"Notional:        {notional:,.2f} HKD")
    print(f"Fixed Rate:      {fixed_rate * 100:.2f}% (Payer)")
    
    # -------------------------------------------------------------------------
    # Bootstrap HKD HIBOR curve using MARKET_RATES from populate_missing_curves.py
    # -------------------------------------------------------------------------
    rates = {
        "ON": 4.28, "1W": 4.35, "1M": 4.42, "3M": 4.55,
        "6M": 4.50, "9M": 4.45, "1Y": 4.40,
        "2Y": 4.30, "3Y": 4.25, "5Y": 4.35,
        "7Y": 4.40, "10Y": 4.50, "15Y": 4.55,
        "20Y": 4.58, "30Y": 4.55,
    }
    
    dc = ql.Actual365Fixed()
    settlement_days = 2
    convention = ql.ModifiedFollowing
    
    def get_period(t):
        m = {
            "ON": ql.Period(1, ql.Days), "1W": ql.Period(1, ql.Weeks),
            "1M": ql.Period(1, ql.Months), "3M": ql.Period(3, ql.Months),
            "6M": ql.Period(6, ql.Months), "9M": ql.Period(9, ql.Months),
            "1Y": ql.Period(1, ql.Years), "2Y": ql.Period(2, ql.Years),
            "3Y": ql.Period(3, ql.Years), "5Y": ql.Period(5, ql.Years),
            "7Y": ql.Period(7, ql.Years), "10Y": ql.Period(10, ql.Years),
            "15Y": ql.Period(15, ql.Years), "20Y": ql.Period(20, ql.Years),
            "30Y": ql.Period(30, ql.Years),
        }
        return m[t]
        
    helpers = []
    for t_str, r_val in rates.items():
        r = r_val / 100.0
        period = get_period(t_str)
        helpers.append(ql.DepositRateHelper(
            ql.QuoteHandle(ql.SimpleQuote(r)),
            period, settlement_days, cal, convention, False, dc
        ))
        
    curve = ql.PiecewiseLogLinearDiscount(ql_val_date, helpers, dc)
    curve.enableExtrapolation()
    curve_handle = ql.YieldTermStructureHandle(curve)
    
    # -------------------------------------------------------------------------
    # Fetch historical fixing from DataHub
    # -------------------------------------------------------------------------
    fixing_ticker = "HIHD03M Index"  # 3M HIBOR
    fixing_date = dt.date(2026, 4, 10)
    
    fixing_val = get_fixing_rate(fixing_ticker, fixing_date)
    if fixing_val is None:
        fixing_val = 0.024  # Fallback to user specified 2.4%
        print(f"Using default fallback fixing: {fixing_val * 100:.4f}%")
        
    # -------------------------------------------------------------------------
    # 1. Exact QuantLib Pricing
    # -------------------------------------------------------------------------
    index = ql.IborIndex("HIBOR3M", ql.Period(3, ql.Months), settlement_days, ql.HKDCurrency(), cal, convention, False, dc, curve_handle)
    index.addFixing(ql.Date(10, 4, 2026), fixing_val)
    
    # Schedule
    fixed_schedule = ql.Schedule(settlement_date, maturity_date, ql.Period(3, ql.Months), cal, convention, convention, ql.DateGeneration.Forward, False)
    floating_schedule = ql.Schedule(settlement_date, maturity_date, ql.Period(3, ql.Months), cal, convention, convention, ql.DateGeneration.Forward, False)
    
    swap = ql.VanillaSwap(
        ql.VanillaSwap.Payer,
        notional,
        fixed_schedule,
        fixed_rate,
        dc,
        floating_schedule,
        index,
        0.0,
        dc
    )
    
    engine = ql.DiscountingSwapEngine(curve_handle)
    swap.setPricingEngine(engine)
    
    ql_npv = swap.NPV()
    fair_rate = swap.fairRate()
    
    # -------------------------------------------------------------------------
    # 2. Simplified PVBP / Interpolation Pricing
    # -------------------------------------------------------------------------
    days_elapsed = (val_date - dt.date(2026, 4, 14)).days
    remaining_tenor = tenor_years - (days_elapsed / 365.25)
    
    rate_2y = rates["2Y"] / 100.0
    rate_3y = rates["3Y"] / 100.0
    interp_rate = rate_2y + (rate_3y - rate_2y) * (remaining_tenor - 2.0) / (3.0 - 2.0)
    
    zero_rate = curve.zeroRate(remaining_tenor, ql.Continuous).rate()
    df = math.exp(-zero_rate * remaining_tenor)
    
    pvbp_approx = remaining_tenor * df
    pnl_pvbp = (interp_rate - fixed_rate) * notional * pvbp_approx
    
    print("\n--- RESULTS ---")
    print(f"QuantLib Bootstrapped Fair Rate today: {fair_rate * 100:.4f}%")
    print(f"QuantLib Bootstrapped Swap NPV:        {ql_npv:,.2f} HKD")
    print(f"Interpolated 2.75Y Swap Rate:          {interp_rate * 100:.4f}%")
    print(f"Remaining Tenor:                      {remaining_tenor:.4f} Years")
    print(f"PVBP-based NPV (approx):               {pnl_pvbp:,.2f} HKD")
    
    # Calculate Entry NPV
    ql.Settings.instance().evaluationDate = ql_entry_date
    entry_curve = ql.PiecewiseLogLinearDiscount(ql_entry_date, helpers, dc)
    entry_curve.enableExtrapolation()
    entry_curve_handle = ql.YieldTermStructureHandle(entry_curve)
    
    entry_index = ql.IborIndex("HIBOR3M", ql.Period(3, ql.Months), settlement_days, ql.HKDCurrency(), cal, convention, False, dc, entry_curve_handle)
    entry_index.addFixing(ql.Date(10, 4, 2026), fixing_val)
    
    entry_swap = ql.VanillaSwap(
        ql.VanillaSwap.Payer,
        notional,
        fixed_schedule,
        fixed_rate,
        dc,
        floating_schedule,
        entry_index,
        0.0,
        dc
    )
    entry_engine = ql.DiscountingSwapEngine(entry_curve_handle)
    entry_swap.setPricingEngine(entry_engine)
    entry_npv = entry_swap.NPV()
    entry_fair_rate = entry_swap.fairRate()
    
    print(f"\nFair Rate at Entry (3M ago):           {entry_fair_rate * 100:.4f}%")
    print(f"Swap NPV at Entry:                     {entry_npv:,.2f} HKD")
    
    net_pnl = ql_npv - entry_npv
    print(f"Net PnL (Change in NPV):               {net_pnl:,.2f} HKD")

if __name__ == "__main__":
    price_hkd_swap()
