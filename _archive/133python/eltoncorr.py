# -*- coding: utf-8 -*-
"""
Created on Thu Oct 10 11:40:32 2024

@author: carson Y
"""

#forelton

import sys
sys.path.append("S:/python")
import blpapi
import pdblp
import api_bloomberg as bw
import os
import talib as ta
import demark as dm
import pandas as pd
import numpy as np
import datetime as dt

#param
wr = 30
z_window= 252*5
total_data = 365*10+wr

#fetch data to df input
t1  =  dt.datetime.today()
t0 = t1-dt.timedelta(days=total_data)
tickers= ["EUR Curncy","ES1 Index"]
dfi=bw.bdh(tickers, "PX_LAST",t0,t1)

#transform to daily return series
dfdod= dfi.pct_change().dropna()

#z_score function
def zscore(x, window):
    r = x.rolling(window=window)
    m = r.mean().shift(1)
    s = r.std(ddof=0).shift(1)
    z = (x-m)/s
    return z

#method 1
dft = dfdod["EUR Curncy"].rolling(wr).corr(dfi["ES1 Index"])    
#method 2 - can do more than 2 columns
dft1=dfdod.rolling(wr).corr().unstack().iloc[:,0] #unstack and take the first column

dfr = zscore(dft1,z_window)
dfr





