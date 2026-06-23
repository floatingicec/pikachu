import os
import sys
import json
import re
from pathlib import Path
from typing import Any, Dict
import pandas as pd
from sqlalchemy import create_engine, text

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(PROJECT_ROOT))

from src.core.cfg_base import sql_string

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

OLD_MAPPINGS = {
    "JPY-OIS": {"2Y": "JYYS2 Curncy", "5Y": "JYYS5 Curncy", "10Y": "JYYS10 Curncy"},
    "CNY-3m": {"2Y": "CCNYS2 Curncy", "5Y": "CCNYS5 Curncy", "10Y": "CCNYS10 Curncy"},
    "KRW-3m": {"2Y": "KWSYS2 Curncy", "5Y": "KWSYS5 Curncy", "10Y": "KWSYS10 Curncy"},
    "SGD-OIS": {"2Y": "SDYS2 Curncy", "5Y": "SDYS5 Curncy", "10Y": "SDYS10 Curncy"},
    "HKD-3m": {"2Y": "HDYS2 Curncy", "5Y": "HDYS5 Curncy", "10Y": "HDYS10 Curncy"},
    "THB-OIS-Onsh": {"2Y": "THBYS2 Curncy", "5Y": "THBYS5 Curncy", "10Y": "THBYS10 Curncy"}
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
                pattern = rf"([A-Z]+){num_val}\s+Curncy"
                match_ticker = None
                for t in tickers:
                    if re.match(pattern, t, re.IGNORECASE):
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
