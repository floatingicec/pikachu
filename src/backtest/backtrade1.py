"""Deprecated legacy Backtrader prototype script (quarantined; use src.backtest.engine)."""

from __future__ import annotations

import logging
import warnings

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


def _sma_log(strategy, txt: str, dt=None) -> None:
    """Log strategy messages when ``printlog`` is enabled."""
    if strategy.p.printlog:
        stamp = dt or strategy.datas[0].datetime.date(0)
        logger.info("%s, %s", stamp.isoformat(), txt)


def _sma_handle_order(strategy, order) -> None:
    """Handle Backtrader order status notifications."""
    if order.status in [order.Submitted, order.Accepted]:
        return
    if order.status in [order.Completed]:
        if order.isbuy():
            _sma_log(strategy, f"BUY EXECUTED, Price: {order.executed.price:.4f}")
            strategy.buyprice = order.executed.price
            strategy.buycomm = order.executed.comm
        elif order.issell():
            _sma_log(strategy, f"SELL EXECUTED, Price: {order.executed.price:.4f}")
        strategy.bar_executed = len(strategy)
    elif order.status in [order.Canceled, order.Margin, order.Rejected]:
        _sma_log(strategy, "Order Canceled/Margin/Rejected")
    strategy.order = None


def _sma_step(strategy) -> None:
    """Evaluate SMA crossover entry and exit rules on the current bar."""
    if strategy.order:
        return
    if not strategy.position:
        if (
            strategy.dataclose[0] > strategy.sma[0]
            and strategy.dataclose[-1] <= strategy.sma[-1]
            and strategy.sma1[0] > strategy.sma[0]
            and strategy.sma1[-1] < strategy.sma[-1]
        ):
            strategy.order = strategy.buy()
    elif strategy.dataclose[0] < strategy.sma[0] and strategy.dataclose[-1] >= strategy.sma[-1]:
        strategy.order = strategy.sell()


def _build_sma_strategy() -> type:
    """Lazily define the legacy ``backtrader.Strategy`` subclass."""
    import backtrader as bt

    class SimpleMovingAverageStrategy(bt.Strategy):
        params = (("maperiod", 10), ("maperiod1", 20), ("printlog", True))

        def __init__(self) -> None:
            self.dataclose = self.datas[0].close
            self.order = None
            self.buyprice = None
            self.buycomm = None
            self.sma = bt.indicators.SimpleMovingAverage(self.datas[0], period=self.p.maperiod)
            self.sma1 = bt.indicators.SimpleMovingAverage(self.datas[0], period=self.p.maperiod1)

        def notify_order(self, order) -> None:
            _sma_handle_order(self, order)

        def notify_trade(self, trade) -> None:
            if trade.isclosed:
                _sma_log(self, f"OPERATION PROFIT, Gross: {trade.pnl:.4f}, Net: {trade.pnlcomm:.4f}")

        def next(self) -> None:
            _sma_step(self)

    return SimpleMovingAverageStrategy


def create_dummy_data(filename: str = "usdthb_data.csv") -> str:
    """Generate a synthetic USDTHB CSV file for manual prototype runs."""
    dates = pd.date_range(start="2024-01-01", periods=100)
    base_price = 35.0 + (dates - dates[0]).days / 50.0
    rng = np.random.default_rng(42)
    prices = base_price + rng.standard_normal(len(dates)) * 0.5
    df = pd.DataFrame({
        "Date": dates,
        "Open": prices - 0.1,
        "High": prices + 0.2,
        "Low": prices - 0.2,
        "Close": prices,
        "Volume": rng.integers(1000, 5000, len(dates)),
    }).set_index("Date")
    df.to_csv(filename)
    logger.info("Created dummy data file: %s", filename)
    return filename


def _configure_cerebro(start_cash: float = 10_000_000.0):
    """Build and configure a Cerebro instance with live THB data."""
    import backtrader as bt
    from src.pricing.c_vari import c_vari

    cerebro = bt.Cerebro()
    cerebro.addstrategy(_build_sma_strategy(), maperiod=10)
    thbm = c_vari("THB BGN Curncy", period="D")
    data = bt.feeds.PandasData(
        dataname=thbm.df_raw,
        open="open_price",
        high="high_price",
        low="low_price",
        close="close_price",
        volume=-1,
    )
    cerebro.adddata(data)
    cerebro.broker.setcash(100_000_000.0)
    cerebro.broker.setcommission(commission=0.0001)
    cerebro.addsizer(bt.sizers.FixedSize, stake=10_000)
    cerebro.addanalyzer(bt.analyzers.SharpeRatio, _name="mysharpe")
    cerebro.addanalyzer(bt.analyzers.TradeAnalyzer, _name="mytanalyzer")
    return cerebro, start_cash


def _export_plotly_figures(cerebro) -> None:
    """Render Backtrader figures to HTML files during interactive CLI execution."""
    import plotly
    from backtrader_plotly.plotter import BacktraderPlotly
    from backtrader_plotly.scheme import PlotScheme

    scheme = PlotScheme(decimal_places=5, max_legend_text_width=16)
    figs = cerebro.plot(BacktraderPlotly(show=False, scheme=scheme))
    for i, each_run in enumerate(figs):
        for j, each_strategy_fig in enumerate(each_run):
            each_strategy_fig.show()
            plotly.io.write_html(each_strategy_fig, f"{i}_{j}.html", full_html=True)


def main() -> None:
    """Deprecated CLI entry point for legacy ``backtrade1`` prototype."""
    warnings.warn(
        "src.backtest.backtrade1 is deprecated and quarantined; "
        "use src.backtest.engine / BacktestData",
        DeprecationWarning,
        stacklevel=2,
    )
    cerebro, start_cash = _configure_cerebro()
    the_strats = cerebro.run()
    the_strat = the_strats[0]
    final_value = cerebro.broker.getvalue()
    pnl = final_value - start_cash
    logger.info("Final Portfolio Value: %.2f THB (P&L: %.2f)", final_value, pnl)
    logger.info("Sharpe Ratio: %.4f", the_strat.analyzers.mysharpe.get_analysis()["sharperatio"])
    _export_plotly_figures(cerebro)


if __name__ == "__main__":
    main()
