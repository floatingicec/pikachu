from datetime import datetime, timedelta
import pandas as pd
pd.set_option('display.max_rows', None)
import numpy as np
import warnings
warnings.filterwarnings('ignore')
import seaborn as sns
sns.set()
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter
import time as tm
import math
from scipy.stats import f_oneway
from p_load import c_data_prep
from matplotlib.pyplot import MultipleLocator
from c_vari import c_vari
pd.set_option('display.max_rows', None)
pd.set_option('display.max_columns', None)
"导出到excel+leg"

def to_percent(temp, position):
    return '%0.01f'%(100*temp) + '%'

class c_time_slic:
    def __init__(self):
        """
        参数初始化，请将该脚本有可能改动的参数，全部放在该初始化列表里，以方便修改
        """
        #—————需要修改的参数——————
        #CSV的名称与其他信息
        self.CSV_time_period = [["09:15:00", "12:00:00"], ["13:00:00", "16:00:00"], ["17:00:00", "03:00:00"]]  #切分的时间段
        self.Y = []
        self.Y = {"index": ["Y"], #从数据库中获取
                  "name": ["HSIF_bdbar"],
                  "factor": ["close_price"], #可根据CSV中的数据表格进行选择输入, "high_price"、"low_price"、"open_price"、"close_price"
                  "market": ["CSV"],
                  "plt_style": ["Cumulative return"]
                  }
        self.start_date = datetime(2010, 1, 1) #起始时间设置
        self.end_date = datetime.today() #终止时间设置，默认为最新日期

    def data_collect(self):
        """
        模块0: 数据读取与处理
        输入：下载数据的信息
        输出：根据信息输出对应标的+对应时间格式的数据
        """
        source = dict()
        #输入：XXXXX
        Y_raw_data = c_data_prep.load_csv(self, 0, "Y")
        source["Y"] = "Bloomberg"
        analysis_raw_set = Y_raw_data.set_index('datetime')
        #绘制Y标的的走势
        analysis_raw_set['close_price'].plot()
        plt.show()
        data_set = Y_raw_data  #消除na
        return data_set, source

    def c_time_slic(self, csv_data_set):
        #生成每日return
        csv_data_set["date"] = csv_data_set["datetime"].apply(lambda x: str(x).split(" ")[0])
        result_df = pd.DataFrame()
        for i in range(len(self.CSV_time_period)):
            #筛选对应时间段
            csv_data_set["begin"] = csv_data_set["datetime"].apply(lambda x: datetime.strptime(str(x).split(" ")[0]+" "+self.CSV_time_period[i][0], '%Y-%m-%d %H:%M:%S'))
            csv_data_set["end"] = csv_data_set["datetime"].apply(lambda x: datetime.strptime(str(x).split(" ")[0]+" "+self.CSV_time_period[i][1], '%Y-%m-%d %H:%M:%S'))
            csv_data_set_sub = csv_data_set[(csv_data_set["datetime"]>csv_data_set["begin"])&(
                csv_data_set["datetime"]<=csv_data_set["end"])]
            result_df_sub = pd.DataFrame()
            result_df_sub["T%s_return" %str(i+1)] = csv_data_set_sub.groupby('date')['close_price'].last()/csv_data_set_sub.groupby('date')['open_price'].first()-1
            result_df = pd.concat([result_df, result_df_sub], axis=1, join='outer')
        result_df["total"] = result_df.sum(axis=1) #疑问：累加还是累乘
        for i in range(len(self.CSV_time_period)):
            result_df["cumT%s_total" %str(i+1)] = result_df["T%s_return" %str(i+1)]/abs(result_df.iloc[:, 0:len(self.CSV_time_period)]).sum(axis=1)
        result_df = result_df.sort_index()
        result_df = result_df.fillna(0)  #这个时间段如果没有 则默认涨跌幅为1

        return result_df

    def c_slic_ana(self, result_df):
        #生成每日 summary 报告
        report_df = result_df.iloc[:, 0:len(self.CSV_time_period)].describe().T
        try:
            report_df["std"] = report_df['std']*math.sqrt(len(result_df))
            report_df['cum_return'] = (result_df+1).cumprod().iloc[-1, 0:len(self.CSV_time_period)]
            report_df['sharp_ratio'] = (report_df['cum_return']-1)/report_df['std']
            report_df['of_total_return'] = (report_df['cum_return']-1)/(abs(report_df['cum_return']-1).sum())
            report_df = report_df.T
        except:
            print("we need minute data, rather than daily data, so the code break and return None")
            return None
        #生成每日 up 分析
        up_df = result_df.iloc[:, :-4][result_df.iloc[:, :-4]>0].describe().fillna(0)
        up_df.loc['std', :] = up_df.loc['std', :]*math.sqrt(len(result_df))
        up_df.loc['rate', :] = up_df.loc['count', :]/len(result_df.index)
        up_df = up_df.loc[['mean', 'std', 'rate'], :]
        #生成每日 down 分析
        down_df = result_df.iloc[:, :-4][result_df.iloc[:, :-4]<0].describe().fillna(0)  #0的一般是NA没有记录的，所以并没有=0的情况
        down_df.loc['std', :] = down_df.loc['std', :]*math.sqrt(len(result_df))
        down_df.loc['rate', :] = down_df.loc['count', :]/len(result_df.index)
        down_df = down_df.loc[['mean', 'std', 'rate'], :]

        #画图
        #return的折线图
        result_df.iloc[:, 0:len(self.CSV_time_period)].plot()
        plt.title('cum_return for different time periods')
        plt.gca().yaxis.set_major_formatter(FuncFormatter(to_percent))
        plt.show()

        #各个时段对应的收益率占比图
        [plt.bar(result_df.index, height=result_df.iloc[:, -time_number], label=result_df.columns[-time_number]) for time_number in range(len(self.CSV_time_period), 0, -1)]
        plt.title('Daily income source analysis')
        x_major_locator = MultipleLocator(len(report_df/5))
        plt.gca().xaxis.set_major_locator(x_major_locator)
        plt.gca().yaxis.set_major_formatter(FuncFormatter(to_percent))
        plt.legend()
        plt.show()

        #每个时间段收益的分位数
        [plt.bar(report_df.columns, height=report_df.iloc[i, :], label=report_df.index[i]) for i in range(3, 8)]
        plt.title('Percentiles of different periods of daily return')
        plt.gca().yaxis.set_major_formatter(FuncFormatter(to_percent))
        plt.legend()
        plt.show()

        #每个时间段的累计收益+std
        [plt.bar(report_df.columns[i], report_df.iloc[8, i]-1)  for i in range(report_df.shape[1])]
        plt.plot(report_df.columns, report_df.iloc[2, :], "r", marker='*', ms=10, label="std")
        plt.legend()
        plt.gca().yaxis.set_major_formatter(FuncFormatter(to_percent))
        plt.title('cum_return and std of different time period')
        plt.show()

        #每个时间段的夏普比例
        [plt.bar(report_df.columns[i], height=report_df.iloc[9, i])  for i in range(report_df.shape[1])]
        plt.title('sharp of different time period')
        plt.show()

        #输赢时候的期望与波动率
        vio_plt = pd.DataFrame(result_df.iloc[:, :len(self.CSV_time_period)].stack())
        vio_plt.columns=["value"]
        vio_plt['win_or_lose'] = 0
        vio_plt.win_or_lose[vio_plt.value >= 0] = "win"
        vio_plt.win_or_lose[vio_plt.value < 0] = "lose"
        vio_plt = vio_plt.reset_index()
        sns.catplot(x="level_1", y="value", hue="win_or_lose", kind="violin", split=True, data=vio_plt)
        plt.gca().yaxis.set_major_formatter(FuncFormatter(to_percent))
        plt.title('Expectations and volatility when winning or losing')
        plt.show()

        #输赢比率
        [plt.bar(up_df.columns[i], up_df.iloc[2, i]) for i in range(up_df.shape[1])]
        plt.gca().yaxis.set_major_formatter(FuncFormatter(to_percent))
        plt.title('win rate')
        plt.show()

        #最后的报告产生
        final_report = report_df.iloc[-3:, :]
        up_df.index = ["mean_of_up", "std_of_up", "win_rate"]
        down_df.index = ["mean_of_down", "std_of_down", "lose_rate"]
        final_report = final_report.append(up_df)
        final_report = final_report.append(down_df)

        #值得关注的点的报告
        signal_set = list(final_report.T[(final_report.T['win_rate'] > 0.5) &(final_report.T['sharp_ratio'] > 1)].index)
        if len(signal_set) == 0:
            print("(conclusiong): there is no strong signal")
        else:
            print(signal_set)
            print("(conclusiong): have strong win rate and sharpe ratio")

        for singal_name in final_report.columns:
            for i in range(3-1):
                stat, p = f_oneway(result_df.iloc[:, 1], result_df.drop([singal_name], axis=1).iloc[:, i])
                if p > 0.05:
                    print("(conclusiong): %s is no Significantly different from %s, therefore, this time period may not be significant" %(singal_name, result_df.drop([singal_name], axis=1).columns[i]))
                    break
                else:
                    pass
        return round(result_df, 4), round(report_df, 4), round(up_df, 4), round(down_df, 4), round(final_report, 4)

if __name__ == "__main__":
    core = c_time_slic()  # 实例化该类  Update_method="Incremental_Updates"
    ###-------模块1：时区划分-----
    tic = tm.time()
    data_set, source = core.data_collect() #True 是运行该功能 False 是不运行
    result_df = core.c_time_slic(data_set)   #True 是运行该功能 False 是不运行
    result_df, report_df, up_df, down_df, final_report = core.c_slic_ana(result_df)   #True 是运行该功能 False 是不运行
    toc = tm.time()
    print ('time used(multi analysis):  '+str(toc-tic))
    print("core class - end")