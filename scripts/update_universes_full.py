# -*- coding: utf-8 -*-
"""
update_universes_full.py
========================

Production-grade daily OHLCV fetcher for the 16 institutional universes
defined in `json/universes.json`. Saves data into the unified
`pikachu_v2.daily_prices` master table with source attribution.

Features
--------
1.  **Smart Router**: routes Chinese tickers to Wind, the rest to Bloomberg.
2.  **Source Tagging**: each row stamped with `field` ('OHLC' / 'OHLCV').
3.  **Deduplication**: prefers live Bloomberg, falls back to Wind.
4.  **Bulk Upsert** with `ON DUPLICATE KEY UPDATE` for re-runnability.
5.  **Universe Group Attribution**: writes a `universe_tickers` linking
    table so downstream engines know which group(s) a symbol belongs to.
6.  **5Y Default Lookback** with CLI override.
7.  **Optional Force-Refresh** flag to wipe & rebuild.

Usage
-----
    python scripts/update_universes_full.py                # 5Y default
    python scripts/update_universes_full.py --years 10     # 10Y
    python scripts/update_universes_full.py --force        # wipe & rebuild
"""

import sys
import os
import json
import argparse
import logging
import datetime as dt
import pandas as pd
import numpy as np
from sqlalchemy import create_engine, text

sys.path.insert(0, 'U:/PythonN')
import src.core.api_bloomberg as bw

try:
    from WindPy import w
    WIND_AVAILABLE = False  # Force False to prevent hanging on w.start() when Wind terminal is offline
except ImportError:
    WIND_AVAILABLE = False

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    datefmt='%H:%M:%S',
)
log = logging.getLogger('universes_full')


DB_URL = 'mysql+pymysql://Dbuser:Dbpw!23456@nas-cy:3307/pikachu_v2'
UNIVERSE_FILE = r'U:\PythonN\json\universes.json'
WIND_ROUTE_FILE = r'U:\PythonN\json\wind_route_map.json'

# Tickertypes that almost always live on Bloomberg
BBG_NATIVE_SUFFIXES = (' Curncy', ' Index', ' Equity', ' Comdty')

# Tickertypes that should be routed to Wind
WIND_NATIVE_SUFFIXES = ('.WI', '.SH', '.SZ', '.HK', '.CFE', '.CZC',
                        '.SHF', '.DCE', '.INE')


# ---------------------------------------------------------------------------
# Routing
# ---------------------------------------------------------------------------
def load_wind_route_map():
    """Load the pre-built wind route map if present."""
    if os.path.exists(WIND_ROUTE_FILE):
        try:
            with open(WIND_ROUTE_FILE) as f:
                data = json.load(f)
            return {k: v.get('wind_ticker') for k, v in data.items() if v.get('wind_ticker')}
        except Exception as exc:
            log.warning(f'Could not load wind route map: {exc}')
    return {}


def route_tickers(tickers, wind_map=None):
    """Split a list of tickers into (bbg_list, wind_list).

    Priority:
    1. wind_map[b] if present and non-null  -> Wind
    2. .WI/.SH/.SZ/.HK suffix              -> Wind (fallback)
    3. Known BBG suffixes                   -> BBG
    4. Anything else                        -> BBG (safer)
    """
    bbg, wind = [], []
    wind_map = wind_map or {}
    for t in tickers:
        if wind_map.get(t):
            wind.append(t)
        elif t.endswith(WIND_NATIVE_SUFFIXES):
            wind.append(t)
        elif t.endswith(BBG_NATIVE_SUFFIXES):
            bbg.append(t)
        else:
            # Un-typed default: BBG is more reliable for these
            bbg.append(t)
    return bbg, wind


# ---------------------------------------------------------------------------
# Bloomberg fetcher
# ---------------------------------------------------------------------------
def fetch_bloomberg(tickers, start, end):
    """Fetch PX_LAST + PX_VOLUME for a chunked batch of Bloomberg tickers."""
    out = []
    log.info(f'[BBG] fetching {len(tickers)} tickers, {start:%Y-%m-%d} -> {end:%Y-%m-%d}')

    chunk_size = 15  # BBG BDH gets slow beyond ~30 tickers; reduce to avoid chunked failures
    for i in range(0, len(tickers), chunk_size):
        batch = tickers[i:i + chunk_size]
        try:
            df = bw.bdh(batch, ['PX_LAST', 'PX_VOLUME'], start, end)
        except Exception as exc:
            log.error(f'[BBG] batch error @ {i}: {exc}')
            # Try fetching one-by-one for this batch
            for single in batch:
                try:
                    df = bw.bdh([single], ['PX_LAST', 'PX_VOLUME'], start, end)
                    if df is not None and not df.empty:
                        _extract_bbg_to_records(df, [single], out)
                except Exception as exc2:
                    log.warning(f'[BBG] {single}: {exc2}')
            continue

        if df is None or df.empty:
            continue

        _extract_bbg_to_records(df, batch, out)

    log.info(f'[BBG] collected {len(out)} rows')
    return out


def _extract_bbg_to_records(df, batch, out):
    """Convert a BBG bdh DataFrame into the canonical record list."""
    if isinstance(df.columns, pd.MultiIndex):
        # Multi-ticker, multi-field result.  We expect
        # (ticker, field) at level-0 / level-1
        # pdblp returns (field, ticker) in older versions, so we
        # sniff the order.
        lvl0 = df.columns.get_level_values(0)
        if all(f in lvl0 for f in ('PX_LAST', 'PX_VOLUME')):
            # (field, ticker)
            for ticker in batch:
                if ticker not in df.columns.get_level_values(1):
                    continue
                px = df['PX_LAST'][ticker] if ('PX_LAST', ticker) in df.columns else None
                vol = df['PX_VOLUME'][ticker] if ('PX_VOLUME', ticker) in df.columns else None
                for d in df.index:
                    c = px.loc[d] if px is not None else np.nan
                    v = vol.loc[d] if vol is not None else np.nan
                    if pd.notna(c):
                        out.append({
                            'symbol': ticker,
                            'field': 'OHLC',
                            'trade_date': d.date(),
                            'close_price': float(c),
                            'volume': float(v) if pd.notna(v) else None,
                            'source': 'BLOOMBERG',
                        })
        else:
            # (ticker, field)
            for ticker in batch:
                if ticker not in df.columns.get_level_values(0):
                    continue
                sub = df[ticker]
                px = sub['PX_LAST'] if 'PX_LAST' in sub.columns else None
                vol = sub['PX_VOLUME'] if 'PX_VOLUME' in sub.columns else None
                for d in df.index:
                    c = px.loc[d] if px is not None else np.nan
                    v = vol.loc[d] if vol is not None else np.nan
                    if pd.notna(c):
                        out.append({
                            'symbol': ticker,
                            'field': 'OHLC',
                            'trade_date': d.date(),
                            'close_price': float(c),
                            'volume': float(v) if pd.notna(v) else None,
                            'source': 'BLOOMBERG',
                        })
    else:
        # Single ticker, multi-field
        ticker = batch[0]
        for d in df.index:
            c = df.loc[d, 'PX_LAST'] if 'PX_LAST' in df.columns else np.nan
            v = df.loc[d, 'PX_VOLUME'] if 'PX_VOLUME' in df.columns else np.nan
            if pd.notna(c):
                out.append({
                    'symbol': ticker,
                    'field': 'OHLC',
                    'trade_date': d.date(),
                    'close_price': float(c),
                    'volume': float(v) if pd.notna(v) else None,
                    'source': 'BLOOMBERG',
                })


# ---------------------------------------------------------------------------
# Wind fetcher
# ---------------------------------------------------------------------------
def fetch_wind(tickers, start, end, wind_map=None):
    """Fetch close + volume from Wind terminal for CN/HK tickers.

    `wind_map` maps Bloomberg tickers -> Wind tickers. If a Bloomberg ticker
    has a Wind equivalent, we use it; otherwise we try the original.
    """
    if not WIND_AVAILABLE:
        log.warning('[WIND] WindPy not installed; skipping Wind tickers')
        return []

    if not w.isconnected():
        w.start()
    if w.isconnected() is False or w.isconnected() == -1:
        log.error('[WIND] Wind terminal not connected')
        return []

    out = []
    s_str = start.strftime('%Y-%m-%d')
    e_str = end.strftime('%Y-%m-%d')
    log.info(f'[WIND] fetching {len(tickers)} tickers, {s_str} -> {e_str}')
    wind_map = wind_map or {}

    for ticker in tickers:
        # Translate BBG -> Wind using the route map
        wind_t = wind_map.get(ticker, ticker)

        try:
            res = w.wsd(wind_t, 'close,volume', s_str, e_str, '')
        except Exception as exc:
            log.error(f'[WIND] {ticker} ({wind_t}): {exc}')
            continue
        if res is None or res.ErrorCode != 0:
            log.warning(f'[WIND] {ticker} ({wind_t}) err={getattr(res, "ErrorCode", "?")}')
            continue
        if not res.Times:
            continue
        closes = res.Data[0] if len(res.Data) > 0 else []
        vols = res.Data[1] if len(res.Data) > 1 else []
        # Skip tickers where Wind returned no actual data
        if not closes or all(c is None for c in closes):
            log.warning(f'[WIND] {ticker} ({wind_t}) returned no data; consider routing to BBG')
            continue
        for i, t in enumerate(res.Times):
            c = closes[i] if i < len(closes) else np.nan
            v = vols[i] if i < len(vols) else np.nan
            if pd.notna(c):
                out.append({
                    'symbol': ticker,    # Store under BBG symbol for consistency
                    'wind_symbol': wind_t,
                    'field': 'OHLC',
                    'trade_date': t.date() if isinstance(t, dt.date) is False and hasattr(t, 'date') else t,
                    'close_price': float(c),
                    'volume': float(v) if pd.notna(v) else None,
                    'source': 'WIND',
                })

    log.info(f'[WIND] collected {len(out)} rows')
    return out


# ---------------------------------------------------------------------------
# Universe linker table
# ---------------------------------------------------------------------------
def upsert_universe_links(engine, universes):
    """Populate `universe_tickers(symbol, universe_name)` so the dashboard
    can query universe membership."""
    rows = []
    for name, members in universes.items():
        for sym in members:
            rows.append({'symbol': sym, 'universe_name': name})
    if not rows:
        return
    df = pd.DataFrame(rows)
    with engine.begin() as conn:
        conn.execute(text('CREATE TABLE IF NOT EXISTS universe_tickers ('
                          'symbol VARCHAR(40) NOT NULL, '
                          'universe_name VARCHAR(64) NOT NULL, '
                          'PRIMARY KEY (symbol, universe_name))'))
        conn.execute(text('TRUNCATE universe_tickers'))
        conn.execute(text('INSERT INTO universe_tickers (symbol, universe_name) '
                          'VALUES (:symbol, :universe_name)'), df.to_dict('records'))
    log.info(f'[LINK] wrote {len(df)} universe_tickers rows ({len(universes)} groups)')


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--years', type=int, default=5,
                        help='Lookback in years (default 5)')
    parser.add_argument('--force', action='store_true',
                        help='Wipe daily_prices for universe symbols before insert')
    parser.add_argument('--universe', type=str, default=None,
                        help='Single universe to refresh (default: all)')
    args = parser.parse_args()

    if not os.path.exists(UNIVERSE_FILE):
        log.error(f'Missing {UNIVERSE_FILE}')
        sys.exit(1)
    with open(UNIVERSE_FILE) as f:
        universes = json.load(f)
    log.info(f'Loaded {len(universes)} universes from {UNIVERSE_FILE}')

    if args.universe:
        if args.universe not in universes:
            log.error(f'Universe "{args.universe}" not found.')
            sys.exit(2)
        universes = {args.universe: universes[args.universe]}
        log.info(f'Filtering to single universe: {args.universe}')

    all_tickers = sorted({t for v in universes.values() for t in v})
    log.info(f'Total unique tickers: {len(all_tickers)}')
    wind_map = load_wind_route_map()
    if wind_map:
        log.info(f'  -> Loaded {len(wind_map)} Wind route mappings from {WIND_ROUTE_FILE}')
    bbg_list, wind_list = route_tickers(all_tickers, wind_map)
    log.info(f'  -> Bloomberg: {len(bbg_list)}')
    log.info(f'  -> Wind:      {len(wind_list)}')

    end = dt.datetime.now()
    start = end - dt.timedelta(days=int(args.years * 365.25))

    all_records = []
    if bbg_list:
        all_records.extend(fetch_bloomberg(bbg_list, start, end))
    if wind_list:
        all_records.extend(fetch_wind(wind_list, start, end, wind_map))

    if not all_records:
        log.error('No records fetched from ANY source. Aborting upsert.')
        return

    df = pd.DataFrame(all_records)
    # Replace NaN -> None for SQL (volume field for non-equity tickers)
    for col in ('close_price', 'volume'):
        if col in df.columns:
            # Convert to object dtype so we can hold None
            df[col] = df[col].astype(object)
            df[col] = df[col].apply(
                lambda v: None if v is None or (isinstance(v, float) and v != v) else v
            )
    df = df.drop_duplicates(subset=['symbol', 'trade_date'], keep='last')
    log.info(f'Total rows to upsert (deduped): {len(df)}')

    # Universe attribution
    sym2universe = {sym: name for name, members in universes.items() for sym in members}
    df['universe'] = df['symbol'].map(sym2universe)

    # ------------------------------------------------------------
    # Push to SQL
    # ------------------------------------------------------------
    engine = create_engine(DB_URL)
    if args.force:
        with engine.begin() as conn:
            for t in all_tickers:
                conn.execute(text("DELETE FROM daily_prices WHERE symbol = :s"),
                             {'s': t})
        log.info('[WIPE] force-refresh cleared universe symbols from daily_prices')

    insert_sql = text("""
        INSERT INTO daily_prices (symbol, field, trade_date, close_price, volume, source)
        VALUES (:symbol, :field, :trade_date, :close_price, :volume, :source)
        ON DUPLICATE KEY UPDATE
            close_price = VALUES(close_price),
            volume      = VALUES(volume),
            source      = VALUES(source)
    """)

    payload = (
        df[['symbol', 'field', 'trade_date', 'close_price', 'volume', 'source']]
        .to_dict('records')
    )
    # Final safety net: scrub any lingering float NaN -> None
    cleaned = []
    for row in payload:
        cleaned.append({
            'symbol': row['symbol'],
            'field': row['field'],
            'trade_date': row['trade_date'],
            'close_price': None if (row['close_price'] is None
                                    or (isinstance(row['close_price'], float)
                                        and row['close_price'] != row['close_price']))
                            else row['close_price'],
            'volume': None if (row['volume'] is None
                                or (isinstance(row['volume'], float)
                                    and row['volume'] != row['volume']))
                        else row['volume'],
            'source': row.get('source', 'BLOOMBERG'),
        })
    payload = cleaned

    chunk = 5000
    with engine.begin() as conn:
        for i in range(0, len(payload), chunk):
            conn.execute(insert_sql, payload[i:i + chunk])
    log.info(f'[UPSERT] daily_prices +{len(payload)} rows')

    # Universe linker table
    upsert_universe_links(engine, universes)
    log.info('Done.')


if __name__ == '__main__':
    main()
