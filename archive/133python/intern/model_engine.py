"""
用于调用的方法两类
1存入读取类
2分析方法类（如回归）
    第一类 相关分析
        一致性
        回测
        相关性
        线性回归
    第二类 因子分析
        因子权重
        因子收益

可用的包有：
1yahoo
2wind
3彭博
4rqdata
5tushare
"""
#import baostock as bs
import pandas as pd
import os
from sqlalchemy import create_engine, VARCHAR, TIMESTAMP
import pandas as pd
import warnings
warnings.filterwarnings('ignore')
import pandas as pd
import numpy as np
from statsmodels.formula.api import ols
from statsmodels.stats.anova import anova_lm
from datetime import datetime, timedelta
import math
#import trading_calendars as tc
import matplotlib.pyplot as plt
import scipy.stats as sci
from plotnine import *
import seaborn as sns
sns.set()
from scipy import stats
import matplotlib.dates as mdate
from matplotlib.ticker import FuncFormatter
from model_base import global_index


np.set_printoptions(threshold=np.inf)

from WindPy import w
w.start()  # 默认命令超时时间为120秒，如需设置超时时间可以加入waitTime参数，例如waitTime=60,即设置命令超时时间为60秒
w.isconnected()  # 判断WindPy是否已经登录成功


def to_percent(temp, position):
  return '%1.0f'%(100*temp) + '%'  #设定绘制格式

class data_analysis:

    def __init__(self):
        """
        板块1：model_download_data.py 数据下载模块
        """
    @staticmethod
    def form_wind_to_sql(engine,start_date,end_date,market_name,save_name):
        """
        1.1从WIND获取需要下载的数据集合并且下载
        """
        all_a = w.wset("SectorConstituent", date=end_date, sector=market_name)   #从wind中获取市场标的合集
        all_Code = (list(pd.Series(all_a.Data[1])))  # 获取的是列表数据
        for name in all_Code[0:]:
            data_analysis.save_from_wind(engine,start_date, end_date,name, save_name)

    @staticmethod
    def index_form_wind_to_sql(engine, start_date, end_date, name, save_name):
        """
        1.2存入index数据到SQL
        """
        data_analysis.save_from_wind(engine, start_date, end_date, name, save_name)

    @staticmethod
    def save_from_wind(engine, start_date, end_date, name, save_name):
        """"
        1.3存储每一个标的
        """
        stock_data = w.wsd(name, "close,open,volume,amt,turn,high,low", start_date, end_date, usedf=True)
        row_stock_set = pd.DataFrame(stock_data[1])
        row_stock_set = row_stock_set.round(3)
        row_stock_set['symbol'] = name
        row_stock_set = row_stock_set.reset_index()
        row_stock_set = row_stock_set.rename(columns={'index': 'time'})
        row_stock_set.to_sql(name=save_name, con=engine, if_exists='append', index=False)
        print(name + " hase been input")


        """
        板块2：model_analysis.py 数据分析模块
        """


    @staticmethod
    def load_data(name, factor,market, start_date, end_date, engine):
        """"
        预备工程1：从数据库获取价格数据
        """
        price = pd.read_sql("SELECT `time`,`%s` FROM %s WHERE symbol = \'%s\' AND `time` > \'%s\' AND `time` < \'%s\';" %(
            factor, market, name, start_date, end_date), engine)
        price = price.rename(columns={factor: name+"_"+factor})
        price = price.dropna()
        price = price.drop_duplicates()
        price['time'] = price['time'].apply(lambda x: datetime.strptime(str(x), '%Y-%m-%d'))
        return price

    @staticmethod
    def feature_engineer(data, delay_time, factor):
        """"
        预备工程2：根据不同的指标特征工程
        """
        data_temporary=data.copy()
        data_temporary.iloc[:, 1] = data_temporary.iloc[:, 1].shift(delay_time) #delay时间
        if factor == "CLOSE":
            data_temporary.iloc[1:, 1] = np.log(data_temporary.iloc[1:, 1] / data_temporary.iloc[:, 1].shift(1))[1:]  # 把Y进行对数收益率
            data_temporary=data_temporary.iloc[1:,:]
            data_temporary=data_temporary.reset_index(drop=True)
        if factor == "VOLUME":
            pass
        return data_temporary

    @staticmethod
    def linear_analysis(analysis_set, X, X_factor, Y, Y_factor, i, delay_time,Y_number):
        """
        1.1:linear_analysis函数线性回归分析函数
        """
        a = analysis_set[X[i] + "_" + X_factor[i]].mean() +analysis_set[X[i] + "_" + X_factor[i]].std() * 4
        b = analysis_set[X[i] + "_" + X_factor[i]].mean() - analysis_set[X[i] + "_" + X_factor[i]].std() * 4
        analysis_set[(analysis_set[X[i] + "_" + X_factor[i]] >= a) | (analysis_set[X[i] + "_" + X_factor[i]] <= b)] = np.nan
        a = analysis_set[Y[Y_number] + "_" + Y_factor[Y_number]].mean() + analysis_set[Y[Y_number] + "_" + Y_factor[Y_number]].std() * 4
        b = analysis_set[Y[Y_number] + "_" + Y_factor[Y_number]].mean() - analysis_set[Y[Y_number] + "_" + Y_factor[Y_number]].std() * 4
        analysis_set[(analysis_set[Y[Y_number] + "_" + Y_factor[Y_number]] >= a) | (analysis_set[Y[Y_number] + "_" + Y_factor[Y_number]] <= b)] = np.nan
        analysis_set=analysis_set.dropna()
        #画图
        g = sns.jointplot(X[i] + "_" + X_factor[i], Y[Y_number] + "_" + Y_factor[Y_number], data=analysis_set,kind='reg')
#        g.annotate(data_analysis.pearson, template='slope: {val:.2f}\np: {p:.3f}')
        plt.xlabel('%s Linear regression with %s days ago %s_%s' %(Y[Y_number],delay_time,X[i],X_factor[i]))
        plt.gca().yaxis.set_major_formatter(FuncFormatter(to_percent))
        plt.ylabel(Y[Y_number])
        plt.show()

    @staticmethod
    def pearson(x, y):
        """
        1.2:linear_analysis 函数线性回归系数
        """
        return stats.pearsonr(x, y)

    @staticmethod
    def simple_testing(analysis_set,Y, X, X_factor, i, delay_time,Y_number):
        """
        2.1:simple_testing 简单的多空回测外部调用函数
        """
        analysis_set_sub = analysis_set.drop(X[len(X) - i - 1] + "_" + X_factor[len(X) - i - 1], axis=1)
        analysis_set_sub["Y_signal"] = (analysis_set_sub.iloc[:, 1] / abs(analysis_set_sub.iloc[:, 1]) + 1) / 2
        # 回测信号处理
        if X_factor[i] == "CLOSE":
            analysis_set_sub["X_signal"] = (analysis_set_sub.iloc[:, 2] / abs(analysis_set_sub.iloc[:, 2]) + 1) / 2
            analysis_set_sub = analysis_set_sub.dropna()
        if X_factor[i] == "VOLUME":
            analysis_set_sub["X_signal"] = ((analysis_set_sub.iloc[:, 2]-analysis_set_sub.iloc[:, 2].shift(1)) / abs(analysis_set_sub.iloc[:, 2]-analysis_set_sub.iloc[:, 2].shift(1))+1)/2
            analysis_set_sub = analysis_set_sub.dropna()
        # 回测
        analysis_set_sub = data_analysis.simple_backtesting(analysis_set_sub)
        # 画图
        analysis_set_sub = analysis_set_sub.set_index('time')
        analysis_set_plt=analysis_set_sub.iloc[:,4:]
        plt.title('%s days ago %s_%s predicted today %s' % (delay_time,X[i], X_factor[i], Y[Y_number]))  # 添加标题
        ax = sns.lineplot(data=analysis_set_plt)
        plt.ylabel('Time')
        plt.ylabel('Cumulative Return')
        plt.legend()
        plt.show()

    @staticmethod
    def simple_backtesting(analysis_set):
        """
        2.2:simple_testing 简单的多空回测计算函数
        """
        analysis_set = analysis_set.replace(np.nan, float(1.0)).reset_index(drop=True)
        analysis_set.loc[:, 'benchmark'] = 1.0
        analysis_set.loc[:, 'same'] = 1.0
        analysis_set.loc[:, 'diff'] = 1.0
        for i in range(len(analysis_set) - 1):
            analysis_set.iloc[i + 1, 5] = analysis_set.iloc[i, 5] * math.exp(analysis_set.iloc[i + 1, 1])
            analysis_set.iloc[i + 1, 6] = analysis_set.iloc[i, 6] * math.exp(
                analysis_set.iloc[i + 1, 1] * analysis_set.iloc[i + 1, 4])
            analysis_set.iloc[i + 1, 7] = analysis_set.iloc[i, 7] * math.exp(
                analysis_set.iloc[i + 1, 1] * abs(analysis_set.iloc[i + 1, 4] - 1))
        return analysis_set

    @staticmethod
    def get_holiday():
        """"
        3.1:calendar_effect 获取春节日历
        """
        # 1 分析标的长假前表现  调用TC这个包，然后去选择日期
        cme_calendar = tc.get_calendar('XSHG')
        first_time = pd.to_datetime("1/1/2010").strftime('%Y-%m-%d %H:%M:%S')
        end_time = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        dateso = pd.DataFrame(cme_calendar.sessions_in_range(first_time, end_time).date)
        # 2 筛选出开盘间隔为7天以上的交易日
        ao = dateso.shift(-1) - dateso
        ao = np.array(ao)
        ao=ao[0:len(ao)-1]
        bo = np.where(ao >= np.timedelta64(7, 'D'))  # 6天长假，只有三个，春节 五一 国庆
        co = dateso.loc[bo[0]]  # 长假收盘前一天
        return co

    @staticmethod
    def calendar_effect(Y_data, co, duration, name):
        """"
        3.2:calendar_effect 春节后表现
        """
        return_ratedf = pd.DataFrame()
        index_price = Y_data.reset_index(drop=True)
        for calendar_time in co.loc[:, 0]:
            calendar_time = datetime.strptime(str(calendar_time), "%Y-%m-%d")
            index = index_price[index_price["time"] == calendar_time].index.to_list()
            try:
                index = index[0]
                return_ratedf[calendar_time] = index_price.iloc[index:index + duration, 1].reset_index(drop=True)
            except:
                pass

        return_ratedf = return_ratedf.iloc[:, [i % 2 == 0 for i in range(len(return_ratedf.columns))]]
        return_ratedf_plt = return_ratedf.copy()
        return_ratedf_plt.loc[0, :] = 1
        for i in range(1, len(return_ratedf_plt)):
            return_ratedf_plt.iloc[i, :] = np.exp(return_ratedf_plt.iloc[i, :]) * return_ratedf_plt.iloc[i - 1, :]

        return_ratedf_plt.plot()
        plt.title('%s after new year' %name)
        plt.gca().yaxis.set_major_formatter(FuncFormatter(to_percent))
        plt.xlabel('Nth day after Chinese New Year')
        plt.ylabel('Daily Performance')
        plt.legend()
        plt.show()

        return_ratedf_plt = return_ratedf.copy()
        for i in range(len(return_ratedf_plt.columns)):
            return_ratedf_plt.rename(columns={return_ratedf_plt.columns[i]: return_ratedf_plt.columns[i].strftime('%Y-%m-%d')},
                                  inplace=True)
        sns.factorplot(data=return_ratedf_plt, kind="box")
        plt.title('Range of changes per event')
        plt.gca().yaxis.set_major_formatter(FuncFormatter(to_percent))
        plt.xlabel('Time of event')
        plt.ylabel('Total Return rate range')
        plt.show()

        sns.factorplot(data=return_ratedf_plt.T, kind="box")
        plt.title('Daily range of variation')
        plt.gca().yaxis.set_major_formatter(FuncFormatter(to_percent))
        plt.xlabel('Nth day after event')
        plt.ylabel('Return Rate at Nth Day')
        plt.show()

    @staticmethod
    def month_vol(Y,Y_data, month,Y_number):
        """
        4.1:month_vol 月振幅统计（基于收盘价）
        """
        Y_data['year'] = Y_data['time'].apply(
            lambda x: str(x).split('-')[0])
        Y_data['month'] = Y_data['time'].apply(
            lambda x: str(x).split('-')[1])
        Y_data['day'] = Y_data['time'].apply(
            lambda x: str(x).split('-')[2])
        month_df = Y_data[Y_data["month"] == month]
        vol_df = pd.DataFrame()
        for year in range(int(Y_data.iloc[0,2]), int(Y_data.iloc[len(Y_data)-1,2])):
            year_df = month_df[month_df["year"] == str(year)]
            vol = (max(year_df.iloc[:,1]) - min(year_df.iloc[:,1])) / min(year_df.iloc[:,1])
            vol_df.loc[year, 'vol'] = vol

        vol_df.plot()
        plt.title('VOL of %s month' % month)
        plt.xlabel('Year')
        plt.ylabel('VOL')
        plt.legend()
        plt.show()

        analysis_frame=pd.DataFrame()
        for year in range(int(month_df.iloc[0,2]),int(month_df.iloc[-1,2])):
            df= pd.DataFrame(month_df[month_df["year"]==str(year)].iloc[:,1])
            df=df.reset_index(drop=True)
            df.rename(columns={df.columns[0]: str(year)}, inplace = True)
            analysis_frame=pd.concat([analysis_frame,df],axis=1)
        analysis_frame_set1=analysis_frame.copy()
        analysis_frame_set1=analysis_frame_set1.dropna()
        analysis_frame_set1=analysis_frame_set1/analysis_frame_set1.iloc[0,:]

        sns.factorplot(data=analysis_frame_set1, kind="box")
        plt.title('Range of changes %s month of %s' %(month,Y[Y_number]))
        plt.xlabel('Time of event')
        plt.ylabel('Cumulative Return rate range')
        plt.show()

        sns.factorplot(data=analysis_frame_set1.T, kind="box")
        plt.title('Cumulative Return of the %s month of %s' %(month,Y[Y_number]))
        plt.xlabel('Nth day after event')
        plt.ylabel('Cumulative Return rate range')
        plt.show()

    @staticmethod
    def weekly_amplitude_analysis(Y,market,Y_number,month,start_date,end_date,engine):
        """
        4.2:month_vol月振幅统计（基于一周内最高最低价）
        """
        price = pd.read_sql("SELECT `time`,`HIGH`,`LOW`,`CLOSE` FROM %s WHERE symbol = \'%s\' AND `time` > \'%s\' AND `time` < \'%s\';" % (
             market[Y_number], Y[Y_number], start_date, end_date), engine)
        price = price.dropna()
        price = price.drop_duplicates()
        price['time'] = price['time'].apply(lambda x: datetime.strptime(str(x), '%Y-%m-%d'))
        price['week'] = price['time'].apply(lambda x: x.isocalendar()[1])

        price['year'] = price['time'].apply(
            lambda x: str(x).split('-')[0])
        price['month'] = price['time'].apply(
            lambda x: str(x).split('-')[1])
        price['day'] = price['time'].apply(
            lambda x: str(x).split('-')[2])
        week_df=pd.DataFrame(columns=price.columns)
        for year in range(int(price.iloc[0,-3]),int(price.iloc[-1,-3])):
            df= pd.DataFrame(price[price["year"]==str(year)])
            df=df.reset_index(drop=True)
            for week_number in df['week'].unique():
                weekly_temporary=pd.DataFrame(df[df["week"]==int(week_number)])
                weekly_temporary.iloc[0,1]=max(weekly_temporary['HIGH'])
                weekly_temporary.iloc[0,2]=min(weekly_temporary['LOW'])
                weekly_temporary.iloc[0,3]=weekly_temporary.iloc[-1,3]
                weekly_temporary=weekly_temporary.iloc[0,:]
                week_df=week_df.append(weekly_temporary)
        week_df['Amplitude']=(week_df['HIGH']-week_df['LOW'])/week_df.loc[:,'CLOSE'].shift(1)
        week_df=week_df.dropna()
        used_df = week_df[week_df["month"] == month]
        used_df=used_df.loc[:,['year','Amplitude']]
        analysis_frame=pd.DataFrame()
        for year in range(int(used_df.iloc[0,0]),int(used_df.iloc[-1,0])):
            df= pd.DataFrame(used_df[used_df["year"]==str(year)].iloc[:,1])
            df=df.reset_index(drop=True)
            df.rename(columns={df.columns[0]: str(year)}, inplace = True)
            analysis_frame=pd.concat([analysis_frame,df],axis=1)

        analysis_frame=analysis_frame.iloc[2:,].dropna() #两会后
        analysis_frame = analysis_frame.reset_index(drop=True)
        analysis_frame.index=analysis_frame.index+1
        sns.factorplot(data=analysis_frame, kind="box")
        plt.title('Amplitude of %s month of %s (weekly) after Two meetings' %(month,Y[Y_number]))
        plt.gca().yaxis.set_major_formatter(FuncFormatter(to_percent))
        plt.xlabel('Time of after Two meetings')
        plt.ylabel('Cumulative Amplitude change range')
        plt.show()

        sns.factorplot(data=analysis_frame.T, kind="box")
        plt.title('Cumulative Return of the %s month of %s  (weekly) after Two meetings' %(month,Y[Y_number]))
        plt.gca().yaxis.set_major_formatter(FuncFormatter(to_percent))
        plt.xlabel('Nth week in %s month after Two meetings' %month)
        plt.ylabel('Amplitude change range')
        plt.show()

    @staticmethod
    def Amplitude_analysis(Y,market,Y_number,month,start_date,end_date,engine):
        """
        4.3:month_vol 月振幅统计（基于一日内最高最低价）
        """
        price = pd.read_sql("SELECT `time`,`HIGH`,`LOW`,`CLOSE` FROM %s WHERE symbol = \'%s\' AND `time` > \'%s\' AND `time` < \'%s\';" % (
             market[Y_number], Y[Y_number], start_date, end_date), engine)
        price = price.dropna()
        price = price.drop_duplicates()
        price['time'] = price['time'].apply(lambda x: datetime.strptime(str(x), '%Y-%m-%d'))
        price['Amplitude']=(price['HIGH']-price['LOW'])/price.loc[:,'CLOSE'].shift(1)
        price=price.dropna()
        Y_data=price.loc[:,['time','Amplitude']]

        Y_data['year'] = Y_data['time'].apply(
            lambda x: str(x).split('-')[0])
        Y_data['month'] = Y_data['time'].apply(
            lambda x: str(x).split('-')[1])
        Y_data['day'] = Y_data['time'].apply(
            lambda x: str(x).split('-')[2])
        month_df = Y_data[Y_data["month"] == month]

        analysis_frame=pd.DataFrame()
        for year in range(int(month_df.iloc[0,2]),int(month_df.iloc[-1,2])):
            df= pd.DataFrame(month_df[month_df["year"]==str(year)].iloc[:,1])
            df=df.reset_index(drop=True)
            df.rename(columns={df.columns[0]: str(year)}, inplace = True)
            analysis_frame=pd.concat([analysis_frame,df],axis=1)

        analysis_frame=analysis_frame.iloc[10:,].dropna() #两会后
        analysis_frame = analysis_frame.reset_index(drop=True)
        analysis_frame.index=analysis_frame.index+1
        sns.factorplot(data=analysis_frame, kind="box")
        plt.title('Amplitude of %s month of %s (daily) after Two meetings' %(month,Y[Y_number]))
        plt.gca().yaxis.set_major_formatter(FuncFormatter(to_percent))
        plt.xlabel('Time of after Two meetings')
        plt.ylabel('Cumulative Amplitude change range')
        plt.show()

        sns.factorplot(data=analysis_frame.T, kind="box")
        plt.title('Cumulative Return of the %s month of %s (daily) after Two meetings' %(month,Y[Y_number]))
        plt.gca().yaxis.set_major_formatter(FuncFormatter(to_percent))
        plt.xlabel('Nth day in %s month after Two meetings' %month)
        plt.ylabel('Amplitude change range')
        plt.show()


    @staticmethod
    def multi_backtesting(X_1_raw_data, X_2_raw_data,direction,Y,Y_data_used,days,duration,Y_number):
        """
        5.1:multi_backtesting 多场景回测
        """
    #----------场景回测------------
        #------数据处理-------
        X_1_raw_data['signal_X1']=direction*(X_1_raw_data.iloc[:,1]- X_1_raw_data.iloc[:,1].shift(1)[1:]) /abs((X_1_raw_data.iloc[:,1]- X_1_raw_data.iloc[:,1].shift(1)[1:]))  #处理成涨跌信号
        X_2_raw_data['signal_X2']=direction*(X_2_raw_data.iloc[:,1]- X_2_raw_data.iloc[:,1].shift(1)[1:]) /abs((X_2_raw_data.iloc[:,1]- X_2_raw_data.iloc[:,1].shift(1)[1:]))  #处理成涨跌信号
        X_1_raw_data=X_1_raw_data.dropna().reset_index(drop=True)
        X_2_raw_data=X_2_raw_data.dropna().reset_index(drop=True)
        index_pool_raw=pd.merge(X_1_raw_data,X_2_raw_data,on='time',how='inner')

        index_pool=pd.merge(index_pool_raw,Y_data_used,on='time',how='left')
        index_pool=index_pool.dropna().reset_index(drop=True)   #这个是用于之后分析的index pool
        # #-------判断是否连续涨跌N天-----
        i = days
        index_pool_plt=pd.DataFrame()

        while i+duration<len(index_pool):
            #---------判断部分---------
            if index_pool.loc[i-days:i-1,'signal_X1'].sum()==float(days) and index_pool.loc[i-days:i-1,'signal_X2'].sum()==float(days) :
                index_star=index_pool[index_pool.time==index_pool.loc[i,'time']].index.to_list()
                index_star=index_star[0]
                index_end=index_star+duration
                calendar_time = index_pool.loc[index_star,'time']
                index_pool_plt[calendar_time]=index_pool.iloc[index_star:index_end, -1].reset_index(drop=True)
                i+=duration
            else:
                i+=1

        for i in range(len(index_pool_plt.columns)):
            index_pool_plt.rename(columns={index_pool_plt.columns[i]:index_pool_plt.columns[i].strftime('%Y-%m-%d')}, inplace=True)

        sns.factorplot(data=index_pool_plt, kind="box")
        plt.title('Range of changes per event for %s' %Y[Y_number])
        plt.gca().yaxis.set_major_formatter(FuncFormatter(to_percent))
        plt.xlabel('Time of event')
        plt.ylabel('Return rate range')
        plt.show()

        sns.factorplot(data=index_pool_plt.T, kind="box")
        plt.title('Daily range of variation for %s' %Y[Y_number])
        plt.gca().yaxis.set_major_formatter(FuncFormatter(to_percent))
        plt.xlabel('Nth day after event')
        plt.ylabel('return rate range')
        plt.show()
