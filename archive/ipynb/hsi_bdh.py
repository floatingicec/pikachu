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
time_start = dt.datetime.now() - dt.timedelta(days=2)
t2 = time_end.strftime("%Y-%m-%dT%H:%H:%M")
t1 = time_start.strftime("%Y-%m-%dT%H:%H:%M")

tick = 'CNH Curncy'
flds = ['PR016','PX_LAST']


df_hsi = bw.bdbars(tick,time_start,time_end,5)
