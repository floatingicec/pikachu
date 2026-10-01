# -*- coding: utf-8 -*-
"""
Spyder Editor

This is a temporary script file.
"""
#import blpapi
#from optparse import OptionParser
import datetime as dt
import logging
import numpy as np
import os
#import bloombergapi as bapi
import requests as req
import urllib
import pandas as pd
import matplotlib.pyplot as plt

import email.encoders

logger = logging.getLogger(__name__)
#downlaod the file to the current working directory
link = "https://www.hkex.com.hk/eng/cbbc/search/cbbcFullList.csv"
try:
    filedata = urllib.request.urlopen(link)
    datatowrite = filedata.read()
    with open(os.getcwd()+r'\csv\cbbcFullList.csv', 'wb') as f:
        f.write(datatowrite)
except Exception as e:
    logger.error(e)

df = pd.read_csv(r"csv\cbbcFullList.csv", header = 1 , sep = '\t' , index_col=False , encoding = "utf_16" ,thousands =',', engine = 'python')
dfnew = df[df["UL"] == "HSI"]
dfnew= dfnew.drop(dfnew.columns[14:] ,axis=1)
#casting
dfnew[dfnew.columns[9:13]] = dfnew[dfnew.columns[9:13]].astype(np.int32)
dfnew[dfnew.columns[13]] = pd.to_numeric(dfnew[dfnew.columns[13]], errors='coerce')
dfnew = dfnew[dfnew[dfnew.columns[13]] > 1]
#print(dfnew.get_dtype_counts())
#print(type(dfnew.iloc[12,12]))
dfnew['Hedge']=(dfnew[dfnew.columns[12]]/dfnew[dfnew.columns[11]]*dfnew[dfnew.columns[13]]//5000).astype(float)
#print(dfnew.dtypes)
dfnew = dfnew.sort_values([df.columns[2],df.columns[10]], ascending =True)

#
#import yfinance as yf
#from yahoo_finance import Share
#y_hsi = yf.Ticker('^HSI')
#hsi = round(y_hsi.info['regularMarketPrice'])
#hsi = round(y_hsi.history(period="1d").iloc[-1,3])

from src.data import dao, unified_dao
hsi = bw.bdp("HSI Index","PX_LAST",[]).values.item(0,0)
#histogram
dfnew['agglevel50'] = dfnew['Call Level'].apply(lambda x: x//50*50)
table_bar : pd.DataFrame = dfnew.pivot_table(values = 'Hedge', index = 'agglevel50', aggfunc = np.sum)
table_bar['cum'] = table_bar['Hedge'].cumsum()
#table_bar['q10'] = pd.qcut(table_bar['cum'],q=10)
quan_hi = table_bar['cum'].quantile(0.75)
quan_lo = table_bar['cum'].quantile(0.25)
table_bar = table_bar[(table_bar.index > hsi-1500) & (table_bar.index < hsi+1500)]
#table_bar = table_bar.drop('cum',axis=1)

#fill n the index holes
ind = table_bar.index.values
re_ind = np.arange(ind.min(),ind.max(),50)
nulldata = {'Hedge':np.zeros(len(re_ind))}
nulldf= pd.DataFrame(data=nulldata,index=re_ind)
nulldf.index.rename('agglevel50',inplace=True)
table_bar=table_bar.combine(nulldf,np.maximum)

#pypplot
plt.style.use('default')
plt.figure(figsize=(5.5,10)).suptitle("CBBC Barrier " + dt.date.today().strftime("%B-%d"))
plt.grid(True, linestyle='--', which='major',color='grey', alpha=.30)
fig  = plt.barh(np.arange(len(table_bar.index)),table_bar['Hedge'])
plt.yticks(np.arange(len(table_bar.index)),table_bar.index,fontsize=8)
plt.ylabel("Call level",fontsize=10)
plt.xlabel("#HSI future contracts",fontsize=10)
plt.gcf().savefig("png/CBBC.png", dpi = 200)

#table_bar.plot.bar(y='Hedge',stacked=True, title="CBBC Barrier" + dt.date.today().strftime("%B-%d"),width = 1,colormap = "winter",grid=True,figsize=(4,10))
#table_bar.plot.bar(alpha=0.5, bins=2,cumulative=False,histtype = 'stepfilled')


#print (type(link))JUPYTER_ENABLE_LAB   JUPYTER_ALLOW_INSECURE_WRITES


