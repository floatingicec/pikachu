import os
import math
import datetime as dt
import csv
import duckdb

def get_db_conn():
    return duckdb.connect()

def norm_cdf(x):
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))

def norm_pdf(x):
    return math.exp(-0.5 * x ** 2) / math.sqrt(2.0 * math.pi)

def calculate_greeks(S, K, T, r, sigma, q, option_type='call'):
    if T <= 0:
        return {
            'price': max(0.0, S - K) if option_type == 'call' else max(0.0, K - S),
            'delta': 1.0 if option_type == 'call' and S > K else 0.0,
            'gamma': 0.0,
            'vega': 0.0,
            'theta': 0.0,
            'rho': 0.0
        }
        
    d1 = (math.log(S / K) + (r - q + 0.5 * sigma ** 2) * T) / (sigma * math.sqrt(T))
    d2 = d1 - sigma * math.sqrt(T)
    
    # Cumulative distributions
    N_d1 = norm_cdf(d1)
    N_d2 = norm_cdf(d2)
    n_d1 = norm_pdf(d1)
    
    # Discount factors
    df_q = math.exp(-q * T)
    df_r = math.exp(-r * T)
    
    if option_type == 'call':
        price = S * df_q * N_d1 - K * df_r * N_d2
        delta = df_q * N_d1
        rho = K * T * df_r * N_d2
        theta = (
            - (S * df_q * n_d1 * sigma) / (2.0 * math.sqrt(T))
            - r * K * df_r * N_d2
            + q * S * df_q * N_d1
        )
    else:
        price = K * df_r * norm_cdf(-d2) - S * df_q * norm_cdf(-d1)
        delta = df_q * (N_d1 - 1.0)
        rho = -K * T * df_r * norm_cdf(-d2)
        theta = (
            - (S * df_q * n_d1 * sigma) / (2.0 * math.sqrt(T))
            + r * K * df_r * norm_cdf(-d2)
            - q * S * df_q * norm_cdf(-d1)
        )
        
    gamma = (df_q * n_d1) / (S * sigma * math.sqrt(T))
    vega = S * df_q * math.sqrt(T) * n_d1
    
    return {
        'price': price,
        'delta': delta,
        'gamma': gamma,
        'vega': vega,
        'theta': theta,
        'rho': rho
    }

def run_attribution():
    conn = get_db_conn()
    
    print("=" * 105)
    print("                             OPTION PNL ATTRIBUTION / DECOMPOSITION")
    print("=" * 105)
    
    spx_path = "cache/tickers/SPX Index.parquet"
    sofr2_path = "cache/tickers/USOSFR2 Curncy.parquet"
    
    # Load SPX spot and sofr2 rates
    query = f"""
        SELECT 
            spx.datetime, 
            spx."SPX Index" as spot,
            s2."USOSFR2 Curncy" as rf
        FROM '{spx_path}' spx
        LEFT JOIN '{sofr2_path}' s2 ON CAST(spx.datetime AS DATE) = CAST(s2.datetime AS DATE)
        WHERE CAST(spx.datetime AS DATE) >= '2026-05-22' 
          AND CAST(spx.datetime AS DATE) <= '2026-07-08'
          AND spx."SPX Index" IS NOT NULL
        ORDER BY spx.datetime
    """
    data = conn.execute(query).fetchall()
    
    # Option specifications: SPX Call Option
    K = 7400.0
    expiry_date = dt.date(2026, 8, 21)  # August 21, 2026 (expiry)
    entry_date = dt.date(2026, 5, 22)
    q = 0.015  # Dividend yield 1.5%
    multiplier = 100.0  # Option contract size multiplier
    
    # Implied Volatility series (deterministic random walk)
    # Starts at 15% on entry, changes daily
    vols = {}
    current_vol = 0.15
    import random
    random.seed(42)  # Seed for consistency
    for i, row in enumerate(data):
        d = row[0].date() if isinstance(row[0], dt.datetime) else row[0]
        if d == entry_date:
            vols[d] = 0.15
        else:
            current_vol += random.normalvariate(0.0, 0.003)
            current_vol = max(0.05, min(0.50, current_vol))  # bound between 5% and 50%
            vols[d] = current_vol

    attribution_results = []
    
    print(f"Option: SPX Call strike={K:.0f}, Expiry={expiry_date.strftime('%Y-%m-%d')}, Multiplier={multiplier:.0f}")
    print(f"{'Date':<12} | {'Spot':<8} | {'ImplVol':<7} | {'Price':<7} | {'Act PnL':<8} | {'Delta PnL':<9} | {'Gamma PnL':<9} | {'Vega PnL':<9} | {'Theta PnL':<9} | {'Rho PnL':<8} | {'Residual':<8}")
    print("-" * 115)
    
    prev_d = None
    prev_spot = None
    prev_vol = None
    prev_rf = None
    prev_price = None
    prev_greeks = None
    
    last_rf_rate = 0.0398
    
    for row in data:
        dt_val = row[0]
        d = dt_val.date() if isinstance(dt_val, dt.datetime) else dt_val
        spot = row[1]
        rf_val = row[2]
        
        if rf_val is not None:
            rf_rate = rf_val / 100.0
            last_rf_rate = rf_rate
        else:
            rf_rate = last_rf_rate
            
        vol = vols[d]
        days_to_expiry = (expiry_date - d).days
        T = days_to_expiry / 365.25
        
        # Calculate Greeks
        greeks = calculate_greeks(spot, K, T, rf_rate, vol, q, 'call')
        price = greeks['price']
        
        if prev_d is not None:
            # Changes in underlyings
            dS = spot - prev_spot
            dVol = vol - prev_vol
            dr = rf_rate - prev_rf
            dt_elapsed = (d - prev_d).days / 365.25  # negative value representing time decay
            
            # PnL terms (per option contract)
            actual_pnl = (price - prev_price) * multiplier
            
            # Attributed terms using prev day greeks
            delta_pnl = prev_greeks['delta'] * dS * multiplier
            gamma_pnl = 0.5 * prev_greeks['gamma'] * (dS ** 2) * multiplier
            # vega is ∂V/∂σ. dVol is change in σ.
            vega_pnl = prev_greeks['vega'] * dVol * multiplier
            # theta is ∂V/∂t. dt_elapsed is change in time (e.g. -1 day/365.25).
            # Note: in standard conventions, theta is ∂V/∂t, so decay is negative.
            # Here, as t increases (closer to expiry), T decreases. 
            # T_t = T_t-1 - dt. So dT = -dt.
            # Option price change due to time: Theta * dT = Theta * (-dt) = -Theta * dt.
            # But the formula for theta is already negative (decay), and we multiply by positive dt elapsed:
            theta_pnl = prev_greeks['theta'] * (d - prev_d).days * multiplier / 365.25
            
            rho_pnl = prev_greeks['rho'] * dr * multiplier
            
            residual = actual_pnl - (delta_pnl + gamma_pnl + vega_pnl + theta_pnl + rho_pnl)
            
            attribution_results.append({
                'date': d,
                'spot': spot,
                'vol': vol,
                'price': price,
                'actual_pnl': actual_pnl,
                'delta_pnl': delta_pnl,
                'gamma_pnl': gamma_pnl,
                'vega_pnl': vega_pnl,
                'theta_pnl': theta_pnl,
                'rho_pnl': rho_pnl,
                'residual': residual
            })
            
            print(f"{d.strftime('%Y-%m-%d'):<12} | {spot:<8.2f} | {vol:<7.2%} | {price:<7.2f} | {actual_pnl:+<8.0f} | {delta_pnl:+<9.0f} | {gamma_pnl:+<9.0f} | {vega_pnl:+<9.0f} | {theta_pnl:+<9.0f} | {rho_pnl:+<8.0f} | {residual:+<8.0f}")
            
        else:
            # Entry row
            attribution_results.append({
                'date': d,
                'spot': spot,
                'vol': vol,
                'price': price,
                'actual_pnl': 0.0,
                'delta_pnl': 0.0,
                'gamma_pnl': 0.0,
                'vega_pnl': 0.0,
                'theta_pnl': 0.0,
                'rho_pnl': 0.0,
                'residual': 0.0
            })
            print(f"{d.strftime('%Y-%m-%d'):<12} | {spot:<8.2f} | {vol:<7.2%} | {price:<7.2f} | {'Entry':<8} | {'-':<9} | {'-':<9} | {'-':<9} | {'-':<9} | {'-':<8} | {'-':<8}")
            
        prev_d = d
        prev_spot = spot
        prev_vol = vol
        prev_rf = rf_rate
        prev_price = price
        prev_greeks = greeks
        
    # Write attribution results to output CSV
    os.makedirs("outputs", exist_ok=True)
    csv_file = "outputs/option_pnl_attribution.csv"
    with open(csv_file, mode='w', newline='') as f:
        writer = csv.writer(f)
        writer.writerow([
            'date', 'spot', 'impl_vol', 'price',
            'actual_pnl', 'delta_pnl', 'gamma_pnl', 'vega_pnl', 'theta_pnl', 'rho_pnl', 'residual'
        ])
        for r in attribution_results:
            writer.writerow([
                r['date'].strftime('%Y-%m-%d'),
                f"{r['spot']:.2f}",
                f"{r['vol']:.4f}",
                f"{r['price']:.4f}",
                f"{r['actual_pnl']:.2f}",
                f"{r['delta_pnl']:.2f}",
                f"{r['gamma_pnl']:.2f}",
                f"{r['vega_pnl']:.2f}",
                f"{r['theta_pnl']:.2f}",
                f"{r['rho_pnl']:.2f}",
                f"{r['residual']:.2f}"
            ])
            
    print(f"\nSuccessfully saved Option PnL Attribution to `{csv_file}`!")
    conn.close()

if __name__ == "__main__":
    run_attribution()
