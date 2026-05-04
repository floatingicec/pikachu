# -*- coding: utf-8 -*-
"""
Created on Sat Nov 20 02:08:30 2021

@author: carso
"""
from datetime import datetime, timedelta
import pytz
import os
from sqlalchemy import create_engine, VARCHAR, TIMESTAMP
import pandas as pd
pd.set_option('display.max_rows', None)
import numpy as np
import warnings
warnings.filterwarnings('ignore')
from itertools import groupby
import exchange_calendars as ec
import re
from s_data_load import s_data_load as sdl
from s_data_prep import s_data_prep as sdp
from c_vari import c_vari
from s_data_analysis import s_data_analysis as sda
import s_data_plot
import seaborn as sns
sns.set()
import matplotlib.pyplot as plt
import time as tm

pd.set_option('display.max_rows', None)
pd.set_option('display.max_columns', None)
import api_bloomberg as bw

xhkg = ec.get_calendar("XHKG")


t1= datetime.today()
t1t = t1.strftime("%Y-%m-%d")
class c_opt_chain:
    def __init__(self):
        self.tickers=pd.DataFrame()
        self.chain=pd.DataFrame()
        self.code=''
        self.tz=pytz.timezone('Asia/Hong_Kong')
        self.time=xhkg.sessions[-1].tz_convert(self.tz)
        #self.time=xhkg.sessions[-1].tz_localize(self.tz)
        self.fwd_date = None  #to check opt exp impact  fwd_date = datetime(2021,1,1).date()
        self.multiplier = 50
        self.pt=pd.DataFrame()
        return
    
    
    def load(self,code_ : str ='HSI Index'):
        self.code=code_
        self.tickers=bw.bulkref(self.code,'OPT_CHAIN',[('INCLUDE_EXPIRED_CONTRACTS','N')])['value'].values
        
        self.multiplier = bw.bdp(self.tickers[0],['px_pos_mult_factor'])  ## save data
        self.chain= bw.bdp(self.tickers,'open_int')
        self.chain=self.chain.loc[self.chain['value']>8]
        self.tickers=self.chain.index  #strink the query
        self.chain=bw.bdp(self.tickers,['opt_strike_px','maturity','open_int','opt_put_call','gamma'])
        
    
        self.chain=self.chain.loc[self.chain['open_int']>0]
        if self.fwd_date != None:
            self.chain = self.chain[self.chain['maturity']>=self.fwd_date]
        
        p = self.chain['opt_put_call']=='Put'
        
        self.chain.loc[p,'adj_gamma']= self.chain['open_int']*self.chain['gamma']*-1
        self.chain.loc[~p,'adj_gamma']= self.chain['open_int']*self.chain['gamma']*1
        self.chain['opt_strike_px']=self.chain['opt_strike_px'].astype(np.int)
        self.chain['adj_gamma']=self.chain['adj_gamma'].astype(np.float)
        
        self.chain.sort_values(by='opt_strike_px',inplace=True)
        
        self.pt = pd.pivot_table(self.chain,index=['opt_strike_px'],values='adj_gamma')
        self.pt['cumsum'] = self.pt['adj_gamma'].cumsum()
        
        return
        
if __name__ == "__main__":
    #x=c_vari()
    c = c_opt_chain()
    c.load()
    
    c.pt.plot.barh(width=1,figsize=(8,16)).get_figure().savefig('png/opt_chain.png',dpi=200)
    # c.tickers=bw.bulkref(c.code,'OPT_CHAIN',[('INCLUDE_EXPIRED_CONTRACTS','N')])['value'].values
    # c.chain=bw.bdp(c.tickers,['opt_strike_px','maturity','px_last','open_int','opt_put_call','px_pos_mult_factor','delta','gamma'])
    
    
    # c.chain=c.chain.loc[c.chain['open_int']>0]
    # p = c.chain['opt_put_call']=='Put'
    
    # c.chain.loc[p,'adj_gamma']= c.chain['open_int']*c.chain['gamma']*-1
    # c.chain.loc[~p,'adj_gamma']= c.chain['open_int']*c.chain['gamma']*1
    # c.chain['opt_strike_px']=c.chain['opt_strike_px'].astype(np.int)
    # c.chain['adj_gamma']=c.chain['adj_gamma'].astype(np.float)
    
    # c.chain.sort_values(by='opt_strike_px',inplace=True)
    
    # pt = pd.pivot_table(c.chain,index=['opt_strike_px'],values='adj_gamma')
    # pt['cumsum'] = pt['adj_gamma'].cumsum()
    # #c.chain[['ind', 'exp','k','text']] = c.chain['value'].str.split(' ', 3, expand=True)
    
    # r = re.compile('\d+')
##    r.split(c.chain['exp'])
