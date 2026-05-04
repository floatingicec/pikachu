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
# import matplotlib.pyplot as plt
# import matplotlib as mpl

import sys
import datetime as dt

from queue import Queue
from threading import Thread
import time as tm
import concurrent.futures as ccf
from itertools import repeat

time_end = dt.datetime.now()
time_start = dt.datetime.now() - dt.timedelta(days=60)
t2 = time_end.strftime("%Y-%m-%dT%H:%H:%M")
t1 = time_start.strftime("%Y-%m-%dT%H:%H:%M")

#input
filename=['SP1','CNH','EUR','DXY','US10','XU1','HI1','JPY']
bbg_tick_dict={'SP1':'SP1 Index','CNH':'CNH Curncy','EUR':'EUR Curncy','DXY':'DXY Curncy','US10':'USSW10 Curncy',
               'XU1':'XU1 Index','HI1':'HI1 Index','JPY':'JPY Curncy'}


q = Queue()
threads=list()
#function
def bbg_dl(filename,time_start,time_end,interval):
    print('handling '+filename)
    df_tmp = bw.bdbars(bbg_tick_dict[filename],time_start,time_end,interval)
    # y=Thread(target=csv_save,args=(filename,df_tmp),daemon=True)
    # y.start()
    print(filename + ' bbg dl finished')
    return df_tmp
    #y.join()1
    # print('time used dl: '+l+' '+str(round((tac-tic),2))+'s')
    # print('time used save: '+l+' '+str(round((toc-tac),2))+'s')

def bbgs(filen):
    print('handling '+filen)
    #df_tmp = bw.bdbars(bbg_tick_dict[filename],time_start,time_end,interval)
    # y=Thread(target=csv_save,args=(filename,df_tmp),daemon=True)
    # y.start()
    return filen

def csv_save(filename,df_input):
    print('csv save '+filename)
    df_name = "csv/"+filename+"_bdbar.csv"
    try:
        df_input.to_csv(df_name)
    except PermissionError as p:
        print(p)
    print(filename+' saved')



tic= tm.time()
future=[]
#api_bloomberg_legacy this create bottle neck at bbwrap level
with ccf.ThreadPoolExecutor(max_workers=15) as bbgexe:
    bbg_fut_d = {bbgexe.submit(bbg_dl,x,time_start,time_end,1):x for x in filename}
    #bbg_results = [f.result() for f in ccf.as_completed(bbg_fut_d)]
    with ccf.ThreadPoolExecutor(max_workers=20) as csvexe:
        for r in ccf.as_completed(bbg_fut_d):
            cur_fn = bbg_fut_d[r]
            csv_futures = csvexe.submit(csv_save,cur_fn,r.result())   #the key is res here being converted into list
            #print(results)
            # x=Thread(target=bbg_dl,args=(l,time_start,time_end,1,  exe),daemon=True)
    # threads.append(x)
    # x.start()
    # x.join()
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


