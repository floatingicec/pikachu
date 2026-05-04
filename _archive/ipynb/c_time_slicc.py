
import pandas as pd
pd.set_option('display.max_rows', None)
import numpy as np
import seaborn as sns
from datetime import datetime, timedelta
import time as tm

sns.set()
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter
import math
from scipy.stats import f_oneway
from p_load import c_data_prep
from matplotlib.pyplot import MultipleLocator
from c_vari import c_vari
pd.set_option('display.max_rows', None)
pd.set_option('display.max_columns', None)

def to_percent(temp, position):
    return '%0.01f'%(100*temp) + '%'

class c_time_slic:
    def __init__(self):
        """
        参数初始化，请将该脚本有可能改动的参数，全部放在该初始化列表里，以方便修改
        """
        #—————需要修改的参数——————
        #CSV的名称与其他信息
        #self.period = [["09:15:00", "12:00:00"],["13:00:00", "16:30:00"],["17:15:00", "03:00:00"]]  #切分的时间段
        self.period = [["07:00:00", "12:00:00"],["12:00:00", "16:00:00"],["16:00:00", "04:00:00"]]  #切分的时间段
        self.Y_code = ["NTN+1M Curncy"]
        self.Y = []
        self.start_date = datetime(2010, 1, 1) #起始时间设置
        self.end_date = datetime.today() #终止时间设置，默认为最新日期

    def data_collect(self):
        """
        模块0: 数据读取与处理
        输入：下载数据的信息
        输出：根据信息输出对应标的+对应时间格式的数据
        """
        c = c_vari()
        c.period="m"
        self.Y.append(c.load(self.Y_code[0]))
        #输入：XXXXX
        return 

    def c_time_slic(self, df_input,mode="P"):
        #生成每日return
        #mode p = period return , R for range, R% is range scaled by prev close
        
        df = df_input.tz_localize(None).reset_index()
        df['datetime']= pd.to_datetime(df['datetime'])
        df["date"] = df["datetime"].apply(lambda x: str(x).split(" ")[0])
        #df["date"] = df["datetime"].dt.strftime("%Y-%m-%d")
        l_date = list(df['date'].unique())
        
        result_df = pd.DataFrame()
        for i in range(len(self.period)):
            #筛选对应时间段
            cur_p0 = self.period[i][0]
            cur_p1 = self.period[i][1]
            cur_p0t = datetime.strptime(cur_p0,"%H:%M:%S").time()
            cur_p1t = datetime.strptime(cur_p1,"%H:%M:%S").time()
            
            df["begin"] = df["datetime"].apply(lambda x: datetime.strptime(str(x).split(" ")[0]+" "+cur_p0, '%Y-%m-%d %H:%M:%S'))
            df["begin"] = pd.to_datetime(df['begin'])
            if (cur_p1t> cur_p0t):
                df["end"] = df["datetime"].apply(lambda x: datetime.strptime(str(x).split(" ")[0]+" "+cur_p1, '%Y-%m-%d %H:%M:%S'))
            else:
                lld = len(l_date)
                df['index'] = df['date'].apply(lambda x : l_date.index(x))
                df["end"] = df['index'].apply(lambda x: datetime.strptime((l_date[x+1] if x<lld-1 else l_date[x]) +" "+ (cur_p1 if x<lld-1 else "23:59:59"), '%Y-%m-%d %H:%M:%S'))
            df["end"] = pd.to_datetime(df['end'])
      
            df_sub = df[(df["datetime"]>=df["begin"])&(df["datetime"]<=df["end"])]
            #logic on bin
            result_df_sub = pd.DataFrame()
            if mode=="P":
                result_df_sub["T%s_return" %str(i+1)] = round(df_sub.groupby('date')['close_price'].last()/df_sub.groupby('date')['open_price'].first()-1,4)
            elif mode == "R":
                result_df_sub["T%s_return" %str(i+1)] = round(df_sub.groupby('date')['high_price'].max()-df_sub.groupby('date')['low_price'].min(),4)
            elif mode == "R%":
                result_df_sub["T%s_return" %str(i+1)] = round((df_sub.groupby('date')['high_price'].max()-df_sub.groupby('date')['low_price'].min())/df_sub.groupby('date')['close_price'].last(),4)
            result_df = pd.concat([result_df, result_df_sub], axis=1, join='outer')
        result_df["total"] = result_df.sum(axis=1) #疑问：累加还是累乘
        result_df = result_df.sort_index()
        for i in range(len(self.period)):
            result_df["cumT%s" %str(i+1)] = round(result_df["T%s_return" %str(i+1)].cumsum(),4)
        result_df["cum_total"] = result_df["total"].cumsum(axis=0)
        for i in range(len(self.period)):
            #result_df["cumT%s_total" %str(i+1)] = round(result_df["T%s_return" %str(i+1)]/abs(result_df.iloc[:, 0:len(self.period)]).sum(axis=1),4)
            result_df["cumT%s_total" %str(i+1)] = round(result_df["cumT%s" %str(i+1)]/result_df["cum_total"],4)
        
        #result_df = result_df.fillna(0)  #这个时间段如果没有 则默认涨跌幅为1

        return result_df

    def c_slic_ana(self, result_df):
        #生成每日 summary 报告
        report_df = result_df.iloc[:, 0:len(self.period)].describe().T
        try:
            report_df["std"] = report_df['std']*math.sqrt(len(result_df))
            report_df['cum_return'] = (result_df+1).cumprod().iloc[-1, 0:len(self.period)]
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
        result_df.iloc[:, 0:len(self.period)].plot()
        plt.title('cum_return for different time periods')
        plt.gca().yaxis.set_major_formatter(FuncFormatter(to_percent))
        plt.show()

        #各个时段对应的收益率占比图
        [plt.bar(result_df.index, height=result_df.iloc[:, -time_number], label=result_df.columns[-time_number]) for time_number in range(len(self.period), 0, -1)]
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
        vio_plt = pd.DataFrame(result_df.iloc[:, :len(self.period)].stack())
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
            print("(conclusion): no strong signal")
        else:
            print(signal_set)
            print("(conclusion): strong win rate and sharpe ratio")

        for signal_name in final_report.columns:
            for i in range(3-1):
                stat, p = f_oneway(result_df.iloc[:, 1], result_df.drop([signal_name], axis=1).iloc[:, i])
                if p > 0.05:
                    print("(conclusion): %s is no Significantly different from %s, therefore, this time period may not be significant" %(signal_name, result_df.drop([signal_name], axis=1).columns[i]))
                    break
                else:
                    pass
        return round(result_df, 4), round(report_df, 4), round(up_df, 4), round(down_df, 4), round(final_report, 4)

if __name__ == "__main__":
    s = c_time_slic()  # 实例化该类  Update_method="Incremental_Updates"
    ###-------模块1：时区划分-----
    tic = tm.time()
    s.data_collect() #True 是运行该功能 False 是不运行
    result_df = s.c_time_slic(s.Y[0].df_raw)   #True 是运行该功能 False 是不运行
    result_df, report_df, up_df, down_df, final_report = s.c_slic_ana(result_df)   #True 是运行该功能 False 是不运行
    toc = tm.time()
    print ('time used(slice analysis):  '+str(round((toc-tic),2))+'s')
    print("slice class - end")