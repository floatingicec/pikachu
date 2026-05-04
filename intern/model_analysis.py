from datetime import datetime, timedelta
import os
from sqlalchemy import create_engine, VARCHAR, TIMESTAMP
import pandas as pd
import numpy as np
import warnings
warnings.filterwarnings('ignore')
from itertools import groupby
pd.set_option('display.max_rows', None)
import trading_calendars as tc
import re
from model_engine import data_analysis as DS
import matplotlib.pyplot as plt
import seaborn as sns
sns.set()

pd.set_option('display.max_rows', None)
pd.set_option('display.max_columns', None)

class data_analysis:
    def __init__(self):
        """
        参数初始化，请将该脚本有可能改动的参数，全部放在该初始化列表里，以方便修改
        """

        #数据库链接
        self.engine = create_engine('mysql://yihang:Mariasql!23@nassgcy.synology.me:9000/yihang')

        #分析标的
        #变量Y
# =============================================================================
#         self.Y = ["HSI.HI","000001.SH","399001.SZ"]
#         self.Y_factor = ["CLOSE","CLOSE","CLOSE"]
#         self.Y_market = ["Index_price","Index_price","Index_price"]
# =============================================================================
        
        self.Y = ["HSI.HI"]
        self.Y_factor = ["CLOSE"]
        self.Y_market = ["Index_price"]
        #变量X
# =============================================================================
#         self.X = ["0700.HK","600519.SH"]
#         self.X_factor = ["CLOSE","VOLUME"]
#         self.X_market = ["HKshare_price","Ashare_price"]
# =============================================================================

        self.X = ["0700.HK","3988.HK"]
        self.X_factor = ["CLOSE","CLOSE"]
        self.X_market = ["HKshare_price","HKshare_price"]

        #分析时间段
        self.start_date = datetime(2010, 1, 1)
        self.end_date = datetime(2021, 3, 1)  #开始和结束时间段

        #分析指标条件
        self.delay_time = 10  #用N天前的X分析今天的Y
        self.direction = float(1)  #连续方向，1为连涨 -1为连跌
        self.days = 3  #连续天数
        self.duration = 30  #观察组合表现天数

        #月度振幅参数
        self.month = "03"  #需要计算月份

    def multi_analysis(self,linear_analysis=True,simple_testing=True,calendar_effect=True,month_vol=True,multi_backtesting=True):
        """
        分析功能包括：
        1相关性分析
        2持有分析
        3春节分析
        4月份波动分析
        5场景分析

        需要补充功能
        2X 3Y
        日历 均值突破 成交量突然变大+价格增加 板块
        """
        for Y_number in range(len(self.Y)):
            #--------获取价格数据--------
            Y_raw_data=DS.load_data(self.Y[Y_number], self.Y_factor[Y_number],self.Y_market[Y_number], self.start_date, self.end_date, self.engine)  #获取Y数据
            Y_data=DS.feature_engineer(Y_raw_data, 0, self.Y_factor[Y_number])  #进行特征工程，价格就算对数收益率，量就归一化处理
            X_1_raw_data=DS.load_data(self.X[0], self.X_factor[0],self.X_market[0], self.start_date, self.end_date, self.engine)  #获取X1数据
            X_2_raw_data=DS.load_data(self.X[1], self.X_factor[1],self.X_market[1], self.start_date, self.end_date, self.engine)  #获取X2数据
            X_1_data=DS.feature_engineer(X_1_raw_data, self.delay_time, self.X_factor[0])  #进行特征工程，价格就算对数收益率，量就归一化处理
            X_2_data=DS.feature_engineer(X_2_raw_data, self.delay_time, self.X_factor[1])  #进行特征工程，价格就算对数收益率，量就归一化处理

            analysis_set=pd.merge(Y_data,X_1_data,on='time',how='inner')
            analysis_set=pd.merge(analysis_set,X_2_data,on='time',how='inner')
            analysis_set=analysis_set.dropna()  #合成一个dataframe并消除na

            """"
            1.线性回归
            """
            #--------线性回归--------
            if linear_analysis is True:
                for i in range(len(self.X)):
                    DS.linear_analysis(analysis_set, self.X, self.X_factor,self.Y, self.Y_factor, i, self.delay_time,Y_number)
            """"
            2.简单多空回测
            """
            #--------简单多空回测------------
            if simple_testing is True:
                for i in range(len(self.X)):
                    DS.simple_testing(analysis_set, self.Y,self.X, self.X_factor, i, self.delay_time,Y_number)
            """"
            3.春节效应，春节后10天涨跌幅
            """
            #----------春节效应------------
            if calendar_effect is True:
                co=DS.get_holiday()  #获取春节日期
                DS.calendar_effect(Y_data,co,self.duration, self.Y[Y_number])  #春节前的收益率
            """"
            4.月份的振幅，（最高价-最低价）/最低价
            """
            #----------月份波动幅度------------
            if month_vol is True:
                Y_raw_data_used=Y_raw_data.copy()
                """"
                收盘价分析 振幅统计（月内）
                """
                DS.month_vol(self.Y,Y_raw_data_used, self.month,Y_number)  #每月波动幅度计算
                """"
                两会振幅分析（周度）
                """
                DS.weekly_amplitude_analysis(self.Y,self.Y_market,Y_number,self.month,self.start_date,self.end_date,self.engine)
                """"
                两会振幅分析（日内）
                """
                DS.Amplitude_analysis(self.Y,self.Y_market,Y_number,self.month,self.start_date,self.end_date,self.engine)

            """"
            5.根据不同场景回测，例如
            tencent收盘价连涨3天+茅台volume连涨3天，其他指数之后一个月的变化（这里是所有的指数的变化，而不是Y单独的变化），先展示总体的统计，再展示居然的统计和图片
            direction=1 则为连涨self.days天
            direction=-1 则为连跌self.days天
            """
            #----------场景回测------------
            if multi_backtesting is True:
                Y_data_used=Y_data.copy()
                DS.multi_backtesting(X_1_raw_data, X_2_raw_data,self.direction,self.Y,Y_data_used,self.days,self.duration,Y_number)


if __name__ == "__main__":
    data_analysis = data_analysis()  # 实例化该类  Update_method="Incremental_Updates"
    ###-------模块一-----
    data_analysis.multi_analysis(linear_analysis = False, simple_testing = False, calendar_effect = False, month_vol = False, multi_backtesting = True)   #True 是运行该功能 False 是不运行


    print("finish")