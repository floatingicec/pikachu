"""
数据储存模块
"""

import warnings
warnings.filterwarnings('ignore')
import pandas as pd
import numpy as np
import seaborn as sns
sns.set()
pd.set_option('display.max_columns', None)



np.set_printoptions(threshold=np.inf)

from WindPy import w
w.start()  # 默认命令超时时间为120秒，如需设置超时时间可以加入waitTime参数，例如waitTime=60,即设置命令超时时间为60秒
w.isconnected()  # 判断WindPy是否已经登录成功

class c_da_download:

    def __init__(self):
        """
        中层板块4：model_download_data.py 数据下载模块
        """
    @staticmethod
    def form_wind_to_sql(engine, start_date, end_date, market_name):
        """
        数据存储1.1从WIND获取需要下载的数据集合并且下载
        """
        all_a = w.wset("SectorConstituent", date=end_date, sector=market_name)   #从wind中获取市场标的合集
        all_Code = (list(pd.Series(all_a.Data[1])))  # 获取的是列表数据
        [c_da_download.save_from_wind(engine, start_date, end_date, name) for name in all_Code[200:]]

    @staticmethod
    def form_wind_to_sql_minute(engine,start_date,end_date,name):
        """
        数据存储1.1从WIND获取需要下载的数据集合并且下载 分钟级别
        """
        stock_data = w.wsi(name, "close,open,volume,high,low",  "2015-01-18 09:00:00", end_date, "", usedf=True)
        row_stock_set = pd.DataFrame(stock_data[1])
        print(row_stock_set)
        row_stock_set = row_stock_set.round(3)
        row_stock_set = row_stock_set.reset_index()
        row_stock_set['interval'] = "1m"
        row_stock_set['symbol'] = name.split(".")[0]
        row_stock_set['exchange'] = name.split(".")[1]
        row_stock_set['open_interest'] = 0
        row_stock_set = row_stock_set.rename(columns={"close": "close_price", "open": "open_price",
                                                      "high": "high_price", "low": "low_price", "volume": "volume",
                                                      "index": "datetime"})
        row_stock_set = row_stock_set[['symbol', 'exchange', 'datetime', 'interval', 'volume',
                                      'open_interest', 'open_price', 'high_price', 'low_price', 'close_price']]
        row_stock_set.to_sql(name=name, con=engine, if_exists='append', index=False)
        print(name + " hase been input")
        
    @staticmethod
    def index_form_wind_to_sql(engine, start_date, end_date, name):
        """
        数据存储1.2存入index数据到SQL
        """
        c_da_download.save_from_wind(engine, start_date, end_date, name)

    @staticmethod
    def save_from_wind(engine, start_date, end_date, name):
        """"
        数据存储1.3存储每一个标的
        """
        stock_data = w.wsd(name, "close,open,volume,high,low", start_date, end_date, usedf=True)
        row_stock_set = pd.DataFrame(stock_data[1])
        row_stock_set = row_stock_set.round(3)
        row_stock_set = row_stock_set.reset_index()
        row_stock_set['interval'] = "d"
        row_stock_set['symbol'] = name.split(".")[0]
        row_stock_set['exchange'] = name.split(".")[1]
        row_stock_set['open_interest'] = 0
        row_stock_set = row_stock_set.rename(columns={"CLOSE": "close_price", "OPEN": "open_price",
                                                      "HIGH": "high_price", "LOW": "low_price", "VOLUME": "volume",
                                                      "index": "datetime"})
        row_stock_set = row_stock_set[['symbol', 'exchange', 'datetime', 'interval', 'volume',
                                      'open_interest', 'open_price', 'high_price', 'low_price', 'close_price']]
        row_stock_set.to_sql(name=name, con=engine, if_exists='append', index=False)
        print(name + " hase been input")
