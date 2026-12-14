# -*- coding: utf-8 -*-
"""
HSI Morning Momentum Strategy - Backtrader

Strategy: Buy HSI Futures (HIA Index) when morning session (9:15am-12:00pm HKT)
shows strong upward momentum with minimal retracement.

Entry Conditions:
- Morning session price rises with minimal retracement
- Retracement from high < threshold (default 20%)
- Minimum momentum threshold met (default 0.5%)

Exit Conditions:
- End of morning session (12:00pm)
- Stop-loss (configurable)
- Take-profit (configurable)

Ticker: HIA Index (Hang Seng Index Futures)
"""

import backtrader as bt
from datetime import time, datetime, timezone
import inspect
import pandas as pd
import numpy as np
import logging

from src.data import dao, unified_dao
from src.data.access.context import snapshot_context
from src.data.access.requests import DatasetRequest
from src.data.access.types import AccessPolicy

logger = logging.getLogger(__name__)

_HSI_ALLOWED_TABLES = frozenset({'HIA Index', 'HSI Index', 'HSIF00', 'minute_prices', 'daily_prices'})

def _validate_hsi_table(table_name: str) -> str:
    if table_name not in _HSI_ALLOWED_TABLES:
        raise ValueError(f"Table '{table_name}' not in allowlist for HSI data")
    return table_name
class HSIMorningMomentum(bt.Strategy):
    """
    Hang Seng Index Futures Morning Session Momentum Strategy
    
    Monitors the morning trading session (9:15am - 12:00pm HKT) and enters
    long positions when price shows strong upward momentum with minimal retracement.
    """
    
    params = (
        # Session times (HKT - UTC+8)
        ('session_start', time(9, 15)),   # Morning session start
        ('session_end', time(12, 0)),     # Morning session end
        
        # Entry parameters
        ('min_momentum', 0.005),          # Minimum 0.5% move up to enter
        ('max_retracement', 0.20),       # Max 20% retracement from high
        ('lookback_bars', 30),            # Bars to calculate momentum
        
        # Exit parameters
        ('exit_at_session_end', True),   # Close at 12:00pm
        ('stop_loss', 0.015),              # 1.5% stop loss
        ('take_profit', 0.025),           # 2.5% take profit
        
        # Position sizing
        ('max_position', 1.0),            # Max 100% of capital
        
        # Debug
        ('printlog', True),
    )
    
    def __init__(self):
        # Keep track of close price
        self.dataclose = self.datas[0].close
        
        # Session tracking
        self.in_morning_session = False
        self.session_high = None
        self.session_open = None
        self.session_start_bar = None
        
        # Track orders
        self.order = None
        
        # Indicators
        self.momentum = bt.indicators.Momentum(
            self.datas[0], period=self.params.lookback_bars
        )
        
        # For tracking morning session data
        self.morning_data = []
        
    def log(self, txt, dt=None):
        if self.params.printlog:
            dt = dt or self.datas[0].datetime.datetime(0)
            print(f'{dt.isoformat()} - {txt}')
    
    def notify_order(self, order):
        if order.status in [order.Submitted, order.Accepted]:
            return
            
        if order.status in [order.Completed]:
            if order.isbuy():
                self.log(f'BUY EXECUTED, Price: {order.executed.price:.2f}')
            else:
                self.log(f'SELL EXECUTED, Price: {order.executed.price:.2f}')
                
        elif order.status in [order.Canceled, order.Margin, order.Rejected]:
            self.log('Order Canceled/Margin/Rejected')
            
        self.order = None
    
    def notify_trade(self, trade):
        if not trade.isclosed:
            return
        self.log(f'TRADE PROFIT, GROSS: {trade.pnl:.2f}, NET: {trade.pnlcomm:.2f}')
    
    def is_morning_session(self, datetime_val):
        """Check if current time is in morning session"""
        current_time = datetime_val.time()
        return self.params.session_start <= current_time < self.params.session_end
    
    def is_session_end(self, datetime_val):
        """Check if current bar is at session end"""
        current_time = datetime_val.time()
        # Check if we're at the last bar before session end
        return current_time >= self.params.session_end
    
    def calculate_retracement(self):
        """Calculate retracement from session high"""
        if self.session_high is None or self.session_open is None:
            return 1.0  # Max retracement if no session data
            
        current_price = self.dataclose[0]
        high = self.session_high
        open_price = self.session_open
        
        total_move = high - open_price
        if total_move <= 0:
            return 1.0
            
        retracement = (high - current_price) / total_move
        return max(0, retracement)
    
    def calculate_momentum(self):
        """Calculate morning session momentum"""
        if self.session_open is None:
            return 0
            
        current_price = self.dataclose[0]
        momentum = (current_price - self.session_open) / self.session_open
        return momentum
    
    def next(self):
        # Get current datetime
        current_dt = self.datas[0].datetime.datetime(0)
        current_time = current_dt.time()
        
        # Check if we're in morning session
        in_session = self.is_morning_session(current_dt)
        
        # Session start logic
        if in_session and not self.in_morning_session:
            # New morning session - reset tracking
            self.in_morning_session = True
            self.session_open = self.dataclose[0]
            self.session_high = self.datas[0].high[0]
            self.session_start_bar = len(self)
            self.log(f'MORNING SESSION START - Open: {self.session_open:.2f}')
        
        # Update session high
        if self.in_morning_session:
            if self.datas[0].high[0] > self.session_high:
                self.session_high = self.datas[0].high[0]
        
        # Session end logic - close positions
        if self.in_morning_session and self.is_session_end(current_dt):
            self.in_morning_session = False
            self.log(f'MORNING SESSION END - High: {self.session_high:.2f}, Close: {self.dataclose[0]:.2f}')
            
            if self.position:
                self.close()
                self.log('CLOSED POSITION AT SESSION END')
        
        # Skip if we have a pending order
        if self.order:
            return
        
        # Skip if not in morning session
        if not in_session:
            return
        
        # Check entry conditions only if no position
        if not self.position:
            momentum = self.calculate_momentum()
            retracement = self.calculate_retracement()
            
            # Entry signal: strong momentum with minimal retracement
            if (momentum >= self.params.min_momentum and 
                retracement <= self.params.max_retracement):
                
                # Calculate position size
                size = self.position.size
                if size == 0:
                    # Get available cash
                    available_cash = self.broker.getcash()
                    max_size = (available_cash * self.params.max_position) / self.dataclose[0]
                    size = int(max_size)
                    
                    if size > 0:
                        self.buy(size=size)
                        self.log(f'BUY SIGNAL - Momentum: {momentum:.2%}, Retracement: {retracement:.2%}, '
                                f'Price: {self.dataclose[0]:.2f}')
        
        # Position management - check stop loss and take profit
        else:
            current_price = self.dataclose[0]
            entry_price = self.position.price
            
            # Stop loss
            pnl_pct = (current_price - entry_price) / entry_price
            if pnl_pct <= -self.params.stop_loss:
                self.close()
                self.log(f'STOP LOSS HIT - PnL: {pnl_pct:.2%}')
            
            # Take profit
            elif pnl_pct >= self.params.take_profit:
                self.close()
                self.log(f'TAKE PROFIT HIT - PnL: {pnl_pct:.2%}')


class HSIMorningMomentumWithTrend(bt.Strategy):
    """
    Enhanced version: Checks for straight-line momentum using linear regression
    and intrabar momentum confirmation.
    """
    
    params = (
        # Session times
        ('session_start', time(9, 15)),
        ('session_end', time(12, 0)),
        
        # Trend parameters
        ('min_trend_angle', 30),           # Minimum angle for straight line (degrees)
        ('min_r_squared', 0.7),            # R-squared for linear fit
        
        # Momentum
        ('min_momentum', 0.003),           # Minimum 0.3% move
        ('max_retracement', 0.15),         # Max 15% retracement
        
        # Exit
        ('exit_at_session_end', True),
        ('stop_loss', 0.01),               # 1% stop loss
        ('take_profit', 0.02),              # 2% take profit
        
        ('printlog', True),
    )
    
    def __init__(self):
        self.dataclose = self.datas[0].close
        self.datahigh = self.datas[0].high
        self.dataopen = self.datas[0].open
        
        self.in_session = False
        self.session_bars = []
        self.order = None
        
    def log(self, txt, dt=None):
        if self.params.printlog:
            dt = dt or self.datas[0].datetime.datetime(0)
            print(f'{dt} - {txt}')
    
    def notify_order(self, order):
        if order.status in [order.Completed]:
            if order.isbuy():
                self.log(f'BUY @ {order.executed.price:.2f}')
            else:
                self.log(f'SELL @ {order.executed.price:.2f}')
        self.order = None
    
    def is_morning_session(self, dt):
        t = dt.time()
        return self.params.session_start <= t < self.params.session_end
    
    def calculate_trend_strength(self, prices):
        """Calculate trend strength using linear regression"""
        if len(prices) < 5:
            return 0, 0
            
        x = np.arange(len(prices))
        y = np.array(prices)
        
        # Linear regression
        slope, intercept = np.polyfit(x, y, 1)
        
        # Calculate R-squared
        y_pred = slope * x + intercept
        ss_res = np.sum((y - y_pred) ** 2)
        ss_tot = np.sum((y - np.mean(y)) ** 2)
        r_squared = 1 - (ss_res / ss_tot) if ss_tot > 0 else 0
        
        # Calculate angle
        angle = np.degrees(np.arctan(slope / prices[0] * len(prices)))
        
        return angle, r_squared
    
    def next(self):
        dt = self.datas[0].datetime.datetime(0)
        
        # Track session bars
        if self.is_morning_session(dt):
            if not self.in_session:
                self.in_session = True
                self.session_bars = []
            
            self.session_bars.append({
                'close': self.dataclose[0],
                'high': self.datahigh[0],
                'open': self.dataopen[0],
                'idx': len(self)
            })
        else:
            if self.in_session:
                self.in_session = False
                self.session_bars = []
        
        # Session end - close positions
        if self.params.exit_at_session_end and self.position:
            if dt.time() >= self.params.session_end:
                self.close()
                self.log('SESSION END - CLOSED POSITION')
                return
        
        if self.order:
            return
        
        # Entry logic
        if not self.position and len(self.session_bars) >= 10:
            closes = [b['close'] for b in self.session_bars]
            
            # Calculate momentum
            session_open = self.session_bars[0]['open']
            current_close = self.dataclose[0]
            session_high = max(b['high'] for b in self.session_bars)
            
            momentum = (current_close - session_open) / session_open
            retracement = (session_high - current_close) / (session_high - session_open) if session_high > session_open else 1
            
            # Calculate trend
            angle, r_sq = self.calculate_trend_strength(closes[-10:])
            
            # Entry signal
            if (momentum >= self.params.min_momentum and
                retracement <= self.params.max_retracement and
                angle >= self.params.min_trend_angle and
                r_sq >= self.params.min_r_squared):
                
                size = int(self.broker.getcash() / self.dataclose[0] * 0.95)
                if size > 0:
                    self.buy(size=size)
                    self.log(f'BUY - Momentum: {momentum:.2%}, Retracement: {retracement:.2%}, '
                            f'Angle: {angle:.1f} deg, R2: {r_sq:.2f}')
        
        # Exit logic
        elif self.position:
            pnl = (self.dataclose[0] - self.position.price) / self.position.price
            
            if pnl <= -self.params.stop_loss:
                self.close()
                self.log(f'STOP LOSS: {pnl:.2%}')
            elif pnl >= self.params.take_profit:
                self.close()
                self.log(f'TAKE PROFIT: {pnl:.2%}')


# ============================================================================
# Data Loading Functions
# ============================================================================

def _resolve_hsi_cutoff(end_date=None, knowledge_cutoff: datetime | None = None) -> datetime:
    if knowledge_cutoff is not None:
        ts = pd.Timestamp(knowledge_cutoff).to_pydatetime()
        return ts.replace(tzinfo=timezone.utc) if ts.tzinfo is None else ts.astimezone(timezone.utc)
    if end_date is not None:
        end_d = pd.Timestamp(end_date).date()
        return datetime(end_d.year, end_d.month, end_d.day, 23, 59, 59, tzinfo=timezone.utc)
    return datetime.now(timezone.utc)


def _load_hsi_dataset_backtest(dataset_id: str, filters: dict, cutoff: datetime):
    req = DatasetRequest(
        dataset_id=dataset_id,
        filters=filters,
        policy=AccessPolicy.BACKTEST,
        knowledge_cutoff=cutoff,
    )
    load_fn = unified_dao.datasets.load
    params = inspect.signature(load_fn).parameters
    accepts_kwargs = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
    if accepts_kwargs or "request" in params or "policy" in params:
        return load_fn(req)
    with snapshot_context(policy=AccessPolicy.BACKTEST, knowledge_cutoff=cutoff):
        return load_fn(dataset_id, filters=filters)


def load_hsi_data_from_bloomberg(ticker='HIA Index', days=365, *, end_date=None, knowledge_cutoff=None):
    """Load the latest canonical HSI history after provider ingestion."""
    return load_hsi_data_from_database(
        ticker,
        limit=max(days * 66, 1),
        end_date=end_date,
        knowledge_cutoff=knowledge_cutoff,
    )


def load_hsi_data_from_csv(filepath):
    """Load HSI data from CSV file"""
    df = pd.read_csv(filepath, parse_dates=['datetime'], index_col='datetime')
    return df


def load_hsi_data_from_database(
    table_name='HIA Index',
    limit=5000,
    *,
    end_date=None,
    knowledge_cutoff: datetime | None = None,
):
    """Load canonical HSI minute data through unified_dao under BACKTEST policy."""
    symbol = _validate_hsi_table(table_name)
    cutoff = _resolve_hsi_cutoff(end_date=end_date, knowledge_cutoff=knowledge_cutoff)
    df = _load_hsi_dataset_backtest(
        "market.intraday.recent",
        {"symbol": symbol, "limit": limit},
        cutoff,
    ).require_usable()
    df = df.rename(columns={"trade_time": "datetime"}).copy()
    df['datetime'] = pd.to_datetime(df['datetime'])
    df = df.set_index('datetime').sort_index()
    df = df[['open_price', 'high_price', 'low_price', 'close_price', 'volume']]
    df.columns = ['open', 'high', 'low', 'close', 'volume']
    return df


# ============================================================================
# Backtest Execution
# ============================================================================

def _load_hsi_backtest_source(ticker, data_source, csv_path, end_date):
    if data_source == 'bloomberg':
        return load_hsi_data_from_bloomberg(ticker, end_date=end_date)
    if data_source == 'csv':
        if csv_path is None:
            raise ValueError("csv_path is required when data_source='csv'")
        return load_hsi_data_from_csv(csv_path)
    if data_source == 'database':
        return load_hsi_data_from_database(ticker, end_date=end_date)
    if data_source == 'sample':
        return generate_sample_hsi_data()
    raise ValueError(f"Unknown data source: {data_source}")


def _log_hsi_backtest_summary(cerebro, strat) -> None:
    logger.info(f'Final Portfolio Value: {cerebro.broker.getvalue():,.2f}')
    logger.info('\n=== Backtest Results ===')
    logger.info(f"Sharpe Ratio: {strat.analyzers.sharpe.get_analysis().get('sharperatio', 'N/A'):.4f}")
    logger.info(f"Max Drawdown: {strat.analyzers.drawdown.get_analysis().get('max', {}).get('drawdown', 0):.2f}%")
    logger.info(f"Total Return: {strat.analyzers.returns.get_analysis().get('rtot', 0):.2%}")
    trade_analysis = strat.analyzers.trades.get_analysis()
    if 'total' in trade_analysis:
        total_trades = trade_analysis['total'].get('total', 0)
        won_trades = trade_analysis['won'].get('total', 0)
        logger.info(f"Total Trades: {total_trades}")
        logger.info(f"Win Rate: {won_trades/total_trades*100:.1f}%" if total_trades > 0 else "N/A")


def run_backtest(
    ticker='HIA Index',
    data_source='database',  # 'bloomberg', 'csv', 'database', 'sample'
    csv_path=None,
    initial_capital=1000000,
    commission=0.0004,  # HSI futures commission
    start_date=None,
    end_date=None,
    strategy_class=None
):
    """Run backtest for HSI Morning Momentum Strategy."""
    data = _load_hsi_backtest_source(ticker, data_source, csv_path, end_date)
    if start_date:
        data = data[data.index >= pd.Timestamp(start_date)]
    if end_date:
        data = data[data.index <= pd.Timestamp(end_date)]
    logger.info(f"Loaded {len(data)} bars from {data.index[0]} to {data.index[-1]}")

    cerebro = bt.Cerebro()
    cerebro.addstrategy(HSIMorningMomentumWithTrend if strategy_class == 'trend' else HSIMorningMomentum)
    cerebro.adddata(bt.feeds.PandasData(dataname=data))
    cerebro.broker.setcash(initial_capital)
    cerebro.broker.setcommission(commission=commission)
    cerebro.addanalyzer(bt.analyzers.SharpeRatio, _name='sharpe')
    cerebro.addanalyzer(bt.analyzers.DrawDown, _name='drawdown')
    cerebro.addanalyzer(bt.analyzers.Returns, _name='returns')
    cerebro.addanalyzer(bt.analyzers.TradeAnalyzer, _name='trades')

    logger.info(f'\nStarting Portfolio Value: {cerebro.broker.getvalue():,.2f}')
    results = cerebro.run()
    _log_hsi_backtest_summary(cerebro, results[0])
    return cerebro, results


def generate_sample_hsi_data(n_days=100):
    """Generate sample HSI intraday data for testing"""
    rng = np.random.default_rng(42)

    dates = pd.date_range(start='2024-01-01', periods=n_days*30, freq='5min')
    
    # Filter to morning session only (9:15 - 12:00)
    morning_bars = []
    for d in dates:
        if time(9, 15) <= d.time() < time(12, 0):
            morning_bars.append(d)
    
    dates = pd.DatetimeIndex(morning_bars[:n_days*20])

    returns = rng.normal(0.0001, 0.002, len(dates))
    close = 17000 * (1 + returns).cumprod()

    high = close * (1 + np.abs(rng.normal(0, 0.001, len(dates))))
    low = close * (1 - np.abs(rng.normal(0, 0.001, len(dates))))
    open_price = close * (1 + rng.normal(0, 0.0005, len(dates)))

    high = np.maximum(high, close)
    low = np.minimum(low, close)

    volume = rng.integers(1000, 10000, len(dates))
    
    df = pd.DataFrame({
        'open': open_price,
        'high': high,
        'low': low,
        'close': close,
        'volume': volume
    }, index=dates)
    
    return df


# ============================================================================
# Main Execution
# ============================================================================

if __name__ == '__main__':
    import argparse
    
    parser = argparse.ArgumentParser(description='HSI Morning Momentum Backtest')
    parser.add_argument('--ticker', default='HIA Index', help='Ticker symbol')
    parser.add_argument('--data', default='sample', choices=['bloomberg', 'csv', 'database', 'sample'])
    parser.add_argument('--csv', help='CSV file path')
    parser.add_argument('--capital', type=float, default=1000000)
    parser.add_argument('--commission', type=float, default=0.0004)
    parser.add_argument('--strategy', default='basic', choices=['basic', 'trend'])
    
    args = parser.parse_args()
    
    cerebro, results = run_backtest(
        ticker=args.ticker,
        data_source=args.data,
        csv_path=args.csv,
        initial_capital=args.capital,
        commission=args.commission,
        strategy_class=args.strategy
    )

