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

from cfg_base import bbg_fx_dict

output_path="S:\\python/csv/"


time_end = dt.datetime.now()
time_start = time_end - dt.timedelta(days=365*15)
t2 = time_end.strftime("%Y%m%d")
t1 = time_start.strftime("%Y%m%d")

#get bloomberg weekly stock data
bb_host='localhost'
bb_port=8194
con = pdblp.BCon(host=bb_host,debug=False,port=bb_port, timeout=12000)
con.start()

#prepare criteria df
tickers_ = ['CNH Curncy', 'KRW Curncy', 'NTN+1M Curncy', 'SGD Curncy', 'THB Curncy', 'PPN+1M CUrncy', 'JPY Curncy', 'AUDJPY Curncy', 'EURJPY Curncy', 'EUR Curncy', 'GBP Curncy', 'AUD Curncy', 'NZD Curncy', 'LACI Index', 'ILS Curncy', 'BBDXY Index', 'ADXY Index', 'EURGBP Curncy', 'USSW10 Curncy', 'KWN+1M Curncy', 'XAU Curncy', 'XAG Curncy', 'NTN+1M Curncy', 'KWN+1M Curncy', 'DXY Curncy']
tickers_.extend(['XLE US Equity','TWSE Index','HI1 Index','HC1 Index','XU1 Index','KOSPI Index','NQA Index','SP1 Index'])
tickers_.extend(['HG1 Comdty','IOEA Comdty','XAU Curncy','XAG Curncy'])
eqflds_ = ['PX_OPEN','PX_HIGH','PX_LOW','PX_LAST','PX_VOLUME','OPEN_INT']
fxflds_ = ['PX_OPEN','PX_HIGH','PX_LOW','PX_LAST']
elms_ = [('periodicitySelection','DAILY')]

renamer = {"date":"datetime","PX_OPEN":"open_price","PX_HIGH":"high_price","PX_LOW":"low_price","PX_LAST":"close_price","PX_VOLUME":"volume","OPEN_INT":"open_interest"}
#tickers_ = ['HI1 Index']
for ti in tickers_:
    df_output = con.bdh(ti,fxflds_, t2+'-10CY',t2,elms_,longdata=False)
    df_output.columns = df_output.columns.get_level_values(1)
    df_output.rename(columns=renamer,inplace=True)
    df_output.index=df_output.index.rename("datetime")
    df_output.to_csv(output_path+ti.split()[0]+"_bdh.csv")

print(f"{len(tickers_)}"+" tickers saved")
con.stop()
