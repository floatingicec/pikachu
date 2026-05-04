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
import pytz as tz

def bdp(tickers_,field_,overrides=[]):
        if type(field_)==str:
                field_ =[field_]
        if type(tickers_) == str:
                tickers_ =[tickers_]
        field = list(set(field_)) #set can remove dup
        tickers = list(set(tickers_))
        global host_name
        global port_num
        if host_name=="":
            host_name='localhost'
        if port_num==0:
            port_num=8194
        con = pdblp.BCon(host=host_name,port=port_num,timeout=5000)
        con.start()
        quotes = con.ref(tickers,field,ovrds=overrides)
        quotes = quotes.set_index('ticker')
        con.stop()
        r = quotes.pivot(columns='field',values='value')[field]
        if len(r.columns)==1:
            r.columns=['value']
        else:
            r=r[field_]   #rearrange col names
        return r
    
    
#bdh 
def bdh(tickers_,field,date1=dt.datetime.now()-dt.timedelta(days=365),date2=dt.datetime.now(),dates=None,overrides=[],elements=[]):
    global host_name
    global port_num
    if host_name=="":
        host_name='localhost'
    if port_num==0:
        port_num=8194
    quotes=pd.DataFrame()
    #elements=[("nonTradingDayFillMethod", "PREVIOUS_VALUE"),("nonTradingDayFillOption", "NON_TRADING_WEEKDAYS")]
    if hasattr(date1, 'strftime'):
        date1=date1.strftime('%Y%m%d')
    if hasattr(date2, 'strftime'):
        date2=date2.strftime('%Y%m%d')
    try:
        con= pdblp.BCon(host=host_name,port=port_num,timeout=10000)
        con.start()
        quotes=con.bdh(tickers_, field,date1,date2,ovrds=overrides,elms=elements,longdata=False)
        con.stop()
    except Exception as e:
        print("bw: bdh error")
        print(e)
        con.stop()
        return None
    if type(tickers_)==list:
        if len(tickers_)>1:
            quotes.columns=quotes.columns.droplevel(1)
            quotes.set_index(pd.to_datetime(arg=quotes.index,dayfirst=False))
            quotes = quotes[tickers_]
            quotes.index.name = 'datetime'
    elif type(field)==list: #only deal with one of them is list
        if len(field)>1:
            quotes.columns=quotes.columns.droplevel(0)
            quotes.set_index(pd.to_datetime(arg=quotes.index,dayfirst=False))
            col=[x in field for x in quotes.columns] #for index the open_int is missing.
            quotes=quotes.loc[:,col]
            #quotes = quotes[field]
            quotes.columns.name=''
            quotes.index.name = 'datetime'
    else: #neither are list
        quotes.columns=quotes.columns.droplevel(1)
    if (dates != []):
        quotes = quotes.reindex(index = dates).ffill()
    return quotes
    

def bdih_hour(tickers_,date1=dt.datetime.now()-dt.timedelta(days=30),date2=dt.datetime.now(),h=5,timezone='Asia/Singapore'):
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

def bdbars(tickers_,date1,date2,barsize=5,timezone='Asia/Singapore'):
    #date1/date2 if string they are not converted tz
    #timestamp/dt has strftime. convert to UTC. think again
    #this function output should be timezone sensitive. setting to none should be handles by higher level function
    global host_name
    global port_num
    sg = tz.timezone('Asia/Singapore')
    utc =tz.timezone('UTC')
    if host_name=="":
        host_name='localhost'
    if port_num==0:
        port_num=8194
    if hasattr(date1, 'strftime'):
        if type(date1)==dt.datetime:
            date1=pd.to_datetime(date1)
        date1=date1.replace(tzinfo=sg).astimezone(utc)
        date1=date1.strftime("%Y-%m-%dT%H:%M:%S")
    # elif hasattr(date1, 'to_pydatetime'):
    #     date1=date1.to_pydatetime()
    if hasattr(date2, 'strftime'):
        if type(date2)==dt.datetime:
            date2=pd.to_datetime(date2)
        date2=date2.replace(tzinfo=sg).astimezone(utc)
        date2=date2.strftime("%Y-%m-%dT%H:%M:%S")

    con = pdblp.BCon(host=host_name,port=port_num,timeout = 8000, debug=False)
    con.start()
    #print(f'bdbars: {date1} | {date2}')
    quotes = con.bdib(ticker=tickers_, start_datetime=date1,end_datetime=date2,event_type='TRADE',interval=barsize)
    con.stop()
    if len(quotes)==0:
        quotes=pd.DataFrame()
    else:
        local_time = quotes.index.tz_localize('UTC').tz_convert(timezone)
        quotes.index = local_time

   
        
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
    bkref = con.bulkref(tickers_,field,ovrds)
    con.stop()
    return bkref

