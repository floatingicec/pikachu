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
import Jason_gmailc as gmail

def vol_carry():
    looking_back_window = 365 # how many days of data to download
    z_score_period = 60 #how many data slots to calculate z-score
    time_end = dt.datetime.now()
    time_start = time_end - dt.timedelta(days=looking_back_window)
    ccy_pairs= ['USDCNH','USDHKD','USDINR','USDIDR','USDTWD','USDKRW','USDSGD']
    BBG_ccy_NDF_mapping = {'USDCNH':'CNH','USDHKD':'HKD','USDINR':'IRN','USDIDR':'IHN','USDTWD':'NTN','USDKRW':'KWN','USDSGD':'SGD'}
    BBG_ccy_points_scaling = {'USDCNH':10000,'USDHKD':10000,'USDINR':100,'USDIDR':1,'USDTWD':1,'USDKRW':1,'USDSGD':10000}
    
    tenors = [1,2,3,6] # how many months to look at for vol and carry
    email_tables = []
    
    for tenor in tenors:
        #prepare tickers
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
        #get data from bloomberg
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
        
        Static_carry = NDF_points.abs()/spot*100 - 0.12*np.sqrt(tenor)*implied_vol #carry is not annualized
        Vol_carry_ratio = Static_carry*12/tenor / realized_vol #annualized return to be devided by realized vol
        Z_score_Static_carry = Z_score(Static_carry,z_score_period)
        Z_score_Vol_carry_ratio = Z_score(Vol_carry_ratio,z_score_period)
        technicals = ['Static Carry',str(z_score_period)+'dZ of Static Carry','Vol-carry-ratio',str(z_score_period)+'dZ of Vol-carry-ratio']
        results= pd.DataFrame(index=ccy_pairs, columns=technicals).fillna(0.0) #initialize data
        for ccy in ccy_pairs:
            results['Static Carry'][ccy] = Static_carry[ccy].dropna()[-1]
            results[str(z_score_period)+'dZ of Static Carry'][ccy] = Z_score_Static_carry[ccy].dropna()[-1]
            results['Vol-carry-ratio'][ccy] = Vol_carry_ratio[ccy].dropna()[-1]
            results[str(z_score_period)+'dZ of Vol-carry-ratio'][ccy] = Z_score_Vol_carry_ratio[ccy].dropna()[-1]
            
        #email_tables.append(set_style(results).set_caption(str(tenor)+'m result').render())
        email_tables.append(set_style(results).set_caption(str(tenor)+'m result').render())
        gmail.send_mail(email_tables,'Vol-Carry Report')
    print('email sent for vol_carry report')
