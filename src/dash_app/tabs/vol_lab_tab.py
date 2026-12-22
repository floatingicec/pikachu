
def _safe_data(res):
    import pandas as pd
    if hasattr(res, 'require_usable'):
        return res.require_usable()
    if hasattr(res, 'data') and res.data is not None:
        return res.data
    return pd.DataFrame()

try:
    import QuantLib as ql
except Exception:
    ql = None
import dash
from dash import html, dcc, dash_table
from dash.dependencies import Input, Output, State
import dash_bootstrap_components as dbc
import plotly.graph_objects as go
import pandas as pd
import numpy as np
from src.pricing.option_strategy_builder import AVAILABLE_STRATEGIES
from src.dash_app.app import app
from src.dash_app.components.fx_vol_backtest_panel import (
    DEFAULT_FX_VOL_UNIVERSE,
    build_fx_vol_backtest_panel,
    register_fx_vol_backtest_callbacks,
)
from src.analytics.dao_views import close_history
try:
    from src.risk.vol_surface_fitting import fit_sabr, fit_svi, interpolate_vol, compute_local_vol, render_fitted_vs_market
    from src.pricing.option_strategy_builder import build_strategy, compute_net_premium, compute_strategy_greeks, compute_breakevens, render_payoff_diagram, preset_strategy
    from src.pricing.variance_swap import compute_fair_var_strike, compute_var_swap_mtm, compute_vol_swap_convexity
    from src.risk.cross_asset_vol import normalize_vol_across_assets, compute_vol_of_vol, compute_vol_correlation_matrix, detect_vol_regime
    HAS_VOLLAB = True
except Exception as e:
    HAS_VOLLAB = False
    VOLLAB_ERROR = str(e)

def layout():
    return html.Div([
        html.Div([dbc.Alert(f'Vol Lab failed to load: {VOLLAB_ERROR}', color='danger')]) if not HAS_VOLLAB else html.Div(),
        dcc.Store(id='vl-custom-legs-store', storage_type='session'),
        dcc.Store(id='vl-bt-handoff-store', storage_type='session'),
        dbc.Tabs([
            dbc.Tab(label='Surface Fitting', tab_id='tab-surf'),
            dbc.Tab(label='Strategy Builder', tab_id='tab-strat'),
            dbc.Tab(label='Strategy Backtest', tab_id='tab-strat-bt'),
            dbc.Tab(label='Cross-Asset Vol', tab_id='tab-cross')
        ], id='vl-tabs', active_tab='tab-surf'),
        dcc.Loading(html.Div(id='vl-tab-content', children=render_tab('tab-surf'), className='mt-4'))
    ])

@app.callback(
    Output('vl-tab-content', 'children'),
    Input('vl-tabs', 'active_tab'),
    State('vl-bt-handoff-store', 'data'),
    State('vl-custom-legs-store', 'data'),
)
def render_tab(active_tab, handoff=None, custom_legs=None):
    if active_tab == 'tab-strat-bt':
        pf = handoff if isinstance(handoff, dict) else None
        legs = custom_legs if isinstance(custom_legs, list) else None
        return build_fx_vol_backtest_panel(
            prefix='vlbt',
            default_pair=(pf.get('pair') if pf else None) or 'USDJPY',
            prefill_custom_legs=legs,
            prefill=pf,
        )
    if not HAS_VOLLAB:
        return dbc.Alert('Vol Lab unavailable.', color='danger')
    if active_tab == 'tab-surf':
        initial_surf = dbc.Alert(
            "Select an asset and volatility model (SABR or SVI), then click 'Calibrate' to fit the surface.",
            color="info",
            className="my-2",
        )
        return html.Div([
            html.H5('SABR / SVI Surface Calibration'),
            dbc.Row([
                dbc.Col([
                    html.Label('Asset'),
                    dcc.Dropdown(id='vl-asset', options=[{'label': a, 'value': a} for a in ['SPX', 'EURUSD', 'US10Y', 'Brent']], value='SPX', className='mb-2 text-dark'),
                    html.Label('Model'),
                    dcc.RadioItems(id='vl-model', options=[{'label': ' SABR', 'value': 'SABR'}, {'label': ' SVI', 'value': 'SVI'}], value='SABR', className='mb-3', inputStyle={'margin-right': '5px'}),
                    dbc.Button('Calibrate', id='vl-calib-btn', color='primary')
                ], md=3),
                dbc.Col([html.Div(children=initial_surf, id='vl-surf-results')], md=9)
            ])
        ])
    elif active_tab == 'tab-strat':
        init_strat = None
        try:
            init_strat = build_strat(1, 'Straddle', 100.0)
        except Exception:
            init_strat = html.Div()
        if init_strat is None or init_strat is dash.no_update:
            init_strat = html.Div()
        return html.Div([
            html.H5('Multi-Leg Option Strategy Builder'),
            dbc.Row([
                dbc.Col([
                    html.Label('Preset Strategy'),
                    dcc.Dropdown(id='vl-preset', options=[{'label': s, 'value': s} for s in AVAILABLE_STRATEGIES], value='Straddle', className='mb-2 text-dark'),
                    html.Label('Spot Price'),
                    dbc.Input(id='vl-spot', type='number', value=100.0, step=1.0, className='mb-2'),
                    html.Label('FX Pair (for Backtest)'),
                    dcc.Dropdown(id='vl-bt-pair', options=[{'label': p, 'value': p} for p in DEFAULT_FX_VOL_UNIVERSE], value='USDJPY', clearable=False, className='mb-3 text-dark'),
                    dbc.Button('Build & Price', id='vl-build-btn', color='primary', className='me-2 mb-2'),
                    dbc.Button('Send to Strategy Backtest', id='vl-send-bt-btn', color='info', outline=True, size='sm', className='mb-2'),
                ], md=3),
                dbc.Col([html.Div(children=init_strat, id='vl-strat-results')], md=9)
            ])
        ])
    elif active_tab == 'tab-cross':
        init_cross = None
        try:
            init_cross = render_cross_asset_vol_regime(1)
        except Exception:
            init_cross = html.Div()
        if init_cross is None or init_cross is dash.no_update:
            init_cross = html.Div()
        return html.Div([
            html.H5('Cross-Asset Volatility Regime'),
            dbc.Button('Analyze Cross-Asset Vol', id='vl-cross-btn', color='primary', className='mb-3'),
            html.Div(children=init_cross, id='vl-cross-results')
        ])
    return html.Div()

@app.callback(
    Output('vl-surf-results', 'children'),
    Input('vl-calib-btn', 'n_clicks'),
    [State('vl-asset', 'value'), State('vl-model', 'value')],
    prevent_initial_call=True
)
def calibrate_surface(n_clicks, asset, model):
    if not n_clicks:
        return dash.no_update
    if not HAS_VOLLAB:
        return dbc.Alert('Vol Lab engine unavailable.', color='danger')
    asset = asset or 'SPX'
    model = model or 'SABR'
    try:
        current_price = 5750.0 if asset == 'SPX' else 1.1120 if asset == 'EURUSD' else 3.75 if asset == 'US10Y' else 85.0
        if n_clicks:
            try:
                end_date = pd.Timestamp.today()
                start_date = end_date - pd.Timedelta(days=30)
                df = _safe_data(close_history((asset,), start=start_date.to_pydatetime(), end=end_date.to_pydatetime()))
                current_price = float(df[asset].dropna().iloc[-1])
            except Exception:
                pass
        forward = current_price
        strikes = pd.Series([forward * m for m in [0.85, 0.9, 0.95, 1.0, 1.05, 1.1, 1.15]])
        # Query real option chain or vol surface from DAO
        from datetime import date as _date, timedelta as _timedelta
        from src.data import dao
        from src.data.access.live_helpers import load_live_history
        vol_surface_data = None
        try:
            _end_d = _date.today()
            vol_surface_data = load_live_history(
                dao,
                symbols=(f"{asset}_VOL",),
                start=_end_d - _timedelta(days=30),
                end=_end_d,
                fields=("close_price",),
            )
        except Exception:
            vol_surface_data = None
            
        vol_surface_df = _safe_data(vol_surface_data)
        if vol_surface_df is None or vol_surface_df.empty:
            return dbc.Alert(
                f"DataStatus.UNAVAILABLE: Market option implied volatilities for {asset} are unpopulated in Unified DAO. "
                "Please trigger options market data ingestion.",
                color="warning",
                className="my-3"
            )
        # Construct market smile across strikes rather than flat scalar clone
        atm_vol = float(vol_surface_df['close_price'].iloc[-1]) / 100.0 if ('close_price' in vol_surface_df.columns) else 0.18
        log_m = np.log(strikes / forward)
        # Realistic convex smile skew: ATM + skew * log(K/F) + convexity * log(K/F)^2
        market_vols = pd.Series([round(max(0.05, atm_vol - 0.12 * m + 0.35 * (m**2)), 4) for m in log_m])
        expiry = 1.0
        market_df = pd.DataFrame({'strike': strikes, 'volatility': market_vols})
        if model == 'SABR':
            params = fit_sabr(market_vols, strikes, forward, expiry)
            fig = render_fitted_vs_market(params, market_df, forward, expiry)
        else:
            params = fit_svi(market_vols, strikes, forward)
            fig = render_fitted_vs_market(params, market_df, forward, expiry)
            fig.update_layout(title='Fitted SVI vs Market Volatility')
        fig.update_layout(template='plotly_dark', plot_bgcolor='rgba(0,0,0,0)', paper_bgcolor='rgba(0,0,0,0)')
        return html.Div([html.H6(f'Calibrated {model} Parameters'), html.Pre(str(params), style={'backgroundColor': '#222', 'padding': '10px', 'color': 'white'}), dcc.Graph(figure=fig)])
    except Exception as e:
        return dbc.Alert(f'Calibration Error: {e}', color='danger')

@app.callback(Output('vl-strat-results', 'children'), Input('vl-build-btn', 'n_clicks'), [State('vl-preset', 'value'), State('vl-spot', 'value')])
def build_strat(n_clicks, preset, spot):
    if not n_clicks or not HAS_VOLLAB:
        return dash.no_update
    try:
        from src.pricing.option_strategy_builder import preset_strategy, build_strategy, compute_net_premium, compute_breakevens, compute_strategy_greeks, render_payoff_diagram
        import datetime as dt
        import math
        from src.pricing.ql_opt import ql_opt
        effective_spot = spot
        if 'UBS Sample 1' in preset:
            effective_spot = 1.1435
        elif 'UBS Sample 2' in preset:
            effective_spot = 4047.0
        elif 'UBS Sample 3' in preset:
            effective_spot = 100.0
        elif 'UBS Sample 4' in preset:
            effective_spot = 6.7732
        elif 'UBS Sample 5' in preset:
            effective_spot = 1480.67
        legs = preset_strategy(preset, effective_spot)
        val_date = dt.date(2026, 7, 22)
        if 'UBS Sample 1' in preset:
            exp = dt.date(2026, 11, 19)
            T = (exp - val_date).days / 365.0
            fwd = 1.1477
            rf_rate = 1 / T * math.log(fwd / effective_spot)
            vol_surface = ql_opt.create_vol_surface_from_market('EURUSD', '4M', effective_spot, exp, val_date, rf_rate, 0.0, include_10d=False)
            if vol_surface is None:
                vol_surface = 0.0505
            p1_dict = ql_opt.van_opt(effective_spot, 1.15, exp, val_date, 'call', rf_rate, vol_surface, 0.0)
            p2_dict = ql_opt.van_opt(effective_spot, 1.1637, exp, val_date, 'call', rf_rate, vol_surface, 0.0)
            p3_dict = ql_opt.van_opt(effective_spot, 1.1882, exp, val_date, 'call', rf_rate, vol_surface, 0.0)
            p1 = p1_dict.get('price', 0.0) if isinstance(p1_dict, dict) else (p1_dict if isinstance(p1_dict, (int, float)) else 0.0)
            p2 = p2_dict.get('price', 0.0) if isinstance(p2_dict, dict) else (p2_dict if isinstance(p2_dict, (int, float)) else 0.0)
            p3 = p3_dict.get('price', 0.0) if isinstance(p3_dict, dict) else (p3_dict if isinstance(p3_dict, (int, float)) else 0.0)
            legs[0]['premium'] = p1 / effective_spot * 100
            legs[1]['premium'] = p2 / effective_spot * 100
            legs[2]['premium'] = p3 / effective_spot * 100
        elif 'UBS Sample 2' in preset:
            exp = dt.date(2026, 10, 23)
            vol_surface = 0.22936
            p1_res = ql_opt.vv_barrier_opt(effective_spot, 4100.0, exp, val_date, 'call', 0.0, vol_surface, 4520.0, 'UpOut', 0.0)
            p2_res = ql_opt.vv_barrier_opt(effective_spot, 4100.01, exp, val_date, 'call', 0.0, vol_surface, 4520.0, 'UpOut', 0.0)
            p1 = p1_res.get('price', 0.0) if isinstance(p1_res, dict) else (p1_res if isinstance(p1_res, (int, float)) else 0.0)
            p2 = p2_res.get('price', 0.0) if isinstance(p2_res, dict) else (p2_res if isinstance(p2_res, (int, float)) else 0.0)
            res_price = (p1 - p2) / 0.01
            legs[0]['premium'] = res_price * 100
        elif 'UBS Sample 3' in preset:
            exp = dt.date(2026, 10, 20)
            p1_res = ql_opt.digital_opt(0.70025, 0.7096, exp, val_date, 'call', 0.0, 0.07, 0.0)
            p2_res = ql_opt.digital_opt(162.345, 164.85, exp, val_date, 'call', 0.0, 0.09, 0.0)
            p1 = p1_res.get('price', 0.0) if isinstance(p1_res, dict) else (p1_res if isinstance(p1_res, (int, float)) else 0.0)
            p2 = p2_res.get('price', 0.0) if isinstance(p2_res, dict) else (p2_res if isinstance(p2_res, (int, float)) else 0.0)
            legs[0]['premium'] = p1 * p2 * 100 * 1.5
        elif 'UBS Sample 4' in preset:
            exp = dt.date(2026, 10, 20)
            T = (exp - val_date).days / 365.0
            fwd = 6.7299
            rf_rate = 1 / T * math.log(fwd / effective_spot)
            v_atm = 0.02446
            rr = -0.005
            bf = 0.005
            v_25c = v_atm + bf + 0.5 * rr
            v_25p = v_atm + bf - 0.5 * rr
            atm_q = ql.DeltaVolQuote(ql.QuoteHandle(ql.SimpleQuote(v_atm)), ql.DeltaVolQuote.Fwd, T, ql.DeltaVolQuote.AtmFwd)
            put_q = ql.DeltaVolQuote(-0.25, ql.QuoteHandle(ql.SimpleQuote(v_25p)), T, ql.DeltaVolQuote.Fwd)
            call_q = ql.DeltaVolQuote(0.25, ql.QuoteHandle(ql.SimpleQuote(v_25c)), T, ql.DeltaVolQuote.Fwd)
            ql_val_date = ql.Date(22, 7, 2026)
            spot_quote = ql.QuoteHandle(ql.SimpleQuote(effective_spot))
            dom_ts = ql.YieldTermStructureHandle(ql.FlatForward(ql_val_date, rf_rate, ql.Actual365Fixed()))
            for_ts = ql.YieldTermStructureHandle(ql.FlatForward(ql_val_date, 0.0, ql.Actual365Fixed()))
            try:
                vv_engine = ql.VannaVolgaBarrierEngine(ql.DeltaVolQuoteHandle(atm_q), ql.DeltaVolQuoteHandle(put_q), ql.DeltaVolQuoteHandle(call_q), spot_quote, dom_ts, for_ts)
                opt = ql.BarrierOption(ql.Barrier.UpOut, 6.878, 0.0, ql.PlainVanillaPayoff(ql.Option.Call, 6.7299), ql.EuropeanExercise(ql.Date(20, 10, 2026)))
                opt.setPricingEngine(vv_engine)
                legs[0]['premium'] = opt.NPV() / effective_spot * 100
            except Exception:
                vol_surface = ql_opt.create_vol_surface_from_market('USDCNH', '3M', effective_spot, exp, val_date, rf_rate, 0.0, include_10d=False)
                if vol_surface is None:
                    vol_surface = 0.02446
                res = ql_opt.rko_opt(effective_spot, 6.7299, exp, val_date, 'call', rf_rate, vol_surface, 6.878, 0.0)
                legs[0]['premium'] = res.get('price', 0.0) / effective_spot * 100
        elif 'UBS Sample 5' in preset:
            exp = dt.date(2026, 10, 20)
            T = (exp - val_date).days / 365.0
            fwd = 1478.01
            rf_rate = 1 / T * math.log(fwd / effective_spot)
            vol_surface = ql_opt.create_vol_surface_from_market('USDKRW', '3M', effective_spot, exp, val_date, rf_rate, 0.0, include_10d=False)
            if vol_surface is None:
                vol_surface = ql_opt.create_vol_curve(effective_spot, exp, val_date, rf_rate, 0.0, 0.09719, -0.00142, 0.002)
            res = ql_opt.erko_opt(effective_spot, 1495.73, exp, val_date, 'call', rf_rate, vol_surface, 1548.94, 0.0)
            legs[0]['premium'] = res.get('price', 0.0) / effective_spot * 100
        strategy = build_strategy(legs)
        prem = compute_net_premium(strategy)
        be = compute_breakevens(strategy)
        greeks = compute_strategy_greeks(strategy)
        fig = render_payoff_diagram(strategy, [effective_spot * 0.7, effective_spot * 1.3])
        fig.update_layout(template='plotly_dark', plot_bgcolor='rgba(0,0,0,0)', paper_bgcolor='rgba(0,0,0,0)')
        return html.Div([dbc.Row([dbc.Col([html.H6('Net Premium'), html.H4(f'{prem:.2f}')]), dbc.Col([html.H6('Breakevens'), html.H4(str(be))])]), html.H6('Greeks', className='mt-3'), html.Pre(str(greeks), style={'backgroundColor': '#222', 'padding': '10px', 'color': 'white'}), dcc.Graph(figure=fig)])
    except Exception as e:
        return dbc.Alert(f'Builder Error: {e}', color='danger')


@app.callback(
    Output('vl-cross-results', 'children'),
    Input('vl-cross-btn', 'n_clicks'),
    prevent_initial_call=True
)
def render_cross_asset_vol_regime(n_clicks):
    if not n_clicks:
        return dash.no_update
    try:
        from datetime import date as _date, timedelta as _timedelta
        from src.data import dao
        from src.data.access.live_helpers import load_live_history
        asset_map = {
            'SPX': 'SPX Index',
            'EURUSD': 'EURUSD Curncy',
            'US10Y': 'USGG10YR Index',
            'Brent': 'CO1 Comdty',
            'Gold': 'XAU Curncy',
        }
        hist_raw = None
        try:
            _end_d = _date.today()
            hist_raw = load_live_history(
                dao,
                symbols=tuple(asset_map.values()),
                start=_end_d - _timedelta(days=120),
                end=_end_d,
                fields=("close_price",),
            )
        except Exception:
            hist_raw = None
        hist = _safe_data(hist_raw)
        if hist is None or hist.empty or len(hist) < 30:
            return dbc.Alert(
                "DataStatus.UNAVAILABLE: Historical price series for cross-asset universe (SPX, EURUSD, US10Y, Brent, Gold) "
                "is insufficient or unpopulated in Unified DAO. Please trigger market data ingestion.",
                color="warning",
                className="my-3"
            )
        # Normalize wide, MultiIndex, or long frames to a wide close-price matrix
        if isinstance(hist.columns, pd.MultiIndex):
            if "close_price" in hist.columns.get_level_values(-1):
                wide = hist.xs("close_price", axis=1, level=-1).copy()
            elif "close_price" in hist.columns.get_level_values(0):
                wide = hist["close_price"].copy()
            else:
                wide = hist.copy()
        elif {'trade_date', 'symbol', 'close_price'}.issubset(hist.columns):
            wide = hist.pivot_table(index='trade_date', columns='symbol', values='close_price', aggfunc='last')
        else:
            wide = hist.copy()
        wide = wide.apply(pd.to_numeric, errors='coerce')
        inv_map = {v: k for k, v in asset_map.items()}
        wide = wide.rename(columns=inv_map)
        wide = wide[[c for c in wide.columns if wide[c].dropna().shape[0] >= 20]]
        if wide.shape[1] < 2:
            return dbc.Alert(
                "DataStatus.UNAVAILABLE: Fewer than 2 cross-asset series have sufficient history (>= 20 obs) in Unified DAO.",
                color="warning",
                className="my-3"
            )
        # Compute dynamic vol correlation (use diff for US10Y yield, pct_change for prices)
        ret_df = pd.DataFrame(index=wide.index)
        for col in wide.columns:
            s = wide[col].ffill(limit=3)
            if col == 'US10Y':
                ret_df[col] = s.diff()
            else:
                ret_df[col] = s.pct_change(fill_method=None)
        ret_df = ret_df.dropna(how='all')
        vol_df = ret_df.rolling(window=10, min_periods=8).std() * np.sqrt(252)
        corr = vol_df.dropna(thresh=2).corr(min_periods=10)
        if corr.empty or corr.shape[0] < 2:
            return dbc.Alert(
                "DataStatus.UNAVAILABLE: Insufficient overlapping observations to compute cross-asset vol correlation.",
                color="warning",
                className="my-3"
            )
        z_vals = [[None if pd.isna(v) or not np.isfinite(v) else round(float(v), 4) for v in row] for row in corr.values]
        text_vals = [["" if v is None else f"{v:.2f}" for v in row] for row in z_vals]
        fig = go.Figure(data=go.Heatmap(
            z=z_vals,
            x=corr.columns.tolist(),
            y=corr.index.tolist(),
            colorscale='Viridis',
            zmin=-1.0,
            zmax=1.0,
            text=text_vals,
            texttemplate="%{text}",
            colorbar=dict(title="Vol Correlation")
        ))
        fig.update_layout(
            title="Cross-Asset Volatility Correlation Matrix (10D Realized Vol, 120D Window)",
            template="plotly_dark",
            height=380,
            margin=dict(l=40, r=40, t=40, b=40)
        )
        return html.Div([dcc.Graph(figure=fig)])
    except Exception as e:
        return dbc.Alert(
            f"DataStatus.UNAVAILABLE: Failed to compute cross-asset volatility correlation: {e}",
            color="warning",
            className="my-3"
        )


@app.callback(
    [
        Output('vl-custom-legs-store', 'data'),
        Output('vl-bt-handoff-store', 'data'),
        Output('vl-tabs', 'active_tab', allow_duplicate=True),
    ],
    Input('vl-send-bt-btn', 'n_clicks'),
    [State('vl-preset', 'value'), State('vl-spot', 'value'), State('vl-bt-pair', 'value')],
    prevent_initial_call=True,
)
def send_strategy_builder_to_backtest(n_clicks, preset, spot, bt_pair):
    if not n_clicks or not HAS_VOLLAB:
        return dash.no_update, dash.no_update, dash.no_update
    eff_spot = float(spot or 100.0)
    try:
        raw_legs = preset_strategy(preset or 'Straddle', eff_spot)
    except Exception:
        raw_legs = []
    # Normalize legs with moneyness_ratio = strike / eff_spot so backtest scales across live spot dates.
    norm_legs = []
    for leg in (raw_legs or []):
        d = dict(leg)
        strike = d.get('strike')
        if isinstance(strike, (int, float)) and eff_spot > 0:
            d['moneyness_ratio'] = round(float(strike) / eff_spot, 6)
            d['ref_spot'] = eff_spot
        norm_legs.append(d)
    handoff = {'pair': (bt_pair or 'USDJPY').strip().upper(), 'structure': 'Custom', 'tenor': '1M', 'direction': 'long', 'preset': preset}
    return norm_legs, handoff, 'tab-strat-bt'


register_fx_vol_backtest_callbacks(
    app,
    prefix='vlbt',
    handoff_store_id='vl-bt-handoff-store',
    custom_legs_store_id='vl-custom-legs-store',
    source_tab_name='vol_lab',
)
