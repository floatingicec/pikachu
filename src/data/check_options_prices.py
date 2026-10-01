
import logging
from src.data import dao, unified_dao

logger = logging.getLogger(__name__)

def check_options_prices():
    logger.info("Fetching PX_LAST for HSI Options chain...")
    query = "get(PX_LAST) for(options('HSI Index'))"

    try:
        df = bw.bql(query)
        if df is not None:
            logger.info(f"Success! Retrieved prices for {len(df)} options.")
            logger.debug(df.head(10))
        else:
            logger.error("Query returned None.")
    except Exception as e:
        logger.error(f"Error: {e}")

if __name__ == "__main__":
    check_options_prices()

