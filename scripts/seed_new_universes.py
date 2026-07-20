import os
import sys
import json
from pathlib import Path
from sqlalchemy import create_engine, text

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(PROJECT_ROOT))
os.chdir(PROJECT_ROOT)

from src.core.cfg_base import sql_string

def main():
    engine = create_engine(f"{sql_string}pikachu_v2")
    
    # 1. Load universes from universes.json
    with open("json/universes.json", "r") as f:
        universes = json.load(f)
        
    # 2. Update universe_tickers table
    print("Updating universe_tickers table...")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE IF NOT EXISTS universe_tickers ("
                          "symbol VARCHAR(40) NOT NULL, "
                          "universe_name VARCHAR(64) NOT NULL, "
                          "PRIMARY KEY (symbol, universe_name))"))
        conn.execute(text("TRUNCATE universe_tickers"))
        
        for u_name, members in universes.items():
            for tkr in members:
                conn.execute(
                    text("INSERT INTO universe_tickers (symbol, universe_name) VALUES (:s, :u)"),
                    {"s": tkr, "u": u_name}
                )
    print("Universe_tickers table successfully updated with actual DB swap tickers and spot FX.")

if __name__ == "__main__":
    main()
