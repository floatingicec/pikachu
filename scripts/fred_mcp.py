"""FRED Macro Data MCP Server.

Provides tools to fetch macroeconomic data series from FRED.
"""
import os
import sys
import logging
import requests
from mcp.server import FastMCP

# Ensure the project root is in the path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Load env variables from root dotenv if available
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

# Setup logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger("fred_mcp")

mcp = FastMCP("FRED Helper")
FRED_API_KEY = os.getenv("FRED_API_KEY", "")

@mcp.tool()
def fetch_fred_series(series_id: str, limit: int = 50) -> str:
    """
    Fetch a data series from FRED (Federal Reserve Economic Data) by series ID (e.g., 'CPIAUCSL', 'FEDFUNDS').
    
    Returns the most recent observations.
    """
    key = os.getenv("FRED_API_KEY", FRED_API_KEY)
    if not key:
        return "Error: FRED_API_KEY not set in environment or .env file."
        
    logger.info("Fetching FRED series: %s (limit %d)", series_id, limit)
    url = "https://api.stlouisfed.org/fred/series/observations"
    params = {
        "series_id": series_id,
        "api_key": key,
        "file_type": "json",
        "sort_order": "desc",
        "limit": limit
    }
    
    try:
        res = requests.get(url, params=params, timeout=10)
        if res.status_code != 200:
            return f"Error: FRED API returned status code {res.status_code}: {res.text}"
            
        data = res.json()
        obs = data.get("observations", [])
        if not obs:
            return f"No observations found for series {series_id}"
            
        lines = [f"--- FRED Series {series_id} (last {len(obs)} observations) ---"]
        lines.append(f"{'Date':12s} {'Value':10s}")
        lines.append("-" * 25)
        for o in obs:
            lines.append(f"{o['date']:12s} {o['value']:10s}")
        return "\n".join(lines)
    except Exception as e:
        logger.error("Failed to fetch FRED series %s: %s", series_id, e)
        return f"Error: {e}"

if __name__ == "__main__":
    logger.info("Starting FRED MCP Server...")
    mcp.run()
