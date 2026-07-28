from src.dashboard.utils import get_engine
import pandas as pd
from sqlalchemy import text

try:
    engine = get_engine('daily_data')
    with engine.connect() as conn:
        res = conn.execute(text("SELECT DISTINCT ticker FROM daily_prices"))
        tickers = [row[0] for row in res.fetchall()]
        print("Some tickers:", tickers[:50])
        
        res = conn.execute(text("SELECT * FROM daily_prices LIMIT 5"))
        df = pd.DataFrame(res.fetchall(), columns=res.keys())
        print("\nColumns:", df.columns)
except Exception as e:
    print("Error:", e)
