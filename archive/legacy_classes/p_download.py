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

# WindPy import with error handling
try:
    from WindPy import w
    WIND_AVAILABLE = True
except ImportError:
    WIND_AVAILABLE = False
    w = None


def connect_wind():
    """Connect to WindPy API with error handling."""
    if not WIND_AVAILABLE:
        raise ImportError("WindPy is not installed. Please install it with: pip install WindPy")

    try:
        w.start()
        if w.isconnected():
            print("WindPy connected successfully")
            return True
        else:
            print("Warning: WindPy connection status unclear")
            return False
    except Exception as e:
        print(f"Failed to connect to WindPy: {e}")
        return False


# Try to connect at module load if available
if WIND_AVAILABLE:
    connect_wind()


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
        if not WIND_AVAILABLE:
            print("Error: WindPy is not available")
            return

        try:
            all_a = w.wset("SectorConstituent", date=end_date, sector=market_name)
            all_Code = list(pd.Series(all_a.Data[1]))
            # TODO: Remove hardcoded slice [200:] - why skip first 200?
            for name in all_Code[200:]:
                try:
                    c_da_download.save_from_wind(engine, start_date, end_date, name)
                except Exception as e:
                    print(f"Error saving {name}: {e}")
                    continue
        except Exception as e:
            print(f"Error fetching sector constituents: {e}")

    @staticmethod
    def form_wind_to_sql_minute(engine, start_date, end_date, name):
        """
        数据存储1.1从WIND获取需要下载的数据集合并且下载 分钟级别
        """
        if not WIND_AVAILABLE:
            print("Error: WindPy is not available")
            return

        try:
            stock_data = w.wsi(name, "close,open,volume,high,low", "2015-01-18 09:00:00", end_date, "", usedf=True)
            row_stock_set = pd.DataFrame(stock_data[1])
            print(row_stock_set)
            row_stock_set = row_stock_set.round(3)
            row_stock_set = row_stock_set.reset_index()
            row_stock_set['interval'] = "1m"
            row_stock_set['symbol'] = name.split(".")[0]
            row_stock_set['exchange'] = name.split(".")[1]
            row_stock_set['open_interest'] = 0

            # Use case-insensitive column mapping
            rename_dict = {col.lower(): new_col for col, new_col in {
                "close": "close_price", "open": "open_price",
                "high": "high_price", "low": "low_price",
                "volume": "volume", "index": "datetime"
            }.items()}
            row_stock_set = row_stock_set.rename(columns=rename_dict)

            row_stock_set = row_stock_set[['symbol', 'exchange', 'datetime', 'interval', 'volume',
                                          'open_interest', 'open_price', 'high_price', 'low_price', 'close_price']]
            row_stock_set.to_sql(name=name, con=engine, if_exists='append', index=False)
            print(f"{name} has been input")
        except Exception as e:
            print(f"Error downloading minute data for {name}: {e}")

    @staticmethod
    def index_form_wind_to_sql(engine, start_date, end_date, name):
        """
        数据存储1.2存入index数据到SQL
        """
        c_da_download.save_from_wind(engine, start_date, end_date, name)

    @staticmethod
    def save_from_wind(engine, start_date, end_date, name):
        """
        数据存储1.3存储每一个标的
        """
        if not WIND_AVAILABLE:
            print("Error: WindPy is not available")
            return

        try:
            stock_data = w.wsd(name, "close,open,volume,high,low", start_date, end_date, usedf=True)
            row_stock_set = pd.DataFrame(stock_data[1])
            row_stock_set = row_stock_set.round(3)
            row_stock_set = row_stock_set.reset_index()
            row_stock_set['interval'] = "d"
            row_stock_set['symbol'] = name.split(".")[0]
            row_stock_set['exchange'] = name.split(".")[1]
            row_stock_set['open_interest'] = 0

            # Use case-insensitive column mapping to handle both upper and lowercase
            rename_dict = {col.lower(): new_col for col, new_col in {
                "CLOSE": "close_price", "OPEN": "open_price",
                "HIGH": "high_price", "LOW": "low_price",
                "VOLUME": "volume", "index": "datetime"
            }.items()}
            row_stock_set = row_stock_set.rename(columns=rename_dict)

            row_stock_set = row_stock_set[['symbol', 'exchange', 'datetime', 'interval', 'volume',
                                          'open_interest', 'open_price', 'high_price', 'low_price', 'close_price']]
            row_stock_set.to_sql(name=name, con=engine, if_exists='append', index=False)
            print(f"{name} has been input")
        except Exception as e:
            print(f"Error downloading {name}: {e}")
