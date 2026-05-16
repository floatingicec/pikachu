import backtrader as bt
from datetime import datetime
import pandas as pd
import matplotlib.pyplot as plt
from src.pricing.c_vari import c_vari
import os
import plotly
from backtrader_plotly.plotter import BacktraderPlotly
from backtrader_plotly.scheme import PlotScheme
import logging

logger = logging.getLogger(__name__)
 
# --- 1. Define the Trading Strategy ---
class SimpleMovingAverageStrategy(bt.Strategy):
    """
    A simple strategy that buys when the close price crosses above the
    10-day Simple Moving Average (SMA) and sells when it crosses below.
    """
    params = (
        ('maperiod', 10),  # The period for the Moving Average
        ('maperiod1',20),
        ('printlog', True), # Flag to enable logging
    )

    def log(self, txt, dt=None):
        """Logging function for the strategy"""
        if self.p.printlog:
            dt = dt or self.datas[0].datetime.date(0)
            print(f'{dt.isoformat()}, {txt}')

    def __init__(self):
        # Keep a reference to the close price line of the data feed

        self.dataclose = self.datas[0].close
        # To keep track of pending orders and trade status
        self.order = None
        self.buyprice = None
        self.buycomm = None

        # Calculate the 10-day Simple Moving Average (SMA)
        self.sma = bt.indicators.SimpleMovingAverage(
            self.datas[0], period=self.p.maperiod
        )
        self.sma1 = bt.indicators.SimpleMovingAverage(
            self.datas[0], period=self.p.maperiod1
        )
    def notify_order(self, order):
        """Handles order status notifications (submitted, accepted, executed, canceled, etc.)"""
        if order.status in [order.Submitted, order.Accepted]:
            # Buy/Sell order submitted/accepted to/by broker - Nothing to do
            return

        # Check if an order has been completed
        if order.status in [order.Completed]:
            if order.isbuy():
                self.log(
                    f'BUY EXECUTED, Price: {order.executed.price:.4f}, Cost: {order.executed.value:.4f}, Comm: {order.executed.comm:.4f}'
                )
                self.buyprice = order.executed.price
                self.buycomm = order.executed.comm
            elif order.issell():
                self.log(
                    f'SELL EXECUTED, Price: {order.executed.price:.4f}, Cost: {order.executed.value:.4f}, Comm: {order.executed.comm:.4f}'
                )

            self.bar_executed = len(self)

        elif order.status in [order.Canceled, order.Margin, order.Rejected]:
            self.log('Order Canceled/Margin/Rejected')

        # Clear the pending order reference
        self.order = None

    def notify_trade(self, trade):
        """Logs the profit/loss when a trade is closed"""
        if not trade.isclosed:
            return

        self.log(f'OPERATION PROFIT, Gross: {trade.pnl:.4f}, Net: {trade.pnlcomm:.4f}')

    def next(self):
        """The core trading logic, executed on every new bar"""
        # Simply log the moving average value
        self.log(f'Close: {self.dataclose[0]:.4f}, SMA({self.p.maperiod}): {self.sma[0]:.4f} , SMA({self.p.maperiod1}): {self.sma1[0]:.4f}')

        # If an order is pending, we can't send a new one
        if self.order:
            return

        # Check if we are NOT in the market
        if not self.position:

            # Buy Signal: Closing price crosses ABOVE the SMA
            # dataclose[-1] is the price of the previous bar
            # self.sma[-1] is the SMA value of the previous bar
            if self.dataclose[0] > self.sma[0] and self.dataclose[-1] <= self.sma[-1] and self.sma1[0] > self.sma[0] and self.sma1[-1]< self.sma[-1]:
                self.log('BUY SIGNAL - Price crossed above SMA', self.datas[0].datetime.date(0))
                # Keep track of the created order
                self.order = self.buy()

        # We ARE in the market
        else:
            # Sell Signal: Closing price crosses BELOW the SMA
            if self.dataclose[0] < self.sma[0] and self.dataclose[-1] >= self.sma[-1]:
                self.log('SELL SIGNAL - Price crossed below SMA', self.datas[0].datetime.date(0))
                # Close the existing position
                self.order = self.sell()

# --- 2. Create Dummy Data (USDTHB Example) ---
def create_dummy_data(filename='usdthb_data.csv'):
    """Generates a dummy CSV file simulating daily USDTHB data."""
    dates = pd.date_range(start='2024-01-01', periods=100)
    # Simulate a price trend for USDTHB (e.g., 34.0 to 36.5)
    base_price = 35.0 + (dates - dates[0]).days / 50.0
    
    # Add some random noise
    import numpy as np
    rng = np.random.default_rng(42)
    prices = base_price + rng.standard_normal(len(dates)) * 0.5
    
    df = pd.DataFrame({
        'Date': dates,
        'Open': prices - 0.1,
        'High': prices + 0.2,
        'Low': prices - 0.2,
        'Close': prices,
        'Volume': rng.integers(1000, 5000, len(dates)),
    })
    
    df.set_index('Date', inplace=True)
    df.to_csv(filename)
    logger.info(f"Created dummy data file: {filename}")
    return filename

# --- 3. Main Backtesting Execution Function ---
if __name__ == '__main__':
    # 3.1 Setup Cerebro (the backtesting engine)
    cerebro = bt.Cerebro()

    # 3.2 Set Strategy
    # You can change the 'maperiod' here to try 20 days, 50 days, etc.
    cerebro.addstrategy(SimpleMovingAverageStrategy, maperiod=10)

    # 3.3 Create and Add Data Feed
    data_path = create_dummy_data()

    # GenericCSVData is used to load data when you have your own CSV file

    thbm=c_vari("THB BGN Curncy",period='D')
    
    data = bt.feeds.PandasData(dataname = thbm.df_raw,open='open_price',high='high_price',low='low_price',close='close_price',volume=-1)
    cerebro.adddata(data)

    # 3.4 Configure Broker and Sizer
    # 3.4 Configure Broker and Sizer
    start_cash = 100000000.0 # Initial capital
    cerebro.broker.setcash(start_cash)
    
    cerebro.broker.setcommission(leverage=50)
    cerebro.broker.setcommission(commission=0.0001) # Set a small commission (e.g., 0.01%)

# Reduce the stake to reduce the risk of Margin calls
    cerebro.addsizer(bt.sizers.FixedSize, stake=10000) 
# Or better: cerebro.addsizer(bt.sizers.PercentSizer, percents=10) # 10% of cash per trade
    start_cash = 10000000.0  # Initial capital
    
    # Add an analyzer to see the final value and performance
    cerebro.addanalyzer(bt.analyzers.SharpeRatio, _name='mysharpe')
    cerebro.addanalyzer(bt.analyzers.TradeAnalyzer, _name='mytanalyzer')

    # 3.5 Run the Backtest
    print(f'Starting Portfolio Value: {cerebro.broker.getvalue():.2f} THB')
    print('--------------------------------------------------------------')
    
    the_strats = cerebro.run()
    the_strat = the_strats[0]
    
    print('--------------------------------------------------------------')
    final_value = cerebro.broker.getvalue()
    print(f'Final Portfolio Value: {final_value:.2f} THB')
    
    # Calculate performance metrics
    pnl = final_value - start_cash
    print(f'Total P&L: {pnl:.2f} THB')
    print(f'Return: {(pnl / start_cash) * 100:.2f}%')

    # Print Analyzers results
    print('\n--- Analyzer Results ---')
    print(f"Sharpe Ratio: {the_strat.analyzers.mysharpe.get_analysis()['sharperatio']:.4f}")
    
    trade_analysis = the_strat.analyzers.mytanalyzer.get_analysis()
    print(f"Total Trades: {trade_analysis.get('total').get('total')}")
    print(f"Total Wins: {trade_analysis.get('won').get('total')}")
    print(f"Total Losses: {trade_analysis.get('lost').get('total')}")
    
    # 3.6 Plot Results
    scheme = PlotScheme(decimal_places=5, max_legend_text_width=16)
    figs = cerebro.plot(BacktraderPlotly(show=False, scheme=scheme))
    # directly manipulate object using methods provided by `plotly`
    for i, each_run in enumerate(figs):
        for j, each_strategy_fig in enumerate(each_run):
            # open plot in browser
            each_strategy_fig.show()
    
            # save the html of the plot to a variable
            html = plotly.io.to_html(each_strategy_fig, full_html=False)
    
            # write html to disk
            plotly.io.write_html(each_strategy_fig, f'{i}_{j}.html', full_html=True)
    

