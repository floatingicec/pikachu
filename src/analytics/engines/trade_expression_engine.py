
def _safe_data(res):
    import pandas as pd
    if hasattr(res, 'require_usable'):
        return res.require_usable()
    if hasattr(res, 'data') and res.data is not None:
        return res.data
    return pd.DataFrame()

import math
import pandas as pd
import numpy as np
import datetime as dt
from typing import Dict, List, Any, Optional
from src.data import dao, unified_dao
from src.data.access.types import DataStatus

_CCY_SHORT_RATE_TICKERS: dict[str, tuple[str, ...]] = {
    "USD": ("USOSFRC Curncy", "USOSFRA Curncy", "SOFRRATE Index", "USOSFRF Curncy", "USOSFR1 Curncy"),
    "EUR": ("EESWEC Curncy", "EESWEA Curncy", "ESTRON Index", "ESTR Index", "EESWEF Curncy", "EESWE1 Curncy"),
    "JPY": ("JYSO3M Curncy", "JYSO1M Curncy", "MUTKCALM Index", "JYSO6M Curncy", "JYSO1 Curncy"),
    "GBP": ("BPSWSC Curncy", "BPSWSA Curncy", "SONIO/N Index", "BPSWSF Curncy", "BPSWS1 Curncy"),
    "CHF": ("SFSNT3M Curncy", "SFSNT1M Curncy", "SSARON Index"),
    "AUD": ("ADSO3M Curncy", "ADSWAP1Q Curncy", "RBACOR Index"),
    "NZD": ("NDSO3M Curncy", "NDSWAP1 Curncy"),
    "CAD": ("CDSO3M Curncy", "CAONREPO Index"),
    "CNH": ("CNHHI3M Index", "CCSWO3 Curncy", "CCSWNI1 Curncy"),
    "CNY": ("CCSWNI1 Curncy", "SHIF3M Index"),
    "HKD": ("HIHD03M Index", "HDSWAP1 Curncy"),
    "SGD": ("SIBF3M Index", "SDSOAS3M Curncy", "SORA Index"),
    "KRW": ("KWCDC Curncy", "KWSWNI1 Curncy"),
    "INR": ("IRSWNI1 Curncy",),
    "MXN": ("MXIBTIIE Index",),
    "ZAR": ("JIBA3M Index",),
}

_FX_VOL_PREFIX: dict[str, str] = {
    "EURUSD": "EUR",
    "USDJPY": "JPY",
    "GBPUSD": "GBP",
    "AUDUSD": "AUD",
    "NZDUSD": "NZD",
    "USDCAD": "CAD",
    "USDCHF": "CHF",
    "USDCNH": "CNH",
    "USDCNY": "CNY",
    "USDSGD": "SGD",
    "USDKRW": "KRW",
    "USDINR": "INR",
    "USDMXN": "MXN",
    "USDZAR": "ZAR",
}


class TradeExpressionEngine:

    def __init__(self, data_access=None):
        self._uses_default_dao = data_access is None
        self._dao = data_access or dao
        if hasattr(self._dao, 'market'):
            self._unified_dao = self._dao
        else:
            self._unified_dao = getattr(self._dao, 'unified_dao', unified_dao)

    def _history(self, asset: str, start_d: dt.datetime, end_d: dt.datetime):
        ref = getattr(self._unified_dao, 'reference', None)
        canonical_asset = (
            str(ref.resolve_canonical(asset))
            if ref is not None and callable(getattr(ref, 'resolve_canonical', None))
            else asset
        )
        result = self._unified_dao.market.history(
            symbols=(canonical_asset,),
            start=start_d.date(),
            end=end_d.date(),
            fields=('close_price',),
        )
        frame = _safe_data(result)
        warnings = [warning.message for warning in getattr(result, 'warnings', ())]
        if {'trade_date', 'symbol', 'close_price'}.issubset(frame.columns):
            canon_mask = frame['symbol'] == canonical_asset
            selected = frame.loc[canon_mask] if canon_mask.any() else frame.loc[frame['symbol'] == asset]
            if selected.empty:
                raise RuntimeError(
                    f'Unified DAO history did not contain the requested asset {asset} (canonical: {canonical_asset}).'
                )
            series = (
                selected.assign(trade_date=lambda value: pd.to_datetime(value['trade_date']))
                .sort_values('trade_date')
                .set_index('trade_date')['close_price']
            )
        elif canonical_asset in frame.columns:
            series = frame[canonical_asset]
        elif asset in frame.columns:
            series = frame[asset]
        else:
            raise RuntimeError(
                f'Unified DAO history did not contain the requested asset {asset} (canonical: {canonical_asset}).'
            )
        series = pd.to_numeric(series, errors='coerce').dropna()
        if len(series) < 20:
            raise RuntimeError(f'Insufficient canonical history for {asset}: {len(series)} observations; at least 20 are required.')
        return (series, warnings)

    @staticmethod
    def _horizon_tenor_order(horizon_days: int) -> tuple[str, ...]:
        if horizon_days <= 45:
            return ('1M', '2M', '3M', '1W', 'ON', '6M', '1Y')
        if horizon_days <= 105:
            return ('3M', '2M', '1M', '6M', '1Y', '1W', 'ON')
        if horizon_days <= 200:
            return ('6M', '3M', '1Y', '1M', 'ON')
        return ('1Y', '6M', '3M', '1M', 'ON')

    def _lookup_ccy_rate_from_dao(self, ccy: str, horizon_days: int = 90) -> Optional[float]:
        """Resolve annualized decimal short-end interest rate for ``ccy`` strictly from live DAO."""
        ccy_u = str(ccy or '').strip().upper()
        tenor_order = self._horizon_tenor_order(horizon_days)

        # 1. Preferred live_curve_loader when running against the default Unified DAO singleton
        if self._uses_default_dao:
            try:
                from src.pricing.rates.live_curve_loader import fetch_currency_rate_pillars
                pillars, _src = fetch_currency_rate_pillars(ccy_u, allow_static_fallback=False)
                if isinstance(pillars, dict) and pillars:
                    for key in tenor_order:
                        val = pillars.get(key)
                        if val is not None and np.isfinite(float(val)):
                            rate = float(val)
                            return rate / 100.0 if abs(rate) > 0.35 else rate
                    for val in pillars.values():
                        if val is not None and np.isfinite(float(val)):
                            rate = float(val)
                            return rate / 100.0 if abs(rate) > 0.35 else rate
            except Exception:
                pass

        # 2. Direct lookup against injected/active DAO market quotes (respects test mocks; no ingest)
        tickers = _CCY_SHORT_RATE_TICKERS.get(ccy_u, ())
        market = getattr(self._unified_dao, 'market', None)
        if tickers and market is not None:
            latest_fn = getattr(market, 'latest_quotes', None)
            if callable(latest_fn):
                try:
                    q_res = latest_fn(tickers, lookback_days=45, allow_ingest=False)
                    q_map = getattr(q_res, 'data', None)
                    if isinstance(q_map, dict):
                        for tkr in tickers:
                            raw = q_map.get(tkr)
                            if raw is not None and np.isfinite(float(raw)):
                                rate = float(raw)
                                if -10.0 <= rate <= 50.0:
                                    return rate / 100.0 if abs(rate) > 0.35 else rate
                except Exception:
                    pass

        # 3. Fallback to stored curve_objects snapshots via DAO datasets
        datasets = getattr(self._unified_dao, 'datasets', None)
        if datasets is not None and callable(getattr(datasets, 'load', None)):
            end_d = dt.date.today()
            start_d = end_d - dt.timedelta(days=45)
            for ckey in (f'{ccy_u}-OIS', f'{ccy_u}-IRS', f'{ccy_u}-OFFSHORE'):
                try:
                    c_res = datasets.load(
                        'curves.history',
                        filters={'curve_key': ckey, 'start_date': start_d, 'end_date': end_d},
                    )
                    c_df = getattr(c_res, 'data', None)
                    if isinstance(c_df, pd.DataFrame) and not c_df.empty and 'tenor_rates' in c_df.columns:
                        latest_tr = c_df.sort_values('as_of_date').iloc[-1]['tenor_rates']
                        if isinstance(latest_tr, str):
                            import json
                            latest_tr = json.loads(latest_tr)
                        if isinstance(latest_tr, dict):
                            for key in tenor_order:
                                val = latest_tr.get(key)
                                if val is not None and np.isfinite(float(val)):
                                    rate = float(val)
                                    return rate / 100.0 if abs(rate) > 0.35 else rate
                except Exception:
                    continue

        return None

    def _resolve_pricing_rates(
        self,
        asset: str,
        *,
        horizon_days: int = 90,
        r_dom: Optional[float] = None,
        r_for: Optional[float] = None,
    ) -> tuple[bool, float, float]:
        is_fx = 'curncy' in asset.lower() or (len(asset.split()[0]) == 6 and asset.split()[0].isalpha())
        if not is_fx:
            dom = float(r_dom) if r_dom is not None else self._lookup_ccy_rate_from_dao('USD', horizon_days=horizon_days)
            if dom is None:
                raise RuntimeError(
                    f'{DataStatus.UNAVAILABLE.value}: Live USD benchmark funding rate unavailable in Unified DAO for {asset}.'
                )
            div = float(r_for) if r_for is not None else 0.0
            return False, dom, div

        clean_pair = asset.split()[0].upper()
        base_ccy = clean_pair[:3]
        quote_ccy = clean_pair[3:6]
        resolved_for = float(r_for) if r_for is not None else self._lookup_ccy_rate_from_dao(base_ccy, horizon_days=horizon_days)
        resolved_dom = float(r_dom) if r_dom is not None else self._lookup_ccy_rate_from_dao(quote_ccy, horizon_days=horizon_days)
        missing_ccys = [
            ccy for ccy, val in ((base_ccy, resolved_for), (quote_ccy, resolved_dom)) if val is None
        ]
        if missing_ccys:
            raise RuntimeError(
                f'{DataStatus.UNAVAILABLE.value}: Live DAO benchmark rates unavailable for {", ".join(missing_ccys)} ({asset}).'
            )
        return True, float(resolved_dom), float(resolved_for)

    def _resolve_option_vols(
        self,
        asset: str,
        is_fx: bool,
        tenor: str,
        realized_vol: float,
        as_of_date: dt.date,
    ) -> tuple[float, float, float, list[str]]:
        """Resolve ATM implied vol and 25D RR wing vols (call, put) from live DAO when available."""
        warnings: list[str] = []
        vol_atm = max(float(realized_vol), 1e-4)
        vol_call_wing = vol_atm
        vol_put_wing = vol_atm

        if not is_fx:
            return vol_atm, vol_call_wing, vol_put_wing, warnings

        clean_pair = asset.split()[0].upper()
        pfx = _FX_VOL_PREFIX.get(clean_pair)
        market = getattr(self._unified_dao, 'market', None)
        latest_fn = getattr(market, 'latest_quotes', None) if market is not None else None
        if not pfx or not callable(latest_fn):
            return vol_atm, vol_call_wing, vol_put_wing, warnings

        atm_tkr = f'{pfx}V{tenor} Curncy'
        rr_tkr = f'{pfx}25R{tenor} Curncy'
        try:
            q_res = latest_fn((atm_tkr, rr_tkr), lookback_days=45, as_of=as_of_date, allow_ingest=False)
            q_map = getattr(q_res, 'data', None) if q_res is not None else None
            if isinstance(q_map, dict):
                raw_atm = q_map.get(atm_tkr)
                if raw_atm is not None and np.isfinite(float(raw_atm)) and 0.5 <= float(raw_atm) <= 150.0:
                    vol_atm = float(raw_atm) / 100.0
                    vol_call_wing = vol_atm
                    vol_put_wing = vol_atm
                else:
                    warnings.append(f'Using realized volatility ({vol_atm * 100:.1f}%); {atm_tkr} unavailable in DAO.')

                raw_rr = q_map.get(rr_tkr)
                if raw_rr is not None and np.isfinite(float(raw_rr)) and abs(float(raw_rr)) <= 30.0:
                    rr_dec = float(raw_rr) / 100.0
                    vol_call_wing = max(vol_atm + 0.5 * rr_dec, 1e-4)
                    vol_put_wing = max(vol_atm - 0.5 * rr_dec, 1e-4)
        except Exception:
            warnings.append(f'Using realized volatility ({vol_atm * 100:.1f}%); implied vol lookup failed for {clean_pair}.')

        return vol_atm, vol_call_wing, vol_put_wing, warnings

    def _fx_forward_rate(
        self,
        pair: str,
        tenor: str,
        as_of_date: dt.date,
        spot: float = 1.0,
        horizon_days: int = 90,
        r_base: Optional[float] = None,
        r_quote: Optional[float] = None,
    ) -> tuple[float, list[str]]:
        stale_fwd_fallback: tuple[float, dt.date, list[str]] | None = None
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
                    fwd_val = float(selected.iloc[-1]['forward_rate'])
                    if (as_of_date - snapshot_date).days <= 7:
                        return (fwd_val, warnings)
                    stale_fwd_fallback = (fwd_val, snapshot_date, warnings)
        except Exception:
            pass

        # Covered Interest Parity (CIP) analytical forward rate from live DAO benchmark rates
        try:
            from src.pricing.fx_forward_pricer import FXForwardPricer
            _, resolved_quote, resolved_base = self._resolve_pricing_rates(
                f'{pair.split()[0].upper()} Curncy',
                horizon_days=horizon_days,
                r_dom=r_quote,
                r_for=r_base,
            )
            horizon_years = horizon_days / 365.0
            fwd_rate = FXForwardPricer.cip_theoretical_forward(
                spot,
                r_base=resolved_base,
                r_quote=resolved_quote,
                tenor_years=horizon_years,
                pair=pair.split()[0].upper(),
            )
            return (fwd_rate, [f'FX forward calculated via live-DAO Covered Interest Parity (CIP) for {pair} {tenor}.'])
        except Exception:
            if stale_fwd_fallback is not None:
                fwd_val, snap_dt, warns = stale_fwd_fallback
                warns.append(f'DataStatus.DEGRADED: Legacy fx_forwards snapshot as-of {snap_dt.isoformat()} used for {pair} {tenor}.')
                return (fwd_val, warns)
            raise

    def evaluate_expressions(
        self,
        view: str,
        asset: str,
        target_price: float,
        horizon_days: int,
        *,
        r_dom: Optional[float] = None,
        r_for: Optional[float] = None,
    ) -> pd.DataFrame:
        """
        Evaluate Spot vs Forward vs Options for a given macro view using live DAO yield curves,
        implied volatility / 25D RR skew where available, and horizon-scaled Sharpe ratios.
        """
        end_d = dt.datetime.now()
        start_d = end_d - dt.timedelta(days=90)
        if view not in {'bullish', 'bearish'}:
            raise ValueError('view must be bullish or bearish')
        if target_price <= 0 or horizon_days < 1:
            raise ValueError('target_price and horizon_days must be positive')
        (series, data_warnings) = self._history(asset, start_d, end_d)
        spot = float(series.iloc[-1])
        realized_vol = float(series.ffill().pct_change().dropna().std() * np.sqrt(252))
        if pd.isna(realized_vol) or realized_vol <= 0:
            raise RuntimeError(f'Canonical history for {asset} cannot produce a positive volatility.')
        realized_vol = max(realized_vol, 1e-4)

        is_fx, r_dom_val, r_for_val = self._resolve_pricing_rates(
            asset, horizon_days=horizon_days, r_dom=r_dom, r_for=r_for
        )
        tenor = '1M' if horizon_days <= 45 else ('3M' if horizon_days <= 105 else ('6M' if horizon_days <= 200 else '1Y'))
        vol_atm, vol_call_wing, vol_put_wing, vol_warnings = self._resolve_option_vols(
            asset, is_fx, tenor, realized_vol, end_d.date()
        )
        data_warnings.extend(vol_warnings)
        horizon_years = max(float(horizon_days), 1.0) / 365.0
        horizon_vol_pct = vol_atm * math.sqrt(horizon_years) * 100.0

        if view == 'bullish':
            spot_return = (target_price - spot) / spot * 100.0
        else:
            spot_return = (spot - target_price) / spot * 100.0
        fwd_cost = 0.0
        fwd_rate = spot
        if is_fx:
            pair = asset.split()[0]
            (fwd_rate, forward_warnings) = self._fx_forward_rate(
                pair,
                tenor,
                end_d.date(),
                spot=spot,
                horizon_days=horizon_days,
                r_base=r_for_val,
                r_quote=r_dom_val,
            )
            data_warnings.extend(forward_warnings)
            fwd_cost = (fwd_rate - spot) / spot * 100.0
        else:
            fwd_cost = (r_dom_val - r_for_val) * horizon_years * 100.0
            fwd_rate = spot * (1.0 + fwd_cost / 100.0)
            data_warnings.append(
                f'Non-FX forward uses live DAO funding ({r_dom_val * 100:.2f}%) and dividend yield ({r_for_val * 100:.2f}%).'
            )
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
        rr_premium = 0.0
        rr_return = 0.0
        rr_sharpe = 0.0
        atm_delta = 0.5 if view == 'bullish' else -0.5
        atm_vega_pct = 0.0
        atm_theta_pct = 0.0
        spread_delta = 0.0
        spread_vega_pct = 0.0
        spread_theta_pct = 0.0
        rr_delta = 0.0
        rr_vega_pct = 0.0
        rr_theta_pct = 0.0

        if view == 'bullish':
            if target_price > spot:
                effective_otm_strike = target_price
            else:
                effective_otm_strike = spot * 1.05
                data_warnings.append("Target price is below spot for a Bullish view; using +5% OTM strike for spread/RR structure.")
        else:
            if 0 < target_price < spot:
                effective_otm_strike = target_price
            else:
                effective_otm_strike = spot * 0.95
                data_warnings.append("Target price is above spot for a Bearish view; using -5% OTM strike for spread/RR structure.")

        try:
            from src.pricing.ql_opt import ql_opt
            expiry_d = (end_d + dt.timedelta(days=horizon_days)).date()
            vol_otm = vol_call_wing if opt_type == 'call' else vol_put_wing
            opp_type = 'put' if view == 'bullish' else 'call'
            vol_opp = vol_call_wing if opp_type == 'call' else vol_put_wing

            res_atm = ql_opt.van_opt(
                spot=spot, strike=spot, expiry=expiry_d, val_date=end_d.date(),
                option_type=opt_type, rf_rate=r_dom_val, vol_structure=vol_atm, div_yield=r_for_val, exercise='european'
            )
            opt_price = float(res_atm.get('price', 0.0))
            atm_delta = float(res_atm.get('delta', 0.5 if view == 'bullish' else -0.5))
            atm_vega_pct = float(res_atm.get('vega', 0.0)) / spot * 100.0
            atm_theta_pct = float(res_atm.get('theta', 0.0)) / spot * 100.0

            target_strike = effective_otm_strike
            res_otm = ql_opt.van_opt(
                spot=spot, strike=target_strike, expiry=expiry_d, val_date=end_d.date(),
                option_type=opt_type, rf_rate=r_dom_val, vol_structure=vol_otm, div_yield=r_for_val, exercise='european'
            )
            otm_price = float(res_otm.get('price', 0.0))
            otm_delta = float(res_otm.get('delta', 0.25 if view == 'bullish' else -0.25))
            otm_vega_pct = float(res_otm.get('vega', 0.0)) / spot * 100.0
            otm_theta_pct = float(res_otm.get('theta', 0.0)) / spot * 100.0

            opp_strike = spot - (target_strike - spot) if view == 'bullish' else spot + (spot - target_strike)
            res_opp = ql_opt.van_opt(
                spot=spot, strike=opp_strike, expiry=expiry_d, val_date=end_d.date(),
                option_type=opp_type, rf_rate=r_dom_val, vol_structure=vol_opp, div_yield=r_for_val, exercise='european'
            )
            opp_price = float(res_opp.get('price', 0.0))
            opp_delta = float(res_opp.get('delta', -0.25 if view == 'bullish' else 0.25))
            opp_vega_pct = float(res_opp.get('vega', 0.0)) / spot * 100.0
            opp_theta_pct = float(res_opp.get('theta', 0.0)) / spot * 100.0

            if opt_price > 0:
                opt_premium = opt_price / spot * 100.0
                option_leverage = max(abs(atm_delta) * spot / opt_price, 0.1)
                payoff = max(target_price - spot, 0.0) if view == 'bullish' else max(spot - target_price, 0.0)
                net_pnl = payoff - opt_price
                option_return = net_pnl / opt_price * 100.0
            if opt_price > 0 and otm_price >= 0:
                spread_price = max(opt_price - otm_price, 1e-6 * spot)
                spread_premium = spread_price / spot * 100.0
                spread_payoff = (
                    (max(target_price - spot, 0.0) - max(target_price - target_strike, 0.0))
                    if view == 'bullish'
                    else (max(spot - target_price, 0.0) - max(target_strike - target_price, 0.0))
                )
                spread_net = spread_payoff - spread_price
                spread_return = spread_net / spread_price * 100.0
                spread_delta = atm_delta - otm_delta
                spread_leverage = max(abs(spread_delta) * spot / spread_price, 0.1)
                spread_sharpe = spread_return / (horizon_vol_pct * spread_leverage) if horizon_vol_pct > 0 else 0.0
                spread_vega_pct = atm_vega_pct - otm_vega_pct
                spread_theta_pct = atm_theta_pct - otm_theta_pct
            if otm_price > 0 and opp_price >= 0:
                rr_price = otm_price - opp_price
                rr_premium = rr_price / spot * 100.0
                long_rr_payoff = max(target_price - target_strike, 0.0) if view == 'bullish' else max(target_strike - target_price, 0.0)
                short_rr_payoff = max(opp_strike - target_price, 0.0) if view == 'bullish' else max(target_price - opp_strike, 0.0)
                rr_net = (long_rr_payoff - short_rr_payoff) - rr_price
                rr_denom = max(abs(rr_price), spot * 0.005)
                rr_return = rr_net / rr_denom * 100.0
                rr_delta = otm_delta - opp_delta
                rr_leverage = max(abs(rr_delta) * spot / rr_denom, 0.1)
                rr_sharpe = rr_return / (horizon_vol_pct * rr_leverage) if horizon_vol_pct > 0 else 0.0
                rr_vega_pct = otm_vega_pct - opp_vega_pct
                rr_theta_pct = otm_theta_pct - opp_theta_pct
        except Exception as exc:
            raise RuntimeError(f'Option pricing is unavailable for {asset}: {exc}') from exc

        spot_sharpe = spot_return / horizon_vol_pct if horizon_vol_pct > 0 else 0.0
        fwd_sharpe = fwd_return / horizon_vol_pct if horizon_vol_pct > 0 else 0.0
        opt_sharpe = option_return / (horizon_vol_pct * option_leverage) if horizon_vol_pct > 0 and option_leverage > 0 else 0.0
        expiry_date = (end_d + dt.timedelta(days=horizon_days)).date().strftime('%Y-%m-%d')
        opt_char = 'C' if view == 'bullish' else 'P'
        base_asset = asset.split()[0]
        if is_fx:
            pair = asset.split()[0]
            fwd_ticker = f'FX_FWD_{pair}_{expiry_date}_{round(fwd_rate, 4)}'
        else:
            fwd_ticker = f'FWD_{base_asset}_{expiry_date}_{round(fwd_rate, 2)}'
        opt_ticker = f'{base_asset} {expiry_date} {opt_char}{round(spot, 2)}'
        dir_sign = 1.0 if view == 'bullish' else -1.0
        spot_label = 'Long Spot' if view == 'bullish' else 'Short Spot'
        fwd_label = f'{horizon_days}D Long Forward' if view == 'bullish' else f'{horizon_days}D Short Forward'
        spread_name = 'Bull Call Spread' if view == 'bullish' else 'Bear Put Spread'
        rr_name = 'Bullish Risk Reversal' if view == 'bullish' else 'Bearish Risk Reversal'
        warning_text = '; '.join(dict.fromkeys(data_warnings))

        data = [
            {
                'Instrument': spot_label,
                'Expected Return (%)': round(spot_return, 2),
                'Cost/Premium (%)': 0.0,
                'Delta': round(dir_sign * 1.0, 3),
                'Vega (%)': 0.0,
                'Theta (1D %)': 0.0,
                'Risk/Max Loss': '100%' if view == 'bullish' else 'Unlimited (Short)',
                'Sharpe (Est)': round(spot_sharpe, 2),
                'Execution Ticker': asset,
                'Execution Price': round(spot, 4),
                'Data Source': 'Unified DAO',
                'Data Warnings': warning_text,
            },
            {
                'Instrument': fwd_label,
                'Expected Return (%)': round(fwd_return, 2),
                'Cost/Premium (%)': round(abs(fwd_cost), 2),
                'Delta': round(dir_sign * 1.0, 3),
                'Vega (%)': 0.0,
                'Theta (1D %)': round((-fwd_cost / max(horizon_days, 1)) if view == 'bullish' else (fwd_cost / max(horizon_days, 1)), 4),
                'Risk/Max Loss': '100%' if view == 'bullish' else 'Unlimited (Short)',
                'Sharpe (Est)': round(fwd_sharpe, 2),
                'Execution Ticker': fwd_ticker,
                'Execution Price': round(fwd_rate, 4),
                'Data Source': 'Unified DAO',
                'Data Warnings': warning_text,
            },
            {
                'Instrument': 'ATM Call Option' if view == 'bullish' else 'ATM Put Option',
                'Expected Return (%)': round(option_return, 2),
                'Cost/Premium (%)': round(opt_premium, 2),
                'Delta': round(atm_delta, 3),
                'Vega (%)': round(atm_vega_pct, 3),
                'Theta (1D %)': round(atm_theta_pct, 4),
                'Risk/Max Loss': 'Premium Paid',
                'Sharpe (Est)': round(opt_sharpe, 2),
                'Execution Ticker': opt_ticker,
                'Execution Price': round(opt_price if 'opt_price' in locals() else 0.0, 4),
                'Data Source': 'Unified DAO',
                'Data Warnings': warning_text,
            },
            {
                'Instrument': spread_name,
                'Expected Return (%)': round(spread_return, 2),
                'Cost/Premium (%)': round(spread_premium, 2),
                'Delta': round(spread_delta, 3),
                'Vega (%)': round(spread_vega_pct, 3),
                'Theta (1D %)': round(spread_theta_pct, 4),
                'Risk/Max Loss': 'Net Debit',
                'Sharpe (Est)': round(spread_sharpe, 2),
                'Execution Ticker': f'{opt_ticker} SPREAD',
                'Execution Price': round(spread_price if 'spread_price' in locals() else 0.0, 4),
                'Data Source': 'Unified DAO',
                'Data Warnings': warning_text,
            },
            {
                'Instrument': rr_name,
                'Expected Return (%)': round(rr_return, 2),
                'Cost/Premium (%)': round(rr_premium, 2),
                'Delta': round(rr_delta, 3),
                'Vega (%)': round(rr_vega_pct, 3),
                'Theta (1D %)': round(rr_theta_pct, 4),
                'Risk/Max Loss': 'Unlimited (Short Wing)',
                'Sharpe (Est)': round(rr_sharpe, 2),
                'Execution Ticker': f'{opt_ticker} RR',
                'Execution Price': round(rr_price if 'rr_price' in locals() else 0.0, 4),
                'Data Source': 'Unified DAO',
                'Data Warnings': warning_text,
            },
        ]
        return pd.DataFrame(data)

    def compute_payoff_curves(
        self,
        view: str,
        asset: str,
        target_price: float,
        horizon_days: int,
        n_points: int = 40,
        *,
        r_dom: Optional[float] = None,
        r_for: Optional[float] = None,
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
        realized_vol = max(float(series.ffill().pct_change().dropna().std() * np.sqrt(252)), 1e-4)

        is_fx, r_dom_val, r_for_val = self._resolve_pricing_rates(
            asset, horizon_days=horizon_days, r_dom=r_dom, r_for=r_for
        )
        tenor = '1M' if horizon_days <= 45 else ('3M' if horizon_days <= 105 else ('6M' if horizon_days <= 200 else '1Y'))
        vol_atm, vol_call_wing, vol_put_wing, _ = self._resolve_option_vols(
            asset, is_fx, tenor, realized_vol, end_d.date()
        )
        if is_fx:
            pair = asset.split()[0]
            (fwd_rate, _) = self._fx_forward_rate(
                pair,
                tenor,
                end_d.date(),
                spot=spot,
                horizon_days=horizon_days,
                r_base=r_for_val,
                r_quote=r_dom_val,
            )
        else:
            fwd_cost = (r_dom_val - r_for_val) * (horizon_days / 365.0)
            fwd_rate = spot * (1.0 + fwd_cost)

        # Option pricing setup (unified live rates & implied/skew volatilities with evaluate_expressions)
        from src.pricing.ql_opt import ql_opt
        expiry_d = (end_d + dt.timedelta(days=horizon_days)).date()
        opt_type = 'call' if view == 'bullish' else 'put'
        opp_type = 'put' if view == 'bullish' else 'call'
        vol_otm = vol_call_wing if opt_type == 'call' else vol_put_wing
        vol_opp = vol_call_wing if opp_type == 'call' else vol_put_wing

        strike_atm = spot
        if view == 'bullish':
            strike_otm = target_price if target_price > spot else spot * 1.05
        else:
            strike_otm = target_price if (0 < target_price < spot) else spot * 0.95
        strike_wing = spot - (strike_otm - spot) if view == 'bullish' else spot + (spot - strike_otm)

        res_atm = ql_opt.van_opt(
            spot=spot, strike=strike_atm, expiry=expiry_d, val_date=end_d.date(),
            option_type=opt_type, rf_rate=r_dom_val, vol_structure=vol_atm, div_yield=r_for_val, exercise='european'
        )
        p_atm = float(res_atm.get('price', spot * 0.025))
        d_atm = float(res_atm.get('delta', 0.5 if view == 'bullish' else -0.5))

        res_otm = ql_opt.van_opt(
            spot=spot, strike=strike_otm, expiry=expiry_d, val_date=end_d.date(),
            option_type=opt_type, rf_rate=r_dom_val, vol_structure=vol_otm, div_yield=r_for_val, exercise='european'
        )
        p_otm = float(res_otm.get('price', spot * 0.012))
        d_otm = float(res_otm.get('delta', 0.25 if view == 'bullish' else -0.25))

        res_opp = ql_opt.van_opt(
            spot=spot, strike=strike_wing, expiry=expiry_d, val_date=end_d.date(),
            option_type=opp_type, rf_rate=r_dom_val, vol_structure=vol_opp, div_yield=r_for_val, exercise='european'
        )
        p_opp = float(res_opp.get('price', spot * 0.012))
        d_opp = float(res_opp.get('delta', -0.25 if view == 'bullish' else 0.25))

        p_spread = max(p_atm - p_otm, 1e-6 * spot)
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
            pnl_spot = ((s_t - spot) if view == 'bullish' else (spot - s_t)) / spot * 100.0
            payoffs["Spot"].append(round(pnl_spot, 2))

            pnl_fwd = ((s_t - fwd_rate) if view == 'bullish' else (fwd_rate - s_t)) / spot * 100.0
            payoffs["Forward"].append(round(pnl_fwd, 2))

            intrinsic_atm = max(s_t - strike_atm, 0.0) if view == 'bullish' else max(strike_atm - s_t, 0.0)
            pnl_atm = (intrinsic_atm - p_atm) / spot * 100.0
            payoffs["ATM Option"].append(round(pnl_atm, 2))

            intrinsic_spread = intrinsic_atm - (max(s_t - strike_otm, 0.0) if view == 'bullish' else max(strike_otm - s_t, 0.0))
            pnl_spread = (intrinsic_spread - p_spread) / spot * 100.0
            payoffs["Spread"].append(round(pnl_spread, 2))

            long_leg = max(s_t - strike_otm, 0.0) if view == 'bullish' else max(strike_otm - s_t, 0.0)
            short_leg = max(strike_wing - s_t, 0.0) if view == 'bullish' else max(s_t - strike_wing, 0.0)
            pnl_rr = (long_leg - short_leg - p_rr) / spot * 100.0
            payoffs["Risk Reversal"].append(round(pnl_rr, 2))

        dir_sign = 1.0 if view == 'bullish' else -1.0
        metrics = {
            "Spot": {
                "breakeven": round(spot, 4),
                "max_loss": "-100.0%" if view == 'bullish' else "Unlimited",
                "max_gain": "Unlimited" if view == 'bullish' else "+100.0%",
                "carry_drag_pa": "0.0%",
                "delta": f"{dir_sign * 1.0:+.3f}",
            },
            "Forward": {
                "breakeven": round(fwd_rate, 4),
                "max_loss": "-100.0%" if view == 'bullish' else "Unlimited",
                "max_gain": "Unlimited" if view == 'bullish' else "+100.0%",
                "carry_drag_pa": f"{round(dir_sign * ((fwd_rate / spot) - 1.0) * (365.0 / horizon_days) * 100.0, 2):+}%",
                "delta": f"{dir_sign * 1.0:+.3f}",
            },
            "ATM Option": {
                "breakeven": round(spot + p_atm if view == 'bullish' else spot - p_atm, 4),
                "max_loss": f"-{round(p_atm / spot * 100.0, 2)}% (Premium Paid)",
                "max_gain": "Unlimited (Convex)",
                "carry_drag_pa": f"-{round(p_atm / spot * (365.0 / horizon_days) * 100.0, 2)}%",
                "delta": f"{d_atm:+.3f}",
            },
            "Spread": {
                "breakeven": round(spot + p_spread if view == 'bullish' else spot - p_spread, 4),
                "max_loss": f"-{round(p_spread / spot * 100.0, 2)}% (Net Debit)",
                "max_gain": f"+{round((abs(strike_otm - strike_atm) - p_spread) / spot * 100.0, 2)}% (Capped)",
                "carry_drag_pa": f"-{round(p_spread / spot * (365.0 / horizon_days) * 100.0, 2)}%",
                "delta": f"{(d_atm - d_otm):+.3f}",
            },
            "Risk Reversal": {
                "breakeven": round(strike_otm + p_rr if view == 'bullish' else strike_otm - p_rr, 4),
                "max_loss": "Unlimited (Short Wing)",
                "max_gain": "Unlimited (Long Wing)",
                "carry_drag_pa": f"{round(-p_rr / spot * (365.0 / horizon_days) * 100.0, 2):+}%",
                "delta": f"{(d_otm - d_opp):+.3f}",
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

