"""Local shadow copy update script for Macro data."""
import os
import sys
import shutil
import logging

sys.path.insert(0, r"U:\PythonN")

logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
logger = logging.getLogger("shadow_macro")

SRC_PATH = r"U:\PythonN\data\db\macro_framework.duckdb"
LOCAL_PATH = r"C:\Users\carso\AppData\Local\Temp\macro_framework.duckdb"

try:
    # 1. Shadow copy
    logger.info("Copying DuckDB database to local temp...")
    if os.path.exists(LOCAL_PATH):
        os.remove(LOCAL_PATH)
    shutil.copy2(SRC_PATH, LOCAL_PATH)
    logger.info("Local copy created.")

    # 2. Configure path redirect
    os.environ["USE_LOCAL_DUCKDB"] = "1"

    # 3. Run pipeline (Fetch + Score + Save both to local DuckDB and MariaDB)
    from src.strategies.macro_runner import MacroRunner
    
    logger.info("Initializing MacroRunner...")
    runner = MacroRunner(countries=['CN', 'US', 'KR'])
    
    logger.info("Running full macro pipeline (local DuckDB only)...")
    scores, df = runner.run_full_pipeline(sync_to_maria=True)
    logger.info(f"Pipeline finished. Updated {len(scores)} country scores.")

    # 4. Close DuckDB connection to release file lock before copy-back
    from src.data.macro_storage import close_duckdb_connection
    close_duckdb_connection()
    logger.info("DuckDB connection closed.")

    # 5. Copy back
    logger.info("Copying updated DuckDB database back to network share...")
    shutil.copy2(LOCAL_PATH, SRC_PATH)
    logger.info("Network copy updated successfully.")

except Exception as e:
    logger.error("Failed to run macro pipeline: %s", e)
    raise
finally:
    # Clean up
    if os.path.exists(LOCAL_PATH):
        try:
            os.remove(LOCAL_PATH)
            logger.info("Cleaned up local temp database.")
        except Exception as e:
            logger.warning("Could not delete local temp database: %s", e)

print("All Done!")
