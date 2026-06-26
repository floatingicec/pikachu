"""
Extract curve registry from Pricer V5.xlsm + asia_curves.json.

Produces config/curve_registry.json — the canonical mapping of internal curve IDs
to Bloomberg YCSW tickers for the DATA HUB curve object system.
"""
import json
import os
import sys
import warnings
from pathlib import Path

warnings.filterwarnings('ignore')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import openpyxl

EXCEL_PATH = r'V:\Core worksheet\Pricer V5.xlsm'
OUTPUT_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           'config', 'curve_registry.json')
ASIA_CURVES_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                'config', 'data', 'asia_curves.json')

# G10 curves known from src/pricing/ql_rates.py + standard Bloomberg YCSW tickers
G10_CURVES = [
    {"key": "USD-IRS",    "ccy": "USD", "type": "IRS", "name": "US Dollar IRS Swap Curve",            "ticker": "YCSW0490 Index", "id": 490},
    {"key": "EUR-IRS",    "ccy": "EUR", "type": "IRS", "name": "Euro IRS Swap Curve",                "ticker": "YCSW0045 Index", "id": 45},
    {"key": "GBP-IRS",    "ccy": "GBP", "type": "IRS", "name": "British Pound IRS Swap Curve",        "ticker": "YCSW0141 Index", "id": 141},
    {"key": "JPY-IRS",    "ccy": "JPY", "type": "IRS", "name": "Japanese Yen IRS Swap Curve",         "ticker": "YCSW0195 Index", "id": 195},
    {"key": "USD-OIS",    "ccy": "USD", "type": "OIS", "name": "USD SOFR OIS Curve",                 "ticker": "YCSW0490 Index", "id": 490},
    {"key": "EUR-OIS",    "ccy": "EUR", "type": "OIS", "name": "Euro OIS Curve (ESTR)",              "ticker": "YCSW0514 Index", "id": 514},
    {"key": "GBP-OIS",    "ccy": "GBP", "type": "OIS", "name": "GBP SONIA OIS Curve",                "ticker": "YCSW0141 Index", "id": 1141},
    {"key": "JPY-OIS",    "ccy": "JPY", "type": "OIS", "name": "JPY TONA OIS Curve",                 "ticker": "YCSW0195 Index", "id": 1195},
    {"key": "CHF-IRS",    "ccy": "CHF", "type": "IRS", "name": "Swiss Franc IRS Swap Curve",          "ticker": "YCSW0234 Index", "id": 234},
    {"key": "AUD-IRS",    "ccy": "AUD", "type": "IRS", "name": "Australian Dollar IRS Swap Curve",    "ticker": "YCSW0001 Index", "id": 1},
    {"key": "NZD-IRS",    "ccy": "NZD", "type": "IRS", "name": "New Zealand Dollar IRS Swap Curve",   "ticker": "YCSW0015 Index", "id": 15},
    {"key": "CAD-IRS",    "ccy": "CAD", "type": "IRS", "name": "Canadian Dollar IRS Swap Curve",      "ticker": "YCSW0004 Index", "id": 4},
    {"key": "SEK-IRS",    "ccy": "SEK", "type": "IRS", "name": "Swedish Krona IRS Swap Curve",        "ticker": "YCSW0020 Index", "id": 20},
    {"key": "NOK-IRS",    "ccy": "NOK", "type": "IRS", "name": "Norwegian Krone IRS Swap Curve",      "ticker": "YCSW0016 Index", "id": 16},
    {"key": "HKD-OIS",    "ccy": "HKD", "type": "OIS", "name": "Hong Kong Dollar Overnight Swap (OIS)", "ticker": "YCSW0145 Index", "id": 145},
    {"key": "AUD-3m",     "ccy": "AUD", "type": "3m",  "name": "Australia Dollar Swap vs 3m",         "ticker": "YCSW0303 Index", "id": 303},
    {"key": "NZD-3m",     "ccy": "NZD", "type": "3m",  "name": "New Zealand Dollar Swap vs 3m",       "ticker": "YCSW0015 Index", "id": 1015},
    {"key": "THB-OIS",    "ccy": "THB", "type": "OIS", "name": "Thailand Baht Offshore THOR Swap Curve", "ticker": "YCSW0552 Index", "id": 552},
    {"key": "CNY-3m-Offsh", "ccy": "CNH", "type": "3m", "name": "Offshore CNY NDIRS Swap Curve (CNH)", "ticker": "YCSW0204 Index", "id": 204},
    {"key": "KRW-3m-Offsh", "ccy": "KRW", "type": "3m-Offsh", "name": "South Korean Won Offshore Swap vs 91D CD", "ticker": "YCSW0205 Index", "id": 205},
    {"key": "THB-OIS-Onsh", "ccy": "THB", "type": "OIS-Onsh", "name": "Thai Baht Onshore THOR Swap Curve", "ticker": "YCSW0146 Index", "id": 146},
]


def extract_from_excel() -> dict:
    """Read curve registry from all sheets in Pricer V5.xlsm."""
    wb = openpyxl.load_workbook(EXCEL_PATH, data_only=True)
    ws_static = wb['Statics']
    curves = {}
    bbg_from_id = {}  # curve_id_int -> YCSW ticker

    # =====================================================================
    # 1. Main sheet: YCSW ticker blocks (most reliable source)
    #    Each block: ID (Q), Ticker (Q+1), Type (Q+2), Currency (Q+3)
    # =====================================================================
    ws_main = wb['Main']
    rows = list(ws_main.iter_rows(min_row=1, max_row=ws_main.max_row,
                                   min_col=17, max_col=19, values_only=True))
    for i in range(len(rows)):
        q_val, r_val, s_val = rows[i]
        if q_val and str(q_val).strip() == 'Ticker':
            # Found a Ticker line; look up 3 rows for ID
            if i >= 3:
                id_q, id_r, id_s = rows[i - 3]
                if id_q and str(id_q).strip() == 'ID' and id_s:
                    curve_id_str = str(id_s).strip()  # e.g., "S527"
                    ticker = str(s_val).strip() if s_val else ''
                    # Look down for Currency
                    currency = ''
                    for j in range(i + 1, min(i + 5, len(rows))):
                        c_q, c_r, c_s = rows[j]
                        if c_q and str(c_q).strip() == 'Currency' and c_s:
                            currency = str(c_s).strip()
                            break
                    if curve_id_str.startswith('S'):
                        cid_num = int(curve_id_str[1:])
                        bbg_from_id[cid_num] = ticker
                        # Also store as a direct curve entry
                        ctype = 'IRS'
                        # Find Type
                        for j in range(i - 2, i + 3):
                            if 0 <= j < len(rows):
                                t_q, t_r, t_s = rows[j]
                                if t_q and str(t_q).strip() == 'Type' and t_s:
                                    ctype = str(t_s).strip()
                                    break
                        key = f'{currency}-{ctype}' if currency else f'ID{cid_num}'
                        curves[key] = {
                            "curve_id": cid_num,
                            "currency": currency,
                            "type": ctype,
                            "name": f'{currency} {ctype} Curve',
                            "num_swap_points": None,
                            "profile": "",
                            "bbg_ticker": ticker,
                        }

    # =====================================================================
    # 2. Statics sheet: master curve list (columns B-J)
    # =====================================================================
    for row in ws_static.iter_rows(min_row=3, max_row=ws_static.max_row,
                                     min_col=2, max_col=7, values_only=True):
        profile, ccy, stype, cid, desc, np = row
        if ccy is None or cid is None:
            continue

        ccy = str(ccy).strip()
        stype = str(stype or '').strip()
        if not stype:
            continue

        desc = str(desc or '').strip() or f'{ccy} {stype} curve'
        cid = int(cid) if isinstance(cid, (int, float)) else None
        if cid is None:
            continue

        key = f'{ccy}-{stype}'
        record = {
            "curve_id": cid,
            "currency": ccy,
            "type": stype,
            "name": desc,
            "num_swap_points": int(np) if np else None,
            "profile": str(profile or '').strip(),
        }

        # Apply Bloomberg ticker from ID mapping (if this curve_id is mapped)
        if cid in bbg_from_id:
            record['bbg_ticker'] = bbg_from_id[cid]

        # Don't overwrite Main sheet entries (they have more info)
        if key not in curves:
            curves[key] = record

    # =====================================================================
    # 3. Statics sheet: columns X-Y (futures strip config -> YCSW mapping)
    #    This section maps curve_id sXXX to YCSW0XXX Index.
    # =====================================================================
    for row in ws_static.iter_rows(min_row=3, max_row=ws_static.max_row,
                                     min_col=24, max_col=25, values_only=True):
        col_x, col_y = row
        if col_x and str(col_x).startswith('s') and col_y:
            try:
                cid = int(str(col_x)[1:])
                ccy = str(col_y).strip()
                ticker = f'YCSW{cid:04d} Index'
                # Apply to any curve with this ID that lacks a ticker
                for rec in curves.values():
                    if rec.get('curve_id') == cid and rec.get('currency') == ccy:
                        if not rec.get('bbg_ticker'):
                            rec['bbg_ticker'] = ticker
                # Store as fallback map
                if cid not in bbg_from_id:
                    bbg_from_id[cid] = ticker
            except ValueError:
                pass

    wb.close()
    return curves


def _curve_id_from_ycsw(ticker: str) -> int | None:
    """Extract the numeric curve ID from a YCSW ticker like 'YCSW0387 Index'."""
    if not ticker or not ticker.startswith('YCSW'):
        return None
    try:
        return int(ticker[4:8])
    except ValueError:
        return None


def _merge_macro_config(curves: dict, config_path: str | Path, group_key: str) -> dict:
    """Merge a macro curve research file (LATAM/CEEMEA/asia) into the registry."""
    config_path = Path(config_path)
    if not config_path.exists():
        return curves

    with open(config_path) as f:
        payload = json.load(f)

    for label, info in payload.get(group_key, {}).items():
        bbg = info.get('IRS_Curve')
        if not bbg:
            continue
        ccy_code = label.split(' ')[0]
        ctype = info.get('Market', 'OFFSHORE')
        curve_id = _curve_id_from_ycsw(bbg)
        key = f'{ccy_code}-{ctype}'
        curves[key] = {
            "curve_id": curve_id,
            "currency": ccy_code,
            "type": ctype,
            "name": label,
            "num_swap_points": None,
            "profile": "",
            "bbg_ticker": bbg,
        }
    return curves


def merge_asia_config(curves: dict) -> dict:
    """Merge asia_curves.json YCSW mappings."""
    return _merge_macro_config(curves, ASIA_CURVES_PATH, 'ASIA_MACRO_CURVES')


def merge_latam_config(curves: dict) -> dict:
    """Merge latam_curves.json YCSW mappings."""
    latam_path = Path(ASIA_CURVES_PATH).parent / 'latam_curves.json'
    return _merge_macro_config(curves, latam_path, 'LATAM_MACRO_CURVES')


def merge_ceemea_config(curves: dict) -> dict:
    """Merge ceemea_curves.json YCSW mappings."""
    ceemea_path = Path(ASIA_CURVES_PATH).parent / 'ceemea_curves.json'
    return _merge_macro_config(curves, ceemea_path, 'CEEMEA_MACRO_CURVES')


def merge_g10(curves: dict) -> dict:
    """Merge known G10 YCSW tickers."""
    for entry in G10_CURVES:
        found = False
        for rec in curves.values():
            if rec['currency'] == entry['ccy'] and rec['type'] == entry['type']:
                if not rec.get('bbg_ticker'):
                    rec['bbg_ticker'] = entry['ticker']
                if entry.get('id') is not None:
                    rec['curve_id'] = entry['id']
                found = True
                break
        if not found:
            curves[entry['key']] = {
                "curve_id": entry.get("id"), "currency": entry['ccy'], "type": entry['type'],
                "name": entry['name'], "num_swap_points": None, "profile": "",
                "bbg_ticker": entry['ticker'],
            }
    return curves


def main():
    print(f'Reading Excel: {EXCEL_PATH}')
    curves = extract_from_excel()
    print(f'  Extracted {len(curves)} curves from Excel')

    curves = merge_asia_config(curves)
    print(f'  After asia_curves.json: {len(curves)} curves')

    curves = merge_latam_config(curves)
    print(f'  After latam_curves.json: {len(curves)} curves')

    curves = merge_ceemea_config(curves)
    print(f'  After ceemea_curves.json: {len(curves)} curves')

    curves = merge_g10(curves)
    print(f'  After G10: {len(curves)} curves')

    # Load existing registry to preserve configuration
    old_registry = {}
    if os.path.exists(OUTPUT_PATH):
        try:
            with open(OUTPUT_PATH, encoding='utf-8') as f:
                old_registry = json.load(f).get('curves', {})
        except Exception as e:
            print(f'  Failed to load existing registry: {e}')

    # Default preloads/priorities in case they were lost
    default_preloads = {
        'USD-IRS': {'preload': True, 'refresh_priority': 1},
        'CNY-3m':  {'preload': True, 'refresh_priority': 2},
        'HKD-3m':  {'preload': True, 'refresh_priority': 3},
        'KRW-3m':  {'preload': True, 'refresh_priority': 5},
        'SGD-OIS': {'preload': True, 'refresh_priority': 6},
        'USD-OIS': {'preload': True, 'refresh_priority': 1},
        'HKD-OIS': {'preload': True, 'refresh_priority': 4},
        'AUD-OIS': {'preload': True, 'refresh_priority': 7},
        'AUD-3m':  {'preload': True, 'refresh_priority': 8},
        'NZD-3m':  {'preload': True, 'refresh_priority': 9},
        'THB-OIS': {'preload': True, 'refresh_priority': 10},
        'CNY-3m-Offsh': {'preload': True, 'refresh_priority': 11},
        'KRW-3m-Offsh': {'preload': True, 'refresh_priority': 12},
        'THB-OIS-Onsh': {'preload': True, 'refresh_priority': 13},
    }

    for key, rec in curves.items():
        # Restore from old registry if present
        if key in old_registry:
            old_rec = old_registry[key]
            rec['preload'] = old_rec.get('preload', False)
            rec['refresh_priority'] = old_rec.get('refresh_priority', 999)
            if 'tenor_ticker_fallback' in old_rec:
                rec['tenor_ticker_fallback'] = old_rec['tenor_ticker_fallback']
        else:
            rec['preload'] = False
            rec['refresh_priority'] = 999

        # Apply fallback defaults for our 7 preloaded curves if not set
        if key in default_preloads:
            if not rec.get('preload'):
                rec['preload'] = default_preloads[key]['preload']
            if rec.get('refresh_priority', 999) == 999:
                rec['refresh_priority'] = default_preloads[key]['refresh_priority']

    # Add metadata
    output = {
        "_meta": {
            "source": EXCEL_PATH,
            "description": "Curve registry: internal curve IDs mapped to Bloomberg YCSW tickers",
            "generated_by": "extract_curve_registry.py",
        },
        "curves": dict(sorted(curves.items())),
    }

    os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
    with open(OUTPUT_PATH, 'w') as f:
        json.dump(output, f, indent=2, ensure_ascii=False)
    print(f'\nWritten to: {OUTPUT_PATH}')

    with_bbg = [k for k, v in curves.items() if v.get('bbg_ticker')]
    print(f'\n  {len(with_bbg)}/{len(curves)} curves have Bloomberg YCSW tickers')

    # Print the ones with tickers, for verification
    print('\n=== Curves with Bloomberg tickers ===')
    for key in sorted(curves.keys()):
        rec = curves[key]
        if rec.get('bbg_ticker'):
            print(f'  {key:25s} {rec["currency"]:5s} {rec["type"]:8s} -> {rec["bbg_ticker"]}')


if __name__ == '__main__':
    main()
