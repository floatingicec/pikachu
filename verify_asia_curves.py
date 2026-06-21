import sys
import json
import logging
import pandas as pd

sys.path.insert(0, 'U:/PythonN')
from src.core.api_bloomberg import bql

logging.basicConfig(level=logging.INFO, format='%(message)s')

def verify_asian_curves():
    config_path = r"U:\PythonN\config\data\asia_curves.json"
    with open(config_path, "r") as f:
        config = json.load(f)
        
    asian_curves = config.get("ASIA_MACRO_CURVES", {})
    
    results = []
    
    print("=" * 80)
    print("Verifying Bloomberg Curve Members for Asian Macro Curves")
    print("=" * 80)
    
    for country, details in asian_curves.items():
        print(f"\n--- {country} ---")
        
        # 1. Test IRS Curve
        irs_curve = details.get("IRS_Curve")
        irs_status = "FAILED"
        irs_members = 0
        if irs_curve:
            try:
                # Using BQL to fetch just the latest value for the curve members
                query = f"get(PX_LAST) for(curveMembers('{irs_curve}'))"
                df = bql(query, timeout=30000)
                if df is not None and not df.empty:
                    irs_status = "SUCCESS"
                    irs_members = len(df)
                    print(f"  [+] IRS ({irs_curve}): {irs_status} - Found {irs_members} underlying tenors.")
                    # Print first 3 and last 3 to show the structure
                    if len(df) > 5:
                        subset = pd.concat([df.head(2), df.tail(2)])
                        for _, row in subset.iterrows():
                            print(f"      - {row['ID']}: {row.get('PX_LAST', 'N/A')}")
                else:
                    print(f"  [-] IRS ({irs_curve}): RETURNED EMPTY")
            except Exception as e:
                print(f"  [x] IRS ({irs_curve}): ERROR - {e}")
                
        # 2. Test FX/NDF Curve
        fx_curve = details.get("FX_Curve")
        fx_status = "FAILED"
        fx_members = 0
        if fx_curve:
            try:
                query = f"get(PX_LAST) for(curveMembers('{fx_curve}'))"
                df = bql(query, timeout=30000)
                if df is not None and not df.empty:
                    fx_status = "SUCCESS"
                    fx_members = len(df)
                    print(f"  [+] FX  ({fx_curve}): {fx_status} - Found {fx_members} underlying tenors.")
                    if len(df) > 5:
                        subset = pd.concat([df.head(2), df.tail(2)])
                        for _, row in subset.iterrows():
                            print(f"      - {row['ID']}: {row.get('PX_LAST', 'N/A')}")
                else:
                    print(f"  [-] FX  ({fx_curve}): RETURNED EMPTY")
            except Exception as e:
                print(f"  [x] FX  ({fx_curve}): ERROR - {e}")
                
        results.append({
            "Country": country,
            "IRS_Curve": irs_curve,
            "IRS_Status": irs_status,
            "IRS_Tenors": irs_members,
            "FX_Curve": fx_curve,
            "FX_Status": fx_status,
            "FX_Tenors": fx_members
        })
        
    print("\n" + "=" * 80)
    print("Summary Report")
    print("=" * 80)
    summary_df = pd.DataFrame(results)
    print(summary_df.to_string(index=False))

if __name__ == "__main__":
    verify_asian_curves()
