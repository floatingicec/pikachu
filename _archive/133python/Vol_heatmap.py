# -*- coding: utf-8 -*-
"""
Created on Sat Dec 12 17:26:31 2020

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

def vol_heatmap():
    looking_back_window = 365 # how many days of data to download
    z_score_period = 90 #how many data slots to calculate z-score
    time_end = dt.datetime.now()
    time_start = time_end - dt.timedelta(days=looking_back_window)
    ccy_pairs= ['USDCNH','USDHKD','USDINR','USDIDR','USDTWD','USDKRW','USDSGD']
    BBG_ccy_NDF_mapping = {'USDCNH':'CNH','USDHKD':'HKD','USDINR':'IRN','USDIDR':'IHN','USDTWD':'NTN','USDKRW':'KWN','USDSGD':'SGD'}
    BBG_ccy_points_scaling = {'USDCNH':10000,'USDHKD':10000,'USDINR':100,'USDIDR':1,'USDTWD':1,'USDKRW':1,'USDSGD':10000}
    
    tenors = [1,2,3,6] # how many months to look at for vol and carry
    email_tables = []
    
    for tenor in tenors:
    
        ticker_implied_vol = []
        for ccy in ccy_pairs:
            ticker_implied_vol.append(ccy+'V'+str(tenor)+'M Curncy')
        
        ticker_realized_vol = []
        for ccy in ccy_pairs:
            ticker_realized_vol.append(ccy+'H'+str(tenor)+'M Curncy')
            
        ticker_RR = []
        for ccy in ccy_pairs:
            ticker_RR.append(ccy+'25R'+str(tenor)+'M Curncy')
        
        ticker_BF = []
        for ccy in ccy_pairs:
            ticker_BF.append(ccy+'25B'+str(tenor)+'M Curncy')
        
        flds= ['PX_LAST']
        elms= [('periodicitySelection','DAILY')]
        implied_vol = bw.bdh(ticker_implied_vol,flds,time_start,time_end,[],[],elms)
        realized_vol = bw.bdh(ticker_realized_vol,flds,time_start,time_end,[],[],elms)
        RR = bw.bdh(ticker_RR,flds,time_start,time_end,[],[],elms)
        BF = bw.bdh(ticker_BF,flds,time_start,time_end,[],[],elms)
        
        implied_vol.columns = ccy_pairs
        realized_vol.columns = ccy_pairs
        RR.columns = ccy_pairs
        BF.columns = ccy_pairs
        
        implied_realized_diff = implied_vol - realized_vol
        Vol_adj_RR = RR / implied_vol
        Vol_adj_BF = BF / implied_vol
        Z_score_implied_realized_diff = Z_score(implied_realized_diff,z_score_period)
        Z_score_RR = Z_score(RR,z_score_period)
        Z_score_BF = Z_score(BF,z_score_period)
        Z_score_Vol_adj_RR = Z_score(Vol_adj_RR,z_score_period)
        Z_score_Vol_adj_BF = Z_score(Vol_adj_BF,z_score_period)
        
        technicals = [str(tenor)+'m I-vol','H-vol','diff',str(z_score_period)+'dZ_diff','25d RR',str(z_score_period)+'dZ_25d RR','Vol-adj 25d RR',str(z_score_period)+'dZ_Vol-adj 25d RR','25d BF',str(z_score_period)+'dZ_25d BF','Vol-adj 25d BF',str(z_score_period)+'dZ_Vol-adj 25d BF']
        results= pd.DataFrame(index=ccy_pairs, columns=technicals).fillna(0.0) #initialize data
        for ccy in ccy_pairs:
            # results[str(tenor)+'m I-vol'][ccy] = implied_vol[ccy][-1]
            # results['H-vol'][ccy] = realized_vol[ccy][-1]
            
            # results['diff'][ccy] = implied_realized_diff[ccy][-1]
            # results[str(z_score_period)+'dZ_diff'][ccy] = Z_score_implied_realized_diff[ccy][-1]
            
            # results['25d RR'][ccy] = RR[ccy][-1]
            # results[str(z_score_period)+'dZ_25d RR'][ccy] = Z_score_RR[ccy][-1]
            # results['Vol-adj 25d RR'][ccy] = Vol_adj_RR[ccy][-1]
            # results[str(z_score_period)+'dZ_Vol-adj 25d RR'][ccy] = Z_score_Vol_adj_RR[ccy][-1]
            
            # results['25d BF'][ccy] = BF[ccy][-1]
            # results[str(z_score_period)+'dZ_25d BF'][ccy] = Z_score_BF[ccy][-1]
            # results['Vol-adj 25d BF'][ccy] = Vol_adj_BF[ccy][-1]
            # results[str(z_score_period)+'dZ_Vol-adj 25d BF'][ccy] = Z_score_Vol_adj_BF[ccy][-1]
            results[str(tenor)+'m I-vol'][ccy] = implied_vol[ccy].dropna()[-1]
            results['H-vol'][ccy] = realized_vol[ccy].dropna()[-1]
            
            results['diff'][ccy] = implied_realized_diff[ccy].dropna()[-1]
            results[str(z_score_period)+'dZ_diff'][ccy] = Z_score_implied_realized_diff[ccy].dropna()[-1]
            
            results['25d RR'][ccy] = RR[ccy].dropna()[-1]
            results[str(z_score_period)+'dZ_25d RR'][ccy] = Z_score_RR[ccy].dropna()[-1]
            results['Vol-adj 25d RR'][ccy] = Vol_adj_RR[ccy].dropna()[-1]
            results[str(z_score_period)+'dZ_Vol-adj 25d RR'][ccy] = Z_score_Vol_adj_RR[ccy].dropna()[-1]
            
            results['25d BF'][ccy] = BF[ccy].dropna()[-1]
            results[str(z_score_period)+'dZ_25d BF'][ccy] = Z_score_BF[ccy].dropna()[-1]
            results['Vol-adj 25d BF'][ccy] = Vol_adj_BF[ccy].dropna()[-1]
            results[str(z_score_period)+'dZ_Vol-adj 25d BF'][ccy] = Z_score_Vol_adj_BF[ccy].dropna()[-1]
            
        #email_tables.append(set_style(results).set_caption(str(tenor)+'m result').render())
        email_tables.append(results.round(2))
    
    
    gmail.send_mail(email_tables,'Vol_heatmap Report')
    print('email sent for vol_heatmap')