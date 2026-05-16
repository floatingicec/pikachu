# -*- coding: utf-8 -*-
"""
Created on Fri Jun  5 18:11:49 2020
intraday plot of fx and volume
@author: carso

"""
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
import numpy as np
import pandas as pd
import datetime as dt
import logging

logger = logging.getLogger(__name__)
#import talib as ta


def intra_plot(f_input : str ='csv/CNH_bdbar.csv',f_output='png/CNH.png',freq:int=4,sep_vol_chart=False,tighten=True):
    #preparing data
    data = pd.read_csv(f_input)
    time_ = data['datetime']
    open_ = data['open_price']
    high_ = data['high_price']
    low_ = data['low_price']
    close_ = data['close_price']
    volume_ = data['volumee']
    dt_time_ = pd.to_datetime(time_)
    dt_timespan = dt_time_.max()-dt_time_.min()
    dt_ts_day=dt_timespan/dt.timedelta(days=1)
    dt_ts_4h=dt_timespan/dt.timedelta(hours=freq)
    fig = plt.figure(figsize=(10,5))
    #slice
    nrow = int(len(dt_time_)*3/dt_ts_day)
    data = data.iloc[-nrow+1:-1,:]
    # time_ = data['datetime']
    # open_ = data['open_price']
    # high_ = data['high_price']
    # low_ = data['low_price']
    # close_ = data['close_price']
    # volume_ = data['numEvents']
    dt_time_ = pd.to_datetime(time_)
    
    if (sep_vol_chart):
         #preparing figure 
        fig.suptitle('Intraday charts (time by default 5 minutes)')
       #find the 1st/2nd xtick loc
        it_ = enumerate(dt_time_)
        lb_first = next(x for x, val in it_ if val.minute==0 and val.hour %freq==0) #loc 1st
        lb_second = next(x for x, val in it_ if val.minute==0 and val.hour %freq==0) #loc 2nd
        lb_all = [y for y,val in enumerate(dt_time_) if val.minute==0 and val.hour %freq==0]
        lb_total = [l for l in dt_time_ if l.hour%freq==0 and l.minute==0] #list of labels
        #axis turnover
        axv = plt.subplot2grid((5,3),(3,0),rowspan=2,colspan=3)
        axv.bar(np.arange(time_.size),volume_.values)
        axv.set_xlabel("Time (label : "+ str(freq) + " hours)")
        axv.set_ylabel("Turnover")
        #locator for bar doesnot work as bar changes xvalues from dates to float.
        axv.tick_params(axis='both',length =3,labelsize=10)
        #axv.set_xticks(np.arange(lb_first,dt_time_.size,lb_second-lb_first)) #xticks = location index
        #axv.set_xticks(np.arange(lb_first,dt_time_.size-1,lb_second-lb_first))
        axv.set_xticks(lb_all)
        axv.set_xticklabels([l.strftime('%b-%d %Hh') for l in lb_total], rotation = 90)
        #axis price
        axt = plt.subplot2grid((5,3),(0,0),rowspan=3,colspan=3)
        #axt.plot(time_.values,close_.values)
        axt.plot(time_,close_)
        axt.get_xaxis().set_visible(False)
        #axt.set_xticklabels([])
        axt.set_ylabel('Price')
        axt.get_yaxis().set_major_formatter(mticker.StrMethodFormatter("{x:.4f}"))
        axt.grid(True)
    else:#if on same axis..easier cuz x is not categoral axis
        fig.suptitle('CNH intraday price and volume plot (time by default 5 minutes)')
        ax = plt.subplot2grid((1,1),(0,0),rowspan=1,colspan=1)
        ax.plot(dt_time_.values,close_.values,color='teal',linewidth=2.5)
        plt.xlabel("Time (Default label : "+ str(freq) + " hours)")
        plt.ylabel("Price")
        ax.get_yaxis().set_major_formatter(mticker.StrMethodFormatter("{x:.4f}"))
        axv = ax.twinx() #same x
        axv.fill_between(dt_time_.values,0,volume_.values,alpha=0.5) #fill values vs 0 line
        if dt_ts_4h >= 7:
            #ax.get_xaxis().set_major_locator(mdates.DayLocator(interval=1))
            ax.get_xaxis().set_major_locator(mdates.HourLocator(interval=dt_ts_4h/20*freq))
        else:
            ax.get_xaxis().set_major_locator(mdates.HourLocator(interval=freq))
        ax.get_xaxis().set_major_formatter(mdates.DateFormatter('%b-%d %Hh'))
        #ax.xaxis.set_minor_locator(mdates.HourLocator(interval=freq//4))
        #ax.xaxis.set_minor_formatter(mdates.DateFormatter('%B-%D-%H:%M'))
        #axv.set_xticklabels(axv.get_xticklabels(), rotation=90)
        ax.tick_params(axis='x',labelrotation=90)
        plt.ylim(0,volume_.max()*1.2)
        plt.ylabel("Turnover")
        axv.grid(False)
        #axv.get_xaxis().set_visible(True)
        #axis price
        #plt.gcf().autofmt_xdate()
    
    
    #axis formatting for 'plot'
    
    #axv.xaxis.set_major_locator(mdates.HourLocator(interval=3))
    #axv.xaxis.set_major_formatter(mdates.DateFormatter('%D-%H:%M'))

    plt.style.use('seaborn')
    if tighten: plt.gcf().tight_layout()
    plt.gcf().savefig(f_output, dpi = 200)
    plt.show()
    
    logger.info("intra_plot end")     

