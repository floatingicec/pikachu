import sys
import re
import json
from pathlib import Path
from typing import Any, Dict, Optional
from sqlalchemy import text

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(PROJECT_ROOT))

CURVES_TO_SYNC = {
    "JPY-OIS": "YCSW0195 Index",
    "CNY-3m": "YCSW0181 Index",
    "KRW-3m": "YCSW0057 Index",
    "SGD-OIS": "YCSW0527 Index",
    "HKD-3m": "YCSW0010 Index",
    "THB-OIS-Onsh": "YCSW0146 Index"
}

FALLBACK_MAPPINGS = {
    "JPY-OIS": {"2Y": "JYSOA2 Curncy", "5Y": "JYSOA5 Curncy", "10Y": "JYSOA10 Curncy"},
    "CNY-3m": {"2Y": "CCSWNI2 Curncy", "5Y": "CCSWNI5 Curncy", "10Y": "CCSWNI10 Curncy"},
    "KRW-3m": {"2Y": "KWSW2 Curncy", "5Y": "KWSW5 Curncy", "10Y": "KWSW10 Curncy"},
    "SGD-OIS": {"2Y": "SDSOA2 Curncy", "5Y": "SDSOA5 Curncy", "10Y": "SDSOA10 Curncy"},
    "HKD-3m": {"2Y": "HDSW2 Curncy", "5Y": "HDSW5 Curncy", "10Y": "HDSW10 Curncy"},
    "THB-OIS-Onsh": {"2Y": "THBOS2 Curncy", "5Y": "THBOS5 Curncy", "10Y": "THBOS10 Curncy"}
}

def resolve_tickers(use_live: bool = False, con: Any = None) -> Dict[str, Dict[str, str]]:
    """Resolve Bloomberg tickers for each swap curve, using live bulkref or fallback mapping."""
    if not use_live:
        return FALLBACK_MAPPINGS
    
    resolved = {}
    for curve_key, bbg_curve in CURVES_TO_SYNC.items():
        try:
            df = con.bulkref(bbg_curve, "CURVE_INSTRUMENT_TICKERS")
            if df is None or df.empty or "value" not in df.columns:
                resolved[curve_key] = FALLBACK_MAPPINGS[curve_key]
                continue
            
            tickers = df["value"].tolist()
            curve_res = {}
            for tenor in ["2Y", "5Y", "10Y"]:
                num_val = tenor[:-1]
                pattern = rf"^([A-Z]+){num_val}\s+Curncy$"
                match_ticker = None
                for t in tickers:
                    if isinstance(t, str) and re.match(pattern, t, re.IGNORECASE):
                        match_ticker = t
                        break
                if match_ticker:
                    curve_res[tenor] = match_ticker
                else:
                    curve_res[tenor] = FALLBACK_MAPPINGS[curve_key][tenor]
            resolved[curve_key] = curve_res
        except Exception:
            resolved[curve_key] = FALLBACK_MAPPINGS[curve_key]
    return resolved

OLD_MAPPINGS = {
    "JPY-OIS": {"2Y": "JYYS2 Curncy", "5Y": "JYYS5 Curncy", "10Y": "JYYS10 Curncy"},
    "CNY-3m": {"2Y": "CCNYS2 Curncy", "5Y": "CCNYS5 Curncy", "10Y": "CCNYS10 Curncy"},
    "KRW-3m": {"2Y": "KWSYS2 Curncy", "5Y": "KWSYS5 Curncy", "10Y": "KWSYS10 Curncy"},
    "SGD-OIS": {"2Y": "SDYS2 Curncy", "5Y": "SDYS5 Curncy", "10Y": "SDYS10 Curncy"},
    "HKD-3m": {"2Y": "HDYS2 Curncy", "5Y": "HDYS5 Curncy", "10Y": "HDYS10 Curncy"},
    "THB-OIS-Onsh": {"2Y": "THBYS2 Curncy", "5Y": "THBYS5 Curncy", "10Y": "THBYS10 Curncy"}
}

def _update_universes(mappings: Dict[str, Dict[str, str]], universes_path: Path) -> None:
    """Update tickers in universes.json file."""
    if not universes_path.exists():
        return
    with open(universes_path, "r") as f:
        univ = json.load(f)
    
    lookup_map = {}
    for curve_key, tenor_map in mappings.items():
        if curve_key in OLD_MAPPINGS:
            for tenor, canonical_ticker in tenor_map.items():
                if tenor in OLD_MAPPINGS[curve_key]:
                    old_ticker = OLD_MAPPINGS[curve_key][tenor]
                    lookup_map[old_ticker.upper()] = canonical_ticker
    
    for group_name in ["Asia 2 year rates", "Asia 5 year rates", "Asia 10 year rates", "Asia 5yr asset swaps"]:
        if group_name in univ:
            new_list = []
            for item in univ[group_name]:
                key = item.strip().upper()
                if key in lookup_map:
                    new_list.append(lookup_map[key])
                else:
                    new_list.append(item)
            univ[group_name] = new_list
    
    with open(universes_path, "w") as f:
        json.dump(univ, f, indent=2)

def _update_signal_base(mappings: Dict[str, Dict[str, str]], signal_base_path: Path) -> None:
    """Update tickers in signal_base.py file."""
    if not signal_base_path.exists():
        return
    sb_content = signal_base_path.read_text()
    for curve_key, tenor_map in mappings.items():
        for tenor, canonical_ticker in tenor_map.items():
            old_ticker = OLD_MAPPINGS[curve_key][tenor]
            old_short = old_ticker.split()[0]
            new_short = canonical_ticker.split()[0]
            sb_content = sb_content.replace(f'"{old_short}"', f'"{new_short}"')
            sb_content = sb_content.replace(f'"{old_ticker}"', f'"{canonical_ticker}"')
    signal_base_path.write_text(sb_content)

def _update_extract_rates(mappings: Dict[str, Dict[str, str]], extract_path: Path) -> None:
    """Update ticker prefixes in extract_swap_rates.py file."""
    if not extract_path.exists():
        return
    ex_content = extract_path.read_text()
    for curve_key, tenor_map in mappings.items():
        rep_2y = tenor_map["2Y"].split()[0]
        new_prefix = re.sub(r"\d+$", "", rep_2y)
        old_prefix = OLD_MAPPINGS[curve_key]["2Y"].split()[0]
        old_prefix = re.sub(r"\d+$", "", old_prefix)
        ex_content = ex_content.replace(f'"{curve_key}": "{old_prefix}"', f'"{curve_key}": "{new_prefix}"')
    extract_path.write_text(ex_content)

def update_config_files(
    mappings: Dict[str, Dict[str, str]],
    universes_path: Optional[Path] = None,
    signal_base_path: Optional[Path] = None,
    extract_path: Optional[Path] = None
) -> None:
    """Update config/source files with newly resolved swap curve mappings."""
    if universes_path is None:
        universes_path = Path(PROJECT_ROOT) / "json" / "universes.json"
    if signal_base_path is None:
        signal_base_path = Path(PROJECT_ROOT) / "src" / "strategies" / "signal_base.py"
    if extract_path is None:
        extract_path = Path(PROJECT_ROOT) / "scripts" / "extract_swap_rates.py"

    _update_universes(mappings, universes_path)
    _update_signal_base(mappings, signal_base_path)
    _update_extract_rates(mappings, extract_path)

def update_database_tables(mappings: Dict[str, Dict[str, str]], engine: Any) -> None:
    """Update historical and universe tickers in database tables to match canonical tickers."""
    with engine.begin() as conn:
        for curve_key, tenor_map in mappings.items():
            for tenor, canonical_ticker in tenor_map.items():
                old_ticker = OLD_MAPPINGS[curve_key][tenor]
                
                # 1. Update daily_prices table: rename symbol to preserve historical prices
                # We use IGNORE or insert-on-duplicate handling to avoid any constraint issues
                print(f"Renaming historical database entries in daily_prices: {old_ticker} -> {canonical_ticker}")
                conn.execute(text(
                    "UPDATE IGNORE daily_prices SET symbol = :new_ticker WHERE symbol = :old_ticker"
                ), {"new_ticker": canonical_ticker, "old_ticker": old_ticker})
                
                # 2. Update universe_tickers table: link new tickers to universes
                print(f"Updating universe_tickers mapping: {old_ticker} -> {canonical_ticker}")
                conn.execute(text(
                    "UPDATE IGNORE universe_tickers SET symbol = :new_ticker WHERE symbol = :old_ticker"
                ), {"new_ticker": canonical_ticker, "old_ticker": old_ticker})

def main() -> None:
    import argparse
    import subprocess
    from sqlalchemy import create_engine
    from src.core.cfg_base import sql_string
    
    parser = argparse.ArgumentParser(description="Synchronize legacy swap tickers to default curve benchmarks.")
    parser.add_argument("--force-live", action="store_true", help="Force querying Bloomberg API for live constituents.")
    args = parser.parse_args()
    
    engine = create_engine(f"{sql_string}pikachu_v2")
    
    use_live = False
    con = None
    if args.force_live:
        try:
            import src.core.api_bloomberg as bw
            con = bw.get_connection()
            use_live = True
            print("Successfully connected to Bloomberg API for live curve constituents query.")
        except Exception as e:
            print(f"Failed to connect to Bloomberg API: {e}. Falling back to pre-defined mapping.")
            use_live = False
            con = None
            
    print("Resolving tickers...")
    mappings = resolve_tickers(use_live=use_live, con=con)
    
    print("Updating config and strategy files...")
    update_config_files(mappings)
    
    print("Updating database tables...")
    update_database_tables(mappings, engine)
    
    print("Re-seeding universes table...")
    try:
        subprocess.run(
            [sys.executable, str(Path(PROJECT_ROOT) / "scripts" / "seed_new_universes.py")],
            check=True
        )
        print("Universe table successfully re-seeded.")
    except Exception as e:
        print(f"Error seeding new universes: {e}")
        
    print("Sync complete.")

if __name__ == "__main__":
    main()
