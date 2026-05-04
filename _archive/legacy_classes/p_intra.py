# -*- coding: utf-8 -*-
"""
Created on Mon Apr 25 01:50:24 2022

@author: carso
"""
import warnings
warnings.filterwarnings('ignore')
import pandas as pd
import numpy as np
import time
from sqlalchemy import create_engine, VARCHAR, TIMESTAMP
import datetime as dt
np.set_printoptions(threshold=np.inf)
from scipy.stats.mstats import gmean
import talib as ta
from talib import abstract
import datetime as dt
import matplotlib.pyplot as plt

df_in = pd.DataFrame()
df_in = pd.read_csv("S:/python/csv/CNH_bdbar.csv").set_index('datetime')

df_in.index = pd.to_datetime(df_in.index)
df_in.index = df_in.index.tz_localize(tz=None)

now = dt.datetime.now()

#x = df_in.index.to_series().map(lambda x : tuple(str(x).split(' ')))

df_in['date'],df_in['time'] = zip(*[(d.date(), d.time()) for d in df_in.index])


y=pd.pivot_table(df_in,index='time', values = ['close_price','volumee'])

lt_date = list(df_in['date'].unique())
lt_time = list(df_in['time'].unique())



sliced_df = [pd.pivot_table(df_in[df_in['date']==x],index='time', values = ['close_price','volumee']).rename(columns={'close_price':str(x),'volumee':str(x)+'V'},inplace=False) for x in lt_date]

for i in range(-4,0):
    sliced_df[i].plot(subplots=True)



# y=pd.pivot_table(df_in,index='time', values = ['close_price','volume'])

# lt_date = list(df_in['date'].unique())
# lt_time = list(df_in['time'].unique())



# sliced_df = [pd.pivot_table(df_in[df_in['date']==x],index='time', values = ['close_price','volume']).rename(columns={'close_price':str(x),'volume':str(x)+'V'},inplace=False) for x in lt_date]

# for i in range(-4,0):
#     sliced_df[i].plot(subplots=True)


def p0(df):
    import plotly.express as px
    from plotly.offline import plot
    
    fig = px.line(df)
    plot(fig)
    
    
def p1(df):
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots
    
    # Create figure with secondary y-axis
    fig1 = make_subplots(specs=[[{"secondary_y": True}]])
    
    
    for s in slice:
        # Add traces
        fig.add_trace(
            go.line(x=s.index, y=[40, 50, 60], name="yaxis data"),
            secondary_y=False,
        )
        
        fig.add_trace(
            go.Scatter(x=[2, 3, 4], y=[4, 5, 6], name="yaxis2 data"),
            secondary_y=True,
        )
        
        # Add figure title
        fig.update_layout(
            title_text="Double Y Axis Example"
        )
        
        # Set x-axis title
        fig.update_xaxes(title_text="xaxis title")
        
        # Set y-axes titles
        fig.update_yaxes(title_text="<b>primary</b> yaxis title", secondary_y=False)
        fig.update_yaxes(title_text="<b>secondary</b> yaxis title", secondary_y=True)
        
        fig.show()