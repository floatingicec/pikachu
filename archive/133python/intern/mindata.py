# -*- coding: utf-8 -*-
"""
Created on Sat Jan 22 20:44:30 2022

@author: carso
"""

from WindPy import w
import datetime as dt


w.start()
w.isconnected()

codes = "HSIF.HK"
#codes = "600519.SH"


fields = "last"
#fields = "open,high,low,close"

time_end = dt.datetime.now()
time_start = time_end - dt.timedelta(days=10)


options = "Barsize=1,Fill = Blank"


error,data = w.wsi(codes,fields,time_start,time_end,options,usedf=True)
