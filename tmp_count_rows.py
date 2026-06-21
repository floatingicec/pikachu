"""Count total rows for full CFETS query."""
from sqlalchemy import create_engine, text
from src.core.cfg_base import sql_string

engine = create_engine(f"{sql_string}pikachu_v2")
symbols = (
    "USDCNH Curncy", "EURUSD Curncy", "USDJPY Curncy", "GBPUSD Curncy",
    "AUDUSD Curncy", "NZDUSD Curncy", "USDSGD Curncy", "USDCHF Curncy",
    "USDCAD Curncy", "USDKRW Curncy", "USDZAR Curncy", "USDSAR Curncy",
    "USDHUF Curncy", "USDPLN Curncy", "USDSEK Curncy", "USDNOK Curncy",
    "USDTRY Curncy", "USDMXN Curncy", "USDTHB Curncy", "USDMYR Curncy",
    "USDIDR Curncy", "USDPHP Curncy"
)

with engine.connect() as conn:
    result = conn.execute(
        text("SELECT COUNT(*) FROM daily_prices "
             "WHERE symbol IN :symbols AND field = 'OHLC' AND trade_date >= '2025-06-16'"),
        {"symbols": symbols}
    )
    print(f"Total rows (1 year): {result.fetchone()[0]}")
    
    result = conn.execute(
        text("SELECT COUNT(*) FROM daily_prices "
             "WHERE symbol IN :symbols AND field = 'OHLC' AND trade_date >= '2024-06-16'"),
        {"symbols": symbols}
    )
    print(f"Total rows (2 years): {result.fetchone()[0]}")
