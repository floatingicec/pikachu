# -*- coding: utf-8 -*-
"""
Created on Sun Nov 21 22:33:05 2021

@author: carso
"""
import QuantLib as ql
import datetime as dt
import pandas as pd

class ql_opt:
    #%%
    def create_american_process(valuation_date, rf_rate, spot, ivol):
    
        #set calendar & day count
        calendar = ql.UnitedStates()
        day_counter = ql.ActualActual()
        
        #set evaluation date
        ql.Settings.instance().evaluation_date = valuation_date    
        
        #set rate & vol curves
        rate_ts = ql.FlatForward(valuation_date, ql.QuoteHandle(rf_rate), 
                             day_counter)
        
        vol_ts = ql.BlackConstantVol(valuation_date, calendar, 
                                 ql.QuoteHandle(ivol), day_counter)  
        #create process
        process = ql.BlackScholesProcess(ql.QuoteHandle(spot),
                                     ql.YieldTermStructureHandle(rate_ts),
                                     ql.BlackVolTermStructureHandle(vol_ts))
        return process
    
    
    def create_bs_process():
        initialValue = ql.QuoteHandle(ql.SimpleQuote(100))
        sigma = 0.2
        today = ql.Date().todaysDate()
        riskFreeTS = ql.YieldTermStructureHandle(ql.FlatForward(today, 0.0010, ql.Actual365Fixed()))
        volTS = ql.BlackVolTermStructureHandle(ql.BlackConstantVol(today, ql.NullCalendar(), sigma, ql.Actual365Fixed()))
        process = ql.BlackScholesProcess(initialValue, riskFreeTS, volTS)
        return process
    
    def bs_engine(rf_rate,spot,vol):
        today = ql.Date().todaysDate()
        riskFreeTS = ql.YieldTermStructureHandle(ql.FlatForward(today, 0.0010, ql.Actual365Fixed()))
        dividendTS = ql.YieldTermStructureHandle(ql.FlatForward(today, 0.01, ql.Actual365Fixed()))
        volatility = ql.BlackVolTermStructureHandle(ql.BlackConstantVol(today, ql.NullCalendar(), vol, ql.Actual365Fixed()))
        initialValue = ql.QuoteHandle(ql.SimpleQuote(spot))
        process = ql.BlackScholesMertonProcess(initialValue, dividendTS, riskFreeTS, volatility)
        
        tGrid, xGrid = 2000, 200
        engine = ql.FdBlackScholesVanillaEngine(process, tGrid, xGrid)
        return engine
    
    

    
    @staticmethod
    def van_opt(spot_,strike_,exp_date_,val_date_,call_or_put_,rf_rate_,vol_):
        if 'call' in call_or_put_.lower():
            option_type = ql.Option.Call 
        elif 'put' in call_or_put_.lower():
            option_type = ql.Option.Put 
        else:
            raise ValueError("The call_or_put value must be call or put.")        
            return None
        
        today = ql.Date().todaysDate()
        
        if type(exp_date_)==str:
            exp_date_=pd.to_datetime(exp_date_)
        if hasattr(exp_date_,'strftime'):
            exp_date=ql.Date().from_date(exp_date_)
        if type(val_date_)==str:
            val_date_=pd.to_datetime(val_date_)
        if hasattr(val_date_,'strftime'):
            val_date=ql.Date().from_date(val_date_)    
            
        payoff = ql.PlainVanillaPayoff(option_type,strike_)    
        binaryPayoff = ql.CashOrNothingPayoff(option_type,strike_,1)
        europeanExercise = ql.EuropeanExercise(exp_date)
        europeanOption = ql.VanillaOption(payoff, europeanExercise)
        
        
        riskFreeTS=ql.YieldTermStructureHandle(ql.FlatForward(today,rf_rate_,ql.Actual365Fixed()))
        volTS = ql.BlackVolTermStructureHandle(ql.BlackConstantVol(today, ql.NullCalendar(), vol_, ql.Actual365Fixed()))
        process = ql.BlackScholesProcess(ql.QuoteHandle(ql.SimpleQuote(spot_)),riskFreeTS, volTS)
        engine = ql.AnalyticEuropeanEngine(process)
        europeanOption.setPricingEngine(engine)
        return europeanOption
    
    #%%

