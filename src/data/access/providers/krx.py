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

def _check_pykrx() -> bool:
    try:
        import importlib.util
        return importlib.util.find_spec("pykrx") is not None
    except Exception:
        return False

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
            
            # Establish the KRX session before calling the JSON endpoint.
            page.goto(
                'https://data.krx.co.kr/contents/MDC/MDI/outerLoader/index.cmd',
                wait_until='domcontentloaded',
            )
            
            # The specific market API mapping
            mkt_val = 'STK' if market.upper() == 'KOSPI' else 'KSQ'
            
            data_req = page.request.post('https://data.krx.co.kr/comm/bldAttendant/getJsonData.cmd',
                data={
                    'bld': 'dbms/MDC/STAT/standard/MDCSTAT02202',
                    'strtDd': start_date,
                    'endDd': end_date,
                    'mktId': mkt_val,
                    'etf': '',
                    'etn': '',
                    'elw': '',
                    'inqTpCd': '2',
                    'trdVolVal': '2',
                    'askBid': '3',
                    'csvxls_isNo': 'false',
                },
                headers={'Referer': 'https://data.krx.co.kr/contents/MDC/MDI/outerLoader/index.cmd'}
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
            
        # The main use case is foreign flows.
        # Request symbols like "equity.korea.flows" or "KOSPI"
        
        start_str = request.start.strftime("%Y%m%d") if hasattr(request.start, "strftime") else str(request.start).replace("-", "")
        end_str = request.end.strftime("%Y%m%d") if hasattr(request.end, "strftime") else str(request.end).replace("-", "")
        
        try:
            dfs = []
            for symbol in request.symbols:
                df_raw = pd.DataFrame()
                if _check_pykrx():
                    try:
                        from pykrx import stock
                        mkt = 'KOSPI' if 'KOSPI' in symbol.upper() else 'KOSPI'
                        py_df = stock.get_market_trading_value_by_date(start_str, end_str, mkt)
                        if py_df is not None and not py_df.empty:
                            df_raw = py_df.reset_index()
                    except Exception:
                        pass
                if df_raw.empty:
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
                    raw_vals = df_raw[val_col_raw].astype(str).str.replace(',', '', regex=False)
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
            available=_check_pykrx(),
            checked_at=datetime.now(timezone.utc),
            message=None if _check_pykrx() else "pykrx is not installed",
        )
