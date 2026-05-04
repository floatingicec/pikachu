# -*- coding: utf-8 -*-
"""
Created on Sun Oct  4 13:29:23 2020

@author: carso
"""
import QuantLib as ql
import datetime as dt
def qldate(dt_: dt.datetime):
    result = ql.Date(dt_.day,dt_.month,dt_.year)
    return result