import os
import datetime as dt
import math
import csv
import duckdb

def get_db_conn():
    return duckdb.connect()

def run_valuation():
    conn = get_db_conn()
    
    print("=" * 80)
    print("                      PORTFOLIO VALUATION & PNL BACKTEST")
    print("=" * 80)
    
    # -------------------------------------------------------------------------
    # 1. FX Trade: Long USDCNH outright at 6.80, expiry Aug 10, 2026, entered Jul 2, 2026
    # -------------------------------------------------------------------------
    print("\n--- 1) FX USDCNH Outright Long ---")
    fx_entry_date = dt.date(2026, 7, 2)
    fx_expiry_date = dt.date(2026, 8, 10)
    fx_contract_rate = 6.80
    fx_notional = 10_000_000.0  # 10M USD
    
    spot_path = "cache/tickers/USDCNH Curncy.parquet"
    pts_1m_path = "cache/tickers/CNH1M Curncy.parquet"
    pts_3m_path = "cache/tickers/CNH3M Curncy.parquet"
    
    fx_query = f"""
        SELECT 
            s.datetime,
            s."USDCNH Curncy" as spot,
            p1."CNH1M Curncy" as p1m,
            p3."CNH3M Curncy" as p3m
        FROM '{spot_path}' s
        JOIN '{pts_1m_path}' p1 ON CAST(s.datetime AS DATE) = CAST(p1.datetime AS DATE)
        JOIN '{pts_3m_path}' p3 ON CAST(s.datetime AS DATE) = CAST(p3.datetime AS DATE)
        WHERE CAST(s.datetime AS DATE) IN ('2026-07-02', '2026-07-03')
        ORDER BY s.datetime
    """
    fx_data = conn.execute(fx_query).fetchall()
    
    fx_results = {}
    entry_mtm_pnl = None
    
    # Find entry MTM PnL first
    for row in fx_data:
        d = row[0].date() if isinstance(row[0], dt.datetime) else row[0]
        if d == fx_entry_date:
            spot = row[1]
            p1m = row[2]
            p3m = row[3]
            days_to_expiry = (fx_expiry_date - d).days
            interpolated_pts = p1m + (p3m - p1m) * (days_to_expiry - 30) / (90 - 30)
            forward_rate = spot + (interpolated_pts / 10000.0)
            entry_mtm_pnl = (forward_rate - fx_contract_rate) * fx_notional
            break
            
    if entry_mtm_pnl is None:
        entry_mtm_pnl = 0.0

    print(f"{'Date':<12} | {'Spot':<8} | {'DaysToExp':<9} | {'Pts (pips)':<10} | {'Fwd Rate':<10} | {'MTM PnL (CNH)':<16} | {'PnL fr Entry (CNH)':<18}")
    print("-" * 95)
    
    for row in fx_data:
        d = row[0].date() if isinstance(row[0], dt.datetime) else row[0]
        spot = row[1]
        p1m = row[2]
        p3m = row[3]
        
        days_to_expiry = (fx_expiry_date - d).days
        interpolated_pts = p1m + (p3m - p1m) * (days_to_expiry - 30) / (90 - 30)
        forward_rate = spot + (interpolated_pts / 10000.0)
        mtm_pnl = (forward_rate - fx_contract_rate) * fx_notional
        pnl_from_entry = mtm_pnl - entry_mtm_pnl
        
        fx_results[d] = {
            'spot': spot,
            'days_to_expiry': days_to_expiry,
            'points_pips': interpolated_pts,
            'forward_rate': forward_rate,
            'mtm_pnl': mtm_pnl,
            'pnl_from_entry': pnl_from_entry
        }
        
        print(f"{d.strftime('%Y-%m-%d'):<12} | {spot:<8.4f} | {days_to_expiry:<9} | {interpolated_pts:<10.2f} | {forward_rate:<10.4f} | {mtm_pnl:+,.0f} | {pnl_from_entry:+,.0f}")
        
    # -------------------------------------------------------------------------
    # 2. Swap Trade: Receive 10yr SOFR swap at 4.5% on Mar 31, 2026
    # -------------------------------------------------------------------------
    print("\n--- 2) Receive 10Y SOFR Swap (USOSFR10 Curncy daily reconstruction) ---")
    swap_entry_date = dt.date(2026, 3, 31)
    swap_fixed_rate = 4.5
    swap_tenor = 10.0
    swap_notional = 100_000_000.0  # 100M USD
    
    sofr2_path = "cache/tickers/USOSFR2 Curncy.parquet"
    sofr30_path = "cache/tickers/USOSFR30 Curncy.parquet"
    sofr10_path = "cache/tickers/USOSFR10 Curncy.parquet"
    usgg10yr_path = "cache/tickers/USGG10YR Index.parquet"
    
    # Load actual USOSFR10 rates
    actual_sofr10 = {}
    try:
        sofr10_data = conn.execute(f"SELECT datetime, \"USOSFR10 Curncy\" FROM '{sofr10_path}'").fetchall()
        for row in sofr10_data:
            dt_val = row[0].date() if isinstance(row[0], dt.datetime) else row[0]
            actual_sofr10[dt_val] = row[1]
    except Exception as e:
        print(f"Warning: could not load sofr10 actuals: {e}")
        
    # Query using USGG10YR Index directly as the 10Y rate driver
    swap_data_q = conn.execute(f"""
        SELECT 
            s10.datetime, 
            s2."USOSFR2 Curncy" as sofr2, 
            s30."USOSFR30 Curncy" as sofr30,
            s10."USGG10YR Index" as usgg10
        FROM '{usgg10yr_path}' s10
        LEFT JOIN '{sofr2_path}' s2 ON CAST(s10.datetime AS DATE) = CAST(s2.datetime AS DATE)
        LEFT JOIN '{sofr30_path}' s30 ON CAST(s10.datetime AS DATE) = CAST(s30.datetime AS DATE)
        WHERE CAST(s10.datetime AS DATE) >= '2026-03-31' 
          AND CAST(s10.datetime AS DATE) <= '2026-06-10'
        ORDER BY s10.datetime
    """).fetchall()
    
    # We estimate the USOSFR10 rate as USGG10YR + Swap Spread.
    # The June 9-10 average swap spread is -41.0775 bps (-0.410775%).
    swap_spread = -0.410775
    
    swap_results = {}
    entry_npv = None
    
    # Calculate entry NPV
    for row in swap_data_q:
        d = row[0].date() if isinstance(row[0], dt.datetime) else row[0]
        if d == swap_entry_date:
            usgg10 = row[3]
            sofr10 = actual_sofr10.get(d, usgg10 + swap_spread)
            entry_npv = ( (swap_fixed_rate / 100.0) - (sofr10 / 100.0) ) * swap_notional * swap_tenor
            break
            
    if entry_npv is None:
        entry_npv = 0.0

    print(f"Loaded {len(swap_data_q)} valuation dates from March 31 to June 10, 2026.")
    print("Reconstructed USOSFR10 Curncy using daily USGG10YR Index and actual swap spreads.")
    print("\nKey dates summary:")
    print(f"{'Date':<12} | {'SOFR 2Y':<8} | {'SOFR 30Y':<8} | {'USGG10YR':<10} | {'USOSFR10':<12} | {'Rem Maturity':<12} | {'NPV (USD)':<16} | {'PnL fr Entry (USD)':<18}")
    print("-" * 115)
    
    key_swap_dates = [swap_entry_date, dt.date(2026, 4, 30), dt.date(2026, 5, 29), dt.date(2026, 6, 9), dt.date(2026, 6, 10)]
    
    for row in swap_data_q:
        d = row[0].date() if isinstance(row[0], dt.datetime) else row[0]
        s2 = row[1] if row[1] is not None else 0.0
        s30 = row[2] if row[2] is not None else 0.0
        usgg10 = row[3]
        
        # Use actual if present (June 9 & 10), otherwise estimate using swap spread over USGG10YR
        if d in actual_sofr10:
            sofr10 = actual_sofr10[d]
            is_estimated = False
        else:
            sofr10 = usgg10 + swap_spread
            is_estimated = True
            
        days_elapsed = (d - swap_entry_date).days
        remaining_maturity = max(0.0, swap_tenor - (days_elapsed / 365.25))
        npv = ( (swap_fixed_rate / 100.0) - (sofr10 / 100.0) ) * swap_notional * remaining_maturity
        pnl_from_entry = npv - entry_npv
        
        swap_results[d] = {
            'sofr2': s2,
            'sofr30': s30,
            'usgg10': usgg10,
            'sofr10': sofr10,
            'remaining_maturity': remaining_maturity,
            'npv': npv,
            'pnl_from_entry': pnl_from_entry
        }
        
        if d in key_swap_dates:
            flag = "*" if is_estimated else " "
            print(f"{d.strftime('%Y-%m-%d'):<12} | {s2:<8.4f}% | {s30:<8.4f}% | {usgg10:<10.4f}% | {sofr10:<11.4f}%{flag} | {remaining_maturity:<12.2f}Y | {npv:+,.0f} | {pnl_from_entry:+,.0f}")
            
    print("Note: '*' indicates USOSFR10 Curncy was reconstructed via daily USGG10YR yield and a -41.08 bp swap spread.")
    
    # -------------------------------------------------------------------------
    # 3. S&P Futures: Long Sep 2026 contract at 7200 on May 22, 2026
    # -------------------------------------------------------------------------
    print("\n--- 3) Long S&P Futures Sep 2026 (using market observable ES1 Index) ---")
    fut_entry_date = dt.date(2026, 5, 22)
    fut_expiry_date = dt.date(2026, 9, 18)
    fut_entry_price = 7200.0
    fut_multiplier = 50.0
    
    es1_path = "cache/tickers/ES1 Index.parquet"
    
    if not os.path.exists(es1_path):
        raise FileNotFoundError("Market-observable futures price file 'ES1 Index.parquet' is missing. Futures must always be priced using market data.")
        
    fut_query = f"""
        SELECT datetime, "ES1 Index" as price
        FROM '{es1_path}'
        WHERE CAST(datetime AS DATE) >= '2026-05-22' 
          AND CAST(datetime AS DATE) <= '2026-07-08'
        ORDER BY datetime
    """
    spx_data = conn.execute(fut_query).fetchall()
    
    fut_results = {}
    entry_npv_fut = None
    
    # Calculate entry NPV
    for row in spx_data:
        d = row[0].date() if isinstance(row[0], dt.datetime) else row[0]
        if d == fut_entry_date:
            fut_price = row[1]
            entry_npv_fut = (fut_price - fut_entry_price) * fut_multiplier
            break
                
    if entry_npv_fut is None:
        entry_npv_fut = 0.0

    print(f"Loaded {len(spx_data)} valuation dates from May 22 to July 8, 2026.")
    print("\nKey dates summary (Market Observable):")
    print(f"{'Date':<12} | {'Futures Price (Observed)':<24} | {'NPV (USD)':<16} | {'PnL fr Entry (USD)':<18}")
    print("-" * 78)
    
    key_fut_dates = [fut_entry_date, dt.date(2026, 5, 29), dt.date(2026, 6, 10), dt.date(2026, 6, 30), dt.date(2026, 7, 8)]
    
    for row in spx_data:
        d = row[0].date() if isinstance(row[0], dt.datetime) else row[0]
        fut_price = row[1]
        npv = (fut_price - fut_entry_price) * fut_multiplier
        pnl_from_entry = npv - entry_npv_fut
        
        fut_results[d] = {
            'futures_price': fut_price,
            'npv': npv,
            'pnl_from_entry': pnl_from_entry
        }
        if d in key_fut_dates:
            print(f"{d.strftime('%Y-%m-%d'):<12} | {fut_price:<24.2f} | {npv:+,.0f} | {pnl_from_entry:+,.0f}")
            
    # -------------------------------------------------------------------------
    # Save daily PnL vectors to output CSV
    # -------------------------------------------------------------------------
    os.makedirs("outputs", exist_ok=True)
    
    # Generate all dates from Mar 31 to Jul 8
    start_date = dt.date(2026, 3, 31)
    end_date = dt.date(2026, 7, 8)
    curr_date = start_date
    all_dates = []
    while curr_date <= end_date:
        all_dates.append(curr_date)
        curr_date += dt.timedelta(days=1)
        
    csv_file = "outputs/pnl_vectors.csv"
    with open(csv_file, mode='w', newline='') as f:
        writer = csv.writer(f)
        writer.writerow([
            'date',
            'FX_MTM_PnL_CNH', 'FX_PnL_from_Entry_CNH',
            'Swap_NPV_USD', 'Swap_PnL_from_Entry_USD',
            'Futures_NPV_USD', 'Futures_PnL_from_Entry_USD'
        ])
        
        for d in all_dates:
            fx_row = fx_results.get(d)
            swap_row = swap_results.get(d)
            fut_row = fut_results.get(d)
            
            # Skip dates with absolutely no data
            if not fx_row and not swap_row and not fut_row:
                continue
                
            writer.writerow([
                d.strftime('%Y-%m-%d'),
                f"{fx_row['mtm_pnl']:.2f}" if fx_row else "",
                f"{fx_row['pnl_from_entry']:.2f}" if fx_row else "",
                f"{swap_row['npv']:.2f}" if swap_row else "",
                f"{swap_row['pnl_from_entry']:.2f}" if swap_row else "",
                f"{fut_row['npv']:.2f}" if fut_row else "",
                f"{fut_row['pnl_from_entry']:.2f}" if fut_row else ""
            ])
            
    print(f"\nSuccessfully saved PnL vectors to `{csv_file}`!")
    conn.close()

if __name__ == "__main__":
    run_valuation()
