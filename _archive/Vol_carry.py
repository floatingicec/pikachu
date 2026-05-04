# -*- coding: utf-8 -*-
"""
Created on Tue Dec  8 15:28:40 2020

@author: Jason
"""

import blpapi
import pdblp
import talib as ta
import pandas as pd
import numpy as np
import datetime as dt
import matplotlib.pyplot as plt
import api_bloomberg_legacy as bw
from IPython.display import HTML
from matplotlib.colors import LinearSegmentedColormap
from set_style import set_style
from Z_score import Z_score
import Jason_gmailc1 as gmail


looking_back_window = 370 # how many days of data to download
z_score_period = 60 #how many data slots to calculate z-score
time_end = dt.datetime.now()
time_start = time_end - dt.timedelta(days=looking_back_window)
ccy_pairs= ['USDCNH','USDHKD','USDINR','USDIDR','USDTWD','USDKRW','USDSGD','USDPHP','EURUSD','USDJPY','USDBRL','USDMXN']
BBG_ccy_NDF_mapping = {'USDCNH':'CNH','USDHKD':'HKD','USDINR':'IRN','USDIDR':'IHN','USDTWD':'NTN','USDKRW':'KWN','USDSGD':'SGD','USDPHP':'PPN','EURUSD':'EUR','USDJPY':'JPY','USDBRL':'BCN','USDMXN':'MXN'}
#BBG_ccy_points_scaling = {'USDCNH':10000,'USDHKD':10000,'USDINR':100,'USDIDR':1,'USDTWD':1,'USDKRW':1,'USDSGD':10000,'USDPHP':1,'USDBRL':10000,'USDMXN':10000}

scale = bw.bdp([x+" Curncy" for x in ccy_pairs],"FWD_SCALE",[])['value'].to_dict()
BBG_ccy_points_scaling= {key.split()[0]: 10 ** value for key, value in scale.items()}

tenors = [1,2,3,6,9] # how many months to look at for vol and carry
email_tables = []

for tenor in tenors:
    ticker_spot = []
    for ccy in ccy_pairs:
        ticker_spot.append(ccy+' Curncy')
    
    ticker_implied_vol = []
    for ccy in ccy_pairs:
        ticker_implied_vol.append(ccy+'V'+str(tenor)+'M Curncy')
    
    ticker_realized_vol = []
    for ccy in ccy_pairs:
        ticker_realized_vol.append(ccy+'H'+str(tenor)+'M Curncy')
        
    ticker_NDF_points = []
    for ccy in ccy_pairs:
        ticker_NDF_points.append(BBG_ccy_NDF_mapping[ccy]+str(tenor)+'M Curncy')

    flds= ['PX_LAST']
    elms= [('periodicitySelection','DAILY')]
    spot = bw.bdh(ticker_spot,flds,time_start,time_end,[],[],elms)
    implied_vol = bw.bdh(ticker_implied_vol,flds,time_start,time_end,[],[],elms)
    realized_vol = bw.bdh(ticker_realized_vol,flds,time_start,time_end,[],[],elms)
    NDF_points = bw.bdh(ticker_NDF_points,flds,time_start,time_end,[],[],elms)
    spot.columns = ccy_pairs
    implied_vol.columns = ccy_pairs
    realized_vol.columns = ccy_pairs
    NDF_points.columns = ccy_pairs
    
    for ccy in ccy_pairs:
        NDF_points[ccy] = NDF_points[ccy]/BBG_ccy_points_scaling[ccy]
    
    Static_carry = NDF_points.abs()/spot*100 - 0.114*np.sqrt(tenor)*implied_vol #carry is not annualized..=sqrt(30)/48
    #0.3989 = 1/2.5  1/sqrt(12)  .. 1/sqrt(365)*1/2.5 = 1/47.76
    Vol_carry_ratio = Static_carry*12/tenor / realized_vol #annualized return to be devided by realized vol
    
    Z_score_Static_carry = Z_score(Static_carry,z_score_period,min_p=round(z_score_period/1.5))
    Z_score_Vol_carry_ratio = Z_score(Vol_carry_ratio,z_score_period,min_p=round(z_score_period/1.5))
    
    
    technicals = [str(tenor)+'m Static Carry',str(z_score_period)+'dZ of Static Carry','Vol-carry-ratio',str(z_score_period)+'dZ of Vol-carry-ratio']
    results= pd.DataFrame(index=ccy_pairs, columns=technicals).fillna(0.0).T #initialize data
    for ccy in ccy_pairs:
        results.loc[str(tenor)+'m Static Carry',ccy] = Static_carry[ccy].dropna().iloc[-1]
        results.loc[str(z_score_period)+'dZ of Static Carry',ccy] = Z_score_Static_carry[ccy].dropna().iloc[-1]
        results.loc['Vol-carry-ratio',ccy] = Vol_carry_ratio[ccy].dropna().iloc[-1]
        results.loc[str(z_score_period)+'dZ of Vol-carry-ratio',ccy] = Z_score_Vol_carry_ratio[ccy].dropna().iloc[-1]
        #if not drop na... again missing data in the morning
    #email_tables.append(set_style(results).set_caption(str(tenor)+'m result').render())
    email_tables.append(results.round(2).T)

gmail.send_mail(email_tables,'Vol-Carry Report')
print('email sent for vol_carry report')