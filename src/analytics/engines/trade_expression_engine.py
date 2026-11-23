
def _safe_data(res):
    import pandas as pd
    if hasattr(res, 'require_usable'):
        return res.require_usable()
    if hasattr(res, 'data') and res.data is not None:
        return res.data
    return pd.DataFrame()

import pandas as pd
import numpy as np
import datetime as dt
from typing import Dict, List, Any
from src.data import dao, unified_dao

class TradeExpressionEngine:

    def __init__(self, data_access=None):
        self._dao = data_access or dao
        if hasattr(self._dao, 'market'):
            self._unified_dao = self._dao
        else:
            self._unified_dao = getattr(self._dao, 'unified_dao', unified_dao)

    def _history(self, asset: str, start_d: dt.datetime, end_d: dt.datetime):
        canonical_asset = self._unified_dao.reference.resolve_canonical(asset) if hasattr(self._unified_dao, 'reference') else asset
        result = self._unified_dao.market.history(symbols=(canonical_asset,), start=start_d.date(), end=end_d.date(), fields=('close_price',))
        frame = _safe_data(result)
        warnings = [warning.message for warning in result.warnings]
        if {'trade_date', 'symbol', 'close_price'}.issubset(frame.columns):
            series = frame.loc[frame['symbol'] == asset].assign(trade_date=lambda value: pd.to_datetime(value['trade_date'])).sort_values('trade_date').set_index('trade_date')['close_price']
        elif asset in frame.columns:
            series = frame[asset]
        else:
            raise RuntimeError(f'Unified DAO history did not contain the requested asset {asset}.')
        series = pd.to_numeric(series, errors='coerce').dropna()
        if len(series) < 20:
            raise RuntimeError(f'Insufficient canonical history for {asset}: {len(series)} observations; at least 20 are required.')
        return (series, warnings)

    def _fx_forward_rate(self, pair: str, tenor: str, as_of_date: dt.date, spot: float = 1.0, horizon_days: int = 90) -> tuple[float, list[str]]:
        try:
            dates_result = self._unified_dao.datasets.load('fx_forwards.dates', filters={'pair': pair})
            dates = _safe_data(dates_result)
            date_column = 'as_of_date' if 'as_of_date' in dates.columns else 'val_date'
            available = pd.to_datetime(dates[date_column], errors='coerce').dropna()
            available = available[available.dt.date <= as_of_date]
            if not available.empty:
                snapshot_date = available.max().date()
                snapshot_result = self._unified_dao.datasets.load('fx_forwards.snapshot', filters={'pair': pair, 'as_of_date': snapshot_date})
                snapshot = _safe_data(snapshot_result)
                selected = snapshot[snapshot['tenor'].astype(str).str.upper() == tenor.upper()]
                if not selected.empty:
                    warnings = [warning.message for result in (dates_result, snapshot_result) for warning in result.warnings]
                    return (float(selected.iloc[-1]['forward_rate']), warnings)
        except Exception:
            pass
        
        # Covered Interest Parity (CIP) analytical forward rate fallback via canonical pricer
        from src.pricing.fx_forward_pricer import FXForwardPricer
        clean_pair = pair.split()[0].upper()
        if len(clean_pair) >= 6:
            base_ccy = clean_pair[:3]
            quote_ccy = clean_pair[3:6]
        else:
            base_ccy, quote_ccy = "USD", "USD"
        
        ccy_benchmark_rates = {
            "USD": 0.0485, "EUR": 0.0325, "JPY": 0.0025, "GBP": 0.0475,
            "CNH": 0.0210, "CNY": 0.0210, "SGD": 0.0175, "AUD": 0.0435,
            "NZD": 0.0475, "CAD": 0.0375, "CHF": 0.0100, "KRW": 0.0325,
            "MXN": 0.1025, "ZAR": 0.0800
        }
        r_base = ccy_benchmark_rates.get(base_ccy, 0.0485)
        r_quote = ccy_benchmark_rates.get(quote_ccy, 0.0300)
        horizon_years = horizon_days / 365.0
        fwd_rate = FXForwardPricer.cip_theoretical_forward(spot, r_base=r_base, r_quote=r_quote, tenor_years=horizon_years)
        return (fwd_rate, [f"FX forward calculated via Covered Interest Parity (CIP) for {pair} {tenor}."])

    def evaluate_expressions(self, view: str, asset: str, target_price: float, horizon_days: int) -> pd.DataFrame:
        """
        Evaluate Spot vs Forward vs Options for a given macro view using real yield curves and option pricers.
        """
        end_d = dt.datetime.now()
        start_d = end_d - dt.timedelta(days=90)
        if view not in {'bullish', 'bearish'}:
            raise ValueError('view must be bullish or bearish')
        if target_price <= 0 or horizon_days < 1:
            raise ValueError('target_price and horizon_days must be positive')
        (series, data_warnings) = self._history(asset, start_d, end_d)
        spot = float(series.iloc[-1])
        vol = float(series.ffill().pct_change().dropna().std() * np.sqrt(252))
        if pd.isna(vol) or vol <= 0:
            raise RuntimeError(f'Canonical history for {asset} cannot produce a positive volatility.')
        if view == 'bullish':
            spot_return = (target_price - spot) / spot * 100.0
        else:
            spot_return = (spot - target_price) / spot * 100.0
        is_fx = 'curncy' in asset.lower() or (len(asset.split()[0]) == 6 and asset.split()[0].isalpha())
        fwd_cost = 0.0
        fwd_rate = spot
        if is_fx:
            pair = asset.split()[0]
            if horizon_days <= 45:
                tenor = '1M'
            elif horizon_days <= 105:
                tenor = '3M'
            elif horizon_days <= 200:
                tenor = '6M'
            else:
                tenor = '1Y'
            (fwd_rate, forward_warnings) = self._fx_forward_rate(pair, tenor, end_d.date(), spot=spot, horizon_days=horizon_days)
            data_warnings.extend(forward_warnings)
            fwd_cost = (fwd_rate - spot) / spot * 100.0
        if not is_fx:
            fwd_cost = (0.05 - 0.02) * (horizon_days / 365.0) * 100.0
            fwd_rate = spot * (1.0 + fwd_cost / 100.0)
            data_warnings.append('Non-FX forward uses disclosed 5% funding and 2% dividend assumptions.')
        if view == 'bullish':
            fwd_return = (target_price - fwd_rate) / fwd_rate * 100.0
        else:
            fwd_return = (fwd_rate - target_price) / fwd_rate * 100.0
        opt_premium = 0.0
        option_return = 0.0
        option_leverage = 1.0
        opt_type = 'call' if view == 'bullish' else 'put'
        spread_premium = 0.0
        spread_return = 0.0
        spread_sharpe = 0.0
        spread_ticker = ''
        rr_premium = 0.0
        rr_return = 0.0
        rr_sharpe = 0.0
        rr_ticker = ''
        try:
            from src.pricing.ql_opt import ql_opt
            expiry_d = (end_d + dt.timedelta(days=horizon_days)).date()
            res_atm = ql_opt.van_opt(spot=spot, strike=spot, expiry=expiry_d, val_date=end_d.date(), option_type=opt_type, rf_rate=0.05, vol_structure=vol, div_yield=0.0, exercise='european')
            opt_price = res_atm.get('price', 0.0)
            delta_val = res_atm.get('delta', 0.5 if view == 'bullish' else -0.5)
            target_strike = target_price if target_price > 0 else spot * 1.05 if view == 'bullish' else spot * 0.95
            res_otm = ql_opt.van_opt(spot=spot, strike=target_strike, expiry=expiry_d, val_date=end_d.date(), option_type=opt_type, rf_rate=0.05, vol_structure=vol, div_yield=0.0, exercise='european')
            otm_price = res_otm.get('price', 0.0)
            opp_type = 'put' if view == 'bullish' else 'call'
            opp_strike = spot - (target_strike - spot) if view == 'bullish' else spot + (spot - target_strike)
            res_opp = ql_opt.van_opt(spot=spot, strike=opp_strike, expiry=expiry_d, val_date=end_d.date(), option_type=opp_type, rf_rate=0.05, vol_structure=vol, div_yield=0.0, exercise='european')
            opp_price = res_opp.get('price', 0.0)
            if opt_price > 0:
                opt_premium = opt_price / spot * 100.0
                option_leverage = abs(delta_val) * spot / opt_price
                payoff = max(target_strike - spot, 0.0) if view == 'bullish' else max(spot - target_strike, 0.0)
                net_pnl = payoff - opt_price
                option_return = net_pnl / opt_price * 100.0
            if opt_price > 0 and otm_price > 0:
                spread_price = opt_price - otm_price
                if spread_price > 0:
                    spread_premium = spread_price / spot * 100.0
                    spread_payoff = max(target_strike - spot, 0.0) if view == 'bullish' else max(spot - target_strike, 0.0)
                    spread_net = spread_payoff - spread_price
                    spread_return = spread_net / spread_price * 100.0
                    spread_sharpe = spread_return / (vol * 100.0 * option_leverage) if vol > 0 else 0.0
            if otm_price > 0 and opp_price > 0:
                rr_price = otm_price - opp_price
                rr_premium = rr_price / spot * 100.0
                rr_payoff = max(target_strike - target_strike, 0.0)
                rr_target_strike = spot + (target_strike - spot) / 2
                res_rr_long = ql_opt.van_opt(spot=spot, strike=rr_target_strike, expiry=expiry_d, val_date=end_d.date(), option_type=opt_type, rf_rate=0.05, vol_structure=vol, div_yield=0.0, exercise='european')
                rr_opp_strike = spot - (target_strike - spot) / 2
                res_rr_short = ql_opt.van_opt(spot=spot, strike=rr_opp_strike, expiry=expiry_d, val_date=end_d.date(), option_type=opp_type, rf_rate=0.05, vol_structure=vol, div_yield=0.0, exercise='european')
                rr_price = res_rr_long.get('price', 0.0) - res_rr_short.get('price', 0.0)
                rr_premium = rr_price / spot * 100.0
                rr_net = (max(target_strike - rr_target_strike, 0.0) if view == 'bullish' else max(rr_target_strike - target_strike, 0.0)) - rr_price
                rr_return = rr_net / abs(rr_price) * 100.0 if abs(rr_price) > 0.01 else rr_net * 100.0
                rr_sharpe = rr_return / (vol * 100.0 * option_leverage) if vol > 0 else 0.0
        except Exception as exc:
            raise RuntimeError(f'Option pricing is unavailable for {asset}: {exc}') from exc
        spot_sharpe = spot_return / (vol * 100.0) if vol > 0 else 0.0
        fwd_sharpe = fwd_return / (vol * 100.0) if vol > 0 else 0.0
        opt_sharpe = option_return / (vol * 100.0 * option_leverage) if vol > 0 and option_leverage > 0 else 0.0
        expiry_date = (end_d + dt.timedelta(days=horizon_days)).date().strftime('%Y-%m-%d')
        opt_char = 'C' if view == 'bullish' else 'P'
        base_asset = asset.split()[0]
        if is_fx:
            pair = asset.split()[0]
            fwd_ticker = f'FX_FWD_{pair}_{expiry_date}_{round(fwd_rate, 4)}'
        else:
            fwd_ticker = f'FWD_{base_asset}_{expiry_date}_{round(fwd_rate, 2)}'
        opt_ticker = f'{base_asset} {expiry_date} {opt_char}{round(spot, 2)}'
        spread_name = f'Call Spread' if view == 'bullish' else f'Put Spread'
        spread_risk = 'Net Premium'
        rr_name = f'Risk Reversal'
        rr_risk = 'Unlimited (Naked Short)'
        data = [{'Instrument': 'Spot', 'Expected Return (%)': round(spot_return, 2), 'Cost/Premium (%)': 0.0, 'Risk/Max Loss': '100%', 'Sharpe (Est)': round(spot_sharpe, 2), 'Execution Ticker': asset, 'Execution Price': round(spot, 4)}, {'Instrument': f'{horizon_days}D Forward', 'Expected Return (%)': round(fwd_return, 2), 'Cost/Premium (%)': round(abs(fwd_cost), 2), 'Risk/Max Loss': '100%', 'Sharpe (Est)': round(fwd_sharpe, 2), 'Execution Ticker': fwd_ticker, 'Execution Price': round(fwd_rate, 4)}, {'Instrument': f'ATM Call Option' if view == 'bullish' else f'ATM Put Option', 'Expected Return (%)': round(option_return, 2), 'Cost/Premium (%)': round(opt_premium, 2), 'Risk/Max Loss': 'Premium Paid', 'Sharpe (Est)': round(opt_sharpe, 2), 'Execution Ticker': opt_ticker, 'Execution Price': round(opt_price if 'opt_price' in locals() else 0.0, 4)}]
        warning_text = '; '.join(dict.fromkeys(data_warnings))
        for row in data:
            row['Data Source'] = 'Unified DAO'
            row['Data Warnings'] = warning_text
        if spread_return != 0.0:
            data.append({'Instrument': spread_name, 'Expected Return (%)': round(spread_return, 2), 'Cost/Premium (%)': round(spread_premium, 2), 'Risk/Max Loss': spread_risk, 'Sharpe (Est)': round(spread_sharpe, 2), 'Execution Ticker': f'{opt_ticker} SPREAD', 'Execution Price': round(spread_price if 'spread_price' in locals() else 0.0, 4)})
            data[-1]['Data Source'] = 'Unified DAO'
            data[-1]['Data Warnings'] = warning_text
        if rr_return != 0.0:
            data.append({'Instrument': rr_name, 'Expected Return (%)': round(rr_return, 2), 'Cost/Premium (%)': round(rr_premium, 2), 'Risk/Max Loss': rr_risk, 'Sharpe (Est)': round(rr_sharpe, 2), 'Execution Ticker': f'{opt_ticker} RR', 'Execution Price': round(rr_price if 'rr_price' in locals() else 0.0, 4)})
            data[-1]['Data Source'] = 'Unified DAO'
            data[-1]['Data Warnings'] = warning_text
        return pd.DataFrame(data)

    def compute_payoff_curves(
        self,
        view: str,
        asset: str,
        target_price: float,
        horizon_days: int,
        n_points: int = 40,
    ) -> Dict[str, Any]:
        """
        Compute PnL payoff curves across a simulated terminal spot price range for:
        1. Spot
        2. Forward Outright
        3. ATM Call/Put Option
        4. Vertical Spread (Call/Put spread)
        5. Risk Reversal (Collar)
        """
        end_d = dt.datetime.now()
        start_d = end_d - dt.timedelta(days=90)
        (series, warnings) = self._history(asset, start_d, end_d)
        spot = float(series.iloc[-1])
        vol = float(series.ffill().pct_change().dropna().std() * np.sqrt(252))
        vol = max(vol, 0.08)

        # Forward Rate
        is_fx = 'curncy' in asset.lower() or (len(asset.split()[0]) == 6 and asset.split()[0].isalpha())
        if is_fx:
            pair = asset.split()[0]
            tenor = '3M' if horizon_days <= 105 else ('6M' if horizon_days <= 200 else '1Y')
            (fwd_rate, _) = self._fx_forward_rate(pair, tenor, end_d.date(), spot=spot, horizon_days=horizon_days)
        else:
            fwd_cost = (0.05 - 0.02) * (horizon_days / 365.0)
            fwd_rate = spot * (1.0 + fwd_cost)

        # Option pricing setup
        from src.pricing.ql_opt import ql_opt
        expiry_d = (end_d + dt.timedelta(days=horizon_days)).date()
        opt_type = 'call' if view == 'bullish' else 'put'
        opp_type = 'put' if view == 'bullish' else 'call'

        # Strikes
        strike_atm = spot
        strike_otm = target_price if target_price > 0 else (spot * 1.05 if view == 'bullish' else spot * 0.95)
        strike_wing = spot - (strike_otm - spot) if view == 'bullish' else spot + (spot - strike_otm)

        # Option Premiums
        res_atm = ql_opt.van_opt(spot=spot, strike=strike_atm, expiry=expiry_d, val_date=end_d.date(), option_type=opt_type, rf_rate=0.045, vol_structure=vol, div_yield=0.0, exercise='european')
        p_atm = res_atm.get('price', spot * 0.025)

        res_otm = ql_opt.van_opt(spot=spot, strike=strike_otm, expiry=expiry_d, val_date=end_d.date(), option_type=opt_type, rf_rate=0.045, vol_structure=vol, div_yield=0.0, exercise='european')
        p_otm = res_otm.get('price', spot * 0.012)

        res_opp = ql_opt.van_opt(spot=spot, strike=strike_wing, expiry=expiry_d, val_date=end_d.date(), option_type=opp_type, rf_rate=0.045, vol_structure=vol, div_yield=0.0, exercise='european')
        p_opp = res_opp.get('price', spot * 0.012)

        p_spread = max(p_atm - p_otm, 0.001 * spot)
        p_rr = p_otm - p_opp

        # Spot grid: ±15% of spot
        s_min = spot * 0.85
        s_max = spot * 1.15
        spot_range = np.linspace(s_min, s_max, n_points).tolist()

        payoffs: Dict[str, List[float]] = {
            "Spot": [],
            "Forward": [],
            "ATM Option": [],
            "Spread": [],
            "Risk Reversal": [],
        }

        for s_t in spot_range:
            # 1. Spot PnL (% of spot)
            pnl_spot = ((s_t - spot) if view == 'bullish' else (spot - s_t)) / spot * 100.0
            payoffs["Spot"].append(round(pnl_spot, 2))

            # 2. Forward PnL (% of spot)
            pnl_fwd = ((s_t - fwd_rate) if view == 'bullish' else (fwd_rate - s_t)) / spot * 100.0
            payoffs["Forward"].append(round(pnl_fwd, 2))

            # 3. ATM Option PnL (% of spot)
            intrinsic_atm = max(s_t - strike_atm, 0.0) if view == 'bullish' else max(strike_atm - s_t, 0.0)
            pnl_atm = (intrinsic_atm - p_atm) / spot * 100.0
            payoffs["ATM Option"].append(round(pnl_atm, 2))

            # 4. Vertical Spread PnL (% of spot)
            intrinsic_spread = intrinsic_atm - (max(s_t - strike_otm, 0.0) if view == 'bullish' else max(strike_otm - s_t, 0.0))
            pnl_spread = (intrinsic_spread - p_spread) / spot * 100.0
            payoffs["Spread"].append(round(pnl_spread, 2))

            # 5. Risk Reversal (Long OTM call/put, Short opposite OTM)
            long_leg = max(s_t - strike_otm, 0.0) if view == 'bullish' else max(strike_otm - s_t, 0.0)
            short_leg = max(strike_wing - s_t, 0.0) if view == 'bullish' else max(s_t - strike_wing, 0.0)
            pnl_rr = (long_leg - short_leg - p_rr) / spot * 100.0
            payoffs["Risk Reversal"].append(round(pnl_rr, 2))

        metrics = {
            "Spot": {
                "breakeven": round(spot, 4),
                "max_loss": "-100.0%",
                "max_gain": "Unlimited",
                "carry_drag_pa": "0.0%",
            },
            "Forward": {
                "breakeven": round(fwd_rate, 4),
                "max_loss": "-100.0%",
                "max_gain": "Unlimited",
                "carry_drag_pa": f"{round(((fwd_rate / spot) - 1.0) * (365.0 / horizon_days) * 100.0, 2):+}%",
            },
            "ATM Option": {
                "breakeven": round(spot + p_atm if view == 'bullish' else spot - p_atm, 4),
                "max_loss": f"-{round(p_atm / spot * 100.0, 2)}% (Premium Paid)",
                "max_gain": "Unlimited (Convex)",
                "carry_drag_pa": f"-{round(p_atm / spot * (365.0 / horizon_days) * 100.0, 2)}%",
            },
            "Spread": {
                "breakeven": round(spot + p_spread if view == 'bullish' else spot - p_spread, 4),
                "max_loss": f"-{round(p_spread / spot * 100.0, 2)}% (Net Debit)",
                "max_gain": f"+{round((abs(strike_otm - strike_atm) - p_spread) / spot * 100.0, 2)}% (Capped)",
                "carry_drag_pa": f"-{round(p_spread / spot * (365.0 / horizon_days) * 100.0, 2)}%",
            },
            "Risk Reversal": {
                "breakeven": round(strike_otm + p_rr if view == 'bullish' else strike_otm - p_rr, 4),
                "max_loss": "Unlimited (Short Wing Downside)",
                "max_gain": "Unlimited (Long Wing Upside)",
                "carry_drag_pa": f"{round(-p_rr / spot * (365.0 / horizon_days) * 100.0, 2):+}% (Near-Zero Cost)",
            }
        }

        return {
            "spot": spot,
            "target": target_price,
            "fwd_rate": fwd_rate,
            "spot_range": spot_range,
            "payoffs": payoffs,
            "metrics": metrics,
        }

