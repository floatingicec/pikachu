# -*- coding: utf-8 -*-
"""Deprecated legacy SMA/RSI prototype script (quarantined; use src.backtest.engine)."""

from __future__ import annotations

import logging
import warnings

import pandas as pd

logger = logging.getLogger(__name__)


def SMA(values, n):
    """Return simple moving average of ``values`` over the last ``n`` observations."""
    return pd.Series(values).rolling(n).mean()


def _build_strategy_classes() -> tuple[type, type]:
    """Lazily define legacy ``backtesting.Strategy`` subclasses."""
    from backtesting import Strategy
    from backtesting.lib import crossover
    import talib as ta

    class SmaCross(Strategy):
        n1 = 10
        n2 = 20

        def init(self):
            self.sma1 = self.I(SMA, self.data.Close, self.n1)
            self.sma2 = self.I(SMA, self.data.Close, self.n2)

        def next(self):
            if crossover(self.sma1, self.sma2):
                self.position.close()
                self.buy()
            elif crossover(self.sma2, self.sma1):
                self.position.close()
                self.sell()

    class RsiOscillator(Strategy):
        upper_bound = 70
        lower_bound = 30
        rsi_window = 14

        def init(self):
            self.rsi = self.I(ta.rsi, pd.Series(self.data.Close), self.rsi_window)

        def next(self):
            if crossover(self.rsi, self.upper_bound):
                self.position.close()
            elif crossover(self.lower_bound, self.rsi):
                self.buy()

    return SmaCross, RsiOscillator


def _log_walk_forward_summary(results_df: pd.DataFrame) -> None:
    """Log aggregate out-of-sample statistics across walk-forward windows."""
    if results_df.empty:
        return
    oos_mean = results_df["test_return"].mean()
    oos_std = results_df["test_return"].std()
    hit_ratio = (results_df["test_return"] > 0).sum() / len(results_df)
    logger.info("=== Walk-Forward Summary (%d windows) ===", len(results_df))
    logger.info("Mean OOS Return: %.2f%%  Std: %.2f%%", oos_mean, oos_std)
    logger.info("OOS Hit Ratio (positive windows): %.1f%%", hit_ratio * 100.0)
    logger.info("Mean Train Return: %.2f%%", results_df["train_return"].mean())


def walk_forward_validate(
    df: pd.DataFrame,
    strategy_class: type,
    train_window: int = 250,
    test_window: int = 60,
    step: int = 20,
    cash: float = 10_000,
    commission: float = 0.0002,
) -> pd.DataFrame:
    """Run rolling train/test walk-forward validation using ``backtesting.Backtest``."""
    from backtesting import Backtest

    cleaned = df.dropna().reset_index(drop=True)
    n = len(cleaned)
    results = []
    for train_end in range(train_window, n - test_window, step):
        train_start = max(0, train_end - train_window)
        test_end = min(n, train_end + test_window)
        train_df = cleaned.iloc[train_start:train_end]
        test_df = cleaned.iloc[train_end:test_end]
        train_stats = Backtest(train_df, strategy_class, cash=cash, commission=commission).run()
        test_stats = Backtest(test_df, strategy_class, cash=cash, commission=commission).run()
        results.append({
            "train_start": train_df.index[0],
            "train_end": train_df.index[-1],
            "test_start": test_df.index[0],
            "test_end": test_df.index[-1],
            "train_return": train_stats["Return [%]"],
            "test_return": test_stats["Return [%]"],
            "train_trades": train_stats["# Trades"],
            "test_trades": test_stats["# Trades"],
            "train_winrate": train_stats["Win Rate [%]"] if train_stats.get("# Trades", 0) > 0 else 0,
            "test_winrate": test_stats["Win Rate [%]"] if test_stats.get("# Trades", 0) > 0 else 0,
        })
    results_df = pd.DataFrame(results)
    _log_walk_forward_summary(results_df)
    return results_df


def main() -> None:
    """Deprecated CLI entry point for legacy ``backtest1`` prototype."""
    warnings.warn(
        "src.backtest.backtest1 is deprecated and quarantined; "
        "use src.backtest.engine / BacktestData",
        DeprecationWarning,
        stacklevel=2,
    )
    import backtesting
    from backtesting import Backtest
    from src.core.cfg_base import bt_dict
    from src.pricing.c_vari import c_vari

    sma_cross_cls, _ = _build_strategy_classes()
    cnhd = c_vari("CNH Curncy")
    bt = Backtest(
        cnhd.df_raw.rename(columns=bt_dict),
        sma_cross_cls,
        cash=10_000,
        commission=0.0002,
    )
    bt.run()
    backtesting.set_bokeh_output(notebook=False)


if __name__ == "__main__":
    main()
