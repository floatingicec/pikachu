from datetime import datetime
import os
from sqlalchemy import create_engine, VARCHAR, TIMESTAMP
import pandas as pd
import warnings
warnings.filterwarnings('ignore')
from model_engine import data_analysis as DS
from model_base import (
    global_index
)

class data_saving:

    def __init__(self):
        """
        参数初始化，请将该脚本有可能改动的参数，全部放在该初始化列表里，以方便修改
        """
        self.start_date = datetime(2020, 12, 30)
        self.end_date = datetime.today()

        # date=datetime.now()
        # self.start_date = date - dt.timedelta(days=30)  # 更新上个月到今天，可自行调整N天前的数据下载
        # self.end_date = date - dt.timedelta(days=0)
        # self.start_date = dt.datetime.strptime(str(self.start_date), '%Y-%m-%d')

        self.engine = create_engine('mysql://yihang:Mariasql!23@nassgcy.synology.me:9000/yihang')

    def data_A_share(self):
        DS.form_wind_to_sql(self.engine, self.start_date, self.end_date, u"全部A股","Ashare_price")

    def data_hk_share(self):
        DS.form_wind_to_sql(self.engine, self.start_date, self.end_date, u"全部港股","HKshare_price")

    def data_us_share(self):
        DS.form_wind_to_sql(self.engine, self.start_date, self.end_date, u"NYSE全部股票","USshare_price")

    def global_index_data(self):
        for name in global_index:
            DS.index_form_wind_to_sql(self.engine,self.start_date, self.end_date,name,"Index_price" )

    def global_index_future(self):
        for name in global_index:
            DS.index_form_wind_to_sql(self.engine,self.start_date, self.end_date,name,"Index_price" )

if __name__ == "__main__":
    data_saving = data_saving()  # 实例化该类  Update_method="Incremental_Updates"
    #data_saving.data_A_share()   #A股股票数据
    #data_saving.data_hk_share()  #HK股股票数据
    data_saving.data_us_share()  #US股股票数据
    #data_saving.global_index_data()  #全球重要Index数据
    #data_saving.global_index_future()  #全球重要Index数据

    print("data saving finished")