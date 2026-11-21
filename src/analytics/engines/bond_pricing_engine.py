import QuantLib as ql
import pandas as pd
import numpy as np
import plotly.graph_objects as go
from src.analytics.engines.base_ql_engine import BaseQuantLibEngine
import logging

logger = logging.getLogger(__name__)

class BondPricingEngine(BaseQuantLibEngine):
    """
    Stateful QuantLib engine for pricing fixed-rate bonds.
    Validates required inputs before allowing price computation.
    """
    
    @property
    def required_fields(self):
        return [
            'face_value', 'issue_date', 'maturity_date', 
            'coupon_rate', 'coupon_frequency', 'yield_to_maturity', 'settlement_date'
        ]
        
    def _to_ql_date(self, d) -> ql.Date:
        if isinstance(d, str):
            d = pd.to_datetime(d).date()
        elif hasattr(d, 'to_pydatetime'):
            d = d.to_pydatetime().date()
        return ql.Date(d.day, d.month, d.year)
        
    def price(self) -> dict:
        self._validate_ready()
        
        # 1. Extract parameters
        face_value = float(self.get_data('face_value'))
        issue_date = self._to_ql_date(self.get_data('issue_date'))
        mat_date = self._to_ql_date(self.get_data('maturity_date'))
        settle_date = self._to_ql_date(self.get_data('settlement_date'))
        coupon_rate = float(self.get_data('coupon_rate'))
        ytm = float(self.get_data('yield_to_maturity'))
        
        freq_str = str(self.get_data('coupon_frequency')).lower()
        freq_map = {
            'annual': ql.Annual,
            'semiannual': ql.Semiannual,
            'quarterly': ql.Quarterly,
            'monthly': ql.Monthly
        }
        frequency = freq_map.get(freq_str, ql.Semiannual)
        
        # 2. Setup QuantLib Environment
        if coupon_rate > 0.50:
            coupon_rate /= 100.0
        if ytm > 0.50:
            ytm /= 100.0
        if mat_date <= settle_date:
            return {'success': False, 'msg': f'Maturity date ({mat_date}) must be after settlement date ({settle_date}).'}
        if issue_date >= mat_date:
            issue_date = settle_date - ql.Period(1, ql.Years)

        ql.Settings.instance().evaluationDate = settle_date
        calendar = ql.UnitedStates(ql.UnitedStates.GovernmentBond)
        day_count = ql.ActualActual(ql.ActualActual.ISMA)
        business_convention = ql.Unadjusted
        date_generation = ql.DateGeneration.Backward
        month_end = False

        # 3. Construct Bond Schedule
        schedule = ql.Schedule(issue_date, mat_date, ql.Period(frequency), calendar,
                               business_convention, business_convention,
                               date_generation, month_end)

        # 4. Construct Bond
        coupons = [coupon_rate]
        settlement_days = 0
        bond = ql.FixedRateBond(settlement_days, face_value, schedule, coupons, day_count)

        # 5. Pricing Engine — anchor curve on min(settle_date, bond.settlementDate()) to prevent negative time
        bond_settle = bond.settlementDate()
        curve_ref_date = settle_date if settle_date <= bond_settle else bond_settle
        flat_forward = ql.FlatForward(curve_ref_date, ytm, day_count, ql.Compounded, frequency)
        engine = ql.DiscountingBondEngine(ql.YieldTermStructureHandle(flat_forward))
        bond.setPricingEngine(engine)

        # 6. Extract Results
        try:
            clean_price = bond.cleanPrice()
            dirty_price = bond.dirtyPrice()
            accrued = bond.accruedAmount()

            # Risk metrics
            compounding = ql.Compounded
            yld_rate = ql.InterestRate(ytm, day_count, compounding, frequency)
            duration = ql.BondFunctions.duration(bond, yld_rate, ql.Duration.Macaulay)
            mod_duration = ql.BondFunctions.duration(bond, yld_rate, ql.Duration.Modified)
            convexity = ql.BondFunctions.convexity(bond, yld_rate)
            dv01 = dirty_price * mod_duration * 0.0001

            # Cashflows for charting
            cfs = []
            for cf in bond.cashflows():
                if cf.date() > settle_date:
                    cfs.append({
                        'Date': cf.date().to_date(),
                        'Amount': cf.amount()
                    })
            df_cf = pd.DataFrame(cfs)

            fig = None
            if not df_cf.empty:
                fig = go.Figure(go.Bar(x=df_cf['Date'], y=df_cf['Amount'], marker_color="#f7971e"))
                fig.update_layout(title="Future Cashflow Schedule",
                                  xaxis_title="Date", yaxis_title="Amount",
                                  template="plotly_dark", height=300)

            return {
                'success': True,
                'clean_price': clean_price,
                'dirty_price': dirty_price,
                'accrued_interest': accrued,
                'risk_metrics': {
                    'macaulay_duration': duration,
                    'modified_duration': mod_duration,
                    'convexity': convexity,
                    'dv01': dv01,
                },
                'cashflows': df_cf,
                'fig_cashflows': fig
            }
        except Exception as e:
            logger.error(f"[BondPricingEngine] Pricing failed: {e}")
            return {'success': False, 'msg': str(e)}
