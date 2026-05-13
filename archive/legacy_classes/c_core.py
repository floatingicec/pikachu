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
    #last_month_trading_day_df,
    #dates
)
pd.set_option('display.max_rows', None)
pd.set_option('display.max_columns', None)
"导出到excel+leg"

class c_core:
    def __init__(self):
        """
        参数初始化，请将该脚本有可能改动的参数，全部放在该初始化列表里，以方便修改
        """
        #——————需要调整的参数部分————————
        #变量Y
        self.X_code = ['CNH Curncy']
        self.X_feat = ['diff']
        self.X_filt = []
        self.Y_code = ['HI1 Index']
        
        #分析指标条件
        
        self.duration = [1,3,10,30,90] #观察事件发生后组合表现天数
        #时间周期pip install MySQL-python
        self.period = "D" #可选择任意时间切分形式"D", "W", "M", "Q" 如果所选的时间片段比数据库中调用的数据更加细，那么仅能以数据库中的时间间隔呈现
        #self.special_day = last_month_trading_day_df

        #——————固定变量———————
        self.signal = dict()
        self.win_rate = dict()
        self.result = dict()
        self.event_list = pd.DataFrame()
        #是否启用不同的函数
        self.event_effect = [1, 0, 0]
        #分析时间段
        self.start_date = datetime(2010, 1, 1)
        self.end_date = datetime.today() #datetime.today() #开始和结束时间段
        self.X=[]
        self.Y=[]
        self.init_vari()
    
    def init_vari(self):
        for x in self.X_code:
            self.X.append(c_vari().load(x))
        for y in self.Y_code:
            self.Y.append(c_vari().load(y))
        #not desired to force period to match first    
    
    def data_collect(self):
        return
        #if len(analysis_raw_set) == 0:
         #   print("(warning): The time format of X and Y do not match")

        #analysis_set = analysis_raw_set.dropna().reset_index(drop=True)
        #return analysis_set, source

    def period_return(self, analysis_set):
        compare = pd.DataFrame()
        compare = c_data_prep.period_performance(analysis_set, self.period)
        return compare

    def multi_analysis(self, analysis_set_raw):
        """
        模块1：事件驱动，通过量化或者手动输入时间点的方法筛选出需要回测的时间段进行对Y标的的分析
        本模块是事件驱动策略，也是我们program最希望实现的第一个功能，通过特定场景，比如上证+标普500指数连跌5%三天
        """
        if self.event_effect[0] == 1:
            """
            1.1: 根据X标的的单独变化，比如连跌2%达3天从而筛选出历史中符合场景的日子进行量化分析
            """
            a=core.X[0].feat('pct_chg')
            b=core.Y[0].feat('close')
            l=[-10,-5,-3,-1,0,1,3,5,10,30]
            f="<-0.03"
            ev=sda.df_filt(a,f)
            df_raw=core.X[0].df_raw
            df_feat=core.X[0].df_feat
            x=core.X[0]
            y=core.Y[0]
            da= pd.date_range(start='2021/04/01',end='2021/10/10')
            
            
        if self.event_effect[1] == 1:
            """
            1.2: 根据X标的的联合变化，比如连跌2%达3天从而筛选出历史中符合场景的日子进行量化分析
            """
            event_list = analysis_set['datetime']  #交易时间段
            for X_number in range(len(self.X["name"])):  #对每一个X轮流分析
                event_list_tem = c_data_analysis.signal_direction(analysis_set, self.X, X_number, self.Y, Y_number)  #获取到了X标的连跌三周的日期list
                try:
                    event_list = pd.merge(event_list, event_list_tem, how='inner')  #选取每个X标的符合条件日期的交集，这个交集就是多表量下
                except:
                    print(f"(warning): The conditions you set are too harsh, and there is no corresponding scene in history for {self.X['name'][X_number]}")
                    event_list = None
            if event_list is None or len(event_list) == 0:
                print("(warning): The conditions you set are too harsh, and there is no corresponding scene in history")
            else:
                title = ['situation back-testing for %s' % (self.Y['name'][Y_number]), 'Nth Time', self.Y["plt_style"][Y_number]]  #绘图标题
                show_df, win_rate = c_data_analysis.his_plt(analysis_set, event_list, title, self.X, X_number, self.Y, Y_number, self.duration)
                self.signal['fun2_Y_' + str(Y_number)] = event_list
                self.result['fun2_Y_' + str(Y_number)] = show_df
                self.win_rate['fun2_Y_' + str(Y_number)] = win_rate

        if self.event_effect[2] == 1:
            """
            1.3: 根据特定日期，比如两会结束时间点，绘制出此后的股价收益率表现
            """
            event_list = self.special_day  #自动义的时间段，这里是两会的时间段
            title = ['event_driven_performance for %s' %self.Y['name'][Y_number], 'Nth Time', self.Y["plt_style"][Y_number]]  #绘图标题
            try:
                show_df, win_rate = c_data_analysis.his_plt(analysis_set, event_list, title, self.X, X_number, self.Y, Y_number,
                                                        self.duration)
            except:
                print("(warning): There is a difference between the event time format and the call time format, please check self.period")
            self.signal['fun3_Y_' + str(Y_number)] = event_list
            self.result['fun3_Y_' + str(Y_number)] = show_df
            self.win_rate['fun3_Y_' + str(Y_number)] = win_rate
        return [self.result, self.signal, self.win_rate]

if __name__ == "__main__":
    core = c_core()  # 实例化该类  Update_method="Incremental_Updates"
    ###-------模块1：获取数据分析的df-----     加到前面去
    tic = tm.time()
    #analysis_set, source = core.data_collect()
    core.X[0].feat('pct_chg')
    core.Y[0].feat('EMA',200)
    toc = tm.time()
    print('time used(data collect)  :  '+str(round((toc-tic),4)))
    ###-------模块2：分析数据-----
    tic = tm.time()
    #core.multi_analysis(core.X[0].df_feat)
            

    l=[-10,-5,-3,-1,0,1,3,5,10,30]
    f="<0.03,>0.02,>-0.01"
    ev1=sda.df_filt(core.X[0].df_feat,f)
    #ev=sda.df_filt(a,f)
    #compare = core.period_return(analysis_set)
    #result, signal, win_rate = core.multi_analysis(analysis_set)   #True 是运行该功能 False 是不运行
    toc = tm.time()
    df_raw=core.X[0].df_raw
    x_feat=core.X[0].df_feat
    x=core.X[0]
    y=core.Y[0]
    ev=sda.df_filt(df_ind=x_feat,fil_str="<-0.02,>0.02")
    h1= sda.hist(x.df_raw,ev.index,[-2,0,1,3,5],"Rn")
    da= pd.date_range(start='2021/04/01',end='2025/03/21')



    cnym=c_vari('CNY Curncy',period='m')
    
    cnyd=c_vari('CNY Curncy',period='D')
    
    cnhm=c_vari('CNH Curncy',period='m')
    cnhm.ref(update=True)
    cnhd=c_vari('CNH Curncy',period='D')
    cnhd.ref(update=True)
    audm=c_vari('AUD Curncy',period='m')
    audd=c_vari('AUD Curncy',period='D')
    cfetm=c_vari(".CFETRMH5 Index",period='m')
    cfetd=c_vari(".CFETRMH5 Index",period='D')
    btcm=c_vari("XBTUSD Curncy",period='m')
    btcd=c_vari("XBTUSD Curncy",period='D')
    xaum=c_vari("XAUUSD Curncy",period='m')
    xaud=c_vari("XAUUSD Curncy",period='D')
    
    ans= sda.tza(cnhm.df_raw)
    plt.figure(figsize=(3, 2))
    ax = plt.subplot(111,frame_on=True)
    ax.xaxis.set_visible(False)
    ax.yaxis.set_visible(False)
    
    
    import os
    os.chdir('U:/pythonN')
    ans.style.format('{:.5f}')
    ans=ans.round(5)
    pd.plotting.table(ax,ans)
    
    plt.savefig('png/tzacnh.png',dpi =200,bbox_inches='tight')
    
    plt.figure(figsize=(3, 2))
    ansxau= sda.tza(xaum.df_raw)
    ansxau.style.format('{:.5f}')
    ansxau=ansxau.round(5)
    ax1 = plt.subplot(111,frame_on=True)
    ax1.xaxis.set_visible(False)
    ax1.yaxis.set_visible(False)
    pd.plotting.table(ax1,ansxau)
    plt.savefig('png/tzazau.png',facecolor=plt.gcf().get_facecolor(),edgecolor='none',dpi = 200,bbox_inches='tight')
    
    
    #cnym.pvplot1()
    print ('time used(multi analysis):  '+str(round((toc-tic),4)))
    print("core class - end")