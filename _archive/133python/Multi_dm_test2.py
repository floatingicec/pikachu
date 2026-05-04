# -*- coding: utf-8 -*-
"""
Created on Wed Jul  8 18:32:42 2020

@author: carso
"""

import blpapi
import pdblp

import talib as ta
import pandas as pd
import numpy as np
import datetime as dt
import demark as dm
import matplotlib.pyplot as plt

#ideally seggregate by asset class. each list with 1 asset class

time_end = dt.datetime.now()
time_start = time_end - dt.timedelta(days=30)
t2 = time_end.strftime("%Y%m%d")
t1 = time_start.strftime("%Y%m%d")

#get bloomberg weekly stock data

con = pdblp.BCon(debug=False,port=8194, timeout=10000)
con.start()
#
tickers_ = ['HI1 Index','HC1 Index','XU1 Index','3188 HK Equity','700 HK Equity','KMA Index','SPX Index','CCMP Index','CNH Curncy','KRW Curncy','SGD Curncy','THB Curncy','JPY Curncy','AUDJPY Curncy','EURJPY Curncy','EUR Curncy','GBP Curncy','AUD Curncy','NZD Curncy','LACI Index','ILS Curncy','BBDXY Index','ADXY Index','CCSWNI5 Curncy','USSW10 Curncy','USGGBE10 Index','XAU Curncy','GC1 Comdty','XAG Curncy','CMDIBASS Comdty','CMDIPCSS Comdty','XBTUSD Curncy']
flds_ = ['PX_LAST']
elms_ = [('periodicitySelection','DAILY')]
df_x = con.bdh(tickers_,flds_, t1,t2,elms_,longdata=False)
df_x.columns = df_x.columns.get_level_values(0)
con.stop()

df_results = pd.DataFrame(index=tickers_,columns=['T','Demark','Demark T-1'])
dfc =['T','Demark','Demark T-1']
for x in tickers_:
    c_col = df_x[x].dropna()
    dm_series = dm.td_sequential(c_col)
    df_results[dfc[0]][x]= c_col.index[-1]
    df_results[dfc[1]][x]= dm_series[-1]
    df_results[dfc[2]][x]= dm_series[-2]
    
df_results[dfc[0]] = df_results[dfc[0]].apply(lambda x : pd.to_datetime(x).date())
df_results['Demark']= pd.to_numeric(df_results['Demark'], downcast='integer')
df_results['Demark T-1']= pd.to_numeric(df_results['Demark T-1'], downcast='integer')
df_results.to_csv('csv/Multi_dm_t2.csv')

#table
ax = plt.subplot(111,frame_on=True)
ax.xaxis.set_visible(False)
ax.yaxis.set_visible(False)
pd.plotting.table(ax,df_results)
plt.savefig('png\multi_dm_t2.png',dpi = 100,bbox_inches='tight')

