
"""Legacy cash-flow ledger retained only for backward compatibility.

Deprecated: new multi-leg and base-currency backtests should use
``src.backtest.accounting.AccountingLedger`` instead of ``CashFlowLedger``.
"""

import datetime as dt
import QuantLib as ql

class CashFlow:
    def __init__(self, date: dt.date, amount: float, cf_type: str):
        self.date = date
        self.amount = amount
        self.cf_type = cf_type

class CashFlowLedger:
    """Deprecated QuantLib cash-flow helper; prefer ``src.backtest.accounting.AccountingLedger``."""
    def __init__(self, currency: str):
        self.currency = currency
        self.flows = []

    def add_flow(self, date: dt.date, amount: float, cf_type: str):
        self.flows.append(CashFlow(date, amount, cf_type))

    def calculate_npv(self, valuation_date: dt.date, discount_curve: ql.YieldTermStructureHandle) -> float:
        total_npv = 0.0
        ql_val_date = ql.Date(valuation_date.day, valuation_date.month, valuation_date.year)
        
        for flow in self.flows:
            if flow.date >= valuation_date:
                ql_cf_date = ql.Date(flow.date.day, flow.date.month, flow.date.year)
                # Ensure discount curve is correctly used with QuantLib dates
                df = discount_curve.discount(ql_cf_date)
                total_npv += flow.amount * df
        return total_npv
