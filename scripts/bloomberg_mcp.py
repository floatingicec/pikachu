"""Bloomberg SAPI/DAPI MCP Wrapper.

Exposes bdp and bdh functions from src.core.api_bloomberg as MCP tools.
"""
import sys
import os
import json
import logging
from mcp.server import FastMCP

# Ensure the project root is in the path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pandas as pd
from src.core.api_bloomberg import bdp, bdh

# Setup logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger("bloomberg_mcp")

mcp = FastMCP("Bloomberg Helper")

@mcp.tool()
def bdp_tool(tickers: str, fields: str) -> str:
    """
    Fetch current reference data (BDP) from Bloomberg.
    
    Arguments:
        tickers: Single ticker or comma-separated list (e.g. 'USGG10YR Index, USGG2YR Index')
        fields: Single field or comma-separated list (e.g. 'PX_LAST, YLD_YTM_MID')
        
    Returns:
        JSON string representing the retrieved reference data.
    """
    ticker_list = [t.strip() for t in tickers.split(",") if t.strip()]
    field_list = [f.strip() for f in fields.split(",") if f.strip()]
    
    if not ticker_list or not field_list:
        return json.dumps({"error": "Tickers and fields must not be empty"})
        
    logger.info("Executing bdp for %d tickers and %d fields", len(ticker_list), len(field_list))
    try:
        df = bdp(ticker_list, field_list)
        if df.empty:
            return json.dumps({"warning": "No data returned"})
        return df.to_json(orient="split")
    except Exception as e:
        logger.error("BDP fetch failed: %s", e)
        return json.dumps({"error": str(e)})

@mcp.tool()
def bdh_tool(tickers: str, fields: str, start_date: str, end_date: str) -> str:
    """
    Fetch historical data (BDH) from Bloomberg.
    
    Arguments:
        tickers: Single ticker or comma-separated list (e.g. 'USGG10YR Index, USGG2YR Index')
        fields: Single field or comma-separated list (e.g. 'PX_LAST, YLD_YTM_MID')
        start_date: YYYY-MM-DD
        end_date: YYYY-MM-DD
        
    Returns:
        JSON string representing the historical data DataFrame.
    """
    ticker_list = [t.strip() for t in tickers.split(",") if t.strip()]
    field_list = [f.strip() for f in fields.split(",") if f.strip()]
    
    if not ticker_list or not field_list:
        return json.dumps({"error": "Tickers and fields must not be empty"})
        
    logger.info("Executing bdh for %d tickers from %s to %s", len(ticker_list), start_date, end_date)
    try:
        import datetime as dt
        d1 = dt.datetime.strptime(start_date, "%Y-%m-%d")
        d2 = dt.datetime.strptime(end_date, "%Y-%m-%d")
        
        df = bdh(ticker_list, field_list, d1, d2)
        if df.empty:
            return json.dumps({"warning": "No data returned"})
        return df.to_json(orient="split")
    except Exception as e:
        logger.error("BDH fetch failed: %s", e)
        return json.dumps({"error": str(e)})

if __name__ == "__main__":
    logger.info("Starting Bloomberg MCP Wrapper Server...")
    mcp.run()
