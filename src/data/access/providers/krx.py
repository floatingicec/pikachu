import uuid
from datetime import datetime, timezone
import pandas as pd

from src.data.access.requests import HistoryRequest
from src.data.access.providers.base import (
    MarketDataProvider,
    ProviderBatch,
    ProviderHealth,
    ProviderResponseError,
    ProviderUnavailableError,
)

try:
    from pykrx import stock
    HAS_PYKRX = True
except ImportError:
    HAS_PYKRX = False

class KRXProvider:
    """Fetch raw KRX history via pykrx without quality or cache policy."""

    name = "krx"


    def _fetch_via_playwright(self, start_date: str, end_date: str, market: str) -> pd.DataFrame:
        from playwright.sync_api import sync_playwright
        import json
        
        responses = []
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(
                user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
                locale='ko-KR'
            )
            page = context.new_page()
            
            # The OTP request
            otp_req = page.request.post('http://data.krx.co.kr/comm/bldAttendant/getJsonData.cmd', 
                data={'bld': 'dbms/MDC/STAT/standard/INIT'},
                headers={'Referer': 'http://data.krx.co.kr/'}
            )
            
            # The specific market API mapping
            mkt_val = 'STK' if market.upper() == 'KOSPI' else 'KSQ'
            
            # We can request directly now using Playwright's fetch
            # Since playwright doesn't suffer the python ssl bug
            # Generate OTP for investor trading value
            otp_bld = page.request.post('http://data.krx.co.kr/comm/bldAttendant/getJsonData.cmd',
                data={'bld': 'dbms/MDC/STAT/standard/INIT'},
                headers={'Referer': 'http://data.krx.co.kr/'}
            )
            
            data_req = page.request.post('http://data.krx.co.kr/comm/bldAttendant/getJsonData.cmd',
                data={
                    'bld': 'dbms/MDC/STAT/standard/INIT',
                    'inqTpCd': '1', 
                    'trdVolVal': '2',
                    'askBid': '3',
                    'mktId': mkt_val,
                    'strtDd': start_date,
                    'endDd': end_date,
                    'detailView': '1',
                    'money': '1',
                    'csvxls_isNo': 'false'
                },
                headers={'Referer': 'http://data.krx.co.kr/contents/MDC/MDI/mdidi01000/MDIDI01004.cmd'}
            )
            
            try:
                responses.append(data_req.json())
            except Exception:
                pass
                
            browser.close()
            
        if responses and 'output' in responses[0]:
            return pd.DataFrame(responses[0]['output'])
        return pd.DataFrame()

    def fetch_history(self, request: HistoryRequest) -> ProviderBatch:
        if not isinstance(request, HistoryRequest):
            raise TypeError("request must be a HistoryRequest")
            
        if not HAS_PYKRX:
            raise ProviderUnavailableError("pykrx library is not installed")
            
        # The main use case is foreign flows.
        # We will assume a specific request field maps to the foreign net buy.
        # Request symbols like "KOSPI"
        
        start_str = request.start.strftime("%Y%m%d")
        end_str = request.end.strftime("%Y%m%d")
        
        try:

            dfs = []
            for symbol in request.symbols:
                df_raw = self._fetch_via_playwright(start_str, end_str, symbol)
                if df_raw.empty:
                    continue
                    
                date_col = 'TRD_DD' if 'TRD_DD' in df_raw.columns else df_raw.columns[0]
                
                # 'FORN_NETBID_TRDVAL' might be the field returned for Foreign net buy
                val_col_raw = 'FORN_NETBID_TRDVAL' if 'FORN_NETBID_TRDVAL' in df_raw.columns else '외국인합계'
                
                df_symbol = pd.DataFrame({
                    "trade_date": pd.to_datetime(df_raw[date_col].str.replace('/', '-')),
                    "symbol": symbol,
                })
                
                val_col = "foreign_net_flow" if "foreign_net_flow" in request.fields else "close_price"
                # Need to strip commas if it's a string
                if val_col_raw in df_raw.columns:
                    raw_vals = df_raw[val_col_raw].astype(str).str.replace(',', '')
                    df_symbol[val_col] = pd.to_numeric(raw_vals, errors="coerce")
                    
                dfs.append(df_symbol)
            
            if not dfs:
                raise ProviderResponseError("krx returned an empty or malformed response")
                
            response = pd.concat(dfs, ignore_index=True)
            
        except Exception as exc:
            raise ProviderResponseError(f"krx history request failed: {exc}") from exc
        finally:
            # Restore
            if 'old_session_init' in locals():
                requests.Session.__init__ = old_session_init

        return ProviderBatch(
            request_id=uuid.uuid4().hex,
            provider=self.name,
            request=request,
            frame=response,
            received_at=datetime.now(timezone.utc),
            provider_timestamp=None,
            symbol_map={symbol: symbol for symbol in request.symbols},
            raw_metadata={},
        )

    def health(self) -> ProviderHealth:
        return ProviderHealth(
            provider=self.name,
            available=HAS_PYKRX,
            checked_at=datetime.now(timezone.utc),
            message=None if HAS_PYKRX else "pykrx is not installed",
        )
