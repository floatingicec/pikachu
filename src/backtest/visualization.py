# -*- coding: utf-8 -*-
"""
Visualization module for backtesting results

Provides charting and reporting utilities for backtest results
"""

import pandas as pd
import numpy as np
from typing import Dict, List, Optional, Any, Union
import warnings

try:
    import matplotlib.pyplot as plt
    import matplotlib.dates as mdates
    MATPLOTLIB_AVAILABLE = True
except ImportError:
    MATPLOTLIB_AVAILABLE = False
    warnings.warn("matplotlib not available, visualization limited")

try:
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots
    PLOTLY_AVAILABLE = True
except ImportError:
    PLOTLY_AVAILABLE = False
    warnings.warn("plotly not available, using matplotlib")


class BacktestVisualizer:
    """
    Visualization tools for backtest results
    """
    
    def __init__(self, results=None):
        """
        Initialize visualizer
        
        Args:
            results: BacktestResult object
        """
        self.results = results
        
    def plot_equity_curve(self, 
                          ax=None, 
                          figsize=(12, 6),
                          title: str = "Equity Curve",
                          show_drawdown: bool = True) -> Any:
        """
        Plot equity curve with drawdown
        
        Args:
            ax: Matplotlib axis
            figsize: Figure size
            title: Chart title
            show_drawdown: Show drawdown subplot
            
        Returns:
            Matplotlib figure
        """
        if not MATPLOTLIB_AVAILABLE:
            return None
            
        if self.results is None or self.results.equity_curve is None:
            print("No equity curve data available")
            return None
            
        if show_drawdown:
            fig, (ax1, ax2) = plt.subplots(2, 1, figsize=figsize, 
                                           gridspec_kw={'height_ratios': [3, 1]})
        else:
            fig, ax1 = plt.subplots(1, 1, figsize=figsize)
            ax2 = None
            
        # Plot equity curve
        equity = self.results.equity_curve
        ax1.plot(equity.index, equity.values, 'b-', linewidth=1.5, label='Equity')
        ax1.fill_between(equity.index, equity.values, alpha=0.3)
        ax1.set_ylabel('Portfolio Value')
        ax1.set_title(title)
        ax1.grid(True, alpha=0.3)
        ax1.legend()
        
        # Format x-axis
        ax1.xaxis.set_major_formatter(mdates.DateFormatter('%Y-%m'))
        ax1.xaxis.set_major_locator(mdates.MonthLocator(interval=6))
        plt.setp(ax1.xaxis.get_majorticklabels(), rotation=45)
        
        if show_drawdown and ax2 is not None:
            # Calculate drawdown
            running_max = equity.expanding().max()
            drawdown = (equity - running_max) / running_max * 100
            
            ax2.fill_between(drawdown.index, drawdown.values, 0, 
                           color='red', alpha=0.5)
            ax2.set_ylabel('Drawdown (%)')
            ax2.set_xlabel('Date')
            ax2.grid(True, alpha=0.3)
            
            ax2.xaxis.set_major_formatter(mdates.DateFormatter('%Y-%m'))
            ax2.xaxis.set_major_locator(mdates.MonthLocator(interval=6))
            plt.setp(ax2.xaxis.get_majorticklabels(), rotation=45)
            
        plt.tight_layout()
        return fig
        
    def plot_returns(self, 
                    ax=None, 
                    figsize=(12, 6),
                    title: str = "Returns") -> Any:
        """
        Plot returns distribution
        
        Args:
            ax: Matplotlib axis
            figsize: Figure size
            title: Chart title
            
        Returns:
            Matplotlib figure
        """
        if not MATPLOTLIB_AVAILABLE:
            return None
            
        if self.results is None or self.results.returns is None:
            print("No returns data available")
            return None
            
        fig, axes = plt.subplots(1, 2, figsize=figsize)
        
        # Returns over time
        returns = self.results.returns
        axes[0].bar(range(len(returns)), returns.values, alpha=0.7)
        axes[0].axhline(y=0, color='black', linewidth=0.5)
        axes[0].set_xlabel('Trading Days')
        axes[0].set_ylabel('Daily Return')
        axes[0].set_title('Daily Returns')
        axes[0].grid(True, alpha=0.3)
        
        # Returns distribution
        axes[1].hist(returns.values, bins=50, alpha=0.7, edgecolor='black')
        axes[1].axvline(x=0, color='red', linestyle='--', linewidth=1)
        axes[1].axvline(x=returns.mean(), color='green', linestyle='--', 
                       linewidth=1, label=f'Mean: {returns.mean():.4f}')
        axes[1].set_xlabel('Daily Return')
        axes[1].set_ylabel('Frequency')
        axes[1].set_title('Returns Distribution')
        axes[1].legend()
        axes[1].grid(True, alpha=0.3)
        
        plt.suptitle(title)
        plt.tight_layout()
        return fig
        
    def plot_drawdown(self, 
                     ax=None, 
                     figsize=(12, 6),
                     title: str = "Drawdown Analysis") -> Any:
        """
        Plot drawdown chart
        
        Args:
            ax: Matplotlib axis
            figsize: Figure size
            title: Chart title
            
        Returns:
            Matplotlib figure
        """
        if not MATPLOTLIB_AVAILABLE:
            return None
            
        if self.results is None or self.results.equity_curve is None:
            print("No equity curve data available")
            return None
            
        equity = self.results.equity_curve
        running_max = equity.expanding().max()
        drawdown = (equity - running_max) / running_max * 100
        
        fig, ax = plt.subplots(figsize=figsize)
        
        ax.fill_between(drawdown.index, drawdown.values, 0, 
                       color='red', alpha=0.5)
        ax.plot(drawdown.index, drawdown.values, 'r-', linewidth=0.5)
        
        ax.set_xlabel('Date')
        ax.set_ylabel('Drawdown (%)')
        ax.set_title(title)
        ax.grid(True, alpha=0.3)
        
        ax.xaxis.set_major_formatter(mdates.DateFormatter('%Y-%m'))
        ax.xaxis.set_major_locator(mdates.MonthLocator(interval=6))
        plt.setp(ax.xaxis.get_majorticklabels(), rotation=45)
        
        plt.tight_layout()
        return fig
        
    def plot_trades(self, 
                   ax=None, 
                   figsize=(12, 8),
                   title: str = "Trade Analysis") -> Any:
        """
        Plot trade-level analysis
        
        Args:
            ax: Matplotlib axis
            figsize: Figure size
            title: Chart title
            
        Returns:
            Matplotlib figure
        """
        if not MATPLOTLIB_AVAILABLE:
            return None
            
        if self.results is None or self.results.trades is None:
            print("No trades data available")
            return None
            
        trades = self.results.trades
        
        if trades.empty:
            print("No trades to display")
            return None
            
        fig, axes = plt.subplots(2, 2, figsize=figsize)
        
        # PnL over time
        if 'timestamp' in trades.columns:
            trades_sorted = trades.sort_values('timestamp')
            cumulative_pnl = trades_sorted['pnl'].cumsum() if 'pnl' in trades.columns else \
                           trades_sorted.get('realized_pnl', pd.Series()).cumsum()
            axes[0, 0].plot(range(len(cumulative_pnl)), cumulative_pnl.values)
            axes[0, 0].set_xlabel('Trade Number')
            axes[0, 0].set_ylabel('Cumulative PnL')
            axes[0, 0].set_title('Cumulative PnL')
            axes[0, 0].grid(True, alpha=0.3)
            
        # Win/Loss distribution
        if 'pnl' in trades.columns or 'realized_pnl' in trades.columns:
            pnl_col = 'pnl' if 'pnl' in trades.columns else 'realized_pnl'
            winning = trades[trades[pnl_col] > 0]
            losing = trades[trades[pnl_col] < 0]
            
            axes[0, 1].bar(['Wins', 'Losses'], [len(winning), len(losing)],
                          color=['green', 'red'], alpha=0.7)
            axes[0, 1].set_ylabel('Number of Trades')
            axes[0, 1].set_title('Win/Loss Count')
            axes[0, 1].grid(True, alpha=0.3)
            
            # Win/Loss amounts
            if len(winning) > 0:
                avg_win = winning[pnl_col].mean()
            else:
                avg_win = 0
                
            if len(losing) > 0:
                avg_loss = losing[pnl_col].mean()
            else:
                avg_loss = 0
                
            axes[1, 0].bar(['Avg Win', 'Avg Loss'], [avg_win, avg_loss],
                          color=['green', 'red'], alpha=0.7)
            axes[1, 0].set_ylabel('PnL')
            axes[1, 0].set_title('Average Win/Loss')
            axes[1, 0].grid(True, alpha=0.3)
            
            # PnL distribution
            axes[1, 1].hist(trades[pnl_col].values, bins=30, alpha=0.7, 
                           edgecolor='black')
            axes[1, 1].axvline(x=0, color='red', linestyle='--')
            axes[1, 1].set_xlabel('PnL')
            axes[1, 1].set_ylabel('Frequency')
            axes[1, 1].set_title('PnL Distribution')
            axes[1, 1].grid(True, alpha=0.3)
            
        plt.suptitle(title)
        plt.tight_layout()
        return fig
        
    def plot_metrics_summary(self, figsize=(10, 6)) -> Any:
        """
        Plot metrics summary
        
        Args:
            figsize: Figure size
            
        Returns:
            Matplotlib figure
        """
        if not MATPLOTLIB_AVAILABLE:
            return None
            
        if self.results is None or self.results.performance_metrics is None:
            print("No metrics available")
            return None
            
        metrics = self.results.performance_metrics
        
        fig, ax = plt.subplots(figsize=figsize)
        ax.axis('off')
        
        # Create text summary
        summary_text = f"""
Performance Summary
{'='*40}

Return Metrics:
  Total Return: {metrics.total_return:.2%}
  Annualized Return: {metrics.annualized_return:.2%}

Risk Metrics:
  Sharpe Ratio: {metrics.sharpe_ratio:.2f}
  Sortino Ratio: {metrics.sortino_ratio:.2f}
  Max Drawdown: {metrics.max_drawdown:.2%}
  Calmar Ratio: {metrics.calmar_ratio:.2f}

Trade Metrics:
  Total Trades: {metrics.total_trades}
  Win Rate: {metrics.win_rate:.2%}
  Profit Factor: {metrics.profit_factor:.2f}

Average Trade:
  Avg Win: {metrics.avg_win:.2%}
  Avg Loss: {metrics.avg_loss:.2%}
  Largest Win: {metrics.largest_win:.2%}
  Largest Loss: {metrics.largest_loss:.2%}
"""
        
        ax.text(0.1, 0.5, summary_text, transform=ax.transAxes, 
               fontsize=12, verticalalignment='center',
               fontfamily='monospace',
               bbox=dict(boxstyle='round', facecolor='wheat', alpha=0.5))
        
        plt.title('Backtest Metrics Summary')
        plt.tight_layout()
        return fig
        
    def plot_all(self, figsize=(14, 10)) -> Any:
        """
        Create all standard backtest plots
        
        Args:
            figsize: Figure size
            
        Returns:
            Matplotlib figure
        """
        if not MATPLOTLIB_AVAILABLE:
            return None
            
        fig = plt.figure(figsize=figsize)
        
        # Create grid
        gs = fig.add_gridspec(3, 2, hspace=0.3, wspace=0.3)
        
        # Equity curve
        if self.results and self.results.equity_curve is not None:
            ax1 = fig.add_subplot(gs[0, :])
            equity = self.results.equity_curve
            ax1.plot(equity.index, equity.values, 'b-', linewidth=1.5)
            ax1.fill_between(equity.index, equity.values, alpha=0.3)
            ax1.set_title('Equity Curve')
            ax1.set_ylabel('Portfolio Value')
            ax1.grid(True, alpha=0.3)
            
            # Drawdown
            running_max = equity.expanding().max()
            drawdown = (equity - running_max) / running_max * 100
            ax2 = fig.add_subplot(gs[1, :])
            ax2.fill_between(drawdown.index, drawdown.values, 0, color='red', alpha=0.5)
            ax2.set_title('Drawdown')
            ax2.set_ylabel('Drawdown (%)')
            ax2.grid(True, alpha=0.3)
            
        # Returns
        if self.results and self.results.returns is not None:
            ax3 = fig.add_subplot(gs[2, 0])
            returns = self.results.returns
            ax3.hist(returns.values, bins=30, alpha=0.7, edgecolor='black')
            ax3.axvline(x=0, color='red', linestyle='--')
            ax3.set_title('Returns Distribution')
            ax3.set_xlabel('Daily Return')
            ax3.grid(True, alpha=0.3)
            
        # Metrics summary
        ax4 = fig.add_subplot(gs[2, 1])
        ax4.axis('off')
        
        if self.results and self.results.performance_metrics:
            pm = self.results.performance_metrics
            summary = f"""Return: {pm.total_return:.2%}
Sharpe: {pm.sharpe_ratio:.2f}
Max DD: {pm.max_drawdown:.2%}
Trades: {pm.total_trades}
Win Rate: {pm.win_rate:.1%}"""
            ax4.text(0.5, 0.5, summary, transform=ax4.transAxes,
                    fontsize=14, verticalalignment='center',
                    horizontalalignment='center',
                    bbox=dict(boxstyle='round', facecolor='lightblue', alpha=0.5))
            
        plt.suptitle(f"Backtest Results: {self.results.strategy_name if self.results else 'N/A'}")
        return fig
        
    def create_interactive_chart(self, title: str = "Backtest Results") -> Any:
        """
        Create interactive Plotly chart
        
        Args:
            title: Chart title
            
        Returns:
            Plotly figure
        """
        if not PLOTLY_AVAILABLE:
            print("Plotly not available")
            return None
            
        if self.results is None or self.results.equity_curve is None:
            print("No data available")
            return None
            
        fig = make_subplots(
            rows=2, cols=1,
            shared_xaxes=True,
            vertical_spacing=0.05,
            subplot_titles=('Equity Curve', 'Drawdown'),
            row_heights=[0.7, 0.3]
        )
        
        # Equity curve
        equity = self.results.equity_curve
        fig.add_trace(
            go.Scatter(x=equity.index, y=equity.values, 
                      mode='lines', name='Equity'),
            row=1, col=1
        )
        
        # Drawdown
        running_max = equity.expanding().max()
        drawdown = (equity - running_max) / running_max * 100
        
        fig.add_trace(
            go.Scatter(x=drawdown.index, y=drawdown.values,
                      mode='lines', name='Drawdown',
                      fill='tozeroy',
                      fillcolor='rgba(255, 0, 0, 0.3)',
                      line=dict(color='red')),
            row=2, col=1
        )
        
        fig.update_layout(
            title=title,
            showlegend=True,
            height=600
        )
        
        return fig
        
    def save_results(self, filepath: str, format: str = 'png'):
        """
        Save all charts to file
        
        Args:
            filepath: File path (without extension)
            format: Image format (png, pdf, svg)
        """
        if not MATPLOTLIB_AVAILABLE:
            return
            
        # Save individual charts
        fig_eq = self.plot_equity_curve()
        if fig_eq: fig_eq.savefig(f"{filepath}_equity.{format}")
        
        fig_ret = self.plot_returns()
        if fig_ret: fig_ret.savefig(f"{filepath}_returns.{format}")
        
        fig_dd = self.plot_drawdown()
        if fig_dd: fig_dd.savefig(f"{filepath}_drawdown.{format}")
        
        if self.results and self.results.trades is not None:
            fig_tr = self.plot_trades()
            if fig_tr: fig_tr.savefig(f"{filepath}_trades.{format}")
            
        fig_sum = self.plot_metrics_summary()
        if fig_sum: fig_sum.savefig(f"{filepath}_summary.{format}")


def plot_optimization_results(opt_result, 
                             metric: str = "score",
                             top_n: int = 20,
                             figsize=(12, 6)) -> Any:
    """
    Plot optimization results
    
    Args:
        opt_result: OptimizationResult
        metric: Metric to plot
        top_n: Number of top results to show
        figsize: Figure size
        
    Returns:
        Matplotlib figure
    """
    if not MATPLOTLIB_AVAILABLE:
        return None
        
    df = opt_result.to_dataframe()
    
    if df.empty:
        print("No optimization results to plot")
        return None
        
    fig, ax = plt.subplots(figsize=figsize)
    
    # Get top N results
    df_sorted = df.sort_values(metric, ascending=False).head(top_n)
    
    # Create labels
    labels = [str(p) for p in df_sorted['params']]
    
    # Plot
    ax.barh(range(len(df_sorted)), df_sorted[metric].values)
    ax.set_yticks(range(len(df_sorted)))
    ax.set_yticklabels(labels, fontsize=8)
    ax.set_xlabel(metric)
    ax.set_title(f'Optimization Results - Top {top_n}')
    ax.invert_yaxis()
    ax.grid(True, alpha=0.3)
    
    plt.tight_layout()
    return fig


def create_backtest_report(results, output_path: str = None) -> str:
    """
    Create HTML backtest report
    
    Args:
        results: BacktestResult object
        output_path: Optional path to save HTML
        
    Returns:
        HTML string
    """
    if results is None:
        return "<h1>No results available</h1>"
        
    html = f"""
    <html>
    <head>
        <title>Backtest Report: {results.strategy_name}</title>
        <style>
            body {{ font-family: Arial, sans-serif; margin: 20px; }}
            h1, h2 {{ color: #333; }}
            table {{ border-collapse: collapse; width: 100%; margin: 20px 0; }}
            th, td {{ border: 1px solid #ddd; padding: 8px; text-align: left; }}
            th {{ background-color: #4CAF50; color: white; }}
            tr:nth-child(even) {{ background-color: #f2f2f2; }}
            .metric {{ font-weight: bold; }}
            .positive {{ color: green; }}
            .negative {{ color: red; }}
        </style>
    </head>
    <body>
        <h1>Backtest Report: {results.strategy_name}</h1>
        
        <h2>Configuration</h2>
        <table>
            <tr><td>Initial Capital</td><td>{results.initial_capital:,.2f}</td></tr>
            <tr><td>Parameters</td><td>{results.parameters}</td></tr>
        </table>
    """
    
    if results.performance_metrics:
        pm = results.performance_metrics
        html += f"""
        <h2>Performance Metrics</h2>
        <table>
            <tr><td>Total Return</td><td class="{'positive' if pm.total_return > 0 else 'negative'}">{pm.total_return:.2%}</td></tr>
            <tr><td>Annualized Return</td><td>{pm.annualized_return:.2%}</td></tr>
            <tr><td>Sharpe Ratio</td><td>{pm.sharpe_ratio:.2f}</td></tr>
            <tr><td>Sortino Ratio</td><td>{pm.sortino_ratio:.2f}</td></tr>
            <tr><td>Max Drawdown</td><td class="negative">{pm.max_drawdown:.2%}</td></tr>
            <tr><td>Calmar Ratio</td><td>{pm.calmar_ratio:.2f}</td></tr>
            <tr><td>Total Trades</td><td>{pm.total_trades}</td></tr>
            <tr><td>Win Rate</td><td>{pm.win_rate:.2%}</td></tr>
            <tr><td>Profit Factor</td><td>{pm.profit_factor:.2f}</td></tr>
            <tr><td>Avg Win</td><td class="positive">{pm.avg_win:.2%}</td></tr>
            <tr><td>Avg Loss</td><td class="negative">{pm.avg_loss:.2%}</td></tr>
        </table>
        """
        
    html += """
    </body>
    </html>
    """
    
    if output_path:
        with open(output_path, 'w') as f:
            f.write(html)
            
    return html
