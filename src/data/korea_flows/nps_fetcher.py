import pandas as pd
from loguru import logger
from src.data import dao
from datetime import date, timedelta

def fetch_nps_flows(start_date: str = None, end_date: str = None):
    """
    Fetches monthly NPS portfolio allocation changes (net flows) from the DAO.
    Returns: pd.DataFrame with ['trade_date', 'flow_krw_bn']
    """
    if not start_date:
        start_date = (date.today() - timedelta(days=180)).strftime('%Y-%m-%d')
    if not end_date:
        end_date = date.today().strftime('%Y-%m-%d')
        
    try:
        # Use DAO to load NPS dataset
        # Note: 'macro.nps.flows' is the assumed canonical ID for this dataset based on naming conventions
        result = dao.datasets.load("macro.nps.flows", filters={"start_date": start_date, "end_date": end_date})
        
        if result.data is None or result.data.empty:
            logger.warning("NPS flow data unavailable for the requested period.")
            return pd.DataFrame(columns=["trade_date", "flow_krw_bn"])
            
        return result.data
    except Exception as e:
        logger.error(f"NPS flow data ingestion failed: {e}")
        return pd.DataFrame(columns=["trade_date", "flow_krw_bn"])
