# -*- coding: utf-8 -*-
"""
Created on Sat Jan 22 20:59:35 2022

@author: carso
"""

import pandas as pd
import numpy as np
import datetime as dt

from sqlalchemy import create_engine, text, MetaData, Table, VARCHAR, TIMESTAMP, Date, DateTime, Boolean, Column, Integer, String, Float, inspect
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker
import sqlalchemy.orm as orm
from typing import Optional, Any
try:
    import mariadb
except ImportError:
    mariadb = None

Base = orm.declarative_base()
import os.path
from src.core.cfg_base import sql_string, sql_maria, sql_fast, bbg_code_dict, bbg_cm_dict, bbg_eq_dict, bbg_fx_dict, bbg_fi_dict
import time as tm

import logging

# Configure Professional Logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s | %(levelname)-7s | %(name)s | %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger('s_sql')

#sql_string = "mysql+mysqlconnector://Dbuser:Dbpw!23456@nas-cy:3307/"
#sql_string  = sql_fast
#sql_string = sql_maria
def update_daily(code_: str, csv_: Optional[str] = None, dfin_: Optional[pd.DataFrame] = None, mode_: str = 'i', fld_: str = 'OHLC') -> None:
    """Update daily data to the database.

    Args:
        code_: Table/code name
        csv_: CSV file path (optional)
        dfin_: DataFrame with data (optional)
        mode_: 'i' for insert (combine_first), 'u' for update
        fld_: The Bloomberg field being stored (default 'OHLC')
    """
    dbname_ = 'pikachu_v2'
    tbname_ = 'daily_prices' # Unified Long Table name

    if dfin_ is None:
        try:
            df_upd = pd.read_csv(csv_).set_index('datetime')
            df_upd.index = pd.to_datetime(df_upd.index)
        except Exception as e:
            logger.error(f"Failed to load CSV source for [{code_}]: {e}")
            return
    else:
        df_upd = dfin_.copy()

    # Ensure symbol and field are attached
    df_upd['symbol'] = code_
    df_upd['field'] = fld_

    # SECURITY FIX (Issue #3): Restrict local_infile to connect_args only (avoids URI injection risks).
    # Consider refactoring to io.StringIO in-memory buffers in the future to completely disable local_infile.
    engine = create_engine(f"{sql_string}{dbname_}", connect_args={'local_infile': 1}, echo=False)
    
    # Get the latest date from the database for this specific symbol and field
    try:
        from sqlalchemy import text
        latest_date_query = f"SELECT MAX(`trade_date`) FROM `{tbname_}` WHERE `symbol` = :symbol AND `field` = :field"
        with engine.connect() as conn:
            latest_date_result = conn.execute(text(latest_date_query), {'symbol': code_, 'field': fld_}).scalar()
        
        if latest_date_result is not None:
            if df_upd.index.tz is not None:
                 df_upd.index = df_upd.index.tz_localize(None)
            
            df_upd_new = df_upd[df_upd.index > pd.Timestamp(latest_date_result)]
            
            if df_upd_new.empty:
                logger.debug(f"[{code_}:{fld_}] is completely up to date.")
                return
            else:
                df_sql1 = df_upd_new
        else:
            df_sql1 = df_upd
            
    except Exception as e:
        logger.warning(f"Failed to fetch MAX(`datetime`) for [{code_}:{fld_}]. {e}")
        df_sql1 = df_upd

    tic = tm.time()

    # Optimized LOAD DATA INFILE
    import tempfile
    import os
    
    if 'INST' in df_sql1.columns:
        df_sql1 = df_sql1.drop(columns=['INST'])
    
    # Ensure columns match DB schema (datetime, symbol, field, ...)
    df_sql1_csv = df_sql1.reset_index()
    if 'datetime' in df_sql1_csv.columns:
        df_sql1_csv = df_sql1_csv.rename(columns={'datetime': 'trade_date'})
    temp_file = os.path.join(tempfile.gettempdir(), f'temp_{code_}_{fld_}_daily.csv')
    df_sql1_csv.to_csv(temp_file, index=False, header=False, na_rep='\\N', lineterminator='\\n')
    
    temp_file_mysql = temp_file.replace('\\', '/')
    load_sql = f"""
    LOAD DATA LOCAL INFILE '{temp_file_mysql}'
    IGNORE INTO TABLE `{tbname_}`
    FIELDS TERMINATED BY ','
    ENCLOSED BY '"'
    LINES TERMINATED BY '\\n'
    ({', '.join([f'`{col}`' for col in df_sql1_csv.columns])})
    """
    
    with engine.begin() as conn:
        conn.execute(text(load_sql))
        
    try:
        os.remove(temp_file)
    except Exception:
        pass

    toc = tm.time()
    logger.info(f"[{code_}:{fld_}] Appended {df_sql1.shape[0]} daily row(s) up to {df_sql1.index[-1].strftime('%Y-%m-%d')} | QueryTime: {round(toc-tic,2)}s")
    engine.dispose()
    return


def update_minute(code_: str, csv_: Optional[str] = None, dfin_: Optional[pd.DataFrame] = None, mode_: str = 'i', fld_: str = 'OHLC') -> None:
    """Update minute-level data to the unified database table.

    Args:
        code_: Table/code name (Symbol representation)
        csv_: CSV file path (optional)
        dfin_: DataFrame with data (optional)
        mode_: 'i' for insert (combine_first), 'u' for update
        fld_: The Bloomberg field being stored (default 'OHLC')
    """
    dbname_ = 'minute_data'
    tbname_ = 'minute_prices' # Unified Long Table name

    if dfin_ is None:
        try:
            df_upd = pd.read_csv(csv_).set_index('datetime')
            if 'volume' in df_upd.columns and 'volumee' in df_upd.columns:
                if np.isnan(df_upd['volume'].iloc[0]):
                    df_upd = df_upd.drop(['volume'], axis=1)
                    df_upd.rename(columns={'volumee': 'volume'}, inplace=True)
                else:
                    df_upd = df_upd.drop('volumee', 1)

            df_upd.rename(columns={'volumee': 'volume'}, inplace=True)
            df_upd.index = pd.to_datetime(df_upd.index).tz_localize(None)
        except Exception as e:
            logger.error(f"Failed to load CSV source for [{code_}]: {e}")
            return
    else:
        df_upd = dfin_.copy()

    # Ensure symbol and field are attached
    df_upd['symbol'] = code_
    df_upd['field'] = fld_

    # SECURITY FIX (Issue #3): Restrict local_infile to connect_args only (avoids URI injection risks).
    # Consider refactoring to io.StringIO in-memory buffers in the future to completely disable local_infile.
    engine = create_engine(f"{sql_string}{dbname_}", connect_args={'local_infile': 1}, echo=False)
    
    # Get the latest date from the database for this specific symbol and field
    try:
        from sqlalchemy import text
        latest_date_query = f"SELECT MAX(`trade_date`) FROM `{tbname_}` WHERE `symbol` = :symbol AND `field` = :field"
        with engine.connect() as conn:
            latest_date_result = conn.execute(text(latest_date_query), {'symbol': code_, 'field': fld_}).scalar()
        
        if latest_date_result is not None:
            if df_upd.index.tz is not None:
                df_upd.index = df_upd.index.tz_localize(None)
                
            df_upd_new = df_upd[df_upd.index > pd.Timestamp(latest_date_result)]
            
            if df_upd_new.empty:
                logger.debug(f"[{code_}:{fld_}] is completely up to date.")
                engine.dispose()
                return
            else:
                df_sql1 = df_upd_new
        else:
            df_sql1 = df_upd
            
    except Exception as e:
        logger.warning(f"Failed to fetch MAX(`datetime`) for [{code_}:{fld_}]. {e}")
        df_sql1 = df_upd

    # Optimized LOAD DATA INFILE
    import tempfile
    import os
    
    if 'INST' in df_sql1.columns:
        df_sql1 = df_sql1.drop(columns=['INST'])
    
    df_sql1_csv = df_sql1.reset_index()
    if 'datetime' in df_sql1_csv.columns:
        df_sql1_csv = df_sql1_csv.rename(columns={'datetime': 'trade_date'})
    temp_file = os.path.join(tempfile.gettempdir(), f'temp_{code_}_{fld_}_minute.csv')
    df_sql1_csv.to_csv(temp_file, index=False, header=False, na_rep='\\N', lineterminator='\\n')
    
    temp_file_mysql = temp_file.replace('\\', '/')
    load_sql = f"""
    LOAD DATA LOCAL INFILE '{temp_file_mysql}'
    IGNORE INTO TABLE `{tbname_}`
    FIELDS TERMINATED BY ','
    ENCLOSED BY '"'
    LINES TERMINATED BY '\\n'
    ({', '.join([f'`{col}`' for col in df_sql1_csv.columns])})
    """
    
    with engine.begin() as writer_conn:
        writer_conn.execute(text(load_sql))
        
    try:
        os.remove(temp_file)
    except OSError:
        logger.warning(f"Failed to remove temp file {temp_file}")
        
    logger.info(f"[{code_}:{fld_}] Appended {df_sql1.shape[0]} minute row(s) up to {df_sql1.index[-1].strftime('%Y-%m-%d %H:%M:%S')}")
    engine.dispose()
    return

def updateall(mode: str = 'D') -> None:
    #for all in minute_data
    #find out the last row date
    #bbwrap get latest data
    #merge
    dbname_ = 'pikachu_v2'
    l  = ['NQ1']
    #l = list(bbg_code_dict.keys())
    import src.core.api_bloomberg as bw
    from src.core.cfg_base import bbg_column_dict
    engine = create_engine(f"{sql_string}{dbname_}",echo=False)
    from src.core.cfg_base import bbg_rev_col_dict
    for i in l:
        try:
            tb = pd.read_sql_table(bbg_code_dict[i],engine).drop(['INST'],axis=1).set_index('datetime')
        except Exception as e:
            logger.error(f"Failed to read SQL for legacy table [{i}]: {e}")
            continue
        last_upd = tb.iloc[-1,0]
        if dt.datetime.now()>last_upd:
            try:
                tbc= [str(x) for x in list(tb.columns)]
                tbc = [i for i in tbc if i in bbg_rev_col_dict.keys()]
                bbgf = [bbg_rev_col_dict[i] for i in tbc]
                bbg = bw.bdh(bbg_code_dict[i], bbgf,last_upd,dt.datetime.now())
                bbg.rename(columns=bbg_column_dict,inplace=True)
                update_daily(bbg_code_dict[i],dfin_=bbg)
            except Exception as e:
                logger.error(f"Failed API pull during updateall loop for [{i}]: {e}")
    return

def updateallm_csv() -> None:
    #for all in minute_data
    #find out the last row date
    #bbwrap get latest data
    #merge
    dbname_ = 'minute_data'
    #l  = list(bbg_code_dict.keys())
    l=['CNH']
    #l = list(bbg_code_dict.keys())
    #from cfg_base import bbg_rev_col_dict
    
    for i in l:
        update_minute(bbg_code_dict[i],csv_="csv/"+i+"_bdbar.csv")
    return

def sql_tbl(read_: bool = False, update_: bool = False, last_upd_: bool = False, dbname_: Optional[str] = None, tbname_: Optional[str] = None, dfin_: Optional[pd.DataFrame] = None) -> Optional[pd.DataFrame]: 
    
    if dbname_ is None:
        return  
    if tbname_ is None:
        tbname_=dbname_
    engine = create_engine(f"{sql_maria}{dbname_}",echo = False)
    try:
        tb=pd.read_sql_table(tbname_,engine)
        if not (tb is None):
            if 'datetime' in tb.columns:
                tb.set_index('datetime',inplace=True)
        assert not tb is None
    except Exception as e:
        logger.error(f"Failed reading arbitrary sql_tbl [{tbname_}]: {e}")
        return None
    if read_ or last_upd_:
        if last_upd_:
            engine.dispose()
            if not tb.dropna().empty:
                return tb.dropna().index[-1]
            else:
                return None
        else:
            engine.dispose()
            return tb
    
    elif update_:
        if dfin_ is None:
            return None
        
        if pd.Timestamp(dt.date.today()) > tb.index[-1] and not tb.empty:
            try:
                assert (dfin_.columns==tb.columns).all()
            except Exception as e:
                logger.error(f"sql_tbl Columns Schema Mismatch -> Incoming: {list(dfin_.columns)} VS DB: {list(tb.columns)}")
                engine.dispose()
                return None
            dfout=tb.combine_first(dfin_)
            dfout = dfout.drop_duplicates()
 
            return
    
    
    return
    
    

def remove_dup():
    #for connection and db
    # for table x
    # remove duplicate
    
#     WITH CTE AS
# (
# SELECT *,ROW_NUMBER() OVER (PARTITION BY `datetime`,`open_price`,`high_price` ORDER BY `datetime`,`open_price`,`high_price`) AS RN
# FROM `CNH Curncy`
# )
# DELETE FROM CTE WHERE RN<>1

# with engine.connect() as con:
#     tbname='CNH Curncy_1'
#     SQL_REM_STR = f"DELETE E FROM `{tbname}` as E INNER JOIN (SELECT *, RANK() OVER(PARTITION BY `datetime`,`open_price`, `high_price` ORDER BY `datetime`) as rank FROM `{tbname}`) AS T ON E.`datetime`=T.`datetime` WHERE rank >1"
#     DELETE E
# FROM `CNH Curncy` E
# INNER JOIN
# (SELECT *, ROW_NUMBER() OVER(PARTITION BY `datetime`, 
#                                         `open_price`, 
#                                         `high_price`
#                ORDER BY `datetime`) as row_num
#         FROM `CNH Curncy`) T
# ON E.`datetime`= T.`datetime`  
# WHERE T.row_num > 1
# DELETE E
# FROM `CNH Curncy_1` as E
# INNER JOIN
# (SELECT *, ROW_NUMBER() OVER (PARTITION BY `datetime`, 
#                                         `open_price`
#                ORDER BY `datetime`) as row_num
#         FROM `CNH Curncy_1`) as T
  
# ON E.datetime = T.datetime
# WHERE T.row_num>1

#     rs = con.execute(SQL_REM_STR)


#     SELECT DISTINCT  E.*
# FROM `CNH Curncy_1` as E
# INNER JOIN
# (SELECT *, ROW_NUMBER() OVER (PARTITION BY `datetime`, 
#                                         `open_price`
#                ORDER BY `datetime`) as row_num
#         FROM `CNH Curncy_1`) as T
  
# ON E.`datetime` = T.`datetime`
# WHERE T.row_num > 1


# Delete  aliasName from (
# Select  *,
#         ROW_NUMBER() over (Partition by col1,col2,col3,col4,col5,col6,col7 order by col1) as rowNumber
# From    @table) aliasName 
# Where   rowNumber > 1

# Select * from @table


# delete from search where id not in (select min(id) from search group by url)
    return


def show_tables():
    dbname_='pikachu_v2'
    period_='D'
    engine = create_engine(f"{sql_string}{dbname_}",echo=False)
    x= engine.table_names()
    logger.info(x)
    return

def show_tablesm():
    dbname_='minute_data'
    period_='D'
    engine = create_engine(f"{sql_string}{dbname_}",echo=False)
    x= engine.table_names()
    logger.info(x)
    return

def update_bbgd():
    from .s_data_load import s_data_load as sdl
    dbname_='pikachu_v2'
    tbname_='daily_prices'
    period_='D'
    engine = create_engine(f"{sql_string}{dbname_}",echo=False)
 
    try:
        with engine.connect() as conn:
            symbols = [r[0] for r in conn.execute(text(f"SELECT DISTINCT `symbol` FROM `{tbname_}` WHERE `field` = 'OHLC'")).fetchall()]
        
        teny = dt.date.today() - dt.timedelta(days=3650)
        
        for sym in symbols:
            try:
                # Check if update is needed
                if sdl.sql_need_upd(sym, period_=period_):
                    logger.info(f"Synchronizing Daily: [{sym}]")
                    # Find last date
                    last_date = sdl.load_sql(sym, teny, dt.datetime.now(), fld='OHLC').index[-1].to_pydatetime()
                    upd_df = sdl.load_bbg(sym, last_date, dt.datetime.now(), period_)
                    if upd_df is not None and not upd_df.empty:
                        update_daily(code_=sym, dfin_=upd_df, fld_='OHLC')
            except Exception as e:
                logger.error(f"Error in update_bbgd for [{sym}]: {e}")
    finally:
        engine.dispose()
    return

def update_bbgm():
    from .s_data_load import s_data_load as sdl
    dbname_='minute_data'
    tbname_='minute_prices'
    period_='m'
    engine = create_engine(f"{sql_string}{dbname_}",echo=False)
    
    try:
        with engine.connect() as conn:
            symbols = [r[0] for r in conn.execute(text(f"SELECT DISTINCT `symbol` FROM `{tbname_}` WHERE `field` = 'OHLC'")).fetchall()]
        
        dlimit = dt.datetime.now() - dt.timedelta(days=140)
        
        for sym in symbols:
            try:
                if sdl.sql_need_upd(sym, period_=period_):
                    logger.info(f"Synchronizing Minute: [{sym}]")
                    # Find last date via load_sql but just the last index
                    df_last = sdl.load_sql(sym, dlimit, dt.datetime.now(), period=period_)
                    if df_last is not None:
                        last_date = df_last.index[-1].to_pydatetime()
                        upd_df = sdl.load_bbg(sym, last_date, dt.datetime.now(), period_)
                        if upd_df is not None and not upd_df.empty:
                            update_minute(code_=sym, dfin_=upd_df, fld_='OHLC')
            except Exception as e:
                logger.error(f"Error in update_bbgm for [{sym}]: {e}")
    finally:
        engine.dispose()
    return

def sync_c_ws():
    """Batch synchronize all tickers and fields defined in c_ws.py."""
    from .s_data_load import s_data_load as sdl
    from src.backtest.c_ws import WORKSHEETS
    
    # Extract unique tickers and fields
    task_list = [] # List of (ticker, field)
    for name, ws in WORKSHEETS.items():
        for t in ws.tickers:
            # OHLC is standard
            task_list.append((t, 'OHLC'))
            # Plus special fields
            for f in ws.fields:
                # Convert list field to string for hashability
                f_str = "".join(map(str, f)) if isinstance(f, list) else str(f)
                if f_str not in ['PX_LAST', 'PX_OPEN', 'PX_HIGH', 'PX_LOW', 'VOLUME', 'close']:
                    task_list.append((t, f_str))
    
    # Remove duplicates
    task_list = list(set(task_list))
    logger.info(f"Starting Batch Sync for {len(task_list)} unique ticker-field pairs.")
    
    for ticker, field in task_list:
        try:
            if sdl.sql_need_upd(ticker, period='D', fld=field):
                logger.info(f"Syncing [{ticker}] field [{field}]...")
                end_date = dt.datetime.now()
                # 10 years for OHLC, maybe less for special fields but let's be safe
                start_date = end_date - dt.timedelta(days=3650)
                
                df = sdl.load_bbg(ticker, start_date, end_date, period='D', fld=field if field != 'OHLC' else None)
                if df is not None and not df.empty:
                    update_daily(code_=ticker, dfin_=df, fld_=field)
            else:
                logger.debug(f"[{ticker}:{field}] is up to date.")
        except Exception as e:
            logger.error(f"Failed to sync [{ticker}:{field}]: {e}")
    
    logger.info("Batch Sync for c_ws completed.")
    return



def temp1(): #run through csv to update db
    from pathlib import Path
    from threading import Thread
    threads = []
    # cur_dict = bbg_cm_dict
    cur_dict = {'CNH':'CNH Curncy'}
    
    fxk= [k for (k,v) in cur_dict.items()]
    fxv= [v for (k,v) in cur_dict.items()]
    lpd = [Path(f"csv/{p}_bdh.csv") for p in fxk]
    lpm = [Path(f"csv/{p}_bdbar.csv") for p in fxk]
    
    fxm= dict(zip(fxv,lpm))
    # Start all threads first
    for (k, v) in fxm.items():
        if v.exists():
            t = Thread(target=update_minute, args=(k, v), daemon=True)
            threads.append(t)
            t.start()

    # Wait for all threads to complete
    for t in threads:
        t.join()

    fxd = dict(zip(fxv, lpd))
    for (k, v) in fxd.items():
        if v.exists():
            update_daily(k, v)
    return

class d_table(Base):
   __tablename__ = 'd'
   date = Column(DateTime, primary_key =  True)
   open_price = Column('open_price',Integer)
   high_price = Column('high_price',Integer)
   low_price = Column('low_price',Integer)
   close_price = Column('close_price',Integer)
   sett_price = Column('sett_price',Integer)
   volume = Column('volume',Integer)
   open_int = Column('open_int',Integer)
   
   def __init__(self):
       self.date = dt.datetime.now()
    

#update does not combine index
#df_sql.update(df_upd,overwrite=False,errors = 'ignore')
    
# =============================================================================
# def update_to_sql(engine,table_name, key_name):
#     a = []
#     engine_ = engine
#     table_ = table_name
#     primary_key_ = key_name
#     for col in df.columns:
#         if col == primary_key:
#             continue
#         a.append("f.{col}=t.{col}".format(col=col))
#     df.to_sql('temporary_table', self.sql_engine, if_exists='replace', index=False)
#     update_stmt_1 = "UPDATE {final_table} AS f".format(final_table=table_)
#     update_stmt_2 = " INNER JOIN (SELECT * FROM temporary_table) AS t ON t.{primary_key}=f.{primary_key} ".format(primary_key=primary_key_)
#     update_stmt_3 = "SET "
#     update_stmt_4 = ", ".join(a)
#     update_stmt_5 = update_stmt_1 + update_stmt_2 + update_stmt_3 + update_stmt_4 + ";"
#     print(update_stmt_5)
#     with engine_.begin() as cnx:
#         cnx.execute(update_stmt_5)
#         
#         
# def dataframe_update(df, table, engine, primary_key, column):
#   md = MetaData(engine)
#   table = Table(table, md, autoload=True)
#   session = sessionmaker(bind=engine)()
#   for _, row in df.iterrows():
#     session.query(table).filter(table.columns[primary_key] == row[primary_key]).update({column: row[column]})
#   session.commit()
# =============================================================================

def write_df_to_sql(df, **kwargs):
    chunks = np.split(df, df.shape[0] / 10**6)
    for chunk in chunks:
        chunk.to_sql(**kwargs)
    return True
  
