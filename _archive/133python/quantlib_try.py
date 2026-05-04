# -*- coding: utf-8 -*-
"""
Created on Fri Jul 17 23:50:50 2020

@author: carso
"""

import QuantLib as ql
import matplotlib.pyplot as plt

#option data
spot = 7.1650
strike = 7.1050
vol=5.0
maturity_date= ql.Date(15,9,2024)
calculation_date = ql.Date().todaysDate()
r1 = 5.33
rf = 2.00
option_type = ql.Option.Put

day_count=ql.Actual365Fixed()
calendar=ql.UnitedStates(0)

#constructing option
payoff = ql.PlainVanillaPayoff(option_type, strike)
europeanExercise = ql.EuropeanExercise(maturity_date)
europeanOption = ql.VanillaOption(payoff, europeanExercise)

#generalizaed BS process

initialValue= ql.QuoteHandle(ql.SimpleQuote(spot))
sigma = 0.2


riskFreeTS = ql.YieldTermStructureHandle(ql.FlatForward(calculation_date,0.05,ql.Actual365Fixed()))        
dividendTS = ql.YieldTermStructureHandle(ql.FlatForward(calculation_date, 0.01, ql.Actual365Fixed()))
volTS = ql.BlackVolTermStructureHandle(ql.BlackConstantVol(calculation_date, ql.NullCalendar(), vol, ql.Actual365Fixed()))
process = ql.GeneralizedBlackScholesProcess(initialValue, dividendTS, riskFreeTS, volTS)

#calculations
europeanOption.setPricingEngine(ql.AnalyticEuropeanEngine(process))
bs_price=europeanOption.NPV()




