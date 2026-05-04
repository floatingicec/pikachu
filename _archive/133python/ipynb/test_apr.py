# -*- coding: utf-8 -*-
"""
Created on Wed Apr 14 22:20:55 2021

@author: carso
"""
import numpy as np
import pandas as pd
import datetime as dt
import api_bloomberg_legacy as bw

def DMY(input):

    try:
        input = pd.DataFrame(input)
        ind = input.index.name
        col = list(input.columns)
        #pd.to_datetime(ind)
        dic_t = {'date':'time'}
        input.rename(columns=dic_t,inplace=True)
        input.index.name = 'time'
        if 'time' in ind or 'date' in ind:
            print('time found in index')
        if 'time' in col or 'date' in col:
            print('time found in col')
            
        col.append(ind)
        if len(np.unique(col)) == len(col):
            print('all unique columns')
        if type(input.index) == pd.DatetimeIndex: #if index .. 
            #input[['Year','Month','Day']] = [input.index.year,input.index.month,input.index.day]
            input = input.assign(year = input.index.year,month=input.index.month,day = input.index.day)
    except Exception as e:
        print(e)
    finally: return input
    

    
df = pd.DataFrame(bw.bdh("HSI Index","PX_LAST",dt.datetime.today()-dt.timedelta(days=3650),dt.datetime.today(),[],[]))
DMY(df)