
import logging
from src.data import dao, unified_dao

logger = logging.getLogger(__name__)

def discover_cbbc_fields():
    sample_ticker = 'BBG0118LF442'
    logger.info(f"Discovering fields for sample CBBC: {sample_ticker}")
    
    # Try to get common descriptive fields
    fields = [
        'NAME', 'SECURITY_TYPE', 'SECURITY_TYPE2', 'MARKET_SECTOR_DES',
        'UNDERLYING_ASSET_ID', 'STRIKE_PRICE', 'CALL_LEVEL', 
        'PUT_CALL', 'COUNTRY_ID', 'EXCHANGE_ID'
    ]
    
    query = f"get({', '.join(fields)}) for('{sample_ticker}')"
    logger.debug(f"Query: {query}")

    try:
        df = bw.bql(query)
        if df is not None:
            logger.info("\nMetadata found:")
            logger.debug(df.transpose())
        else:
            logger.error("Failed to fetch metadata.")
    except Exception as e:
        logger.error(f"Error: {e}")

if __name__ == "__main__":
    discover_cbbc_fields()

