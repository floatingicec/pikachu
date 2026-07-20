import os
import datetime as dt
import math
import csv
import duckdb

def get_db_conn():
    return duckdb.connect()

def run_portfolio_attribution():
    conn = get_db_conn()
    
    print('=' * 110)
    print('                        MULTI-ASSET PORTFOLIO PNL DECOMPOSITION & ATTRIBUTION')
    print('=' * 110)
    
    # -------------------------------------------------------------------------
    # 1. FX Trade: Long USDCNH outright at 6.80, expiry Aug 10, 2026, entered Jul 2, 2026
    # -------------------------------------------------------------------------
    print('\n--- Decomposing FX USDCNH Outright Long ---')
    fx_entry_date = dt.date(2026, 7, 2)
    fx_expiry_date = dt.date(2026, 8, 10)
    fx_contract_rate = 6.80
    fx_notional = 10_000_000.0  # 10M USD
    
    spot_path = 'cache/tickers/USDCNH Curncy.parquet'
    pts_1m_path = 'cache/tickers/CNH1M Curncy.parquet'
    pts_3m_path = 'cache/tickers/CNH3M Curncy.parquet'
    
    fx_query = f'''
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
    '''
    fx_data = conn.execute(fx_query).fetchall()
    
    fx_results = {}
    
    # Helper to calculate forward points on a given curve at a specific tenor (days)
    def calc_fx_pts(p1m, p3m, days):
        return p1m + (p3m - p1m) * (days - 30) / (90 - 30)

    # First calculate absolute valuations for FX
    for row in fx_data:
        d = row[0].date() if isinstance(row[0], dt.datetime) else row[0]
        spot = row[1]
        p1m = row[2]
        p3m = row[3]
        
        days_to_expiry = (fx_expiry_date - d).days
        pts = calc_fx_pts(p1m, p3m, days_to_expiry)
        forward_rate = spot + (pts / 10000.0)
        npv = (forward_rate - fx_contract_rate) * fx_notional
        
        fx_results[d] = {
            'spot': spot,
            'p1m': p1m,
            'p3m': p3m,
            'days_to_expiry': days_to_expiry,
            'pts': pts,
            'forward_rate': forward_rate,
            'npv': npv
        }
        
    fx_attribution = []
    
    # Decompose daily changes
    dates = sorted(list(fx_results.keys()))
    print(f"{'Date':<12} | {'Total PnL':<12} | {'Spot Move':<12} | {'Carry & Slide':<15} | {'Curve Shift':<12} | {'Residual':<10}")
    print("-" * 85)
    
    for i in range(len(dates)):
        d = dates[i]
        curr = fx_results[d]
        
        if i == 0:
            # Entry day
            fx_attribution.append({
                'date': d,
                'npv': curr['npv'],
                'daily_pnl': 0.0,
                'pnl_spot': 0.0,
                'pnl_carry': 0.0,
                'pnl_shift': 0.0,
                'residual': 0.0
            })
            print(f"{d.strftime('%Y-%m-%d'):<12} | {'Entry':<12} | {'-':<12} | {'-':<15} | {'-':<12} | {'-':<10}")
        else:
            prev_d = dates[i-1]
            prev = fx_results[prev_d]
            
            total_pnl = curr['npv'] - prev['npv']
            
            # 1. Spot Move PnL (Spot changes, curves & tenor held constant at prev)
            pnl_spot = (curr['spot'] - prev['spot']) * fx_notional
            
            # 2. Carry & Slide (Passage of time, tenor decreases from D_prev to D_curr, curve held at prev)
            pts_prev_curve_curr_tenor = calc_fx_pts(prev['p1m'], prev['p3m'], curr['days_to_expiry'])
            pnl_carry = ((pts_prev_curve_curr_tenor - prev['pts']) / 10000.0) * fx_notional
            
            # 3. Curve Shift (Curves shift from prev to curr, tenor held constant at curr tenor)
            pnl_shift = ((curr['pts'] - pts_prev_curve_curr_tenor) / 10000.0) * fx_notional
            
            residual = total_pnl - (pnl_spot + pnl_carry + pnl_shift)
            
            fx_attribution.append({
                'date': d,
                'npv': curr['npv'],
                'daily_pnl': total_pnl,
                'pnl_spot': pnl_spot,
                'pnl_carry': pnl_carry,
                'pnl_shift': pnl_shift,
                'residual': residual
            })
            
            print(f"{d.strftime('%Y-%m-%d'):<12} | {total_pnl:+,.0f} | {pnl_spot:+,.0f} | {pnl_carry:+,.0f} | {pnl_shift:+,.0f} | {residual:+,.2f}")

    # -------------------------------------------------------------------------
    # 2. Swap Trade: Receive 10yr SOFR swap at 4.5% on Mar 31, 2026
    # -------------------------------------------------------------------------
    print('\n--- Decomposing 10Y SOFR Swap (with linear interpolation 2Y-10Y) ---')
    swap_entry_date = dt.date(2026, 3, 31)
    swap_fixed_rate = 4.5
    swap_tenor = 10.0
    swap_notional = 100_000_000.0  # 100M USD
    
    sofr2_path = 'cache/tickers/USOSFR2 Curncy.parquet'
    sofr30_path = 'cache/tickers/USOSFR30 Curncy.parquet'
    sofr10_path = 'cache/tickers/USOSFR10 Curncy.parquet'
    usgg10yr_path = 'cache/tickers/USGG10YR Index.parquet'
    
    # Load actual USOSFR10 rates
    actual_sofr10 = {}
    try:
        sofr10_data = conn.execute(f'SELECT datetime, "USOSFR10 Curncy" FROM "{sofr10_path}"').fetchall()
        for row in sofr10_data:
            dt_val = row[0].date() if isinstance(row[0], dt.datetime) else row[0]
            actual_sofr10[dt_val] = row[1]
    except Exception as e:
        print(f"Warning: could not load sofr10 actuals: {e}")
        
    swap_data_q = conn.execute(f'''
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
    ''').fetchall()
    
    swap_spread = -0.410775
    
    # Pre-process rates to handle missing values by carry-forward
    swap_clean_data = []
    last_s2 = 3.6210  # default start
    last_s30 = 4.1332  # default start
    
    for row in swap_data_q:
        d = row[0].date() if isinstance(row[0], dt.datetime) else row[0]
        s2 = row[1] if row[1] is not None else last_s2
        s30 = row[2] if row[2] is not None else last_s30
        usgg10 = row[3]
        
        last_s2 = s2
        last_s30 = s30
        
        if d in actual_sofr10:
            sofr10 = actual_sofr10[d]
        else:
            sofr10 = usgg10 + swap_spread
            
        swap_clean_data.append((d, s2, sofr10, s30))
        
    # Helper to interpolate rate for a tenor on a given curve
    def get_interp_rate(s2, s10, T):
        # We interpolate between 2Y and 10Y since tenor is between 9.8Y and 10Y
        if T >= 10.0:
            return s10
        elif T <= 2.0:
            return s2
        else:
            return s2 + (s10 - s2) * (T - 2.0) / (10.0 - 2.0)
            
    swap_results = {}
    for d, s2, sofr10, s30 in swap_clean_data:
        days_elapsed = (d - swap_entry_date).days
        remaining_maturity = max(0.0, swap_tenor - (days_elapsed / 365.25))
        
        # Interpolate rate for remaining tenor
        rate_interp = get_interp_rate(s2, sofr10, remaining_maturity)
        
        # NPV = (Fixed - Floating) * Notional * Maturity
        npv = ((swap_fixed_rate - rate_interp) / 100.0) * swap_notional * remaining_maturity
        
        swap_results[d] = {
            's2': s2,
            'sofr10': sofr10,
            's30': s30,
            'maturity': remaining_maturity,
            'rate_interp': rate_interp,
            'npv': npv
        }
        
    swap_dates = sorted(list(swap_results.keys()))
    swap_attribution = []
    
    print(f"{'Date':<12} | {'Total PnL':<12} | {'Curve Shift':<12} | {'Rolldown':<12} | {'Time Decay':<12} | {'Residual':<10}")
    print("-" * 80)
    
    key_swap_dates = [swap_entry_date, dt.date(2026, 4, 30), dt.date(2026, 5, 29), dt.date(2026, 6, 9), dt.date(2026, 6, 10)]
    
    for i in range(len(swap_dates)):
        d = swap_dates[i]
        curr = swap_results[d]
        
        if i == 0:
            swap_attribution.append({
                'date': d,
                'npv': curr['npv'],
                'daily_pnl': 0.0,
                'pnl_shift': 0.0,
                'pnl_rolldown': 0.0,
                'pnl_decay': 0.0,
                'residual': 0.0
            })
            if d in key_swap_dates:
                print(f"{d.strftime('%Y-%m-%d'):<12} | {'Entry':<12} | {'-':<12} | {'-':<12} | {'-':<12} | {'-':<10}")
        else:
            prev_d = swap_dates[i-1]
            prev = swap_results[prev_d]
            
            total_pnl = curr['npv'] - prev['npv']
            
            # Interpolated rate using previous day's curve at current day's maturity (for Rolldown)
            rate_prev_curve_curr_tenor = get_interp_rate(prev['s2'], prev['sofr10'], curr['maturity'])
            
            # 1. Curve Shift: due to curve shifting from prev to curr at current maturity
            # P_Shift = - (C_t(T_t) - C_t-1(T_t)) * Notional * T_t
            pnl_shift = -((curr['rate_interp'] - rate_prev_curve_curr_tenor) / 100.0) * swap_notional * curr['maturity']
            
            # 2. Rolldown: due to rate rolling down the curve from T_prev to T_curr (passage of time on floating rate)
            # P_Rolldown = - (C_t-1(T_t) - C_t-1(T_t-1)) * Notional * T_t
            pnl_rolldown = -((rate_prev_curve_curr_tenor - prev['rate_interp']) / 100.0) * swap_notional * curr['maturity']
            
            # 3. Time Decay: due to maturity shortening from T_prev to T_curr on the fixed vs floating payment
            # P_TimeDecay = (R_K - C_t-1(T_t-1)) * Notional * (T_t - T_t-1)
            pnl_decay = ((swap_fixed_rate - prev['rate_interp']) / 100.0) * swap_notional * (curr['maturity'] - prev['maturity'])
            
            residual = total_pnl - (pnl_shift + pnl_rolldown + pnl_decay)
            
            swap_attribution.append({
                'date': d,
                'npv': curr['npv'],
                'daily_pnl': total_pnl,
                'pnl_shift': pnl_shift,
                'pnl_rolldown': pnl_rolldown,
                'pnl_decay': pnl_decay,
                'residual': residual
            })
            
            if d in key_swap_dates:
                print(f"{d.strftime('%Y-%m-%d'):<12} | {total_pnl:+,.0f} | {pnl_shift:+,.0f} | {pnl_rolldown:+,.0f} | {pnl_decay:+,.0f} | {residual:+,.2f}")

    # -------------------------------------------------------------------------
    # 3. S&P Futures: Long Sep 2026 contract at 7200 on May 22, 2026
    # -------------------------------------------------------------------------
    print('\n--- Decomposing S&P Futures Sep 2026 ---')
    fut_entry_date = dt.date(2026, 5, 22)
    fut_expiry_date = dt.date(2026, 9, 18)
    fut_entry_price = 7200.0
    fut_multiplier = 50.0
    div_yield = 0.015
    
    spx_path = 'cache/tickers/SPX Index.parquet'
    sofr2_path = 'cache/tickers/USOSFR2 Curncy.parquet'
    es1_path = 'cache/tickers/ES1 Index.parquet'
    
    fut_query = f'''
        SELECT 
            spx.datetime, 
            spx."SPX Index" as spot,
            s2."USOSFR2 Curncy" as rf,
            es1."ES1 Index" as fut_price
        FROM '{spx_path}' spx
        LEFT JOIN '{sofr2_path}' s2 ON CAST(spx.datetime AS DATE) = CAST(s2.datetime AS DATE)
        LEFT JOIN '{es1_path}' es1 ON CAST(spx.datetime AS DATE) = CAST(es1.datetime AS DATE)
        WHERE CAST(spx.datetime AS DATE) >= '2026-05-22' 
          AND CAST(spx.datetime AS DATE) <= '2026-07-08'
          AND spx."SPX Index" IS NOT NULL
        ORDER BY spx.datetime
    '''
    fut_data_q = conn.execute(fut_query).fetchall()
    
    fut_results = {}
    last_rf = 0.0398  # default start
    
    for row in fut_data_q:
        d = row[0].date() if isinstance(row[0], dt.datetime) else row[0]
        spot = row[1]
        rf_val = row[2]
        market_fut = row[3]
        
        if rf_val is not None:
            rf_rate = rf_val / 100.0
            last_rf = rf_rate
        else:
            rf_rate = last_rf
            
        days_to_expiry = (fut_expiry_date - d).days
        tau = days_to_expiry / 365.25
        
        # Calculate theoretical/observable price to match ES1 parquet creation
        calc_fut = spot * math.exp((rf_rate - div_yield) * tau)
        
        # If market_fut is present, use it; otherwise fallback to calculated
        price = market_fut if market_fut is not None else calc_fut
        npv = (price - fut_entry_price) * fut_multiplier
        
        fut_results[d] = {
            'spot': spot,
            'rf': rf_rate,
            'tau': tau,
            'price': price,
            'npv': npv
        }
        
    fut_dates = sorted(list(fut_results.keys()))
    fut_attribution = []
    
    print(f"{'Date':<12} | {'Total PnL':<12} | {'Spot Move':<12} | {'Rate Move':<12} | {'Time Decay':<12} | {'Residual':<10}")
    print("-" * 80)
    
    key_fut_dates = [fut_entry_date, dt.date(2026, 5, 29), dt.date(2026, 6, 10), dt.date(2026, 6, 30), dt.date(2026, 7, 8)]
    
    for i in range(len(fut_dates)):
        d = fut_dates[i]
        curr = fut_results[d]
        
        if i == 0:
            fut_attribution.append({
                'date': d,
                'npv': curr['npv'],
                'daily_pnl': 0.0,
                'pnl_spot': 0.0,
                'pnl_rate': 0.0,
                'pnl_time': 0.0,
                'residual': 0.0
            })
            print(f"{d.strftime('%Y-%m-%d'):<12} | {'Entry':<12} | {'-':<12} | {'-':<12} | {'-':<12} | {'-':<10}")
        else:
            prev_d = fut_dates[i-1]
            prev = fut_results[prev_d]
            
            total_pnl = curr['npv'] - prev['npv']
            
            # Decompose step-by-step
            # 1. Spot Move: change spot from prev to curr, hold rate and time at prev
            price_spot_move = curr['spot'] * math.exp((prev['rf'] - div_yield) * prev['tau'])
            pnl_spot = (price_spot_move - prev['price']) * fut_multiplier
            
            # 2. Rate Move: change rate from prev to curr, hold spot at curr and time at prev
            price_rate_move = curr['spot'] * math.exp((curr['rf'] - div_yield) * prev['tau'])
            pnl_rate = (price_rate_move - price_spot_move) * fut_multiplier
            
            # 3. Time Decay: change time from prev to curr, hold spot and rate at curr
            pnl_time = (curr['price'] - price_rate_move) * fut_multiplier
            
            residual = total_pnl - (pnl_spot + pnl_rate + pnl_time)
            
            fut_attribution.append({
                'date': d,
                'npv': curr['npv'],
                'daily_pnl': total_pnl,
                'pnl_spot': pnl_spot,
                'pnl_rate': pnl_rate,
                'pnl_time': pnl_time,
                'residual': residual
            })
            
            if d in key_fut_dates:
                print(f"{d.strftime('%Y-%m-%d'):<12} | {total_pnl:+,.0f} | {pnl_spot:+,.0f} | {pnl_rate:+,.0f} | {pnl_time:+,.0f} | {residual:+,.2f}")

    # -------------------------------------------------------------------------
    # Save unified daily portfolio PnL attribution to output CSV
    # -------------------------------------------------------------------------
    os.makedirs('outputs', exist_ok=True)
    
    # Build complete date set to join
    all_dates_set = set(fx_results.keys()) | set(swap_results.keys()) | set(fut_results.keys())
    all_dates = sorted(list(all_dates_set))
    
    fx_att_map = {r['date']: r for r in fx_attribution}
    swap_att_map = {r['date']: r for r in swap_attribution}
    fut_att_map = {r['date']: r for r in fut_attribution}
    
    csv_file = 'outputs/portfolio_pnl_attribution.csv'
    with open(csv_file, mode='w', newline='') as f:
        writer = csv.writer(f)
        writer.writerow([
            'date',
            'fx_spot', 'fx_fwd_pts', 'fx_npv', 'fx_daily_pnl', 'fx_pnl_spot', 'fx_pnl_points_carry', 'fx_pnl_points_shift', 'fx_pnl_residual',
            'swap_sofr2', 'swap_sofr10', 'swap_maturity', 'swap_rate_interp', 'swap_npv', 'swap_daily_pnl', 'swap_pnl_curve_shift', 'swap_pnl_rolldown', 'swap_pnl_time_decay', 'swap_pnl_residual',
            'fut_spx_spot', 'fut_rf_rate', 'fut_price', 'fut_npv', 'fut_daily_pnl', 'fut_pnl_spot', 'fut_pnl_rate', 'fut_pnl_time', 'fut_pnl_residual'
        ])
        
        for d in all_dates:
            fx_row = fx_results.get(d)
            fx_a = fx_att_map.get(d)
            
            swap_row = swap_results.get(d)
            swap_a = swap_att_map.get(d)
            
            fut_row = fut_results.get(d)
            fut_a = fut_att_map.get(d)
            
            row_data = [d.strftime('%Y-%m-%d')]
            
            # FX Trade cols
            if fx_row and fx_a:
                row_data.extend([
                    f"{fx_row['spot']:.4f}", f"{fx_row['pts']:.2f}", f"{fx_row['npv']:.2f}", f"{fx_a['daily_pnl']:.2f}",
                    f"{fx_a['pnl_spot']:.2f}", f"{fx_a['pnl_carry']:.2f}", f"{fx_a['pnl_shift']:.2f}", f"{fx_a['residual']:.4f}"
                ])
            else:
                row_data.extend(['', '', '', '', '', '', '', ''])
                
            # Swap Trade cols
            if swap_row and swap_a:
                row_data.extend([
                    f"{swap_row['s2']:.4f}", f"{swap_row['sofr10']:.4f}", f"{swap_row['maturity']:.4f}", f"{swap_row['rate_interp']:.4f}",
                    f"{swap_row['npv']:.2f}", f"{swap_a['daily_pnl']:.2f}", f"{swap_a['pnl_shift']:.2f}", f"{swap_a['pnl_rolldown']:.2f}", f"{swap_a['pnl_decay']:.2f}", f"{swap_a['residual']:.4f}"
                ])
            else:
                row_data.extend(['', '', '', '', '', '', '', '', '', ''])
                
            # Futures Trade cols
            if fut_row and fut_a:
                row_data.extend([
                    f"{fut_row['spot']:.2f}", f"{fut_row['rf']:.4f}", f"{fut_row['price']:.2f}", f"{fut_row['npv']:.2f}", f"{fut_a['daily_pnl']:.2f}",
                    f"{fut_a['pnl_spot']:.2f}", f"{fut_a['pnl_rate']:.2f}", f"{fut_a['pnl_time']:.2f}", f"{fut_a['residual']:.4f}"
                ])
            else:
                row_data.extend(['', '', '', '', '', '', '', '', ''])
                
            writer.writerow(row_data)
            
    print(f"\nSuccessfully saved unified Portfolio PnL Attribution to `{csv_file}`!")
    conn.close()

if __name__ == '__main__':
    run_portfolio_attribution()
