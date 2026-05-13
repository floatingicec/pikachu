# -*- coding: utf-8 -*-
"""
Created on Mon Jun 27 20:02:12 2022

@author: carso
"""
from datetime import datetime, timedelta
import os
from sqlalchemy import create_engine, VARCHAR, TIMESTAMP
import pandas as pd
pd.set_option('display.max_rows', None)
import numpy as np
import warnings
warnings.filterwarnings('ignore')
from itertools import groupby
import trading_calendars as tc
import re
from s_data_prep import s_data_prep as sdp
from c_vari import c_vari
from s_data_analysis import s_data_analysis as sda
from s_data_load import s_data_load as sdl
from s_data_plot import s_data_plot as sdplot
import seaborn as sns
sns.set()
import matplotlib.pyplot as plt
import time as tm
from cfg_base import (
    Two_meeting_date,
    Spring_Festival,
    last_month_trading_day_df,
    dates
)
pd.set_option('display.max_rows', None)



cnhm = c_vari(period='m')
cnhm.load('CNH Curncy')


hi1m = c_vari(period='m')
hi1m.load('HI1 Index')

mng = hi1m.df_raw.between_time('09:15','12:00')

mng = mng.reset_index()

mng['date'] = mng['datetime'].apply(lambda x:x.date())

x= mng.groupby('date')

pct  = (x['close_price'].last()-x['low_price'].min())/(x['high_price'].max() - x['low_price'].min())


afn = hi1m.df_raw.between_time('13:00','16:30').reset_index()

afn['date'] = afn['datetime'].apply(lambda x:x.date())
y= afn.groupby('date')

afnrn = (y['close_price'].last()-y['open_price'].first())/y['open_price'].first()




sub8  = hsid.df_feat.loc[hsid.df_feat['dm']==8,:]
sub9  = hsid.df_feat.loc[hsid.df_feat['dm']==9,:]


