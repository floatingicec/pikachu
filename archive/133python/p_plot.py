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
import pandas as pd
from datetime import datetime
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
import matplotlib.pyplot as plt
import scipy.stats as sci
import seaborn as sns
sns.set()
from scipy import stats
import matplotlib.dates as mdate
from matplotlib.ticker import FuncFormatter
from cfg_base import global_index
np.set_printoptions(threshold=np.inf)

def to_percent(temp, position):
  return '%1.0f'%(100*temp) + '%'  #设定绘制格式

def to_int(temp, position):
  return '%1d'%(temp)   #设定绘制格式

def pearson(x, y):
    """
    1.2:linear_analysis 函数线性回归系数
    """
    return stats.pearsonr(x, y)

class c_data_plot:

    def __init__(self):
        """
        中层板块3：绘图板块
        """
    @staticmethod
    def multi_lineplt(show_df, title, duration):
        """
        多线段图
        """
        if show_df is None:
            pass
        else:
            show_df = show_df -1
            sns.boxplot(data=show_df.T) #绘图函数  x='index', y='Cumulative Return',
            plt.title(title[0])
            plt.xlabel(title[1])  #X轴坐标
            plt.ylabel(title[2])  #Y轴坐标
            plt.gca().xaxis.set_major_formatter(FuncFormatter(to_int))  #将X轴变为整数形式
            plt.gca().yaxis.set_major_formatter(FuncFormatter(to_percent))  #将X轴变为整数形式
            plt.show()

    @staticmethod
    def joinplt(analysis_set, X, X_number, Y, Y_number):
        """
        线性回归图
        """
        g = sns.jointplot(X["name"][X_number] + "_" + X["factor"][X_number]+"_"+X["index"][0], Y["name"][Y_number] + "_" + Y["factor"][Y_number]+"_"+Y["index"][0], data=analysis_set, kind='reg')
        g.annotate(pearson, template='slope: {val:.2f}\np: {p:.3f}')
        plt.xlabel('%s Linear regression with %s days ago %s_%s' % (Y["name"][Y_number], X["delay_time"][X_number], X["name"][X_number], X["factor"][X_number]))
        if Y["factor"][Y_number] == "factor":
            plt.gca().yaxis.set_major_formatter(FuncFormatter(to_percent))
        if X["factor"][X_number] == "factor":
            plt.gca().xaxis.set_major_formatter(FuncFormatter(to_percent))
        plt.ylabel(Y["name"][Y_number] + "_" + Y["factor"][Y_number])
        plt.show()


    @staticmethod
    def pairplot(analysis_set_sub):
        """
        lead_lag分析图
        """
        analysis_set_plt = analysis_set_sub.set_index('time')
        # plt.title('lead_lag_analysis_%s_delay_%s' % (Y["name"][Y_number], X["name"][X_number]))  #绘图标题
        ax = sns.pairplot(data=analysis_set_plt, kind="reg")
        plt.show()

    @staticmethod
    def lineplt(analysis_set_plt):
        """
        多线段图
        """
        ax = sns.lineplot(data=analysis_set_plt)
        plt.xlabel('Time')
        plt.ylabel('Cumulative Return')
        plt.legend()
        plt.show()
