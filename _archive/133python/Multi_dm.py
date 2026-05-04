# -*- coding: utf-8 -*-
"""
Created on Wed Jul  8 18:32:42 2020

@author: carso
"""
import sys
sys.path.append('S:/python')
import blpapi
import pdblp

import talib as ta
import pandas as pd
import numpy as np
import datetime as dt
import demark as dm
import matplotlib.pyplot as plt
import api_bloomberg as bw
#ideally seggregate by asset class. each list with 1 asset class

time_end = dt.datetime.now()
time_start = time_end - dt.timedelta(days=23)
t2 = time_end.strftime("%Y%m%d")
t1 = time_start.strftime("%Y%m%d")

#get bloomberg weekly stock data

con = pdblp.BCon(debug=False,port=8194, timeout=10000)
con.start()
#
tick_ = ['CMDIBASS Comdty','CMDIPCSS Comdty','ASFXSGD Index']
tickers_ = ['HI1 Index','HC1 Index','XU1 Index','3188 HK Equity','700 HK Equity','KMA Index','SPX Index','NK1 Index','CCMP Index','NVDA US Equity','KWEB US Equity']
tickers_.extend(['CNH Curncy','KRW Curncy','NTN+1M Curncy','SGD Curncy','THB Curncy','PPN+1M Curncy','JPY Curncy','AUDJPY Curncy','EURJPY Curncy','EUR Curncy','GBP Curncy','AUD Curncy','NZD Curncy','ILS Curncy','BBDXY Index'])
tickers_.extend(['CCSWNI5 Curncy','GCNY5YR Index','KWSWNI2 Curncy','KWSWNI5 Curncy','USOSFR10 Curncy','USGGBE10 Index','USSWIT1 Curncy','.US2S10 Index','.USSF2510 Index','SDSOA5 Curncy','JB1 Comdty','HYG US Equity'])
tickers_.extend(['XAU Curncy','XAUTHB Curncy','GC1 Comdty','XAG Curncy','HG1 Comdty','LA1 Comdty','CO1 Comdty','XBTUSD Curncy','XETUSD Curncy'])
flds_ = ['PX_LAST']
#tickers_.append(tick_)
elms_ = [('periodicitySelection','DAILY')]
df_x = con.bdh(tickers_,flds_, t1,t2,elms=elms_,ovrds=[],longdata=False)
df_x.columns = df_x.columns.get_level_values(0)
con.stop()

#df_x = bw.bdh(tickers_, flds_, time_start, time_end, [],[])
df_results = pd.DataFrame(index=tickers_,columns=['T','PX_LAST','Demark','Demark T-1'])
dfc =['T','PX_LAST','Demark','Demark T-1']
for x in tickers_:
    c_col = df_x[x].dropna()
    dm_series = dm.td_sequential(c_col)
    df_results[dfc[0]][x]= c_col.index[-1]
    df_results[dfc[1]][x]= c_col[-1].round(4)
    df_results[dfc[2]][x]= dm_series[-1]
    df_results[dfc[3]][x]= dm_series[-2]
    
df_results[dfc[0]] = df_results[dfc[0]].apply(lambda x : pd.to_datetime(x).date())
df_results[dfc[2]]= pd.to_numeric(df_results[dfc[2]], downcast='integer')
df_results[dfc[3]]= pd.to_numeric(df_results[dfc[3]], downcast='integer')
df_results.to_csv('csv/Multi_dm.csv')

#table
ax = plt.subplot(111,frame_on=True)
ax.xaxis.set_visible(False)
ax.yaxis.set_visible(False)
pd.plotting.table(ax,df_results)
plt.savefig('png\multi_dm.png',dpi = 100,bbox_inches='tight')

