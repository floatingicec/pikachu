import json
import os

def append_citi_signals_to_config():
    # Absolute path as requested
    config_path = r"\\192.168.8.113\Prive\PythonN\json\signals_config.json"
    
    # Ensure directory exists
    os.makedirs(os.path.dirname(config_path), exist_ok=True)
    
    # The 3 new signals derived from "Trading Fixed Income and FX in Emerging Markets"
    new_signals = {
        "EM_FX_Carry_to_Vol": {
            "strategy_type": "cross_sectional_carry",
            "target_ticker": "EM_FX_BASKET",
            "params": {
                "yield_tenor": "3M",
                "vol_type": "implied_ATM",
                "vol_lookback_days": 90,
                "top_n": 3,
                "bottom_n": 3,
                "weighting_scheme": "inverse_volatility"
            },
            "description": "Citi EM FX Sharpe Carry: Long top 3 and short bottom 3 EM currencies ranked by 3M yield divided by 3M ATM implied volatility."
        },
        "EM_Rates_US_Beta_Hedge": {
            "strategy_type": "macro_beta_overlay",
            "target_ticker": "EM_LOCAL_BOND_BASKET",
            "params": {
                "beta_benchmark": "US10Y",
                "beta_lookback_days": 120,
                "us_rates_trend_fast_sma": 21,
                "us_rates_trend_slow_sma": 63,
                "vulnerability_threshold": 0.6
            },
            "description": "Adjusts EM local duration exposure based on historical beta to US 10Y Treasury yields. Shorts high-beta EM curves when US rates are trending higher."
        },
        "EM_FX_Terms_Of_Trade_Mom": {
            "strategy_type": "fundamental_momentum",
            "target_ticker": "EM_FX_BASKET",
            "params": {
                "tot_proxy": "commodity_export_import_ratio",
                "z_score_lookback_months": 36,
                "entry_z_score": 1.5,
                "exit_z_score": 0.5
            },
            "description": "Terms of Trade fundamental signal. Goes long EM currencies experiencing positive ToT shocks (Z-score > 1.5) and closes on mean reversion."
        }
    }
    
    config_data = {}
    
    # Read existing config safely
    if os.path.exists(config_path):
        try:
            with open(config_path, 'r', encoding='utf-8') as f:
                content = f.read().strip()
                if content:
                    config_data = json.loads(content)
        except json.JSONDecodeError as e:
            print(f"Warning: File exists but is not valid JSON. Error: {e}")
            print("Backing up corrupted file and starting fresh...")
            os.rename(config_path, config_path + ".bak")
            
    # Update config with new signals
    config_data.update(new_signals)
    
    # Write merged config back out
    with open(config_path, 'w', encoding='utf-8') as f:
        json.dump(config_data, f, indent=4)
        
    print(f"Successfully appended {len(new_signals)} Citi EM signals to {config_path}")

if __name__ == "__main__":
    append_citi_signals_to_config()