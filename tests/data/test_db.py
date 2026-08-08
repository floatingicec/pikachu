import logging
logging.basicConfig(level=logging.INFO)
from src.core.db_pool import get_pooled_engine
from sqlalchemy import text

for db in ['pikachu_v2', 'pikachu']:
    print(f"Trying database: {db}")
    try:
        engine = get_pooled_engine(db, conn_type='string')
        with engine.connect() as conn:
            res = conn.execute(text("SHOW TABLES")).fetchall()
            print(f"Success! Tables in {db}:", [r[0] for r in res])
    except Exception as e:
        print(f"Failed for {db}: {e}")
