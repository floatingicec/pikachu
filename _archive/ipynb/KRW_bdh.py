# -*- coding: utf-8 -*-
"""
Created on Sat May 16 15:51:07 2020

@author: carso
"""

import blpapi
import pdblp
import pandas as pd
import datetime as dt
import numpy as np
import talib as ta
import matplotlib.pyplot as plt
import smtplib
import gmail
import demark
import sys
#import gmail

#print (talib.get_functions())
#print (talib.get_function.groups())

con = pdblp.BCon(host='localhost',debug=False,port=8194, timeout=5000)
con.start()

df_KRW = con.bdh("CNH+1M Curncy",["PX_LAST"],"20200101", "20200708",longdata=False)
df_KRW.columns = df_KRW.columns.droplevel()
df_KRW.rename(columns={"PX_LAST":"close"},inplace=True)
con.stop()
"""
df_KRW['OBV']= ta.OBV(df_KRW["close"],df_KRW["numEvents"])
df_KRW['Doji']= ta.CDLDOJISTAR(df_KRW["open"],df_KRW["high"],df_KRW["low"],df_KRW["close"])
df_KRW['HT_TREADLINE']= ta.HT_TRENDLINE(df_KRW["close"])
df_KRW['SAR']= ta.SAR(df_KRW["high"],df_KRW["low"],0.02,0.2)
df_KRW['ATR']= ta.ATR(df_KRW["high"],df_KRW["low"],df_KRW["close"],1)
KRW_invh= ta.CDLINVERTEDHAMMER(df_KRW["open"],df_KRW["high"],df_KRW["low"],df_KRW["close"])
"""

df_KRW['td'] = demark.td_sequential(df_KRW['close'])
#z = dt.datetime(2020,5,17)

#blpapi.datetime._DatetimeUtil.convertToBlpapi(datetime(2010,7,26,0,0,0))
#x = pd.to_datetime('2020 May 17')


"""
#plot
#gmail.send_to_gmail(df_KRW.head())
#gmail.send_to_gmail(df_KRW.head())
#ax = plt.plot(df_KRW["close"])
plt.scatter(df_KRW[('KRW Curncy','close')],df_KRW["date"])
#df_KRW.to_csv('price_data.csv', index=True)
#ax = df_KRW.plot(y=['close','ATR'],secondary_y='close')
#plt.subplot(df_KRW["numEvents"])
"""