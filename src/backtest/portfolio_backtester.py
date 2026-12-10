import os
import math
import datetime as dt
import csv
import logging
import statistics

import QuantLib as ql
import pandas as pd

from src.data import dao, unified_dao
from src.data.access.types import AccessPolicy, DataAccessError, DataStatus
from src.pricing.fx_forward_pricer import FXForwardPricer

logger = logging.getLogger(__name__)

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
        initial_capital: float = None,
    ):
        self.start_date = self._coerce_date(start_date)
        self.end_date = self._coerce_date(end_date)
        self._dao = data_access
        self._unified_dao = unified_access if unified_access is not None else data_access
        if hasattr(data_access, "market"):
            self._unified_dao = data_access
        self.data_context = data_context
        self.default_slippage_bps = default_slippage_bps
        self.default_bid_ask_bps = default_bid_ask_bps
        self.initial_capital = initial_capital
        self.data_status: DataStatus = DataStatus.VALID
        self.data_snapshot_ids = {}
        self.trades = []
        self.results = {}
        self.data_cache = {}  # {ticker: {date: price}}
        self._data_cache_start = {}  # {ticker: earliest loaded date}
        self.daily_curves = {}  # {curve_key: curve_handle}

    @staticmethod
    def _coerce_date(val) -> dt.date:
        if isinstance(val, dt.datetime):
            return val.date()
        if isinstance(val, dt.date):
            return val
        if isinstance(val, str):
            return pd.to_datetime(val).date()
        if hasattr(val, "date"):
            return val.date()
        return val

    def add_trade(self, trade_id: str, trade_type: str, specs: dict):
        specs = dict(specs)
        specs['trade_id'] = trade_id
        specs['trade_type'] = trade_type
        t_type = trade_type.lower()
        if 'entry_date' not in specs:
            specs['entry_date'] = self.start_date
        if 'expiry' not in specs and 'expiry_date' in specs:
            specs['expiry'] = specs['expiry_date']
        elif 'expiry' not in specs:
            specs['expiry'] = self.end_date

        if t_type in ('fx', 'fx_spot'):
            specs['trade_type'] = 'FX'
            st = specs.get('spot_ticker') or specs.get('ticker', 'USDCNH Curncy')
            specs['spot_ticker'] = st
            if 'p1m_ticker' not in specs:
                specs['p1m_ticker'] = f"{st[:6]}1M Curncy"
            if 'p3m_ticker' not in specs:
                specs['p3m_ticker'] = f"{st[:6]}3M Curncy"
            if 'contract_rate' not in specs and 'entry_price' in specs:
                specs['contract_rate'] = specs['entry_price']
        elif t_type in ('swap', 'irs'):
            specs['trade_type'] = 'Swap'
            has_any_pillar = any(
                k in specs and specs[k]
                for k in (
                    's1_ticker', 's2_ticker', 's3_ticker', 's5_ticker',
                    's7_ticker', 's10_ticker', 's30_ticker', 'curve_tickers',
                )
            )
            if not has_any_pillar:
                specs['s2_ticker'] = 'USOSFR2 Curncy'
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
            if 'multiplier' not in specs:
                specs['multiplier'] = 50.0

        self.trades.append(specs)

    def _load_ticker_data(self, ticker: str, start_override: dt.date = None):
        """Load one canonical price/rate series into the in-memory cache with alias fallback."""
        req_start = min(self.start_date, start_override) if start_override is not None else self.start_date
        alias_candidates = [ticker]
        if hasattr(self._unified_dao, 'reference') and hasattr(self._unified_dao.reference, 'resolve_canonical'):
            try:
                canonical = self._unified_dao.reference.resolve_canonical(ticker)
                if canonical and canonical not in alias_candidates:
                    alias_candidates.append(canonical)
            except (DataAccessError, KeyError, LookupError, RuntimeError, AttributeError):
                pass

        fallback_map = {
            'USOSFR1 Curncy': ['USSW1 Curncy', 'USGG1YR Index', 'USGG1Y Index'],
            'USOSFR2 Curncy': ['USSW2 Curncy', 'USGG2YR Index', 'USGG2Y Index'],
            'USOSFR3 Curncy': ['USSW3 Curncy', 'USGG3YR Index', 'USGG3Y Index'],
            'USOSFR5 Curncy': ['USSW5 Curncy', 'USGG5YR Index', 'USGG5Y Index'],
            'USOSFR7 Curncy': ['USSW7 Curncy', 'USGG7YR Index', 'USGG7Y Index'],
            'USOSFR10 Curncy': ['USSW10 Curncy', 'USGG10YR Index', 'USGG10Y Index'],
            'USOSFR30 Curncy': ['USSW30 Curncy', 'USGG30YR Index', 'USGG30Y Index'],
            'US0003M Index': ['USGG3M Index', 'USGG3MYR Index'],
            'USSO3Z Curncy': ['USGG3M Index', 'USOSFR1 Curncy', 'USOSFR2 Curncy'],
            'SOFRRATE Index': ['USSO3Z Curncy', 'USGG3M Index', 'USOSFR1 Curncy', 'USOSFR2 Curncy'],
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
                    start=req_start,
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
            except (DataAccessError, KeyError, LookupError, RuntimeError, OSError) as exc:
                if sym == ticker and ticker not in fallback_map:
                    logger.warning("DAO history unavailable for %s: %s", ticker, exc)
                continue

        self._data_cache_start[ticker] = req_start
        if frame is None or getattr(frame, "empty", True):
            self.data_cache.setdefault(ticker, {})
            return

        matched_col = used_sym if used_sym in frame.columns else (ticker if ticker in frame.columns else frame.columns[0])
        series = pd.to_numeric(frame[matched_col], errors="coerce").dropna()
        loaded = {}
        for timestamp, value in series.items():
            ts_date = timestamp.date() if hasattr(timestamp, "date") else timestamp
            loaded[ts_date] = float(value)
        existing = self.data_cache.get(ticker, {})
        existing.update(loaded)
        self.data_cache[ticker] = existing

    def get_historical_price(self, ticker: str, date_val: dt.date) -> float:
        if not ticker:
            return None
        d_coerced = self._coerce_date(date_val)
        # Support optional test injection via self.price_cache ({ticker: Series})
        price_cache = getattr(self, "price_cache", None)
        if isinstance(price_cache, dict) and ticker in price_cache and ticker not in self.data_cache:
            ser = price_cache[ticker]
            if isinstance(ser, pd.Series):
                self.data_cache[ticker] = {
                    (idx.date() if hasattr(idx, "date") else self._coerce_date(idx)): float(val)
                    for idx, val in ser.dropna().items()
                }
            elif isinstance(ser, dict):
                self.data_cache[ticker] = dict(ser)
            self._data_cache_start[ticker] = d_coerced
        cached_start = self._data_cache_start.get(ticker)
        if ticker not in self.data_cache or (cached_start is not None and d_coerced < cached_start):
            s_start = self._coerce_date(self.start_date) if self.start_date else d_coerced
            self._load_ticker_data(ticker, start_override=min(s_start, d_coerced))
        return self.data_cache[ticker].get(d_coerced)

    def _get_price_on_or_before(self, ticker: str, date_val: dt.date, max_lookback_days: int = 10) -> float:
        """Return point-in-time price on date_val or latest trading day <= date_val (no lookahead)."""
        if not ticker:
            return None
        lookback_start = date_val - dt.timedelta(days=max_lookback_days)
        cached_start = self._data_cache_start.get(ticker)
        if ticker not in self.data_cache or (cached_start is not None and lookback_start < cached_start):
            self._load_ticker_data(ticker, start_override=min(self.start_date, lookback_start))
        series_map = self.data_cache.get(ticker, {})
        if date_val in series_map:
            return series_map[date_val]
        for lag in range(1, max_lookback_days + 1):
            candidate = date_val - dt.timedelta(days=lag)
            if candidate in series_map:
                return series_map[candidate]
        return None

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

        self.data_status = DataStatus.VALID
        self.results = {}
        for t in self.trades:
            self.results[t['trade_id']] = {}
            t['_active_contract_rate'] = t.get('contract_rate')
            t['_active_effective_contract_rate'] = None
            t['_active_expiry'] = t.get('expiry')
            t['_active_entry_date'] = t.get('entry_date')
            t['_realized_pnl'] = 0.0
            t['_closed'] = False
            t['_closed_date'] = None
            t['_roll_history'] = []
            t['_data_status'] = DataStatus.VALID

        for d in all_dates:
            for t in self.trades:
                if d < t['entry_date']:
                    continue
                val = self._value_trade(t, d)
                if val is not None and val.get('data_status') != DataStatus.UNAVAILABLE:
                    self.results[t['trade_id']][d] = val

        for t in self.trades:
            self._attribute_pnl(t)

    def _value_trade(self, t: dict, d: dt.date) -> dict:
        t_type = t['trade_type'].lower()
        if t_type == 'fx':
            res = self._value_fx(t, d)
        elif t_type == 'swap':
            res = self._value_swap(t, d)
        elif t_type == 'future':
            res = self._value_future(t, d)
        elif t_type == 'option':
            res = self._value_option(t, d)
        else:
            return None
        if res is not None and res.get('data_status') == DataStatus.UNAVAILABLE:
            return None
        return res

    @staticmethod
    def _parse_fx_pair(spot_ticker: str) -> tuple[str, str]:
        clean = (
            str(spot_ticker or '')
            .upper()
            .replace(' ', '')
            .replace('CURNCY', '')
            .replace('/', '')
            .replace('-', '')
        )
        if len(clean) >= 6:
            return clean[:3], clean[3:6]
        return '', ''

    @staticmethod
    def _interpolate_fx_points(
        days_to_expiry: float,
        p1m: float,
        p3m: float,
        interp_method: str = 'linear',
    ) -> float:
        """Interpolate FX forward points anchoring pts(0) = 0 for 0 <= d < 30."""
        d = float(days_to_expiry)
        if d <= 0.0:
            return 0.0
        if d < 30.0:
            return float(p1m) * (d / 30.0)
        method = (interp_method or 'linear').lower()
        if method == 'flat':
            return float(p1m) if d <= 45.0 else float(p3m)
        if method == 'cubic':
            ratio = max(0.0, (d - 30.0) / 60.0)
            return float(p1m) + (float(p3m) - float(p1m)) * (ratio ** 1.2)
        return float(p1m) + (float(p3m) - float(p1m)) * (d - 30.0) / 60.0

    @staticmethod
    def _fx_points_to_outright(
        spot: float,
        pts: float,
        spot_ticker: str,
        custom_pip_scale: float = None,
    ) -> float:
        if custom_pip_scale is not None:
            return float(spot + (pts / float(custom_pip_scale)))
        return FXForwardPricer.points_to_outright(spot, pts, spot_ticker)

    # -------------------------------------------------------------------------
    # FX Outright Valuation
    # -------------------------------------------------------------------------
    def _value_fx(self, t: dict, d: dt.date) -> dict:
        spot_ticker = t['spot_ticker']
        p1m_ticker = t.get('p1m_ticker') or t.get('pts_1m_ticker')
        p3m_ticker = t.get('p3m_ticker') or t.get('pts_3m_ticker')
        spot = self.get_historical_price(spot_ticker, d)
        p1m = self.get_historical_price(p1m_ticker, d)
        p3m = self.get_historical_price(p3m_ticker, d)

        if spot is None or p1m is None or p3m is None:
            return None
        if spot <= 0.0:
            raise ValueError(f"FX spot rate must be positive for {spot_ticker} on {d}, got {spot}")

        custom_pip_scale = float(t['pip_scale']) if 'pip_scale' in t and t['pip_scale'] is not None else None
        pip_scale = custom_pip_scale if custom_pip_scale is not None else FXForwardPricer.pip_scale(spot_ticker)

        base_ccy, quote_ccy = self._parse_fx_pair(spot_ticker)
        is_usd_base = (base_ccy == 'USD' and quote_ccy != 'USD')
        fx_to_usd = (1.0 / spot) if is_usd_base else 1.0

        # Slippage & Transaction Costs
        slippage_bps = float(t.get('slippage_bps', self.default_slippage_bps))
        bid_ask_bps = float(t.get('bid_ask_spread_bps', self.default_bid_ask_bps))

        # Almgren-Chriss Non-Linear Market Impact Model
        notional = float(t.get('notional', 1_000_000.0))
        adv = float(t.get('adv', 500_000_000.0))
        asset_vol = float(t.get('daily_vol', 0.005))
        gamma = float(t.get('impact_gamma', 0.5 if 'adv' in t else 0.0))

        market_impact_bps = gamma * asset_vol * math.sqrt(max(0.0, notional) / max(1.0, adv)) * 10000.0
        total_cost_factor = (slippage_bps + (bid_ask_bps / 2.0) + market_impact_bps) / 10000.0

        direction = t.get('direction', 'long').lower()
        direction_factor = 1.0 if direction == 'long' else -1.0

        # Retrieve active trade state for roll support
        active_expiry = self._coerce_date(t.get('_active_expiry', t.get('expiry', t.get('expiry_date', d))))
        active_contract_rate = t.get('_active_contract_rate', t.get('contract_rate'))
        old_days_to_expiry = (active_expiry - d).days

        # Curve Interpolation (anchored pts(0) = 0 for 0 <= d < 30)
        interp_method = t.get('interpolation_method', 'linear').lower()
        old_pts = self._interpolate_fx_points(old_days_to_expiry, p1m, p3m, interp_method)
        old_forward_rate = self._fx_points_to_outright(spot, old_pts, spot_ticker, custom_pip_scale)

        # QuantLib Day Counting & OIS Discounting
        ql_d = ql.Date(d.day, d.month, d.year)
        dc = ql.Actual365Fixed()

        funding_rate = t.get('funding_rate')
        if funding_rate is None:
            ois_ticker = t.get('ois_ticker', 'USSO3Z Curncy')
            ois_val = self.get_historical_price(ois_ticker, d)
            if ois_val is None or math.isnan(ois_val):
                funding_rate = 0.0
            else:
                funding_rate = ois_val / 100.0 if abs(ois_val) > 0.5 else ois_val
        else:
            funding_rate = float(funding_rate)

        yield_ts = ql.YieldTermStructureHandle(
            ql.FlatForward(ql_d, ql.QuoteHandle(ql.SimpleQuote(funding_rate)), dc)
        )

        def _discount_for(exp_date: dt.date) -> float:
            if exp_date <= d:
                return 1.0
            ql_exp = ql.Date(exp_date.day, exp_date.month, exp_date.year)
            return float(yield_ts.discount(ql_exp))

        old_discount_factor = _discount_for(active_expiry)

        # Lock initial effective contract rate once (incorporates entry costs only on initial open)
        if t.get('_active_effective_contract_rate') is None:
            if active_contract_rate is None:
                active_contract_rate = old_forward_rate
                t['_active_contract_rate'] = active_contract_rate
            initial_cost_adj = spot * total_cost_factor * direction_factor
            t['_active_effective_contract_rate'] = float(active_contract_rate) + initial_cost_adj
        old_effective_contract_rate = float(t['_active_effective_contract_rate'])

        # Roll Policy Evaluation
        roll_policy = t.get('roll_policy', 'hold_to_expiry').lower()
        roll_days_threshold = int(t.get('roll_days_before_expiry', 3))
        roll_cost_bps = float(t.get('roll_cost_bps', 0.0))
        roll_tenor_days = int(t.get('roll_tenor_days', 30))

        rolled_today = False
        should_roll = (
            roll_policy == 'constant_maturity'
            or (roll_policy == 'auto_roll' and old_days_to_expiry <= roll_days_threshold)
        )

        if should_roll and d < self.end_date:
            rolled_today = True
            old_contract_rate = old_effective_contract_rate
            old_expiry = active_expiry

            # 1. Realize & bank closing MTM P&L of the expiring contract into cumulative realized-PnL ledger
            old_close_npv_quote = (
                direction_factor * (old_forward_rate - old_effective_contract_rate) * notional * old_discount_factor
            )
            old_close_npv = old_close_npv_quote * fx_to_usd
            t['_realized_pnl'] = float(t.get('_realized_pnl', 0.0)) + old_close_npv

            # 2. Price the new contract at new_expiry and apply roll friction ONCE (no double-charged entry cost)
            new_expiry = d + dt.timedelta(days=roll_tenor_days)
            new_days_to_expiry = (new_expiry - d).days
            new_pts = self._interpolate_fx_points(new_days_to_expiry, p1m, p3m, interp_method)
            new_forward_rate = self._fx_points_to_outright(spot, new_pts, spot_ticker, custom_pip_scale)
            new_discount_factor = _discount_for(new_expiry)

            roll_friction = spot * ((roll_cost_bps + market_impact_bps) / 10000.0)
            new_contract_rate = new_forward_rate + (roll_friction * direction_factor)

            t['_active_contract_rate'] = new_contract_rate
            t['_active_effective_contract_rate'] = new_contract_rate
            t['_active_expiry'] = new_expiry
            t['_active_entry_date'] = d

            roll_event = {
                'roll_date': d,
                'old_contract_rate': old_contract_rate,
                'new_contract_rate': new_contract_rate,
                'old_forward_rate': old_forward_rate,
                'new_forward_rate': new_forward_rate,
                'old_expiry': old_expiry,
                'new_expiry': new_expiry,
                'old_close_npv': old_close_npv,
                'realized_pnl_cumulative': t['_realized_pnl'],
                'roll_cost_bps': roll_cost_bps,
                'market_impact_bps': market_impact_bps,
            }
            t.setdefault('_roll_history', []).append(roll_event)

            active_expiry = new_expiry
            days_to_expiry = new_days_to_expiry
            pts = new_pts
            forward_rate = new_forward_rate
            discount_factor = new_discount_factor
            effective_contract_rate = new_contract_rate

            open_npv_quote = (
                direction_factor * (forward_rate - effective_contract_rate) * notional * discount_factor
            )
            open_npv = open_npv_quote * fx_to_usd
            roll_execution_pnl = open_npv
        else:
            days_to_expiry = old_days_to_expiry
            pts = old_pts
            forward_rate = old_forward_rate
            discount_factor = old_discount_factor
            effective_contract_rate = old_effective_contract_rate

            open_npv_quote = (
                direction_factor * (forward_rate - effective_contract_rate) * notional * discount_factor
            )
            open_npv = open_npv_quote * fx_to_usd
            roll_execution_pnl = 0.0

        realized_pnl = float(t.get('_realized_pnl', 0.0))
        npv = realized_pnl + open_npv

        return {
            'spot': spot,
            'p1m': p1m,
            'p3m': p3m,
            'days_to_expiry': days_to_expiry,
            'pts': pts,
            'pip_scale': pip_scale,
            'forward_rate': forward_rate,
            'effective_contract_rate': effective_contract_rate,
            'discount_factor': discount_factor,
            'fx_to_usd': fx_to_usd,
            'is_usd_base': is_usd_base,
            'quote_npv': open_npv_quote,
            'open_npv': open_npv,
            'realized_pnl': realized_pnl,
            'market_impact_bps': market_impact_bps,
            'npv': npv,
            'roll_execution_pnl': roll_execution_pnl,
            'rolled_today': rolled_today,
            'pre_roll_days_to_expiry': old_days_to_expiry,
            'pre_roll_pts': old_pts,
            'pre_roll_discount_factor': old_discount_factor,
            'pre_roll_effective_contract_rate': old_effective_contract_rate,
            'roll_count': len(t.get('_roll_history', [])),
            'data_status': DataStatus.VALID,
        }

    # -------------------------------------------------------------------------
    # Swap Valuation
    # -------------------------------------------------------------------------
    _SWAP_PILLAR_KEYS = (
        (1.0, 's1_ticker'),
        (2.0, 's2_ticker'),
        (3.0, 's3_ticker'),
        (5.0, 's5_ticker'),
        (7.0, 's7_ticker'),
        (10.0, 's10_ticker'),
        (30.0, 's30_ticker'),
    )

    @staticmethod
    def _interpolate_pillar_rate(pillar_rates: dict[float, float], target_years: float) -> float:
        items = sorted(pillar_rates.items(), key=lambda kv: kv[0])
        if not items:
            raise ValueError("Cannot interpolate swap rate from empty pillar set")
        if target_years <= items[0][0]:
            return float(items[0][1])
        if target_years >= items[-1][0]:
            return float(items[-1][1])
        for idx in range(len(items) - 1):
            t0, r0 = items[idx]
            t1, r1 = items[idx + 1]
            if t0 <= target_years <= t1:
                if t1 == t0:
                    return float(r0)
                return float(r0 + (r1 - r0) * (target_years - t0) / (t1 - t0))
        return float(items[-1][1])

    @staticmethod
    def _normalize_rate_decimal(val: float) -> float:
        """Convert percentage rate (e.g. 4.25 -> 0.0425) or decimal rate cleanly."""
        v = float(val)
        return v / 100.0 if abs(v) > 0.25 else v

    def _collect_swap_pillars(self, t: dict, d: dt.date) -> tuple[dict[float, float], dict[float, str]]:
        pillar_tickers: dict[float, str] = {}
        for tenor_yr, key in self._SWAP_PILLAR_KEYS:
            tk = t.get(key)
            if tk:
                pillar_tickers[tenor_yr] = tk
        if isinstance(t.get('curve_tickers'), dict):
            for tenor_yr, tk in t['curve_tickers'].items():
                if not tk:
                    continue
                if isinstance(tenor_yr, str):
                    tok = tenor_yr.strip().upper()
                    if tok.endswith('Y'):
                        t_val = float(tok[:-1])
                    elif tok.endswith('M'):
                        t_val = float(tok[:-1]) / 12.0
                    elif tok.endswith('W'):
                        t_val = float(tok[:-1]) * 7.0 / 365.0
                    elif tok.endswith('D'):
                        t_val = float(tok[:-1]) / 365.0
                    else:
                        t_val = float(tok)
                else:
                    t_val = float(tenor_yr)
                pillar_tickers[t_val] = tk

        pillar_rates: dict[float, float] = {}
        for tenor_yr, tk in sorted(pillar_tickers.items()):
            val = self.get_historical_price(tk, d)
            if val is not None and not math.isnan(val):
                pillar_rates[tenor_yr] = float(val)

        if 10.0 not in pillar_rates and 'usgg10_ticker' in t:
            usgg10 = self.get_historical_price(t['usgg10_ticker'], d)
            if usgg10 is not None and not math.isnan(usgg10):
                pillar_rates[10.0] = float(usgg10) + float(t.get('swap_spread', 0.0))

        return pillar_rates, pillar_tickers

    def _resolve_swap_fixing(
        self,
        t: dict,
        fixing_date: dt.date,
        pillar_tickers: dict[float, str],
        pillar_rates_today: dict[float, float],
        is_ois: bool,
    ) -> float:
        """Resolve historical reset-date fixing dynamically from DAO (zero hardcoded dates/rates)."""
        fixing_ticker = t.get('fixing_ticker')
        if not fixing_ticker and is_ois and t.get('currency', 'USD').upper() == 'USD':
            fixing_ticker = 'SOFRRATE Index'

        if fixing_ticker:
            fv = self._get_price_on_or_before(fixing_ticker, fixing_date, max_lookback_days=15)
            if fv is not None and not math.isnan(fv):
                return self._normalize_rate_decimal(fv)

        # Fall back to shortest available real curve pillar on or before fixing_date
        for tenor_yr in sorted(pillar_tickers.keys()):
            fv = self._get_price_on_or_before(pillar_tickers[tenor_yr], fixing_date, max_lookback_days=15)
            if fv is not None and not math.isnan(fv):
                return self._normalize_rate_decimal(fv)

        # Last resort if fixing_date predates available history in DAO: shortest pillar rate on valuation date
        shortest_tenor = min(pillar_rates_today.keys())
        return float(pillar_rates_today[shortest_tenor]) / 100.0

    def _value_swap(self, t: dict, d: dt.date) -> dict:
        if t.get('_closed', False):
            realized = float(t.get('_realized_pnl', 0.0))
            close_pillars = dict(t.get('_close_pillar_rates', {}))
            return {
                's2': close_pillars.get(2.0),
                's10': close_pillars.get(10.0),
                'pillar_rates': close_pillars,
                'maturity': 0.0,
                'annuity': 0.0,
                'rate_interp': float(t.get('_close_rate', t['fixed_rate'])),
                'open_npv': 0.0,
                'realized_pnl': realized,
                'npv': realized,
                'is_closed': True,
                'closed_today': False,
                'close_cost_pnl': 0.0,
                'entry_cost_pnl': 0.0,
                'data_status': DataStatus.VALID,
            }

        pillar_rates, pillar_tickers = self._collect_swap_pillars(t, d)
        if not pillar_rates:
            return None

        currency_str = str(t.get('currency', 'USD')).upper()
        conv_spec = str(t.get('swap_convention', '')).lower()
        ticker_values = [str(v).upper() for v in pillar_tickers.values()]
        is_ois = (
            conv_spec == 'ois'
            or (
                conv_spec != 'ibor'
                and currency_str == 'USD'
                and (not ticker_values or any(tv.startswith(('USOSFR', 'USSO')) for tv in ticker_values))
            )
        )

        if currency_str == 'HKD':
            cal = ql.HongKong()
            dc = ql.Actual365Fixed()
            ql_ccy = ql.HKDCurrency()
            fixed_freq = ql.Quarterly
            fixed_period = ql.Period(3, ql.Months)
            float_period = ql.Period(3, ql.Months)
            settlement_days = 0
            ibor_name = "HIBOR3M"
        elif is_ois:
            _sofr_ref = ql.Sofr()
            cal = _sofr_ref.fixingCalendar()
            dc = _sofr_ref.dayCounter()
            ql_ccy = ql.USDCurrency()
            fixed_freq = ql.Annual
            fixed_period = ql.Period(1, ql.Years)
            float_period = ql.Period(3, ql.Months)
            settlement_days = 2
            ibor_name = "SOFR"
        else:
            cal = ql.UnitedStates(ql.UnitedStates.GovernmentBond)
            dc = ql.Actual365Fixed()
            ql_ccy = ql.USDCurrency()
            fixed_freq = ql.Semiannual
            fixed_period = ql.Period(6, ql.Months)
            float_period = ql.Period(3, ql.Months)
            settlement_days = 2
            ibor_name = "USD3M"

        ql_d = ql.Date(d.day, d.month, d.year)
        ql.Settings.instance().evaluationDate = ql_d

        days_elapsed = (d - t['entry_date']).days
        remaining_maturity = max(0.0, float(t['tenor']) - (days_elapsed / 365.25))
        factor = 1.0 if t['type'].lower() == 'payer' else -1.0
        notional = float(t['notional'])

        ql_entry = ql.Date(t['entry_date'].day, t['entry_date'].month, t['entry_date'].year)
        settlement_date = cal.advance(ql_entry, 2, ql.Days)
        tenor_val = float(t['tenor'])
        if abs(tenor_val - round(tenor_val)) < 1e-6:
            tenor_period = ql.Period(int(round(tenor_val)), ql.Years)
        else:
            tenor_period = ql.Period(max(1, int(round(tenor_val * 12.0))), ql.Months)
        maturity_date = cal.advance(settlement_date, tenor_period)

        # Handle matured swap cleanly
        if maturity_date <= ql_d:
            rate_interp = self._interpolate_pillar_rate(pillar_rates, 0.0)
            return {
                's2': pillar_rates.get(2.0),
                's10': pillar_rates.get(10.0),
                'pillar_rates': dict(pillar_rates),
                'maturity': 0.0,
                'annuity': 0.0,
                'rate_interp': rate_interp,
                'open_npv': 0.0,
                'realized_pnl': float(t.get('_realized_pnl', 0.0)),
                'npv': float(t.get('_realized_pnl', 0.0)),
                'is_closed': True,
                'closed_today': False,
                'close_cost_pnl': 0.0,
                'entry_cost_pnl': 0.0,
                'data_status': DataStatus.VALID,
            }

        # Bootstrap discount curve using OISRateHelper (OIS) or SwapRateHelper (IBOR)
        sorted_pillars = tuple(sorted((float(k), float(v)) for k, v in pillar_rates.items()))
        curve_key = (d, currency_str, is_ois, sorted_pillars)
        if curve_key in getattr(self, 'daily_curves', {}):
            curve_handle = self.daily_curves[curve_key]
        else:
            helpers = []
            if is_ois:
                ois_boot_index = ql.Sofr()
                for tenor_yr, r_pct in sorted_pillars:
                    p = (
                        ql.Period(int(round(tenor_yr)), ql.Years)
                        if abs(tenor_yr - round(tenor_yr)) < 1e-6
                        else ql.Period(max(1, int(round(tenor_yr * 12.0))), ql.Months)
                    )
                    helpers.append(
                        ql.OISRateHelper(
                            2,
                            p,
                            ql.QuoteHandle(ql.SimpleQuote(r_pct / 100.0)),
                            ois_boot_index,
                        )
                    )
            else:
                ibor_boot_index = ql.IborIndex(
                    ibor_name,
                    float_period,
                    settlement_days,
                    ql_ccy,
                    cal,
                    ql.ModifiedFollowing,
                    False,
                    dc,
                )
                for tenor_yr, r_pct in sorted_pillars:
                    p = (
                        ql.Period(int(round(tenor_yr)), ql.Years)
                        if abs(tenor_yr - round(tenor_yr)) < 1e-6
                        else ql.Period(max(1, int(round(tenor_yr * 12.0))), ql.Months)
                    )
                    helpers.append(
                        ql.SwapRateHelper(
                            ql.QuoteHandle(ql.SimpleQuote(r_pct / 100.0)),
                            p,
                            cal,
                            fixed_freq,
                            ql.ModifiedFollowing,
                            dc,
                            ibor_boot_index,
                        )
                    )

            try:
                curve = ql.PiecewiseLogLinearDiscount(ql_d, helpers, dc)
                curve.enableExtrapolation()
                curve_handle = ql.YieldTermStructureHandle(curve)
            except RuntimeError as exc:
                logger.warning("QuantLib curve bootstrap failed on %s for %s: %s", d, t.get('trade_id'), exc)
                self.data_status = DataStatus.UNAVAILABLE
                t['_data_status'] = DataStatus.UNAVAILABLE
                return None

            if not hasattr(self, 'daily_curves'):
                self.daily_curves = {}
            self.daily_curves[curve_key] = curve_handle

        # Slippage & Transaction Costs for Swaps (in bps)
        slippage_bps = float(t.get('slippage_bps', self.default_slippage_bps))
        bid_ask_bps = float(t.get('bid_ask_spread_bps', self.default_bid_ask_bps))
        total_swap_cost_rate = (slippage_bps + bid_ask_bps / 2.0) / 10000.0
        effective_fixed_rate = (float(t['fixed_rate']) / 100.0) + (total_swap_cost_rate * factor)

        fixed_schedule = ql.Schedule(
            settlement_date,
            maturity_date,
            fixed_period,
            cal,
            ql.ModifiedFollowing,
            ql.ModifiedFollowing,
            ql.DateGeneration.Forward,
            False,
        )

        try:
            if is_ois:
                ois_index = ql.Sofr(curve_handle)
                ql_swap_type = (
                    ql.OvernightIndexedSwap.Payer
                    if t['type'].lower() == 'payer'
                    else ql.OvernightIndexedSwap.Receiver
                )
                swap = ql.OvernightIndexedSwap(
                    ql_swap_type,
                    notional,
                    fixed_schedule,
                    effective_fixed_rate,
                    dc,
                    ois_index,
                )
                # Dynamically attach historical overnight fixings for all coupon reset dates <= ql_d
                for cf in swap.overnightLeg():
                    cpn = ql.as_overnight_indexed_coupon(cf)
                    if cpn is None:
                        continue
                    for fd_ql in cpn.fixingDates():
                        if fd_ql <= ql_d and ois_index.isValidFixingDate(fd_ql):
                            fd_py = dt.date(fd_ql.year(), fd_ql.month(), fd_ql.dayOfMonth())
                            fix_val = self._resolve_swap_fixing(t, fd_py, pillar_tickers, pillar_rates, is_ois=True)
                            ois_index.addFixing(fd_ql, fix_val, True)
            else:
                floating_schedule = ql.Schedule(
                    settlement_date,
                    maturity_date,
                    float_period,
                    cal,
                    ql.ModifiedFollowing,
                    ql.ModifiedFollowing,
                    ql.DateGeneration.Forward,
                    False,
                )
                index = ql.IborIndex(
                    ibor_name,
                    float_period,
                    settlement_days,
                    ql_ccy,
                    cal,
                    ql.ModifiedFollowing,
                    False,
                    dc,
                    curve_handle,
                )
                # Dynamically attach historical reset-date fixings for all past/current floating coupons
                for cf in ql.IborLeg([notional], floating_schedule, index):
                    cpn = ql.as_floating_rate_coupon(cf)
                    if cpn is not None and cpn.fixingDate() <= ql_d:
                        fd_ql = cpn.fixingDate()
                        fd_py = dt.date(fd_ql.year(), fd_ql.month(), fd_ql.dayOfMonth())
                        fix_val = self._resolve_swap_fixing(t, fd_py, pillar_tickers, pillar_rates, is_ois=False)
                        index.addFixing(fd_ql, fix_val, True)

                ql_swap_type = ql.VanillaSwap.Payer if t['type'].lower() == 'payer' else ql.VanillaSwap.Receiver
                swap = ql.VanillaSwap(
                    ql_swap_type,
                    notional,
                    fixed_schedule,
                    effective_fixed_rate,
                    dc,
                    floating_schedule,
                    index,
                    0.0,
                    dc,
                )

            swap.setPricingEngine(ql.DiscountingSwapEngine(curve_handle))
            open_npv = float(swap.NPV())
            rate_interp = float(swap.fairRate()) * 100.0
            annuity = abs(float(swap.fixedLegBPS())) / (notional * 1e-4) if notional > 0.0 else 0.0
        except RuntimeError as exc:
            logger.warning("QuantLib swap valuation failed on %s for %s: %s", d, t.get('trade_id'), exc)
            self.data_status = DataStatus.UNAVAILABLE
            t['_data_status'] = DataStatus.UNAVAILABLE
            return None

        entry_cost_pnl = -total_swap_cost_rate * notional * annuity

        # Check explicit close/rebalance exit_date
        exit_date = t.get('exit_date')
        closed_today = False
        close_cost_pnl = 0.0
        if exit_date is not None and d >= exit_date:
            closed_today = True
            close_ba_bps = float(t.get('close_bid_ask_bps', bid_ask_bps))
            close_slip_bps = float(t.get('close_slippage_bps', slippage_bps))
            close_cost_rate = (close_slip_bps + close_ba_bps / 2.0) / 10000.0
            close_cost_pnl = -close_cost_rate * notional * annuity
            realized = open_npv + close_cost_pnl
            t['_realized_pnl'] = realized
            t['_closed'] = True
            t['_closed_date'] = d
            t['_close_rate'] = rate_interp
            t['_close_pillar_rates'] = dict(pillar_rates)
            return {
                's2': pillar_rates.get(2.0),
                's10': pillar_rates.get(10.0),
                'pillar_rates': dict(pillar_rates),
                'maturity': remaining_maturity,
                'annuity': annuity,
                'rate_interp': rate_interp,
                'open_npv': 0.0,
                'realized_pnl': realized,
                'npv': realized,
                'is_closed': True,
                'closed_today': True,
                'close_cost_pnl': close_cost_pnl,
                'entry_cost_pnl': entry_cost_pnl,
                'data_status': DataStatus.VALID,
            }

        return {
            's2': pillar_rates.get(2.0),
            's10': pillar_rates.get(10.0),
            'pillar_rates': dict(pillar_rates),
            'maturity': remaining_maturity,
            'annuity': annuity,
            'rate_interp': rate_interp,
            'open_npv': open_npv,
            'realized_pnl': float(t.get('_realized_pnl', 0.0)),
            'npv': open_npv,
            'is_closed': False,
            'closed_today': closed_today,
            'close_cost_pnl': close_cost_pnl,
            'entry_cost_pnl': entry_cost_pnl,
            'data_status': DataStatus.VALID,
        }

    # -------------------------------------------------------------------------
    # Futures Valuation
    # -------------------------------------------------------------------------
    def _value_future(self, t: dict, d: dt.date) -> dict:
        spot = self.get_historical_price(t['spot_ticker'], d)
        rf = self.get_historical_price(t['rf_ticker'], d)
        market_fut = self.get_historical_price(t['fut_ticker'], d)

        if spot is None:
            return None
        if rf is None and market_fut is None:
            return None
        rf_rate = (float(rf) / 100.0) if rf is not None else 0.0

        # Use QuantLib exact daycount
        ql_d = ql.Date(d.day, d.month, d.year)
        ql_expiry = ql.Date(t['expiry'].day, t['expiry'].month, t['expiry'].year)
        dc = ql.Actual365Fixed()
        tau = max(0.0, dc.yearFraction(ql_d, ql_expiry)) if ql_expiry > ql_d else 0.0

        div_yield = float(t.get('div_yield', 0.015))
        calc_fut = spot * math.exp((rf_rate - div_yield) * tau)
        price = market_fut if market_fut is not None else calc_fut

        num_contracts = t.get('num_contracts', 1)
        multiplier = float(t.get('multiplier', 1.0))
        tick_size = float(t.get('tick_size', 0.25))
        entry_price = t.get('entry_price')
        if entry_price is None:
            entry_price = price
            t['entry_price'] = entry_price

        total_notional = spot * multiplier * num_contracts
        initial_margin_total = float(t.get('initial_margin', 0.0)) * num_contracts
        cost_of_carry = spot * (math.exp((rf_rate - div_yield) * tau) - 1.0)
        ticks_gained = (price - entry_price) / tick_size if tick_size else 0.0
        npv = (price - entry_price) * multiplier * num_contracts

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
            'data_status': DataStatus.VALID,
        }

    # -------------------------------------------------------------------------
    # Option Valuation
    # -------------------------------------------------------------------------
    def _resolve_option_vol(self, t: dict, d: dt.date) -> tuple[float | None, str | None]:
        """Resolve real option volatility from DAO implied vol or historical realized vol.

        Never fabricates synthetic volatility (e.g. sin waves or static defaults).
        Returns (None, None) when unavailable so callers fail closed with DataStatus.UNAVAILABLE.
        """
        # 1. Explicit or index-mapped implied vol ticker from DAO
        vol_ticker = t.get('vol_ticker') or t.get('iv_ticker')
        if not vol_ticker and str(t.get('spot_ticker', '')).upper().startswith('SPX'):
            vol_ticker = 'VIX Index'

        if vol_ticker:
            iv_raw = self.get_historical_price(vol_ticker, d)
            if iv_raw is not None and math.isfinite(iv_raw) and iv_raw > 0.0:
                iv = float(iv_raw) / 100.0 if float(iv_raw) > 1.0 else float(iv_raw)
                return iv, 'implied_vol'

        # 2. Historical realized volatility computed from DAO spot history <= d
        spot_ticker = t['spot_ticker']
        window = int(t.get('realized_vol_window', 21))
        min_obs = int(t.get('min_vol_obs', 5))
        lookback_calendar_days = max(window * 2, 45)
        needed_start = d - dt.timedelta(days=lookback_calendar_days)
        cached_start = self._data_cache_start.get(spot_ticker)
        if spot_ticker not in self.data_cache or (cached_start is not None and needed_start < cached_start):
            self._load_ticker_data(spot_ticker, start_override=min(self.start_date, needed_start))

        spot_series = self.data_cache.get(spot_ticker, {})
        hist_dates = sorted(dt_k for dt_k in spot_series.keys() if dt_k <= d)
        if len(hist_dates) >= min_obs + 1:
            recent_dates = hist_dates[-(window + 1):]
            prices = [spot_series[dt_k] for dt_k in recent_dates]
            log_returns = [
                math.log(prices[idx] / prices[idx - 1])
                for idx in range(1, len(prices))
                if prices[idx] > 0.0 and prices[idx - 1] > 0.0
            ]
            if len(log_returns) >= min_obs:
                rv = statistics.stdev(log_returns) * math.sqrt(252.0)
                if math.isfinite(rv) and rv > 0.0:
                    return float(rv), 'realized_vol'

        return None, None

    def _value_option(self, t: dict, d: dt.date) -> dict:
        spot = self.get_historical_price(t['spot_ticker'], d)
        rf = self.get_historical_price(t['rf_ticker'], d)

        if spot is None or rf is None:
            return None
        if 'strike' not in t or t['strike'] is None:
            raise ValueError(f"Option trade {t.get('trade_id')} requires a valid strike")

        rf_rate = float(rf) / 100.0
        multiplier = float(t.get('multiplier', 100.0))
        num_contracts = t.get('num_contracts', 1)
        scale = multiplier * num_contracts

        ql_d = ql.Date(d.day, d.month, d.year)
        ql_expiry = ql.Date(t['expiry'].day, t['expiry'].month, t['expiry'].year)
        ql.Settings.instance().evaluationDate = ql_d

        if ql_expiry <= ql_d:
            payoff = (
                max(0.0, spot - float(t['strike']))
                if t.get('option_type', 'call').lower() == 'call'
                else max(0.0, float(t['strike']) - spot)
            )
            return {
                'spot': spot, 'rf': rf_rate, 'vol': 0.0, 'vol_source': 'expired',
                'price': payoff, 'npv': payoff * scale, 'num_contracts': num_contracts,
                'delta': 0.0, 'gamma': 0.0, 'vega': 0.0, 'theta': 0.0, 'rho': 0.0,
                'data_status': DataStatus.VALID,
            }

        vol, vol_source = self._resolve_option_vol(t, d)
        if vol is None or not math.isfinite(vol) or vol <= 0.0:
            self.data_status = DataStatus.UNAVAILABLE
            t['_data_status'] = DataStatus.UNAVAILABLE
            t['_data_status_reason'] = f"Option volatility unavailable from DAO for {t['spot_ticker']} on {d}"
            return {
                'spot': spot,
                'rf': rf_rate,
                'vol': None,
                'vol_source': None,
                'price': None,
                'npv': None,
                'num_contracts': num_contracts,
                'delta': None,
                'gamma': None,
                'vega': None,
                'theta': None,
                'rho': None,
                'data_status': DataStatus.UNAVAILABLE,
            }

        dc = ql.Actual365Fixed()
        cal = ql.UnitedStates(ql.UnitedStates.Settlement)

        # Build standard Black-Scholes process in QuantLib
        spot_handle = ql.QuoteHandle(ql.SimpleQuote(spot))
        rate_ts = ql.YieldTermStructureHandle(ql.FlatForward(ql_d, ql.QuoteHandle(ql.SimpleQuote(rf_rate)), dc))
        div_ts = ql.YieldTermStructureHandle(
            ql.FlatForward(ql_d, ql.QuoteHandle(ql.SimpleQuote(float(t.get('div_yield', 0.015)))), dc)
        )
        vol_ts = ql.BlackVolTermStructureHandle(ql.BlackConstantVol(ql_d, cal, ql.QuoteHandle(ql.SimpleQuote(vol)), dc))

        bs_process = ql.BlackScholesMertonProcess(spot_handle, div_ts, rate_ts, vol_ts)
        engine = ql.AnalyticEuropeanEngine(bs_process)

        option_type = ql.Option.Call if t.get('option_type', 'call').lower() == 'call' else ql.Option.Put
        payoff = ql.PlainVanillaPayoff(option_type, float(t['strike']))
        exercise = ql.EuropeanExercise(ql_expiry)

        option = ql.VanillaOption(payoff, exercise)
        option.setPricingEngine(engine)

        try:
            price = float(option.NPV())
            delta = float(option.delta())
            gamma = float(option.gamma())
            vega = float(option.vega())
            theta = float(option.theta())
            rho = float(option.rho())
        except RuntimeError as exc:
            logger.warning("QuantLib option pricing failed on %s for %s: %s", d, t.get('trade_id'), exc)
            self.data_status = DataStatus.UNAVAILABLE
            t['_data_status'] = DataStatus.UNAVAILABLE
            return {
                'spot': spot, 'rf': rf_rate, 'vol': vol, 'vol_source': vol_source,
                'price': None, 'npv': None, 'num_contracts': num_contracts,
                'delta': None, 'gamma': None, 'vega': None, 'theta': None, 'rho': None,
                'data_status': DataStatus.UNAVAILABLE,
            }

        npv = price * scale

        return {
            'spot': spot,
            'rf': rf_rate,
            'vol': vol,
            'vol_source': vol_source,
            'price': price,
            'npv': npv,
            'num_contracts': num_contracts,
            'delta': delta,
            'gamma': gamma,
            'vega': vega,
            'theta': theta,
            'rho': rho,
            'data_status': DataStatus.VALID,
        }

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
                    entry_cost = float(curr.get('entry_cost_pnl', 0.0))
                    close_cost = float(curr.get('close_cost_pnl', 0.0)) if curr.get('closed_today') else 0.0
                    curr['daily_pnl'] = entry_cost + close_cost
                    curr['pnl_shift'] = curr['pnl_rolldown'] = curr['pnl_decay'] = 0.0
                    curr['pnl_residual'] = entry_cost + close_cost
                elif t_type == 'future':
                    curr['daily_pnl'] = 0.0
                    curr['pnl_spot'] = curr['pnl_rate'] = curr['pnl_time'] = curr['pnl_residual'] = 0.0
                elif t_type == 'option':
                    curr['daily_pnl'] = 0.0
                    curr['pnl_delta'] = curr['pnl_gamma'] = curr['pnl_vega'] = curr['pnl_theta'] = curr['pnl_rho'] = curr['pnl_residual'] = 0.0
            else:
                prev_d = dates[i - 1]
                prev = self.results[trade_id][prev_d]
                total_pnl = curr['npv'] - prev['npv']
                curr['daily_pnl'] = total_pnl

                if t_type == 'fx':
                    direction_factor = 1.0 if t.get('direction', 'long').lower() == 'long' else -1.0
                    notional = float(t.get('notional', 1_000_000.0))
                    pip_scale = float(curr.get('pip_scale', FXForwardPricer.pip_scale(t['spot_ticker'])))
                    interp_method = t.get('interpolation_method', 'linear').lower()

                    if curr.get('rolled_today', False):
                        eff_days = curr['pre_roll_days_to_expiry']
                        eff_pts = curr['pre_roll_pts']
                        eff_df = curr['pre_roll_discount_factor']
                        eff_k = curr['pre_roll_effective_contract_rate']
                    else:
                        eff_days = curr['days_to_expiry']
                        eff_pts = curr['pts']
                        eff_df = curr['discount_factor']
                        eff_k = curr['effective_contract_rate']

                    prev_df = float(prev.get('discount_factor', 1.0))
                    fx_to_usd = float(curr.get('fx_to_usd', 1.0))
                    is_usd_base = bool(curr.get('is_usd_base', False))

                    if is_usd_base:
                        # Exact spot revaluation in USD holding prev forward points & DF fixed
                        pnl_spot = (
                            direction_factor
                            * notional
                            * prev_df
                            * (eff_k - (prev['pts'] / pip_scale))
                            * (curr['spot'] - prev['spot'])
                            / (prev['spot'] * curr['spot'])
                        )
                    else:
                        pnl_spot = direction_factor * (curr['spot'] - prev['spot']) * notional * prev_df

                    pts_prev_curve_curr_tenor = self._interpolate_fx_points(
                        eff_days, prev['p1m'], prev['p3m'], interp_method
                    )
                    pnl_carry = (
                        direction_factor
                        * ((pts_prev_curve_curr_tenor - prev['pts']) / pip_scale)
                        * notional
                        * eff_df
                        * fx_to_usd
                    )
                    pnl_shift = (
                        direction_factor
                        * ((eff_pts - pts_prev_curve_curr_tenor) / pip_scale)
                        * notional
                        * eff_df
                        * fx_to_usd
                    )
                    pnl_roll = float(curr.get('roll_execution_pnl', 0.0))

                    curr['pnl_spot'] = pnl_spot
                    curr['pnl_carry'] = pnl_carry
                    curr['pnl_shift'] = pnl_shift
                    curr['pnl_roll'] = pnl_roll
                    curr['pnl_residual'] = total_pnl - (pnl_spot + pnl_carry + pnl_shift + pnl_roll)

                elif t_type == 'swap':
                    if curr.get('is_closed', False) and not curr.get('closed_today', False):
                        curr['daily_pnl'] = 0.0
                        curr['pnl_shift'] = curr['pnl_rolldown'] = curr['pnl_decay'] = curr['pnl_residual'] = 0.0
                        continue

                    prev_pillars = prev.get('pillar_rates')
                    if prev_pillars:
                        rate_prev_curve_curr_tenor = self._interpolate_pillar_rate(prev_pillars, curr['maturity'])
                    elif prev.get('s2') is not None and prev.get('s10') is not None:
                        rate_prev_curve_curr_tenor = self._interpolate_pillar_rate(
                            {2.0: prev['s2'], 10.0: prev['s10']}, curr['maturity']
                        )
                    else:
                        rate_prev_curve_curr_tenor = prev['rate_interp']

                    factor = 1.0 if t['type'].lower() == 'payer' else -1.0
                    notional = float(t['notional'])

                    pnl_shift = (
                        factor * ((curr['rate_interp'] - rate_prev_curve_curr_tenor) / 100.0) * notional * curr['annuity']
                    )
                    pnl_rolldown = (
                        factor * ((rate_prev_curve_curr_tenor - prev['rate_interp']) / 100.0) * notional * curr['annuity']
                    )
                    pnl_decay = (
                        factor
                        * ((prev['rate_interp'] - float(t['fixed_rate'])) / 100.0)
                        * notional
                        * (curr['annuity'] - prev['annuity'])
                    )

                    curr['pnl_shift'] = pnl_shift
                    curr['pnl_rolldown'] = pnl_rolldown
                    curr['pnl_decay'] = pnl_decay
                    curr['pnl_residual'] = total_pnl - (pnl_shift + pnl_rolldown + pnl_decay)

                elif t_type == 'future':
                    num_contracts = curr.get('num_contracts', t.get('num_contracts', 1))
                    contract_scale = float(t['multiplier']) * num_contracts
                    div_yield = float(t.get('div_yield', 0.015))
                    price_spot_move = curr['spot'] * math.exp((prev['rf'] - div_yield) * prev['tau'])
                    pnl_spot = (price_spot_move - prev['price']) * contract_scale

                    price_rate_move = curr['spot'] * math.exp((curr['rf'] - div_yield) * prev['tau'])
                    pnl_rate = (price_rate_move - price_spot_move) * contract_scale

                    pnl_time = (curr['price'] - price_rate_move) * contract_scale

                    curr['pnl_spot'] = pnl_spot
                    curr['pnl_rate'] = pnl_rate
                    curr['pnl_time'] = pnl_time
                    curr['pnl_residual'] = total_pnl - (pnl_spot + pnl_rate + pnl_time)

                elif t_type == 'option':
                    dS = curr['spot'] - prev['spot']
                    dVol = curr['vol'] - prev['vol']
                    dr = curr['rf'] - prev['rf']
                    num_contracts = curr.get('num_contracts', t.get('num_contracts', 1))
                    opt_scale = float(t['multiplier']) * num_contracts

                    pnl_delta = prev['delta'] * dS * opt_scale
                    pnl_gamma = 0.5 * prev['gamma'] * (dS ** 2) * opt_scale
                    pnl_vega = prev['vega'] * dVol * opt_scale
                    pnl_theta = prev['theta'] * (d - prev_d).days * opt_scale / 365.25
                    pnl_rho = prev['rho'] * dr * opt_scale

                    curr['pnl_delta'] = pnl_delta
                    curr['pnl_gamma'] = pnl_gamma
                    curr['pnl_vega'] = pnl_vega
                    curr['pnl_theta'] = pnl_theta
                    curr['pnl_rho'] = pnl_rho
                    curr['pnl_residual'] = total_pnl - (pnl_delta + pnl_gamma + pnl_vega + pnl_theta + pnl_rho)

    @staticmethod
    def _estimate_trade_capital(t: dict) -> float:
        """Estimate gross capital/notional base of a single trade when capital_base is omitted."""
        if t.get('capital_base') is not None:
            return abs(float(t['capital_base']))
        t_type = str(t.get('trade_type', '')).lower()
        if t_type in ('fx', 'swap'):
            return abs(float(t.get('notional', 0.0)))
        if t_type == 'future':
            return abs(
                float(t.get('entry_price', 0.0) or 0.0)
                * float(t.get('multiplier', 1.0))
                * float(t.get('num_contracts', 1))
            )
        if t_type == 'option':
            return abs(
                float(t.get('strike', 0.0) or 0.0)
                * float(t.get('multiplier', 1.0))
                * float(t.get('num_contracts', 1))
            )
        return abs(float(t.get('notional', 0.0)))

    def run_incremental_analysis(self, capital_base: float = None) -> list[dict]:
        '''
        Add incremental return impact analysis workflows for complex multi-leg cross-asset strategies.
        Evaluates the portfolio metrics (Return, Vol, Sharpe) iteratively as each leg is added.
        '''
        results_impact = []
        all_trades = list(self.trades)
        if not all_trades:
            return results_impact

        if capital_base is not None:
            effective_capital = float(capital_base)
        elif self.initial_capital is not None:
            effective_capital = float(self.initial_capital)
        else:
            effective_capital = sum(self._estimate_trade_capital(t) for t in all_trades)

        if effective_capital <= 0.0:
            raise ValueError(
                f"capital_base must be positive for incremental return analysis, got {effective_capital}"
            )

        try:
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

                daily_pnl = df['portfolio_pnl']
                daily_returns = daily_pnl / effective_capital
                total_pnl = float(daily_pnl.sum())
                total_return = total_pnl / effective_capital
                ret_std = float(daily_returns.std()) if len(daily_returns) > 1 else 0.0
                ann_vol = ret_std * math.sqrt(252.0)
                sharpe = (float(daily_returns.mean()) / ret_std * math.sqrt(252.0)) if ret_std > 0.0 else 0.0

                marginal_return = (
                    total_return if not results_impact else (total_return - results_impact[-1]['total_return'])
                )

                results_impact.append({
                    'leg_added': subset[-1]['trade_id'],
                    'capital_base': effective_capital,
                    'total_pnl': total_pnl,
                    'total_return': total_return,
                    'marginal_return': marginal_return,
                    'annualized_vol': ann_vol,
                    'sharpe_ratio': sharpe,
                })
        finally:
            self.trades = all_trades
            self.run_backtest()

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
                base_ccy, quote_ccy = self._parse_fx_pair(trade.get('spot_ticker', ''))
                if base_ccy == 'USD' or quote_ccy == 'USD':
                    native_currencies.add('USD')
                elif quote_ccy:
                    native_currencies.add(quote_ccy)
            else:
                native_currencies.add(str(trade.get('currency', 'USD')).upper())
        requested_currency = str(reporting_currency or 'NATIVE').upper()
        conversion_required = (
            requested_currency != 'NATIVE'
            and (len(native_currencies) != 1 or requested_currency not in native_currencies)
        )
        if self.data_status == DataStatus.UNAVAILABLE:
            data_status = DataStatus.UNAVAILABLE.value
        else:
            data_status = 'NATIVE_UNCONVERTED' if conversion_required else 'COMPLETE'
        rows = []
        cumulative = 0.0
        for aggregate in self.get_aggregated_results():
            spot = carry = curve = roll = residual = 0.0
            signed_notional = 0.0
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
                            if base_spot is None or base_spot <= 0.0:
                                continue
                            shocked_spot = base_spot * (1.0 + s_shock)
                            if shocked_spot <= 0.0:
                                continue
                            p1m_tk = t.get('p1m_ticker')
                            fwd_pts = self.get_historical_price(p1m_tk, val_date) if p1m_tk else 0.0
                            fwd_pts = 0.0 if fwd_pts is None else float(fwd_pts)
                            custom_ps = float(t['pip_scale']) if 'pip_scale' in t and t['pip_scale'] is not None else None
                            fwd_rate = self._fx_points_to_outright(shocked_spot, fwd_pts, spot_ticker, custom_ps)
                            contract_rate = t.get(
                                '_active_effective_contract_rate',
                                t.get('_active_contract_rate', t.get('contract_rate', t.get('entry_price', base_spot))),
                            )
                            direction_factor = 1.0 if t.get('direction', 'long').lower() == 'long' else -1.0
                            base_ccy, quote_ccy = self._parse_fx_pair(spot_ticker)
                            fx_to_usd = (1.0 / shocked_spot) if (base_ccy == 'USD' and quote_ccy != 'USD') else 1.0
                            funding_rate = t.get('funding_rate')
                            if funding_rate is None:
                                ois_val = self.get_historical_price(t.get('ois_ticker', 'USSO3Z Curncy'), val_date)
                                funding_rate = (ois_val / 100.0 if abs(ois_val) > 0.5 else ois_val) if ois_val is not None else 0.0
                            exp_dt = t.get('_active_expiry', t.get('expiry', val_date + dt.timedelta(days=30)))
                            tau_yr = max(0.0, (exp_dt - val_date).days / 365.0)
                            disc = math.exp(-(float(funding_rate) + r_shock) * tau_yr)
                            trade_npv = (
                                direction_factor
                                * (fwd_rate - float(contract_rate))
                                * float(t.get('notional', 1_000_000.0))
                                * disc
                                * fx_to_usd
                            )
                            total_mtm += trade_npv
                            trade_mtms[t['trade_id']] = trade_npv

                        elif t_type == 'option':
                            opt_ticker = t.get('spot_ticker') or t.get('ticker')
                            base_spot = self.get_historical_price(opt_ticker, val_date) if opt_ticker else None
                            if base_spot is None or base_spot <= 0.0:
                                continue
                            base_vol_raw, _ = self._resolve_option_vol(t, val_date)
                            if base_vol_raw is None or base_vol_raw <= 0.0:
                                continue
                            shocked_spot = base_spot * (1.0 + s_shock)
                            strike = float(t.get('strike', base_spot))
                            ql_opt_type = ql.Option.Call if t.get('option_type', 'call').lower() == 'call' else ql.Option.Put
                            base_vol = max(1e-6, base_vol_raw * (1.0 + v_shock))
                            rf_val = self.get_historical_price(t.get('rf_ticker', 'USGG3M Index'), val_date)
                            rf_base = (float(rf_val) / 100.0) if rf_val is not None else 0.0

                            ql_d = ql.Date(val_date.day, val_date.month, val_date.year)
                            exp_dt = t.get('expiry') or t.get('expiry_date') or (val_date + dt.timedelta(days=90))
                            ql_exp = ql.Date(exp_dt.day, exp_dt.month, exp_dt.year)
                            if ql_exp <= ql_d:
                                continue
                            dc = ql.Actual365Fixed()
                            ql.Settings.instance().evaluationDate = ql_d

                            process = ql.BlackScholesMertonProcess(
                                ql.QuoteHandle(ql.SimpleQuote(shocked_spot)),
                                ql.YieldTermStructureHandle(ql.FlatForward(ql_d, float(t.get('div_yield', 0.015)), dc)),
                                ql.YieldTermStructureHandle(ql.FlatForward(ql_d, rf_base + r_shock, dc)),
                                ql.BlackVolTermStructureHandle(ql.BlackConstantVol(ql_d, ql.NullCalendar(), base_vol, dc)),
                            )
                            option = ql.VanillaOption(ql.PlainVanillaPayoff(ql_opt_type, strike), ql.EuropeanExercise(ql_exp))
                            option.setPricingEngine(ql.AnalyticEuropeanEngine(process))
                            opt_npv = option.NPV() * float(t.get('multiplier', 100.0)) * t.get('num_contracts', 1)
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
        'vol_ticker': 'VIX Index',
        'entry_date': dt.date(2026, 5, 22),
        'option_type': 'call',
        'div_yield': 0.015,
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

