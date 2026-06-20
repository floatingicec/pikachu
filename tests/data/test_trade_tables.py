import pytest
from sqlalchemy import create_engine, inspect
from src.core.cfg_base import sql_maria

def test_signal_tables_exist():
    engine = create_engine(f"{sql_maria}pikachu_v2")
    insp = inspect(engine)
    
    tables = insp.get_table_names()
    assert 'fx_signal_log' in tables
    assert 'fx_active_trades' in tables
    
    # Check key columns
    log_cols = [c['name'] for c in insp.get_columns('fx_signal_log')]
    assert 'is_optimal' in log_cols
    assert 'forward_pips_pnl' in log_cols
