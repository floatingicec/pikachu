import time
from datetime import date, timedelta
from src.data.access.requests import HistoryRequest
from src.data import dao
from src.dashboard.engines.cfets_engine import CFETSEngine
import pandas as pd
from sqlalchemy import text
import os

print('DB URL:', os.environ.get('PIKACHU_DB_URL'))
symbols = tuple(CFETSEngine._get_symbol_map().values())

req = HistoryRequest(
    symbols=symbols,
    start=date.today() - timedelta(days=CFETSEngine.LOOKBACK_DAYS),
    end=date.today(),
    fields=('close_price',)
)

t0 = time.time()
coordinator = dao.market._dao._get_components().query
store = coordinator._canonical_store

with store.engine.connect() as connection:
    print('conn ok', time.time() - t0)
    
    parameters = {
        'start': req.start,
        'end': req.end,
    }
    from src.data.access.storage.mariadb import _bound_in_clause
    symbols_bound = _bound_in_clause('symbol', req.symbols, parameters)
    fields_bound = _bound_in_clause('field', req.fields, parameters)
    print('bounds ok', time.time() - t0)

    query = f'''
        SELECT COUNT(*)
        FROM {store._table_name} dp
        WHERE dp.trade_date >= :start 
          AND dp.trade_date <= :end
          AND dp.symbol IN ({symbols_bound}) 
          AND dp.field IN ({fields_bound})
    '''
    
    print('running count query...')
    t1 = time.time()
    result = connection.execute(text(query), parameters)
    print('count:', result.fetchone(), 'in', time.time() - t1)
