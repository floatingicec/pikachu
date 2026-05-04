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
            except:
                print("unable to parse index as date, result without cumulative volume")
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
    def ytdsum(df):
        df['year']=[d.date().year for d in df.index]
        df1 = df.groupby('year').cumsum()
        return df1
    
    @staticmethod
    def mtdsum(df):
        df['yearmth']=[str(d.date().year)+str(d.date().month) for d in df.index]
        df1 = df.groupby('yearmth').cumsum()
        return df1    
    

    @staticmethod
    def mtd(df):
        df['yearmth']=[str(d.date().year)+str(d.date().month) for d in df.index]
        df1 = df.groupby('yearmth').last()/df.groupby('yearmth').first()
        return df1        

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
            newdf['volume'] = pd.DataFrame(newdf.resample(period).sum())['volume']
        #new_df = newdf.set_index('datetime')
        return newdf.dropna()
    
    @staticmethod
    def zscore(sin):
        mean = np.mean(sin)
        stddev= np.std(sin)
        return ((sin[-1]-mean)/stddev)
    
    def zscore1(x, window):
        r = x.rolling(window=window)
        m = r.mean().shift(1)
        s = r.std(ddof=0).shift(1)
        z = (x-m)/s
        return z
    
    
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
        engine = create_engine('mysql://yihang:Mariasql!23@nassgcy.synology.me:9000/vnpy')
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
        from cfg_base import (mode_dict)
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
    
