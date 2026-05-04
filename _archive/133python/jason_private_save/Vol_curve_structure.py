# -*- coding: utf-8 -*-
"""
Created on Sat Dec 12 22:53:42 2020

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

def vol_curve_structure():
    looking_back_window = 365 # how many days of data to download
    z_score_period = 60 #how many data slots to calculate z-score
    time_end = dt.datetime.now()
    time_start = time_end - dt.timedelta(days=looking_back_window)
    ccy_pairs= ['USDCNH','USDHKD','USDINR','USDIDR','USDTWD','USDKRW','USDSGD']
    Vol_curve_data = {'USDCNH':[],'USDHKD':[],'USDINR':[],'USDIDR':[],'USDTWD':[],'USDKRW':[],'USDSGD':[]}
    
    tenors = [1,2,3,6,9,12] # how many months to look at for vol and carry
    email_tables = []
    
    for tenor in tenors:
    
        if tenor == 12:
            ticker_implied_vol = []
            for ccy in ccy_pairs:
                ticker_implied_vol.append(ccy+'V1Y Curncy')
        else:
            ticker_implied_vol = []
            for ccy in ccy_pairs:
                ticker_implied_vol.append(ccy+'V'+str(tenor)+'M Curncy')
        
        flds= ['PX_LAST']
        elms= [('periodicitySelection','DAILY')]
        implied_vol = bw.bdh(ticker_implied_vol,flds,time_start,time_end,[],[],elms)
        implied_vol.columns = ccy_pairs
        
        for ccy in ccy_pairs:
            Vol_curve_data[ccy].append(implied_vol[ccy])
    
    for ccy in ccy_pairs:
        FVA_3by3 = np.sqrt( (6* (Vol_curve_data[ccy][3])**2 - 3* (Vol_curve_data[ccy][2])**2) / 3 )
        FVA_3by9 = np.sqrt( (9* (Vol_curve_data[ccy][4])**2 - 3* (Vol_curve_data[ccy][2])**2) / 6 )
        FVA_6by12 = np.sqrt( (12* (Vol_curve_data[ccy][5])**2 - 6* (Vol_curve_data[ccy][3])**2) / 6 )
        
        Vol_curve_data[ccy].append(FVA_3by3)
        Vol_curve_data[ccy].append(FVA_3by3 - Vol_curve_data[ccy][2])
        Vol_curve_data[ccy].append(Z_score(FVA_3by3 - Vol_curve_data[ccy][2], z_score_period))
        
        Vol_curve_data[ccy].append(FVA_3by9)
        Vol_curve_data[ccy].append(FVA_3by9 - Vol_curve_data[ccy][3])
        Vol_curve_data[ccy].append(Z_score(FVA_3by9 - Vol_curve_data[ccy][3], z_score_period))
        
        Vol_curve_data[ccy].append(FVA_6by12)
        Vol_curve_data[ccy].append(FVA_6by12 - Vol_curve_data[ccy][3])
        Vol_curve_data[ccy].append(Z_score(FVA_6by12 - Vol_curve_data[ccy][3], z_score_period))
        
        
        
    technicals = ['1m','2m','3m','6m','9m','1y', '3by6', 'Carry 3by6', str(z_score_period)+'d Z of Carry 3by6', '3by9', 'Carry 3by9', str(z_score_period)+'d Z of Carry 3by9', '6by12', 'Carry 6by12', str(z_score_period)+'d Z of Carry 6by12']
    results= pd.DataFrame(index=ccy_pairs, columns=technicals).fillna(0.0) #initialize data
    for ccy in ccy_pairs:
        for i in range(len(technicals)):
            results[technicals[i]][ccy] = Vol_curve_data[ccy][i][-1]
    
        
    email_tables.append(set_style(results).set_caption('Vol_curve_structure').render())
   # import Jason_gmail as gmail
   # gmail.send_mail(email_tables,'Vol_curve_structure Report')
   # print('email sent for Vol_curve_structure report')