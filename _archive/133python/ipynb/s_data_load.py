import warnings
warnings.filterwarnings('ignore')
import pandas as pd
import numpy as np
import time
import datetime as dt
from sqlalchemy import create_engine, VARCHAR, TIMESTAMP, inspect
from datetime import datetime, timedelta
np.set_printoptions(threshold=np.inf)
import api_bloomberg as bw
from cfg_base import (bbg_dict,wind_dict,default_csv_path,sql_string)
import re
#from WindPy import w
from sqlalchemy import create_engine

class s_data_load:

    def __init__(self):
        """
        
        """

    @staticmethod
    def load_sql(code_,start_date_,end_date_,period_='D'):
        if period_ == 'D':
            dbname = 'daily_data'
            #start_date_ = pd.Timestamp(start_date_.date()).to_pydatetime()
            #end_date_ = pd.Timestamp(end_date_.date()).to_pydatetime()
            sd = np.datetime64(start_date_.date())
            ed = np.datetime64(end_date_.date())
        else:
            dbname = 'minute_data'
            sd=start_date_
            ed=end_date_
        engine = create_engine(f"{sql_string}{dbname}",echo=False)
        if engine.dialect.has_table(engine.connect(),code_):
            df = pd.read_sql_table(code_,engine)
            engine.dispose()
            df=df.set_index('datetime')
            start = df.index.searchsorted(sd)
            end = df.index.searchsorted(ed)
            if start==end:
               print(f"sdl: load_sql | code:{code_} | specified date ranges not found in sql table")
               return None
            
            print(f"sdl: load_sql | shape:{df.iloc[start:end].shape} | last row: {df.iloc[start:end].index[-1]}")
            return df.iloc[start:end]
            #return df.loc[start_date_,end_date_]
        else:
            engine.dispose()
            return None
        
    @staticmethod
    def sql_need_upd(code_,date_=dt.datetime.today(),period_='D'):
        if period_ =='D':
            dbname = 'daily_data'
        else:
            dbname = 'minute_data'
            date_=dt.datetime.now()
        engine = create_engine(f"{sql_string}{dbname}",echo=False)
        inspection = inspect(engine)
        if code_ in inspection.get_table_names():
            con = engine.connect()
            df = pd.read_sql_table(code_, engine, parse_dates =['datetime'],columns=['datetime'])
            last_date = df.iloc[-1,0]
            engine.dispose()
            #print(last_date)
            #print(date_)
            return last_date < date_
        #else return False  #if table not found
        return True
    @staticmethod
    def load_bbg(code,start_date,end_date,period="D",fld=None,bdp=False):#cy  index has pytz
        try:
            s = re.split('\s+|\.',code)[-1]
            if period=="D" or period=='d':
                if fld is None:
                    print(f'Requesting daily data: {code}:OHLC')
                    df = bw.bdh(code, bbg_dict["flds"][s], start_date, end_date, [], [])
                else:
                    print(f'Requesting daily data: {code}:{fld}')
                    if not bdp:
                        df = bw.bdh(code, fld, start_date, end_date, [], [])
                        df.rename(columns={code:'close_price'},inplace =True)
                    else:
                        df= bw.bdp(code,fld)
                        df.rename(columns={fld:'close_price'},inplace =True)
                        print(f"sdl: load_bbg (bdp mode) | shape:{df.shape} | last row: {df.index[-1]}")
                        return df
            elif period == "M":
                print('Requesting monthly data:{code}')
                df = bw.bdh(code, bbg_dict["flds"][s], start_date, end_date, elements=[("perioditySelection","MONTHLY")])
            else:
                print(f'Requesting {period} intra data : {code}')
                #s = re()
                date_lim = end_date - dt.timedelta(days=140)
                #start_date = end_date - dt.timedelta(days=140)
                #print(f"load_bbg: start: {start_date} end: {end_date} datelim: {date_lim}")
                df = bw.bdbars(tickers_=code, date1=date_lim if date_lim>start_date else start_date, date2=end_date,barsize=1)
                if 'volume' in df.columns and 'numEvents' in df.columns:
                    if np.isnan(df['volume'][0]) or (df['volume'][0:3].values==0).all():
                        df=df.drop(['volume'],axis=1)
                        df.rename(columns={'numEvents':'volume'},inplace=True)
                    else:
                        df=df.drop(['numEvents'],axis=1)
                else:
                    df.rename(columns={'numEvents':'volume'},inplace=True)
            if df.shape[0] > 0:
                df.reset_index(inplace=True)
                df.rename(columns=bbg_dict["column_dict"],inplace=True)
                df.set_index('datetime',inplace=True)
                print(f"sdl: load_bbg | shape:{df.shape} | last row: {df.index[-1]}")
            return df
        except Exception as e:
            print("sdl: load bbg error, returning None")
            print(e)
            raise TypeError("sdl: load bbg error, error returned")
    
    @staticmethod
    def load_wind(code,start_date,end_date,period="D"):#cy
        try:
            w.start()  # 默认命令超时时间为120秒，如需设置超时时间可以加入waitTime参数，例如waitTime=60,即设置命令超时时间为60秒
            w.isconnected()  # 判断WindPy是否已经登录成功
        except Exception:
            print("Pls connect Wind")
            return
        if period=="D":
            try:
                if hasattr(start_date,'strftime'):
                    start_date=start_date.strftime("%Y-%m-%d")
                if hasattr(end_date,'strftime'):
                    end_date=end_date.strftime("%Y-%m-%d")
                df = w.wsd(code, "open,high,low,close,volume", start_date, end_date, usedf=True)
                dfw = pd.DataFrame(df[1]).round(3).reset_index()
                dfw.rename(columns=wind_dict["column_dict"],inplace=True)
                dfw.set_index('datetime',inplace=True)
                dfw.index = pd.to_datetime(dfw.index)
                return dfw
            except Exception as e:
                print("sdl: load wind Error")
                print(e)
                return
    @staticmethod
    def load_csv(csv_fn,csv_path=default_csv_path):  #cy if index is pd datetime index. resampleing easier
        try:
            df = pd.read_csv(csv_path+csv_fn+ ".csv",parse_dates=[0])
            assert type(df.iloc[0,0])==pd.Timestamp
            df = df.dropna()
        except Exception as e:
            print("sdl.load_csv: read csv failed from "+csv_path)
            print(e)
            return
        #change all bbg/wind column names into vnpy column format but not vnpy table format
        df.rename(columns=bbg_dict["column_dict"],inplace=True)
        df.rename(columns=wind_dict["column_dict"],inplace=True)
        df.columns = df.columns.map(lambda x: x.lower())
        colu_set = ['date', 'open', 'high', 'low', 'close','volume',
                   'open_int','interval', 'l' + '.*' + 's'] #dont know what l and s are for
        result_df = pd.DataFrame()
        res_col=[]
        for name in colu_set:
            try:
                y = df.columns.str.contains(name)
                if any(y):
                    result_df[name] = df.loc[:, y].iloc[:, 0]
                    df.drop(df.columns[y],axis=1,inplace=True) #to check
            except Exception as e:
                print("read csv column allocation error")
                print(e)
                return #只是防止CSV不具备某个参数的修正，所以不需要报错，并没有错
            #detect the freq of the file timeseries
        interval = pd.Series(result_df.index).diff().min()
        #remap the names back
        csv_col_mapper = {'date':'datetime','open':'open_price','high':'high_price', 'low':'low_price', 'close':'close_price',
                          'volume:':'volume','open_int':'open_interest','interval':'interval'}
        result_df.rename(columns=csv_col_mapper,inplace=True)
        result_df['datetime'] = pd.to_datetime(result_df['datetime'])
        result_df.set_index('datetime',inplace=True)
        result_df=result_df.tz_localize(None)
        #result_df.columns = colu_set_name
        #result_df['datetime'] = pd.to_datetime(result_df['datetime'])
        return result_df        
    
    
    
    
    
    @staticmethod
    def load_sql1(dataset, number, start_date, end_date, engine, period):#yh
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
    def load_sql_vnpy(dataset, number, start_date, end_date, engine, period):#yh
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
    def load_csv_vnpy(self, number, name):  #yh 这个逻辑不太对
        """
        判断是否需要读CSV，并读取CSV
        """
        if name == "Y":
            set = self.Y
        if name == "X":
            set = self.X
        df = pd.read_csv(set['name'][number] + ".csv")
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

  