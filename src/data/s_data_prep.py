import logging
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

logger = logging.getLogger(__name__)


class s_data_prep:

    def __init__(self):
        """
        中层板块2：s_data_prep.py 数据处理模块
        """
    @staticmethod
    def time_slicer(df_input: pd.DataFrame, local_t : list,mode='Rn'):
        #df.between_time('0:15','0:45')
        df_input=df_input.copy()
        assert len(local_t)==2
        l0 = local_t[0]
        l1 = local_t[1]
        assert type(l0)==type(l1)
        if type(l0)==int or type(l0) == float:
            t0 = dt.time(l0) if type(l0)==int else dt.time(int(l0//1),int(l0%1*60))
            t1 = dt.time(l1) if type(l1)==int else dt.time(int(l1//1),int(l1%1*60))
        else:   
            t0= pd.to_datetime(l0).time()
            t1= pd.to_datetime(l1).time()       
        tr0=str(t0)
        tr1=str(t1)
 
        if 'datetime' in df_input.columns:
            df_input['datetime'] = pd.to_datetime(df_input['datetime'])
            
        else: #assume datetime is index
            df_input.index = pd.to_datetime(df_input.index)
            df_input.index.name = 'datetime'    
            df_input.reset_index(inplace=True)
            
        df = df_input.copy()
#at this point try not to convert the pytz if any.. text operation seems easiest
        
        group_key=""
        dic = df_input.columns
        if (t1 > t0):
            df["date"] = df["datetime"].apply(lambda x: str(x).split(" ")[0])
            df["begin"] = df["datetime"].apply(lambda x: dt.datetime.strptime(str(x).split(" ")[0]+" "+tr0, '%Y-%m-%d %H:%M:%S'))
            df["end"] = df["datetime"].apply(lambda x: dt.datetime.strptime(str(x).split(" ")[0]+" "+tr1, '%Y-%m-%d %H:%M:%S'))
            df['datetime_a'] = df['datetime'].dt.tz_localize(None)
            group_key="date"
            dic = dic.insert(len(dic),group_key)
        else:
            df['datetime_a'] = df['datetime'].dt.tz_localize(None)
            df["date"] = df["datetime_a"].dt.date
            #df["date_p"] = df["datetime_a"].dt.date-dt.timedelta(days=1)
            
            l_date = list(df['date'].unique())
            l_datep = l_date.copy()
            l_datep.insert(0,l_datep[0]-dt.timedelta(days=1))
            l_datep.insert(len(l_datep),l_datep[-1]+dt.timedelta(days=1))
            df['index'] = df['date'].apply(lambda x : l_datep.index(x))

            df['time'] = df["datetime_a"].dt.time
            df['mask'] = (df['time']<=t1)*-1
            #this method use a mask to determine if filter is for prev day
            #not as efficient
            df['indexa'] = df['index']+df['mask'] #adjusted index. e.g. 6am for [23,7] 6am will fall on prev day for grouping
            df["begin"] = df['indexa'].apply(lambda x: dt.datetime.strptime(str(l_datep[x]) +" "+ tr0, '%Y-%m-%d %H:%M:%S'))
            df["end"] = df['indexa'].apply(lambda x: dt.datetime.strptime(str(l_datep[x+1]) +" "+ tr1, '%Y-%m-%d %H:%M:%S'))
            
            group_key='indexa'
            dic = dic.insert(len(dic),group_key)
      
        df['datetime']=pd.to_datetime(df['datetime'])
        df['begin']=pd.to_datetime(df['begin'])
        df['end']=pd.to_datetime(df['end'])
        
        
        df_sub = df[(df["datetime_a"]>=df["begin"])&(df["datetime_a"]<=df["end"])]
        
        
        df_sub=  df_sub[dic]
        
        #reconstruction
        result_df = pd.DataFrame()
        result_df['datetime1']=df_sub.groupby(group_key).first()['datetime']
        result_df['datetime2']=df_sub.groupby(group_key).last()['datetime']
        result_df['open_price']=df_sub.groupby(group_key).first()['open_price']
        result_df['high_price']=df_sub.groupby(group_key)['high_price'].max()
        result_df['low_price']=df_sub.groupby(group_key)['low_price'].min()
        result_df['close_price']=df_sub.groupby(group_key).last()['close_price']
        
        if 'volume' in dic:
            result_df['volume']=df_sub.groupby(group_key)['volume'].sum()
        elif 'volumee' in dic:
            result_df['volumee']=df_sub.groupby(group_key)['volumee'].sum()
        #additional info
        
        if mode == 'F': #full
            result_df=df_sub
        elif mode == "T": #trimmed
            result_df=result_df
        elif mode == 'D': #diff
            result_df['diff'] =  result_df['close_price']- result_df['open_price']
        elif mode=="Rn":  #return or performatnce
            result_df['return'] = round(result_df['close_price']/result_df['open_price']-1,4)
        elif mode == "R": #range
            result_df["range"] = round(result_df['high_price']-result_df['low_price'],4)
        elif mode == "R%": #normalized range
            result_df["scaled_range"] = round((result_df['high_price']-result_df['low_price'])/result_df['open_price'],4)
        
        
        return result_df
    
    @staticmethod
    def qslice(df_in : pd.DataFrame, l : list,inclusive_='both'):
        assert len(l)==2
        df=df_in.copy()
        t0 = l[0]
        t1 = l[1]
        if type(t0)==int or type(t0) == float:
            t0 = dt.time(t0) if type(t0)==int else dt.time(int(t0//1),int(t0%1*60))
            t1 = dt.time(t1) if type(t1)==int else dt.time(int(t1//1),int(t1%1*60))
        else:   
            t0= pd.to_datetime(t0).time()
            t1= pd.to_datetime(t1).time()       
        tr0=str(t0)
        tr1=str(t1)
        # print(tr0)
        # print(tr1)
        df = df.copy()
        #df['Rn'] = df['close_price'].pct_change()
        df['diff'] = df['close_price']-df['open_price']
        df['Rn'] = (df['close_price']-df['open_price'])/df['open_price']
        res = df.between_time(tr0,tr1,inclusive=inclusive_)
        res['cum']=res['Rn'].cumsum()
        if 'volume' in list(res.columns):
            try:
                res['date']=res.index.date
                res['cumv']= res.groupby('date')['volume'].cumsum()
            except Exception:
                logger.warning("unable to parse index as date, result without cumulative volume")
                return res
            
            
        return res
    
    @staticmethod
    def after_date(df: pd.DataFrame, date1,date2=None):
        if date2 is None:
            res=df.loc[pd.to_datetime(date1):]
        else:
            res = df.loc[pd.to_datetime(date1):pd.to_datetime(date2)]
        return res
    @staticmethod
    def pack_days(df):
        #high frequency to low frequency
        df_in = df.copy()
        df_in.index = pd.to_datetime(df_in.index)
        df_in.index = df_in.index.tz_localize(tz=None)
        
        df_in['date'],df_in['time'] = zip(*[(d.date(), d.time()) for d in df_in.index])
        
        
        y=pd.pivot_table(df_in,index='time', values = ['close_price','volume'])
        
        lt_date = list(df_in['date'].unique())
        lt_time = list(df_in['time'].unique())



        sliced_df = [pd.pivot_table(df_in[df_in['date']==x],index='time', values = ['close_price','volume']).rename(columns={'close_price':str(x),'volume':str(x)+'V'},inplace=False) for x in lt_date]
        price_df = [i.iloc[:,[0]] for i in sliced_df]
        volume_df = [i.iloc[:,[1]] for i in sliced_df]
        
        import datetime as dt
        base = dt.datetime(2000,1,1)
        minute_array = np.array([(base+dt.timedelta(minutes=i)).time() for i in range(1440)])
        empty_df = pd.DataFrame(index=minute_array)
        k = [empty_df]
        k.extend(price_df)
        price_df=pd.concat(k,axis=1)
        return sliced_df
    
    @staticmethod
    def ytdsum(dfi):
        df=dfi.copy()
        df['year']=[d.date().year for d in df.index]
        df1 = df.groupby('year').cumsum()
        return df1
    @staticmethod
    def ytda(dfi):
        df=dfi.copy()
        df['year']=[d.date().year for d in df.index]
        df1 = df.groupby('year')['close_price'].cumsum()/df.groupby('year').count()
        return df1
    @staticmethod
    def ytd(dfi):
        df=dfi.copy()
        df['year']=[d.date().year for d in df.index]
        df1 = df.groupby('year').last()/df.groupby('year').first()-1
        return df1
    
    @staticmethod
    def mtdsum(dfi):
        df=dfi.copy()
        df['yearmth']=[str(d.date().year)+str(d.date().month) for d in df.index]
        df1 = df.groupby('yearmth').cumsum()
        return df1    
    @staticmethod
    def mtda(dfi):
        df=dfi.copy()
        df['yearmth']=[str(d.date().year)+str(d.date().month) for d in df.index]
        df1 = df.groupby('yearmth')['close_price'].cumsum()/df.groupby('yearmth').count()
        return df1   

    @staticmethod
    def mtd(dfi):
        df=dfi.copy()
        df['yearmth']=[str(d.date().year)+str(d.date().month) for d in df.index]
        df1 = df.groupby('yearmth').last()/df.groupby('yearmth').first()-1
        return df1
    
    @staticmethod
    #to be completed 2025 nov 24
    def fwd_r(dfi, fwd=5, ref=0):
        """
        Calculate forward returns.
        
        Args:
            dfi: DataFrame with close_price or price series
            fwd: Forward period (number of periods to look ahead)
            ref: Reference index (0 for simple shift, otherwise use specific reference)
        
        Returns:
            DataFrame with forward returns
        """
        df = dfi.copy()
        
        # Ensure we have a series to work with
        if isinstance(df, pd.DataFrame):
            if 'close_price' in df.columns:
                price_series = df['close_price']
            else:
                price_series = df.iloc[:, 0]
        else:
            price_series = df
        
        if ref == 0:
            # Simple forward return: (price[t+fwd] - price[t]) / price[t]
            return (price_series.shift(-fwd) / price_series) - 1
        else:
            # Using specific reference point
            df['index'] = df.index - ref
            df = df.reset_index(drop=True)
            # Return at reference point
            return (price_series.shift(-fwd) / price_series.iloc[ref]) - 1
    
    @staticmethod
    def fwd_returns_multi(dfi, periods=[1, 5, 10, 20, 60]):
        """
        Calculate forward returns for multiple periods.
        
        Args:
            dfi: DataFrame with close_price
            periods: List of forward periods
        
        Returns:
            DataFrame with forward returns for each period
        """
        df = dfi.copy()
        if isinstance(df, pd.DataFrame):
            if 'close_price' in df.columns:
                price_series = df['close_price']
            else:
                price_series = df.iloc[:, 0]
        else:
            price_series = df
        
        result = pd.DataFrame(index=df.index)
        for period in periods:
            result[f'fwd_{period}'] = (price_series.shift(-period) / price_series) - 1
        
        return result

    @staticmethod
    def price_to_index(df):
        df['cum_R'] = round(df['close_price']/df['close_price'][0],4)*100
        return df.loc[:,'cum_R']
        
        
    @staticmethod
    def isDatetime(dtime):
        """Return True if the parameter is one of Python date/time objects."""
        return isinstance(dtime, (dt.datetime, dt.date, dt.time))
    @staticmethod
    def tran_period(df_input, period):
        """"
        预备工程2：将数据变成想要的时间段格式
        """
        newdf = df_input.copy()
        newdf=newdf.reset_index()
        newdf['datetime'] = pd.to_datetime(newdf['datetime'], format="%Y-%m-%d %H:%M:%S")
        newdf = newdf.set_index('datetime')
        newdf['open_price'] = pd.DataFrame(newdf.resample(period).first())['open_price']
        newdf['high_price'] = pd.DataFrame(newdf.resample(period).max())['high_price']
        newdf['low_price'] = pd.DataFrame(newdf.resample(period).min())['low_price']
        newdf['close_price'] = pd.DataFrame(newdf.resample(period).last())['close_price']
        # newdf['high_newdf'] = pd.DataFrame(newdf.resample(period).max())['high_newdf']
        # newdf['low_newdf'] = pd.DataFrame(newdf.resample(period).min())['low_newdf']
        # newdf['close_newdf'] = pd.DataFrame(newdf.resample(period).last())['close_newdf']
        if 'volume' in newdf.columns:
            newdf['volume'] = pd.DataFrame(newdf['volume'].resample(period).sum())
        #new_df = newdf.set_index('datetime')
        return newdf.dropna()
    
    @staticmethod
    def zscore(sin):
        mean = np.mean(sin)
        stddev= np.std(sin)
        return ((sin[-1]-mean)/stddev)
    
    
    def rolling_zscore(df_data, column='close_price', period=30):
        '''
        Input df_data is a dataframe with ID (ticker) as index, DATE as columns and the column containing your data to do the zscore on 
        '''
        return df_data.rolling(period)[[column]].apply(s_data_prep.zscore)
    
    
    def momentum(df_data,m1,m2):
        return df_data.rolling(m2).mean()-df_data.rolling(m1).mean()
    
    
    def csZ(df_in):
        n = len(df_in.columns)
        ws=pd.DataFrame()
        for c in range(n):
            
            ws[c] = (df_in.iloc[:,c]- df_in.mean(axis=1))/df_in.std(axis=1,ddof=1)
        
        return ws
        
    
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
        dates = pd.DataFrame(cme_calendar.sessions_in_range(dt.datetime(2010, 1, 1).date(), dt.datetime.today().date()).date)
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
                    time_day = dt.datetime.strftime(series[len(series) - 1],'%Y-%m-%d')
                    last_month_trading_day_df.append(dt.datetime.strptime(time_day, '%Y-%m-%d'))
                else:
                    pass
        return pd.DataFrame(last_month_trading_day_df)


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
        from src.core.cfg_base import VNPY_DB_URL
        from src.core.db_pool import get_pooled_engine
        engine = get_pooled_engine(VNPY_DB_URL, 'custom')
        info.to_sql(name='dbbaroverview', con=engine, if_exists='append', index=False)
        data_set.to_sql(name='dbbardata', con=engine, if_exists='append', index=False)

    @staticmethod
    def period_performance(analysis_set, period='D'):
        #function find the historical performace of a specific day/week/month
        analysis_set_plt = analysis_set.loc[:, ['close_price']]
        analysis_set_plt = analysis_set_plt.pct_change().dropna()
        if period == "Q":
            analysis_set_plt = analysis_set_plt.reset_index()
            analysis_set_plt['quarterly'] = analysis_set_plt['datetime'].apply(
                lambda x: int(int(str(x).split('-')[1]) / 3))
            #can change to resample 1Q
            compare = analysis_set_plt.groupby('quarterly').mean()
        if period == "M":
            analysis_set_plt = analysis_set_plt.reset_index()
            analysis_set_plt['month'] = analysis_set_plt['datetime'].apply(
                lambda x: str(x).split('-')[1])
            compare = analysis_set_plt.groupby('month').mean()
        if period == "W":
            analysis_set_plt['week'] = analysis_set_plt.index.isocalendar()['week']
            compare = analysis_set_plt.groupby('week').mean()
        if period == "D": #eg. 12-31
            analysis_set_plt = analysis_set_plt.reset_index()
            analysis_set_plt['day'] = analysis_set_plt['datetime'].apply(lambda x: s_data_prep.day_of_year(str(x)))
            compare = analysis_set_plt.groupby('day').mean()
        return compare

    @staticmethod
    def day_of_year(input_day):
        date = input_day.split(' ')[0]
        return date[5:]
    @staticmethod
    def look_back(df_in,ls):
        pct_chgs = {   
            f'{lookback}D Change': df_in[['close_price']].pct_change(lookback)['close_price'].shift(-lookback)
            for lookback in ls
            }
        return pd.DataFrame.from_dict(pct_chgs)
    
    @staticmethod
    def hist_ana(df_in,mode="A"):  #this is decided to be on df level, not including the fwd date series cuz it has to be sliced anyway
        #check dfin column  ohlc or close
        #check mode ok
        #Rn = return
        #Re= range
        assert type(df_in) == pd.DataFrame
        from src.core.cfg_base import (mode_dict)
        assert mode in mode_dict.keys()
        
        dfc = df_in.columns
        ldfc = len(dfc)
        ldfin = len(df_in)
    
        if ldfc <= 2: #feat mode or close or return mode. note case 1 here the df has 2 columns. datetime and feat
            c1lb=dfc[0]
            if mode=="C":
                value = (df_in.cumsum().iloc[-1,1]) #cumsum returns a df
            elif mode=="M":
                value = round(df_in[c1lb].mean(),4) #mean returns a series on df, a number on a series
            elif mode== "A":
                value = df_in.iloc[-1,1]
            elif mode == "SD":
                value = round(df_in[c1lb].std(),4)
            elif mode == "SR":
                value = round((df_in.cumsum().iloc[-1,1])/df_in[c1lb].std(),4)
            elif mode == "R":
                value = df_in[c1lb].max()-df_in[c1lb].min()
            elif mode == "MAX":
                value = df_in[c1lb].max()
            elif mode == "MIN":
                value = df_in[c1lb].min()
        
        else: #ohlc mode
            if mode=="C":
                value = (df_in.cumsum().iloc[-1,ldfc-1]) #cumsum returns a df
            elif mode=="M":
                value = round(df_in['close_price'].mean(),4) #mean returns a series on df, a number on a series
            elif mode== "A":
                value = df_in['close_price'].iloc[-1]
            elif mode == "SD":
                value = round(df_in['close_price'].std(),4)
            elif mode == "SDRn":
                value = round(df_in['close_price'].pct_change().std(),4)
            elif mode == "Re":
                value = df_in['high_price'].iloc[-1] - df_in['low_price'].iloc[-1]
            elif mode == "CRe":
                value = df_in['high_price'].max() - df_in['low_price'].min()
            elif mode == "MAX":
                value = df_in['high_price'].max()
            elif mode == "MIN":
                value = df_in['low_price'].min()
            elif mode == "CRn":
                if 'R' in dfc:
                    value = df_in['R'].cumsum().iloc[-1]
                else:
                    value=  (df_in['close_price'].iloc[-1] - df_in['open_price'].iloc[0])/df_in['open_price'].iloc[0] 
            elif mode == "Rn":
                if 'R' in dfc:
                    value = (df_in['R'].iloc[-1])
                elif ldfin > 1:
                    value = df_in['close_price'].pct_change().iloc[-1]
                else:
                    value = (df_in['close_price'].iloc[-1] - df_in['open_price'].iloc[-1])/df_in['open_price'].iloc[-1]
            elif mode == "SR":
                if 'R' in dfc:
                    ret = df_in['R'].cumsum()
                    value = round(ret/df_in['R'].std(),4)
                else:
                    ret = (df_in['close_price'].iloc[-1] - df_in['open_price'].iloc[0])/df_in['open_price'].iloc[0]
                    value = round(ret/df_in['close_price'].std(),4)
            
        return round(value,4)
    
    
    # ============================================================================
    # Rolling Statistics Functions
    # ============================================================================
    
    @staticmethod
    def rolling_correlation(df1, df2, period=30):
        """
        Calculate rolling correlation between two series.
        
        Args:
            df1: First price/return series
            df2: Second price/return series
            period: Rolling window size
        
        Returns:
            Series with rolling correlation
        """
        # Convert to returns if needed
        if not isinstance(df1, pd.Series):
            df1 = df1['close_price'] if 'close_price' in df1.columns else df1.iloc[:, 0]
        if not isinstance(df2, pd.Series):
            df2 = df2['close_price'] if 'close_price' in df2.columns else df2.iloc[:, 0]
        
        return df1.rolling(period).corr(df2)
    
    @staticmethod
    def rolling_beta(asset_returns, market_returns, period=30):
        """
        Calculate rolling beta of asset vs market.
        
        Args:
            asset_returns: Asset return series
            market_returns: Market return series
            period: Rolling window size
        
        Returns:
            Series with rolling beta
        """
        # Convert to returns if needed
        if not isinstance(asset_returns, pd.Series):
            asset_returns = asset_returns['close_price'].pct_change() if 'close_price' in asset_returns.columns else asset_returns.iloc[:, 0].pct_change()
        else:
            asset_returns = asset_returns.pct_change()
            
        if not isinstance(market_returns, pd.Series):
            market_returns = market_returns['close_price'].pct_change() if 'close_price' in market_returns.columns else market_returns.iloc[:, 0].pct_change()
        else:
            market_returns = market_returns.pct_change()
        
        covariance = asset_returns.rolling(period).cov(market_returns)
        market_variance = market_returns.rolling(period).var()
        
        return covariance / market_variance
    
    @staticmethod
    def rolling_skewness(df, period=30):
        """
        Calculate rolling skewness.
        
        Args:
            df: DataFrame or Series
            period: Rolling window size
        
        Returns:
            Series with rolling skewness
        """
        if isinstance(df, pd.DataFrame):
            return df['close_price'].rolling(period).skew() if 'close_price' in df.columns else df.iloc[:, 0].rolling(period).skew()
        return df.rolling(period).skew()
    
    @staticmethod
    def rolling_kurtosis(df, period=30):
        """
        Calculate rolling kurtosis.
        
        Args:
            df: DataFrame or Series
            period: Rolling window size
        
        Returns:
            Series with rolling kurtosis
        """
        if isinstance(df, pd.DataFrame):
            return df['close_price'].rolling(period).kurt() if 'close_price' in df.columns else df.iloc[:, 0].rolling(period).kurt()
        return df.rolling(period).kurt()
    
    @staticmethod
    def rolling_sharpe(returns, period=30, risk_free_rate=0):
        """
        Calculate rolling Sharpe ratio.
        
        Args:
            returns: Return series
            period: Rolling window size
            risk_free_rate: Risk-free rate (annualized)
        
        Returns:
            Series with rolling Sharpe ratio
        """
        if not isinstance(returns, pd.Series):
            returns = returns['close_price'].pct_change() if 'close_price' in returns.columns else returns.iloc[:, 0].pct_change()
        
        rolling_mean = returns.rolling(period).mean()
        rolling_std = returns.rolling(period).std()
        
        return (rolling_mean - risk_free_rate) / rolling_std
    
    @staticmethod
    def rolling_correlation_matrix(df, period=30):
        """
        Calculate rolling correlation matrix for multiple columns.
        
        Args:
            df: DataFrame with multiple columns
            period: Rolling window size
        
        Returns:
            Dictionary of rolling correlation matrices
        """
        result = {}
        cols = df.columns
        
        for i, col1 in enumerate(cols):
            for col2 in cols[i+1:]:
                key = f'{col1}_vs_{col2}'
                result[key] = df[col1].rolling(period).corr(df[col2])
        
        return result
    
    
    # ============================================================================
    # Signal Generation Functions
    # ============================================================================
    
    @staticmethod
    def ma_crossover_signal(df, short_period=10, long_period=30):
        """
        Generate signals based on moving average crossover.
        
        Args:
            df: DataFrame with close_price
            short_period: Short MA period
            long_period: Long MA period
        
        Returns:
            DataFrame with signals: 1 (buy), -1 (sell), 0 (hold)
        """
        if isinstance(df, pd.DataFrame):
            close = df['close_price'] if 'close_price' in df.columns else df.iloc[:, 0]
        else:
            close = df
        
        short_ma = close.rolling(short_period).mean()
        long_ma = close.rolling(long_period).mean()
        
        signal = pd.Series(0, index=close.index)
        signal[short_ma > long_ma] = 1   # Buy signal
        signal[short_ma < long_ma] = -1  # Sell signal
        
        # Create DataFrame with MA values and signal
        result = pd.DataFrame({
            'close': close,
            'short_ma': short_ma,
            'long_ma': long_ma,
            'signal': signal
        }, index=close.index)
        
        return result
    
    @staticmethod
    def rsi_signal(df, period=14, oversold=30, overbought=70):
        """
        Generate signals based on RSI overbought/oversold levels.
        
        Args:
            df: DataFrame with close_price
            period: RSI period
            oversold: Oversold threshold
            overbought: Overbought threshold
        
        Returns:
            DataFrame with RSI values and signals
        """
        if isinstance(df, pd.DataFrame):
            close = df['close_price'] if 'close_price' in df.columns else df.iloc[:, 0]
        else:
            close = df
        
        # Calculate RSI
        delta = close.diff()
        gain = (delta.where(delta > 0, 0)).rolling(period).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(period).mean()
        
        rs = gain / loss
        rsi = 100 - (100 / (1 + rs))
        
        # Generate signals
        signal = pd.Series(0, index=close.index)
        signal[rsi < oversold] = 1   # Buy (oversold)
        signal[rsi > overbought] = -1  # Sell (overbought)
        
        return pd.DataFrame({
            'close': close,
            'rsi': rsi,
            'signal': signal
        }, index=close.index)
    
    @staticmethod
    def mean_reversion_signal(df, period=20, std_dev=2):
        """
        Generate signals based on mean reversion (Z-score).
        
        Args:
            df: DataFrame with close_price
            period: Rolling window for mean/std calculation
            std_dev: Number of standard deviations for entry/exit
        
        Returns:
            DataFrame with Z-score and signals
        """
        if isinstance(df, pd.DataFrame):
            close = df['close_price'] if 'close_price' in df.columns else df.iloc[:, 0]
        else:
            close = df
        
        rolling_mean = close.rolling(period).mean()
        rolling_std = close.rolling(period).std()
        
        z_score = (close - rolling_mean) / rolling_std
        
        # Signal: buy when oversold (z < -std), sell when overbought (z > std)
        signal = pd.Series(0, index=close.index)
        signal[z_score < -std_dev] = 1   # Buy (oversold)
        signal[z_score > std_dev] = -1  # Sell (overbought)
        signal[(z_score >= -std_dev) & (z_score <= std_dev)] = 0  # Hold
        
        return pd.DataFrame({
            'close': close,
            'rolling_mean': rolling_mean,
            'z_score': z_score,
            'signal': signal
        }, index=close.index)
    
    @staticmethod
    def momentum_signal(df, period=20, threshold=0.05):
        """
        Generate signals based on momentum (rate of change).
        
        Args:
            df: DataFrame with close_price
            period: Lookback period for momentum
            threshold: Threshold for signal generation
        
        Returns:
            DataFrame with momentum and signals
        """
        if isinstance(df, pd.DataFrame):
            close = df['close_price'] if 'close_price' in df.columns else df.iloc[:, 0]
        else:
            close = df
        
        momentum = close.pct_change(period)
        
        signal = pd.Series(0, index=close.index)
        signal[momentum > threshold] = 1   # Buy (strong positive momentum)
        signal[momentum < -threshold] = -1  # Sell (strong negative momentum)
        
        return pd.DataFrame({
            'close': close,
            'momentum': momentum,
            'signal': signal
        }, index=close.index)
    
    
    # ============================================================================
    # Drawdown Analysis Functions
    # ============================================================================
    
    @staticmethod
    def calculate_drawdown(df):
        """
        Calculate drawdown series for a price/DataFrame.
        
        Args:
            df: DataFrame with close_price or price series
        
        Returns:
            DataFrame with prices, drawdown, and running maximum
        """
        if isinstance(df, pd.DataFrame):
            price = df['close_price'] if 'close_price' in df.columns else df.iloc[:, 0]
        else:
            price = df
        
        # Running maximum
        running_max = price.expanding().max()
        
        # Drawdown as percentage
        drawdown = (price - running_max) / running_max * 100
        
        return pd.DataFrame({
            'price': price,
            'running_max': running_max,
            'drawdown': drawdown
        }, index=price.index)
    
    @staticmethod
    def max_drawdown(df):
        """
        Calculate maximum drawdown.
        
        Args:
            df: DataFrame with close_price
        
        Returns:
            Dictionary with max drawdown and dates
        """
        dd = s_data_prep.calculate_drawdown(df)
        
        max_dd = dd['drawdown'].min()
        max_dd_date = dd['drawdown'].idxmin()
        
        # Find the peak before max drawdown
        peak_date = dd.loc[:max_dd_date, 'running_max'].idxmax()
        peak_value = dd.loc[peak_date, 'running_max']
        trough_value = dd.loc[max_dd_date, 'price']
        
        return {
            'max_drawdown': max_dd,
            'max_drawdown_date': max_dd_date,
            'peak_date': peak_date,
            'peak_value': peak_value,
            'trough_value': trough_value,
            'recovery_date': None  # Would need to calculate separately
        }
    
    @staticmethod
    def drawdown_duration(df):
        """
        Calculate drawdown duration for each point.
        
        Args:
            df: DataFrame with close_price
        
        Returns:
            DataFrame with drawdown duration in periods
        """
        dd = s_data_prep.calculate_drawdown(df)

        is_dd = (dd['drawdown'] < 0).astype(int)
        dd['is_drawdown'] = is_dd
        dd['duration'] = is_dd.groupby((~is_dd.astype(bool)).cumsum()).cumsum()

        return dd[['price', 'drawdown', 'duration']]
    
    @staticmethod
    def underwater_plot_data(df):
        """
        Generate data for underwater plot (drawdown over time).
        
        Args:
            df: DataFrame with close_price
        
        Returns:
            DataFrame suitable for underwater plot
        """
        dd = s_data_prep.calculate_drawdown(df)
        
        return pd.DataFrame({
            'date': dd.index,
            'drawdown': dd['drawdown']
        })
    
    @staticmethod
    def recovery_time(df):
        """
        Calculate recovery time from drawdowns.
        
        Args:
            df: DataFrame with close_price
        
        Returns:
            List of dictionaries with drawdown and recovery info
        """
        if isinstance(df, pd.DataFrame):
            price = df['close_price'] if 'close_price' in df.columns else df.iloc[:, 0]
        else:
            price = df
        
        running_max = price.expanding().max()
        is_drawdown = price < running_max
        
        # Find drawdown peaks and troughs
        recoveries = []
        in_dd = False
        peak_idx = None
        peak_val = None
        trough_idx = None
        trough_val = None
        
        for idx, (date, p) in enumerate(price.items()):
            if not in_dd and is_drawdown.iloc[idx]:
                # Enter drawdown
                in_dd = True
                peak_idx = date
                peak_val = running_max.iloc[idx]
                trough_idx = date
                trough_val = p
            elif in_dd and is_drawdown.iloc[idx]:
                # Continue drawdown
                if p < trough_val:
                    trough_idx = date
                    trough_val = p
            elif in_dd and not is_drawdown.iloc[idx]:
                # Exit drawdown - recovery
                in_dd = False
                recoveries.append({
                    'drawdown_start': peak_idx,
                    'drawdown_end': trough_idx,
                    'recovery_date': date,
                    'drawdown_pct': (trough_val - peak_val) / peak_val * 100,
                    'recovery_periods': (date - trough_idx).days
                })
        
        return pd.DataFrame(recoveries)
    
    
    # ============================================================================
    # Data Validation Functions
    # ============================================================================
    
    @staticmethod
    def validate_ohlc(df):
        """
        Validate OHLC data relationships.
        
        Args:
            df: DataFrame with open, high, low, close prices
        
        Returns:
            Dictionary with validation results
        """
        if isinstance(df, pd.DataFrame):
            required = ['open_price', 'high_price', 'low_price', 'close_price']
            if not all(col in df.columns for col in required):
                return {'valid': False, 'error': 'Missing required columns'}
            
            issues = []
            
            # High >= Low
            high_low_check = df['high_price'] >= df['low_price']
            if not high_low_check.all():
                issues.append(f"High < Low at {high_low_check[~high_low_check].index.tolist()}")
            
            # High >= Open
            high_open_check = df['high_price'] >= df['open_price']
            if not high_open_check.all():
                issues.append(f"High < Open at {high_open_check[~high_open_check].index.tolist()}")
            
            # High >= Close
            high_close_check = df['high_price'] >= df['close_price']
            if not high_close_check.all():
                issues.append(f"High < Close at {high_close_check[~high_close_check].index.tolist()}")
            
            # Low <= Open
            low_open_check = df['low_price'] <= df['open_price']
            if not low_open_check.all():
                issues.append(f"Low > Open at {low_open_check[~low_open_check].index.tolist()}")
            
            # Low <= Close
            low_close_check = df['low_price'] <= df['close_price']
            if not low_close_check.all():
                issues.append(f"Low > Close at {low_close_check[~low_close_check].index.tolist()}")
            
            return {
                'valid': len(issues) == 0,
                'issues': issues
            }
        
        return {'valid': False, 'error': 'Input must be DataFrame'}
    
    @staticmethod
    def check_missing_data(df, threshold=0.1):
        """
        Check for missing data in DataFrame.
        
        Args:
            df: DataFrame to check
            threshold: Maximum acceptable missing percentage
        
        Returns:
            Dictionary with missing data info
        """
        total = df.shape[0]
        missing = df.isnull().sum()
        missing_pct = missing / total
        
        columns_above_threshold = missing_pct[missing_pct > threshold]
        
        return {
            'total_rows': total,
            'missing_counts': missing.to_dict(),
            'missing_pct': missing_pct.to_dict(),
            'columns_above_threshold': columns_above_threshold.to_dict() if len(columns_above_threshold) > 0 else {}
        }
    
    @staticmethod
    def detect_outliers_zscore(df, column='close_price', threshold=3):
        """
        Detect outliers using Z-score method.
        
        Args:
            df: DataFrame
            column: Column to check for outliers
            threshold: Z-score threshold
        
        Returns:
            DataFrame with outliers flagged
        """
        if isinstance(df, pd.DataFrame):
            data = df[column] if column in df.columns else df.iloc[:, 0]
        else:
            data = df
        
        mean = data.mean()
        std = data.std()
        
        z_scores = (data - mean) / std
        
        return pd.DataFrame({
            column: data,
            'z_score': z_scores,
            'is_outlier': abs(z_scores) > threshold
        }, index=data.index)

    @staticmethod
    def clean_missing_data(df, method='interpolate', fill_value=0.0, limit=None):
        """
        Clean missing data in DataFrame or Series.
        
        Args:
            df: DataFrame or Series
            method: 'interpolate', 'ffill', 'bfill', 'fill_value', or 'drop'
            fill_value: Value to use if method is 'fill_value'
            limit: Maximum number of consecutive NaNs to fill for ffill/bfill
        
        Returns:
            Cleaned DataFrame or Series
        """
        if isinstance(df, pd.DataFrame):
            df_cleaned = df.copy()
            if method == 'interpolate':
                num_cols = df_cleaned.select_dtypes(include=[np.number]).columns
                df_cleaned[num_cols] = df_cleaned[num_cols].interpolate(method='linear', limit=limit)
                df_cleaned[num_cols] = df_cleaned[num_cols].ffill(limit=limit).bfill(limit=limit)
            elif method == 'ffill':
                df_cleaned = df_cleaned.ffill(limit=limit)
            elif method == 'bfill':
                df_cleaned = df_cleaned.bfill(limit=limit)
            elif method == 'fill_value':
                df_cleaned = df_cleaned.fillna(fill_value)
            elif method == 'drop':
                df_cleaned = df_cleaned.dropna()
            return df_cleaned
        else:
            series = df.copy()
            if method == 'interpolate':
                series = series.interpolate(method='linear', limit=limit).ffill(limit=limit).bfill(limit=limit)
            elif method == 'ffill':
                series = series.ffill(limit=limit)
            elif method == 'bfill':
                series = series.bfill(limit=limit)
            elif method == 'fill_value':
                series = series.fillna(fill_value)
            elif method == 'drop':
                series = series.dropna()
            return series

    @staticmethod
    def clean_outliers(df, column='close_price', threshold=3.0, replacement='clip'):
        """
        Detect and handle outliers using Z-score method.
        
        Args:
            df: DataFrame or Series
            column: Column to clean (if DataFrame)
            threshold: Z-score threshold (standard deviation multipliers)
            replacement: 'clip' (winsorize to boundary), 'nan' (set to NaN), or 'drop' (remove rows)
        
        Returns:
            Cleaned DataFrame or Series
        """
        if isinstance(df, pd.DataFrame):
            df_cleaned = df.copy()
            if column not in df_cleaned.columns:
                col = df_cleaned.columns[0]
            else:
                col = column
                
            data = df_cleaned[col]
            mean = data.mean()
            std = data.std()
            
            if std == 0:
                return df_cleaned
                
            z_scores = (data - mean) / std
            
            if replacement == 'clip':
                lower_bound = mean - threshold * std
                upper_bound = mean + threshold * std
                df_cleaned[col] = data.clip(lower=lower_bound, upper=upper_bound)
            elif replacement == 'nan':
                df_cleaned.loc[abs(z_scores) > threshold, col] = np.nan
            elif replacement == 'drop':
                df_cleaned = df_cleaned[abs(z_scores) <= threshold]
            
            return df_cleaned
        else:
            series = df.copy()
            mean = series.mean()
            std = series.std()
            
            if std == 0:
                return series
                
            z_scores = (series - mean) / std
            
            if replacement == 'clip':
                lower_bound = mean - threshold * std
                upper_bound = mean + threshold * std
                series = series.clip(lower=lower_bound, upper=upper_bound)
            elif replacement == 'nan':
                series[abs(z_scores) > threshold] = np.nan
            elif replacement == 'drop':
                series = series[abs(z_scores) <= threshold]
                
            return series

    @staticmethod
    def winsorize(df, column='close_price', lower_quantile=0.01, upper_quantile=0.99):
        """
        Winsorize (clip/cap) values outside specified quantiles to prevent extreme outliers.
        
        Args:
            df: DataFrame or Series
            column: Column to winsorize (if DataFrame)
            lower_quantile: Lower quantile threshold
            upper_quantile: Upper quantile threshold
        
        Returns:
            Winsorized DataFrame or Series
        """
        if isinstance(df, pd.DataFrame):
            df_cleaned = df.copy()
            if column not in df_cleaned.columns:
                col = df_cleaned.columns[0]
            else:
                col = column
            
            q_low = df_cleaned[col].quantile(lower_quantile)
            q_high = df_cleaned[col].quantile(upper_quantile)
            df_cleaned[col] = df_cleaned[col].clip(lower=q_low, upper=q_high)
            return df_cleaned
        else:
            series = df.copy()
            q_low = series.quantile(lower_quantile)
            q_high = series.quantile(upper_quantile)
            return series.clip(lower=q_low, upper=q_high)

    @staticmethod
    def clean_duplicates(df, keep='last'):
        """
        Remove rows with duplicate timestamps/indices, keeping either 'first' or 'last'.
        
        Args:
            df: DataFrame
            keep: 'first', 'last', or False (drop all duplicates)
        
        Returns:
            DataFrame with duplicate index entries removed
        """
        if isinstance(df, pd.DataFrame):
            if df.index.duplicated().any():
                df_reset = df.reset_index()
                idx_name = df.index.name or 'index'
                if idx_name not in df_reset.columns and 'datetime' in df_reset.columns:
                    idx_name = 'datetime'
                df_reset = df_reset.drop_duplicates(subset=[idx_name], keep=keep)
                df_cleaned = df_reset.set_index(idx_name)
                return df_cleaned
        return df

    
