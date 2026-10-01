
from src.data import dao, unified_dao
import logging

logger = logging.getLogger(__name__)

def check_hsi_options():
    logger.info("Checking HSI Options Metadata...")
    # Use one of the IDs found previously
    ticker = 'BBG0118LF442' 
    
    # Try multiple field names to see which ones are recognized for options
    fields = [
        'NAME', 'OPT_STRIKE_PX', 'OPT_EXPIRE_DT', 'PUT_CALL', 
        'PX_LAST', 'IVOL_MID', 'OPEN_INT'
    ]
    
    query = f"get({', '.join(fields)}) for('{ticker}')"
    logger.info(f"Query: {query}")
    
    try:
        df = bw.bql(query)
        if df is not None:
            logger.info("\nOption Data Found:")
            logger.debug(f"Option Data:\n{df.transpose()}")
        else:
            logger.warning("Failed to fetch option metadata. Trying broad get(ID) for options('HSI Index')...")
            # Simple check if options() function works for a single underlying
            q2 = "get(ID) for(options('HSI Index'))"
            df2 = bw.bql(q2)
            if df2 is not None:
                logger.info(f"Total HSI options found: {len(df2)}")
                logger.debug(f"HSI Options:\n{df2.head()}")
    except Exception as e:
        logger.error(f"Error: {e}")

if __name__ == "__main__":
    check_hsi_options()

