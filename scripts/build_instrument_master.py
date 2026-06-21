import sys
import json
import os
import re

UNIVERSES_FILE = r'U:\PythonN\json\universes.json'
WIND_ROUTE_FILE = r'U:\PythonN\json\wind_route_map.json'
INSTRUMENT_MASTER_FILE = r'U:\PythonN\json\instrument_master.json'

# Hardcoded known Wind overrides for major assets where the auto-mapper might have missed
KNOWN_WIND_OVERRIDES = {
    "HG1 Comdty": "HG.CMX",
    "LMAHDS03 Comdty": "CU.LME",
    "GC1 Comdty": "GC.CMX",
    "CL1 Comdty": "CL.NYM",
    "SPX Index": "SPX.GI",
    "NDX Index": "NDX.GI",
    "VIX Index": "VIX.GI",
    "HSI Index": "HSI.HI",
    "SHCOMP Index": "000001.SH",
    "USDCNH Curncy": "USDCNH.EX",  # Note: Wind FX may require premium feed
    "EURUSD Curncy": "EURUSD.EX",
}

def clean_name(ticker):
    """Generate a clean, human-readable name from a Bloomberg ticker."""
    name = ticker.replace(" Curncy", "").replace(" Index", "").replace(" Comdty", "").replace(" Equity", "").replace(" US", "")
    
    # Custom beautification rules
    if name.startswith("USGG") and name.endswith("YR"):
        name = "US " + name[4:-2] + "Y Govt"
    elif name.startswith("USGGBE"):
        name = "US " + name[6:] + "Y Breakeven"
    elif name.startswith("USSW"):
        name = "US " + name[4:] + "Y Swap"
    elif name.startswith("USOSFR"):
        name = "US " + name[6:] + "Y SOFR"
    elif name.startswith("GDBR"):
        name = "GER " + name[4:]
    elif name.startswith("GUKG"):
        name = "UK " + name[4:]
    elif name.startswith("GJGB"):
        name = "JPN " + name[4:]
    elif len(name) == 6 and name.isupper():
        # Likely an FX pair like EURUSD
        name = name[:3] + "/" + name[3:]
    
    return name

def main():
    if not os.path.exists(UNIVERSES_FILE):
        print(f"Missing {UNIVERSES_FILE}")
        return

    with open(UNIVERSES_FILE, 'r') as f:
        universes = json.load(f)

    wind_route_map = {}
    if os.path.exists(WIND_ROUTE_FILE):
        with open(WIND_ROUTE_FILE, 'r') as f:
            wind_data = json.load(f)
            for k, v in wind_data.items():
                if v.get('wind_ticker') and v.get('result') == 'OK':
                    wind_route_map[k] = v['wind_ticker']

    instrument_master = {}

    for u_name, tickers in universes.items():
        for t in tickers:
            common_name = clean_name(t)
            
            # Prevent duplicate names by appending a suffix if needed
            original_name = common_name
            counter = 2
            while common_name in instrument_master and instrument_master[common_name]["bloomberg"] != t:
                common_name = f"{original_name} ({counter})"
                counter += 1

            # Determine Wind equivalent
            wind_ticker = None
            if t in KNOWN_WIND_OVERRIDES:
                wind_ticker = KNOWN_WIND_OVERRIDES[t]
            elif t in wind_route_map:
                wind_ticker = wind_route_map[t]
            # Native Wind tickers (e.g. .WI, .SH, .SZ)
            elif t.endswith((".WI", ".SH", ".SZ", ".HK", ".CFE", ".CZC", ".SHF", ".DCE", ".INE")):
                wind_ticker = t
            
            # For native Wind tickers, if BBG is identical, we keep BBG. Otherwise BBG might be none for pure-Wind.
            bbg_ticker = t

            instrument_master[common_name] = {
                "name": common_name,
                "asset_class": u_name,
                "bloomberg": bbg_ticker,
                "wind": wind_ticker
            }

    with open(INSTRUMENT_MASTER_FILE, 'w') as f:
        json.dump(instrument_master, f, indent=4)
    
    print(f"Created Instrument Master with {len(instrument_master)} instruments at {INSTRUMENT_MASTER_FILE}")
    
    # Print a quick sample
    print("\nSample Mappings:")
    sample_keys = list(instrument_master.keys())[:10] + ["HG1", "SPX"] if "HG1" in instrument_master else list(instrument_master.keys())[:12]
    
    for k in sample_keys:
        if k in instrument_master:
            i = instrument_master[k]
            print(f"{i['name']:<25} | BBG: {i['bloomberg']:<20} | WIND: {str(i['wind']):<15}")

if __name__ == '__main__':
    main()
