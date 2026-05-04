
import warnings
warnings.filterwarnings('ignore')
import pandas as pd
import numpy as np
import time
from sqlalchemy import create_engine, VARCHAR, TIMESTAMP
from datetime import datetime, timedelta
np.set_printoptions(threshold=np.inf)


class c_data_prep:

    def __init__(self):
        """
        中层板块2：c_data_prep.py 数据加载与处理模块
        """

    @staticmethod
    def load_sql(dataset, number, start_date, end_date, engine, period):
        """"
        预备工程1：从数据库获取价格数据
        rawdata: dataframe: column[0]time, high low close volume
        """
        raw_data = pd.read_sql(f"SELECT `datetime`,`high_price`,`low_price`,`close_price`,`volume` FROM `{dataset['name'][number]}` WHERE `datetime` > \'{start_date}\' AND `datetime` < \'{end_date}\';", engine)  #从数据库调取标的所有数据
        raw_data = raw_data.drop_duplicates()  #去重复
        raw_data = c_data_prep.transform_period(raw_data, period)  #将数据变成需要的时间段格式
        if dataset["factor"][number] == "AMPLITUDE%":  #计算对应的振幅数据，如果需要的factor为振幅的话
            raw_data['AMPLITUDE%'] = (raw_data['high_price'] - raw_data['low_price']) / raw_data.loc[:, 'close_price'].shift(1)
            raw_data = raw_data.loc[:, ['datetime', 'AMPLITUDE%']]
        elif dataset["factor"][number] == "AMPLITUDE":  #计算对应的振幅数据，如果需要的factor为振幅的话
            raw_data['AMPLITUDE'] = (raw_data['high_price'] - raw_data['low_price'])
            raw_data = raw_data.loc[:, ['datetime', 'AMPLITUDE']]
        else:
            raw_data = raw_data.loc[:, ['datetime', dataset["factor"][number]]]  #不是振幅的factor我们只需要将对应的factor部分保留即可
        raw_data = raw_data.rename(columns={dataset["factor"][number]: dataset["name"][number]+"_"+dataset["factor"][number]+"_"+dataset["index"][0]})  #将列名改为对应标的的对应factor
        raw_data['datetime'] = raw_data['datetime'].apply(lambda x: x.to_pydatetime().date())
        raw_data = raw_data.dropna().reset_index(drop=True)
        return raw_data


    @staticmethod
    def load_sql_vnpy(dataset, number, start_date, end_date, engine, period):
        """"
        预备工程1：从数据库获取价格数据
        rawdata: dataframe: column[0]time, high low close volume
        """
        raw_data = pd.read_sql(f"SELECT `datetime`,`high_price`,`low_price`,`close_price`,`open_price`,`volume` FROM `{dataset['name'][number]}` WHERE `datetime` > \'{start_date}\' AND `datetime` < \'{end_date}\';", engine)  #从数据库调取标的所有数据
        raw_data = raw_data.drop_duplicates()  #去重复
        raw_data = c_data_prep.transform_period(raw_data, period)  #将数据变成需要的时间段格式
        raw_data['datetime'] = raw_data['datetime'].apply(lambda x: x.to_pydatetime().date())
        raw_data = raw_data.dropna().reset_index(drop=True)
        return raw_data

    @staticmethod
    def transform_period(price, period):
        """"
        预备工程2：将数据变成想要的时间段格式
        """
        price['datetime'] = pd.to_datetime(price['datetime'], format="%Y-%m-%d %H:%M:%S")
        price = price.set_index('datetime')
        price = pd.DataFrame(price.resample(period).max())
        price['high_price'] = pd.DataFrame(price.resample(period).max())['high_price']
        price['low_price'] = pd.DataFrame(price.resample(period).min())['low_price']
        price['close_price'] = pd.DataFrame(price.resample(period).last())['close_price']
        price['volume'] = pd.DataFrame(price.resample(period).sum())['volume']
        new_df = price.reset_index()
        return new_df

    @staticmethod
    def dropstd(analysis_set,std_range):
        """
        模块2的子模块1：用于线性回归的时候剔除异常值
        """
        for i in range(1, len(analysis_set.columns)):
            a = analysis_set.iloc[:, i].mean() + analysis_set.iloc[:, i].std() * std_range
            b = analysis_set.iloc[:, i].mean() - analysis_set.iloc[:, i].std() * std_range
            analysis_set[(analysis_set.iloc[:, i] >= a) | (analysis_set.iloc[:, i] <= b)] = np.nan
        analysis_set = analysis_set.dropna()
        return analysis_set

    @staticmethod
    def to_signal(series):
        """
        模块2的子模块2：将当日涨跌变成正反向的信号
        """
        series = series / abs(series)
        series = series.dropna()
        return series

    @staticmethod
    def last_trading_day(cme_calendar):
        """
        模块2的子模块2：将当日涨跌变成正反向的信号
        """
        dates = pd.DataFrame(cme_calendar.sessions_in_range(datetime(2010, 1, 1), datetime.today()).date)
        dates['year'] = dates[0].apply(
            lambda x: str(x).split('-')[0])
        dates['month'] = dates[0].apply(
            lambda x: str(x).split('-')[1])
        dates['day'] = dates[0].apply(
            lambda x: str(x).split('-')[2])

        last_month_trading_day = dates
        last_month_trading_day_df = []
        for year in last_month_trading_day['year'].unique():
            for month in last_month_trading_day[last_month_trading_day['year'] == year]['month'].unique():
                if month in ["03", "06", "09", "12"]:
                    series = last_month_trading_day[
                        (last_month_trading_day['year'] == year) & (last_month_trading_day['month'] == month)][0].reset_index(
                        drop=True)
                    time_day = datetime.strftime(series[len(series) - 1],'%Y-%m-%d')
                    last_month_trading_day_df.append(datetime.strptime(time_day, '%Y-%m-%d'))
                else:
                    pass
        return pd.DataFrame(last_month_trading_day_df)

    @staticmethod
    def load_csv(self, number, name):  #这个逻辑不太对
        """
        判断是否需要读CSV，并读取CSV
        """
        if name == "Y":
            set = self.Y
        if name == "X":
            set = self.X
        df = pd.read_csv("S:\\python/csv/"+set['name'][number] + ".csv")
        df = df.dropna()
        df.columns = df.columns.map(lambda x: x.lower())
        try:
            df['volume'] = df['numEvents']
        except:
            pass
        try:
            df['datetime'] = df['date']
        except:
            pass
        try:
            df['datetime'] = df['time']
        except:
            pass #只是防止CSV不具备某个参数的修正，所以不需要报错，并没有错
        try:
            df['datetime'] = df['datetime'].apply(lambda x: datetime.strptime(str(x).split('+')[0], '%Y-%m-%d %H:%M:%S')) - timedelta(hours = float(str(df['time'][0]).split('+')[1][0:2]))
        except:
            pass

        colu_set = ['symbol', 'exchange', 'date', 'interval', 'volume',
                   'open_interest', 'open', 'high', 'low', 'l' + '.*' + 's']
        result_df = pd.DataFrame(columns=colu_set)
        for name in colu_set:
            try:
                result_df[name] = df.loc[:, df.columns.str.contains(name)].iloc[:, 0]
            except:
                pass #只是防止CSV不具备某个参数的修正，所以不需要报错，并没有错
        colu_set_name = ['symbol', 'exchange', 'datetime', 'interval', 'volume',
                                       'open_interest', 'open_price', 'high_price', 'low_price', 'close_price']
        result_df.columns = colu_set_name
        result_df['symbol'] = set['name'][number]
        result_df['datetime'] = pd.to_datetime(result_df['datetime'], format="%Y-%m-%d %H:%M:%S")
        return result_df

    @staticmethod
    def csv_fil(self, data_set, index, number):
            try:
                set = self.Y if index == "Y" else self.X
                raw_data = c_data_prep.transform_period(data_set, self.period)  # 将数据变成需要的时间段格式
                raw_data['datetime'] = raw_data['datetime'].apply(lambda x: x.to_pydatetime().date())
                raw_data = raw_data.loc[:, ['datetime', set['factor'][number]]]
                raw_data = raw_data.rename(columns={
                    set['factor'][number].lower(): set['name'][number] + "_" + set['factor'][number] + "_" +set['index'][0]})  # 将列名改为对应标的的对应factor
                return raw_data
            except:
                print("(warning)： there is no the %s in your CSV" % self.Y['factor'][0])
                return None

    @staticmethod
    def data_to_vnpy(data_set, symbol, interval):
        if len(data_set.columns) == 6:
            data_set['symbol'] = symbol.split('.')[0]
            data_set['open_interest'] = 0
        data_set['exchange'] = "LOCAL"
        if interval == "1min":
            data_set['interval'] = "1m"
        else:
            data_set['interval'] = "d"

        data_set = data_set.fillna(0)
        info = pd.DataFrame()
        info.loc[0, 'symbol'] = symbol.split('.')[0]
        info.loc[0, 'exchange'] = data_set.iloc[0, 1]
        info.loc[0, 'interval'] = data_set.iloc[0, 3]
        info.loc[0, 'count'] = len(data_set)
        info.loc[0, 'start'] = data_set['datetime'].min()
        info.loc[0, 'end'] = data_set['datetime'].max()
        engine = create_engine('mysql://yihang:Mariasql!23@nassgcy.synology.me:9000/vnpy')
        info.to_sql(name='dbbaroverview', con=engine, if_exists='append', index=False)
        data_set.to_sql(name='dbbardata', con=engine, if_exists='append', index=False)

    @staticmethod
    def period_performance(analysis_set, period):
        analysis_set_plt = analysis_set.iloc[:, 1:]
        analysis_set_plt.index = pd.DatetimeIndex(analysis_set['datetime'])
        analysis_set_plt = analysis_set_plt.pct_change().dropna()
        if period == "Q":
            analysis_set_plt = analysis_set_plt.reset_index()
            analysis_set_plt['quarterly'] = analysis_set_plt['datetime'].apply(
                lambda x: int(int(str(x).split('-')[1]) / 3))
            compare = analysis_set_plt.groupby('quarterly').mean()
        if period == "M":
            analysis_set_plt = analysis_set_plt.reset_index()
            analysis_set_plt['month'] = analysis_set_plt['datetime'].apply(
                lambda x: str(x).split('-')[1])
            compare = analysis_set_plt.groupby('month').max()
        if period == "W":
            analysis_set_plt['week'] = analysis_set_plt.index.isocalendar()['week']
            compare = analysis_set_plt.groupby('week').mean()
        if period == "D":
            analysis_set_plt = analysis_set_plt.reset_index()
            analysis_set_plt['day'] = analysis_set_plt['datetime'].apply(lambda x: c_data_prep.day_of_year(str(x)))
            compare = analysis_set_plt.groupby('day').mean()
        return compare

    @staticmethod
    def day_of_year(input_day):
        date = input_day.split(' ')[0]
        return date[5:]
