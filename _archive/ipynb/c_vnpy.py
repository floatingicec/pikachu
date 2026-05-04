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
from p_load import c_data_prep
from p_ana import c_data_analysis
from p_plot import c_data_plot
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
pd.set_option('display.max_columns', None)
"导出到excel+leg"

class c_vnpy:
    def __init__(self):
        """
        参数初始化，请将该脚本有可能改动的参数，全部放在该初始化列表里，以方便修改
        """

        #分析标的
        #变量Y   多Y 改成class
        self.Y = {"index": ["Y"], #这个地方不用改,加在这里是防止XY标的名重合
                  "name": ["Bond_price"],
                  "factor": ["close_price", "close_price"],# 可选项目：`HIGH`,`LOW`,`CLOSE`,`VOLUME`, `AMPLITUDE`-`AMPLITUDE%`
                  "market": ["CSV", "US_share"],
                  "delay_time": [0, 0],
                  "plt_style": ["Cumulative return", "Cumulative return"] # 画图是画累计收益率还是当日收益率的名称 "Cumulative return" 与 "Daily return"
                  }   #该字典包含Y变量所有的信息
        #变量X
        self.X = {"index": ["X"], #这个地方不用改,加在这里是防止XY标的名重合
                  "name": ["Bond_future_price"], #[], #,
                  "factor": ["close_price", "close_price"],  #  可选项目：`HIGH`,`LOW`,`CLOSE`,`VOLUME`, `AMPLITUDE`-振幅
                  "market": ["CSV", "CSV"],
                  "delay_time": [0, 0],
                  "direction": [[-0.01, -0.01], [-0.05, -0.01]]}   #该字典包含X变量所有的信息以及特征处理的方法
        #分析时间段
        self.start_date = datetime(2018, 1, 1)
        self.end_date = datetime(2021, 3, 1) #datetime.today() #开始和结束时间段
        self.period = "d" #只有"d"和"1min"两种数据格式
        #分析指标条件
        self.duration = [-1, 5] #观察事件发生后组合表现天数

        #时间周期pip install MySQL-python
        self.signal = dict()
        self.win_rate = dict()
        self.result = dict()
        self.event_list = pd.DataFrame()
        self.special_day = last_month_trading_day_df

        #是否启用不同的函数
        self.event_effect = [0, 0, 1]

    def data_collect_vnpy(self):

        """
        模块0: 数据读取与处理
        输入：下载数据的信息
        输出：根据信息输出对应标的+对应时间格式的数据
        """
        if sum(self.event_effect) >1:
            print("VNPY can only backtest one scenario at a time, please modify self.event_effect")
            return None, None

        engine = create_engine('mysql://yihang:Mariasql!23@nassgcy.synology.me:9000/vnpy')
        engine.execute(f"truncate `dbbaroverview`")
        engine.execute(f"truncate `dbbardata`")
        engine.execute(f"truncate `duration`")
        engine.execute(f"truncate `signal`")
        engine.dispose()
        source = dict()
        analysis_raw_set = dates
        for Y_number in range(len(self.Y["name"])):
            if self.Y["market"][Y_number] == "CSV":
                Y_raw_data = c_data_prep.load_csv(self, Y_number, "Y")
                c_data_prep.data_to_vnpy(Y_raw_data, self.Y['name'][Y_number], self.period)
                Y_raw_data = c_data_prep.csv_fil(self, Y_raw_data, self.Y['index'][0], Y_number)
                Y_raw_data.iloc[:, 1] = Y_raw_data.iloc[:, 1].shift(self.Y['delay_time'][Y_number])  # delay时间
                analysis_raw_set = pd.merge(analysis_raw_set, Y_raw_data, on='datetime',
                                            how='outer')  # 将X与Y的原始数据合并成一个df
                source[self.Y["name"][Y_number]] = "Bloomberg"
                # 绘制CSV的的走势
                Y_raw_data.set_index('datetime').plot.line()
                plt.show()
            else:
                engine = create_engine(f"mysql://yihang:Mariasql!23@nassgcy.synology.me:9000/{self.Y['market'][Y_number]}")
                Y_raw_data = c_data_prep.load_sql(self.Y, Y_number, self.start_date, self.end_date, engine, self.period)  #获取Y原始数据
                Y_raw_data_vnpy = c_data_prep.load_sql_vnpy(self.Y, Y_number, self.start_date, self.end_date, engine, self.period)
                c_data_prep.data_to_vnpy(Y_raw_data_vnpy, self.Y['name'][Y_number], self.period)
                Y_raw_data.iloc[:, 1] = Y_raw_data.iloc[:, 1].shift(self.Y['delay_time'][Y_number])  # delay时间
                analysis_raw_set = pd.merge(analysis_raw_set, Y_raw_data, on='datetime',
                                            how='outer')  # 将X与Y的原始数据合并成一个df
                source[self.Y["name"][Y_number]] = "Wind"
                Y_raw_data.set_index('datetime').plot.line()
                plt.show()
                engine.dispose()

        for X_number in range(len(self.X["name"])):
            if self.X["market"][X_number] == "CSV":
                X_raw_data = c_data_prep.load_csv(self, X_number, "X")
                c_data_prep.data_to_vnpy(X_raw_data, self.X['name'][X_number], self.period)
                X_raw_data = c_data_prep.csv_fil(self, X_raw_data, self.X['index'][0], X_number)
                X_raw_data.iloc[:, 1] = X_raw_data.iloc[:, 1].shift(self.Y['delay_time'][X_number])  # delay时间
                analysis_raw_set = pd.merge(analysis_raw_set, X_raw_data, on='datetime',
                                            how='inner')  # 将X与Y的原始数据合并成一个df
                source[self.X["name"][X_number]] = "Bloomberg"
                # 绘制CSV的的走势
                X_raw_data.set_index('datetime').plot.line()
                plt.show()
            else:
                engine = create_engine(f"mysql://yihang:Mariasql!23@nassgcy.synology.me:9000/{self.X['market'][X_number]}")
                X_raw_data = c_data_prep.load_sql(self.X, X_number, self.start_date, self.end_date, engine, self.period)
                X_raw_data_vnpy = c_data_prep.load_sql_vnpy(self.X, X_number, self.start_date, self.end_date, engine, self.period)
                c_data_prep.data_to_vnpy(X_raw_data_vnpy, self.X['name'][X_number], self.period)
                X_raw_data.iloc[:, 1] = X_raw_data.iloc[:, 1].shift(self.Y['delay_time'][X_number])  # delay时间
                analysis_raw_set = pd.merge(analysis_raw_set, X_raw_data, on='datetime',
                                            how='inner')  # 将X与Y的原始数据合并成一个df
                source[self.X["name"][X_number]] = "Wind"
                X_raw_data.set_index('datetime').plot.line()
                plt.show()
                engine.dispose()

        if len(analysis_raw_set) == 0:
            print("The time format of X and Y do not match")

        analysis_set = analysis_raw_set.dropna().reset_index(drop=True)  #消除na
        return analysis_set, source


    def multi_analysis(self, analysis_set_raw):
        """
        模块1：事件驱动，通过量化或者手动输入时间点的方法筛选出需要回测的时间段进行对Y标的的分析
        本模块是事件驱动策略，也是我们program最希望实现的第一个功能，通过特定场景，比如上证+标普500指数连跌5%三天
        """

        for Y_number in range(len(self.Y['name'])):
            analysis_set = analysis_set_raw.iloc[:, [0, Y_number+1] + [i for i in range(len(self.Y['name'])+1, len(analysis_set_raw.columns))]]
            if self.event_effect[0] == 1:
                """
                1.1: 根据X标的的单独变化，比如连跌2%达3天从而筛选出历史中符合场景的日子进行量化分析
                """
                for X_number in range(len(self.X["name"])):  #对每一个X轮流分析
                    event_list = c_data_analysis.signal_direction(analysis_set, self.X, X_number, self.Y, Y_number)  #获取到了X标的连跌三周的日期list
                    title = ['situation back-testing based on %s_%s for %s' % (self.X['name'][X_number], self.X['factor'][X_number], self.Y['name'][Y_number]), 'Nth Time', self.Y["plt_style"][Y_number]]  #绘图标题
                    show_df, win_rate = c_data_analysis.his_plt(analysis_set, event_list, title, self.X, X_number, self.Y, Y_number, self.duration)
                    self.signal['fun1_Y_' + str(Y_number) + '_X_' + str(X_number)] = event_list
                    self.result['fun1_Y_' + str(Y_number) + '_X_'+str(X_number)] = show_df
                    self.win_rate['fun1_Y_' + str(Y_number) + '_X_'+str(X_number)] = win_rate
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
                        print(f"The conditions you set are too harsh, and there is no corresponding scene in history for {self.X['name'][X_number]}")
                        event_list = None
                if event_list is None or len(event_list) == 0:
                    print("The conditions you set are too harsh, and there is no corresponding scene in history")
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
                for Y_number in range(len(self.Y["name"])):  #对每一个X轮流分析
                    event_list = self.special_day  #自动义的时间段，这里是两会的时间段
                    title = ['event_driven_performance for %s' %self.Y['name'][Y_number], 'Nth Time', self.Y["plt_style"][Y_number]]  #绘图标题
                    try:
                        show_df, win_rate = c_data_analysis.his_plt(analysis_set, event_list, title, self.X, 0, self.Y, Y_number,
                                                                self.duration)
                        self.signal['fun3_Y_' + str(Y_number)] = event_list
                        self.result['fun3_Y_' + str(Y_number)] = show_df
                        self.win_rate['fun3_Y_' + str(Y_number)] = win_rate
                    except:
                        print("There is a difference between the event time format and the call time format, please check self.period")

        return [self.result, self.signal, self.win_rate]

    def vnpy_star(self, signal):
        engine = create_engine('mysql://yihang:Mariasql!23@nassgcy.synology.me:9000/vnpy')
        for key, value in signal.items():
            signal = pd.DataFrame(value)

        signal.to_sql(name='signal', con=engine, if_exists='append', index=False)
        pd.DataFrame(self.duration).to_sql(name='duration', con=engine, if_exists='append', index=False)
        engine.dispose()



if __name__ == "__main__":
    core = c_vnpy()  # 实例化该类  Update_method="Incremental_Updates"
    ###-------模块1：获取数据分析的df-----     加到前面去
    tic = tm.time()
    #在这获取并存储数据df，在原本基础上改为，获取几个DF然后存入
    analysis_set, source = core.data_collect_vnpy()
    toc = tm.time()
    # if analysis_set is None:
    #     print("there is no data in our sql or CSV")
    # else:
    #     print ('time used(data collect)  :  '+str(toc-tic))
    #     # ###-------模块2：分析数据-----
    #     tic = tm.time()
    #     #在这里调用VNPY回测模块 再结合signal获取图像结果
    #     result, signal, win_rate = core.multi_analysis(analysis_set)   #True 是运行该功能 False 是不运行
    #     toc = tm.time()
    #     print('time used(multi analysis):  '+str(toc-tic))
    #     print("core class - end")
    #     signal_result = core.vnpy_star(list(signal for thing in signal)[0])   #True 是运行该功能 False 是不运行
