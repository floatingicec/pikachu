# -*- coding: utf-8 -*-
"""
Created on Wed Jul  8 18:32:42 2020

@author: carso
"""

import blpapi
import pdblp
import api_bloomberg_legacy as bw

import talib as ta
import pandas as pd
import numpy as np
import datetime as dt
import demark as dm
import matplotlib.pyplot as plt


time_end = dt.datetime.now()
time_start = time_end - dt.timedelta(days=90)
t2 = time_end.strftime("%Y%m%d")
t1 = time_start.strftime("%Y%m%d")

#get bloomberg weekly stock data

con = pdblp.BCon(debug=False,port=8194, timeout=5000)
con.start()
#
tickers_ = ['HI1 Index','HC1 Index','XU1 Index','3188 HK Equity','700 HK Equity','SPX Index','CCMP Index','NKY Index','CNH Curncy','SGD Curncy','JPY Curncy','AUDJPY Curncy','EURJPY Curncy','EUR Curncy','AUD Curncy','BBDXY Index','LACI Index','ADXY Index','CCSWNI5 Curncy','GCNY10YR Index','USSW10 Curncy','XAU Curncy']
flds_ = ['PX_LAST']
elms_ = [('periodicitySelection','DAILY')]
df_c = con.bdh(tickers_,flds_, t1,t2,elms_,longdata=False)
df_c.columns = df_c.columns.get_level_values(0)

flds_ = ['PX_LOW']
df_l = con.bdh(tickers_,flds_, t1,t2,elms_,longdata=False)
df_l.columns = df_l.columns.get_level_values(0)

flds_ = ['PX_HIGH']
df_h = con.bdh(tickers_,flds_, t1,t2,elms_,longdata=False)
df_h.columns = df_h.columns.get_level_values(0)
con.stop()

df_results = pd.DataFrame({'ticker':[],'Demark':[],'Demark T-1':[],'Demark CD':[]})
for x in tickers_:
    dm_series = dm.td_cd(df_h[x],df_l[x],df_c[x])
    df_results=df_results.append({'ticker':x,'Demark':dm_series[0][-1],'Demark T-1': dm_series[0][-2],'Demark CD': dm_series[1][-1]},ignore_index=True)



#table
ax = plt.subplot(111,frame_on=True)
ax.xaxis.set_visible(False)
ax.yaxis.set_visible(False)
pd.plotting.table(ax,df_results)
plt.savefig('png\multi_dm.png',dpi = 100,bbox_inches='tight')

