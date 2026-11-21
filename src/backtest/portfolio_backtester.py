import os
import math
import datetime as dt
import csv
import logging

logger = logging.getLogger(__name__)

import QuantLib as ql
import pandas as pd

from src.data import dao, unified_dao
from src.data.access.types import AccessPolicy
from src.backtest.ledger import CashFlowLedger

class PortfolioBacktester:
    """
    Unified Backtesting Engine for Multi-Asset Portfolios.
    Supports:
    - FX Outrights (spot move, curve shift, carry & slide)
    - Interest Rate Swaps (curve shift, rolldown/slide, carry/time decay)
    - Futures (spot move, rate move/basis, time decay)
    - Options (delta, gamma, vega, theta, rho, residual)
    
    Data Access:
    - In-Memory Cache: Loads whole history for requested tickers once, avoiding network roundtrips.
    - L3/L4 fallback: Lazy-loads DataHub dynamically if ticker is not in local cache.
    """
    
    def __init__(
        self,
        start_date: dt.date,
        end_date: dt.date,
        *,
        data_access=dao,
        data_context=None,
        default_slippage_bps: float = 0.0,
        default_bid_ask_bps: float = 0.0,
        unified_access=unified_dao,
    ):
        self.start_date = start_date
        self.end_date = end_date
        self._dao = data_access
        self._unified_dao = unified_access if unified_access is not None else data_access
        if hasattr(data_access, "market"):
            self._unified_dao = data_access
        self.data_context = data_context
        self.default_slippage_bps = default_slippage_bps
        self.default_bid_ask_bps = default_bid_ask_bps
        self.data_snapshot_ids = {}
        self.trades = []
        self.results = {}
        self.data_cache = {}  # {ticker: {date: price}}
        self.daily_curves = {}  # {(date, s2_ticker, s10_ticker): curve_handle}

    def add_trade(self, trade_id: str, trade_type: str, specs: dict):
        specs = dict(specs)
        specs['trade_id'] = trade_id
        specs['trade_type'] = trade_type
        t_type = trade_type.lower()
        if 'entry_date' not in specs:
            specs['entry_date'] = self.start_date
        else:
            from src.backtest.engine import align_business_date
            aligned_date, rolled = align_business_date(specs['entry_date'])
            if rolled:
                specs['entry_date'] = aligned_date
                specs['calendar_rolled'] = True
        if 'expiry' not in specs and 'expiry_date' in specs:
            specs['expiry'] = specs['expiry_date']
        elif 'expiry' not in specs:
            specs['expiry'] = self.end_date

        if t_type in ('fx', 'fx_spot'):
            specs['trade_type'] = 'FX'
            st = specs.get('spot_ticker') or specs.get('symbol') or specs.get('ticker', 'USDCNH Curncy')
            specs.setdefault('symbol', st)
            specs.setdefault('notional', 10_000_000.0)
            specs['spot_ticker'] = st
            if 'p1m_ticker' not in specs:
                specs['p1m_ticker'] = f"{st[:6]}1M Curncy"
            if 'p3m_ticker' not in specs:
                specs['p3m_ticker'] = f"{st[:6]}3M Curncy"
            if 'contract_rate' not in specs:
                specs['contract_rate'] = specs.get('entry_price', 7.155)
        elif t_type in ('fx_forward_spread', 'fx_swap'):
            specs['trade_type'] = 'FX_Forward_Spread'
            st = specs.get('spot_ticker') or 'USDSGD Curncy'
            specs['spot_ticker'] = st
            specs.setdefault('near_points_ticker', 'USDSGD3M Curncy')
            specs.setdefault('far_points_ticker', 'USDSGD6M Curncy')
            specs.setdefault('notional_usd', specs.get('notional', 50_000_000.0))
            specs.setdefault('pip_scale', 10000.0)
        elif t_type in ('swap', 'irs'):
            specs['trade_type'] = 'Swap'
            specs.setdefault('notional', 10_000_000.0)
            specs.setdefault('fixed_rate', specs.get('contract_rate', 4.0))
            if 's2_ticker' not in specs:
                specs['s2_ticker'] = 'USOSFR2 Curncy'
            if 's10_ticker' not in specs:
                specs['s10_ticker'] = 'USOSFR10 Curncy'
            if 'type' not in specs:
                d = specs.get('direction', '').lower()
                specs['type'] = 'receiver' if 'rec' in d else 'payer'
            if 'tenor' not in specs:
                specs['tenor'] = 10.0
        elif t_type in ('option', 'opt'):
            specs['trade_type'] = 'Option'
            st = specs.get('spot_ticker') or specs.get('ticker', 'SPX Index')
            specs['spot_ticker'] = st
            if 'rf_ticker' not in specs:
                specs['rf_ticker'] = 'USGG3M Index'
            if 'strike' not in specs:
                specs['strike'] = 5800.0
            if 'multiplier' not in specs:
                specs['multiplier'] = 100.0
        elif t_type in ('future', 'fut'):
            specs['trade_type'] = 'Future'
            st = specs.get('spot_ticker') or specs.get('ticker', 'ES1 Index')
            specs['spot_ticker'] = st
            if 'rf_ticker' not in specs:
                specs['rf_ticker'] = 'USGG3M Index'
            if 'fut_ticker' not in specs:
                specs['fut_ticker'] = specs.get('ticker', 'ES1 Index')
            if 'entry_price' not in specs:
                specs['entry_price'] = 5800.0
            if 'multiplier' not in specs:
                specs['multiplier'] = 50.0
            # Sizing by target notional if supplied
            if 'target_notional' in specs and 'num_contracts' not in specs:
                entry_px = float(specs['entry_price'])
                mult = float(specs['multiplier'])
                contracts = round(float(specs['target_notional']) / (entry_px * mult)) if (entry_px * mult) > 0 else 1
                direction = specs.get('direction', 'long').lower()
                specs['num_contracts'] = -contracts if ('short' in direction or 'sell' in direction) else contracts
            elif 'num_contracts' not in specs:
                specs['num_contracts'] = 1

        self.trades.append(specs)

    def _load_ticker_data(self, ticker: str):
        """Load one canonical price/rate series into the in-memory cache with alias fallback."""
        alias_candidates = [ticker]
        if hasattr(self._dao, 'reference') and hasattr(self._unified_dao.reference, 'resolve_canonical'):
            try:
                canonical = self._unified_dao.reference.resolve_canonical(ticker)
                if canonical and canonical not in alias_candidates:
                    alias_candidates.append(canonical)
            except Exception:
                pass

        fallback_map = {
            'USOSFR2 Curncy': ['USSW2 Curncy', 'USGG2YR Index', 'USGG2Y Index'],
            'USOSFR5 Curncy': ['USSW5 Curncy', 'USGG5YR Index', 'USGG5Y Index'],
            'USOSFR10 Curncy': ['USSW10 Curncy', 'USGG10YR Index', 'USGG10Y Index'],
            'USOSFR30 Curncy': ['USSW30 Curncy', 'USGG30YR Index', 'USGG30Y Index'],
            'US0003M Index': ['USGG3M Index', 'USGG3MYR Index'],
            'USDCNH1M Curncy': ['CNH1M Curncy'],
            'USDCNH3M Curncy': ['CNH3M Curncy'],
        }
        for alt in fallback_map.get(ticker, []):
            if alt not in alias_candidates:
                alias_candidates.append(alt)

        frame = pd.DataFrame()
        used_sym = None
        for sym in alias_candidates:
            try:
                res = self._unified_dao.market.history(
                    symbols=(sym,),
                    start=self.start_date,
                    end=self.end_date,
                    fields=("close_price",),
                    policy=AccessPolicy.ANALYSIS,
                )
                if getattr(res, "data", None) is not None and not getattr(res.data, "empty", True):
                    frame = res.data
                    used_sym = sym
                    break
                elif hasattr(res, "require_usable"):
                    frame = res.require_usable()
                    if frame is not None and not frame.empty:
                        used_sym = sym
                        break
            except Exception as exc:
                if sym == ticker and ticker not in fallback_map and len(alias_candidates) == 1:
                    logger.warning("Data unavailable for %s: %s", ticker, exc)
                    self.data_cache[ticker] = {}
                    return
                continue

        if frame is None or getattr(frame, "empty", True):
            self.data_cache[ticker] = {}
            return

        matched_col = used_sym if used_sym in frame.columns else (ticker if ticker in frame.columns else frame.columns[0])
        series = pd.to_numeric(frame[matched_col], errors="coerce").dropna()
        self.data_cache[ticker] = {
            timestamp.date(): float(value)
            for timestamp, value in series.items()
        }

    def get_historical_price(self, ticker: str, date_val: dt.date) -> float:
        if ticker not in self.data_cache:
            self._load_ticker_data(ticker)
        return self.data_cache[ticker].get(date_val)


    def _get_required_tickers(self, t: dict) -> list:
        tickers = []
        t_type = t['trade_type'].lower()
        if t_type == 'fx':
            tickers.extend([t['spot_ticker'], t['p1m_ticker'], t['p3m_ticker']])
        elif t_type == 'swap':
            swap_tickers = []
            for pk in ('s1_ticker', 's2_ticker', 's3_ticker', 's5_ticker', 's7_ticker', 's10_ticker', 's30_ticker', 'fixing_ticker'):
                if pk in t and t[pk]:
                    swap_tickers.append(t[pk])
            if not swap_tickers:
                if 's2_ticker' in t: swap_tickers.append(t['s2_ticker'])
                if 's10_ticker' in t: swap_tickers.append(t['s10_ticker'])
            tickers.extend([tk for tk in swap_tickers if tk])
        elif t_type == 'future':
            tickers.extend([t['spot_ticker'], t['fut_ticker']])
        return list(set(tickers))

    def verify_data_readiness(self):
        logger = logging.getLogger(__name__)
        missing_data = []
        curr = self.start_date
        all_dates = []
        while curr <= self.end_date:
            all_dates.append(curr)
            curr += dt.timedelta(days=1)
            
        for t in self.trades:
            tickers = self._get_required_tickers(t)
            for ticker in tickers:
                for d in all_dates:
                    if self.get_historical_price(ticker, d) is None:
                        missing_data.append(f"{ticker} missing on {d}")
        
        if missing_data:
            # Aggregate errors for reporting
            error_msg = f"Backtest halted: DataStatus.UNAVAILABLE. First 5 missing: {missing_data[:5]}"
            logger.error(error_msg)
            raise ValueError(error_msg)
        return True

    def run_backtest(self, data_context=None):
        ctx = data_context or getattr(self, 'data_context', None)
        if hasattr(self._dao, 'snapshot_context'):
            with self._unified_dao.snapshot_context(ctx) as active_ctx:
                self._run_backtest_internal()
                self.data_snapshot_ids = dict(active_ctx.snapshot_ids)
        else:
            self._run_backtest_internal()

    def _run_backtest_internal(self):
        curr = self.start_date
        all_dates = []
        while curr <= self.end_date:
            all_dates.append(curr)
            curr += dt.timedelta(days=1)
            
        for t in self.trades:
            self.results[t['trade_id']] = {}
            t['_active_contract_rate'] = t.get('contract_rate')
            t['_active_expiry'] = t.get('expiry')
            t['_active_entry_date'] = t.get('entry_date')
            t['_roll_history'] = []
            
        for d in all_dates:
            for t in self.trades:
                if d < t['entry_date']:
                    continue
                val = self._value_trade(t, d)
                if val is not None:
                    self.results[t['trade_id']][d] = val
                    
        for t in self.trades:
            self._attribute_pnl(t)


    def get_trade_details(self) -> list:
        """Expose the list of trades with their configured execution parameters."""
        return self.trades

    def _value_trade(self, t: dict, d: dt.date) -> dict:
        t_type = t['trade_type'].lower()
        if t_type == 'fx':
            return self._value_fx(t, d)
        elif t_type in ('fx_forward_spread', 'fx_swap'):
            return self._value_fx_forward_spread(t, d)
        elif t_type == 'swap':
            return self._value_swap(t, d)
        elif t_type == 'future':
            return self._value_future(t, d)
        elif t_type == 'option':
            return self._value_option(t, d)
        return None

    # -------------------------------------------------------------------------
    # FX Outright Valuation
    # -------------------------------------------------------------------------
    def _value_fx(self, t: dict, d: dt.date) -> dict:
        symbol = t.get('symbol') or t.get('spot_ticker') or t.get('ticker', 'USDCNH Curncy')
        spot_ticker = t.get('spot_ticker') or symbol
        p1m_ticker = t.get('p1m_ticker') or f"{symbol[:6]}1M Curncy"
        p3m_ticker = t.get('p3m_ticker') or f"{symbol[:6]}3M Curncy"

        spot = self.get_historical_price(spot_ticker, d)
        p1m = self.get_historical_price(p1m_ticker, d)
        p3m = self.get_historical_price(p3m_ticker, d)
        
        if spot is None or p1m is None or p3m is None:
            return None
            
        pip_scale = t.get('pip_scale', 10000.0)
        
        # Slippage & Transaction Costs
        slippage_bps = t.get('slippage_bps', self.default_slippage_bps)
        bid_ask_bps = t.get('bid_ask_spread_bps', self.default_bid_ask_bps)

        # Almgren-Chriss Non-Linear Market Impact Model
        notional = t.get('notional', 1_000_000.0)
        adv = t.get('adv', 500_000_000.0) # Default $500M Average Daily Volume
        asset_vol = t.get('daily_vol', 0.005) # Default 0.5% daily volatility
        gamma = t.get('impact_gamma', 0.5 if 'adv' in t else 0.0)
        
        market_impact_bps = gamma * asset_vol * math.sqrt(max(0.0, notional) / max(1.0, adv)) * 10000.0
        total_cost_factor = (slippage_bps + (bid_ask_bps / 2.0) + market_impact_bps) / 10000.0

        # Retrieve active trade state for roll support
        active_expiry = t.get('_active_expiry', t['expiry'])
        active_contract_rate = t.get('_active_contract_rate', t['contract_rate'])
        days_to_expiry = (active_expiry - d).days

        # Roll Policy Evaluation
        roll_policy = t.get('roll_policy', 'hold_to_expiry').lower()
        roll_days_threshold = t.get('roll_days_before_expiry', 3)
        roll_cost_bps = t.get('roll_cost_bps', 0.0)
        roll_tenor_days = t.get('roll_tenor_days', 30)

        # Curve Interpolation Method
        interp_method = t.get('interpolation_method', 'linear').lower()
        if interp_method == 'flat':
            pts = p1m if days_to_expiry <= 45 else p3m
        elif interp_method == 'cubic':
            ratio = max(0.0, (days_to_expiry - 30) / 60.0)
            pts = p1m + (p3m - p1m) * (ratio ** 1.2)
        else:
            pts = p1m + (p3m - p1m) * (days_to_expiry - 30) / (90 - 30)
            
        from src.pricing.fx_forward_pricer import FXForwardPricer
        symbol = t.get('symbol') or t.get('spot_ticker') or t.get('ticker', 'USDCNH Curncy')
        forward_rate = FXForwardPricer.points_to_outright(spot, pts, symbol)

        # Trigger Auto-Roll if threshold met
        rolled_today = False
        should_roll = (
            roll_policy == 'constant_maturity'
            or (roll_policy == 'auto_roll' and days_to_expiry <= roll_days_threshold)
        )
        if should_roll and d < self.end_date:
            rolled_today = True
            old_contract_rate = active_contract_rate
            old_expiry = active_expiry
            
            # Friction on roll execution including market impact
            roll_friction = spot * ((roll_cost_bps + market_impact_bps) / 10000.0)
            direction = t.get('direction', 'long').lower()
            cost_adjustment = roll_friction * (1.0 if direction == 'long' else -1.0)
            
            # Reset active contract rate to current forward rate + roll friction
            new_contract_rate = forward_rate + cost_adjustment
            new_expiry = d + dt.timedelta(days=roll_tenor_days)
            
            t['_active_contract_rate'] = new_contract_rate
            t['_active_expiry'] = new_expiry
            t['_active_entry_date'] = d
            
            roll_event = {
                'roll_date': d,
                'old_contract_rate': old_contract_rate,
                'new_contract_rate': new_contract_rate,
                'old_expiry': old_expiry,
                'new_expiry': new_expiry,
                'roll_cost_bps': roll_cost_bps,
                'market_impact_bps': market_impact_bps,
            }
            if '_roll_history' not in t:
                t['_roll_history'] = []
            t['_roll_history'].append(roll_event)
            
            active_expiry = new_expiry
            active_contract_rate = new_contract_rate
            days_to_expiry = (active_expiry - d).days

        # QuantLib Day Counting & Multi-Curve OIS Term Structure Discounting
        ql_d = ql.Date(d.day, d.month, d.year)
        ql_expiry = ql.Date(active_expiry.day, active_expiry.month, active_expiry.year)
        dc = ql.Actual365Fixed()
        tau = dc.yearFraction(ql_d, ql_expiry)
        
        # Multi-Curve OIS Discount Factor (e.g. USD SOFR vs Currency Specific Rate)
        funding_rate = t.get('funding_rate')
        if funding_rate is None:
            # Check OIS ticker if provided in specs, otherwise default to 4.0%
            ois_ticker = t.get('ois_ticker', 'USSO3Z Curncy')
            funding_rate = self.get_historical_price(ois_ticker, d)
            if funding_rate is None or math.isnan(funding_rate):
                funding_rate = 0.04
            elif funding_rate > 1.0: # Convert from percentage if needed
                funding_rate = funding_rate / 100.0

        yield_ts = ql.YieldTermStructureHandle(ql.FlatForward(ql_d, ql.QuoteHandle(ql.SimpleQuote(funding_rate)), dc))
        discount_factor = yield_ts.discount(ql_expiry)
        
        # Effective contract rate incorporates initial transaction costs & non-linear market impact
        direction = t.get('direction', 'long').lower()
        cost_adjustment = spot * total_cost_factor * (1.0 if direction == 'long' else -1.0)
        effective_contract_rate = active_contract_rate + cost_adjustment
        
        direction_factor = 1.0 if direction == 'long' else -1.0
        npv = direction_factor * (forward_rate - effective_contract_rate) * t['notional'] * discount_factor
        roll_execution_pnl = (
            -spot * ((roll_cost_bps + market_impact_bps) / 10000.0) * t['notional'] * discount_factor
            if rolled_today
            else 0.0
        )
        
        return {
            'spot': spot,
            'p1m': p1m,
            'p3m': p3m,
            'days_to_expiry': days_to_expiry,
            'pts': pts,
            'forward_rate': forward_rate,
            'effective_contract_rate': effective_contract_rate,
            'market_impact_bps': market_impact_bps,
            'npv': npv,
            'roll_execution_pnl': roll_execution_pnl,
            'rolled_today': rolled_today,
            'roll_count': len(t.get('_roll_history', []))
        }

    # -------------------------------------------------------------------------
    # FX Forward-Forward Spread Valuation
    # -------------------------------------------------------------------------
    def _value_fx_forward_spread(self, t: dict, d: dt.date) -> dict:
        spot = self.get_historical_price(t['spot_ticker'], d)
        near_pts = self.get_historical_price(t['near_points_ticker'], d)
        far_pts = self.get_historical_price(t['far_points_ticker'], d)

        if spot is None or near_pts is None or far_pts is None:
            return None

        pip_scale = t.get('pip_scale', 10000.0)
        notional_usd = t.get('notional_usd', 50_000_000.0)
        direction = 1.0 if t.get('direction', 'long').lower() in ('long', 'buy') else -1.0

        # Baseline entry spread
        entry_near = t.get('entry_near_points')
        entry_far = t.get('entry_far_points')
        if entry_near is None:
            entry_near = self.get_historical_price(t['near_points_ticker'], t['entry_date']) or near_pts
            t['entry_near_points'] = entry_near
        if entry_far is None:
            entry_far = self.get_historical_price(t['far_points_ticker'], t['entry_date']) or far_pts
            t['entry_far_points'] = entry_far

        entry_spread_pts = entry_far - entry_near
        curr_spread_pts = far_pts - near_pts
        pts_change = (curr_spread_pts - entry_spread_pts) * direction

        # Curve roll/slide P&L in terms of points change converted to local ccy
        pnl_curve_roll = notional_usd * (pts_change / pip_scale)

        # Spot delta residual (Forward-Forward is spot-hedged at initiation)
        pnl_spot_residual = 0.0

        # T/N financing drag
        tn_rate_diff_bps = t.get('tn_financing_bps', 0.0)
        days_held = (d - t['entry_date']).days
        pnl_financing = -notional_usd * (tn_rate_diff_bps / 10000.0) * (days_held / 360.0)

        npv = pnl_curve_roll + pnl_spot_residual + pnl_financing

        return {
            'spot': spot,
            'near_points': near_pts,
            'far_points': far_pts,
            'spread_points': curr_spread_pts,
            'pnl_curve_roll': pnl_curve_roll,
            'pnl_spot_residual': pnl_spot_residual,
            'pnl_financing': pnl_financing,
            'npv': npv,
        }

    # -------------------------------------------------------------------------
    # Swap Valuation & Yield Curve Helpers
    # -------------------------------------------------------------------------
    @staticmethod
    def _interpolate_swap_rate(pillars: dict[float, float], maturity: float) -> float:
        """
        Interpolate par rate from a dictionary of {tenor_in_years: rate_in_pct}.
        Performs multi-pillar piecewise linear interpolation, flat extrapolation outside.
        """
        if not pillars:
            return 0.0
        sorted_tenors = sorted(pillars.keys())
        if maturity <= sorted_tenors[0]:
            return float(pillars[sorted_tenors[0]])
        if maturity >= sorted_tenors[-1]:
            return float(pillars[sorted_tenors[-1]])
        
        for i in range(len(sorted_tenors) - 1):
            t_low = sorted_tenors[i]
            t_high = sorted_tenors[i + 1]
            if t_low <= maturity <= t_high:
                r_low = pillars[t_low]
                r_high = pillars[t_high]
                if t_high == t_low:
                    return float(r_low)
                return float(r_low + (r_high - r_low) * (maturity - t_low) / (t_high - t_low))
        return float(pillars[sorted_tenors[-1]])

    def _value_swap(self, t: dict, d: dt.date) -> dict:
        # Collect all available curve pillars dynamically
        pillar_mapping = {
            1.0: 's1_ticker',
            2.0: 's2_ticker',
            3.0: 's3_ticker',
            5.0: 's5_ticker',
            7.0: 's7_ticker',
            10.0: 's10_ticker',
            30.0: 's30_ticker',
        }
        pillars = {}
        for tenor_yr, key in pillar_mapping.items():
            if key in t and t[key]:
                val = self.get_historical_price(t[key], d)
                if val is not None:
                    pillars[tenor_yr] = val

        # Fallback for 10Y via treasury index + swap spread if direct 10Y swap rate missing
        if 10.0 not in pillars and 'usgg10_ticker' in t:
            usgg10 = self.get_historical_price(t['usgg10_ticker'], d)
            if usgg10 is not None:
                pillars[10.0] = usgg10 + t.get('swap_spread', -0.4108)

        # Fallback for standard s2 / s10 keys if passed outside pillar_mapping
        if 2.0 not in pillars and t.get('s2_ticker'):
            s2_val = self.get_historical_price(t['s2_ticker'], d)
            if s2_val is not None:
                pillars[2.0] = s2_val
        if 10.0 not in pillars and t.get('s10_ticker'):
            s10_val = self.get_historical_price(t['s10_ticker'], d)
            if s10_val is not None:
                pillars[10.0] = s10_val

        if len(pillars) < 2:
            return None

        is_usd = t.get('currency', 'USD') == 'USD'
        is_ois = (
            str(t.get('swap_type', '')).lower() == 'ois'
            or 'sofr' in str(t.get('index', '')).lower()
            or 'sofr' in str(t.get('floating_leg_benchmark', '')).lower()
        )

        dc = ql.Actual360() if (is_ois or is_usd) else ql.Actual365Fixed()
        cal = ql.UnitedStates(ql.UnitedStates.GovernmentBond) if is_usd else ql.HongKong()
        ql_d = ql.Date(d.day, d.month, d.year)
        ql.Settings.instance().evaluationDate = ql_d

        days_elapsed = (d - t['entry_date']).days
        remaining_maturity = float(t['tenor']) if str(t.get('roll_policy', '')).lower() == 'constant_maturity' else max(0.0, t['tenor'] - (days_elapsed / 365.25))

        # Piecewise linear interpolation across all active curve pillars (2Y, 5Y, 10Y, etc.)
        rate_interp = self._interpolate_swap_rate(pillars, remaining_maturity)

        factor = 1.0 if t['type'].lower() == 'payer' else -1.0

        clean_npv = None
        dirty_npv = None
        accrued_fixed = 0.0
        accrued_float = 0.0

        try:
            # Curve key tracks date and exact pillar values for proper caching
            curve_key = (d, tuple(sorted(pillars.items())), is_ois)
            if curve_key in getattr(self, 'daily_curves', {}):
                curve_handle = self.daily_curves[curve_key]
            else:
                settlement_days = 2
                currency = ql.HKDCurrency() if t.get('currency') == 'HKD' else ql.USDCurrency()

                if is_ois:
                    sofr_index = ql.Sofr()
                    curve_tenors = [
                        (ql.Period(1, ql.Days), 'deposit', 1.0 / 360.0),
                        (ql.Period(1, ql.Months), 'deposit', 1.0 / 12.0),
                        (ql.Period(3, ql.Months), 'deposit', 0.25),
                        (ql.Period(6, ql.Months), 'deposit', 0.5),
                        (ql.Period(1, ql.Years), 'deposit', 1.0),
                    ]
                    standard_swap_tenors = [2.0, 3.0, 5.0, 7.0, 10.0, 30.0]
                    max_pillar = max(pillars.keys())
                    for st in standard_swap_tenors:
                        if st <= max_pillar or st in pillars:
                            curve_tenors.append((ql.Period(int(st), ql.Years), 'ois', st))

                    helpers = []
                    for period, kind, ten_yr in curve_tenors:
                        r_val = self._interpolate_swap_rate(pillars, ten_yr)
                        r_quote = ql.QuoteHandle(ql.SimpleQuote(r_val / 100.0))
                        if kind == 'deposit':
                            helpers.append(ql.DepositRateHelper(r_quote, period, settlement_days, cal, ql.ModifiedFollowing, False, dc))
                        else:
                            helpers.append(ql.OISRateHelper(settlement_days, period, r_quote, sofr_index))

                    curve = ql.PiecewiseLogLinearDiscount(ql_d, helpers, dc)
                    curve.enableExtrapolation()
                    curve_handle = ql.YieldTermStructureHandle(curve)
                else:
                    index_for_bootstrap = ql.IborIndex(
                        "BootstrapIndex", ql.Period(3, ql.Months), settlement_days, currency, cal, ql.ModifiedFollowing, False, dc
                    )
                    curve_tenors = [
                        (ql.Period(1, ql.Days), 'deposit', 1.0 / 365.25),
                        (ql.Period(1, ql.Months), 'deposit', 1.0 / 12.0),
                        (ql.Period(3, ql.Months), 'deposit', 0.25),
                        (ql.Period(6, ql.Months), 'deposit', 0.5),
                        (ql.Period(1, ql.Years), 'deposit', 1.0),
                    ]
                    standard_swap_tenors = [2.0, 3.0, 5.0, 7.0, 10.0, 30.0]
                    max_pillar = max(pillars.keys())
                    for st in standard_swap_tenors:
                        if st <= max_pillar or st in pillars:
                            curve_tenors.append((ql.Period(int(st), ql.Years), 'swap', st))

                    helpers = []
                    for period, kind, ten_yr in curve_tenors:
                        r_val = self._interpolate_swap_rate(pillars, ten_yr)
                        r_quote = ql.QuoteHandle(ql.SimpleQuote(r_val / 100.0))
                        if kind == 'deposit':
                            helpers.append(ql.DepositRateHelper(r_quote, period, settlement_days, cal, ql.ModifiedFollowing, False, dc))
                        else:
                            helpers.append(ql.SwapRateHelper(r_quote, period, cal, ql.Semiannual, ql.ModifiedFollowing, dc, index_for_bootstrap))

                    curve = ql.PiecewiseLogLinearDiscount(ql_d, helpers, dc)
                    curve.enableExtrapolation()
                    curve_handle = ql.YieldTermStructureHandle(curve)

                if not hasattr(self, 'daily_curves'):
                    self.daily_curves = {}
                self.daily_curves[curve_key] = curve_handle

            # Setup swap cash flows
            effective_dt = t.get('effective_date', t['entry_date'])
            settlement_date = cal.advance(ql.Date(effective_dt.day, effective_dt.month, effective_dt.year), 2, ql.Days) if 'effective_date' not in t else ql.Date(effective_dt.day, effective_dt.month, effective_dt.year)
            maturity_date = cal.advance(settlement_date, int(round(t['tenor'])), ql.Years)

            # Slippage & Transaction Costs for Swaps (in bps)
            slippage_bps = t.get('slippage_bps', self.default_slippage_bps)
            bid_ask_bps = t.get('bid_ask_spread_bps', self.default_bid_ask_bps)
            total_swap_cost_rate = (slippage_bps + bid_ask_bps / 2.0) / 10000.0

            # Payer pays higher fixed rate (adds cost); Receiver receives lower fixed rate (subtracts cost)
            effective_fixed_rate = (t['fixed_rate'] / 100.0) + (total_swap_cost_rate * factor)

            if is_ois:
                sofr_index = ql.Sofr(curve_handle)
                # Historical fixings if trade is seasoned
                fixing_val = self._interpolate_swap_rate(pillars, 0.25) / 100.0
                if 'fixing_ticker' in t:
                    fv = self.get_historical_price(t['fixing_ticker'], d)
                    if fv is not None:
                        fixing_val = fv / 100.0 if fv > 0.1 else fv
                try:
                    sofr_index.addFixing(ql_d, fixing_val, True)
                except Exception:
                    pass

                ois_type = ql.OvernightIndexedSwap.Payer if t['type'].lower() == 'payer' else ql.OvernightIndexedSwap.Receiver
                fixed_schedule = ql.Schedule(settlement_date, maturity_date, ql.Period(1, ql.Years), cal, ql.ModifiedFollowing, ql.ModifiedFollowing, ql.DateGeneration.Forward, False)
                swap = ql.OvernightIndexedSwap(ois_type, t['notional'], fixed_schedule, effective_fixed_rate, dc, sofr_index)
                swap.setPricingEngine(ql.DiscountingSwapEngine(curve_handle))

                fair_rate = swap.fairRate()
                rate_interp = fair_rate * 100.0 if fair_rate else rate_interp
                clean_npv = swap.NPV()

                # Accrual calculation for seasoned OIS
                # Days in current annual period
                ann_days = 360.0
                accrual_days = max(0, (d - effective_dt).days % 360)
                accrued_fixed = t['notional'] * (effective_fixed_rate) * (accrual_days / ann_days)
                accrued_float = t['notional'] * (fixing_val) * (accrual_days / ann_days)
                net_accrued = (accrued_fixed - accrued_float) * (-factor)
                dirty_npv = clean_npv + net_accrued
                npv = dirty_npv
                annuity = (1.0 - math.pow(1.0 + rate_interp / 100.0, -remaining_maturity)) / (rate_interp / 100.0) if rate_interp != 0 else remaining_maturity
            else:
                currency = ql.HKDCurrency() if t.get('currency') == 'HKD' else ql.USDCurrency()
                index = ql.IborIndex("3M", ql.Period(3, ql.Months), 2, currency, cal, ql.ModifiedFollowing, False, dc, curve_handle)

                fixing_val = self._interpolate_swap_rate(pillars, 0.25) / 100.0
                if 'fixing_ticker' in t:
                    fv = self.get_historical_price(t['fixing_ticker'], t['entry_date'])
                    if fv is not None:
                        fixing_val = fv / 100.0 if fv > 0.1 else fv

                first_fixing_date = index.fixingCalendar().advance(settlement_date, -2, ql.Days)
                try:
                    index.addFixing(first_fixing_date, fixing_val, True)
                except Exception:
                    pass

                fixed_schedule = ql.Schedule(settlement_date, maturity_date, ql.Period(6, ql.Months), cal, ql.ModifiedFollowing, ql.ModifiedFollowing, ql.DateGeneration.Forward, False)
                floating_schedule = ql.Schedule(settlement_date, maturity_date, ql.Period(3, ql.Months), cal, ql.ModifiedFollowing, ql.ModifiedFollowing, ql.DateGeneration.Forward, False)

                ql_swap_type = ql.VanillaSwap.Payer if t['type'].lower() == 'payer' else ql.VanillaSwap.Receiver
                swap = ql.VanillaSwap(ql_swap_type, t['notional'], fixed_schedule, effective_fixed_rate, dc, floating_schedule, index, 0.0, dc)
                swap.setPricingEngine(ql.DiscountingSwapEngine(curve_handle))

                npv = swap.NPV()
                clean_npv = npv
                dirty_npv = npv
                rate_interp = swap.fairRate() * 100.0
                annuity = remaining_maturity

        except Exception as e:
            # Fallback to simple PVBP if QL fails (e.g. historical fixings error)
            if rate_interp != 0:
                annuity = (1.0 - math.pow(1.0 + rate_interp / 100.0, -remaining_maturity)) / (rate_interp / 100.0)
            else:
                annuity = remaining_maturity
            clean_npv = factor * ((rate_interp - t['fixed_rate']) / 100.0) * t['notional'] * annuity

            # Accrual estimate
            accrual_days = max(0, (d - t.get('effective_date', t['entry_date'])).days % 360)
            float_rate_est = rate_interp / 100.0
            accrued_fixed = t['notional'] * (t['fixed_rate'] / 100.0) * (accrual_days / 360.0)
            accrued_float = t['notional'] * float_rate_est * (accrual_days / 360.0)
            net_accrued = (accrued_fixed - accrued_float) * (-factor)
            dirty_npv = clean_npv + net_accrued
            npv = dirty_npv

        s2 = pillars.get(2.0, self._interpolate_swap_rate(pillars, 2.0))
        s10 = pillars.get(10.0, self._interpolate_swap_rate(pillars, 10.0))

        net_accrued = (accrued_fixed - accrued_float) * (-factor)
        if clean_npv is None:
            clean_npv = npv
        if dirty_npv is None:
            dirty_npv = clean_npv + net_accrued

        return {
            's2': s2,
            's10': s10,
            'pillars': pillars,
            'maturity': remaining_maturity,
            'annuity': annuity if 'annuity' in locals() else remaining_maturity,
            'rate_interp': rate_interp,
            'npv': dirty_npv,
            'clean_npv': clean_npv,
            'dirty_npv': dirty_npv,
            'accrued_fixed': accrued_fixed,
            'accrued_float': accrued_float,
            'net_accrued': net_accrued,
        }

    def _value_future(self, t: dict, d: dt.date) -> dict:
        spot = self.get_historical_price(t['spot_ticker'], d)
        rf = self.get_historical_price(t['rf_ticker'], d)
        market_fut = self.get_historical_price(t['fut_ticker'], d)
        
        if spot is None:
            return None
        if rf is None:
            rf = 3.98
            
        rf_rate = rf / 100.0
        
        # Use QuantLib exact daycount
        ql_d = ql.Date(d.day, d.month, d.year)
        ql_expiry = ql.Date(t['expiry'].day, t['expiry'].month, t['expiry'].year)
        dc = ql.Actual365Fixed()
        tau = dc.yearFraction(ql_d, ql_expiry)

        calc_fut = spot * math.exp((rf_rate - t.get('div_yield', 0.015)) * tau)
        price = market_fut if market_fut is not None else calc_fut

        num_contracts = t.get('num_contracts', 1)
        multiplier = t.get('multiplier', 1.0)
        tick_size = t.get('tick_size', 0.25)

        total_notional = spot * multiplier * num_contracts
        initial_margin_total = t.get('initial_margin', 0.0) * num_contracts
        cost_of_carry = spot * (math.exp((rf_rate - t.get('div_yield', 0.015)) * tau) - 1.0)
        ticks_gained = (price - t['entry_price']) / tick_size if tick_size else 0.0
        npv = (price - t['entry_price']) * multiplier * num_contracts
        
        return {
            'spot': spot,
            'rf': rf_rate,
            'tau': tau,
            'price': price,
            'npv': npv,
            'total_notional': total_notional,
            'initial_margin_total': initial_margin_total,
            'cost_of_carry': cost_of_carry,
            'ticks_gained': ticks_gained,
            'num_contracts': num_contracts,
        }

    # -------------------------------------------------------------------------
    # Option Valuation
    # -------------------------------------------------------------------------
    def _value_option(self, t: dict, d: dt.date) -> dict:
        spot = self.get_historical_price(t['spot_ticker'], d)
        rf_ticker = t.get('rf_ticker', 'USGG3M Index')
        rf = self.get_historical_price(rf_ticker, d)
        
        if spot is None:
            return None
        if rf is None:
            rf = 4.0
            
        rf_rate = rf / 100.0
        days_from_entry = (d - t['entry_date']).days
        
        vol = t.get('default_vol', 0.15)
        if t.get('vol_mode') == 'walk':
            vol = 0.15 + 0.003 * math.sin(days_from_entry)
            
        ql_d = ql.Date(d.day, d.month, d.year)
        ql_expiry = ql.Date(t['expiry'].day, t['expiry'].month, t['expiry'].year)
        ql.Settings.instance().evaluationDate = ql_d
        
        if ql_expiry <= ql_d:
            # Expired
            payoff = max(0.0, spot - t['strike']) if t.get('option_type', 'call') == 'call' else max(0.0, t['strike'] - spot)
            return {
                'spot': spot, 'rf': rf_rate, 'vol': vol, 'price': payoff, 'npv': payoff * t['multiplier'],
                'delta': 0.0, 'gamma': 0.0, 'vega': 0.0, 'theta': 0.0, 'rho': 0.0
            }
            
        dc = ql.Actual365Fixed()
        cal = ql.UnitedStates(ql.UnitedStates.Settlement)
        
        # Build standard Black-Scholes process in QuantLib
        spot_handle = ql.QuoteHandle(ql.SimpleQuote(spot))
        rate_ts = ql.YieldTermStructureHandle(ql.FlatForward(ql_d, ql.QuoteHandle(ql.SimpleQuote(rf_rate)), dc))
        div_ts = ql.YieldTermStructureHandle(ql.FlatForward(ql_d, ql.QuoteHandle(ql.SimpleQuote(t.get('div_yield', 0.015))), dc))
        vol_ts = ql.BlackVolTermStructureHandle(ql.BlackConstantVol(ql_d, cal, ql.QuoteHandle(ql.SimpleQuote(vol)), dc))
        
        bs_process = ql.BlackScholesMertonProcess(spot_handle, div_ts, rate_ts, vol_ts)
        engine = ql.AnalyticEuropeanEngine(bs_process)
        
        option_type = ql.Option.Call if t.get('option_type', 'call') == 'call' else ql.Option.Put
        payoff = ql.PlainVanillaPayoff(option_type, t['strike'])
        exercise = ql.EuropeanExercise(ql_expiry)
        
        option = ql.VanillaOption(payoff, exercise)
        option.setPricingEngine(engine)
        
        try:
            price = option.NPV()
            delta = option.delta()
            gamma = option.gamma()
            vega = option.vega()
            theta = option.theta()
            rho = option.rho()
        except Exception:
            price = delta = gamma = vega = theta = rho = 0.0
            
        npv = price * t['multiplier']
        
        res = {
            'spot': spot,
            'rf': rf_rate,
            'vol': vol,
            'price': price,
            'npv': npv,
            'delta': delta,
            'gamma': gamma,
            'vega': vega,
            'theta': theta,
            'rho': rho
        }
        return res

    # -------------------------------------------------------------------------
    # PnL Decomposition
    # -------------------------------------------------------------------------
    def _attribute_pnl(self, t: dict):
        trade_id = t['trade_id']
        t_type = t['trade_type'].lower()
        
        dates = sorted(list(self.results[trade_id].keys()))
        for i in range(len(dates)):
            d = dates[i]
            curr = self.results[trade_id][d]
            
            if i == 0:
                if t_type == 'fx':
                    initial_roll = float(curr.get('roll_execution_pnl', 0.0))
                    curr['daily_pnl'] = initial_roll
                    curr['pnl_spot'] = curr['pnl_carry'] = curr['pnl_shift'] = curr['pnl_residual'] = 0.0
                    curr['pnl_roll'] = initial_roll
                elif t_type == 'swap':
                    curr['daily_pnl'] = 0.0
                    curr['pnl_shift'] = curr['pnl_rolldown'] = curr['pnl_decay'] = curr['pnl_residual'] = 0.0
                elif t_type == 'future':
                    curr['daily_pnl'] = 0.0
                    curr['pnl_spot'] = curr['pnl_rate'] = curr['pnl_time'] = curr['pnl_residual'] = 0.0
                elif t_type == 'option':
                    curr['daily_pnl'] = 0.0
                    curr['pnl_delta'] = curr['pnl_gamma'] = curr['pnl_vega'] = curr['pnl_theta'] = curr['pnl_rho'] = curr['pnl_residual'] = 0.0
            else:
                prev_d = dates[i-1]
                prev = self.results[trade_id][prev_d]
                total_pnl = curr['npv'] - prev['npv']
                curr['daily_pnl'] = total_pnl
                
                if t_type == 'fx':
                    direction_factor = 1.0 if t.get('direction', 'long').lower() == 'long' else -1.0
                    pnl_spot = direction_factor * (curr['spot'] - prev['spot']) * t['notional']
                    
                    pip_scale = t.get('pip_scale', 10000.0)
                    
                    pts_prev_curve_curr_tenor = prev['p1m'] + (prev['p3m'] - prev['p1m']) * (curr['days_to_expiry'] - 30) / (90 - 30)
                    pnl_carry = direction_factor * ((pts_prev_curve_curr_tenor - prev['pts']) / pip_scale) * t['notional']
                    
                    pnl_shift = direction_factor * ((curr['pts'] - pts_prev_curve_curr_tenor) / pip_scale) * t['notional']
                    pnl_roll = float(curr.get('roll_execution_pnl', 0.0))
                    
                    curr['pnl_spot'] = pnl_spot
                    curr['pnl_carry'] = pnl_carry
                    curr['pnl_shift'] = pnl_shift
                    curr['pnl_roll'] = pnl_roll
                    if curr.get('rolled_today', False):
                        curr['daily_pnl'] = pnl_spot + pnl_carry + pnl_shift + pnl_roll
                        curr['pnl_residual'] = 0.0
                    else:
                        curr['pnl_residual'] = total_pnl - (pnl_spot + pnl_carry + pnl_shift)
                    
                elif t_type == 'swap':
                    prev_pillars = prev.get('pillars')
                    if prev_pillars:
                        rate_prev_curve_curr_tenor = self._interpolate_swap_rate(prev_pillars, curr['maturity'])
                    elif curr['maturity'] >= 10.0:
                        rate_prev_curve_curr_tenor = prev['s10']
                    elif curr['maturity'] <= 2.0:
                        rate_prev_curve_curr_tenor = prev['s2']
                    else:
                        rate_prev_curve_curr_tenor = prev['s2'] + (prev['s10'] - prev['s2']) * (curr['maturity'] - 2.0) / (10.0 - 2.0)
                        
                    factor = 1.0 if t['type'].lower() == 'payer' else -1.0
                    
                    pnl_shift = factor * ((curr['rate_interp'] - rate_prev_curve_curr_tenor) / 100.0) * t['notional'] * curr['annuity']
                    pnl_rolldown = factor * ((rate_prev_curve_curr_tenor - prev['rate_interp']) / 100.0) * t['notional'] * curr['annuity']
                    pnl_decay = factor * ((prev['rate_interp'] - t['fixed_rate']) / 100.0) * t['notional'] * (curr['maturity'] - prev['maturity'])
                    
                    curr['pnl_shift'] = pnl_shift
                    curr['pnl_rolldown'] = pnl_rolldown
                    curr['pnl_decay'] = pnl_decay
                    curr['pnl_residual'] = total_pnl - (pnl_shift + pnl_rolldown + pnl_decay)
                    
                elif t_type == 'future':
                    price_spot_move = curr['spot'] * math.exp((prev['rf'] - t.get('div_yield', 0.015)) * prev['tau'])
                    pnl_spot = (price_spot_move - prev['price']) * t['multiplier']
                    
                    price_rate_move = curr['spot'] * math.exp((curr['rf'] - t.get('div_yield', 0.015)) * prev['tau'])
                    pnl_rate = (price_rate_move - price_spot_move) * t['multiplier']
                    
                    pnl_time = (curr['price'] - price_rate_move) * t['multiplier']
                    
                    curr['pnl_spot'] = pnl_spot
                    curr['pnl_rate'] = pnl_rate
                    curr['pnl_time'] = pnl_time
                    curr['pnl_residual'] = total_pnl - (pnl_spot + pnl_rate + pnl_time)
                    
                elif t_type == 'option':
                    dS = curr['spot'] - prev['spot']
                    dVol = curr['vol'] - prev['vol']
                    dr = curr['rf'] - prev['rf']
                    
                    pnl_delta = prev['delta'] * dS * t['multiplier']
                    pnl_gamma = 0.5 * prev['gamma'] * (dS ** 2) * t['multiplier']
                    pnl_vega = prev['vega'] * dVol * t['multiplier']
                    pnl_theta = prev['theta'] * (d - prev_d).days * t['multiplier'] / 365.25
                    pnl_rho = prev['rho'] * dr * t['multiplier']
                    
                    curr['pnl_delta'] = pnl_delta
                    curr['pnl_gamma'] = pnl_gamma
                    curr['pnl_vega'] = pnl_vega
                    curr['pnl_theta'] = pnl_theta
                    curr['pnl_rho'] = pnl_rho
                    curr['pnl_residual'] = total_pnl - (pnl_delta + pnl_gamma + pnl_vega + pnl_theta + pnl_rho)


    def run_incremental_analysis(self) -> list[dict]:
        '''
        Add incremental return impact analysis workflows for complex multi-leg cross-asset strategies.
        Evaluates the portfolio metrics (Return, Vol, Sharpe) iteratively as each leg is added.
        '''
        results_impact = []
        import pandas as pd
        
        # We need to run the backtest for subsets of trades.
        all_trades = list(self.trades)
        
        for i in range(1, len(all_trades) + 1):
            subset = all_trades[:i]
            self.trades = subset
            self.run_backtest()
            agg = self.get_aggregated_results()
            
            if len(agg) < 2:
                continue
                
            df = pd.DataFrame(agg)
            df['date'] = pd.to_datetime(df['date'])
            df = df.set_index('date').sort_index()
            
            total_return = df['portfolio_pnl'].sum()
            daily_returns = df['portfolio_pnl']
            ann_vol = daily_returns.std() * math.sqrt(252) if len(daily_returns) > 1 else 0.0
            
            sharpe = (daily_returns.mean() / daily_returns.std() * math.sqrt(252)) if daily_returns.std() > 0 else 0.0
            
            marginal_return = total_return if i == 1 else (total_return - results_impact[-1]['total_return'])
            
            results_impact.append({
                'leg_added': subset[-1]['trade_id'],
                'total_return': total_return,
                'marginal_return': marginal_return,
                'annualized_vol': ann_vol,
                'sharpe_ratio': sharpe
            })
            
        self.trades = all_trades # restore
        self.run_backtest() # restore state
        return results_impact

    def get_aggregated_results(self) -> dict:

        dates_set = set()
        for t_id in self.results:
            dates_set.update(self.results[t_id].keys())
        dates = sorted(list(dates_set))
        
        aggregated = []
        for d in dates:
            day_pnl = 0.0
            day_npv = 0.0
            day_roll_pnl = 0.0
            details = {}
            for t in self.trades:
                t_id = t['trade_id']
                if d in self.results[t_id]:
                    day_pnl += self.results[t_id][d]['daily_pnl']
                    day_npv += self.results[t_id][d]['npv']
                    day_roll_pnl += self.results[t_id][d].get('pnl_roll', 0.0)
                    details[t_id] = self.results[t_id][d]
            aggregated.append({
                'date': d,
                'portfolio_npv': day_npv,
                'portfolio_pnl': day_pnl,
                'portfolio_roll_pnl': day_roll_pnl,
                'details': details
            })
        return aggregated

    def get_pnl_vector(
        self,
        *,
        initial_capital: float = 0.0,
        reporting_currency: str = 'USD',
    ) -> pd.DataFrame:
        """Export instrument attribution through the canonical daily schema.

        The pricers retain their native P&L units.  ``daily_fx_conversion_pnl``
        is therefore zero unless a reporting-currency conversion layer is
        explicitly added by a caller.
        """
        native_currencies = set()
        for trade in self.trades:
            trade_type = trade.get('trade_type', '').lower()
            if trade_type == 'fx':
                pair = str(trade.get('spot_ticker', '')).upper().replace('/', '')[:6]
                if len(pair) == 6:
                    native_currencies.add(pair[3:6])
            else:
                native_currencies.add(str(trade.get('currency', 'USD')).upper())
        requested_currency = str(reporting_currency or 'NATIVE').upper()
        conversion_required = (
            requested_currency != 'NATIVE'
            and (len(native_currencies) != 1 or requested_currency not in native_currencies)
        )
        data_status = 'NATIVE_UNCONVERTED' if conversion_required else 'COMPLETE'
        rows = []
        cumulative = 0.0
        for aggregate in self.get_aggregated_results():
            spot = carry = curve = roll = residual = 0.0
            signed_notional = 0.0
            total_clean_mark = 0.0
            total_accrued_interest = 0.0
            for trade in self.trades:
                detail = aggregate['details'].get(trade['trade_id'])
                if not detail:
                    continue
                trade_type = trade['trade_type'].lower()
                if trade_type == 'fx':
                    spot += detail.get('pnl_spot', 0.0)
                    carry += detail.get('pnl_carry', 0.0)
                    curve += detail.get('pnl_shift', 0.0)
                    roll += detail.get('pnl_roll', 0.0)
                    signed_notional += (
                        1.0 if trade.get('direction', 'long').lower() == 'long' else -1.0
                    ) * trade.get('notional', 0.0)
                elif trade_type == 'swap':
                    curve += detail.get('pnl_shift', 0.0)
                    carry += detail.get('pnl_rolldown', 0.0) + detail.get('pnl_decay', 0.0)
                    total_clean_mark += detail.get('clean_npv', detail.get('npv', 0.0))
                    total_accrued_interest += detail.get('net_accrued', 0.0)
                elif trade_type == 'future':
                    spot += detail.get('pnl_spot', 0.0)
                    curve += detail.get('pnl_rate', 0.0)
                    carry += detail.get('pnl_time', 0.0)
                elif trade_type == 'option':
                    spot += detail.get('pnl_delta', 0.0) + detail.get('pnl_gamma', 0.0)
                    curve += detail.get('pnl_vega', 0.0) + detail.get('pnl_rho', 0.0)
                    carry += detail.get('pnl_theta', 0.0)
                residual += detail.get('pnl_residual', 0.0)

            total = float(aggregate['portfolio_pnl'])
            explained = spot + carry + curve + roll + residual
            residual += total - explained
            cumulative += total
            equity = float(initial_capital) + cumulative
            rows.append({
                'date': pd.Timestamp(aggregate['date']),
                'instrument': 'PORTFOLIO',
                'position': signed_notional,
                'mark': float(aggregate['portfolio_npv']),
                'clean_mark': float(total_clean_mark if total_clean_mark != 0.0 else aggregate['portfolio_npv']),
                'accrued_interest': float(total_accrued_interest),
                'daily_spot_pnl': spot,
                'daily_carry_pnl': carry,
                'daily_curve_pnl': curve,
                'daily_roll_pnl': roll,
                'daily_transaction_cost': 0.0,
                'daily_fx_conversion_pnl': 0.0,
                'daily_residual_pnl': residual,
                'daily_total_pnl': total,
                'cumulative_total_pnl': cumulative,
                'equity': equity,
                'strategy_return': total / (equity - total) if (equity - total) else 0.0,
                'data_status': data_status,
                'roll_source': 'portfolio_pricers',
                'native_currency': ','.join(sorted(native_currencies)) or 'UNKNOWN',
                'reporting_currency': requested_currency,
            })
        if not rows:
            return pd.DataFrame()
        frame = pd.DataFrame(rows).set_index('date', drop=False)
        frame.index.name = 'date_index'
        return frame

    def save_to_csv(self, file_path: str):
        agg = self.get_aggregated_results()
        os.makedirs(os.path.dirname(file_path), exist_ok=True)
        
        with open(file_path, mode='w', newline='') as f:
            writer = csv.writer(f)
            writer.writerow([
                'date', 'portfolio_npv', 'portfolio_daily_pnl',
                'fx_npv', 'fx_daily_pnl', 'fx_pnl_spot', 'fx_pnl_carry', 'fx_pnl_shift',
                'swap_npv', 'swap_daily_pnl', 'swap_pnl_shift', 'swap_pnl_rolldown', 'swap_pnl_decay',
                'fut_npv', 'fut_daily_pnl', 'fut_pnl_spot', 'fut_pnl_rate', 'fut_pnl_time',
                'opt_npv', 'opt_daily_pnl', 'opt_pnl_delta', 'opt_pnl_gamma', 'opt_pnl_vega', 'opt_pnl_theta', 'opt_pnl_rho',
                'hkd_swap_npv', 'hkd_swap_daily_pnl', 'hkd_swap_pnl_shift', 'hkd_swap_pnl_rolldown', 'hkd_swap_pnl_decay'
            ])
            
            for row in agg:
                d = row['date']
                fx = row['details'].get('FX_Trade', {})
                swap = row['details'].get('Swap_Trade', {})
                fut = row['details'].get('Futures_Trade', {})
                opt = row['details'].get('Option_Trade', {})
                hkd = row['details'].get('HKD_Swap_Trade', {})
                
                writer.writerow([
                    d.strftime('%Y-%m-%d'),
                    f"{row['portfolio_npv']:.2f}",
                    f"{row['portfolio_pnl']:.2f}",
                    
                    f"{fx.get('npv', 0.0):.2f}" if fx else "",
                    f"{fx.get('daily_pnl', 0.0):.2f}" if fx else "",
                    f"{fx.get('pnl_spot', 0.0):.2f}" if fx else "",
                    f"{fx.get('pnl_carry', 0.0):.2f}" if fx else "",
                    f"{fx.get('pnl_shift', 0.0):.2f}" if fx else "",
                    
                    f"{swap.get('npv', 0.0):.2f}" if swap else "",
                    f"{swap.get('daily_pnl', 0.0):.2f}" if swap else "",
                    f"{swap.get('pnl_shift', 0.0):.2f}" if swap else "",
                    f"{swap.get('pnl_rolldown', 0.0):.2f}" if swap else "",
                    f"{swap.get('pnl_decay', 0.0):.2f}" if swap else "",
                    
                    f"{fut.get('npv', 0.0):.2f}" if fut else "",
                    f"{fut.get('daily_pnl', 0.0):.2f}" if fut else "",
                    f"{fut.get('pnl_spot', 0.0):.2f}" if fut else "",
                    f"{fut.get('pnl_rate', 0.0):.2f}" if fut else "",
                    f"{fut.get('pnl_time', 0.0):.2f}" if fut else "",
                    
                    f"{opt.get('npv', 0.0):.2f}" if opt else "",
                    f"{opt.get('daily_pnl', 0.0):.2f}" if opt else "",
                    f"{opt.get('pnl_delta', 0.0):.2f}" if opt else "",
                    f"{opt.get('pnl_gamma', 0.0):.2f}" if opt else "",
                    f"{opt.get('pnl_vega', 0.0):.2f}" if opt else "",
                    f"{opt.get('pnl_theta', 0.0):.2f}" if opt else "",
                    f"{opt.get('pnl_rho', 0.0):.2f}" if opt else "",
                    
                    f"{hkd.get('npv', 0.0):.2f}" if hkd else "",
                    f"{hkd.get('daily_pnl', 0.0):.2f}" if hkd else "",
                    f"{hkd.get('pnl_shift', 0.0):.2f}" if hkd else "",
                    f"{hkd.get('pnl_rolldown', 0.0):.2f}" if hkd else "",
                    f"{hkd.get('pnl_decay', 0.0):.2f}" if hkd else ""
                ])
                
        print(f"Results successfully saved to {file_path}")

    def run_stress_grid(
        self,
        val_date: dt.date,
        spot_shocks: list[float] = None,
        vol_shocks: list[float] = None,
        rate_shocks: list[float] = None,
    ) -> pd.DataFrame:
        """
        Full 2D/3D Revaluation Stress Engine.
        Evaluates portfolio MTM under simultaneous Spot, Volatility, and Interest Rate shocks.
        
        Args:
            val_date: Valuation date for the stress matrix.
            spot_shocks: Relative spot price shocks (e.g. [-0.10, -0.05, 0.0, 0.05, 0.10]).
            vol_shocks: Relative volatility shocks (e.g. [-0.20, 0.0, 0.20]).
            rate_shocks: Absolute rate shifts in decimal (e.g. [-0.01, 0.0, 0.01]).
            
        Returns:
            pd.DataFrame of multi-factor stress revaluation results.
        """
        if spot_shocks is None:
            spot_shocks = [-0.10, -0.05, 0.0, 0.05, 0.10]
        if vol_shocks is None:
            vol_shocks = [-0.20, 0.0, 0.20]
        if rate_shocks is None:
            rate_shocks = [-0.01, 0.0, 0.01]

        rows = []
        for s_shock in spot_shocks:
            for v_shock in vol_shocks:
                for r_shock in rate_shocks:
                    total_mtm = 0.0
                    trade_mtms = {}
                    
                    for t in self.trades:
                        if val_date < t['entry_date']:
                            continue
                            
                        t_type = t['trade_type'].lower()
                        
                        if t_type == 'fx':
                            spot_ticker = t.get('spot_ticker') or t.get('ticker')
                            base_spot = self.get_historical_price(spot_ticker, val_date) if spot_ticker else None
                            if base_spot is None:
                                base_spot = t.get('entry_price', 7.0)
                            shocked_spot = base_spot * (1.0 + s_shock)
                            p1m_tk = t.get('p1m_ticker')
                            fwd_pts = self.get_historical_price(p1m_tk, val_date) if p1m_tk else 0.0
                            pip_scale = t.get('pip_scale', 10000.0)
                            fwd_rate = shocked_spot + (fwd_pts / pip_scale)
                            contract_rate = t.get('_active_contract_rate', t.get('contract_rate', t.get('entry_price', base_spot)))
                            disc = math.exp(-(t.get('funding_rate', 0.04) + r_shock) * 30.0 / 365.0)
                            trade_npv = (fwd_rate - contract_rate) * t.get('notional', 1000000.0) * disc
                            total_mtm += trade_npv
                            trade_mtms[t['trade_id']] = trade_npv

                        elif t_type == 'option':
                            opt_ticker = t.get('spot_ticker') or t.get('ticker')
                            base_spot = self.get_historical_price(opt_ticker, val_date) if opt_ticker else None
                            if base_spot is None:
                                base_spot = t.get('strike', 5000.0)
                            shocked_spot = base_spot * (1.0 + s_shock)
                            strike = t.get('strike', base_spot)
                            ql_opt_type = ql.Option.Call if t.get('option_type', 'call').lower() == 'call' else ql.Option.Put
                            
                            base_vol = t.get('base_vol', 0.20) * (1.0 + v_shock)
                            ql_d = ql.Date(val_date.day, val_date.month, val_date.year)
                            exp_dt = t.get('expiry') or t.get('expiry_date') or (val_date + dt.timedelta(days=90))
                            ql_exp = ql.Date(exp_dt.day, exp_dt.month, exp_dt.year)
                            dc = ql.Actual365Fixed()
                            ql.Settings.instance().evaluationDate = ql_d
                            
                            process = ql.BlackScholesMertonProcess(
                                ql.QuoteHandle(ql.SimpleQuote(shocked_spot)),
                                ql.YieldTermStructureHandle(ql.FlatForward(ql_d, t.get('div_yield', 0.0), dc)),
                                ql.YieldTermStructureHandle(ql.FlatForward(ql_d, 0.04 + r_shock, dc)),
                                ql.BlackVolTermStructureHandle(ql.BlackConstantVol(ql_d, ql.NullCalendar(), base_vol, dc))
                            )
                            option = ql.VanillaOption(ql.PlainVanillaPayoff(ql_opt_type, strike), ql.EuropeanExercise(ql_exp))
                            option.setPricingEngine(ql.AnalyticEuropeanEngine(process))
                            opt_npv = option.NPV() * t.get('multiplier', 100.0)
                            total_mtm += opt_npv
                            trade_mtms[t['trade_id']] = opt_npv

                    rows.append({
                        'Spot Shock': f"{s_shock*100:+.1f}%",
                        'Vol Shock': f"{v_shock*100:+.1f}%",
                        'Rate Shock': f"{r_shock*10000:+.0f}bps",
                        'Portfolio MTM ($)': round(total_mtm, 2),
                        **{f"{k} MTM ($)": round(v, 2) for k, v in trade_mtms.items()}
                    })

        return pd.DataFrame(rows)

def run_sample_portfolio():
    # Backtest dates span from swap entry (Mar 31, 2026) to FX spot data end (Jul 3, 2026)
    backtester = PortfolioBacktester(dt.date(2026, 3, 31), dt.date(2026, 7, 3))
    
    # 1. FX USDCNH Long
    backtester.add_trade('FX_Trade', 'FX', {
        'contract_rate': 6.80,
        'expiry': dt.date(2026, 8, 10),
        'notional': 10_000_000.0,
        'spot_ticker': 'USDCNH Curncy',
        'p1m_ticker': 'CNH1M Curncy',
        'p3m_ticker': 'CNH3M Curncy',
        'entry_date': dt.date(2026, 7, 2)
    })
    
    # 2. Receive 10Y SOFR Swap
    backtester.add_trade('Swap_Trade', 'Swap', {
        'fixed_rate': 4.5,
        'tenor': 10.0,
        'notional': 100_000_000.0,
        's2_ticker': 'USOSFR2 Curncy',
        's10_ticker': 'USOSFR10 Curncy',
        's30_ticker': 'USOSFR30 Curncy',
        'usgg10_ticker': 'USGG10YR Index',
        'swap_spread': -0.4108,
        'entry_date': dt.date(2026, 3, 31),
        'type': 'receiver'
    })
    
    # 3. Long S&P Futures
    backtester.add_trade('Futures_Trade', 'Future', {
        'entry_price': 7200.0,
        'expiry': dt.date(2026, 9, 18),
        'multiplier': 50.0,
        'spot_ticker': 'SPX Index',
        'rf_ticker': 'USOSFR2 Curncy',
        'fut_ticker': 'ES1 Index',
        'entry_date': dt.date(2026, 5, 22),
        'div_yield': 0.015
    })
    
    # 4. Long SPX Option Call
    backtester.add_trade('Option_Trade', 'Option', {
        'strike': 7400.0,
        'expiry': dt.date(2026, 8, 21),
        'multiplier': 100.0,
        'spot_ticker': 'SPX Index',
        'rf_ticker': 'USOSFR2 Curncy',
        'entry_date': dt.date(2026, 5, 22),
        'option_type': 'call',
        'div_yield': 0.015,
        'vol_mode': 'walk'
    })
    
    # 5. Pay 100M HKD IRS 3Y at 3%
    backtester.add_trade('HKD_Swap_Trade', 'Swap', {
        'fixed_rate': 3.0,
        'tenor': 3.0,
        'notional': 100_000_000.0,
        's2_ticker': 'HDSW2 Curncy',
        's10_ticker': 'HDSW10 Curncy',
        'fixing_ticker': 'HIHD03M Index',
        'entry_date': dt.date(2026, 4, 10),
        'type': 'payer',
        'currency': 'HKD'
    })
    
    print("Running backtest...")
    backtester.run_backtest()
    
    # Save results
    backtester.save_to_csv("outputs/portfolio_backtest_engine_results.csv")
    
if __name__ == "__main__":
    run_sample_portfolio()

