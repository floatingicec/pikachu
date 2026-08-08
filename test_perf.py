import time
from datetime import date, timedelta
from src.data.access.requests import HistoryRequest
from src.data import dao
from src.dashboard.engines.cfets_engine import CFETSEngine
import pandas as pd
from sqlalchemy import text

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
    metadata = store._latest_published_metadata(connection)
    print('meta', metadata, time.time() - t0)
    
    parameters = {
        'dataset_id': store.dataset_id,
        'start': req.start,
        'end': req.end,
    }
    from src.data.access.storage.mariadb import _bound_in_clause
    symbols_bound = _bound_in_clause('symbol', req.symbols, parameters)
    fields_bound = _bound_in_clause('field', req.fields, parameters)
    print('bounds ok', time.time() - t0)

    query = f'''
        SELECT dp.id, dp.symbol, dp.field, dp.trade_date, dp.open_price, dp.high_price, dp.low_price, dp.close_price, dp.sett_price, dp.volume, dp.open_interest, dp.created_at, dp.source, dp.dataset_version, dp.is_manual_override, COALESCE(dv.available_at, dp.created_at) AS available_at
        FROM {store._table_name} dp
        LEFT JOIN {store._version_table} dv 
          ON dp.dataset_version = dv.version_id 
         AND dv.dataset_id = :dataset_id
        WHERE dp.trade_date >= :start 
          AND dp.trade_date <= :end
          AND dp.symbol IN ({symbols_bound}) 
          AND dp.field IN ({fields_bound})
          AND (dv.published = TRUE OR dp.dataset_version IS NULL)
    '''
    result = connection.execute(text(query), parameters)
    print('exec ok', time.time() - t0)
    rows = result.mappings().all()
    print('fetched', len(rows), time.time() - t0)
    
    frame = pd.DataFrame(rows)
    print('df loaded', time.time() - t0)
    
    frame = frame.sort_values('available_at')
    print('sorted', time.time() - t0)
    
    frame = frame.drop_duplicates(subset=['symbol', 'trade_date', 'field'], keep='last')
    print('deduped', time.time() - t0)
