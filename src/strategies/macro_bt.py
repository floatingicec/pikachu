# -*- coding: utf-8 -*-
"""
Created on Sun Jul  5 10:12:20 2020

@author: carso
"""

import blpapi
import pdblp

import talib as ta
import pandas as pd
import numpy as np
import datetime as dt
import logging

logger = logging.getLogger(__name__)

csv_date = "S:/python/csv/quadwitch.csv"
date_list=""
try:
    date_list = pd.read_csv(csv_date)
except OSError as err:
    logger.error("OS error: {0}".format(err))
except Exception as e:
    logger.error(f"other error: date csv error: {e}")

time_end = dt.datetime.now()
time_start = time_end - dt.timedelta(days=365*10)
t2 = time_end.strftime("%Y%m%d")
t1 = time_start.strftime("%Y%m%d")

#get bloomberg weekly stock data
bb_host='localhost'
bb_port=8194
con = pdblp.BCon(host=bb_host,debug=False,port=bb_port, timeout=8000)
con.start()

#prepare criteria df
tickers_ = ['DXY Curncy']
tg_tickers_ = ['DXY Curncy']
eqflds_ = ['PX_LAST','PX_VOLUME','OPEN_INT','PR052','PR058']
fxflds_ = ['PX_LAST','PR051','PR052','PR058']
elms_ = [('periodicitySelection','DAILY')]
df_condition = con.bdh(tickers_,eqflds_, t2+'-10CY',t2,elms_,longdata=False)
df_condition.columns = df_condition.columns.get_level_values(1)

#rename column
df_condition.rename(columns={"PR051":"CHG_NH1","PR052":"CHG_H1","PR058":"CHG_H5"},inplace=True)



df_condition['CHG_F1']=(df_condition.PX_LAST.shift(-1)/df_condition.PX_LAST-1)*100
df_condition['CHG_F5']=(df_condition.PX_LAST.shift(-5)/df_condition.PX_LAST-1)*100
df_condition['CHG_F10']=(df_condition.PX_LAST.shift(-10)/df_condition.PX_LAST-1)*100
df_condition['CHG_F30']=(df_condition.PX_LAST.shift(-30)/df_condition.PX_LAST-1)*100
df_condition['CHG_F90']=(df_condition.PX_LAST.shift(-90)/df_condition.PX_LAST-1)*100

#filter
df_filter1 = df_condition[df_condition['CHG_H1']<=-0.7]
#df_filter1 = df_condition[df_condition.index.isin(date_list.iloc[:,0].tolist())]

#prepare target analysis df

df_target = con.bdh(tg_tickers_,fxflds_, t2+'-10CY',t2,elms_,longdata=False)
df_target.columns = df_target.columns.get_level_values(1)
con.stop()
#rename column
df_target.rename(columns={"PR051":"CHG_NH1","PR052":"CHG_H1","PR058":"CHG_H5"},inplace=True)
df_target['CHG_B2']=(df_target.PX_LAST/df_target.PX_LAST.shift(2)-1)*100
df_target['CHG_B1']=(df_target.PX_LAST/df_target.PX_LAST.shift(1)-1)*100
df_target['CHG_F1']=(df_target.PX_LAST.shift(-1)/df_target.PX_LAST-1)*100
df_target['CHG_F5']=(df_target.PX_LAST.shift(-5)/df_target.PX_LAST-1)*100
df_target['CHG_F10']=(df_target.PX_LAST.shift(-10)/df_target.PX_LAST-1)*100
df_target['CHG_F30']=(df_target.PX_LAST.shift(-30)/df_target.PX_LAST-1)*100
df_target['CHG_F90']=(df_target.PX_LAST.shift(-90)/df_target.PX_LAST-1)*100

#df = df_target.filter(df_filter1.index,axis=0).drop(df_target.columns[0:4],axis=1).round(2)
df = df_target.filter(df_filter1.index,axis=0).round(2)
logger.info(df.describe())