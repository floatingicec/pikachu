import os
import warnings
warnings.filterwarnings('ignore')
import pandas as pd
import numpy as np
import time
import datetime as dt
from sqlalchemy import create_engine, VARCHAR, TIMESTAMP, inspect
from datetime import datetime, timedelta
np.set_printoptions(threshold=np.inf)
import src.core.api_bloomberg as bw
from src.core.cfg_base import (bbg_dict, wind_dict, default_csv_path, sql_string, sql_maria)
from src.core.config import RISKV_DUCKDB_PATH
from src.core.db_pool import get_duckdb as get_duckdb_connection
from src.data.market_schema import market_date_col, normalize_market_frame, resolve_date_col
import re
import duckdb
import logging
from typing import Optional, Any
logger = logging.getLogger(__name__)

# ============================================================================
# DuckDB Configuration (File-based for RiskV analytics)
# ============================================================================
DUCKDB_PATH = RISKV_DUCKDB_PATH
RISKV_DB = "riskv"

# --- Thread-safe DuckDB helpers ---
import threading as _ddb_threading

_duckdb_write_lock = _ddb_threading.Lock()


def validate_identifier(name: str) -> str:
    """Validate SQL identifier (table/column name) against allowed character pattern."""
    if not isinstance(name, str) or not re.match(r'^[a-zA-Z0-9_\.]+$', name):
        raise ValueError(f"Invalid identifier name: {name}")
    return name


def _get_duckdb_write() -> Any:
    """Write-mode DuckDB singleton -- used ONLY by sync_riskv_to_duckdb()."""
    return get_duckdb_connection(read_only=False)


def query_duckdb(sql: str, params: list = None) -> pd.DataFrame:
    """
    Execute a DuckDB SQL query and return a DataFrame.
    Opens a fresh read-only connection per call -- thread-safe for Streamlit
    multi-user / multi-tab concurrent access.
    """
    try:
        con = get_duckdb_connection(DUCKDB_PATH)
        result = con.execute(sql, params or []).df()
        return result
    except Exception as e:
        logger.error(f"[s_data_load] query_duckdb error: {e}")
        return pd.DataFrame()


def get_duckdb() -> Any:
    """DEPRECATED: use query_duckdb() for reads. Kept for backward compatibility."""
    return _get_duckdb_write()

def sync_riskv_to_duckdb() -> None:
    """Daily sync: MariaDB riskv tables → DuckDB file (Zero-Copy via MySQL extension)."""
    try:
        from src.core.cfg_base import sql_server, db_user, db_password, db_port
        from urllib.parse import quote_plus
        con = _get_duckdb_write()  # write-mode for sync
        
        # Ensure MySQL extension is loaded
        con.execute("INSTALL mysql;")
        con.execute("LOAD mysql;")
        
        # Attach MariaDB via duckdb-mysql extension safely
        u = quote_plus(str(db_user)) if db_user else ""
        p = f":{quote_plus(str(db_password))}" if db_password else ""
        server_clean = re.sub(r'[^a-zA-Z0-9_.-]', '', str(sql_server)) if sql_server else 'localhost'
        port_clean = int(db_port) if db_port else 3306
        con.execute(f"ATTACH 'mysql://{u}{p}@{server_clean}:{port_clean}/riskv' AS mariadb_riskv (TYPE MYSQL)")
        
        tables = ['ir_deposits', 'ir_swaps', 'ir_curves', 'fx_forwards', 
                  'fx_carry_analysis', 'risk_metrics', 'vol_surfaces',
                  'market_day_count_conventions', 'benchmark_rates']
        
        for table in tables:
            try:
                # Zero-copy transfer directly from MariaDB buffer into DuckDB file
                clean_table = validate_identifier(table)
                con.execute(f"CREATE OR REPLACE TABLE {clean_table} AS SELECT * FROM mariadb_riskv.{clean_table}")
                logger.info(f"[s_data_load] Zero-Copy Synced → DuckDB.{clean_table}")
            except Exception as e:
                logger.warning(f"[s_data_load] Sync warning for {table}: {e}")
        
        # Detach cleanly
        con.execute("DETACH mariadb_riskv")
        logger.info("[s_data_load] RiskV zero-copy sync to DuckDB complete.")
    except Exception as e:
        logger.error(f"[s_data_load] DuckDB zero-copy sync error: {e}")

def load_from_duckdb(table: str, conditions: str = None, params: list = None, limit: int = 10000) -> pd.DataFrame:
    """Load data from DuckDB for fast analytical queries (thread-safe read-only)."""
    clean_table = validate_identifier(table)
    sql = f"SELECT * FROM {clean_table}"
    query_params = list(params) if params else []
    if conditions:
        sql += f" WHERE {conditions}"
    sql += " LIMIT ?"
    query_params.append(int(limit))
    df = query_duckdb(sql, params=query_params)
    if not df.empty:
        logger.info(f"[s_data_load] DuckDB load: {clean_table} | {len(df)} rows")
    return df

def load_ir_curves_duckdb(ccy: Optional[str] = None, tenor: Optional[str] = None, lookback_days: int = 365) -> pd.DataFrame:
    """Load IR curves from DuckDB for curve spread calculations."""
    con = get_duckdb()
    try:
        query = """
            SELECT ccy, curve_date, tenor, zero_rate, discount_factor, forward_rate
            FROM ir_curves
            WHERE curve_date >= CURRENT_DATE - INTERVAL ? days
        """
        params = [lookback_days]

        if ccy:
            query += " AND ccy = ?"
            params.append(ccy)
        if tenor:
            query += " AND tenor = ?"
            params.append(tenor)

        query += " ORDER BY ccy, curve_date, tenor"
        df = con.sql(query, params).df()
        return df
    except Exception as e:
        logger.error(f"[s_data_load] load_ir_curves_duckdb error: {e}")
        return pd.DataFrame()

def load_fx_carry_duckdb(pair=None, lookback_days=252):
    """Load FX carry analysis from DuckDB for carry z-score calculations."""
    con = get_duckdb()
    try:
        query = """
            SELECT pair, analysis_date, carry_bps, carry_zscore, fwd_zscore, basis_zscore
            FROM fx_carry_analysis
            WHERE analysis_date >= CURRENT_DATE - INTERVAL ? DAY
        """
        params = [lookback_days]

        if pair:
            query += " AND pair = ?"
            params.append(pair)

        query += " ORDER BY pair, analysis_date"
        df = con.execute(query, params).df()
        return df
    except Exception as e:
        logger.error(f"[s_data_load] load_fx_carry_duckdb error: {e}")
        return pd.DataFrame()

def load_risk_metrics_duckdb(portfolio_id='default', lookback_days=252):
    """Load risk metrics from DuckDB for VaR calculations."""
    con = get_duckdb()
    try:
        query = """
            SELECT metric_date, var_95, var_99, cvar_95, cvar_99, max_drawdown, sharpe_ratio, sortino_ratio
            FROM risk_metrics
            WHERE portfolio_id = ?
            AND metric_date >= CURRENT_DATE - INTERVAL ? DAY
            ORDER BY metric_date
        """
        df = con.sql(query, [portfolio_id, lookback_days]).df()
        return df
    except Exception as e:
        logger.error(f"[s_data_load] load_risk_metrics_duckdb error: {e}")
        return pd.DataFrame()

# ============================================================================
# Pooled SQL Engine Manager — eliminates create_engine()/dispose() per call
# ============================================================================
_engines = {}

def _get_engine(period='D'):
    """Return a long-lived, connection-pooled SQLAlchemy engine using global pool."""
    from src.core.db_pool import get_pooled_engine
    dbname = 'pikachu_v2' if period in ('D', 'd') else 'minute_data'
    return get_pooled_engine(dbname, 'string')


_date_col_cache: dict[str, str] = {}


def _resolve_sql_date_col(engine, table_name: str) -> str:
    """Resolve the actual storage date column, cached per table."""
    if table_name in _date_col_cache:
        return _date_col_cache[table_name]
    try:
        columns = [c["name"] for c in inspect(engine).get_columns(table_name)]
        date_col = resolve_date_col(table_name, columns)
    except Exception:
        date_col = market_date_col(table_name)
    _date_col_cache[table_name] = date_col
    return date_col


class s_data_load:

    def __init__(self):
        """
        """

    @staticmethod
    def load_sql(code_, start_date_, end_date_, period='D', fld='OHLC'):
        if period == 'D':
            tbname = 'daily_prices'
            sd = np.datetime64(pd.Timestamp(start_date_).date())
            ed = np.datetime64(pd.Timestamp(end_date_).date())
        else:
            tbname = 'minute_prices'
            sd = start_date_
            ed = end_date_

        engine = _get_engine(period)
        raw_date_col = _resolve_sql_date_col(engine, tbname)
        date_col = validate_identifier(raw_date_col)
        clean_tbname = validate_identifier(tbname)
        
        # 1. Try Parquet Cache First
        try:
            from src.data.parquet_manager import load_sql_from_parquet
            df_parquet = load_sql_from_parquet(clean_tbname, code_, sd, ed)
            if df_parquet is not None and not df_parquet.empty:
                return normalize_market_frame(df_parquet, clean_tbname)
        except Exception as e:
            logger.debug(f"Parquet cache miss/error for {code_}: {e}")

        # 2. Fallback to SQL Database
        try:
            from sqlalchemy import text
            query = f"SELECT * FROM `{clean_tbname}` WHERE `symbol` = :symbol AND `field` = :field AND `{date_col}` >= :start AND `{date_col}` <= :end"
            try:
                with engine.connect() as conn:
                    res = conn.execute(text(query), {'symbol': code_, 'field': fld, 'start': sd, 'end': ed})
                    df = pd.DataFrame(res.fetchall(), columns=res.keys())
                    if not df.empty:
                        df = normalize_market_frame(df, clean_tbname)
                        logger.info(f"sdl: load_sql (unified) | symbol:{code_} | field:{fld} | shape:{df.shape} | last row: {df.index[-1]}")
                        return df
            except Exception as e:
                pass

            # Legacy table-per-ticker fallback -- date-bounded to avoid full-table-scan
            try:
                clean_code = validate_identifier(code_)
                legacy_q = f"SELECT * FROM `{clean_code}` WHERE `datetime` >= :start AND `datetime` <= :end"
                with engine.connect() as conn:
                    res = conn.execute(text(legacy_q), {"start": sd, "end": ed})
                    df = pd.DataFrame(res.fetchall(), columns=res.keys())
                    if not df.empty:
                        df = df.set_index("datetime").drop(columns=["symbol", "INST", "field"], errors="ignore")
                        for col in df.select_dtypes(['object']).columns:
                            df[col] = pd.to_numeric(df[col], errors='coerce')
                        logger.info(f"sdl: load_sql (legacy) | code:{code_} | shape:{df.shape}")
                        return df
            except Exception:
                pass
            return None
        except Exception as e:
            logger.error(f"sdl: load_sql error: {e}")
            return None

    @staticmethod
    def load_sql_bulk(codes, start_date_, end_date_, period='D', fld='OHLC'):
        if not isinstance(codes, list): codes = [codes]
        if period == 'D':
            tbname = 'daily_prices'
            sd = np.datetime64(pd.Timestamp(start_date_).date())
            ed = np.datetime64(pd.Timestamp(end_date_).date())
        else:
            tbname = 'minute_prices'
            sd = start_date_
            ed = end_date_

        engine = _get_engine(period)
        raw_date_col = _resolve_sql_date_col(engine, tbname)
        date_col = validate_identifier(raw_date_col)
        clean_tbname = validate_identifier(tbname)
        try:
            from sqlalchemy import text
            # Bulk query using IN clause for symbols
            query = f"SELECT * FROM `{clean_tbname}` WHERE `symbol` IN :symbols AND `field` = :field AND `{date_col}` >= :start AND `{date_col}` <= :end"
            try:
                with engine.connect() as conn:
                    res = conn.execute(text(query), {'symbols': tuple(codes), 'field': fld, 'start': sd, 'end': ed})
                    df_bulk = pd.DataFrame(res.fetchall(), columns=res.keys())
                    if not df_bulk.empty:
                        # Return as a dictionary of dataframes keyed by symbol
                        result = {}
                        for sym in df_bulk['symbol'].unique():
                            df_sym = df_bulk[df_bulk['symbol'] == sym].copy()
                            df_sym = normalize_market_frame(df_sym, clean_tbname)
                            result[sym] = df_sym
                        logger.info(f"sdl: load_sql_bulk | field:{fld} | tickers:{len(result)}/{len(codes)}")
                        return result
            except Exception as e:
                logger.error(f"sdl: load_sql_bulk error: {e}")
            return {}
        except Exception as e:
            logger.error(f"sdl: load_sql_bulk outer error: {e}")
            return {}

    @staticmethod
    def sql_need_upd(code_, date_=None, period_='D', fld='OHLC'):
        if date_ is None:
            date_ = dt.datetime.now()
            
        if period_ == 'D':
            tbname = 'daily_prices'
        else:
            tbname = 'minute_prices'

        engine = _get_engine(period_)
        raw_date_col = _resolve_sql_date_col(engine, tbname)
        date_col = validate_identifier(raw_date_col)
        clean_tbname = validate_identifier(tbname)
        try:
            from sqlalchemy import text
            # 1. Check Unified Table
            query = f"SELECT MAX(`{date_col}`) FROM `{clean_tbname}` WHERE `symbol` = :symbol AND `field` = :field"
            try:
                with engine.connect() as conn:
                    last_date = conn.execute(text(query), {'symbol': code_, 'field': fld}).scalar()
                    if last_date is not None:
                        return pd.Timestamp(last_date) < pd.Timestamp(date_)
            except Exception:
                pass

            # 2. Legacy Check — use MAX query, not full table load
            inspection = inspect(engine)
            if code_ in inspection.get_table_names():
                clean_code = validate_identifier(code_)
                max_q = f"SELECT MAX(`datetime`) FROM `{clean_code}`"
                try:
                    with engine.connect() as conn:
                        last_date = conn.execute(text(max_q)).scalar()
                        if last_date is not None:
                            return pd.Timestamp(last_date) < pd.Timestamp(date_)
                except Exception:
                    pass
            return True
        except Exception as e:
            logger.error(f"sdl: sql_need_upd error: {e}")
            return True
    @staticmethod
    def load_bbg(code,start_date,end_date,period="D",fld=None,bdp=False):#cy  index has pytz
        df = None
        try:
            s = re.split(r'\s+|\.',code)[-1]
            if period=="D" or period=='d':
                if fld is None:
                    clean_code = code.replace(" Curncy", "").strip()
                    if s == "Curncy" and len(clean_code) > 6:
                        target_flds = ["PX_LAST"]
                    else:
                        target_flds = bbg_dict["flds"][s]
                    logger.info(f'Requesting daily data: {code}:OHLC')
                    df = bw.bdh(code, target_flds, start_date, end_date, [], [])
                else:
                    logger.info(f'Requesting daily data: {code}:{fld}')
                    if not bdp:
                        df = bw.bdh(code, fld, start_date, end_date, [], [])
            if df is not None and not df.empty:
                if df.shape[0] > 0:
                    df.reset_index(inplace=True)
                    df.rename(columns=bbg_dict["column_dict"],inplace=True)
                    df.set_index('datetime',inplace=True)
                    logger.info(f"sdl: load_bbg | shape:{df.shape} | last row: {df.index[-1]}")
                return df
            else:
                logger.info(f"sdl: load_bbg | ticker:{code} | field:{fld} | No data returned from BBG.")
                return None
        except Exception as e:
            logger.error(f"sdl: load bbg error for [{code}:{fld}]: {e}")
            return None
    
    @staticmethod
    def load_bbg_bulk(codes, start_date, end_date, period="D", fld=None):
        if not isinstance(codes, list): codes = [codes]
        # For OHLC, fld is usually bbg_dict["flds"][s] which is a list like ['PX_OPEN', 'PX_HIGH', ...]
        # We need to normalize fields for bulk request
        try:
            if fld is None:
                # Use standard OHLC fields from first ticker's suffix
                s = re.split(r'\s+|\.', codes[0])[-1]
                clean_code = codes[0].replace(" Curncy", "").strip()
                if s == "Curncy" and len(clean_code) > 6:
                    flds = ["PX_LAST"]
                else:
                    flds = bbg_dict["flds"][s]
            else:
                flds = fld if isinstance(fld, list) else [fld]
            
            logger.info(f'Requesting bulk BBG data: {len(codes)} tickers | fields: {flds}')
            df_bulk = bw.bdh(codes, flds, start_date, end_date, [], [])
            
            if df_bulk is not None and not df_bulk.empty:
                result = {}
                # Handle MultiIndex columns (Ticker, Field)
                if isinstance(df_bulk.columns, pd.MultiIndex):
                    for ticker in df_bulk.columns.get_level_values(0).unique():
                        df_tick = df_bulk[ticker].copy()
                        df_tick.rename(columns=bbg_dict["column_dict"], inplace=True)
                        df_tick.index.name = 'datetime'
                        result[ticker] = df_tick
                elif len(codes) > 1 and len(flds) == 1:
                    # Collapsed index: Tickers as columns, single field
                    for ticker in df_bulk.columns:
                        if ticker in codes:
                            df_tick = pd.DataFrame(df_bulk[ticker])
                            df_tick.columns = [flds[0]]
                            df_tick.rename(columns=bbg_dict["column_dict"], inplace=True)
                            df_tick.index.name = 'datetime'
                            result[ticker] = df_tick
                elif len(codes) == 1:
                    df_copy = df_bulk.copy()
                    df_copy.rename(columns=bbg_dict["column_dict"], inplace=True)
                    df_copy.index.name = 'datetime'
                    result[codes[0]] = df_copy
                        
                logger.info(f"sdl: load_bbg_bulk | tickers found: {len(result)}/{len(codes)}")
                return result
            else:
                logger.info(f"sdl: load_bbg_bulk | no data returned")
                return {}
        except Exception as e:
            logger.error(f"sdl: load_bbg_bulk error: {e}")
            return {}

    @staticmethod
    def load_wind(code,start_date,end_date,period="D"):#cy
        try:
            # WindPy is run via subprocess wrapper to isolate C-library crashes
            from src.data.windpy_wrapper import fetch_wsd_df
        except ImportError:
            logger.warning("WindPy wrapper not found.")
            return
        except Exception as e:
            logger.warning(f"WindPy wrapper error: {e}")
            return
            
        if period=="D":
            try:
                if hasattr(start_date,'strftime'):
                    start_date=start_date.strftime("%Y-%m-%d")
                if hasattr(end_date,'strftime'):
                    end_date=end_date.strftime("%Y-%m-%d")
                dfw = fetch_wsd_df(code, "open,high,low,close,volume", start_date, end_date)
                if dfw.empty:
                    logger.warning("Wind API returned no data")
                    return None
                
                dfw = dfw.round(3).reset_index()
                # Use wind_dict["column_dict"] which handles uppercase Wind fields
                dfw.rename(columns=wind_dict["column_dict"],inplace=True)
                # Some fields might not get mapped if Wind returns lowercase, so let's normalize
                dfw.columns = [wind_dict["column_dict"].get(c.upper(), c) if isinstance(c, str) else c for c in dfw.columns]
                
                if 'datetime' not in dfw.columns and 'index' in dfw.columns:
                    dfw.rename(columns={'index': 'datetime'}, inplace=True)
                elif 'datetime' not in dfw.columns and len(dfw.columns) > 0:
                    # Often the first column is the date index from Wind
                    dfw.rename(columns={dfw.columns[0]: 'datetime'}, inplace=True)
                
                dfw.set_index('datetime',inplace=True)
                dfw.index = pd.to_datetime(dfw.index)
                return dfw
            except Exception as e:
                logger.error(f"sdl: load wind Error: {e}")
                return None
    @staticmethod
    def load_csv(csv_fn,csv_path=default_csv_path):  #cy if index is pd datetime index. resampleing easier
        try:
            df = pd.read_csv(csv_path+csv_fn+ ".csv",parse_dates=[0])
            assert type(df.iloc[0,0])==pd.Timestamp
            df = df.dropna()
        except Exception as e:
            logger.error("sdl.load_csv: read csv failed from "+csv_path)
            logger.error(e)
            return
        #change all bbg/wind column names into vnpy column format but not vnpy table format
        df.rename(columns=bbg_dict["column_dict"],inplace=True)
        df.rename(columns=wind_dict["column_dict"],inplace=True)
        df.columns = df.columns.map(lambda x: x.lower())
        colu_set = ['date', 'open', 'high', 'low', 'close','volume',
                   'open_int','interval', 'l' + '.*' + 's'] #dont know what l and s are for
        result_df = pd.DataFrame()
        res_col=[]
        for name in colu_set:
            try:
                y = df.columns.str.contains(name)
                if any(y):
                    result_df[name] = df.loc[:, y].iloc[:, 0]
                    df.drop(df.columns[y],axis=1,inplace=True) #to check
            except Exception as e:
                logger.error("read csv column allocation error")
                logger.error(e)
                return #只是防止CSV不具备某个参数的修正，所以不需要报错，并没有错
            # detect the freq of the file timeseries
        interval = result_df.index.to_series().diff().min()
        #remap the names back
        csv_col_mapper = {'date':'datetime','open':'open_price','high':'high_price', 'low':'low_price', 'close':'close_price',
                          'volume':'volume','open_int':'open_interest','interval':'interval'}
        result_df.rename(columns=csv_col_mapper,inplace=True)
        result_df['datetime'] = pd.to_datetime(result_df['datetime'])
        result_df.set_index('datetime',inplace=True)
        result_df=result_df.tz_localize(None)
        #result_df.columns = colu_set_name
        #result_df['datetime'] = pd.to_datetime(result_df['datetime'])
        return result_df        
    
    
    
    
    
    @staticmethod
    def load_sql1(dataset, number, start_date, end_date, engine, period):#yh
        """"
        预备工程1：从数据库获取价格数据
        rawdata: dataframe: column[0]time, high low close volume
        """
        clean_tbname = validate_identifier(dataset['name'][number])
        with engine.connect() as conn:
            res = conn.execute(text(f"SELECT `datetime`,`high_price`,`low_price`,`close_price`,`volume` FROM `{clean_tbname}` WHERE `datetime` > :start_date AND `datetime` < :end_date"), {"start_date": start_date, "end_date": end_date})
            raw_data = pd.DataFrame(res.fetchall(), columns=res.keys())
        raw_data = raw_data.drop_duplicates()  #去重复
        raw_data = c_data_prep.transform_period(raw_data, period)  #将数据变成需要的时间段格式
        if dataset["factor"][number] == "AMPLITUDE%":  #计算对应的振幅数据，如果需要的factor为振幅的话
            raw_data['AMPLITUDE%'] = (raw_data['high_price'] - raw_data['low_price']) / raw_data.loc[:, 'close_price'].shift(1)
            raw_data = raw_data.loc[:, ['datetime', 'AMPLITUDE%']]
        elif dataset["factor"][number] == "AMPLITUDE":  #计算对应的振幅数据，如果需要的factor为振幅的话
            raw_data['AMPLITUDE'] = (raw_data['high_price'] - raw_data['low_price'])
            raw_data = raw_data.loc[:, ['datetime', 'AMPLITUDE']]
        else:
            raw_data = raw_data.loc[:, ['datetime', dataset["factor"][number]]]  #不是振幅的factor我们只需要将对应的factor部分保留即可
        raw_data = raw_data.rename(columns={dataset["factor"][number]: dataset["name"][number]+"_"+dataset["factor"][number]+"_"+dataset["index"][0]})  #将列名改为对应标的的对应factor
        raw_data['datetime'] = raw_data['datetime'].apply(lambda x: x.to_pydatetime().date())
        raw_data = raw_data.dropna().reset_index(drop=True)
        return raw_data


    @staticmethod
    def load_sql_vnpy(dataset, number, start_date, end_date, engine, period):#yh
        """"
        预备工程1：从数据库获取价格数据
        rawdata: dataframe: column[0]time, high low close volume
        """
        clean_tbname = validate_identifier(dataset['name'][number])
        with engine.connect() as conn:
            res = conn.execute(text(f"SELECT `datetime`,`high_price`,`low_price`,`close_price`,`open_price`,`volume` FROM `{clean_tbname}` WHERE `datetime` > :start_date AND `datetime` < :end_date"), {"start_date": start_date, "end_date": end_date})
            raw_data = pd.DataFrame(res.fetchall(), columns=res.keys())
        raw_data = raw_data.drop_duplicates()  #去重复
        raw_data = c_data_prep.transform_period(raw_data, period)  #将数据变成需要的时间段格式
        raw_data['datetime'] = raw_data['datetime'].apply(lambda x: x.to_pydatetime().date())
        raw_data = raw_data.dropna().reset_index(drop=True)
        return raw_data
    def load_csv_vnpy(self, number, name):  # yh 这个逻辑不太对
        """
        判断是否需要读CSV，并读取CSV
        """
        if name == "Y":
            data_set = self.Y
        elif name == "X":
            data_set = self.X
        else:
            logger.warning(f"Unknown dataset: {name}")
            return None

        df = pd.read_csv(data_set['name'][number] + ".csv")
        df = df.dropna()
        df.columns = df.columns.map(lambda x: x.lower())
        try:
            df['volume'] = df['numEvents']
        except (KeyError, TypeError):
            pass
        try:
            df['datetime'] = df['date']
        except (KeyError, TypeError):
            pass
        try:
            df['datetime'] = df['time']
        except (KeyError, TypeError):
            pass
        try:
            df['datetime'] = df['datetime'].apply(
                lambda x: datetime.strptime(str(x).split('+')[0], '%Y-%m-%d %H:%M:%S')
            ) - timedelta(hours=float(str(df['time'][0]).split('+')[1][0:2]))
        except (KeyError, TypeError, ValueError):
            pass

        colu_set = ['symbol', 'exchange', 'date', 'interval', 'volume',
                   'open_interest', 'open', 'high', 'low', 'l' + '.*' + 's']
        result_df = pd.DataFrame(columns=colu_set)
        for col_name in colu_set:
            try:
                result_df[col_name] = df.loc[:, df.columns.str.contains(col_name)].iloc[:, 0]
            except (KeyError, TypeError):
                pass

        colu_set_name = ['symbol', 'exchange', 'datetime', 'interval', 'volume',
                        'open_interest', 'open_price', 'high_price', 'low_price', 'close_price']
        result_df.columns = colu_set_name
        result_df['symbol'] = data_set['name'][number]
        result_df['datetime'] = pd.to_datetime(result_df['datetime'], format="%Y-%m-%d %H:%M:%S")
        return result_df

    def csv_fil(self, data_set, index, number):
        try:
            set_data = self.Y if index == "Y" else self.X
            raw_data = c_data_prep.transform_period(data_set, self.period)
            raw_data['datetime'] = raw_data['datetime'].apply(lambda x: x.to_pydatetime().date())
            raw_data = raw_data.loc[:, ['datetime', set_data['factor'][number]]]
            raw_data = raw_data.rename(columns={
                set_data['factor'][number].lower(): set_data['name'][number] + "_" + set_data['factor'][number] + "_" + set_data['index'][0]})
            return raw_data
        except (KeyError, TypeError, AttributeError) as e:
            logger.warning(f"(warning): there is no the {getattr(self.Y, 'factor', [''])[0]} in your CSV - {e}")
            return None

    @staticmethod
    def data_to_vnpy(data_set, symbol, interval):
        from src.core.cfg_base import VNPY_DB_URL

        if len(data_set.columns) == 6:
            data_set['symbol'] = symbol.split('.')[0]
            data_set['open_interest'] = 0
        data_set['exchange'] = "LOCAL"
        if interval == "1min":
            data_set['interval'] = "1m"
        else:
            data_set['interval'] = "d"

        data_set = data_set.fillna(0)
        info = pd.DataFrame()
        info.loc[0, 'symbol'] = symbol.split('.')[0]
        info.loc[0, 'exchange'] = data_set.iloc[0, 1]
        info.loc[0, 'interval'] = data_set.iloc[0, 3]
        info.loc[0, 'count'] = len(data_set)
        info.loc[0, 'start'] = data_set['datetime'].min()
        info.loc[0, 'end'] = data_set['datetime'].max()
        from src.core.db_pool import get_pooled_engine
        engine = get_pooled_engine(VNPY_DB_URL, 'custom')
        info.to_sql(name='dbbaroverview', con=engine, if_exists='append', index=False)
        data_set.to_sql(name='dbbardata', con=engine, if_exists='append', index=False)

  
