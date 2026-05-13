from datetime import datetime, timedelta
import os
from sqlalchemy import create_engine, VARCHAR, TIMESTAMP
import pandas as pd
pd.set_option('display.max_rows', None)
import numpy as np
import warnings
warnings.filterwarnings('ignore')
from itertools import groupby
import exchange_calendars as tc
import re
from src.data.s_data_prep import s_data_prep as sdp
from src.pricing.c_vari import c_vari
from src.data.s_data_analysis import s_data_analysis as sda
from src.data.s_data_load import s_data_load as sdl
from src.data.s_data_plot import s_data_plot as sdplot
import src.core.api_bloomberg as bw
import seaborn as sns
sns.set()
import matplotlib.pyplot as plt
import time as tm
from src.core.cfg_base import (
    Two_meeting_date,
    Spring_Festival,
    last_month_trading_day_df,
    dates,
    bfix
)
pd.set_option('display.max_rows', None)
pd.set_option('display.max_columns', None)
"导出到excel+leg"


if __name__ == "__main__":
    
    ###-------模块1：获取数据分析的df-----     加到前面去
    tic = tm.time()
    #analysis_set, source = core.data_collect()
   


    cnym=c_vari('CNY Curncy',period='m')
    cnyd=c_vari('CNY Curncy',period='D')
    cnhm=c_vari('CNH Curncy',period='m')
    cnhd=c_vari('CNH Curncy',period='D')
 
    cfetm=c_vari(".CFETRMH5 Index",period='m')
    cfetd=c_vari(".CFETRMH5 Index",period='D')
    
    cnhm.ref(update=True)
    cnhd.ref(update=True)
    
    cfetm.ref(update=True)
    cfetd.ref(update=True)
    
    fx24=sda.tza(cnhm.df_raw)
    
    
    ntnd=c_vari('NTN+1M '+bfix[11],period='D')
    try11=c_vari('TRY11 Curncy')
    
    twaf = ntnd-try11
    
    #cnym.pvplot1()
    toc = tm.time()
    print ('time used(China_routine):  '+str(round((toc-tic),4)))
    print("core class - end")
    
    
    