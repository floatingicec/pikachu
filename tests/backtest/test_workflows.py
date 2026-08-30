import sys
import datetime as dt
import warnings
warnings.filterwarnings('ignore')

print('--- WORKFLOW 1: Formulating FX Strategy ---')
try:
    from src.risk.fx_analytics_engine import get_fx_analytics_engine
    engine = get_fx_analytics_engine()
    ideas = engine.generate_trade_ideas(['EURUSD', 'USDJPY', 'GBPUSD'], tenor='3M', lookback_years=5)
    print(f'Successfully generated {len(ideas)} FX Vol trade ideas.')
    print(ideas[['Pair', 'Strategy', 'Direction', 'Conviction']].head(3).to_string(index=False))
except Exception as e:
    print('Failed:', e)

print('\n--- WORKFLOW 2: Backtesting the Strategy ---')
try:
    from src.backtest.portfolio_backtester import PortfolioBacktester
    from src.backtest.backtest_engine import BacktestConfig
    bt = PortfolioBacktester()
    config = BacktestConfig(
        strategy_name='MA_Cross',
        instruments=['EURUSD Curncy'],
        start_date='2020-01-01',
        end_date='2026-07-01',
        initial_capital=10000000.0,
        parameters={'fast_window': 20, 'slow_window': 60}
    )
    res = bt.run_backtest(config)
    print(f'Backtest successful. Sharpe Ratio: {res.get("sharpe", 0):.2f}, Total Return: {res.get("total_return", 0)*100:.2f}%')
except Exception as e:
    print('Failed:', e)

print('\n--- WORKFLOW 3: Interest Rate Analysis ---')
try:
    from src.pricing.swap_pricer import SwapPricer
    sp = SwapPricer()
    res_swap = sp.price_vanilla_swap(notional=10000000, fixed_rate=0.035, maturity_years=5, currency='USD')
    print(f'Vanilla Swap priced successfully. Par Rate: {res_swap["par_rate"]*100:.3f}%, NPV: ${res_swap["npv"]:,.2f}')
except Exception as e:
    print('Failed:', e)

print('\n--- WORKFLOW 4: Market Regime Identification ---')
try:
    from src.risk.cycle_regime_clock import get_regime_dataframe
    regimes = get_regime_dataframe()
    if not regimes.empty:
        print('Successfully loaded Cycle Regimes.')
        print(regimes[['Currency', 'Regime', 'Cycle Phase', '2s10s', '2Y %ile']].head(5).to_string(index=False))
    else:
        print('Regime dataframe is empty.')
except Exception as e:
    print('Failed:', e)

print('\n--- WORKFLOW 5: USDKRW 3M DNT Option Pricing ---')
try:
    from src.pricing.options_scanner import get_options_scanner
    scanner = get_options_scanner()
    res_opts = scanner.calculate_scanner_metrics(['USDKRW Curncy'])
    if 'DNT' in res_opts and not res_opts['DNT'].empty:
        dnt_df = res_opts['DNT']
        krw_dnt = dnt_df[dnt_df['Currency'] == 'USDKRW']
        if not krw_dnt.empty:
            print('Successfully generated DNT Matrix for USDKRW.')
            print(krw_dnt[['Currency', 'Spot', 'Lower Barrier', 'Upper Barrier', 'Price (%)']].to_string(index=False))
        else:
            print('USDKRW not found in DNT output.')
    else:
        print('DNT matrix empty or not calculated.')
except Exception as e:
    print('Failed:', e)
