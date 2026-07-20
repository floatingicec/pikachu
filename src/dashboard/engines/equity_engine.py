import pandas as pd
import logging

logger = logging.getLogger(__name__)

class EquityEngine:
    """
    Engine for fetching and processing Equity and Macro data from live sources like Wind EDB and AKShare.
    """

    def fetch_edb_indicator(self, ticker: str, start_date: str, end_date: str) -> pd.DataFrame:
        """
        Pull a single Wind EDB macro series (e.g., M2 YoY, TSF, 30-City sales).
        Returns a DataFrame indexed by date with a single ``value`` column,
        or an empty DataFrame on failure. Runs WindPy in an isolated subprocess.
        """
        try:
            from src.data.windpy_wrapper import fetch_edb
            return fetch_edb(ticker, start_date, end_date)
        except Exception as exc:
            logger.warning(f"[EquityEngine] Wind EDB fetch failed for {ticker}: {exc}")
            return pd.DataFrame()

    def execute_akshare(self, method_name: str, **kwargs):
        """
        Dynamic AkShare call. Returns None if the library is not installed or the method is invalid.
        """
        try:
            import akshare as ak
            method = getattr(ak, method_name, None)
            if method is None:
                logger.warning(f"[EquityEngine] Method {method_name} not found in akshare.")
                return None
            return method(**kwargs)
        except ImportError:
            logger.warning("[EquityEngine] akshare is not installed.")
            return None
        except Exception as exc:
            logger.warning(f"[EquityEngine] ak.{method_name} failed: {exc}")
            return None

    def is_akshare_available(self) -> bool:
        try:
            import akshare  # noqa: F401
            return True
        except ImportError:
            return False
