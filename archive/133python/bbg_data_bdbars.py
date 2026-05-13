# -*- coding: utf-8 -*-
"""
Created on Sat May 16 15:51:07 2020
purpose : to capture bbg data and store it in a csv
@author: carso
"""
import blpapi as bl
import pdblp
import api_bloomberg_legacy as bw
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
import matplotlib as mpl

import sys
import datetime as dt
import talib as ta
import demark
#import mplfinance as mpl_f
import gmail
from queue import Queue
from threading import Thread
from time import time

time_end = dt.datetime.now()
time_start = dt.datetime.now() - dt.timedelta(days=60)
t2 = time_end.strftime("%Y-%m-%dT%H:%H:%M")
t1 = time_start.strftime("%Y-%m-%dT%H:%H:%M")

#input
filename=['SP1','CNH','EUR','DXY','US10','XU1','HI1','JPY']
bbg_tick_dict={'SP1':'SP1 Index','CNH':'CNH Curncy','EUR':'EUR Curncy','DXY':'DXY Curncy','US10':'USSW10 Curncy',
               'XU1':'XU1 Index','HI1':'HI1 Index','JPY':'JPY Curncy'}



#api_bloomberg_legacy

    
for l in filename:
    df_tmp = bw.bdbars(bbg_tick_dict[l],time_start,time_end,1)
    df_name = "csv/"+l+"_bdbar.csv"
    try:
        df_tmp.to_csv(df_name)
    except PermissionError as p:
        print(p)
    print(df_name+" saved")


