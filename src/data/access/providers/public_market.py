from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import io
import json
import logging
import subprocess
import threading
import time
from typing import Mapping
import urllib.parse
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

# curl exit codes representing DNS, connect, timeout, TLS handshake/peer-cert, or network failures.
# TLS verification stays strictly enabled (never pass -k/--insecure); instead fast-fail with a cooldown.
_TRANSIENT_CURL_EXIT_CODES = frozenset({6, 7, 28, 35, 56, 60})
_HOST_COOLDOWN_SECONDS = 300.0
_HOST_COOLDOWN_LOCK = threading.Lock()
_HOST_UNAVAILABLE_UNTIL: dict[str, float] = {}


def _is_host_in_cooldown(host_key: str) -> bool:
    now = time.monotonic()
    with _HOST_COOLDOWN_LOCK:
        until = _HOST_UNAVAILABLE_UNTIL.get(host_key, 0.0)
        if until > now:
            return True
        if host_key in _HOST_UNAVAILABLE_UNTIL:
            _HOST_UNAVAILABLE_UNTIL.pop(host_key, None)
        return False


def _mark_host_unavailable(host_key: str, reason: str, cooldown_seconds: float = _HOST_COOLDOWN_SECONDS) -> None:
    now = time.monotonic()
    should_warn = False
    with _HOST_COOLDOWN_LOCK:
        prev = _HOST_UNAVAILABLE_UNTIL.get(host_key, 0.0)
        if prev <= now:
            should_warn = True
        _HOST_UNAVAILABLE_UNTIL[host_key] = now + max(1.0, float(cooldown_seconds))
    if should_warn:
        logger.warning(
            'Public market host %s unavailable (%s); skipping requests for %.0fs.',
            host_key,
            reason,
            cooldown_seconds,
        )


def _reset_host_cooldowns() -> None:
    """Clear negative-cache cooldowns (primarily for tests)."""
    with _HOST_COOLDOWN_LOCK:
        _HOST_UNAVAILABLE_UNTIL.clear()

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
    'US0003M INDEX': 'SOFR',
    'USSW10 CURNCY': 'DGS10',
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
    'CPI': 'CPIAUCSL',
    'CPI YOY INDEX': 'CPIAUCSL',
    'CPIAUCSL': 'CPIAUCSL',
    'CORECPI': 'CPILFESL',
    'CPILFESL': 'CPILFESL',
    'USGDP INDEX': 'GDP',
    'USURTOT INDEX': 'UNRATE',
    'DFF': 'DFF',
    'FEDFUNDS': 'DFF',
    'GVSK10YR INDEX': 'IRLTLT01KRM156N',
    'GVSK10YR': 'IRLTLT01KRM156N',
    'KTB10Y': 'IRLTLT01KRM156N',
    'KTB 10Y': 'IRLTLT01KRM156N',
    'CTKRW10 CURNCY': 'IRLTLT01KRM156N',
    'CTKRW10': 'IRLTLT01KRM156N',
}

CFTC_COT_MAP = {
    'IMM0EN NCNG INDEX': ('099741', 'net_long'),
    'IMM0EN NCGS INDEX': ('099741', 'net_short'),
    'IMM0EN TOTI INDEX': ('099741', 'oi'),
    'IMM0JY NCNG INDEX': ('097741', 'net_long'),
    'IMM0JY NCGS INDEX': ('097741', 'net_short'),
    'IMM0JY TOTI INDEX': ('097741', 'oi'),
    'IMM0BP NCNG INDEX': ('096742', 'net_long'),
    'IMM0BP NCGS INDEX': ('096742', 'net_short'),
    'IMM0BP TOTI INDEX': ('096742', 'oi'),
    'IMM0AD NCNG INDEX': ('232741', 'net_long'),
    'IMM0AD NCGS INDEX': ('232741', 'net_short'),
    'IMM0AD TOTI INDEX': ('232741', 'oi'),
    'IMM0CD NCNG INDEX': ('090741', 'net_long'),
    'IMM0CD NCGS INDEX': ('090741', 'net_short'),
    'IMM0CD TOTI INDEX': ('090741', 'oi'),
    'IMM0SF NCNG INDEX': ('092741', 'net_long'),
    'IMM0SF NCGS INDEX': ('092741', 'net_short'),
    'IMM0SF TOTI INDEX': ('092741', 'oi'),
    'IMM0NE NCNG INDEX': ('112741', 'net_long'),
    'IMM0NE NCGS INDEX': ('112741', 'net_short'),
    'IMM0NE TOTI INDEX': ('112741', 'oi'),
    'IMM0MP NCNG INDEX': ('095741', 'net_long'),
    'IMM0MP NCGS INDEX': ('095741', 'net_short'),
    'IMM0MP TOTI INDEX': ('095741', 'oi'),
    'CFTCGCNL INDEX': ('088691', 'net_long'),
    'CFTCSINL INDEX': ('084691', 'net_long'),
    'CFTCCLNL INDEX': ('067651', 'net_long'),
    'CFTCHGNL INDEX': ('085692', 'net_long'),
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
    'XAU CURNCY': 'GC=F',
    'GC1 COMDTY': 'GC=F',
    'SI1 COMDTY': 'SI=F',
    'HG1 COMDTY': 'HG=F',
    'GOLD': 'GC=F',
    'XAU': 'GC=F',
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

# Explicit multiplicative unit conversions so Yahoo quotes match canonical Bloomberg scale.
YAHOO_UNIT_SCALE_MAP: dict[str, float] = {
    # Yahoo HG=F quotes COMEX Copper in USD/lb (~5.50); Bloomberg HG1 Comdty quotes US cents/lb (~550.00).
    'HG1 COMDTY': 100.0,
}


def _fetch_cftc_cot_series(contract_code: str, metric: str, start_str: str, end_str: str) -> pd.DataFrame:
    """Fetch weekly CFTC Commitment of Traders series from CFTC Socrata API and forward-fill to business days."""
    if _is_host_in_cooldown('cftc'):
        logger.debug('Skipping CFTC COT fetch %s/%s during host cooldown', contract_code, metric)
        return pd.DataFrame()
    try:
        start_dt = pd.Timestamp(start_str)
        end_dt = pd.Timestamp(end_str)
        fetch_start = (start_dt - pd.Timedelta(days=30)).strftime('%Y-%m-%d')
        where_clause = (
            f"cftc_contract_market_code='{contract_code}' "
            f"AND report_date_as_yyyy_mm_dd >= '{fetch_start}' "
            f"AND report_date_as_yyyy_mm_dd <= '{end_dt.strftime('%Y-%m-%d')}T23:59:59'"
        )
        url = (
            "https://publicreporting.cftc.gov/resource/6dca-aqww.json?"
            f"$where={urllib.parse.quote(where_clause)}"
            "&$order=report_date_as_yyyy_mm_dd%20ASC"
            "&$limit=2000"
        )
        proc = subprocess.run(
            ['curl.exe', '-sS', '--connect-timeout', '3', '--max-time', '6', url],
            capture_output=True,
            text=True,
            check=True,
            timeout=8,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
        )
        if not proc.stdout:
            return pd.DataFrame()
        records = json.loads(proc.stdout)
        if not isinstance(records, list) or not records:
            return pd.DataFrame()

        obs = {}
        for r in records:
            dt_raw = str(r.get('report_date_as_yyyy_mm_dd', ''))[:10]
            if not dt_raw:
                continue
            try:
                if metric == 'net_long':
                    val = float(r.get('noncomm_positions_long_all', 0)) - float(r.get('noncomm_positions_short_all', 0))
                elif metric == 'net_short':
                    val = float(r.get('noncomm_positions_short_all', 0))
                else:
                    val = float(r.get('open_interest_all', 0))
                obs[pd.Timestamp(dt_raw)] = val
            except (TypeError, ValueError):
                continue

        if not obs:
            return pd.DataFrame()

        series = pd.Series(obs).sort_index()
        bdates = pd.bdate_range(min(series.index.min(), start_dt), end_dt)
        aligned = series.reindex(series.index.union(bdates)).sort_index().ffill().bfill().reindex(bdates)
        aligned = aligned.loc[(aligned.index >= start_dt) & (aligned.index <= end_dt)].dropna()
        if aligned.empty:
            return pd.DataFrame()
        return pd.DataFrame({
            'date_str': [d.strftime('%Y-%m-%d') for d in aligned.index],
            'value': aligned.values.astype(float),
        })
    except subprocess.CalledProcessError as exc:
        if exc.returncode in _TRANSIENT_CURL_EXIT_CODES:
            _mark_host_unavailable('cftc', f'curl exit {exc.returncode}')
        else:
            logger.warning('Failed to fetch CFTC COT series %s/%s: %s', contract_code, metric, exc)
        return pd.DataFrame()
    except (subprocess.TimeoutExpired, OSError) as exc:
        _mark_host_unavailable('cftc', str(exc))
        return pd.DataFrame()
    except Exception as exc:
        logger.warning('Failed to fetch CFTC COT series %s/%s: %s', contract_code, metric, exc)
        return pd.DataFrame()


def _fetch_fred_csv(fred_id: str) -> pd.DataFrame:
    if _is_host_in_cooldown('fred'):
        logger.debug('Skipping FRED fetch %s during host cooldown', fred_id)
        return pd.DataFrame()
    url = f'https://fred.stlouisfed.org/graph/fredgraph.csv?id={fred_id}'
    try:
        proc = subprocess.run(
            ['curl.exe', '-sS', '--connect-timeout', '3', '--max-time', '6', url],
            capture_output=True,
            text=True,
            check=True,
            timeout=8,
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
    except subprocess.CalledProcessError as exc:
        if exc.returncode in _TRANSIENT_CURL_EXIT_CODES:
            _mark_host_unavailable('fred', f'curl exit {exc.returncode}')
        else:
            logger.warning('Failed to fetch FRED series %s: %s', fred_id, exc)
        return pd.DataFrame()
    except (subprocess.TimeoutExpired, OSError) as exc:
        _mark_host_unavailable('fred', str(exc))
        return pd.DataFrame()
    except Exception as exc:
        logger.warning('Failed to fetch FRED series %s: %s', fred_id, exc)
        return pd.DataFrame()

def _fetch_yahoo_chart(symbol_yf: str, start: object = None, end: object = None) -> pd.DataFrame:
    if _is_host_in_cooldown('yahoo'):
        logger.debug('Skipping Yahoo chart fetch %s during host cooldown', symbol_yf)
        return pd.DataFrame()
    symbol_enc = urllib.parse.quote(symbol_yf)
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol_enc}?interval=1d&range=3mo"

    try:
        proc = subprocess.run(
            ['curl.exe', '-sS', '-A', 'Mozilla/5.0', '--connect-timeout', '2', '--max-time', '3', url],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
        )
        if proc.returncode in _TRANSIENT_CURL_EXIT_CODES:
            _mark_host_unavailable('yahoo', f'curl exit {proc.returncode}')
            return pd.DataFrame()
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
    except (subprocess.TimeoutExpired, OSError) as exc:
        _mark_host_unavailable('yahoo', str(exc))
        return pd.DataFrame()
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
            message='Public market provider (FRED, CFTC & Yahoo) ready',
        )

    def fetch_history(self, request: HistoryRequest) -> ProviderBatch:
        now = datetime.now(timezone.utc)
        rows: list[dict] = []
        symbol_map: dict[str, str] = {}

        start_str = request.start.isoformat() if hasattr(request.start, 'isoformat') else str(request.start)
        end_str = request.end.isoformat() if hasattr(request.end, 'isoformat') else str(request.end)

        def _fetch_single_symbol(raw_sym: str) -> tuple[str, str | None, list[dict]]:
            clean_sym = str(raw_sym).strip().upper()

            if clean_sym in CFTC_COT_MAP:
                contract_code, metric = CFTC_COT_MAP[clean_sym]
                df_cftc = _fetch_cftc_cot_series(contract_code, metric, start_str, end_str)
                if not df_cftc.empty:
                    sym_rows = []
                    for _, r in df_cftc.iterrows():
                        val = float(r['value'])
                        sym_rows.append({
                            'symbol': raw_sym,
                            'trade_date': str(r['date_str']),
                            'open_price': val,
                            'high_price': val,
                            'low_price': val,
                            'close_price': val,
                            'volume': 1000.0,
                            'value': val,
                            'net_position': val,
                        })
                    return raw_sym, f'cftc:{contract_code}:{metric}', sym_rows
                return raw_sym, None, []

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
                    unit_scale = YAHOO_UNIT_SCALE_MAP.get(clean_sym, 1.0)
                    sym_rows = []
                    for _, r in sub.iterrows():
                        c_val = float(r['close']) * unit_scale
                        sym_rows.append({
                            'symbol': raw_sym,
                            'trade_date': r['date_str'],
                            'open_price': float(r['open']) * unit_scale,
                            'high_price': float(r['high']) * unit_scale,
                            'low_price': float(r['low']) * unit_scale,
                            'close_price': c_val,
                            'volume': float(r['volume']),
                            'value': c_val,
                            'net_position': c_val,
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
                            'value': val,
                            'net_position': val,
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
            raw_metadata={'source': 'FRED_CFTC_Yahoo_Public_Real_Market_Data'},
        )
