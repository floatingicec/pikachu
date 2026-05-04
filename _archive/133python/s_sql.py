# -*- coding: utf-8 -*-
"""
Created on Sat Jan 22 20:59:35 2022

@author: carso
"""

import pandas as pd
import numpy as np
import datetime as dt

from sqlalchemy import create_engine, text,event, MetaData, Table, VARCHAR, TIMESTAMP, Date, DateTime, Boolean, Column, Integer, String , Float, inspect, text
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker
import sqlalchemy.orm as orm
import sys
sys.path.append('S:/python')
#import pymysql
import mariadb
Base = orm.declarative_base()
import os.path
from cfg_base import sql_string, sql_maria,sql_fast, bbg_code_dict , bbg_cm_dict , bbg_eq_dict, bbg_fx_dict, bbg_fi_dict
import time as tm

#sql_string = "mysql+mysqlconnector://Dbuser:Dbpw!23456@nas-cy:3307/"
#sql_string  = sql_fast
#sql_string = sql_maria
def update_daily(code_,csv_=None,dfin_=None,mode_='i'):
    
    dbname_ = 'daily_data'
    tbname_ = code_
    

    if dfin_ is None:
        try:
            df_upd = pd.read_csv(csv_).set_index('datetime')
            df_upd.index = pd.to_datetime(df_upd.index)
            df_upd['INST'] = tbname_
        except:
            print(f'update_daily: {code_} load csv fail')
            return
    else:
        df_upd = dfin_.copy()
        df_upd['INST'] = tbname_
    
    engine = create_engine(f"{sql_string}{dbname_}",echo=False)
    #fast_executemany=Truez.pvplot1()
    try:
        
        df_sql = pd.read_sql_table(tbname_,engine).set_index('datetime')
    except:
        print(f'update_daily: {code_} table not found.creating new')
        df_sql = pd.DataFrame()
        
    
    try:
        if not df_sql.empty:
            assert (sorted(df_upd.columns)==sorted(df_sql.columns))
            if df_sql.index.max() > df_upd.index.max():
                print(f"update_daily: {code_} alert - update file might be older than sql")
    except Exception as e:
        print(f'update_daily: {code_} #col mismatch')
        print(e)
        print("input "+str(df_upd.columns))
        print("sql "+str(df_sql.columns))
        return
    try:
        # if df_sql.shape[0]>1:
        #     assert (df_sql.index[1]-df_sql.index[0]) == (df_upd.index[1]-df_upd.index[0])
        if df_sql.shape[0]>10 and df_upd.shape[0]>10:
            assert min(np.diff(df_sql.index[0:10])) == min(np.diff(df_upd.index[0:10])) 
    except Exception as e:
        print(f"update_daily: {code_} data freq mismatch")
        return
  
    
    if mode_== 'i':
        df_sql1=df_sql.combine_first(df_upd)
      
    elif mode_== 'u':
        #df_sql1=df_sql.update(df_upd)
        df_sql1=df_sql.combine_first(df_upd)#get the combined indice
        df_sql1.update(df_upd)
        
    try:
        assert not df_sql1.equals(df_sql)
    except Exception as e:
            print(f"update_daily: {code_} data unch from sql")
            return
    #df_sql1 = df_sql1.drop_duplicates() 
    #this line is problematic it remove data that unchanged
    tic = tm.time()
    if not df_sql.empty:
        df_sql.to_sql(tbname_+'_1',engine,if_exists='replace', chunksize= 5000, method='multi')
    df_sql1.to_sql(tbname_,engine,if_exists='replace',chunksize= 5000, method='multi')
    if not df_sql.empty:
        print(f'update_daily7: {tbname_} updated \n {df_sql1.columns}\nbefore:{df_sql.shape} {df_sql.index[-1]} \nafter:{df_sql1.shape} {df_sql1.index[-1]}')
    else:
        print(f'update_daily8: {tbname_} updated \n {df_sql1.columns}\n\tafter:{df_sql1.shape} {df_sql1.index[-1]}')
    toc= tm.time()
    print(f'update_daily9: {code_} time used {str(round(toc-tic,2))}s')
    engine.dispose()
    return


def update_minute(code_,csv_=None,dfin_=None,mode_='i'):
    #psu update with csv or dataframe, first mode is df
    #check if database exist, check if code are the same in database
    #
    
    dbname_ = 'minute_data'
    tbname_ = code_
    tic= tm.time()
    #read dfin or csv

    if dfin_ is None:
        try:
            df_upd = pd.read_csv(csv_).set_index('datetime')
            if 'volume' in df_upd.columns and 'volumee' in df_upd.columns:
                if np.isnan(df['volume'][0]):
                    df=df.drop(['volume'],axis=1)
                    df.rename(columns={'volumee':'volume'},inplace=True)
                else:
                    df_upd = df_upd.drop('volumee',1)
          
            df_upd.rename(columns={'volumee':'volume'},inplace=True)    
            df_upd.index = pd.to_datetime(df_upd.index).tz_localize(None)
            df_upd['INST'] = tbname_
        except Exception as e:
            print(f'update_minute1: {code_} load csv fail')
            return
    else:
        df_upd = dfin_.copy()
        df_upd['INST'] = tbname_
    #read sql
    engine = create_engine(f"{sql_string}{dbname_}",echo=False)
    session = sessionmaker(engine)
    conn=engine.connect().execution_options(autocommit=True)
    try:
        #df_sql = pd.read_sql_table(code_,engine).set_index('datetime')
        df_sql = pd.concat(pd.read_sql(f"select * from `{code_}`",conn,chunksize=10000)).set_index('datetime')
        engine.dispose()
    except:
        print(f'update_minute2: {code_} table not found. Creating new...')
        df_sql = pd.DataFrame()
        engine.dispose()
    #input checks
    try:
        if not df_sql.empty:
            assert (sorted(df_upd.columns)==sorted(df_sql.columns))
            if df_sql.index.max() > df_upd.index.max():
                print(f"update_minute3: {code_} alert - update file might be older than sql")
    except Exception as e:
        print(f'update_minute4: {code_} #col mismatch')
        print(e)
        #print("input "+str(df_upd.columns))
        #print("sql "+str(df_sql.columns))
        engine.dispose()
        return
    try:
        # if df_sql.shape[0]>1:
        #     assert (df_sql.index[1]-df_sql.index[0]) == (df_upd.index[1] - df_upd.index[0])
        if df_sql.shape[0]>10 and df_upd.shape[0]>10:
            assert min(np.diff(df_sql.index[0:10])) == min(np.diff(df_upd.index[0:10]))

    except Exception as e:
        print(f"update_minute5: {code_} data freq mismatch")
        engine.dispose()
        return
    
    if mode_== 'i':
        df_sql1=df_sql.combine_first(df_upd)
      
    elif mode_== 'u':
        df_sql1=df_sql.update(df_upd)
    try:
        assert not df_sql1.equals(df_sql)
    except Exception as e:
        print(f"update_minute6: {code_} data unch from sql")
        engine.dispose()
        return
    
    toc = tm.time()
    print(f'update_minute7: {code_} time before writing to db {str(round(toc-tic,2))}s')
    tic = tm.time()
    
    conn=engine.connect().execution_options(autocommit=True)
    #breakpoint()
    if not df_sql.empty:    
        df_sql.to_sql(tbname_+'_1',conn,if_exists = 'replace',chunksize=5000,method='multi')
    toc = tm.time()
    print(f'update_minute8-1: {code_} time for backup {str(round(toc-tic,2))}s')
 
    tic = tm.time()
    #breakpoint()
    df_sql1.to_sql(tbname_,conn,if_exists='replace',chunksize=5000,method='multi')
    toc = tm.time()
    print(f'update_minute8-2: {code_} time for uploading combined {str(round(toc-tic,2))}s')
    if not df_sql.empty:
        print(f'update_minute8: {tbname_} updated \n {df_sql1.columns}\n\tbefore:{df_sql.shape} {df_sql.index[-1]} \n\tafter:{df_sql1.shape} {df_sql1.index[-1]}')
    else:
        print(f'update_minute8: {tbname_} updated \n {df_sql1.columns}\n\tafter:{df_sql1.shape} {df_sql1.index[-1]}')
    engine.dispose()
    toc= tm.time()
    print(f'update_minute9: {code_} total time used {str(round(toc-tic,2))}s')
    return

def updateall(mode='D'):
    #for all in minute_data
    #find out the last row date
    #bbwrap get latest data
    #merge
    dbname_ = 'daily_data'
    l  = ['NQ1']
    #l = list(bbg_code_dict.keys())
    import api_bloomberg as bw
    from cfg_base import bbg_column_dict
    engine = create_engine(f"{sql_string}{dbname_}",echo=False)
    from cfg_base import bbg_rev_col_dict
    for i in l:
        try:
            tb = pd.read_sql_table(bbg_code_dict[i],engine).drop(['INST'],axis=1).set_index('datetime')
        except Exception as e:
            print(e)
            print(f"updateall : {i} read sql failed")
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
                print(e)
    return

def updateallm_csv():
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

def sql_tbl(read_=False,update_=False,last_upd_=False,dbname_=None,tbname_=None,dfin_=None):   #mode read / update 
    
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
        print(e)
        return None
    if read_ or last_upd_:
        if last_upd_:
            engine.dispose()
            return tb.index[-1]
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
                print(f'sql_tbl: {dbname_} #col mismatch')
                print(e)
                print("input "+str(dfin_.columns))
                print("sql "+str(tb.columns))
                engine.dispose()
                return None
            dfout=tb.combine_first(dfin_)
            dfout = dfout.drop_duplicates()
            dfout.to_sql(dbname_,engine,if_exists = 'replace',chunksize=1000,method='multi')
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
    dbname_='daily_data'
    period_='D'
    engine = create_engine(f"{sql_string}{dbname_}",echo=False)
    x= engine.table_names()
    print(x)
    return

def show_tablesm():
    dbname_='minute_data'
    period_='D'
    engine = create_engine(f"{sql_string}{dbname_}",echo=False)
    x= engine.table_names()
    print(x)
    return

def update_bbgd():
    from s_data_load import s_data_load as sdl
    dbname_='daily_data'
    period_='D'
    engine = create_engine(f"{sql_string}{dbname_}",echo=False)
 
    # Session = sessionmaker(bind = engine)
    # session = Session()
    # result = session.query(d_table).all()
    teny = dt.date.today() - dt.timedelta(days=3650)
    inspection = inspect(engine)
    x= inspection.get_table_names()
    x1=[y for y in x if '_1' not in y]
    for tb in x1[1:-1]:
        try:
            df = pd.read_sql_table(tb, engine, parse_dates =['datetime'],columns=['datetime'])
            first_date = df.iloc[0,0]
            last_date = df.iloc[-1,0]
            if last_date.date() < dt.date.today():
                sql_col = list(pd.read_sql(f'SHOW COLUMNS FROM `{tb}`',engine).iloc[1:,0])
                #at this point should have datetime index removed and then #INST still there
                upd_df = sdl.load_bbg(tb,last_date.to_pydatetime() if first_date.date() < teny else teny,dt.datetime.now(),period_)
                if not upd_df is None:
                        upd_df.rename(columns={'volumee':'volume'},inplace=True)
                        if period_=='D':
                            # upd_df = upd_df.drop('volume',axis=1,errors='ignore')
                            sql_col.remove("INST")
                            upd_df = upd_df[sql_col]
                            update_daily(code_=tb,dfin_=upd_df,mode_='i')
        except Exception as e:
            print(e)
            continue
    return

def update_bbgm():
    from s_data_load import s_data_load as sdl
    dbname_='minute_data'
    period_='m'
    engine = create_engine(f"{sql_string}{dbname_}",echo=False)
    with engine.connect().execution_options(autocommit=True) as conn:
        inspection= inspect(conn)
        # Session = sessionmaker(bind = engine)
        # session = Session()
        # result = session.query(d_table).all()
        dlimit = dt.datetime.now() - dt.timedelta(days=140)
        x= inspection.get_table_names()
        x1=[y for y in x if '_1' not in y]
        engine.dispose()
        #
    for tb in x1:
        try:
            print(f"update_bbgm1: : {tb}")
            engine = create_engine(f"{sql_string}{dbname_}",echo=False)
            conn=engine.connect().execution_options(autocommit=True)
            #breakpoint()
            #df = pd.read_sql_table(tb,engine, parse_dates=['datetime'],columns=['datetime'])
            #df = pd.concat([x for x in pd.read_sql(f"select * from `{tb}`", engine, parse_dates=['datetime'],columns=['datetime'],chunksize=10000)])
            query = f"SELECT * FROM `{tb}` ORDER BY datetime"
            df = pd.concat(pd.read_sql(query, engine,parse_dates=['datetime'], chunksize=10000))
            first_date = df.iloc[0,0]
            last_date = df.iloc[-1,0]
            if last_date < dt.datetime.now():
                #INST removed
                sql_col = list(pd.read_sql(f'SHOW COLUMNS FROM `{tb}`', engine).iloc[1:,0])
                print(f"update_bbgm2: : {tb}")
                #breakpoint()
                upd_df = sdl.load_bbg(tb,last_date.to_pydatetime() if first_date < dlimit else dlimit,dt.datetime.now(),period_)
                if not upd_df is None:
                        upd_df.rename(columns={'volumee':'volume'},inplace=True)
                        sql_col.remove("INST")
                        upd_df = upd_df[sql_col]
                        upd_df.index=upd_df.index.tz_localize(tz=None)   
                        engine.dispose()
                        update_minute(code_=tb,dfin_=upd_df,mode_='i')
        except Exception as e:
            engine.dispose()
            print(e)
            continue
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
    for (k,v) in fxm.items():
        if v.exists():
            #update_minute(k,v)
            
            t= Thread(target=update_minute,args=(k,v),daemon=True)
            threads.append(t)
            t.start()
            t.join()
    # x=Thread(target=bbg_dl,args=(l,time_start,time_end,1),daemon=True)
    # threads.append(x)
    # x.start()
    # x.join()            
    
    fxd= dict(zip(fxv,lpd))
    for (k,v) in fxd.items():
        if v.exists():
            update_daily(k,v)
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
  