"""
Unit tests for Gate G3 & G4 Institutional Remediation (Two Sigma / AQR Standard).

Tests:
1. DeMark TD Setup Perfection and TD Cancellation rules (src/pricing/demark.py):
   - td_buy_signals and td_sell_signals only fire when TD Setup Perfection holds.
   - Unperfected setups suppress reversal signals.
   - td_setup_perfection returns 1 for perfected buy setup, -1 for perfected sell setup, 0 otherwise.
   - td_cancellation resets active countdowns upon opposing setup.
2. Backtester execution slippage and short borrow drag (src/dash_app/tabs/backtest_tab.py):
   - compute_slippage_adjusted_pnl strictly reduces gross Sharpe ratio (Sharpe_net < Sharpe_gross).
   - Slippage cost deducted: Traded Notional * slippage_bps / 10000.
   - Short borrow drag deducted: Short Notional * borrow_bps / 10000 * (1 / 252).
   - Turnover % and max strategy capacity calculations: AUM_max = (Daily ADV * 2%) / Daily Turnover.
   - Monotonic degradation across realistic 2.0 to 5.0 bps slippage matrix.
"""

import pytest
import numpy as np
import pandas as pd

from src.pricing.demark import (
    td_setup,
    td_countdown,
    td_setup_perfection,
    td_buy_signals,
    td_sell_signals,
    td_cancellation,
    get_signal_summary,
)
from src.dash_app.tabs.backtest_tab import (
    compute_slippage_adjusted_pnl,
    compute_annualized_turnover,
    SlippageAdjustedResult,
)


# =============================================================================
# 1. DeMark TD Setup Perfection & Cancellation Tests
# =============================================================================

def test_demark_buy_setup_perfection():
    """
    Verify Buy Setup Perfection:
    For bar 9 (index i), require that either bar 8's low (i-1) or bar 9's low (i)
    is <= lows of both bar 6 (i-3) and bar 7 (i-2).
    """
    # 15-bar downtrend where close[i] < close[i-4]
    close = np.array([100., 99., 98., 97., 96., 89., 88., 87., 86., 79., 78., 77., 76., 69., 68.])
    high = close + 1.0
    
    # Perfected: bar 9 low is strictly lower than bar 6 and bar 7 lows
    low_perfected = close - 1.0
    perf = td_setup_perfection(close, high, low_perfected)
    buy_sigs = td_buy_signals(close, high, low_perfected)
    
    assert perf[12] == 1, "Expected td_setup_perfection == 1 for perfected buy setup at bar 9 (index 12)"
    assert buy_sigs[12] == 1, "Expected td_buy_signals == 1 for perfected buy setup at bar 9 (index 12)"


def test_demark_buy_setup_unperfected_suppressed():
    """
    Verify unperfected Buy Setup does NOT fire:
    If bar 8 and bar 9 lows are higher than bar 6 and bar 7 lows, perfection fails
    and no buy reversal signal is emitted.
    """
    close = np.array([100., 99., 98., 97., 96., 89., 88., 87., 86., 79., 78., 77., 76., 69., 68.])
    high = close + 1.0
    
    # Unperfected: bar 8 and bar 9 lows fail to breach lows of bar 6 (index 9) and bar 7 (index 10)
    low_unperfected = close - 1.0
    low_unperfected[11] = 95.0  # bar 8 low artificially elevated
    low_unperfected[12] = 95.0  # bar 9 low artificially elevated
    
    perf = td_setup_perfection(close, high, low_unperfected)
    buy_sigs = td_buy_signals(close, high, low_unperfected)
    
    assert perf[12] == 0, "Unperfected buy setup must return 0"
    assert buy_sigs[12] == 0, "Unperfected buy setup must NOT emit reversal signal"
    assert np.all(buy_sigs == 0), "No buy signal should fire across the unperfected series"


def test_demark_sell_setup_perfection():
    """
    Verify Sell Setup Perfection:
    For bar 9 (index i), require that either bar 8's high (i-1) or bar 9's high (i)
    is >= highs of both bar 6 (i-3) and bar 7 (i-2).
    """
    # 15-bar uptrend where close[i] > close[i-4]
    close = np.array([50., 51., 52., 53., 54., 60., 61., 62., 63., 70., 71., 72., 73., 80., 81.])
    low = close - 1.0
    
    # Perfected: bar 9 high is higher than bar 6 and bar 7 highs
    high_perfected = close + 1.0
    perf = td_setup_perfection(close, high_perfected, low)
    sell_sigs = td_sell_signals(close, high_perfected, low)
    
    assert perf[12] == -1, "Expected td_setup_perfection == -1 for perfected sell setup at bar 9 (index 12)"
    assert sell_sigs[12] == -1, "Expected td_sell_signals == -1 for perfected sell setup at bar 9 (index 12)"


def test_demark_sell_setup_unperfected_suppressed():
    """
    Verify unperfected Sell Setup does NOT fire:
    If bar 8 and bar 9 highs are lower than bar 6 and bar 7 highs, perfection fails
    and no sell reversal signal is emitted.
    """
    close = np.array([50., 51., 52., 53., 54., 60., 61., 62., 63., 70., 71., 72., 73., 80., 81.])
    low = close - 1.0
    
    # Unperfected: bar 8 and bar 9 highs fail to breach highs of bar 6 (index 9) and bar 7 (index 10)
    high_unperfected = close + 1.0
    high_unperfected[11] = 55.0  # bar 8 high artificially lowered
    high_unperfected[12] = 55.0  # bar 9 high artificially lowered
    
    perf = td_setup_perfection(close, high_unperfected, low)
    sell_sigs = td_sell_signals(close, high_unperfected, low)
    
    assert perf[12] == 0, "Unperfected sell setup must return 0"
    assert sell_sigs[12] == 0, "Unperfected sell setup must NOT emit reversal signal"
    assert np.all(sell_sigs == 0), "No sell signal should fire across the unperfected series"


def test_demark_signal_summary_contract():
    """Verify get_signal_summary incorporates TD Setup Perfection."""
    close = np.array([100., 99., 98., 97., 96., 89., 88., 87., 86., 79., 78., 77., 76., 69., 68.])
    high = close + 1.0
    low = close - 1.0
    
    summary = get_signal_summary(close, high, low)
    assert 'td_setup_perfection' in summary
    assert 'setup_perfected' in summary
    assert isinstance(summary['td_setup_perfection'], int)
    assert isinstance(summary['setup_perfected'], bool)


def test_demark_cancellation():
    """Verify TD Cancellation resets active countdown upon opposite setup."""
    setup = np.array([1, 2, 3, 4, 5, 6, 7, 8, 9, 0, -1, -2, -3])
    countdown = np.array([0, 0, 0, 0, 0, 0, 0, 0, 1, 2, 3, 4, 5])
    
    cancelled = td_cancellation(setup, countdown)
    # Countdown started positive, but at index 10 setup turned negative -> countdown cancelled to 0
    assert cancelled[10] == 0
    assert cancelled[11] == 0
    assert cancelled[12] == 0


# =============================================================================
# 2. Institutional Slippage & Short Borrow Drag Tests (Gate G3 & G4)
# =============================================================================

@pytest.fixture
def sample_backtest_pnl_df():
    """Fixture providing realistic daily backtest data with trades and short exposure."""
    np.random.seed(42)
    n = 60
    dates = pd.date_range("2026-01-01", periods=n, freq="B")
    
    # Alternating long and short positions to generate turnover and short borrow
    positions = np.zeros(n)
    positions[0:15] = 1.0     # Long
    positions[15:30] = -1.0   # Short (incurs borrow drag)
    positions[30:45] = 0.5    # Long rebalance
    positions[45:60] = -0.8   # Short rebalance
    
    initial_capital = 100000.0
    daily_returns = np.random.normal(0.003, 0.008, size=n)  # Institutional positive alpha baseline
    daily_pnl = daily_returns * initial_capital
    cumulative_pnl = np.cumsum(daily_pnl)
    equity = initial_capital + cumulative_pnl
    
    df = pd.DataFrame({
        'date': dates,
        'position': positions,
        'mark': np.linspace(100.0, 115.0, n),
        'daily_total_pnl': daily_pnl,
        'equity': equity,
        'returns': daily_returns,
    }, index=dates)
    return df


def test_compute_slippage_adjusted_pnl_reduces_sharpe(sample_backtest_pnl_df):
    """
    Two Sigma / AQR Gate G3:
    Verify compute_slippage_adjusted_pnl strictly reduces gross Sharpe ratio:
    Sharpe_net < Sharpe_gross.
    """
    df = sample_backtest_pnl_df
    res = compute_slippage_adjusted_pnl(df, slippage_bps=2.5, borrow_rate_bps=150.0, initial_capital=100000.0)
    
    assert isinstance(res, SlippageAdjustedResult)
    assert res.gross_sharpe > 0.0, "Gross Sharpe must be positive in test setup"
    assert res.net_sharpe < res.gross_sharpe, (
        f"Gate G3 Defect: Net Sharpe ({res.net_sharpe:.4f}) must be strictly less than Gross Sharpe ({res.gross_sharpe:.4f})"
    )
    assert res.total_slippage_cost > 0.0, "Total slippage cost must be strictly positive"
    assert res.total_borrow_drag > 0.0, "Total short borrow drag must be strictly positive"
    assert res.total_net_pnl < res.total_gross_pnl, "Net PnL must be strictly less than Gross PnL"


def test_slippage_and_borrow_cost_formulas():
    """
    Verify exact formulas:
    - Slippage Cost = Traded Notional * slippage_bps / 10000
    - Borrow Drag = Short Notional * borrow_bps / 10000 * (1 / 252)
    """
    df = pd.DataFrame({
        'traded_notional': [100000.0, 50000.0, 0.0],
        'short_notional': [0.0, 100000.0, 100000.0],
        'daily_pnl': [500.0, 200.0, -100.0],
        'equity': [100000.0, 100200.0, 100100.0],
        'returns': [0.005, 0.002, -0.001],
    })
    
    slippage_bps = 3.0
    borrow_bps = 150.0
    res = compute_slippage_adjusted_pnl(df, slippage_bps=slippage_bps, borrow_rate_bps=borrow_bps, initial_capital=100000.0)
    
    expected_slippage = (100000.0 + 50000.0) * (3.0 / 10000.0)  # $45.00
    expected_borrow = (100000.0 + 100000.0) * (150.0 / 10000.0) * (1.0 / 252.0)  # ~$11.90
    
    assert pytest.approx(res.total_slippage_cost, rel=1e-5) == expected_slippage
    assert pytest.approx(res.total_borrow_drag, rel=1e-5) == expected_borrow
    assert pytest.approx(res.total_net_pnl, rel=1e-5) == (500.0 + 200.0 - 100.0 - expected_slippage - expected_borrow)


def test_turnover_and_capacity_calculations():
    """
    Two Sigma / AQR Gate G4:
    Verify Turnover % and Max Strategy Capacity:
    AUM_max = (Daily ADV * 2%) / Daily Turnover.
    Verify that higher turnover monotonically contracts strategy capacity.
    """
    daily_adv = 100_000_000.0  # $100M ADV
    initial_cap = 100_000.0
    
    # Low turnover strategy: 1 trade in 50 days
    df_low = pd.DataFrame({
        'traded_notional': [100000.0] + [0.0] * 49,
        'equity': [initial_cap] * 50,
        'daily_pnl': [50.0] * 50,
        'returns': [0.0005] * 50,
    })
    
    # High turnover strategy: $100k traded every single day
    df_high = pd.DataFrame({
        'traded_notional': [100000.0] * 50,
        'equity': [initial_cap] * 50,
        'daily_pnl': [50.0] * 50,
        'returns': [0.0005] * 50,
    })
    
    res_low = compute_slippage_adjusted_pnl(df_low, daily_adv=daily_adv, initial_capital=initial_cap)
    res_high = compute_slippage_adjusted_pnl(df_high, daily_adv=daily_adv, initial_capital=initial_cap)
    
    # Low turnover has higher capacity than high turnover
    assert res_low.annualized_turnover_pct < res_high.annualized_turnover_pct
    assert res_low.max_capacity_usd > res_high.max_capacity_usd
    
    # Check exact capacity formula for high turnover:
    # Traded total = 50 * 100k = $5,000,000
    # Avg equity = 100k, n = 50
    # Daily turnover = 5,000,000 / (2 * 100,000 * 50) = 0.50 (50% per day)
    # AUM_max = ($100M * 0.02) / 0.50 = $4.0M
    expected_daily_to = 5_000_000.0 / (2.0 * initial_cap * 50)
    expected_cap = (daily_adv * 0.02) / expected_daily_to
    
    assert pytest.approx(res_high.daily_turnover, rel=1e-5) == expected_daily_to
    assert pytest.approx(res_high.max_capacity_usd, rel=1e-5) == expected_cap
    assert pytest.approx(res_high.max_capacity_m, rel=1e-5) == 4.0


def test_monotonic_slippage_matrix_degradation(sample_backtest_pnl_df):
    """
    Verify net Sharpe degrades monotonically across realistic slippage range (2.0 to 5.0 bps).
    """
    df = sample_backtest_pnl_df
    res_2bps = compute_slippage_adjusted_pnl(df, slippage_bps=2.0)
    res_2_5bps = compute_slippage_adjusted_pnl(df, slippage_bps=2.5)
    res_5bps = compute_slippage_adjusted_pnl(df, slippage_bps=5.0)
    
    assert res_2bps.net_sharpe >= res_2_5bps.net_sharpe
    assert res_2_5bps.net_sharpe >= res_5bps.net_sharpe
    assert res_5bps.total_slippage_cost > res_2bps.total_slippage_cost


def test_kpi_card_dictionary_contract(sample_backtest_pnl_df):
    """
    Verify presence of all requested KPI card keys in the returned result object:
    - "Gross Sharpe" vs "Slippage-Adjusted Net Sharpe"
    - "Annualized Turnover (%)"
    - "Estimated Strategy Capacity ($M)"
    """
    res = compute_slippage_adjusted_pnl(sample_backtest_pnl_df)
    
    assert 'Gross Sharpe' in res
    assert 'Slippage-Adjusted Net Sharpe' in res
    assert 'Annualized Turnover (%)' in res
    assert 'Estimated Strategy Capacity ($M)' in res
    
    # Also verify attribute-style access for clean quantitative scripting
    assert hasattr(res, 'gross_sharpe')
    assert hasattr(res, 'net_sharpe')
    assert hasattr(res, 'annualized_turnover_pct')
    assert hasattr(res, 'max_capacity_m')
