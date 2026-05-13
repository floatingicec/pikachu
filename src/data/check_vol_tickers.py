
import src.core.api_bloomberg as bw
import pandas as pd

def check_tickers():
    pair = "USDJPY"
    tenor = "3M"
    
    test_tickers = [
        f"{pair}V{tenor} Curncy",      # ATM
        f"{pair}25R{tenor} Curncy",    # 25RR
        f"{pair}25B{tenor} Curncy",    # 25BF
        f"{pair}10R{tenor} Curncy",    # 10RR
        f"{pair}10B{tenor} Curncy",    # 10BF
        f"{pair} 3M ATM VOL BVOL Curncy", # User's string again just in case
    ]
    
    print(f"Testing standard tickers for {pair} {tenor}...")
    for t in test_tickers:
        try:
            df = bw.bdp(t, "px_last")
            if df is not None and not df.empty and not pd.isna(df.iloc[0,0]):
                print(f"[OK] {t}: {df.iloc[0,0]}")
            else:
                print(f"[FAIL] {t}: No data / NaN")
        except Exception as e:
            print(f"[ERROR] {t}: {e}")

if __name__ == "__main__":
    check_tickers()
