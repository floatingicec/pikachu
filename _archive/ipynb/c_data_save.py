from datetime import datetime
import os
from sqlalchemy import create_engine, VARCHAR, TIMESTAMP
import pandas as pd
import warnings
warnings.filterwarnings('ignore')
from p_download import c_da_download
from cfg_base import (
    global_index,
    future_index
)

class c_data_save:

    def __init__(self):
        """
        参数初始化，请将该脚本有可能改动的参数，全部放在该初始化列表里，以方便修改
        """
        self.start_date = datetime(2010, 1, 1)    #开始时间：(2010, 1, 1)
        self.end_date = datetime.today()
        self.table_name = ["HK_share", "US_share", "Index_price", "A_share", "FX_price", ]
        # date=datetime.now()
        # self.start_date = date - dt.timedelta(days=30)  # 更新上个月到今天，可自行调整N天前的数据下载
        # self.end_date = date - dt.timedelta(days=0)
        # self.start_date = dt.datetime.strptime(str(self.start_date), '%Y-%m-%d')


    def data_A_share(self):
        #A股数据
        engine = create_engine('mysql://yihang:Mariasql!23@nassgcy.synology.me:9000/A_share')
        c_da_download.form_wind_to_sql(engine, self.start_date, self.end_date, u"全部A股")
        engine.dispose()

    def data_hk_share(self):
        #港股数据
        engine = create_engine('mysql://yihang:Mariasql!23@nassgcy.synology.me:9000/HK_share')
        c_da_download.form_wind_to_sql(engine, self.start_date, self.end_date, u"全部港股")
        engine.dispose()

    def data_us_share(self):
        #美股数据
        engine = create_engine('mysql://yihang:Mariasql!23@nassgcy.synology.me:9000/US_share')
        c_da_download.form_wind_to_sql(engine, self.start_date, self.end_date, u"NYSE全部股票")
        engine.dispose()

    def global_index_data(self):
        #指数数据
        engine = create_engine('mysql://yihang:Mariasql!23@nassgcy.synology.me:9000/Index_price')
        [c_da_download.index_form_wind_to_sql(engine,self.start_date, self.end_date,name ) for name in future_index]
        #指数期货数据
        [c_da_download.index_form_wind_to_sql(engine,self.start_date, self.end_date,name ) for name in global_index]
        engine.dispose()

    def duplicate_delete(self):
        #操作数据库删除其中重复的部分
        """
        输入： 要求格式
        输出：
        功能：
        """
        for database_name in self.table_name:
            cursor = create_engine('mysql://yihang:Mariasql!23@nassgcy.synology.me:9000/%s' %database_name)
            table_list = pd.read_sql("SHOW TABLES", cursor)
            for table_name in table_list.iloc[:, 0]:
                # 执行SQL语句 创建一个用于储存的表
                # cursor.execute("CREATE TABLE TS_measure (time date,`CLOSE` double, `OPEN` double,VOLUME double,AMT double,TURN double,HIGH double,LOW double,symbol TEXT);")
                symbol_list = pd.read_sql("SELECT Distinct `symbol` FROM `%s`;"  %table_name, cursor)
                for symbol_name in symbol_list['symbol']:
                    symbol_df = pd.read_sql("SELECT * FROM `%s` where symbol = \'%s\';"  %(table_name, symbol_name), cursor)
                    symbol_df_dup = symbol_df[symbol_df.duplicated('datetime')]
                    symbol_df_dup = symbol_df_dup.drop_duplicates()
                    for i in range(len(symbol_df_dup)):
                        time = symbol_df_dup.iloc[i, 2]
                        cursor.execute("DELETE FROM `%s` where datetime = \'%s\' and symbol = \'%s\';" %(table_name, time, symbol_name))
                    symbol_df_dup.to_sql(name=table_name, con=cursor, if_exists='append', index=False)
                    print("delete from %s where symbol = %s has been finished;" %(table_name, symbol_name))
            cursor.dispose()

    def minute_data(self):
        #分钟数据
        engine = create_engine('mysql://yihang:Mariasql!23@nassgcy.synology.me:9000/minute_price')
        [c_da_download.form_wind_to_sql_minute(engine, self.start_date, self.end_date, name) for name in ["HSI.HI", "CNH.WI"]]
        engine.dispose()

if __name__ == "__main__":
    data_saving = c_data_save()  # 实例化该类  Update_method="Incremental_Updates"
    # data_saving.data_A_share()   #A股股票数据
    # data_saving.data_hk_share()  #HK股股票数据
    # data_saving.data_us_share()  #US股股票数据
    # data_saving.global_index_data()  #全球重要Index数据
    # data_saving.duplicate_delete()  #删除重复部分
    data_saving.minute_data()  #下载分钟数据

    print("finish")