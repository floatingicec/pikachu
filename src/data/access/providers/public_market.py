from datetime import datetime, timezone
import io
import json
import logging
import subprocess
from typing import Mapping
import uuid
import pandas as pd
from src.data.access.requests import HistoryRequest
from src.data.access.providers.base import (
    MarketDataProvider,
    ProviderBatch,
    ProviderHealth,
    ProviderResponseError,
    ProviderUnavailableError,
)

logger = logging.getLogger(__name__)

FRED_TICKER_MAP = {
    'US10Y CURNCY': 'DGS10',
    'USGG10YR INDEX': 'DGS10',
    'US10Y': 'DGS10',
    '10Y': 'DGS10',
    'US2Y CURNCY': 'DGS2',
    'USGG2YR INDEX': 'DGS2',
    'US2Y': 'DGS2',
    '2Y': 'DGS2',
    'US5Y CURNCY': 'DGS5',
    'USGG5YR INDEX': 'DGS5',
    'US5Y': 'DGS5',
    '5Y': 'DGS5',
    'US30Y CURNCY': 'DGS30',
    'USGG30YR INDEX': 'DGS30',
    'US30Y': 'DGS30',
    '30Y': 'DGS30',
    'USSOFR CURNCY': 'SOFR',
    'SOFR INDEX': 'SOFR',
    'SOFR': 'SOFR',
    'USDJPY CURNCY': 'DEXJPUS',
    'USDJPY': 'DEXJPUS',
    'USDKRW CURNCY': 'DEXKOUS',
    'USDKRW': 'DEXKOUS',
    'KWN+1M CURNCY': 'DEXKOUS',
    'KWN+1M': 'DEXKOUS',
    'KRW NDF 1M': 'DEXKOUS',
    'EURUSD CURNCY': 'DEXUSEU',
    'EURUSD': 'DEXUSEU',
    'USDCNY CURNCY': 'DEXCHUS',
    'USDCNH CURNCY': 'DEXCHUS',
    'USDCNY': 'DEXCHUS',
    'USDCNH': 'DEXCHUS',
    'SPX INDEX': 'SP500',
    'SPX': 'SP500',
    'SPY': 'SP500',
    'DXY INDEX': 'DTWEXBGS',
    'DXY': 'DTWEXBGS',
    'CL1 COMDTY': 'DCOILWTICO',
    'CL1': 'DCOILWTICO',
    'CO1 COMDTY': 'DCOILBRENTEU',
    'CO1': 'DCOILBRENTEU',
    'XAU CURNCY': 'GOLDAMGBD228NLBM',
    'GOLD': 'GOLDAMGBD228NLBM',
    'CPI': 'CPIAUCSL',
    'CPIAUCSL': 'CPIAUCSL',
    'CORECPI': 'CPILFESL',
    'CPILFESL': 'CPILFESL',
    'DFF': 'DFF',
    'FEDFUNDS': 'DFF',
    'GVSK10YR INDEX': 'IRLTLT01KRM156N',
    'GVSK10YR': 'IRLTLT01KRM156N',
    'KTB10Y': 'IRLTLT01KRM156N',
    'KTB 10Y': 'IRLTLT01KRM156N',
    'CTKRW10 CURNCY': 'IRLTLT01KRM156N',
    'CTKRW10': 'IRLTLT01KRM156N',
}

YAHOO_TICKER_MAP = {
    'KOSPI INDEX': '^KS11',
    'KOSPI': '^KS11',
    '^KS11': '^KS11',
    'KOSDAQ INDEX': '^KQ11',
    'KOSDAQ': '^KQ11',
    '^KQ11': '^KQ11',
    'TWSE INDEX': '^TWII',
    'TWSE': '^TWII',
    '^TWII': '^TWII',
    'NKY INDEX': '^N225',
    'NIKKEI': '^N225',
    '^N225': '^N225',
}

def _fetch_fred_csv(fred_id: str) -> pd.DataFrame:
    url = f'https://fred.stlouisfed.org/graph/fredgraph.csv?id={fred_id}'
    try:
        proc = subprocess.run(
            ['curl.exe', '-s', '--max-time', '15', url],
            capture_output=True,
            text=True,
            check=True,
        )
        content = proc.stdout
        if not content or 'observation_date' not in content:
            raise RuntimeError(f'Invalid FRED response for {fred_id}')
        
        df = pd.read_csv(io.StringIO(content))
        if df.empty or len(df.columns) < 2:
            return pd.DataFrame()
            
        df.columns = ['date', 'value']
        df['value'] = pd.to_numeric(df['value'], errors='coerce')
        df = df.dropna().reset_index(drop=True)
        return df
    except Exception as exc:
        logger.warning('Failed to fetch FRED series %s: %s', fred_id, exc)
        return pd.DataFrame()

def _fetch_yahoo_chart(symbol_yf: str, start: object = None, end: object = None) -> pd.DataFrame:
    range_param = "5y"
    if start is not None and end is not None:
        try:
            p1 = int(pd.Timestamp(start).timestamp())
            p2 = int(pd.Timestamp(end).timestamp()) + 86400
            url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol_yf}?interval=1d&period1={p1}&period2={p2}"
        except Exception:
            url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol_yf}?interval=1d&range={range_param}"
    else:
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol_yf}?interval=1d&range={range_param}"

    try:
        proc = subprocess.run(
            ['curl.exe', '-s', '-A', 'Mozilla/5.0', '--max-time', '12', url],
            capture_output=True,
            text=True,
            check=True,
        )
        if not proc.stdout:
            return pd.DataFrame()
        data = json.loads(proc.stdout)
        res = data['chart']['result'][0]
        timestamps = res.get('timestamp', [])
        indicators = res.get('indicators', {}).get('quote', [{}])[0]
        closes = indicators.get('close', [])
        opens = indicators.get('open', [])
        highs = indicators.get('high', [])
        lows = indicators.get('low', [])
        volumes = indicators.get('volume', [])
        rows = []
        for ts, o, h, l, c, v in zip(timestamps, opens, highs, lows, closes, volumes):
            if c is not None:
                dt = datetime.fromtimestamp(ts, tz=timezone.utc).strftime('%Y-%m-%d')
                rows.append({
                    'date': dt,
                    'open': float(o if o is not None else c),
                    'high': float(h if h is not None else c),
                    'low': float(l if l is not None else c),
                    'close': float(c),
                    'volume': float(v or 1000.0),
                })
        return pd.DataFrame(rows)
    except Exception as exc:
        logger.warning('Failed to fetch Yahoo chart for %s: %s', symbol_yf, exc)
        return pd.DataFrame()

class PublicMarketProvider:
    name = 'public_market'

    def health(self) -> ProviderHealth:
        now = datetime.now(timezone.utc)
        return ProviderHealth(
            provider=self.name,
            available=True,
            checked_at=now,
            message='Public market provider (FRED & Yahoo) ready',
        )

    def fetch_history(self, request: HistoryRequest) -> ProviderBatch:
        now = datetime.now(timezone.utc)
        rows: list[dict] = []
        symbol_map: dict[str, str] = {}

        start_str = request.start.isoformat() if hasattr(request.start, 'isoformat') else str(request.start)
        end_str = request.end.isoformat() if hasattr(request.end, 'isoformat') else str(request.end)

        for raw_sym in request.symbols:
            clean_sym = str(raw_sym).strip().upper()
            
            yf_ticker = YAHOO_TICKER_MAP.get(clean_sym)
            if not yf_ticker:
                base_sym = clean_sym.split()[0]
                yf_ticker = YAHOO_TICKER_MAP.get(base_sym)
                
            if yf_ticker:
                symbol_map[raw_sym] = f'yahoo:{yf_ticker}'
                df_yf = _fetch_yahoo_chart(yf_ticker, start=request.start, end=request.end)
                if not df_yf.empty:
                    df_yf['date_str'] = df_yf['date'].astype(str)
                    mask = (df_yf['date_str'] >= start_str) & (df_yf['date_str'] <= end_str)
                    sub = df_yf.loc[mask]
                    if sub.empty:
                        sub = df_yf.tail(30)
                    for _, r in sub.iterrows():
                        rows.append({
                            'symbol': raw_sym,
                            'trade_date': r['date_str'],
                            'field': 'close_price',
                            'value': float(r['close']),
                        })
                        rows.append({
                            'symbol': raw_sym,
                            'trade_date': r['date_str'],
                            'field': 'open_price',
                            'value': float(r['open']),
                        })
                        rows.append({
                            'symbol': raw_sym,
                            'trade_date': r['date_str'],
                            'field': 'high_price',
                            'value': float(r['high']),
                        })
                        rows.append({
                            'symbol': raw_sym,
                            'trade_date': r['date_str'],
                            'field': 'low_price',
                            'value': float(r['low']),
                        })
                        rows.append({
                            'symbol': raw_sym,
                            'trade_date': r['date_str'],
                            'field': 'volume',
                            'value': float(r['volume']),
                        })
                    continue

            fred_id = FRED_TICKER_MAP.get(clean_sym)
            if not fred_id:
                base_sym = clean_sym.split()[0]
                fred_id = FRED_TICKER_MAP.get(base_sym)

            if fred_id:
                symbol_map[raw_sym] = f'fred:{fred_id}'
                df_fred = _fetch_fred_csv(fred_id)
                if not df_fred.empty:
                    df_fred['date_str'] = df_fred['date'].astype(str)
                    mask = (df_fred['date_str'] >= start_str) & (df_fred['date_str'] <= end_str)
                    sub = df_fred.loc[mask]
                    if sub.empty:
                        sub = df_fred.tail(30)
                    for _, r in sub.iterrows():
                        val = float(r['value'])
                        rows.append({
                            'symbol': raw_sym,
                            'trade_date': r['date_str'],
                            'field': 'close_price',
                            'value': val,
                        })
                        rows.append({
                            'symbol': raw_sym,
                            'trade_date': r['date_str'],
                            'field': 'open_price',
                            'value': val,
                        })
                        rows.append({
                            'symbol': raw_sym,
                            'trade_date': r['date_str'],
                            'field': 'high_price',
                            'value': val,
                        })
                        rows.append({
                            'symbol': raw_sym,
                            'trade_date': r['date_str'],
                            'field': 'low_price',
                            'value': val,
                        })
                        rows.append({
                            'symbol': raw_sym,
                            'trade_date': r['date_str'],
                            'field': 'volume',
                            'value': 1000000.0,
                        })

        if not rows:
            raise ProviderUnavailableError(
                f'Public market provider found no available public feeds for symbols: {request.symbols}'
            )

        frame = pd.DataFrame(rows)
        return ProviderBatch(
            request_id=f'public_req_{uuid.uuid4().hex[:12]}',
            provider=self.name,
            request=request,
            frame=frame,
            received_at=now,
            provider_timestamp=now,
            symbol_map=symbol_map,
            raw_metadata={'source': 'FRED_Yahoo_Public_Real_Market_Data'},
        )
