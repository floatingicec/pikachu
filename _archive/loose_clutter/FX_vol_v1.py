# -*- coding: utf-8 -*-
"""
Created on Thu Jul 30 17:34:38 2020

@author: carso
"""

import blpapi
import pdblp
import api_bloomberg_legacy as bw
import os
import talib as ta
import pandas as pd
import numpy as np
import datetime as dt
import demark as dm
import matplotlib.pyplot as plt

time_end = dt.datetime.now()
time_start = time_end - dt.timedelta(days=365)
t2 = time_end.strftime("%Y%m%d")
t1 = time_start.strftime("%Y%m%d")


os.chdir('S:/python')
#build the list

ccy_ = ['USDCNH','USDHKD','USDINR','USDIDR','USDTWD','USDKRW','USDTHB','USDSGD','USDPHP']
ccy_.extend(['EURUSD','AUDUSD','GBPUSD','NZDUSD','USDJPY','USDCAD','XAUUSD','XAGUSD'])
ccy_.extend(['USDMXN','USDTRY','USDRUB','USDNOK','USDPLN','USDBRL','USDZAR'])
#ccy_ = sorted(ccy_)  sort if not using new wrapper

comparables_ = [['H1M','V1M'],['V2W','V1M'],['V1M','V3M']]
bbg_type = ' Curncy'
str_comp_ = []
y = [str_comp_.extend(l) for l in comparables_ ] #str_comp_ is the straightened list with dup
param_ =  list(set(str_comp_)) #param_ is removed duplicate

tickers_ = []
for x in ccy_:
    for y in param_:
        tickers_.append(x+y+bbg_type)

df_results_col = ['Ccy']
for x in comparables_:
    p = x[0]+'v'+x[1]
    df_results_col.extend([p,'66A','66Z','252A','252Z'])

param_len = len(param_)
comp_len = len(comparables_)



#get from bbg

#con = pdblp.BCon(debug=False,port=8194, timeout=5000)
#con.start()
flds_ = ['PX_LAST']
elms_ = [('periodicitySelection','DAILY')]
#df_x = con.bdh(tickers_,flds_,t1,t2,elms_,longdata=False)
#con.stop()
#df_x.columns = df_x.columns.get_level_values(0)
#df_x = df_x.sort_index(axis=1)

df_x = bw.bdh(tickers_,flds_,time_start,time_end,[],[],elms_)

try:
    df_x.to_csv('csv/FX_vol.csv')
except IOError as e:
    print(e)
#organize result
pd.set_option('mode.chained_assignment', None)
i = 0

        

df_results = pd.DataFrame({'Ccy':[],'Vol':[],'HistV':[],'DIFF':[],'70A':[],'70SD':[],'70Z':[],'252A':[],'252SD':[],'252Z':[]})
for x in ccy_:
    df_slice = df_x.iloc[:,i*param_len:i*param_len+param_len]
    df_slice['DIFF'] = np.round(df_slice[df_slice.columns[0]]-df_slice[df_slice.columns[1]],decimals=2)
    df_slice['70DA'] = np.round(df_slice['DIFF'].rolling(70).mean().dropna(),decimals=2)
    df_slice['70SD'] = np.round(df_slice['DIFF'].rolling(70).std().dropna(),decimals=2)
    df_slice['252DA'] = np.round(df_slice['DIFF'].rolling(252).mean().dropna(),decimals=2)
    df_slice['252SD'] = np.round(df_slice['DIFF'].rolling(252).std().dropna(),decimals=2)

    ccy_arr= np.round(df_slice.iloc[-1].values,decimals=2)
    ccy_70z = np.round((ccy_arr[2] - ccy_arr[3])/ccy_arr[4],decimals=2)
    ccy_252z = np.round((ccy_arr[2] - ccy_arr[5])/ccy_arr[6],decimals=2)
    df_results=df_results.append({'Ccy':x,'Vol':ccy_arr[0],'HistV': ccy_arr[1],'DIFF':ccy_arr[2],'70A':ccy_arr[3],'70SD':ccy_arr[4],'70Z':ccy_70z,'252A':ccy_arr[5],'252SD':ccy_arr[6],'252Z':ccy_252z},ignore_index=True)
    i=i+1

df_results = df_results.sort_values([df_results.columns[3],df_results.columns[6]], ascending =False)
df_results.index= np.arange(0,len(df_results.index),1)
#table
plt.figure(figsize=(8,3))
ax = plt.subplot(111,frame_on=True)
ax.xaxis.set_visible(False)
ax.yaxis.set_visible(False)
pd.plotting.table(ax,df_results)
plt.savefig('png\Fx_vol.png',dpi = 100,bbox_inches='tight')
