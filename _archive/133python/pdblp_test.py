# -*- coding: utf-8 -*-
"""
Created on Sat May 16 15:51:07 2020

@author: carso
"""
import api_bloomberg_legacy as bw
import pdblp
import blpapi
import pandas as pd
import datetime as dt
import numpy as np
import talib as ta
import matplotlib.pyplot as plt
import smtplib
import demark
import sys
#import gmail
time_end = dt.datetime.now()
time_start = dt.datetime.now() - dt.timedelta(days=20)
t2 = time_end.strftime("%Y-%m-%dT%H:%H:%M")
t1 = time_start.strftime("%Y-%m-%dT%H:%H:%M")

tick = 'TYZ3 Comdty'
flds = ['FO029']

con = pdblp.BCon(debug=True, port=8194, timeout=5000)
con.start()
#df=con.bdh(tick, flds, t1, t2)

#df=con.bdh(tick,flds,"20231001","20231019")

df = con.ref_hist("TYZ3 Comdty","FO029",["20230810"])

