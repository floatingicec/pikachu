# -*- coding: utf-8 -*-
"""
Created on Fri Jul 31 14:24:09 2020

@author: carso
"""

import blpapi
import pdblp
import pandas as pd
import numpy as np
import datetime as dt
host_name=""
port_num=0

def bdp(tickers_,field,overrides):
        if type(field)==str:
                field=[field]
        if type(tickers_) == str:
                tickers_=[tickers_]
        field = list(set(field))
        tickers_= list(set(tickers_))
        global host_name
        global port_num
        if host_name=="":
            host_name='localhost'
        if port_num==0:
            port_num=8194
        con = pdblp.BCon(host=host_name,port=port_num,timeout=5000)
        con.start()
        quotes = con.ref(tickers_,field,ovrds=overrides)
        quotes = quotes.set_index('ticker')
        con.stop()
        r = quotes.pivot(columns='field',values='value')[field]
        if len(r.columns)==1:
            r.columns=['value']
        return r
    
    
#bdh 
def bdh(tickers_,field,date1,date2,dates,overrides,elements=[]):
    global host_name
    global port_num
    if host_name=="":
        host_name='localhost'
    if port_num==0:
        port_num=8194

    con= pdblp.BCon(host=host_name,port=port_num,timeout=10000)
    con.start()
    quotes=con.bdh(tickers_, field,date1.strftime("%Y%m%d"),date2.strftime("%Y%m%d"),ovrds=overrides,elms=elements,longdata=False)
    con.stop()
    quotes.columns=quotes.columns.droplevel(1)
    quotes.set_index(pd.to_datetime(arg=quotes.index,dayfirst=False))
    quotes = quotes[tickers_]
    if (dates != []):
        quotes = quotes.reindex(index = dates).ffill()
    return quotes

def bdih_hour(tickers_,date1,date2,h,timezone='Asia/Singapore'):
    #only support single ticker
    global host_name
    global port_num
    if host_name=="":
        host_name='localhost'
    if port_num==0:
        port_num=8194
    con=pdblp.BCon(host=host_name,port=port_num,timeout=10000,debug=False)
    con.start()
    if type(tickers_)==str:
        quotes=pd.DataFrame()
        quotes = con.bdib(ticker=tickers_,start_datetime=date1.strftime("%Y-%m-%dT%H:%M:%S"),end_datetime=date2.strftime("%Y-%m-%dT%H:%M:%S"),event_type='TRADE',interval=60)
        local_time = quotes.index.tz_localize('UTC').tz_convert(timezone)
        quotes.index = local_time
        quotes=quotes[quotes.index.hour==h]
        con.stop()
        return quotes[:][['close']]
    elif type(tickers_)==list:
        quotes=pd.DataFrame()
        for t in tickers_:
            res = con.bdib(ticker=t,start_datetime=date1.strftime("%Y-%m-%dT%H:%M:%S"),end_datetime=date2.strftime("%Y-%m-%dT%H:%M:%S"),event_type='TRADE',interval=60)
            local_time = res.index.tz_localize('UTC').tz_convert(timezone)
            res.index = local_time
            res=res[res.index.hour==h][['close']]
            res.rename(columns={'close': t},inplace=True)
           # print(quotes)
            quotes=quotes.join(other=res,how='outer')
        con.stop()
        return quotes

def bdbars(tickers_,date1,date2,barsize,timezone='Asia/Singapore'):
    global host_name
    global port_num
    if host_name=="":
        host_name='localhost'
    if port_num==0:
        port_num=8194
    con = pdblp.BCon(host=host_name,port=port_num,timeout = 8000, debug=False)
    con.start()
    quotes = con.bdib(ticker=tickers_, start_datetime=date1.strftime("%Y-%m-%dT%H:%M:%S"),end_datetime=date2.strftime("%Y-%m-%dT%H:%M:%S"),event_type='TRADE',interval=barsize)
    con.stop()
    local_time = quotes.index.tz_localize('UTC').tz_convert(timezone)
    quotes.index = local_time
    #quotes = quotes.reset_index().set_index('LTime')
    #quotes.drop(['time'],axis = 1, inplace = True)
    return quotes

def bulkref(tickers_,field,ovrds=None):
    global host_name
    global port_num
    if host_name=="":
        host_name='localhost'
    if port_num==0:
        port_num=8194
    con = pdblp.BCon(host=host_name,port=port_num,timeout=8000)
    con.start()
    bkref = con.bulkref(tickers_,field)
    con.stop()
    return bkref