# -*- coding: utf-8 -*-
"""
Created on Sun Jan  7 02:04:18 2024

@author: carso
"""
import QuantLib as ql
import datetime

calculation_date = ql.Date().todaysDate() #ql.Date(6, 1, 2024)

ql.Settings.instance().evaluationDate = calculation_date
yts = ql.RelinkableYieldTermStructureHandle()

index_for_curve_s490 = ql.OvernightIndex("USD Overnight Index", 0, ql.USDCurrency(), ql.UnitedStates(ql.UnitedStates.Settlement), ql.Actual360(),yts)

swaps = {
    ql.Period("1W"): 0.050881,
    ql.Period("2W"): 0.050907,
    ql.Period("3W"): 0.050901,
    ql.Period("1M"): 0.050985,
    ql.Period("2M"): 0.05155,
    ql.Period("3M"): 0.05202,
    ql.Period("4M"): 0.052316,
    ql.Period("5M"): 0.052405,
    ql.Period("6M"): 0.052419,
    ql.Period("7M"): 0.052346,
    ql.Period("8M"): 0.052213,
    ql.Period("9M"): 0.052052,
    ql.Period("10M"): 0.051765,
    ql.Period("11M"): 0.051434,
    ql.Period("12M"): 0.051021,
    ql.Period("18M"): 0.047224,
    ql.Period("2Y"): 0.044145,
    ql.Period("3Y"): 0.03992,
    ql.Period("4Y"): 0.037565,
    ql.Period("5Y"): 0.036239,
    ql.Period("6Y"): 0.035464,
    ql.Period("7Y"): 0.034974,
    ql.Period("8Y"): 0.034677,
    ql.Period("9Y"): 0.034518,
    ql.Period("10Y"): 0.03442,
    ql.Period("12Y"): 0.034378,
    ql.Period("15Y"): 0.03437,
    ql.Period("20Y"): 0.033933,
    ql.Period("25Y"): 0.032933,
    ql.Period("30Y"): 0.031949,
    ql.Period("40Y"): 0.029842,
    ql.Period("50Y"): 0.02773,
}


rate_helpers = []

for tenor, rate in swaps.items():
    helper = ql.OISRateHelper(2, tenor, ql.QuoteHandle(ql.SimpleQuote(rate)), index_for_curve_s490)
    rate_helpers.append(helper)# rates helper now a list of ql.OIShelper

curve = ql.PiecewiseFlatForward(calculation_date, rate_helpers, ql.Actual360())
yts.linkTo(curve)

spread = 65/10000
#spread = 0

settlementDays = 2
faceValue = 100
compounding = ql.Compounded
pricingDate = calculation_date + ql.Period(f"{settlementDays}D")
issueDate = ql.Date(4, 11, 2021)
maturityDate = ql.Date(4, 11, 2026)
tenor = ql.Period("3M")
calendar = ql.UnitedStates(ql.UnitedStates.GovernmentBond)
day_count = ql.Actual360()
coupon_rate = 0.05729695699595476


schedule = ql.Schedule( pricingDate,
                        maturityDate,
                        tenor,
                        calendar,
                        ql.Unadjusted,
                        ql.Unadjusted,
                        ql.DateGeneration.Backward,
                        True)

flat_forward = ql.FlatForward(2,
                    calendar,
                    coupon_rate,
                    ql.Thirty360(ql.Thirty360.USA),
                    compounding)

                    

discounting_term_structure = ql.RelinkableYieldTermStructureHandle(curve)
index_term_structure = ql.RelinkableYieldTermStructureHandle(flat_forward)

SOFRindex = ql.OvernightIndex("SOFR", 1, ql.USDCurrency(), calendar, day_count, discounting_term_structure)


#index = index_for_curve_s490.clone(yts)

bond = ql.FloatingRateBond(2,faceValue, schedule, SOFRindex, day_count,spreads=[spread])

#display bond cashflows start date and end date
for i, cashflow in enumerate(bond.cashflows()):
    d = cashflow.date()
    try:
        result = SOFRindex.fixing(d, True)
        print(f"Accrual Start {d} : {round(result*100,2)}")
    except Exception as e:
        print(f" {d} No Data")
    #print(f"Coupon for {d} is {round(cashflow.amount(),2)}")

pricing_engine = ql.DiscountingBondEngine(discounting_term_structure)
bond.setPricingEngine(pricing_engine) 
print(f"My Calculated Price is {bond.cleanPrice()} and the bloomberg price is 99.13")