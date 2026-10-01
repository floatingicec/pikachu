import concurrent.futures
import logging
import pandas as pd
from typing import List
from src.strategies.seasonality_scanner import SeasonalityScanner
from src.core.dao.registry import TickerRegistry
from src.data import dao, unified_dao

logger = logging.getLogger(__name__)

class ParallelScanner:
    def __init__(self, db_name='pikachu_v2', max_workers=4):
        self.db_name = db_name
        self.max_workers = max_workers
        self.registry = TickerRegistry()

    def run_all(self, tickers: List[str], window_days: int = 30) -> pd.DataFrame:
        # Circuit breaker: ensure DB is usable before spawning processes
        try:
            unified_dao.market.history(
                symbols=["SPX Index"], 
                start=pd.Timestamp.today() - pd.Timedelta(days=5), 
                end=pd.Timestamp.today(),
                fields=["close_price"]
            ).require_usable()
        except Exception as e:
            logger.error(f'Circuit breaker triggered: {e}')
            return pd.DataFrame()

        canonical_tickers = [self.registry.get_canonical(t) for t in tickers]
        results = []
        
        with concurrent.futures.ProcessPoolExecutor(max_workers=self.max_workers) as executor:
            future_to_ticker = {executor.submit(self._scan_single, t, window_days): t for t in canonical_tickers}
            for future in concurrent.futures.as_completed(future_to_ticker):
                ticker = future_to_ticker[future]
                try:
                    res = future.result()
                    if res is not None:
                        results.append(res)
                except Exception as e:
                    logger.error(f'Parallel scan failed for {ticker}: {e}')
        
        return pd.concat(results, ignore_index=True) if results else pd.DataFrame()

    def _scan_single(self, ticker: str, window_days: int) -> pd.DataFrame:
        scanner = SeasonalityScanner(db_name=self.db_name)
        return scanner.scan_ticker(ticker, window_days=window_days)
