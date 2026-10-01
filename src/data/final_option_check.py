
import logging
from src.data import dao, unified_dao

logger = logging.getLogger(__name__)

def final_option_field_check():
    ticker = 'BBG0118LF442'
    fields = ['strike', 'expiry', 'id', 'px_last']

    query = f"get({', '.join(fields)}) for('{ticker}')"
    logger.debug(f"Query: {query}")

    try:
        df = bw.bql(query)
        if df is not None:
            logger.info("\nSuccess!")
            logger.debug(df)
        else:
            logger.error("Failed.")
    except Exception as e:
        logger.error(f"Error: {e}")

if __name__ == "__main__":
    final_option_field_check()

