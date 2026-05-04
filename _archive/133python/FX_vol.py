# -*- coding: utf-8 -*-
"""
Created on Thu Jul 30 17:34:38 2020

@author: carso
"""
import sys
sys.path.append("S:/python")
import blpapi
import pdblp
import api_bloomberg as bw
import os
import talib as ta
import pandas as pd
import numpy as np
import datetime as dt
import demark as dm

import matplotlib.pyplot as plt
#from cfg_base import sql_string
from cfg_base import sql_maria
from s_sql import sql_tbl
time_end = dt.datetime.now()
time_start = time_end - dt.timedelta(days=365)
t2 = time_end.strftime("%Y%m%d")
t1 = time_start.strftime("%Y%m%d")

dbname = "FXVOL"
os.chdir('S:/python')
#build the list

ccy_ = ['USDCNH','USDHKD','USDINR','USDIDR','USDTWD','USDKRW','USDTHB','USDSGD','USDPHP']
ccy_.extend(['EURUSD','GBPUSD','AUDUSD','NZDUSD','USDJPY','EURJPY','USDCAD','XAUUSD'])
ccy_.extend(['USDMXN','USDTRY','USDRUB','USDNOK','USDPLN','USDBRL','USDZAR','EURPLN'])
#ccy_ = sorted(ccy_)  sort if not using new wrapper

param_ = ['V1M Curncy','H1M Curncy']
comparables_ = [['V1M Curncy','H1M Curncy'],['V2W Curncy','V1M Curncy'],['V1M Curncy','V3M Curncy']]
str_comp_ = []
#y = [str_comp_.extend(l) for l in comparables_ ]
str_comp_ =  list(set(str_comp_))

tickers_ = []
for x in ccy_:
    for y in param_:
        tickers_.append(x+y)

param_len = len(param_)
comp_len = len(comparables_)
#get from bbg

#con = pdblp.BCon(debug=False,port=8194, timeout=5000)
#con.start()
flds_ = ['PX_LAST']
elms_ = [('periodicitySelection','DAILY')]


#can add sql here.
t = sql_tbl(last_upd_=True,dbname_=dbname)
tb = sql_tbl(read_=True,dbname_=dbname)
#df_x = bw.bdh(tickers_,flds_,t,dt.date.today(),[],[],elms_)
df_x = bw.bdh(tickers_,flds_,t-dt.timedelta(days=3),dt.date.today(),[],[],elms_)
df_x = tb.combine_first(df_x)
sql_tbl(update_=True,dbname_=dbname,dfin_=df_x)


#df_x = bw.bdh(tickers_,flds_,time_start,time_end,[],[],elms_)

try:
    df_x.to_csv('csv/FX_vol.csv')
except IOError as e:
    print(e)
#organize result
pd.set_option('mode.chained_assignment', None)
i = 0
df_results = pd.DataFrame({'Ccy':[],'Vol':[],'CoD':[],'HistV':[],'DIFF':[],'70A':[],'70SD':[],'70Z':[],'252A':[],'252SD':[],'252Z':[]})
for x in ccy_:
    df_slice = np.round(df_x.iloc[:,i*2:i*2+param_len],decimals=2)
    df_slice['CoD'] = np.round(df_slice[df_slice.columns[0]].diff(),decimals=2)
    df_slice['DIFF'] = np.round(df_slice[df_slice.columns[0]]-df_slice[df_slice.columns[1]],decimals=2)
    df_slice['70DA'] = np.round(df_slice['DIFF'].rolling(70).mean().dropna(),decimals=2)
    df_slice['70SD'] = np.round(df_slice['DIFF'].rolling(70).std().dropna(),decimals=2)
    df_slice['252DA'] = np.round(df_slice['DIFF'].rolling(252).mean().dropna(),decimals=2)
    df_slice['252SD'] = np.round(df_slice['DIFF'].rolling(252).std().dropna(),decimals=2)
    ccy_arr= np.round(df_slice.iloc[-1].values,decimals=2)
    for j in np.arange(0,len(df_slice.columns.values),1):
        ccy_arr[j] = df_slice[df_slice.columns[j]].loc[df_slice[df_slice.columns[j]].last_valid_index()]
    ccy_70z = np.round((ccy_arr[2] - ccy_arr[3])/ccy_arr[4],decimals=2)
    ccy_252z = np.round((ccy_arr[2] - ccy_arr[5])/ccy_arr[6],decimals=2)
    r = {'Ccy':x,'Vol':ccy_arr[0],'CoD':ccy_arr[2],'HistV': ccy_arr[1],'DIFF':ccy_arr[3],'70A':ccy_arr[4],'70SD':ccy_arr[5],'70Z':ccy_70z,'252A':ccy_arr[6],'252SD':ccy_arr[7],'252Z':ccy_252z}.values()
    df_results.loc[str(i)]=list(r)
    i=i+1

df_results = df_results.sort_values([df_results.columns[4],df_results.columns[7]], ascending =False)
df_results.index= np.arange(0,len(df_results.index),1)
#table
plt.figure(figsize=(8,3))
ax = plt.subplot(111,frame_on=True)
ax.xaxis.set_visible(False)
ax.yaxis.set_visible(False)
table = pd.plotting.table(ax,df_results)
table.auto_set_font_size(False)
table.set_fontsize(9)
plt.savefig('png\FX_vol.png',dpi = 100,bbox_inches='tight')
plt.clf()
plt.cla()
plt.gcf().clear()
