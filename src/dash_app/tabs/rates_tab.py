import dash
from dash import html, dcc, dash_table, callback_context
from dash.dependencies import Input, Output, State
import dash_bootstrap_components as dbc
import plotly.graph_objects as go
import pandas as pd

from src.dash_app.app import app, cache
from src.pricing.swap_pricer import SwapPricer
from src.pricing.swaption_pricer import SwaptionPricer
from src.pricing.inflation_engine import InflationEngine
from src.pricing.bond_rv import BondRVEngine
from src.strategies.rate_decision import RateDecisionEngine

try:
    from src.risk.cycle_regime_clock import get_regime_dataframe, get_current_regime, load_curve_data, compute_key_spreads
    has_cycle_regime = True
except ImportError:
    has_cycle_regime = False

@cache.memoize(timeout=300)
def cached_get_regime_dataframe():
    return get_regime_dataframe()

@cache.memoize(timeout=300)
def cached_load_curve_data(ccy):
    return load_curve_data(ccy)

# Initialize pricer instances globally for MVP
swap_pricer = SwapPricer()
swaption_pricer = SwaptionPricer()
inflation_engine = InflationEngine()
bond_rv_engine = BondRVEngine()
rate_decision_engine = RateDecisionEngine()

layout = html.Div([
    html.H3("Rates Analytics"),
    html.Hr(),
    
    dbc.Tabs([
        dbc.Tab(label="Vanilla IRS", tab_id="tab-irs"),
        dbc.Tab(label="Swaptions", tab_id="tab-swaptions"),
        dbc.Tab(label="Inflation", tab_id="tab-inflation"),
        dbc.Tab(label="Bond RV", tab_id="tab-bond"),
        dbc.Tab(label="CB Pricing", tab_id="tab-cb"),
        dbc.Tab(label="Cycle Regime", tab_id="tab-cycle"),
    ], id="rates-tabs", active_tab="tab-irs"),
    
    html.Div(id="rates-tab-content", className="mt-4")
])

@app.callback(
    Output("rates-tab-content", "children"),
    Input("rates-tabs", "active_tab")
)
def render_rates_content(active_tab):
    if active_tab == "tab-irs":
        return html.Div([
            html.H5("Vanilla IRS & DV01 Ladder"),
            dbc.Row([
                dbc.Col([
                    html.Label("Notional (M)"), dbc.Input(id="irs-notional", type="number", value=10, min=1, step=1),
                    html.Label("Maturity (Years)", className="mt-2"), dcc.Slider(id="irs-maturity", min=1, max=30, value=5, step=1)
                ], md=4),
                dbc.Col([
                    html.Label("Fixed Rate (%)"), dbc.Input(id="irs-rate", type="number", value=3.0, min=-2.0, max=10.0, step=0.1),
                    html.Label("Currency", className="mt-2"), dcc.Dropdown(id="irs-currency", options=[{"label": x, "value": x} for x in ["USD", "EUR", "GBP"]], value="USD", className="text-dark")
                ], md=4)
            ]),
            dbc.Button("Price Vanilla Swap", id="irs-price-btn", color="primary", className="mt-4"),
            html.Div(id="irs-results", className="mt-3"),
            html.Hr(),
            html.H5("Portfolio DV01 Ladder"),
            dbc.Alert("Live portfolio DV01 ladder requires database connection and real positions.", color="info")
        ])
        
    elif active_tab == "tab-swaptions":
        vol_df = swaption_pricer.vol_data.copy()
        vol_df = vol_df.reset_index().rename(columns={"index": "Expiry"})
        vol_table = dash_table.DataTable(
            data=vol_df.to_dict('records'), columns=[{"name": str(i), "id": str(i)} for i in vol_df.columns],
            style_header={'backgroundColor': '#222222', 'color': 'white'}, style_cell={'backgroundColor': '#111111', 'color': 'white'}
        )
        
        return html.Div([
            html.H5("Swaption Volatility Cube & Pricing"),
            html.H6("Implied Normal Volatility (bps)"),
            vol_table,
            html.Hr(),
            html.H5("Price Swaption (Normal/Bachelier)"),
            dbc.Row([
                dbc.Col([
                    html.Label("Notional (M)"), dbc.Input(id="swpt-notional", type="number", value=10),
                    html.Label("Strike Rate (%)", className="mt-2"), dbc.Input(id="swpt-strike", type="number", value=3.0),
                    html.Label("Fwd Rate (%)", className="mt-2"), dbc.Input(id="swpt-fwd", type="number", value=3.2),
                ], md=4),
                dbc.Col([
                    html.Label("Expiry (Years)"), dcc.Slider(id="swpt-expiry", min=0.25, max=10.0, value=1.0, step=0.25),
                    html.Label("Tenor (Years)", className="mt-2"), dcc.Slider(id="swpt-tenor", min=1.0, max=30.0, value=5.0, step=1.0),
                    dbc.Checkbox(id="swpt-payer", label="Payer (Receive Fixed)?", value=True, className="mt-3")
                ], md=4)
            ]),
            dbc.Button("Price Swaption", id="swpt-price-btn", color="primary", className="mt-4"),
            html.Div(id="swpt-results", className="mt-3")
        ])
        
    elif active_tab == "tab-inflation":
        curve_df = inflation_engine.generate_breakeven_curve()
        fig = go.Figure()
        chart_div = dbc.Alert("Breakeven curve data not available.", color="warning")
        
        if not curve_df.empty and "Tenor" in curve_df.columns:
            for col in ["Nominal", "Real", "Breakeven"]:
                fig.add_trace(go.Scatter(x=curve_df["Tenor"], y=curve_df[col], mode='lines+markers', name=col))
            fig.update_layout(title="Breakeven Curve", height=350, template="plotly_dark", plot_bgcolor='rgba(0,0,0,0)', paper_bgcolor='rgba(0,0,0,0)')
            chart_div = dcc.Graph(figure=fig)
            
        return html.Div([
            html.H5("Inflation Engine (Breakevens & ZCIS)"),
            dbc.Row([
                dbc.Col([html.H6("Breakeven Curve"), chart_div], md=8),
                dbc.Col([
                    html.H6("Price ZCIS"),
                    html.Label("Maturity"), dcc.Dropdown(id="inf-mat", options=[{"label": str(x), "value": x} for x in [1, 2, 5, 10, 30]], value=5, className="text-dark mb-2"),
                    html.Label("Notional (M)"), dbc.Input(id="inf-not", type="number", value=10.0, className="mb-2"),
                    html.Label("Fixed Rate (%)"), dbc.Input(id="inf-fix", type="number", value=2.5, className="mb-2"),
                    dbc.Button("Price ZCIS", id="inf-price-btn", color="primary", className="w-100"),
                    html.Div(id="inf-results", className="mt-3")
                ], md=4)
            ])
        ])
        
    elif active_tab == "tab-bond":
        return html.Div([
            html.H5("Bond Relative Value (ASW, CTD)"),
            html.H6("Asset Swap Spread (ASW)"),
            dbc.Row([
                dbc.Col([html.Label("Bond Price"), dbc.Input(id="asw-price", type="number", value=98.5)]),
                dbc.Col([html.Label("Coupon (%)"), dbc.Input(id="asw-coupon", type="number", value=3.0)]),
                dbc.Col([html.Label("Maturity (Y)"), dbc.Input(id="asw-mat", type="number", value=10.0)]),
                dbc.Col([html.Label("Swap Rate (%)"), dbc.Input(id="asw-swap", type="number", value=3.2)])
            ]),
            dbc.Button("Calc ASW", id="asw-btn", color="primary", className="mt-3"),
            html.Div(id="asw-results", className="mt-3"),
            html.Hr(),
            html.H6("Cheapest-to-Deliver (CTD) Analysis"),
            dbc.Row([dbc.Col([html.Label("Futures Price"), dbc.Input(id="ctd-fut", type="number", value=112.5)], md=3)]),
            dbc.Alert("Real deliverable basket not yet connected.", color="info", className="mt-3")
        ])
        
    elif active_tab == "tab-cb":
        probs = rate_decision_engine.get_cme_fedwatch_probs()
        prob_table = dash_table.DataTable(
            data=probs.to_dict('records') if not probs.empty else [], columns=[
            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if probs[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
            for i in probs.columns
        ],
            style_header={'backgroundColor': '#222222', 'color': 'white'}, style_cell={'backgroundColor': '#111111', 'color': 'white'}
        )
        
        dots = rate_decision_engine.get_fomc_dot_plot()
        dot_chart = dbc.Alert("FOMC Dot Plot data unavailable.", color="warning")
        if not dots.empty and "Year" in dots.columns and dots[["Median", "High", "Low"]].notna().any().any():
            fig = go.Figure()
            for col_name in ["Median", "High", "Low"]:
                fig.add_trace(go.Scatter(x=dots["Year"], y=dots[col_name], mode='lines+markers', name=col_name))
            fig.update_layout(title="FOMC Dot Plot Projections", height=300, template="plotly_dark", plot_bgcolor='rgba(0,0,0,0)', paper_bgcolor='rgba(0,0,0,0)')
            dot_chart = dcc.Graph(figure=fig)
            
        return html.Div([
            html.H5("Central Bank Rate Decisions"),
            dbc.Row([
                dbc.Col([html.H6("FedWatch Probabilities (Mock)"), prob_table], md=6),
                dbc.Col([html.H6("FOMC Dot Plot"), dot_chart], md=6)
            ])
        ])
        
    elif active_tab == "tab-cycle":
        if not has_cycle_regime:
            return dbc.Alert("Cycle Regime Clock module not available.", color="danger")
            
        df = cached_get_regime_dataframe()
        if df.empty:
            return dbc.Alert("No yield curve data available for regime classification.", color="info")
            
        regime_colors = {
            'Bull Steepener': '#00c853', 'Bear Steepener': '#ff1744',
            'Bull Flattener': '#69f0ae', 'Bear Flattener': '#d50000',
            'Inverted': '#ff9100', 'Normal': '#78909c', 'Mixed': '#78909c',
        }
        phase_colors = {
            'Expansion': '#00c853', 'Peak / Late Cycle': '#ff9100',
            'Contraction': '#ff1744', 'Trough / Recovery': '#2979ff',
            'Unknown': '#78909c',
        }
        currencies = df['Currency'].tolist()
        
        fig1 = go.Figure(data=[go.Bar(
            x=currencies, y=df['2s10s'].str.rstrip('%').astype(float),
            marker_color=[regime_colors.get(r, '#78909c') for r in df['Regime']],
            text=df['Regime'], textposition='outside',
        )])
        fig1.update_layout(title='2s10s Slope by Currency', height=300, template='plotly_dark', plot_bgcolor='rgba(0,0,0,0)', paper_bgcolor='rgba(0,0,0,0)')
        fig1.add_hline(y=0, line_dash='solid', line_color='grey')
        
        fig2 = go.Figure(data=[go.Bar(
            x=currencies, y=df['2Y %ile'].str.rstrip('%').astype(float),
            marker_color=[phase_colors.get(p, '#78909c') for p in df['Cycle Phase']],
            text=df['Cycle Phase'], textposition='outside',
        )])
        fig2.update_layout(title='2Y Yield Percentile (1yr range)', height=300, template='plotly_dark', plot_bgcolor='rgba(0,0,0,0)', paper_bgcolor='rgba(0,0,0,0)')
        fig2.add_hline(y=75, line_dash='dot', line_color='red', annotation_text='High')
        fig2.add_hline(y=25, line_dash='dot', line_color='blue', annotation_text='Low')
        
        # We can put historical into a separate callback if desired, but for simplicity here we just show the static
        hist_div = html.Div([
            html.H6("Historical 2s10s Slope (Select Currency)"),
            dbc.Row([dbc.Col(dcc.Dropdown(id="cycle-hist-ccy", options=[{"label": c, "value": c} for c in currencies], value=currencies[0], className="text-dark"), md=4)]),
            html.Div(id="cycle-hist-results", className="mt-3")
        ])
        
        return html.Div([
            html.H5("Yield Curve Cycle Regime Clock"),
            html.P("Regime classification based on 2s10s slope, yield level percentiles, and weekly momentum.", className="text-muted"),
            dash_table.DataTable(data=df.to_dict('records'), columns=[
            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if df[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
            for i in df.columns
        ], style_header={'backgroundColor': '#222222', 'color': 'white'}, style_cell={'backgroundColor': '#111111', 'color': 'white'}),
            dbc.Row([dbc.Col(dcc.Graph(figure=fig1)), dbc.Col(dcc.Graph(figure=fig2))]),
            html.Hr(),
            hist_div
        ])

@app.callback(
    Output("irs-results", "children"),
    Input("irs-price-btn", "n_clicks"),
    [State("irs-notional", "value"), State("irs-maturity", "value"), State("irs-rate", "value"), State("irs-currency", "value")]
)
def price_vanilla_swap(n_clicks, notional, maturity, rate, currency):
    if not n_clicks: return html.Div()
    try:
        res = swap_pricer.price_vanilla_swap(notional * 1_000_000, rate / 100, maturity, currency)
        return dbc.Alert([html.Strong(f"Par Rate: "), f"{res['par_rate']*100:.3f}%", html.Br(), html.Strong("NPV: "), f"${res['npv']:,.2f}", html.Br(), html.Strong("DV01: "), f"${res['dv01']:,.2f}"], color="success")
    except Exception as e:
        return dbc.Alert(f"Error pricing swap: {e}", color="danger")

@app.callback(
    Output("swpt-results", "children"),
    Input("swpt-price-btn", "n_clicks"),
    [State("swpt-notional", "value"), State("swpt-strike", "value"), State("swpt-fwd", "value"), State("swpt-expiry", "value"), State("swpt-tenor", "value"), State("swpt-payer", "value")]
)
def price_swaption(n_clicks, notional, strike, fwd, expiry, tenor, payer):
    if not n_clicks: return html.Div()
    try:
        vol = swaption_pricer.get_vol(f"{int(expiry)}Y" if expiry.is_integer() else "1Y", f"{int(tenor)}Y")
        res = swaption_pricer.price_swaption(notional * 1_000_000, strike / 100, fwd / 100, expiry, tenor, payer, vol_bps=vol)
        return dbc.Alert([html.Strong(f"Vol Used: "), f"{res['vol_bps']} bps", html.Br(), html.Strong("Premium: "), f"${res['premium']:,.2f}", html.Br(), html.Strong("Vega (per 1% Vol): "), f"${res['vega']:,.2f}"], color="success")
    except Exception as e:
        return dbc.Alert(f"Error pricing swaption: {e}", color="danger")

@app.callback(
    Output("inf-results", "children"),
    Input("inf-price-btn", "n_clicks"),
    [State("inf-mat", "value"), State("inf-not", "value"), State("inf-fix", "value")]
)
def price_zcis(n_clicks, maturity, notional, fixed):
    if not n_clicks: return html.Div()
    try:
        res = inflation_engine.price_zc_inflation_swap(notional * 1_000_000, fixed / 100, maturity)
        return dbc.Alert([html.Strong("Breakeven: "), f"{res['breakeven_rate']*100:.3f}%", html.Br(), html.Strong("NPV: "), f"${res['npv']:,.2f}"], color="success")
    except Exception as e:
        return dbc.Alert(f"Error pricing ZCIS: {e}", color="danger")

@app.callback(
    Output("asw-results", "children"),
    Input("asw-btn", "n_clicks"),
    [State("asw-price", "value"), State("asw-coupon", "value"), State("asw-mat", "value"), State("asw-swap", "value")]
)
def calc_asw(n_clicks, price, coupon, mat, swap):
    if not n_clicks: return html.Div()
    try:
        asw = bond_rv_engine.compute_asw(price, coupon / 100, mat, swap / 100)
        return dbc.Alert(f"Calculated ASW: {asw:.1f} bps", color="success")
    except Exception as e:
        return dbc.Alert(f"Error calculating ASW: {e}", color="danger")

@app.callback(
    Output("cycle-hist-results", "children"),
    Input("cycle-hist-ccy", "value")
)
def update_cycle_history(ccy):
    if not ccy or not has_cycle_regime: return html.Div()
    try:
        data = cached_load_curve_data(ccy)
        spreads = compute_key_spreads(data)
        if not spreads.empty:
            fig3 = go.Figure()
            fig3.add_trace(go.Scatter(x=spreads['date'], y=spreads['s2s10'], mode='lines', name='2s10s', line=dict(width=2), fill='tozeroy'))
            fig3.update_layout(title=f'{ccy} 2s10s Slope History', height=300, template='plotly_dark', yaxis_title='Slope (%)', plot_bgcolor='rgba(0,0,0,0)', paper_bgcolor='rgba(0,0,0,0)')
            fig3.add_hline(y=0, line_dash='solid', line_color='grey')
            return dcc.Graph(figure=fig3)
    except Exception as e:
        return dbc.Alert(f"Could not load historical data: {e}", color="warning")
    return html.Div()
