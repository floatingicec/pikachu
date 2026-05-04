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
import time as tm
from cfg_base import bbg_column_dict,bbg_fx_dict,bbg_eq_dict,bbg_fi_dict,bbg_cm_dict

time_end = dt.datetime.now()
time_start = dt.datetime.now() - dt.timedelta(days=140)
t2 = time_end.strftime("%Y-%m-%dT%H:%H:%M")
t1 = time_start.strftime("%Y-%m-%dT%H:%H:%M")

#input
filename=['ES1','XU1','HI1','NK1','CNH','EUR','NTN','KWN','DXY','US10','JPY',"USGG2YR","USGG5YR","USGG10YR"]
bbg_tick_dict={'ES1':'ES1 Index','XU1':'XU1 Index','HI1':'HI1 Index','NK1':'NK1 Index','CNH':'CNH Curncy','EUR':'EUR Curncy','NTN':'NTN+1M Curncy','KWN':'KWN+1M Curncy','DXY':'DXY Curncy','US10':'USSW10 Curncy',
               'JPY':'JPY Curncy',"USGG2YR":"USGG2YR Curncy","USGG5YR":"USGG5YR Curncy","USGG10YR":"USGG10YR Curncy"}
bbg_tick_rdict =  dict((v,k) for k,v in bbg_tick_dict.items())



bbg_tick_dict= {#'CNH':'CNH Curncy'
                **bbg_fx_dict,
                #**bbg_eq_dict,
                #**bbg_fi_dict,
                **bbg_cm_dict
                }

filename1=[k for (k,v) in bbg_tick_dict.items()]
bbg_tick_rdict =  dict((v,k) for k,v in bbg_tick_dict.items())
q = Queue()
threads=list()
#function
def bbg_dl(filename,time_start,time_end,interval):
    #print('handling '+l)
    df_tmp = bw.bdbars(bbg_tick_dict[filename],time_start,time_end,interval)
    df_tmp=df_tmp.loc[:, (df_tmp != 0).any(axis=0)].rename(columns=bbg_column_dict)
    df_tmp.index.name='datetime'
    y=Thread(target=csv_save,args=(filename,df_tmp),daemon=True)
    y.start()
    #y.join()1
    # print('time used dl: '+l+' '+str(round((tac-tic),2))+'s')
    # print('time used save: '+l+' '+str(round((toc-tac),2))+'s')

def csv_save(filename,df_input):
    df_name = "csv/"+filename+"_bdbar.csv"
    try:
        df_input.to_csv(df_name)
    except PermissionError as p:
        print(p)
        return
    print(filename+' saved')
    

tic= tm.time()
#api_bloomberg_legacy
for l in filename1:
    x=Thread(target=bbg_dl,args=(l,time_start,time_end,1),daemon=True)
    threads.append(x)
    x.start()
    x.join()
toc= tm.time()
print('total time used '+str(round((toc-tic),2))+'s')
# for l in filename:
#     df_tmp = bw.bdbars(bbg_tick_dict[l],time_start,time_end,1)
#     df_name = "csv/"+l+"_bdbar.csv"
#     try:
#         df_tmp.to_csv(df_name)
#     except PermissionError as p:
#         print(p)
#     print(df_name+" saved")


