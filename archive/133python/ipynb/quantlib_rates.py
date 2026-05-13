# -*- coding: utf-8 -*-
"""
Created on Fri Jul 17 23:50:50 2020

@author: carso
"""

import QuantLib as ql
import datetime as dt
import qldate
import matplotlib.pyplot as plt
import pandas as pd
import numpy as np
import api_bloomberg_legacy as bw
import pdblp


date = ql.Date(30,11,2023)
us_calendar = ql.UnitedStates(0)

period = ql.Period(60,ql.Days)

date1 = date + period
#bbg

con = pdblp.BCon(debug=False, port=8194, timeout=5000)
con.start()
dates = ["20231004"]
curve42= con.bulkref_hist("YCSW0042 Index",["CURVE_TENOR_RATES"],dates,date_field="CURVE_DATE")
curve = curve42.pivot(index='position',columns='name',values='value')

curve = curve[curve.columns[[-2,-1,-3]]]
#c_col= curve.columns.values
#curve = curve[[c_col[-2],c_col[-1],c_col[-3]]]
con.stop()

curve1=bw.bdp(curve['Tenor Ticker'],['SW_EFF_DT','Maturity'],'').dropna().iloc[:,0:2].sort_values(['Maturity'])
curve = curve.set_index('Tenor Ticker')
curve.index.name = 'ticker'
curve= pd.concat([curve,curve1],axis=1)
curvefed = bw.bdp(['USSOFED1 CURNCY','USSOFED2 CURNCY','USSOFED3 CURNCY','USSOFED4 CURNCY','USSOFED5 CURNCY','USSOFED6 CURNCY'],['SW_EFF_DT','Maturity','LAST_PRICE'],[])
curvefed = curvefed.rename(columns={"LAST_PRICE":"Mid Yield"})
curve_ult = pd.concat([curve,curvefed],axis=0)
curve_ult.iloc[0,3] = dt.date.today()+ dt.timedelta(days=0)
curve_ult.iloc[0,2] = dt.date.today()+ dt.timedelta(days=1)
#option data

#generate schedule
effective_date = ql.Date(1,1,2017)
termination_date = ql.Date(1,1,2020)
tenor = ql.Period(ql.Monthly)
calendar = ql.UnitedStates()
business_convention=ql.Following    
termination_business_convention = ql.Following
date_generation = ql.DateGeneration.Forward
end_of_month = False
schedule = ql.Schedule(effective_date, termination_date,tenor,calendar,business_convention,termination_business_convention,date_generation,end_of_month)

#pd.DataFrame({'date': list(schedule)})

#constructing curve
tdd,tdm,tdy = [dt.datetime.today().day,dt.datetime.today().month,dt.datetime.today().year]
today_ = ql.Date(tdd,tdm,tdy)
enddate_ = ql.Date(tdd,tdm,tdy+10)
ois = ql.Eonia()

helpers= [
    ql.DepositRateHelper(ql.QuoteHandle(ql.SimpleQuote(rate/100)),
                          ql.Period(1,ql.Days),fixingDays,ql.TARGET(),ql.Following,False,ql.Actual360())
    for rate, fixingDays in [(curve_ult.iloc[0,1],0),(curve_ult.iloc[0,1],1)]
    ]

""""
    helpers += [
    ql.DatedOISRateHelper(start_date, end_date,
                          ql.QuoteHandle(ql.SimpleQuote(rate/100)),ois)
    for rate , start_date , end_date in 
            zip(list(curve_ult['Mid Yield']),list(curve_ult['SW_EFF_DT']),list(curve_ult['Maturity']))
            
    ]
    """
ois1 = ql.PiecewiseLogCubicDiscount(0,ql.TARGET(),helpers,ql.Actual365Fixed())
ois1.enableExtrapolition()

today = ois1.refereceDate()
enddate = today + ql.Period(2,ql.Years)
