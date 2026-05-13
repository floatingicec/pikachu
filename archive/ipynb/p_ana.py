import pandas as pd
from datetime import datetime
import os
from sqlalchemy import create_engine, VARCHAR, TIMESTAMP
import pandas as pd
import warnings
warnings.filterwarnings('ignore')
import pandas as pd
import numpy as np
import math
from p_load import c_data_prep
from p_plot import c_data_plot
import matplotlib.pyplot as plt
import seaborn as sns
sns.set()

np.set_printoptions(threshold=np.inf)




class c_data_analysis:

    def __init__(self):
        """
        中层板块1：model_analysis.py 数据分析模块
        """

    @staticmethod
    def historical(analysis_set, event_list, duration, Y, Y_number):
        """
        模块1的子模块1：通过将已有的event_list导入，从而抓取导入list中的时间点后duration长度的收益率表现
        """
        analysis_set_sub = analysis_set.loc[:, ['datetime', Y["name"][Y_number]+"_"+Y["factor"][Y_number]+"_"+Y["index"][0]]]  #获取需要的Y变量部分
        show_df = pd.DataFrame()

        if len(event_list) == 0:  #如果event_list为空则返回，历史没有这一场景
            print("(warning): There is no this situation in the history")
        else:
            for event_date in event_list.iloc[:, 0]: #pd.to_datetime(event_list, format='%Y-%m-%d'):
                try:
                    index = analysis_set_sub[analysis_set_sub['datetime'] >= event_date].index.values[0]  #循环list中的每一个时间点，然后将该时间点最近的一个时间点的index取出
                except:
                    print(f"(prompt): There is no {event_date} in {Y['name'][Y_number]}")
                    continue
                df = analysis_set_sub.iloc[index+duration[0]:index+duration[1], :]  #有了该index，我们便可取出index到index+duration个时间点的表现
                df.columns = ['datetime', event_date]  #每一次事件的发生我都给其一个单独的列并命名此事发生的第一天
                df = df.iloc[:, -1] #丢弃time这一列，我们并不需要他
                try:
                    df.index = range(duration[0],duration[1])
                except:
                    print(f"(warning): The duration couldn't plt in {event_date} for {Y['name'][Y_number]}")
                    continue
                show_df = pd.concat([show_df, df], axis=1)  #将每一次发生的列都concat到一起
            show_df = show_df.dropna()
            win_rate = show_df.cumprod().iloc[-1, :][show_df.cumprod().iloc[-1, :] >= 1].count()/show_df.shape[1]
            if Y["plt_style"][Y_number] == "Cumulative return":
                show_df = show_df.cumprod()  #累乘事件后每一天的收益率
            show_df.columns = map(lambda s: s.strftime('%Y-%m-%d'), show_df.columns)  #一句话解决循环问题
            show_df = show_df.sort_index()  #对index重新排序 方便使用
            return show_df, win_rate

    @staticmethod
    def linear_analysis(analysis_set, X, X_number, Y, Y_number):
        """
        模块2的子模块1: linear_analysis函数线性回归分析函数
        """
        analysis_set=c_data_prep.dropstd(analysis_set, 4) #去除std 4以外的样本
        #画图
        c_data_plot.joinplt(analysis_set, X, X_number,Y, Y_number)

    @staticmethod
    def lead_lag(analysis_set, X, X_number, Y, Y_number):
        """
        模块2的子模块2：lead_lag分析
        """
        #选取需要分析的列
        analysis_set_sub = analysis_set.loc[:,['datetime', Y["name"][Y_number]+"_"+Y["factor"][Y_number]+"_"+Y["index"][0], X["name"][X_number]+"_"+X["factor"][X_number]+"_"+X["index"][0]]]  #选取需要的列
        #根据列的特征进行处理，将其转为信号
        for i in range(1, 5): #分析delay 1到5期的数据
            analysis_set_sub["delay_%s" %i] = analysis_set.loc[:, X["name"][X_number]+"_"+X["factor"][X_number]+"_"+X["index"][0]].shift(i)  #shift代表将时间delay
        analysis_set_sub = analysis_set_sub.dropna().reset_index(drop=True)
        c_data_plot.pairplot(analysis_set_sub)

    @staticmethod
    def simple_testing(analysis_set, X, X_number, Y, Y_number):
        """
        模块2的子模块3:simple_testing 简单的多空回测外部调用函数
        """
        #选取需要分析的列
        analysis_set_sub = analysis_set.loc[:,['datetime', Y["name"][Y_number]+"_"+Y["factor"][Y_number]+"_"+Y["index"][0], X["name"][X_number]+"_"+X["factor"][X_number]+"_"+X["index"][0]]]
        #根据列的特征进行处理，将其转为信号
        analysis_set_sub["X_signal"] = c_data_prep.to_signal(analysis_set.loc[:,X["name"][X_number]+"_"+X["factor"][X_number]+"_"+X["index"][0]])
        # 回测
        analysis_set_sub = analysis_set_sub.dropna().reset_index(drop=True)
        analysis_set_sub.loc[:, ['benchmark', 'same', 'diff']] = 1.0  #基准，同向，反向
        for i in range(len(analysis_set_sub) - 1):  #计算不同情况的净值曲线
            analysis_set_sub.loc[i + 1, 'benchmark'] = analysis_set_sub.loc[i, 'benchmark'] * math.exp(analysis_set_sub.iloc[i + 1, 1])
            analysis_set_sub.loc[i + 1, 'same'] = analysis_set_sub.loc[i, 'same'] * math.exp(
                analysis_set_sub.iloc[i + 1, 1] * analysis_set_sub.iloc[i + 1, 3])
            analysis_set_sub.loc[i + 1, 'diff'] = analysis_set_sub.loc[i, 'diff'] * math.exp(
                analysis_set_sub.iloc[i + 1, 1] * analysis_set_sub.iloc[i + 1, 3] * (-1))
        # 绘图
        analysis_set_sub = analysis_set_sub.set_index('datetime')
        analysis_set_plt = analysis_set_sub.iloc[:, 3:]  #能用于绘图的部分列
        plt.title('%s days ago %s_%s predicted today %s' % (X['delay_time'][X_number], X['name'][X_number], X['factor'][X_number], Y['name'][Y_number]))  # 添加标题
        c_data_plot.lineplt(analysis_set_plt)



    @staticmethod
    def signal_direction(analysis_set, X, X_number, Y, Y_number):
        """
        模块1的子模块1：获取对应事件的list
        """
        analysis_set_sub = analysis_set.loc[:, ['datetime', Y["name"][Y_number]+"_"+Y["factor"][Y_number]+"_"+Y["index"][0], X["name"][X_number]+"_"+X["factor"][X_number]+"_"+X["index"][0]]]  #筛选出对应的X标的与Y标的的部分作为分析df
        analysis_set_sub['signal'] = 0.0  #signal意味着这一天是否满足条件
        analysis_set_sub.iloc[:, 1:] = analysis_set_sub.iloc[:, 1:].pct_change().fillna(0)
        event_list = pd.DataFrame()  #事件时间集
        i = 0
        number = 0
        while number <= len(analysis_set_sub)-len(X["direction"][X_number]):#对index循环
            temporary_list = analysis_set_sub.loc[number:number+len(X["direction"][X_number])-1, X["name"][X_number]+"_"+X["factor"][X_number]+"_"+X["index"][0]]  #这一天起的后N天，N取决于我们要求的连涨或者连跌或者先涨后跌的时间长度
            temporary_list_vol = pd.Series(map(abs, temporary_list))-pd.Series(map(abs, X["direction"][X_number]))  #判断是否涨超或者跌超我们所要求的范围，比如5%
            temporary_list_direction = temporary_list*X["direction"][X_number]  #判断是否同一个方向，当日增长和我们的涨跌条件是否是一个方向的
            if min(temporary_list_vol) > 0 and min(temporary_list_direction) > 0:  #如果幅度大于我们条件中的绝对值的同时涨跌放向与我们的绝对值相同，则这一天入选我们的的时间list
                event_list.loc[i, 'datetime'] = analysis_set_sub.loc[number+len(X["direction"][X_number])-1, 'datetime']  #将该日append到我们的df中
                i += 1
                number += 3 #如果是需要的时间就往前移动3天 继续观察,否则容易连续发生
            else:
                number += 1

        return event_list


    @staticmethod
    def his_plt(analysis_set, event_list, title, X, X_number, Y, Y_number, duration):
        """
        将df根据信号signal进行筛选并且绘制
        """
        if len(event_list) == 0:
            print(f"(warning): The conditions you set are too harsh, and there is no corresponding scene in history for {X['name'][X_number]}")
            return None, None
        else:
            analysis_set = c_data_analysis.feature_eng(analysis_set, X, Y, Y_number)   #根据数据类型处理股票
            show_df, win_rate = c_data_analysis.historical(analysis_set, event_list, duration, Y,
                                                           Y_number)  # 将该日期导入到该函数便可以获得该日期后self.duration天的表现收益率
            c_data_plot.multi_lineplt(show_df, title, duration)  # 将该绘图结果可视化，此为多线段图
            return show_df, win_rate

    @staticmethod
    def feature_eng(analysis_set, X, Y, Y_number):
        if Y["factor"][Y_number] == "close_price" or "high_price" or "low_price" or "open_price":
            analysis_set.loc[:, Y["name"][Y_number]+"_"+ Y["factor"][Y_number] +"_"+Y["index"][0]] = analysis_set.loc[:, Y["name"][Y_number]+"_"+ Y["factor"][Y_number] +"_"+Y["index"][0]].pct_change() + 1
        elif Y["factor"][Y_number] == "volume":
            analysis_set.loc[:, Y["name"][Y_number]+"_"+ Y["factor"][Y_number] +"_"+Y["index"][0]] = (analysis_set.loc[:, Y["name"][Y_number]+"_"+ Y["factor"][Y_number] +"_"+Y["index"][0]] / analysis_set.loc[:, Y["name"][Y_number]+"_"+ Y["factor"][Y_number] +"_"+Y["index"][0]].rolling(5).mean())
        for i in range(len(X['name'])):
            if X["factor"][i] == "close_price" or "high_price" or "low_price" or "open_price":
                analysis_set.loc[:, X["name"][i]+"_"+ X["factor"][i] +"_"+X["index"][0]] = analysis_set.loc[:, X["name"][i]+"_"+ X["factor"][i] +"_"+X["index"][0]].pct_change() + 1
            elif X["factor"][i] == "volume":
                analysis_set.loc[:, X["name"][i]+"_"+ X["factor"][i] +"_"+X["index"][0]] = (analysis_set.loc[:, X["name"][i]+"_"+ X["factor"][i] +"_"+X["index"][0]] / analysis_set.loc[:, X["name"][i]+"_"+ X["factor"][i] +"_"+X["index"][0]].rolling(5).mean())
        return analysis_set
