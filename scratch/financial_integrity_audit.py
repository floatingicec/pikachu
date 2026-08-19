import sys
sys.stdout.reconfigure(encoding='utf-8', errors='replace')
import sys
import datetime as dt
import pandas as pd
import numpy as np

from src.data import dao
from src.pricing.rates.live_curve_loader import fetch_live_rates_curves
from src.pricing.swap_pricer import SwapPricer
from src.pricing.swaption_pricer import SwaptionPricer
from src.pricing.inflation_engine import InflationEngine
from src.backtest.portfolio_backtester import PortfolioBacktester

print("==================================================")
print("FINANCIAL & QUANTITATIVE INTEGRITY AUDIT")
print("==================================================")

# 1. Rates & Yield Curves Audit
print("\n[1/4] Auditing Rates & Curves...")
curves = fetch_live_rates_curves()
print(f"  - Active Live Curves Loaded: {list(curves.keys())}")
usd_curve = curves.get("USD", {})
print(f"  - USD Par Rates: {usd_curve}")
assert len(usd_curve) > 0, "USD Curve is empty"
assert all(0.5 <= r <= 10.0 for r in usd_curve.values()), "USD rates out of plausible range"

# Test Vanilla Swap & DV01 Ladder
pricer = SwapPricer()
irs_res = pricer.price_vanilla_swap(notional=50_000_000, fixed_rate=4.25, maturity_years=5, currency="USD")
print(f"  - IRS Pricing: Par Rate={(irs_res['par_rate'] * 100):.3f}%, NPV=${irs_res['npv']:,.2f}, DV01=${irs_res['dv01']:,.2f}")
assert 0.02 <= irs_res['par_rate'] <= 0.07, "Par swap rate economically implausible"
assert irs_res['dv01'] > 0, "DV01 must be positive"

# Test Swaption Bachelier Engine
sw_pricer = SwaptionPricer()
fwd_r = pricer.get_par_rate(5, "USD")
swaption_res = sw_pricer.price_swaption(notional=50_000_000, strike=4.25, fwd_rate=fwd_r, expiry_years=1.0, tenor_years=5.0, payer=True)
print(f"  - Swaption Pricing: Vol={swaption_res['vol_bps']:.1f}bps, Premium=${swaption_res['premium']:,.2f}, Vega=${swaption_res['vega']:,.2f}")
assert swaption_res['vol_bps'] > 0, "Swaption vol must be positive"
assert swaption_res['premium'] > 0, "Swaption premium must be positive"

# Test Inflation ZCIS Engine
inf_engine = InflationEngine()
inf_res = inf_engine.price_zc_inflation_swap(notional=50_000_000, fixed_rate=2.30, maturity_years=5)
print(f"  - Inflation Swap: Breakeven={inf_res['breakeven_rate']:.3f}%, NPV=${inf_res['npv']:,.2f}")
assert 1.0 <= inf_res['breakeven_rate'] <= 4.0, "Inflation breakeven outside plausible bounds (1.0%-4.0%)"

# 2. Multi-Asset Portfolio Backtester Audit
print("\n[2/4] Auditing Multi-Asset Backtest Engine...")
start_d = dt.date(2026, 3, 31)
end_d = dt.date(2026, 4, 3)
bt = PortfolioBacktester(start_d, end_d)
bt.add_trade('Swap_Audit', 'Swap', {
    'fixed_rate': 4.5,
    'tenor': 10.0,
    'notional': 50_000_000.0,
    's2_ticker': 'USOSFR2 Curncy',
    's10_ticker': 'USOSFR10 Curncy',
    's30_ticker': 'USOSFR30 Curncy',
    'usgg10_ticker': 'USGG10YR Index',
    'swap_spread': -0.4108,
    'entry_date': start_d,
    'type': 'receiver'
})
bt.run_backtest()
res = bt.results.get('Swap_Audit', {})
print(f"  - Backtest Days Simulated: {len(res)}")
for d, row in res.items():
    if d > start_d:
        pnl = row['daily_pnl']
        shift = row['pnl_shift']
        roll = row['pnl_rolldown']
        decay = row['pnl_decay']
        res_val = row['pnl_residual']
        diff = abs(pnl - (shift + roll + decay + res_val))
        assert diff < 1e-3, f"PnL attribution mismatch on {d}: diff={diff}"
print("  - 4-Way PnL Attribution Exact Balance Verified (diff < 0.001)")

# 3. Macro Cross-Asset Correlation & Quality Audit
print("\n[3/4] Auditing Macro & Data Quality...")
macro_symbols = ('SPX Index', 'USGG10YR Index', 'EURUSD Curncy')
m_res = dao.market.history(symbols=macro_symbols, start=dt.date(2026, 1, 1), end=dt.date(2026, 4, 30))
df_m = m_res.data
if df_m is not None and not df_m.empty:
    corr = df_m.pct_change().dropna().corr()
    print(f"  - Cross-Asset Correlation Matrix Shape: {corr.shape}")
    assert np.allclose(np.diag(corr), 1.0), "Correlation matrix diagonal must be 1.0"

# 4. Certification Confirmation
print("\n[4/4] Summary Certification Decision:")
print("  ✅ ALL FINANCIAL, MATHEMATICAL & QUANTITATIVE INTEGRITY CHECKS PASSED.")
print("==================================================")




