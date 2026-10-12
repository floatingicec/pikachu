import sys
sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0, ".")
import truststore
truststore.inject_into_ssl()
import urllib.request
import json
import datetime as dt
import pandas as pd
from sqlalchemy import text
from src.data import dao

print('=== STARTING LIVE MARKET INGESTION PIPELINE (UP TO TODAY: 2026-08-21) ===')

TICKER_MAP = {
    # FX Majors & Asian EM
    'EURUSD=X': 'EURUSD Curncy',
    'USDJPY=X': 'USDJPY Curncy',
    'USDKRW=X': 'USDKRW Curncy',
    'USDCNH=X': 'USDCNH Curncy',
    'GBPUSD=X': 'GBPUSD Curncy',
    'AUDUSD=X': 'AUDUSD Curncy',
    'USDCAD=X': 'USDCAD Curncy',
    'USDCHF=X': 'USDCHF Curncy',
    'USDHKD=X': 'USDHKD Curncy',
    'USDSGD=X': 'USDSGD Curncy',
    'USDTWD=X': 'USDTWD Curncy',
    'USDTHB=X': 'USDTHB Curncy',
    'USDINR=X': 'USDINR Curncy',
    'USDIDR=X': 'USDIDR Curncy',
    'USDPHP=X': 'USDPHP Curncy',
    'USDMYR=X': 'USDMYR Curncy',
    'EURJPY=X': 'EURJPY Curncy',
    'GBPJPY=X': 'GBPJPY Curncy',
    'AUDJPY=X': 'AUDJPY Curncy',
    'CADJPY=X': 'CADJPY Curncy',
    # Equities & Indices
    '^GSPC': 'SPX Index',
    '^NDX': 'NDX Index',
    '^N225': 'NKY Index',
    '^KS11': 'KOSPI Index',
    '^HSI': 'HSI Index',
    'DX-Y.NYB': 'DXY Index',
    # Rates Benchmarks
    '^TNX': 'USGG10YR Index',
    '^IRX': 'USGG3M Index',
    '^FVX': 'USGG5YR Index',
    # Commodities
    'GC=F': 'XAU Curncy',
    'CL=F': 'CL1 Comdty',
}

headers = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36'
}

def fetch_yahoo_series(ticker, lookback_months=6):
    url = f'https://query1.finance.yahoo.com/v8/finance/chart/{ticker}?interval=1d&range={lookback_months}mo'
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read().decode('utf-8'))
        res = data['chart']['result'][0]
        timestamps = res.get('timestamp', [])
        if not timestamps:
            return pd.DataFrame()
        quote = res['indicators']['quote'][0]
        df = pd.DataFrame({
            'trade_date': [dt.datetime.fromtimestamp(ts).date() for ts in timestamps],
            'open_price': quote.get('open', []),
            'high_price': quote.get('high', []),
            'low_price': quote.get('low', []),
            'close_price': quote.get('close', []),
            'volume': quote.get('volume', [0] * len(timestamps)),
        })
        return df.dropna(subset=['trade_date', 'close_price'])

adm = dao.admin._get_admin()
engine = adm._store._engine

all_rows = []
successful_symbols = 0

for yf_sym, bbg_sym in TICKER_MAP.items():
    try:
        df = fetch_yahoo_series(yf_sym, lookback_months=6)
        if df.empty:
            continue
        df['symbol'] = bbg_sym
        df['field'] = 'OHLC'
        df['dataset_version'] = 'v_live_2026_08_21'
        df['is_manual_override'] = 0
        df['volume'] = df['volume'].fillna(0).astype(int)
        df['open_price'] = df['open_price'].astype(float)
        df['high_price'] = df['high_price'].astype(float)
        df['low_price'] = df['low_price'].astype(float)
        df['close_price'] = df['close_price'].astype(float)
        all_rows.extend(df.to_dict('records'))
        successful_symbols += 1
        print(f'Fetched {yf_sym:<12} -> {bbg_sym:<18} ({len(df):>3} rows, latest: {df["trade_date"].max()})')
    except Exception as e:
        print(f'Fetch error for {yf_sym}: {e}')

print(f'\nTotal fetched rows ready for database insertion: {len(all_rows):,}')

with engine.connect() as conn:
    insert_sql = text('''
        INSERT INTO pikachu_v2.daily_prices 
        (symbol, field, trade_date, open_price, high_price, low_price, close_price, volume, dataset_version, is_manual_override)
        VALUES (:symbol, :field, :trade_date, :open_price, :high_price, :low_price, :close_price, :volume, :dataset_version, :is_manual_override)
        ON DUPLICATE KEY UPDATE 
            open_price = VALUES(open_price),
            high_price = VALUES(high_price),
            low_price = VALUES(low_price),
            close_price = VALUES(close_price),
            volume = VALUES(volume),
            dataset_version = VALUES(dataset_version)
    ''')
    
    # Execute batch insertion in chunks of 500
    for i in range(0, len(all_rows), 500):
        chunk = all_rows[i:i+500]
        conn.execute(insert_sql, chunk)
    
    conn.commit()
    
    # Check max trade_date after insertion
    res = conn.execute(text('''
        SELECT symbol, MAX(trade_date) as latest_date, COUNT(*) as cnt 
        FROM pikachu_v2.daily_prices 
        WHERE symbol IN ('EURUSD Curncy', 'USDJPY Curncy', 'USDKRW Curncy', 'USDCNH Curncy', 'SPX Index', 'USGG10YR Index')
        GROUP BY symbol
    ''')).fetchall()
    
    print('\n=== INGESTION VERIFICATION: LATEST DATES IN pikachu_v2.daily_prices ===')
    for r in res:
        print(f'Symbol: {r[0]:<20} | Latest Date: {r[1]} | Total Records: {r[2]:,}')
