from concurrent.futures import ThreadPoolExecutor, as_completed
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
    'HSI INDEX': '^HSI',
    'HSI': '^HSI',
    '^HSI': '^HSI',
    'HANG SENG INDEX': '^HSI',
    'HANG SENG': '^HSI',
    'HSTECH INDEX': '^HSTECH',
    'HSTECH': '^HSTECH',
    'HSCEI INDEX': '^HSCE',
    'HSCEI': '^HSCE',
    'KOSPI INDEX': '^KS11',
    'KOSPI': '^KS11',
    '^KS11': '^KS11',
    'KOSPI2 INDEX': '^KS200',
    'KOSPI 200': '^KS200',
    'KOSPI200': '^KS200',
    '^KS200': '^KS200',
    'KOSDAQ INDEX': '^KQ11',
    'KOSDAQ': '^KQ11',
    '^KQ11': '^KQ11',
    'TWSE INDEX': '^TWII',
    'TWSE': '^TWII',
    '^TWII': '^TWII',
    'NKY INDEX': '^N225',
    'NIKKEI': '^N225',
    '^N225': '^N225',
    '000300 INDEX': '000300.SS',
    'CSI300 INDEX': '000300.SS',
    '000001 INDEX': '000001.SS',
    'SHCOMP INDEX': '000001.SS',
    'SPX INDEX': '^GSPC',
    'SPX': '^GSPC',
    '^GSPC': '^GSPC',
    'NDX INDEX': '^NDX',
    'NDX': '^NDX',
    '^NDX': '^NDX',
}

def _fetch_fred_csv(fred_id: str) -> pd.DataFrame:
    url = f'https://fred.stlouisfed.org/graph/fredgraph.csv?id={fred_id}'
    try:
        proc = subprocess.run(
            ['curl.exe', '-s', '--max-time', '15', url],
            capture_output=True,
            text=True,
            check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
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
    import urllib.parse
    symbol_enc = urllib.parse.quote(symbol_yf)
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol_enc}?interval=1d&range=3mo"

    try:
        proc = subprocess.run(
            ['curl.exe', '-s', '-A', 'Mozilla/5.0', '--max-time', '3', url],
            capture_output=True,
            text=True,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
        )
        if not proc.stdout:
            return pd.DataFrame()
        data = json.loads(proc.stdout)
        chart_res = data.get('chart', {}).get('result')
        if not chart_res:
            return pd.DataFrame()
        res = chart_res[0]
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

def _resolve_yahoo_ticker(symbol: str) -> str | None:
    sym = symbol.strip().upper()
    if sym in YAHOO_TICKER_MAP:
        return YAHOO_TICKER_MAP[sym]

    parts = sym.split()
    if len(parts) >= 2:
        code, exchange = parts[0], parts[1]
        if exchange == "HK":
            return f"{code.zfill(4)}.HK"
        elif exchange == "KS":
            return f"{code.zfill(6)}.KS"
        elif exchange == "KQ":
            return f"{code.zfill(6)}.KQ"
        elif exchange in ("CH", "C1", "C2", "CS", "SH", "SZ"):
            if code.startswith("6") or code.startswith("9") or code.startswith("688"):
                return f"{code}.SS"
            else:
                return f"{code}.SZ"
        elif exchange == "US":
            return code
        elif exchange == "TT":
            return f"{code}.TW"
        elif exchange == "JP":
            return f"{code}.T"

    base = parts[0] if parts else sym
    if base in YAHOO_TICKER_MAP:
        return YAHOO_TICKER_MAP[base]
    return None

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

        def _fetch_single_symbol(raw_sym: str) -> tuple[str, str | None, list[dict]]:
            clean_sym = str(raw_sym).strip().upper()
            yf_ticker = _resolve_yahoo_ticker(clean_sym)
            if yf_ticker:
                df_yf = _fetch_yahoo_chart(yf_ticker, start=request.start, end=request.end)
                if not df_yf.empty:
                    df_yf['date_str'] = df_yf['date'].astype(str)
                    mask = (df_yf['date_str'] >= start_str) & (df_yf['date_str'] <= end_str)
                    sub = df_yf.loc[mask]
                    if sub.empty:
                        # LEAK REMEDIATION: Return empty and allow coordinator to handle as UNAVAILABLE
                        return raw_sym, None, []
                    sym_rows = []
                    for _, r in sub.iterrows():
                        sym_rows.append({
                            'symbol': raw_sym,
                            'trade_date': r['date_str'],
                            'open_price': float(r['open']),
                            'high_price': float(r['high']),
                            'low_price': float(r['low']),
                            'close_price': float(r['close']),
                            'volume': float(r['volume']),
                        })
                    return raw_sym, f'yahoo:{yf_ticker}', sym_rows

            fred_id = FRED_TICKER_MAP.get(clean_sym)
            if not fred_id:
                base_sym = clean_sym.split()[0]
                fred_id = FRED_TICKER_MAP.get(base_sym)

            if fred_id:
                df_fred = _fetch_fred_csv(fred_id)
                if not df_fred.empty:
                    df_fred['date_str'] = df_fred['date'].astype(str)
                    mask = (df_fred['date_str'] >= start_str) & (df_fred['date_str'] <= end_str)
                    sub = df_fred.loc[mask]
                    if sub.empty:
                        # LEAK REMEDIATION: Return empty and allow coordinator to handle as UNAVAILABLE
                        return raw_sym, None, []
                    sym_rows = []
                    for _, r in sub.iterrows():
                        val = float(r['value'])
                        sym_rows.append({
                            'symbol': raw_sym,
                            'trade_date': r['date_str'],
                            'open_price': val,
                            'high_price': val,
                            'low_price': val,
                            'close_price': val,
                            'volume': 1000.0,
                        })
                    return raw_sym, f'fred:{fred_id}', sym_rows

            return raw_sym, None, []

        max_w = min(16, max(1, len(request.symbols)))
        with ThreadPoolExecutor(max_workers=max_w) as executor:
            future_to_sym = {executor.submit(_fetch_single_symbol, s): s for s in request.symbols}
            for fut in as_completed(future_to_sym):
                try:
                    s, mapped_source, s_rows = fut.result()
                    if mapped_source:
                        symbol_map[s] = mapped_source
                    rows.extend(s_rows)
                except Exception as exc:
                    logger.warning("Error fetching symbol in worker: %s", exc)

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
