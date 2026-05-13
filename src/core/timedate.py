# -*- coding: utf-8 -*-
"""
Created on Wed Feb  2 17:01:07 2022

@author: carso
"""
import pytz as tz
from datetime import datetime as dt
CT = tz.timezone('America/Chicago')

summer_day = dt(2010, 7, 4, 0, 1, 1)
bar = CT.localize(summer_day, is_dst=None)
bar.tzname()


christmas = dt(2010, 12, 25, 0, 1, 1)
foo = CT.localize(christmas, is_dst=None)
foo.tzname()
from datetime import datetime
from zoneinfo import ZoneInfo

dt.replace(tzinfo=None)
dt.replace(tzinfo=Zoneinfo('US/Eastern'))
dt.astimezone(pytz)
df[0] = df[0].dt.tz_convert("UTC")
cse=cs['datetime'].dt.tz_convert('Europe/London')
timestamp

Datetimeindex
x.index.tz_localize(tz=None)

to_pydatetime()

datetime.Timestamp()


numpy.datetime64('2012-05-01T01:00:00.000000+0100)
testdata['time'].apply(lambda x: x.replace(tzinfo=None))     
testdata['time'].dt.tz_localize(None)    #remove tz to naive
                 
pd.Timestamp()

import pandas as pd
import numpy as np
import datetime as dt
from src.data.s_data_prep import s_data_prep as sdp
cs=pd.read_csv("csv/CNH_bdbar.csv").set_index('datetime')

local_t=[7,9]
df_input = cs
