# -*- coding: utf-8 -*-
"""
Spyder Editor

This is a temporary script file.
"""
#import blpapi
#from optparse import OptionParser
import datetime as dt
import numpy as np
import os

import requests as req
import urllib
import pandas as pd
import matplotlib.pyplot as plt

os.chdir('U:/pythonN')
#downlaod the file the the current working directory
link = "https://www.hkex.com.hk/eng/cbbc/search/cbbcFullList.csv"
filedata = urllib.request.urlopen(link)

datatowrite = filedata.read()
with open(os.getcwd()+'\csv\cbbcFullList.csv', 'wb') as f:
    f.write(datatowrite)

df = pd.read_csv("csv\cbbcFullList.csv", header = 1 , sep = '\t' , index_col=False , encoding = "utf_16" ,thousands =',', engine = 'python')
dfnew = df[df["UL"] == "HSI"]
dfnew= dfnew.drop(dfnew.columns[18:] ,axis=1)
dfnew= dfnew.drop(dfnew.columns[14:17] ,axis=1)
#casting
dfnew[dfnew.columns[9:12]] = dfnew[dfnew.columns[9:12]].astype(np.int32)
dfnew[dfnew.columns[13]] = pd.to_numeric(dfnew[dfnew.columns[13]], errors='coerce')
#dfnew = dfnew[dfnew[dfnew.columns[13]] > 1]
#print(dfnew.get_dtype_counts())
#print(type(dfnew.iloc[12,12]))
dfnew['Hedge']=(dfnew[dfnew.columns[12]]/dfnew[dfnew.columns[11]]*dfnew[dfnew.columns[13]]//5000).astype(np.float)
#print(dfnew.dtypes)
dfnew = dfnew.sort_values([df.columns[2],df.columns[10]], ascending =True)
#print(dfnew.head())

#get hsi level from yahoo
import yfinance as yf
y_hsi = yf.Ticker('^HSI')
hsi = round(y_hsi.info['regularMarketPrice'])


#bar
dfnew['agglevel50'] = dfnew['Call Level'].apply(lambda x: x//50*50)
table_bar : pd.DataFrame = dfnew.pivot_table(values = 'Hedge', index = 'agglevel50', aggfunc = np.sum)
table_bar['cum'] = table_bar['Hedge'].cumsum()
#quan_hi = table_bar['cum'].quantile(0.90)
#quan_lo = table_bar['cum'].quantile(0.25)
table_bar = table_bar[(table_bar.index < hsi+2000) & (table_bar.index > hsi-2000)]
table_bar = table_bar.drop('cum',axis=1)

#createing a empty df for merging
ind = table_bar.index.values
re_ind = np.arange(ind.min(),ind.max(),50)
nulldata = {'Hedge':np.zeros(len(re_ind))}
nulldf= pd.DataFrame(data=nulldata,index=re_ind)
nulldf.index.rename('agglevel50',inplace=True)
table_bar=table_bar.combine(nulldf,np.maximum).dropna()

#find position of it in table_bar
pos = len([x for x in table_bar.index if hsi>x])


#pypplot

plt.style.use('default')
tb_plot = table_bar.plot.barh(stacked=False, title="CBBC Barrier " + dt.date.today().strftime("%B-%d"),width = 2,colormap = "Paired",fontsize=6,grid=True,figsize=(3,10))
tb_plot_fig = tb_plot.get_figure()
#plt.axhline(y=500,width=3,color='black')
tb_plot.hlines([pos],0,table_bar.Hedge.max(),linestyles='dashed',colors='r',lw=1)
tb_plot_fig.savefig("png/CBBC.png", dpi = 200)

#table_bar.plot.bar(alpha=0.5, bins=2,cumulative=False,histtype = 'stepfilled')


#print (type(link))JUPYTER_ENABLE_LAB   JUPYTER_ALLOW_INSECURE_WRITES

