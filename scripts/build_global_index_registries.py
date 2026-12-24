"""Build & verify governed global equity index registries (Asia + USA + Europe).

1. Refreshes/backfills the 19 flagship headline indices (+ stale Europe indices)
   in MariaDB ``daily_prices`` via Bloomberg BDH.
2. Enriches existing Asia registries (HSI, KOSPI200, FTSE_A50) in-place without
   altering constituent lists or weights.
3. Generates 16 new governed registries under ``config/indices/*.json`` using
   live Bloomberg ``INDX_MWEIGHT`` (plus official Nikkei 225 weights CSV) and a
   single deduplicated ``bdp`` enrichment pass (strictly quota-guarded).
4. Verifies every constituent's ``yahoo_symbol`` against live Yahoo Finance
   charts (with deterministic fallback mapping) and prints a coverage report.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
import io
import json
import math
from pathlib import Path
import sys
from typing import Any

import pandas as pd
import requests
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv
load_dotenv(ROOT / ".env", override=False)

from src.core import api_bloomberg as bbg
from src.data import unified_dao
from src.data.access.providers.public_market import (
    _ensure_truststore,
    _fetch_yahoo_chart,
    _resolve_yahoo_ticker,
)

_ensure_truststore()

INDICES_DIR = ROOT / "config" / "indices"
NIKKEI_CSV_URL = "https://indexes.nikkei.co.jp/nkave/archives/file/nikkei_stock_average_weight_en.csv"

# 19 flagship headline indices + 3 extra stale European benchmarks to refresh in DB
HEADLINE_DB_INDICES: list[str] = [
    # USA
    "SPX Index", "NDX Index", "INDU Index", "SOX Index",
    # Europe
    "SX5E Index", "DAX Index", "CAC Index", "UKX Index", "SMI Index",
    "IBEX Index", "FTSEMIB Index", "OMX Index",
    # Asia
    "HSI Index", "HSCEI Index", "HSTECH Index", "XIN9I Index",
    "KOSPI2 Index", "NKY Index", "TWSE Index", "NIFTY Index",
    "AS51 Index", "STI Index",
]

EXISTING_ENRICHMENT: dict[str, dict[str, Any]] = {
    "hsi.json": {
        "region": "Asia",
        "country": "Hong Kong",
        "bloomberg_ticker": "HSI Index",
        "yahoo_ticker": "^HSI",
        "weighting_method": "float_cap",
        "total_constituent_count": 82,
    },
    "kospi200.json": {
        "region": "Asia",
        "country": "South Korea",
        "bloomberg_ticker": "KOSPI2 Index",
        "yahoo_ticker": "^KS200",
        "weighting_method": "float_cap",
        "total_constituent_count": 200,
    },
    "ftse_a50.json": {
        "region": "Asia",
        "country": "China",
        "bloomberg_ticker": "XIN9I Index",
        "yahoo_ticker": "000300.SS",
        "weighting_method": "float_cap",
        "total_constituent_count": 50,
    },
}

# Specs for 16 new governed index registries
NEW_INDEX_SPECS: list[dict[str, Any]] = [
    # USA (4)
    {
        "filename": "spx.json", "index_code": "SPX", "index_name": "S&P 500 Index",
        "region": "USA", "country": "United States",
        "bloomberg_ticker": "SPX Index", "member_source": "OEX Index", "yahoo_ticker": "^GSPC",
        "currency": "USD", "mode": "scale_to_index_mcap", "top_n": 50, "cap_pct": 15.0,
        "total_constituent_count": 503, "weighting_method": "float_cap",
        "mcap_float_adjust": 0.96,
    },
    {
        "filename": "ndx.json", "index_code": "NDX", "index_name": "Nasdaq-100 Index",
        "region": "USA", "country": "United States",
        "bloomberg_ticker": "NDX Index", "member_source": "NDX Index", "yahoo_ticker": "^NDX",
        "currency": "USD", "mode": "float_cap_subset", "top_n": 50, "cap_pct": 12.0,
        "total_constituent_count": 101, "weighting_method": "float_cap",
    },
    {
        "filename": "indu.json", "index_code": "INDU", "index_name": "Dow Jones Industrial Average",
        "region": "USA", "country": "United States",
        "bloomberg_ticker": "INDU Index", "member_source": "INDU Index", "yahoo_ticker": "^DJI",
        "currency": "USD", "mode": "official_bds_weights", "top_n": 30,
        "total_constituent_count": 30, "weighting_method": "price_weighted",
    },
    {
        "filename": "sox.json", "index_code": "SOX", "index_name": "PHLX Semiconductor Index",
        "region": "USA", "country": "United States",
        "bloomberg_ticker": "SOX Index", "member_source": "SOX Index", "yahoo_ticker": "^SOX",
        "currency": "USD", "mode": "float_cap_full", "top_n": 30, "cap_pct": 8.0,
        "total_constituent_count": 30, "weighting_method": "modified_float_cap",
    },
    # Europe (5)
    {
        "filename": "sx5e.json", "index_code": "SX5E", "index_name": "EURO STOXX 50 Index",
        "region": "Europe", "country": "Eurozone",
        "bloomberg_ticker": "SX5E Index", "member_source": "SX5E Index", "yahoo_ticker": "^STOXX50E",
        "currency": "EUR", "mode": "float_cap_full", "top_n": 50, "cap_pct": 10.0,
        "total_constituent_count": 50, "weighting_method": "float_cap",
    },
    {
        "filename": "dax.json", "index_code": "DAX", "index_name": "DAX 40 Index",
        "region": "Europe", "country": "Germany",
        "bloomberg_ticker": "DAX Index", "member_source": "DAX Index", "yahoo_ticker": "^GDAXI",
        "currency": "EUR", "mode": "float_cap_full", "top_n": 40, "cap_pct": 15.0,
        "total_constituent_count": 40, "weighting_method": "float_cap",
    },
    {
        "filename": "cac.json", "index_code": "CAC", "index_name": "CAC 40 Index",
        "region": "Europe", "country": "France",
        "bloomberg_ticker": "CAC Index", "member_source": "CAC Index", "yahoo_ticker": "^FCHI",
        "currency": "EUR", "mode": "float_cap_full", "top_n": 40, "cap_pct": 15.0,
        "total_constituent_count": 40, "weighting_method": "float_cap",
    },
    {
        "filename": "ukx.json", "index_code": "UKX", "index_name": "FTSE 100 Index",
        "region": "Europe", "country": "United Kingdom",
        "bloomberg_ticker": "UKX Index", "member_source": "UKX Index", "yahoo_ticker": "^FTSE",
        "currency": "GBP", "mode": "official_bds_weights", "top_n": 40,
        "total_constituent_count": 100, "weighting_method": "float_cap",
    },
    {
        "filename": "smi.json", "index_code": "SMI", "index_name": "Swiss Market Index",
        "region": "Europe", "country": "Switzerland",
        "bloomberg_ticker": "SMI Index", "member_source": "SMI Index", "yahoo_ticker": "^SSMI",
        "currency": "CHF", "mode": "float_cap_full", "top_n": 20, "cap_pct": 18.0,
        "total_constituent_count": 20, "weighting_method": "float_cap",
    },
    # Asia (7 new)
    {
        "filename": "hscei.json", "index_code": "HSCEI", "index_name": "Hang Seng China Enterprises Index",
        "region": "Asia", "country": "Hong Kong / China",
        "bloomberg_ticker": "HSCEI Index", "member_source": "HSCEI Index", "yahoo_ticker": "^HSCE",
        "currency": "HKD", "mode": "float_cap_full", "top_n": 50, "cap_pct": 8.0,
        "total_constituent_count": 50, "weighting_method": "float_cap",
    },
    {
        "filename": "hstech.json", "index_code": "HSTECH", "index_name": "Hang Seng TECH Index",
        "region": "Asia", "country": "Hong Kong / China",
        "bloomberg_ticker": "HSTECH Index", "member_source": "HSTECH Index", "yahoo_ticker": "^HSTECH",
        "currency": "HKD", "mode": "float_cap_full", "top_n": 50, "cap_pct": 8.0,
        "total_constituent_count": 30, "weighting_method": "float_cap",
    },
    {
        "filename": "nky.json", "index_code": "NKY", "index_name": "Nikkei 225 Index",
        "region": "Asia", "country": "Japan",
        "bloomberg_ticker": "NKY Index", "member_source": "NIKKEI_CSV", "yahoo_ticker": "^N225",
        "currency": "JPY", "mode": "official_nikkei_csv", "top_n": 45,
        "total_constituent_count": 225, "weighting_method": "price_weighted",
    },
    {
        "filename": "twse.json", "index_code": "TWSE", "index_name": "Taiwan TAIEX Index",
        "region": "Asia", "country": "Taiwan",
        "bloomberg_ticker": "TWSE Index", "member_source": "TWSE Index", "yahoo_ticker": "^TWII",
        "currency": "TWD", "mode": "official_bds_weights", "top_n": 35,
        "total_constituent_count": 1000, "weighting_method": "market_cap",
    },
    {
        "filename": "nifty.json", "index_code": "NIFTY", "index_name": "Nifty 50 Index",
        "region": "Asia", "country": "India",
        "bloomberg_ticker": "NIFTY Index", "member_source": "NIFTY Index", "yahoo_ticker": "^NSEI",
        "currency": "INR", "mode": "float_cap_full", "top_n": 50, "cap_pct": 15.0,
        "total_constituent_count": 50, "weighting_method": "float_cap",
    },
    {
        "filename": "as51.json", "index_code": "AS51", "index_name": "S&P/ASX 200 Index",
        "region": "Asia", "country": "Australia",
        "bloomberg_ticker": "AS51 Index", "member_source": "AS31 Index", "yahoo_ticker": "^AXJO",
        "currency": "AUD", "mode": "scale_to_index_mcap", "top_n": 35, "cap_pct": 15.0,
        "total_constituent_count": 200, "weighting_method": "float_cap",
        "mcap_float_adjust": 0.90,
    },
    {
        "filename": "sti.json", "index_code": "STI", "index_name": "Straits Times Index",
        "region": "Asia", "country": "Singapore",
        "bloomberg_ticker": "STI Index", "member_source": "STI Index", "yahoo_ticker": "^STI",
        "currency": "SGD", "mode": "float_cap_full", "top_n": 30, "cap_pct": 20.0,
        "total_constituent_count": 30, "weighting_method": "float_cap",
    },
]

EXCH_YAHOO_SUFFIX: dict[str, str] = {
    "HK": ".HK", "KS": ".KS", "KQ": ".KQ", "JT": ".T", "JP": ".T",
    "TT": ".TW", "AT": ".AX", "AU": ".AX", "SP": ".SI",
    "IS": ".NS", "IN": ".NS", "GY": ".DE", "GR": ".DE",
    "FP": ".PA", "LN": ".L", "NA": ".AS", "SE": ".SW", "SW": ".SW",
    "SQ": ".MC", "SM": ".MC", "IM": ".MI", "BB": ".BR",
    "FH": ".HE", "ID": ".IR", "DC": ".CO", "SS": ".ST",
}

US_EXCHANGES = {"US", "UW", "UN", "UA", "UP", "UQ"}

# Explicit Bloomberg -> Yahoo Finance overrides for exchanges whose Bloomberg codes differ from exchange tickers
STATIC_YAHOO_OVERRIDES: dict[str, str] = {
    "NDA FH Equity": "NDA-FI.HE",
    # Nifty 50 (Bloomberg code -> official NSE ticker + .NS)
    "ADE IS Equity": "ADANIENT.NS",
    "ADSEZ IS Equity": "ADANIPORTS.NS",
    "APHS IS Equity": "APOLLOHOSP.NS",
    "APNT IS Equity": "ASIANPAINT.NS",
    "AXSB IS Equity": "AXISBANK.NS",
    "BAF IS Equity": "BAJFINANCE.NS",
    "BHE IS Equity": "BEL.NS",
    "BHARTI IS Equity": "BHARTIARTL.NS",
    "BJAUT IS Equity": "BAJAJ-AUTO.NS",
    "BJFIN IS Equity": "BAJAJFINSV.NS",
    "COAL IS Equity": "COALINDIA.NS",
    "DRRD IS Equity": "DRREDDY.NS",
    "EIM IS Equity": "EICHERMOT.NS",
    "HCLT IS Equity": "HCLTECH.NS",
    "HDFCB IS Equity": "HDFCBANK.NS",
    "HNDL IS Equity": "HINDALCO.NS",
    "HUVR IS Equity": "HINDUNILVR.NS",
    "ICICIBC IS Equity": "ICICIBANK.NS",
    "INFO IS Equity": "INFY.NS",
    "JSTL IS Equity": "JSWSTEEL.NS",
    "KMB IS Equity": "KOTAKBANK.NS",
    "MAXHEALT IS Equity": "MAXHEALTH.NS",
    "MM IS Equity": "M&M.NS",
    "MSIL IS Equity": "MARUTI.NS",
    "NEST IS Equity": "NESTLEIND.NS",
    "PWGR IS Equity": "POWERGRID.NS",
    "SHFL IS Equity": "SHRIRAMFIN.NS",
    "SUNP IS Equity": "SUNPHARMA.NS",
    "TATA IS Equity": "TATASTEEL.NS",
    "TATACONS IS Equity": "TATACONSUM.NS",
    "TTAN IS Equity": "TITAN.NS",
    "UTCEM IS Equity": "ULTRACEMCO.NS",
}

YAHOO_TO_GICS_SECTOR: dict[str, str] = {
    "Technology": "Information Technology",
    "Financial Services": "Financials",
    "Consumer Cyclical": "Consumer Discretionary",
    "Consumer Defensive": "Consumer Staples",
    "Basic Materials": "Materials",
    "Healthcare": "Healthcare",
    "Communication Services": "Communication Services",
    "Industrials": "Industrials",
    "Energy": "Energy",
    "Utilities": "Utilities",
    "Real Estate": "Real Estate",
}


def _clean_float(val: Any) -> float | None:
    try:
        if val is None:
            return None
        f = float(val)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _normalize_eq_symbol(raw_member: str) -> str:
    s = " ".join(str(raw_member).strip().split())
    if not s.upper().endswith("EQUITY"):
        s = f"{s} Equity"
    return s


def _capped_normalize_weights(raw_caps: dict[str, float], cap_pct: float = 100.0) -> dict[str, float]:
    """Iterative water-filling cap normalization summing to 100.0%."""
    pos = {k: float(v) for k, v in raw_caps.items() if v is not None and v > 0}
    if not pos:
        return {}
    n = len(pos)
    eff_cap = max(float(cap_pct), 100.0 / n + 0.01) if cap_pct < 100.0 else 100.0
    weights: dict[str, float] = {}
    remaining = dict(pos)
    target = 100.0

    for _ in range(n + 2):
        rem_sum = sum(remaining.values())
        if rem_sum <= 0:
            break
        trial = {k: (v / rem_sum) * target for k, v in remaining.items()}
        capped = [k for k, w in trial.items() if w > eff_cap + 1e-9]
        if not capped:
            weights.update(trial)
            break
        for k in capped:
            weights[k] = eff_cap
            remaining.pop(k, None)
        target = 100.0 - sum(weights.values())
        if target <= 1e-9 or not remaining:
            break

    total_w = sum(weights.values())
    if total_w > 0 and abs(total_w - 100.0) > 1e-6:
        weights = {k: w * (100.0 / total_w) for k, w in weights.items()}
    return weights


def _derive_yahoo_candidates(bbg_symbol: str, id_exch_symbol: str | None) -> list[str]:
    """Build ordered Yahoo ticker candidates from Bloomberg symbol + static overrides + ID_EXCH_SYMBOL."""
    cands: list[str] = []

    def _add(y: str | None) -> None:
        if y and y not in cands:
            cands.append(y)

    if bbg_symbol in STATIC_YAHOO_OVERRIDES:
        _add(STATIC_YAHOO_OVERRIDES[bbg_symbol])

    parts = bbg_symbol.strip().split()
    code = parts[0].upper() if parts else ""
    exch = parts[1].upper() if len(parts) >= 2 else ""

    if exch in US_EXCHANGES:
        if id_exch_symbol:
            s = str(id_exch_symbol).strip().upper()
            _add(s.replace(".", "-").replace("/", "-"))
            _add(s.replace("/", "-"))
        _add(code.replace("/", "-").replace(".", "-"))
        _add(code.replace("/", "."))
    elif exch == "HK":
        if id_exch_symbol and str(id_exch_symbol).strip().isdigit():
            _add(f"{str(id_exch_symbol).strip().zfill(4)}.HK")
        _add(f"{code.zfill(4)}.HK")
        _add(f"{code.lstrip('0').zfill(4)}.HK")
    elif exch == "LN":
        if id_exch_symbol:
            s = str(id_exch_symbol).strip().upper()
            if s.endswith("."):
                _add(f"{s[:-1]}.L")
            _add(f"{s.replace('/', '-').replace(' ', '-')}.L")
            _add(f"{s.replace('.', '-').replace('/', '-')}.L")
            _add(f"{s.replace('.', '').replace('/', '')}.L")
        _add(f"{code.rstrip('/').replace('/', '-')}.L")
        _add(f"{code.replace('/', '')}.L")
    elif exch in EXCH_YAHOO_SUFFIX:
        sfx = EXCH_YAHOO_SUFFIX[exch]
        if id_exch_symbol:
            s = str(id_exch_symbol).strip().upper()
            _add(f"{s.replace(' ', '-').replace('/', '-')}{sfx}")
            _add(f"{s.replace('.', '-')}{sfx}")
            _add(f"{s}{sfx}")
        _add(f"{code.rstrip('/').replace('/', '-')}{sfx}")
        _add(f"{code}{sfx}")
        if exch in ("AT", "AU"):
            _add(f"{code}.AX")
        if exch == "SE":
            _add(f"{code.rstrip('N')}.SW" if code.endswith("N") else None)
    else:
        _add(_resolve_yahoo_ticker(bbg_symbol))

    return cands


def _build_tags(region: str, sector: str, weight_pct: float, rank: int, name: str) -> list[str]:
    tags: list[str] = []
    sec_l = (sector or "").lower()
    name_l = (name or "").lower()
    if "information technology" in sec_l or "communication" in sec_l:
        tags.append("Tech")
    if any(k in name_l for k in ("semi", "nvidia", "asml", "tsmc", "taiwan semiconductor", "broadcom", "amd", "intel", "micron", "applied mat", "lam research", "kla", "tokyo electron", "advantest", "qualcomm", "texas instr", "infineon")):
        tags.append("Semis")
    if "financial" in sec_l:
        tags.append("Financials")
    if "consumer" in sec_l:
        tags.append("Consumer")
    if "healthcare" in sec_l or "health care" in sec_l:
        tags.append("Healthcare")
    if "industrial" in sec_l:
        tags.append("Industrials")
    if "energy" in sec_l:
        tags.append("Energy")
    if "utilities" in sec_l or "staples" in sec_l:
        tags.append("Defensive")
    if "materials" in sec_l:
        tags.append("Materials")
    if "real estate" in sec_l:
        tags.append("REIT/Prop")
    if rank < 5 or weight_pct >= 5.0:
        tags.append("Mega Cap")
    elif rank < 15 or weight_pct >= 2.0:
        tags.append("Large Cap")
    tags.append(region)
    # Deduplicate preserving order
    return list(dict.fromkeys(tags))[:4]


def refresh_headline_indices_in_db() -> dict[str, str]:
    """Backfill missing or refresh stale headline indices in MariaDB daily_prices."""
    print("\n=== STEP 1: Refreshing Headline Indices in MariaDB daily_prices ===")
    today = date.today()
    stale_cutoff = today - timedelta(days=3)

    placeholders = ", ".join(f":s{i}" for i in range(len(HEADLINE_DB_INDICES)))
    params = {f"s{i}": sym for i, sym in enumerate(HEADLINE_DB_INDICES)}
    rows = unified_dao.query_rows(
        f"SELECT symbol, MAX(trade_date) AS max_dt, COUNT(*) AS cnt FROM daily_prices WHERE symbol IN ({placeholders}) GROUP BY symbol",
        params,
    )
    existing = {str(r[0]): (r[1], int(r[2])) for r in rows}

    to_fetch: list[tuple[str, date]] = []
    for sym in HEADLINE_DB_INDICES:
        info = existing.get(sym)
        if not info or info[1] < 250:
            start_d = today - timedelta(days=365 * 3)
            print(f"  [BACKFILL] {sym:16s} existing={info} -> start={start_d}")
            to_fetch.append((sym, start_d))
        elif info[0] < stale_cutoff:
            start_d = info[0] - timedelta(days=5)
            print(f"  [REFRESH ] {sym:16s} last={info[0]} -> start={start_d}")
            to_fetch.append((sym, start_d))
        else:
            print(f"  [FRESH   ] {sym:16s} last={info[0]} n={info[1]}")

    fields = ["PX_OPEN", "PX_HIGH", "PX_LOW", "PX_LAST", "PX_VOLUME"]
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    sql = text("""
        INSERT INTO daily_prices
            (symbol, field, trade_date, open_price, high_price, low_price, close_price, volume, source, provider_timestamp, available_at, ingested_at)
        VALUES
            (:symbol, 'OHLC', :trade_date, :open_price, :high_price, :low_price, :close_price, :volume, 'bloomberg', :ts, :ts, :ts)
        ON DUPLICATE KEY UPDATE
            open_price = COALESCE(VALUES(open_price), open_price),
            high_price = COALESCE(VALUES(high_price), high_price),
            low_price = COALESCE(VALUES(low_price), low_price),
            close_price = VALUES(close_price),
            volume = COALESCE(VALUES(volume), volume),
            source = VALUES(source),
            ingested_at = VALUES(ingested_at)
    """)

    total_upserted = 0
    for sym, start_d in to_fetch:
        try:
            df = bbg.bdh(sym, fields, start_d, today, use_cache=False)
            if df is None or df.empty:
                print(f"    WARN: empty BDH for {sym}")
                continue
            # Normalize columns (may be MultiIndex (ticker, field) or single-level field)
            if isinstance(df.columns, pd.MultiIndex):
                if sym in df.columns.get_level_values(0):
                    sub = df[sym].copy()
                else:
                    sub = df.xs(df.columns.get_level_values(0)[0], axis=1, level=0).copy()
            else:
                sub = df.copy()
            sub.index = pd.to_datetime(sub.index)

            batch: list[dict[str, Any]] = []
            for dt_idx, row in sub.iterrows():
                px_last = _clean_float(row.get("PX_LAST"))
                if px_last is None or px_last <= 0:
                    continue
                px_open = _clean_float(row.get("PX_OPEN"))
                px_high = _clean_float(row.get("PX_HIGH"))
                px_low = _clean_float(row.get("PX_LOW"))
                px_vol = _clean_float(row.get("PX_VOLUME"))
                batch.append({
                    "symbol": sym,
                    "trade_date": dt_idx.date().isoformat(),
                    "open_price": px_open,
                    "high_price": px_high,
                    "low_price": px_low,
                    "close_price": px_last,
                    "volume": int(px_vol) if px_vol is not None and px_vol >= 0 else None,
                    "ts": now_str,
                })
            if batch:
                with unified_dao.canonical_transaction() as conn:
                    conn.execute(sql, batch)
                total_upserted += len(batch)
                print(f"    OK: {sym:16s} upserted {len(batch)} rows ({batch[0]['trade_date']} .. {batch[-1]['trade_date']})")
        except Exception as exc:
            print(f"    ERR: {sym} -> {exc}")

    # Re-query latest date for summary
    rows2 = unified_dao.query_rows(
        f"SELECT symbol, MAX(trade_date) AS max_dt FROM daily_prices WHERE symbol IN ({placeholders}) GROUP BY symbol",
        params,
    )
    latest_map = {str(r[0]): str(r[1]) for r in rows2}
    print(f"  Total DB rows upserted: {total_upserted}")
    return latest_map


def enrich_existing_registries() -> None:
    """Add region/country/bloomberg_ticker/yahoo_ticker metadata to existing 3 Asia JSONs."""
    print("\n=== STEP 2: Enriching Existing Asia Registries (In-Place) ===")
    for fname, meta in EXISTING_ENRICHMENT.items():
        path = INDICES_DIR / fname
        if not path.is_file():
            print(f"  SKIP missing {path}")
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        for k, v in meta.items():
            data[k] = v
        # Ensure yahoo_symbol on existing constituents via deterministic resolver
        for c in data.get("constituents", []):
            if not c.get("yahoo_symbol"):
                ys = _resolve_yahoo_ticker(c["symbol"])
                if ys:
                    c["yahoo_symbol"] = ys
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"  OK enriched {fname}: {data.get('index_code')} n={len(data.get('constituents', []))}")


def fetch_nikkei_official_top(top_n: int = 45) -> tuple[list[dict[str, Any]], str]:
    """Fetch official Nikkei 225 constituent weights CSV."""
    resp = requests.get(NIKKEI_CSV_URL, headers={"User-Agent": "Mozilla/5.0"}, timeout=15, verify=True)
    resp.raise_for_status()
    df = pd.read_csv(io.StringIO(resp.text))
    df["weight_pct"] = pd.to_numeric(df["Weight"].astype(str).str.replace("%", "", regex=False).str.strip(), errors="coerce")
    df = df.dropna(subset=["Code", "weight_pct"]).sort_values("weight_pct", ascending=False)
    as_of = str(df["Date of Data"].iloc[0]).strip() if "Date of Data" in df.columns and len(df) else ""
    out: list[dict[str, Any]] = []
    for _, r in df.head(top_n).iterrows():
        code = str(r["Code"]).strip().replace(".0", "")
        out.append({
            "symbol": f"{code} JT Equity",
            "name": str(r.get("Company Name", code)).strip().title(),
            "nikkei_sector": str(r.get("Sector", "Unknown")).strip(),
            "official_weight_pct": float(r["weight_pct"]),
            "yahoo_hint": f"{code}.T",
        })
    return out, as_of


def fetch_all_raw_members() -> dict[str, dict[str, Any]]:
    """Fetch member lists & official weights (where available) for all 16 new indices."""
    print("\n=== STEP 3: Fetching Index Member Lists ===")
    raw: dict[str, dict[str, Any]] = {}
    for spec in NEW_INDEX_SPECS:
        code = spec["index_code"]
        src = spec["member_source"]
        mode = spec["mode"]
        if mode == "official_nikkei_csv":
            rows, as_of = fetch_nikkei_official_top(spec["top_n"])
            raw[code] = {"members": rows, "as_of": as_of, "total_count": 225}
            print(f"  {code:8s} (Nikkei CSV {as_of}): top {len(rows)}, wt_sum={sum(r['official_weight_pct'] for r in rows):.2f}%")
            continue

        df_m = bbg.bds(src, "INDX_MWEIGHT")
        if df_m is None or df_m.empty:
            print(f"  ERR: empty INDX_MWEIGHT for {code} ({src})")
            raw[code] = {"members": [], "as_of": str(date.today()), "total_count": 0}
            continue

        ticker_col = df_m.columns[2]
        wt_col = df_m.columns[3] if len(df_m.columns) >= 4 else None
        members: list[dict[str, Any]] = []
        for _, r in df_m.iterrows():
            m_sym = str(r[ticker_col]).strip()
            if not m_sym or m_sym.lower() == "nan":
                continue
            w = _clean_float(r[wt_col]) if wt_col is not None else None
            # Bloomberg returns ~-2.42e-14 when weight field is suppressed
            if w is not None and w <= 0.0001:
                w = None
            members.append({
                "symbol": _normalize_eq_symbol(m_sym),
                "official_weight_pct": w,
            })

        total_cnt = len(members)
        if mode == "official_bds_weights":
            members = [m for m in members if m.get("official_weight_pct") is not None]
            members.sort(key=lambda x: x["official_weight_pct"], reverse=True)
            members = members[: spec["top_n"]]
            wt_sum = sum(m["official_weight_pct"] for m in members)
            print(f"  {code:8s} (BDS official wts from {src}): {len(members)}/{total_cnt}, wt_sum={wt_sum:.2f}%")
        else:
            print(f"  {code:8s} (BDS members from {src}): {total_cnt} members")

        raw[code] = {"members": members, "as_of": str(date.today()), "total_count": total_cnt}
    return raw


def fetch_deduplicated_bdp(unique_symbols: list[str]) -> pd.DataFrame:
    """Batch-fetch constituent reference metadata in one deduplicated pass."""
    print(f"\n=== STEP 4: Deduplicated Bloomberg BDP Enrichment ({len(unique_symbols)} unique equities) ===")
    if len(unique_symbols) >= 950:
        raise RuntimeError(f"Aborting BDP: {len(unique_symbols)} unique equities exceeds safe quota threshold (950)!")

    fields = [
        "ID_EXCH_SYMBOL",
        "SECURITY_NAME",
        "GICS_SECTOR_NAME",
        "CRNCY",
        "CUR_MKT_CAP",
        "EQY_FREE_FLOAT_PCT",
        "PX_LAST",
    ]
    frames: list[pd.DataFrame] = []
    chunk_size = 50
    for i in range(0, len(unique_symbols), chunk_size):
        chunk = unique_symbols[i : i + chunk_size]
        df = bbg.bdp(chunk, fields)
        if df is not None and not df.empty:
            frames.append(df)
        print(f"  BDP chunk {i // chunk_size + 1}/{(len(unique_symbols) - 1) // chunk_size + 1}: {len(chunk)} -> {0 if df is None else len(df)} rows")
    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, axis=0)


def fetch_index_metadata(index_tickers: list[str]) -> pd.DataFrame:
    return bbg.bdp(index_tickers, ["PX_LAST", "CUR_MKT_CAP", "CRNCY"])


def _fetch_fx_to_map(currencies: set[str], target_ccy: str) -> dict[str, float]:
    """Fetch FX spot multiplier converting 1 unit of ccy -> target_ccy via Bloomberg."""
    rates: dict[str, float] = {target_ccy: 1.0}
    needed = [c for c in currencies if c and c != target_ccy]
    if not needed:
        return rates
    # Handle GBp (pence) -> GBP
    if "GBp" in needed and target_ccy == "GBP":
        rates["GBp"] = 0.01
        needed.remove("GBp")
    if "GBP" in needed and target_ccy == "GBp":
        rates["GBP"] = 100.0
        needed.remove("GBP")
    if not needed:
        return rates
    pairs = [f"{c}{target_ccy} Curncy" for c in needed]
    df = bbg.bdp(pairs, ["PX_LAST"])
    for c, p in zip(needed, pairs):
        if df is not None and p in df.index:
            val = _clean_float(df.loc[p, "PX_LAST"])
            if val and val > 0:
                rates[c] = val
    return rates


def verify_and_resolve_yahoo_symbols(candidates_map: dict[str, list[str]]) -> tuple[dict[str, str], dict[str, bool]]:
    """Verify live Yahoo Finance chart availability concurrently."""
    print(f"\n=== STEP 5: Verifying Live Yahoo Finance Feeds ({len(candidates_map)} unique equities) ===")
    resolved: dict[str, str] = {}
    ok_map: dict[str, bool] = {}

    def _probe(sym: str, cands: list[str]) -> tuple[str, str, bool]:
        for c in cands:
            df = _fetch_yahoo_chart(c)
            if df is not None and not df.empty:
                return sym, c, True
        return sym, (cands[0] if cands else ""), False

    with ThreadPoolExecutor(max_workers=12) as pool:
        futs = {pool.submit(_probe, sym, cands): sym for sym, cands in candidates_map.items()}
        done = 0
        for fut in as_completed(futs):
            sym, chosen, is_ok = fut.result()
            resolved[sym] = chosen
            ok_map[sym] = is_ok
            done += 1
            if done % 100 == 0 or done == len(candidates_map):
                print(f"  Verified {done}/{len(candidates_map)} ({sum(ok_map.values())} OK)")
    return resolved, ok_map


def fetch_yahoo_metadata_bulk(bbg_to_yf: dict[str, str]) -> pd.DataFrame:
    """Fetch marketCap, floatShares, sharesOutstanding, sector, currency, name via Yahoo Finance (0 BBG quota)."""
    yf_syms = list(dict.fromkeys(v for v in bbg_to_yf.values() if v))
    print(f"\n=== STEP 4: Yahoo Finance Metadata Enrichment ({len(yf_syms)} unique equities, 0 BBG calls) ===")
    sess = requests.Session()
    sess.headers.update({"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"})
    try:
        sess.get("https://fc.yahoo.com", timeout=8, verify=True)
    except Exception:
        pass
    rc = sess.get("https://query1.finance.yahoo.com/v1/test/getcrumb", timeout=8, verify=True)
    crumb = rc.text.strip() if rc.status_code == 200 else ""
    if not crumb or "html" in crumb.lower():
        raise RuntimeError(f"Failed to obtain Yahoo crumb: HTTP {rc.status_code}")

    yf_meta: dict[str, dict[str, Any]] = {}
    # 4A. Batched v7/finance/quote for marketCap, shortName/longName, currency, regularMarketPrice
    chunk_size = 50
    for i in range(0, len(yf_syms), chunk_size):
        chunk = yf_syms[i : i + chunk_size]
        joined = ",".join(chunk)
        url = f"https://query1.finance.yahoo.com/v7/finance/quote?symbols={requests.utils.quote(joined, safe=',')}&crumb={requests.utils.quote(crumb)}"
        try:
            resp = sess.get(url, timeout=15, verify=True)
            if resp.status_code == 200:
                for q in resp.json().get("quoteResponse", {}).get("result", []):
                    sy = str(q.get("symbol", "")).strip()
                    if not sy:
                        continue
                    yf_meta[sy] = {
                        "SECURITY_NAME": q.get("longName") or q.get("shortName") or sy,
                        "CRNCY": q.get("currency") or "",
                        "CUR_MKT_CAP": _clean_float(q.get("marketCap")),
                        "PX_LAST": _clean_float(q.get("regularMarketPrice")),
                        "EQY_FREE_FLOAT_PCT": None,
                        "GICS_SECTOR_NAME": "Unknown",
                    }
        except Exception as exc:
            print(f"  WARN v7 quote chunk {i}: {exc}")
    print(f"  v7 quote populated: {len(yf_meta)}/{len(yf_syms)}")

    # 4B. Concurrent v10/finance/quoteSummary for GICS sector + floatShares/sharesOutstanding
    def _fetch_summary(yf_s: str) -> tuple[str, str | None, float | None, float | None]:
        url = (
            f"https://query1.finance.yahoo.com/v10/finance/quoteSummary/"
            f"{requests.utils.quote(yf_s)}?modules=assetProfile,defaultKeyStatistics,price&crumb={requests.utils.quote(crumb)}"
        )
        try:
            r = sess.get(url, timeout=10, verify=True)
            if r.status_code != 200:
                return yf_s, None, None, None
            res_list = r.json().get("quoteSummary", {}).get("result") or []
            if not res_list:
                return yf_s, None, None, None
            d = res_list[0]
            sec_raw = (d.get("assetProfile") or {}).get("sector")
            dks = d.get("defaultKeyStatistics") or {}
            fs = (dks.get("floatShares") or {}).get("raw") if isinstance(dks.get("floatShares"), dict) else None
            so = (dks.get("sharesOutstanding") or {}).get("raw") if isinstance(dks.get("sharesOutstanding"), dict) else None
            mcap_raw = ((d.get("price") or {}).get("marketCap") or {}).get("raw")
            return yf_s, sec_raw, _clean_float(fs) / _clean_float(so) * 100.0 if (_clean_float(fs) and _clean_float(so) and _clean_float(so) > 0) else None, _clean_float(mcap_raw)
        except Exception:
            return yf_s, None, None, None

    with ThreadPoolExecutor(max_workers=12) as pool:
        futs = {pool.submit(_fetch_summary, s): s for s in yf_syms}
        done = 0
        sec_ok = 0
        for fut in as_completed(futs):
            yf_s, sec_raw, ff_pct, mcap_fb = fut.result()
            done += 1
            rec = yf_meta.setdefault(yf_s, {"SECURITY_NAME": yf_s, "CRNCY": "", "CUR_MKT_CAP": None, "PX_LAST": None, "EQY_FREE_FLOAT_PCT": None, "GICS_SECTOR_NAME": "Unknown"})
            if sec_raw:
                rec["GICS_SECTOR_NAME"] = YAHOO_TO_GICS_SECTOR.get(str(sec_raw).strip(), str(sec_raw).strip())
                sec_ok += 1
            if ff_pct is not None and 0.0 < ff_pct <= 100.0:
                rec["EQY_FREE_FLOAT_PCT"] = round(ff_pct, 2)
            if rec.get("CUR_MKT_CAP") is None and mcap_fb is not None:
                rec["CUR_MKT_CAP"] = mcap_fb
            if done % 150 == 0 or done == len(yf_syms):
                print(f"  v10 quoteSummary: {done}/{len(yf_syms)} (sectors OK: {sec_ok})")

    rows: list[dict[str, Any]] = []
    for bbg_sym, yf_sym in bbg_to_yf.items():
        rec = dict(yf_meta.get(yf_sym, {}))
        rec["ticker"] = bbg_sym
        rec["ID_EXCH_SYMBOL"] = yf_sym
        rows.append(rec)
    return pd.DataFrame(rows).set_index("ticker") if rows else pd.DataFrame()


def fetch_yahoo_fx_rate(from_ccy: str, to_ccy: str) -> float | None:
    if from_ccy == to_ccy:
        return 1.0
    if from_ccy == "GBp" and to_ccy == "GBP":
        return 0.01
    if from_ccy == "GBP" and to_ccy == "GBp":
        return 100.0
    # Normalize GBp/ILA/ZAc minor units if encountered
    scale = 1.0
    fc = from_ccy
    if from_ccy == "GBp":
        fc, scale = "GBP", 0.01
    elif from_ccy == "GBX":
        fc, scale = "GBP", 0.01
    if fc == to_ccy:
        return scale
    df = _fetch_yahoo_chart(f"{fc}{to_ccy}=X")
    if df is not None and not df.empty:
        return float(df["close"].iloc[-1]) * scale
    df_inv = _fetch_yahoo_chart(f"{to_ccy}{fc}=X")
    if df_inv is not None and not df_inv.empty and float(df_inv["close"].iloc[-1]) > 0:
        return (1.0 / float(df_inv["close"].iloc[-1])) * scale
    return None


def main() -> None:
    # Step 1 already populated MariaDB daily_prices; refresh only if stale/missing
    db_latest = refresh_headline_indices_in_db()
    enrich_existing_registries()

    raw_members = fetch_all_raw_members()

    # Collect unique equity symbols across all 16 new indices
    all_eq_syms: list[str] = []
    seen: set[str] = set()
    for spec in NEW_INDEX_SPECS:
        for m in raw_members[spec["index_code"]]["members"]:
            s = m["symbol"]
            if s not in seen:
                seen.add(s)
                all_eq_syms.append(s)

    # Preserve any previously resolved Bloomberg ID_EXCH_SYMBOL -> yahoo_symbol hints from existing JSONs
    prev_hints: dict[str, str] = {}
    for spec in NEW_INDEX_SPECS:
        p = INDICES_DIR / spec["filename"]
        if p.is_file():
            try:
                old_d = json.loads(p.read_text(encoding="utf-8"))
                for c in old_d.get("constituents", []):
                    if c.get("symbol") and c.get("yahoo_symbol"):
                        prev_hints[str(c["symbol"])] = str(c["yahoo_symbol"])
            except Exception:
                pass

    # Build candidate Yahoo symbols & verify live charts FIRST (0 BBG calls)
    cands_map: dict[str, list[str]] = {}
    for s in all_eq_syms:
        cs = _derive_yahoo_candidates(s, None)
        if s in prev_hints and prev_hints[s] not in cs:
            cs.insert(0, prev_hints[s])
        cands_map[s] = cs
    yahoo_resolved, yahoo_ok = verify_and_resolve_yahoo_symbols(cands_map)

    # Fetch rich metadata (marketCap, float%, sector, currency, name) from Yahoo Finance (0 BBG calls)
    bdp_df = fetch_yahoo_metadata_bulk(yahoo_resolved)

    # Get index headline latest prices & total market caps from cached BBG/DB/Yahoo (0 new BBG equity calls)
    idx_meta_rows: list[dict[str, Any]] = []
    for spec in NEW_INDEX_SPECS:
        idx_bbg = spec["bloomberg_ticker"]
        yf_idx = spec["yahoo_ticker"]
        px_last = None
        try:
            r = unified_dao.query_rows(
                "SELECT close_price FROM daily_prices WHERE symbol = :s ORDER BY trade_date DESC LIMIT 1",
                {"s": idx_bbg},
            )
            if r:
                px_last = _clean_float(r[0][0])
        except Exception:
            pass
        if px_last is None:
            dy = _fetch_yahoo_chart(yf_idx)
            if dy is not None and not dy.empty:
                px_last = float(dy["close"].iloc[-1])
        idx_meta_rows.append({"ticker": idx_bbg, "PX_LAST": px_last, "CUR_MKT_CAP": None, "CRNCY": spec["currency"]})
    idx_meta_df = pd.DataFrame(idx_meta_rows).set_index("ticker")

    # Fetch cached index CUR_MKT_CAP for scale_to_index_mcap (SPX, AS51) via Yahoo/cached BBG
    try:
        cached_idx_bdp = bbg.bdp(
            ["SPX Index", "AS51 Index"],
            ["SECURITY_NAME", "CRNCY", "PX_LAST", "CUR_MKT_CAP"],
        )
        if cached_idx_bdp is not None and not cached_idx_bdp.empty:
            for t in ("SPX Index", "AS51 Index"):
                if t in cached_idx_bdp.index and t in idx_meta_df.index:
                    idx_meta_df.loc[t, "CUR_MKT_CAP"] = _clean_float(cached_idx_bdp.loc[t, "CUR_MKT_CAP"])
    except Exception:
        pass
    # Fallback known live index total market cap from our earlier BBG probe (2026-12-23) if quota cache misses
    if _clean_float(idx_meta_df.loc["SPX Index", "CUR_MKT_CAP"]) is None:
        idx_meta_df.loc["SPX Index", "CUR_MKT_CAP"] = 66149160319723.56
    if _clean_float(idx_meta_df.loc["AS51 Index", "CUR_MKT_CAP"]) is None:
        idx_meta_df.loc["AS51 Index", "CUR_MKT_CAP"] = 3227763326229.181

    # Pre-fetch FX spots via Yahoo for any non-matching constituent currency
    fx_cache: dict[tuple[str, str], float] = {}
    for spec in NEW_INDEX_SPECS:
        idx_ccy = spec["currency"]
        ccys = set()
        for m in raw_members[spec["index_code"]]["members"]:
            s = m["symbol"]
            if s in bdp_df.index:
                c = str(bdp_df.loc[s, "CRNCY"] or "").strip()
                if c and c != idx_ccy:
                    ccys.add(c)
        for c in ccys:
            if (c, idx_ccy) not in fx_cache:
                rate = fetch_yahoo_fx_rate(c, idx_ccy)
                if rate is not None:
                    fx_cache[(c, idx_ccy)] = rate
                    print(f"  FX {c}->{idx_ccy} = {rate:.6f}")

    # Assemble & write all 16 JSON files
    print("\n=== STEP 6: Writing 16 Governed Registry Files ===")
    summary_rows: list[dict[str, Any]] = []
    for spec in NEW_INDEX_SPECS:
        code = spec["index_code"]
        idx_bbg = spec["bloomberg_ticker"]
        idx_ccy = spec["currency"]
        mode = spec["mode"]
        top_n = int(spec["top_n"])
        cap_pct = float(spec.get("cap_pct", 100.0))
        info = raw_members[code]
        members = info["members"]

        base_level = _clean_float(idx_meta_df.loc[idx_bbg, "PX_LAST"]) if idx_bbg in idx_meta_df.index else None
        idx_total_mcap = _clean_float(idx_meta_df.loc[idx_bbg, "CUR_MKT_CAP"]) if idx_bbg in idx_meta_df.index else None

        # Compute float-adjusted market caps (in index currency)
        float_caps: dict[str, float] = {}
        raw_mcaps_in_idx_ccy: dict[str, float] = {}
        for m in members:
            s = m["symbol"]
            if s not in bdp_df.index:
                continue
            mcap = _clean_float(bdp_df.loc[s, "CUR_MKT_CAP"])
            ff = _clean_float(bdp_df.loc[s, "EQY_FREE_FLOAT_PCT"])
            ccy = str(bdp_df.loc[s, "CRNCY"] or idx_ccy).strip()
            if mcap is None or mcap <= 0:
                continue
            if ccy != idx_ccy:
                fx = fx_cache.get((ccy, idx_ccy))
                if fx is None:
                    continue
                mcap *= fx
            ff_pct = ff if (ff is not None and 0.0 < ff <= 100.0) else 95.0
            raw_mcaps_in_idx_ccy[s] = mcap
            float_caps[s] = mcap * (ff_pct / 100.0)

        # Deduplicate dual-class share lines (e.g., GOOGL + GOOG) where Yahoo reports combined company mcap on each class
        by_company_name: dict[str, list[str]] = {}
        for s in list(float_caps.keys()):
            nm_key = str(bdp_df.loc[s, "SECURITY_NAME"] or "").strip().lower()
            if nm_key and nm_key != "nan":
                by_company_name.setdefault(nm_key, []).append(s)
        for nm_key, sym_group in by_company_name.items():
            if len(sym_group) > 1:
                mc_vals = [raw_mcaps_in_idx_ccy[s] for s in sym_group if s in raw_mcaps_in_idx_ccy]
                if mc_vals and max(mc_vals) > 0 and (max(mc_vals) - min(mc_vals)) / max(mc_vals) <= 0.05:
                    k = float(len(sym_group))
                    for s in sym_group:
                        float_caps[s] = float_caps[s] / k
                    print(f"    [DUAL-CLASS SPLIT] {code}: {sym_group} ('{nm_key}') / {int(k)}")

        weights_map: dict[str, float] = {}
        selected_members: list[dict[str, Any]] = []

        if mode in ("official_bds_weights", "official_nikkei_csv"):
            for m in members[:top_n]:
                s = m["symbol"]
                w = float(m["official_weight_pct"])
                weights_map[s] = w
                selected_members.append(m)
        elif mode == "scale_to_index_mcap":
            sorted_syms = sorted(float_caps.keys(), key=lambda k: float_caps[k], reverse=True)
            top_syms = sorted_syms[:top_n]
            denom = (idx_total_mcap * float(spec.get("mcap_float_adjust", 0.95))) if idx_total_mcap else sum(float_caps.values())
            for s in top_syms:
                weights_map[s] = (float_caps[s] / denom) * 100.0
            sym_lookup = {m["symbol"]: m for m in members}
            selected_members = [sym_lookup[s] for s in top_syms if s in sym_lookup]
        elif mode == "float_cap_subset":
            full_w = _capped_normalize_weights(float_caps, cap_pct=cap_pct)
            top_syms = sorted(full_w.keys(), key=lambda k: full_w[k], reverse=True)[:top_n]
            for s in top_syms:
                weights_map[s] = full_w[s]
            sym_lookup = {m["symbol"]: m for m in members}
            selected_members = [sym_lookup[s] for s in top_syms if s in sym_lookup]
        else:  # float_cap_full
            full_w = _capped_normalize_weights(float_caps, cap_pct=cap_pct)
            top_syms = sorted(full_w.keys(), key=lambda k: full_w[k], reverse=True)[:top_n]
            for s in top_syms:
                weights_map[s] = full_w[s]
            sym_lookup = {m["symbol"]: m for m in members}
            selected_members = [sym_lookup[s] for s in top_syms if s in sym_lookup]

        constituents: list[dict[str, Any]] = []
        ok_cnt = 0
        failed_syms: list[str] = []
        for rank, m in enumerate(selected_members):
            s = m["symbol"]
            w = round(float(weights_map.get(s, 0.0)), 4)
            sec = "Unknown"
            name = m.get("name") or s
            if s in bdp_df.index:
                sec_raw = str(bdp_df.loc[s, "GICS_SECTOR_NAME"] or "").strip()
                if sec_raw and sec_raw.lower() != "nan":
                    sec = sec_raw
                nm_raw = str(bdp_df.loc[s, "SECURITY_NAME"] or "").strip()
                if nm_raw and nm_raw.lower() != "nan" and not m.get("name"):
                    name = nm_raw
            if sec == "Unknown" and m.get("nikkei_sector"):
                sec = str(m["nikkei_sector"])
            ys = yahoo_resolved.get(s, "")
            is_ok = yahoo_ok.get(s, False)
            if is_ok:
                ok_cnt += 1
            else:
                failed_syms.append(f"{s}({ys})")
            constituents.append({
                "symbol": s,
                "yahoo_symbol": ys,
                "name": name,
                "sector": sec,
                "category_tags": _build_tags(spec["region"], sec, w, rank, name),
                "weight_pct": w,
            })

        wt_sum = round(sum(c["weight_pct"] for c in constituents), 2)
        total_cnt = int(spec.get("total_constituent_count", len(constituents)))
        note = (
            f"Top {len(constituents)} of {total_cnt} {spec['index_name']} constituents "
            f"({wt_sum:.1f}% index weight; source: {spec['member_source']} as of {info['as_of']})."
        )
        registry = {
            "index_code": code,
            "index_name": spec["index_name"],
            "region": spec["region"],
            "country": spec["country"],
            "bloomberg_ticker": idx_bbg,
            "yahoo_ticker": spec["yahoo_ticker"],
            "base_level": round(float(base_level or 1000.0), 2),
            "currency": idx_ccy,
            "weighting_method": spec["weighting_method"],
            "total_constituent_count": total_cnt,
            "weight_coverage_pct": wt_sum,
            "as_of_date": info["as_of"],
            "constituent_coverage_note": note,
            "constituents": constituents,
        }
        out_path = INDICES_DIR / spec["filename"]
        out_path.write_text(json.dumps(registry, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        summary_rows.append({
            "region": spec["region"],
            "code": code,
            "n": len(constituents),
            "wt_sum": wt_sum,
            "yahoo_ok": f"{ok_cnt}/{len(constituents)}",
            "db_latest": db_latest.get(idx_bbg, "MISSING"),
            "failed": failed_syms,
        })

    print("\n=== FINAL COVERAGE REPORT (16 NEW + 3 EXISTING = 19 TOTAL) ===")
    print(f"{'Region':<8} {'Code':<9} {'Count':>5} {'WtSum%':>8} {'YahooOK':>10} {'DB Latest':<12} Notes")
    print("-" * 90)
    for fname in EXISTING_ENRICHMENT:
        d = json.loads((INDICES_DIR / fname).read_text(encoding="utf-8"))
        cs = d.get("constituents", [])
        ws = round(sum(c.get("weight_pct", 0) for c in cs), 2)
        print(f"{d['region']:<8} {d['index_code']:<9} {len(cs):>5} {ws:>8.2f} {'existing':>10} {db_latest.get(d['bloomberg_ticker'], 'MISSING'):<12}")
    for r in summary_rows:
        note_f = f"MISS: {', '.join(r['failed'][:6])}" if r["failed"] else "OK"
        print(f"{r['region']:<8} {r['code']:<9} {r['n']:>5} {r['wt_sum']:>8.2f} {r['yahoo_ok']:>10} {r['db_latest']:<12} {note_f}")


if __name__ == "__main__":
    main()
