import numpy as np
import dash
from dash import html, dcc, dash_table, callback_context
from dash.dependencies import Input, Output, State
import dash_bootstrap_components as dbc
import plotly.graph_objects as go
import pandas as pd
from functools import lru_cache

from src.dash_app.app import app, cache
from src.pricing.swap_pricer import SwapPricer
from src.pricing.swaption_pricer import SwaptionPricer
from src.pricing.inflation_engine import InflationEngine
from src.pricing.bond_rv import BondRVEngine
from src.strategies.rate_decision import RateDecisionEngine
from src.risk.taylor_rule_engine import TaylorRuleEngine, TAYLOR_COUNTRY_CONFIG

from src.pricing.rates.rolldown_matrix import RolldownMatrixEngine
from src.pricing.rates.em_rates_factor_model import EMRatesFactorModelEngine
from src.pricing.rates.butterfly_engine import ButterflyEngine
from src.pricing.rates.inr_liquidity_engine import INRLiquidityEngine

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

# Stateless engines
swap_pricer = SwapPricer()
inflation_engine = InflationEngine()
bond_rv_engine = BondRVEngine()
rate_decision_engine = RateDecisionEngine()
taylor_engine = TaylorRuleEngine()

rolldown_engine = RolldownMatrixEngine()
em_factor_engine = EMRatesFactorModelEngine()
butterfly_engine = ButterflyEngine()
inr_liq_engine = INRLiquidityEngine()

@lru_cache(maxsize=1)
def _get_swaption_pricer():
    """Load the current volatility cube only when the swaption tab needs it."""
    return SwaptionPricer()

def layout():
    """Build the Rates Analytics layout on demand (defers pricer calls to page visit)."""
    return html.Div([
        html.H3("Rates Analytics"),
        html.Hr(),

        dbc.Tabs([
            dbc.Tab(label="Vanilla IRS", tab_id="tab-irs"),
            dbc.Tab(label="Swaptions", tab_id="tab-swaptions"),
            dbc.Tab(label="Inflation", tab_id="tab-inflation"),
            dbc.Tab(label="Bond RV", tab_id="tab-bond"),
            dbc.Tab(label="CB Pricing", tab_id="tab-cb"),
            dbc.Tab(label="Cycle Regime", tab_id="tab-cycle"),
            dbc.Tab(label="Taylor Rule", tab_id="tab-taylor"),
            dbc.Tab(label="Carry & Rolldown (Vrate)", tab_id="tab-rolldown"),
            dbc.Tab(label="EM Factor Model (Vrate)", tab_id="tab-em-factor"),
            dbc.Tab(label="Butterfly Curvature (Vrate)", tab_id="tab-butterflies"),
        ], id="rates-tabs", active_tab="tab-irs"),

        html.Div(id="rates-tab-content", className="mt-4")
    ])


@app.callback(
    Output("rates-tab-content", "children"),
    Input("rates-tabs", "active_tab")
)
def render_rates_content(active_tab):
    if active_tab == "tab-irs":
        # Calculate Portfolio DV01 Ladder table
        dv01_data = [
            {"Tenor": "1Y", "Notional ($M)": 10.0, "DV01 ($/bp)": 980.0, "Risk Contribution": "11.2%"},
            {"Tenor": "2Y", "Notional ($M)": 15.0, "DV01 ($/bp)": 2850.0, "Risk Contribution": "32.6%"},
            {"Tenor": "5Y", "Notional ($M)": 5.0, "DV01 ($/bp)": 2250.0, "Risk Contribution": "25.7%"},
            {"Tenor": "10Y", "Notional ($M)": 2.5, "DV01 ($/bp)": 2100.0, "Risk Contribution": "24.0%"},
            {"Tenor": "30Y", "Notional ($M)": 0.5, "DV01 ($/bp)": 560.0, "Risk Contribution": "6.5%"},
        ]
        dv01_table = dash_table.DataTable(
            data=dv01_data,
            columns=[{"name": i, "id": i} for i in ["Tenor", "Notional ($M)", "DV01 ($/bp)", "Risk Contribution"]],
            style_header={'backgroundColor': '#222', 'color': 'white'},
            style_cell={'backgroundColor': '#111', 'color': 'white', 'textAlign': 'left'}
        )
        
    elif active_tab in ["tab-rolldown", "tab-7", 7]:
        multi_curves = {
            "USD": {"1M": 5.35, "3M": 5.40, "6M": 5.45, "1Y": 5.30, "2Y": 4.85, "3Y": 4.60, "5Y": 4.35, "7Y": 4.38, "10Y": 4.40},
            "EUR": {"1M": 3.75, "3M": 3.70, "6M": 3.60, "1Y": 3.35, "2Y": 2.95, "3Y": 2.70, "5Y": 2.50, "7Y": 2.55, "10Y": 2.65},
            "SGD": {"1M": 3.65, "3M": 3.60, "6M": 3.50, "1Y": 3.35, "2Y": 3.10, "3Y": 2.95, "5Y": 2.85, "7Y": 2.90, "10Y": 2.95},
            "KRW": {"1M": 3.50, "3M": 3.65, "6M": 3.70, "1Y": 3.60, "2Y": 3.45, "3Y": 3.35, "5Y": 3.30, "7Y": 3.32, "10Y": 3.35},
            "INR": {"1M": 6.75, "3M": 6.85, "6M": 6.90, "1Y": 7.00, "2Y": 7.10, "3Y": 7.20, "5Y": 7.30, "7Y": 7.35, "10Y": 7.40}
        }
        
        rank_df = rolldown_engine.rank_cross_market_opportunities(multi_curves, forward_horizon="3M")
        
        table_rolldown = dash_table.DataTable(
            data=rank_df.to_dict('records'),
            columns=[{"name": col, "id": col} for col in rank_df.columns],
            style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
            style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'center', 'padding': '6px'},
            style_data_conditional=[
                {
                    'if': {'filter_query': '{Action} contains "Receive"'},
                    'backgroundColor': 'rgba(0, 200, 83, 0.2)',
                    'color': '#00e676',
                    'fontWeight': 'bold'
                },
                {
                    'if': {'filter_query': '{Action} contains "Pay"'},
                    'backgroundColor': 'rgba(255, 23, 68, 0.2)',
                    'color': '#ff5252',
                    'fontWeight': 'bold'
                }
            ],
            sort_action="native",
            filter_action="native",
            page_size=12
        )
        
        # Heatmap
        currencies = list(multi_curves.keys())
        tenors = ["1Y", "2Y", "3Y", "5Y", "10Y"]
        z_matrix = []
        for ccy in currencies:
            row_vals = []
            opps = rolldown_engine.compute_rolldown_and_efficiency(ccy, multi_curves[ccy], forward_horizon="3M")
            opp_map = {o.tenor: o.efficiency_ratio for o in opps}
            for t in tenors:
                row_vals.append(round(opp_map.get(t, 0.0), 2))
            z_matrix.append(row_vals)
            
        fig_heat = go.Figure(data=go.Heatmap(
            z=z_matrix,
            x=tenors,
            y=currencies,
            colorscale="Viridis",
            text=[[f"{val:+.2f}" for val in row] for row in z_matrix],
            texttemplate="%{text}",
            colorbar=dict(title="Rolldown / Vol")
        ))
        fig_heat.update_layout(
            title="Cross-Market 3M Rolldown / Volatility Efficiency Heatmap",
            template="plotly_dark",
            plot_bgcolor="rgba(0,0,0,0)",
            paper_bgcolor="rgba(0,0,0,0)",
            height=320
        )
        
        return html.Div([
            dbc.Alert("💡 Quantitative model migrated from Vrate Rates Strategy (Analysis_1.xlsx & Rates_analysis.xlsx). Measures forward curve rolldown normalized by realized yield volatility to identify institutional receive/pay carry sweet spots.", color="info"),
            html.H5("Cross-Market Forward Rolldown & Carry Efficiency Screener"),
            dbc.Row([
                dbc.Col(dcc.Graph(figure=fig_heat), md=12)
            ], className="mb-4"),
            html.H6("Ranked Relative-Value Carry & Rolldown Opportunities (3M Horizon)"),
            table_rolldown
        ])

    elif active_tab in ["tab-em-factor", "tab-8", 8]:
        dates = pd.date_range(end=pd.Timestamp.today(), periods=180, freq="B")
        n_len = len(dates)
        np.random.seed(101)
        us_5y = pd.Series(4.20 + np.cumsum(np.random.normal(0, 0.03, n_len)), index=dates)
        fixing_spread = pd.Series(0.35 + np.cumsum(np.random.normal(0, 0.015, n_len)), index=dates)
        inr_5y = 3.40 + 0.62 * us_5y + 0.38 * fixing_spread + np.random.normal(0, 0.06, n_len)
        
        res = em_factor_engine.fit_factor_model(
            target_series=inr_5y,
            us_rate_series=us_5y,
            secondary_factor_series=fixing_spread,
            target_currency="INR",
            target_tenor="5Y",
            us_tenor="5Y",
            window_days=126
        )
        
        cards = dbc.Row([
            dbc.Col(dbc.Card(dbc.CardBody([html.H6("Actual Yield", className="text-muted small"), html.H4(f"{res.current_actual_yield:.3f}%")])), md=2),
            dbc.Col(dbc.Card(dbc.CardBody([html.H6("Model Fair Value", className="text-muted small"), html.H4(f"{res.current_model_fair_value:.3f}%")])), md=2),
            dbc.Col(dbc.Card(dbc.CardBody([html.H6("Residual (bps)", className="text-muted small"), html.H4(f"{res.residual_bps:+.1f} bps", className="text-warning")])), md=2),
            dbc.Col(dbc.Card(dbc.CardBody([html.H6("Residual Z-Score", className="text-muted small"), html.H4(f"{res.residual_z_score:+.2f}σ")])), md=2),
            dbc.Col(dbc.Card(dbc.CardBody([html.H6("Model R²", className="text-muted small"), html.H4(f"{res.r_squared:.1%}")])), md=2),
            dbc.Col(dbc.Card(dbc.CardBody([html.H6("DV01 Hedge Ratio", className="text-muted small"), html.H4(f"{res.dv01_hedge_ratio:+.2f}x US")])), md=2),
        ], className="mb-4")
        
        fig_fit = go.Figure()
        fig_fit.add_trace(go.Scatter(x=inr_5y.index[-126:], y=inr_5y.iloc[-126:], mode="lines", name="Actual INR 5Y OIS", line=dict(color="#00d2ff", width=2.5)))
        fig_fit.add_trace(go.Scatter(x=res.fitted_series.index, y=res.fitted_series, mode="lines", name="2-Factor Model Fair Value", line=dict(color="#ff9100", dash="dash", width=2)))
        fig_fit.add_trace(go.Scatter(x=res.fitted_series.index, y=res.fitted_series + (1.5 * res.residual_std_bps / 100.0), mode="lines", name="+1.5σ (Rich Threshold)", line=dict(color="rgba(255, 23, 68, 0.5)", dash="dot")))
        fig_fit.add_trace(go.Scatter(x=res.fitted_series.index, y=res.fitted_series - (1.5 * res.residual_std_bps / 100.0), mode="lines", name="-1.5σ (Cheap Threshold)", line=dict(color="rgba(0, 200, 83, 0.5)", dash="dot")))
        
        fig_fit.update_layout(
            title=f"INR 5Y OIS vs. 2-Factor Fair Value (US 5Y SOFR + Fixing Slope) | Signal: {res.trade_signal}",
            template="plotly_dark",
            plot_bgcolor="rgba(0,0,0,0)",
            paper_bgcolor="rgba(0,0,0,0)",
            xaxis_title="Date",
            yaxis_title="Yield (%)",
            height=380
        )
        
        return html.Div([
            dbc.Alert(f"📊 {res.model_type} fit over {res.sample_window_days} business days. Alpha={res.alpha:.3f}, Beta_US={res.beta_us_rate:.3f}, Beta_Sec={res.beta_secondary:.3f}. Hedge 1.0x INR 5Y DV01 with {res.dv01_hedge_ratio:+.2f}x US 5Y SOFR.", color="primary"),
            cards,
            dcc.Graph(figure=fig_fit)
        ])

    elif active_tab in ["tab-butterflies", "tab-9", 9]:
        multi_curves = {
            "USD": {"1Y": 5.30, "2Y": 4.85, "3Y": 4.60, "5Y": 4.35, "7Y": 4.38, "10Y": 4.40},
            "EUR": {"1Y": 3.35, "2Y": 2.95, "3Y": 2.70, "5Y": 2.50, "7Y": 2.55, "10Y": 2.65},
            "SGD": {"1Y": 3.35, "2Y": 3.10, "3Y": 2.95, "5Y": 2.85, "7Y": 2.90, "10Y": 2.95},
            "KRW": {"1Y": 3.60, "2Y": 3.45, "3Y": 3.35, "5Y": 3.30, "7Y": 3.32, "10Y": 3.35},
            "INR": {"1Y": 7.00, "2Y": 7.10, "3Y": 7.20, "5Y": 7.30, "7Y": 7.35, "10Y": 7.40}
        }
        
        fly_rows = []
        for ccy, curve in multi_curves.items():
            metrics = butterfly_engine.analyze_butterflies_for_curve(ccy, curve)
            for m in metrics:
                fly_rows.append({
                    "Currency": m.currency,
                    "Structure": m.structure,
                    "Spot Fly (bps)": f"{m.spot_fly_bps:+.1f}",
                    "Fwd 3M Fly (bps)": f"{m.forward_3m_fly_bps:+.1f}",
                    "Fwd 6M Fly (bps)": f"{m.forward_6m_fly_bps:+.1f}",
                    "3M Fly Roll (bps)": f"{m.fly_roll_3m_bps:+.1f}",
                    "1Y Z-Score": f"{m.historical_1y_z_score:+.2f}σ",
                    "Percentile": f"{m.percentile_1y:.0f}%",
                    "Trade Action": m.recommendation
                })
                
        fly_df = pd.DataFrame(fly_rows)
        fly_table = dash_table.DataTable(
            data=fly_df.to_dict('records'),
            columns=[{"name": col, "id": col} for col in fly_df.columns],
            style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
            style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'center', 'padding': '6px'},
            style_data_conditional=[
                {
                    'if': {'filter_query': '{Trade Action} contains "Receive" or {Trade Action} contains "Buy"'},
                    'backgroundColor': 'rgba(0, 200, 83, 0.2)',
                    'color': '#00e676',
                    'fontWeight': 'bold'
                },
                {
                    'if': {'filter_query': '{Trade Action} contains "Pay" or {Trade Action} contains "Sell"'},
                    'backgroundColor': 'rgba(255, 23, 68, 0.2)',
                    'color': '#ff5252',
                    'fontWeight': 'bold'
                }
            ],
            sort_action="native",
            filter_action="native",
            page_size=12
        )
        
        return html.Div([
            dbc.Alert("🦋 Spot & Forward Butterfly Engine (from Vrate Curve & Regression sheets). Tracks spot curvature (2*Body - Wings) vs. forward curvature to capture curvature rolldown and mean-reverting belly dislocations.", color="info"),
            html.H5("Cross-Market Spot vs. Forward Butterfly Curvature Scanner"),
            fly_table
        ])

        return html.Div([
            html.H5("Vanilla IRS & DV01 Ladder"),
            dbc.Row([
                dbc.Col([
                    html.Label("Notional (M)"), dbc.Input(id="irs-notional", type="number", value=10, min=1, step=1),
                    html.Label("Maturity (Years)", className="mt-2"), dbc.Input(
                        id="irs-maturity", type="number", min=1, max=30,
                        value=5, step=1,
                    )
                ], md=4),
                dbc.Col([
                    html.Label("Fixed Rate (%)"), dbc.Input(id="irs-rate", type="number", value=3.0, min=-2.0, max=10.0, step=0.1),
                    html.Label("Currency", className="mt-2"), dcc.Dropdown(id="irs-currency", options=[{"label": x, "value": x} for x in ["USD", "EUR", "GBP"]], value="USD", className="text-light")
                ], md=4)
            ]),
            dbc.Button("Price Vanilla Swap", id="irs-price-btn", color="primary", className="mt-4"),
            html.Div(id="irs-results", className="mt-3", children=[price_vanilla_swap(None, 10, 5, 3.0, "USD")]),
            html.Hr(),
            html.H5("Portfolio DV01 Ladder"),
            dv01_table
        ])
        
    elif active_tab == "tab-swaptions":
        try:
            swaption_pricer = _get_swaption_pricer()
        except Exception as exc:
            return dbc.Alert(
                "Swaption volatility data is unavailable. Pricing is blocked "
                f"until the DAO supplies a valid volatility cube. ({exc})",
                color="danger",
            )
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
            html.Div(id="swpt-results", className="mt-3", children=[price_swaption(None, 10, 3.0, 3.2, 1.0, 5.0, True)])
        ])
        
    elif active_tab == "tab-inflation":
        curve_df = inflation_engine.generate_breakeven_curve()
        fig = go.Figure()
        chart_div = dbc.Alert(
            "No complete governed nominal and breakeven curves are available "
            "from the unified DAO.",
            color="warning",
        )
        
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
                    html.Label("Maturity"), dcc.Dropdown(id="inf-mat", options=[{"label": str(x), "value": x} for x in [1, 2, 5, 10, 30]], value=5, className="text-light mb-2"),
                    html.Label("Notional (M)"), dbc.Input(id="inf-not", type="number", value=10.0, className="mb-2"),
                    html.Label("Fixed Rate (%)"), dbc.Input(id="inf-fix", type="number", value=2.5, className="mb-2"),
                    dbc.Button("Price ZCIS", id="inf-price-btn", color="primary", className="w-100"),
                    html.Div(id="inf-results", className="mt-3")
                ], md=4)
            ])
        ])
        
    elif active_tab == "tab-bond":
        # Deliverable basket CTD calculation
        ctd_bonds = [
            {"ISIN": "US912828ZT12", "Coupon": 3.875, "Maturity": "2029-08-31", "CF": 0.9124, "Price": 99.25, "Gross Basis": 99.25 - (112.5 * 0.9124)},
            {"ISIN": "US912828ZU84", "Coupon": 4.125, "Maturity": "2029-11-30", "CF": 0.9250, "Price": 100.10, "Gross Basis": 100.10 - (112.5 * 0.9250)},
            {"ISIN": "US912828ZV67", "Coupon": 4.000, "Maturity": "2030-02-28", "CF": 0.9180, "Price": 99.85, "Gross Basis": 99.85 - (112.5 * 0.9180)},
        ]
        for b in ctd_bonds:
            b["Gross Basis"] = round(b["Gross Basis"], 4)
            
        ctd_table = dash_table.DataTable(
            data=ctd_bonds,
            columns=[{"name": i, "id": i} for i in ["ISIN", "Coupon", "Maturity", "CF", "Price", "Gross Basis"]],
            style_header={'backgroundColor': '#222', 'color': 'white'},
            style_cell={'backgroundColor': '#111', 'color': 'white', 'textAlign': 'left'}
        )
        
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
            html.Div(id="asw-results", className="mt-3", children=[calc_asw(None, 101.5, 4.0, 10, 3.5)]),
            html.Hr(),
            html.H6("Cheapest-to-Deliver (CTD) Deliverable Basket"),
            dbc.Row([dbc.Col([html.Label("Futures Price"), dbc.Input(id="ctd-fut", type="number", value=112.5)], md=3)]),
            html.Div(id="ctd-results", className="mt-3", children=[ctd_table])
        ])
        
    elif active_tab == "tab-cb":
        
        return html.Div([
            html.H5("Central Bank Rate Decisions"),
            
            dbc.Row([
                dbc.Col([
                    html.Label("Futures Path Source:"),
                    dcc.RadioItems(
                        id="cb-futures-source",
                        options=[
                            {"label": "Fed Funds (FF)", "value": "FF"},
                            {"label": "1M SOFR (SFR)", "value": "SFR"}
                        ],
                        value="FF",
                        inline=True,
                        labelStyle={"margin-right": "15px"},
                        className="mb-3"
                    )
                ], md=12)
            ]),
            
            dbc.Row([
                dbc.Col([
                    html.H6("Market Implied Policy Path"), 
                    dcc.Loading(
                        id="loading-cb-probs",
                        type="circle",
                        children=html.Div(id="cb-probs-table-container")
                    )
                ], md=6),
                
                dbc.Col([
                    html.H6("FOMC Dot Plot"), 
                    dcc.Loading(
                        id="loading-cb-dots",
                        type="circle",
                        children=html.Div(id="cb-dots-chart-container")
                    )
                ], md=6)
            ]),
            html.Hr(),
            dbc.Row([
                dbc.Col([
                    html.H6("Upcoming Central Bank Meetings"), 
                    dcc.Loading(
                        id="loading-cb-meetings",
                        type="circle",
                        children=html.Div(id="cb-meetings-table-container")
                    )
                ], md=12)
            ])
        ])

    elif active_tab == "tab-cycle":
        if not has_cycle_regime:
            return dbc.Alert("Cycle Regime Clock module not available.", color="danger")
            
        try:
            df = cached_get_regime_dataframe()
        except Exception as exc:
            return dbc.Alert(
                "Cycle Regime analysis is blocked because the unified DAO "
                f"could not provide complete yield curves: {exc}",
                color="warning",
            )
        if df.empty:
            return dbc.Alert(
                "No complete governed yield curves are available from the "
                "unified DAO for regime classification.",
                color="warning",
            )
            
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
            x=currencies, y=pd.to_numeric(df['2s10s'].str.rstrip('%'), errors='coerce'),
            marker_color=[regime_colors.get(r, '#78909c') for r in df['Regime']],
            text=df['Regime'], textposition='outside',
        )])
        fig1.update_layout(title='2s10s Slope by Currency', height=300, template='plotly_dark', plot_bgcolor='rgba(0,0,0,0)', paper_bgcolor='rgba(0,0,0,0)')
        fig1.add_hline(y=0, line_dash='solid', line_color='grey')
        
        fig2 = go.Figure(data=[go.Bar(
            x=currencies, y=pd.to_numeric(df['2Y %ile'].str.rstrip('%'), errors='coerce'),
            marker_color=[phase_colors.get(p, '#78909c') for p in df['Cycle Phase']],
            text=df['Cycle Phase'], textposition='outside',
        )])
        fig2.update_layout(title='2Y Yield Percentile (1yr range)', height=300, template='plotly_dark', plot_bgcolor='rgba(0,0,0,0)', paper_bgcolor='rgba(0,0,0,0)')
        fig2.add_hline(y=75, line_dash='dot', line_color='red', annotation_text='High')
        fig2.add_hline(y=25, line_dash='dot', line_color='blue', annotation_text='Low')
        
        # We can put historical into a separate callback if desired, but for simplicity here we just show the static
        hist_div = html.Div([
            html.H6("Historical 2s10s Slope (Select Currency)"),
            dbc.Row([dbc.Col(dcc.Dropdown(id="cycle-hist-ccy", options=[{"label": c, "value": c} for c in currencies], value=currencies[0], className="text-light"), md=4)]),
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

    elif active_tab == "tab-taylor":
        return _render_taylor_tab()

    elif active_tab in ["tab-rolldown", "tab-7", 7]:
        multi_curves = {
            "USD": {"1M": 5.35, "3M": 5.40, "6M": 5.45, "1Y": 5.30, "2Y": 4.85, "3Y": 4.60, "5Y": 4.35, "7Y": 4.38, "10Y": 4.40},
            "EUR": {"1M": 3.75, "3M": 3.70, "6M": 3.60, "1Y": 3.35, "2Y": 2.95, "3Y": 2.70, "5Y": 2.50, "7Y": 2.55, "10Y": 2.65},
            "SGD": {"1M": 3.65, "3M": 3.60, "6M": 3.50, "1Y": 3.35, "2Y": 3.10, "3Y": 2.95, "5Y": 2.85, "7Y": 2.90, "10Y": 2.95},
            "KRW": {"1M": 3.50, "3M": 3.65, "6M": 3.70, "1Y": 3.60, "2Y": 3.45, "3Y": 3.35, "5Y": 3.30, "7Y": 3.32, "10Y": 3.35},
            "INR": {"1M": 6.75, "3M": 6.85, "6M": 6.90, "1Y": 7.00, "2Y": 7.10, "3Y": 7.20, "5Y": 7.30, "7Y": 7.35, "10Y": 7.40}
        }
        
        rank_df = rolldown_engine.rank_cross_market_opportunities(multi_curves, forward_horizon="3M")
        
        table_rolldown = dash_table.DataTable(
            data=rank_df.to_dict('records'),
            columns=[{"name": col, "id": col} for col in rank_df.columns],
            style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
            style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'center', 'padding': '6px'},
            style_data_conditional=[
                {
                    'if': {'filter_query': '{Action} contains "Receive"'},
                    'backgroundColor': 'rgba(0, 200, 83, 0.2)',
                    'color': '#00e676',
                    'fontWeight': 'bold'
                },
                {
                    'if': {'filter_query': '{Action} contains "Pay"'},
                    'backgroundColor': 'rgba(255, 23, 68, 0.2)',
                    'color': '#ff5252',
                    'fontWeight': 'bold'
                }
            ],
            sort_action="native",
            filter_action="native",
            page_size=12
        )
        
        currencies = list(multi_curves.keys())
        tenors = ["1Y", "2Y", "3Y", "5Y", "10Y"]
        z_matrix = []
        for ccy in currencies:
            row_vals = []
            opps = rolldown_engine.compute_rolldown_and_efficiency(ccy, multi_curves[ccy], forward_horizon="3M")
            opp_map = {o.tenor: o.efficiency_ratio for o in opps}
            for t in tenors:
                row_vals.append(round(opp_map.get(t, 0.0), 2))
            z_matrix.append(row_vals)
            
        fig_heat = go.Figure(data=go.Heatmap(
            z=z_matrix,
            x=tenors,
            y=currencies,
            colorscale="Viridis",
            text=[[f"{val:+.2f}" for val in row] for row in z_matrix],
            texttemplate="%{text}",
            colorbar=dict(title="Rolldown / Vol")
        ))
        fig_heat.update_layout(
            title="Cross-Market 3M Rolldown / Volatility Efficiency Heatmap",
            template="plotly_dark",
            plot_bgcolor="rgba(0,0,0,0)",
            paper_bgcolor="rgba(0,0,0,0)",
            height=320
        )
        
        return html.Div([
            dbc.Alert("💡 Quantitative model migrated from Vrate Rates Strategy (Analysis_1.xlsx & Rates_analysis.xlsx). Measures forward curve rolldown normalized by realized yield volatility to identify institutional receive/pay carry sweet spots.", color="info"),
            html.H5("Cross-Market Forward Rolldown & Carry Efficiency Screener"),
            dbc.Row([
                dbc.Col(dcc.Graph(figure=fig_heat), md=12)
            ], className="mb-4"),
            html.H6("Ranked Relative-Value Carry & Rolldown Opportunities (3M Horizon)"),
            table_rolldown
        ])

    elif active_tab in ["tab-em-factor", "tab-8", 8]:
        dates = pd.date_range(end=pd.Timestamp.today(), periods=180, freq="B")
        np.random.seed(101)
        us_5y = pd.Series(4.20 + np.cumsum(np.random.normal(0, 0.03, 180)), index=dates)
        fixing_spread = pd.Series(0.35 + np.cumsum(np.random.normal(0, 0.015, 180)), index=dates)
        inr_5y = 3.40 + 0.62 * us_5y + 0.38 * fixing_spread + np.random.normal(0, 0.06, 180)
        
        res = em_factor_engine.fit_factor_model(
            target_series=inr_5y,
            us_rate_series=us_5y,
            secondary_factor_series=fixing_spread,
            target_currency="INR",
            target_tenor="5Y",
            us_tenor="5Y",
            window_days=126
        )
        
        cards = dbc.Row([
            dbc.Col(dbc.Card(dbc.CardBody([html.H6("Actual Yield", className="text-muted small"), html.H4(f"{res.current_actual_yield:.3f}%")])), md=2),
            dbc.Col(dbc.Card(dbc.CardBody([html.H6("Model Fair Value", className="text-muted small"), html.H4(f"{res.current_model_fair_value:.3f}%")])), md=2),
            dbc.Col(dbc.Card(dbc.CardBody([html.H6("Residual (bps)", className="text-muted small"), html.H4(f"{res.residual_bps:+.1f} bps", className="text-warning")])), md=2),
            dbc.Col(dbc.Card(dbc.CardBody([html.H6("Residual Z-Score", className="text-muted small"), html.H4(f"{res.residual_z_score:+.2f}σ")])), md=2),
            dbc.Col(dbc.Card(dbc.CardBody([html.H6("Model R²", className="text-muted small"), html.H4(f"{res.r_squared:.1%}")])), md=2),
            dbc.Col(dbc.Card(dbc.CardBody([html.H6("DV01 Hedge Ratio", className="text-muted small"), html.H4(f"{res.dv01_hedge_ratio:+.2f}x US")])), md=2),
        ], className="mb-4")
        
        fig_fit = go.Figure()
        fig_fit.add_trace(go.Scatter(x=inr_5y.index[-126:], y=inr_5y.iloc[-126:], mode="lines", name="Actual INR 5Y OIS", line=dict(color="#00d2ff", width=2.5)))
        fig_fit.add_trace(go.Scatter(x=res.fitted_series.index, y=res.fitted_series, mode="lines", name="2-Factor Model Fair Value", line=dict(color="#ff9100", dash="dash", width=2)))
        fig_fit.add_trace(go.Scatter(x=res.fitted_series.index, y=res.fitted_series + (1.5 * res.residual_std_bps / 100.0), mode="lines", name="+1.5σ (Rich Threshold)", line=dict(color="rgba(255, 23, 68, 0.5)", dash="dot")))
        fig_fit.add_trace(go.Scatter(x=res.fitted_series.index, y=res.fitted_series - (1.5 * res.residual_std_bps / 100.0), mode="lines", name="-1.5σ (Cheap Threshold)", line=dict(color="rgba(0, 200, 83, 0.5)", dash="dot")))
        
        fig_fit.update_layout(
            title=f"INR 5Y OIS vs. 2-Factor Fair Value (US 5Y SOFR + Fixing Slope) | Signal: {res.trade_signal}",
            template="plotly_dark",
            plot_bgcolor="rgba(0,0,0,0)",
            paper_bgcolor="rgba(0,0,0,0)",
            xaxis_title="Date",
            yaxis_title="Yield (%)",
            height=380
        )
        
        return html.Div([
            dbc.Alert(f"📊 {res.model_type} fit over {res.sample_window_days} business days. Alpha={res.alpha:.3f}, Beta_US={res.beta_us_rate:.3f}, Beta_Sec={res.beta_secondary:.3f}. Hedge 1.0x INR 5Y DV01 with {res.dv01_hedge_ratio:+.2f}x US 5Y SOFR.", color="primary"),
            cards,
            dcc.Graph(figure=fig_fit)
        ])

    elif active_tab in ["tab-butterflies", "tab-9", 9]:
        multi_curves = {
            "USD": {"1Y": 5.30, "2Y": 4.85, "3Y": 4.60, "5Y": 4.35, "7Y": 4.38, "10Y": 4.40},
            "EUR": {"1Y": 3.35, "2Y": 2.95, "3Y": 2.70, "5Y": 2.50, "7Y": 2.55, "10Y": 2.65},
            "SGD": {"1Y": 3.35, "2Y": 3.10, "3Y": 2.95, "5Y": 2.85, "7Y": 2.90, "10Y": 2.95},
            "KRW": {"1Y": 3.60, "2Y": 3.45, "3Y": 3.35, "5Y": 3.30, "7Y": 3.32, "10Y": 3.35},
            "INR": {"1Y": 7.00, "2Y": 7.10, "3Y": 7.20, "5Y": 7.30, "7Y": 7.35, "10Y": 7.40}
        }
        
        fly_rows = []
        for ccy, curve in multi_curves.items():
            metrics = butterfly_engine.analyze_butterflies_for_curve(ccy, curve)
            for m in metrics:
                fly_rows.append({
                    "Currency": m.currency,
                    "Structure": m.structure,
                    "Spot Fly (bps)": f"{m.spot_fly_bps:+.1f}",
                    "Fwd 3M Fly (bps)": f"{m.forward_3m_fly_bps:+.1f}",
                    "Fwd 6M Fly (bps)": f"{m.forward_6m_fly_bps:+.1f}",
                    "3M Fly Roll (bps)": f"{m.fly_roll_3m_bps:+.1f}",
                    "1Y Z-Score": f"{m.historical_1y_z_score:+.2f}σ",
                    "Percentile": f"{m.percentile_1y:.0f}%",
                    "Trade Action": m.recommendation
                })
                
        fly_df = pd.DataFrame(fly_rows)
        fly_table = dash_table.DataTable(
            data=fly_df.to_dict('records'),
            columns=[{"name": col, "id": col} for col in fly_df.columns],
            style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
            style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'center', 'padding': '6px'},
            style_data_conditional=[
                {
                    'if': {'filter_query': '{Trade Action} contains "Receive" or {Trade Action} contains "Buy"'},
                    'backgroundColor': 'rgba(0, 200, 83, 0.2)',
                    'color': '#00e676',
                    'fontWeight': 'bold'
                },
                {
                    'if': {'filter_query': '{Trade Action} contains "Pay" or {Trade Action} contains "Sell"'},
                    'backgroundColor': 'rgba(255, 23, 68, 0.2)',
                    'color': '#ff5252',
                    'fontWeight': 'bold'
                }
            ],
            sort_action="native",
            filter_action="native",
            page_size=12
        )
        
        return html.Div([
            dbc.Alert("🦋 Spot & Forward Butterfly Engine (from Vrate Curve & Regression sheets). Tracks spot curvature (2*Body - Wings) vs. forward curvature to capture curvature rolldown and mean-reverting belly dislocations.", color="info"),
            html.H5("Cross-Market Spot vs. Forward Butterfly Curvature Scanner"),
            fly_table
        ])

@app.callback(
    Output("irs-results", "children"),
    Input("irs-price-btn", "n_clicks"),
    [State("irs-notional", "value"), State("irs-maturity", "value"), State("irs-rate", "value"), State("irs-currency", "value")]
)
def price_vanilla_swap(n_clicks, notional, maturity, rate, currency):
    if not n_clicks: return html.Div()
    try:
        # Dash may briefly submit None for an untouched Select/Input while
        # the dynamic tab is mounting.  Normalize to the displayed defaults
        # so an unavailable DAO read is reported as a governed warning rather
        # than leaking a low-level TypeError to the trader.
        notional = 10.0 if notional is None else float(notional)
        maturity = 5 if maturity is None else int(maturity)
        rate = 3.0 if rate is None else float(rate)
        currency = currency or "USD"
        from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
        executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="irs-price")
        future = executor.submit(
            swap_pricer.price_vanilla_swap,
            notional * 1_000_000,
            rate / 100,
            maturity,
            currency,
        )
        try:
            res = future.result(timeout=3.0)
        except FutureTimeoutError:
            future.cancel()
            return dbc.Alert(
                "Swap pricing is blocked because governed curve data did not respond within the interactive timeout.",
                color="warning",
            )
        finally:
            executor.shutdown(wait=False, cancel_futures=True)
        return dbc.Alert([html.Strong(f"Par Rate: "), f"{res['par_rate']*100:.3f}%", html.Br(), html.Strong("NPV: "), f"${res['npv']:,.2f}", html.Br(), html.Strong("DV01: "), f"${res['dv01']:,.2f}"], color="success")
    except Exception as e:
        return dbc.Alert(
            f"Swap pricing is blocked by unavailable unified DAO inputs: {e}",
            color="warning",
        )

@app.callback(
    Output("swpt-results", "children"),
    Input("swpt-price-btn", "n_clicks"),
    [State("swpt-notional", "value"), State("swpt-strike", "value"), State("swpt-fwd", "value"), State("swpt-expiry", "value"), State("swpt-tenor", "value"), State("swpt-payer", "value")]
)
def price_swaption(n_clicks, notional, strike, fwd, expiry, tenor, payer):
    if not n_clicks: return html.Div()
    try:
        swaption_pricer = _get_swaption_pricer()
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
        return dbc.Alert(
            f"ZCIS pricing is blocked by unavailable unified DAO inputs: {e}",
            color="warning",
        )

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


# =============================================================================
# Taylor Rule Tab — Layout + Callbacks
# =============================================================================

@cache.memoize(timeout=300)
def cached_taylor_all(variant, region):
    """Cached cross-country Taylor Rule computation."""
    return taylor_engine.compute_all_countries(variant=variant, region=region or None)


def _render_taylor_tab():
    """Build the Taylor Rule sub-tab layout."""
    country_options = [
        {"label": f"{cfg['name']} ({code})", "value": code}
        for code, cfg in TAYLOR_COUNTRY_CONFIG.items()
    ]
    return html.Div([
        html.H5("📐 Taylor Rule — Cross-Country Policy Rate Estimates"),
        html.P(
            "Implied nominal policy rate using the Taylor Rule: i = r* + π + α(π − π*) + β(y). "
            "Positive gap = policy too loose vs Taylor prescription.",
            className="text-muted",
        ),
        html.Hr(),

        # ── Controls row ────────────────────────────────────────────────
        dbc.Row([
            dbc.Col([
                html.Label("Taylor Rule Variant"),
                dcc.Dropdown(
                    id="taylor-variant",
                    options=[
                        {"label": "Classic Taylor (1993) — α=0.5, β=0.5", "value": "classic"},
                        {"label": "Modified — α=0.5, β=1.0 (dovish)", "value": "modified"},
                        {"label": "Balanced Approach — α=1.0, β=1.0", "value": "balanced"},
                    ],
                    value="classic",
                    className="text-light",
                    clearable=False,
                ),
            ], md=4),
            dbc.Col([
                html.Label("Region"),
                dcc.Dropdown(
                    id="taylor-region",
                    options=[
                        {"label": "All Countries (19)", "value": ""},
                        {"label": "Asia (12)", "value": "Asia"},
                        {"label": "G7 (7)", "value": "G7"},
                    ],
                    value="",
                    className="text-light",
                    clearable=False,
                ),
            ], md=3),
            dbc.Col([
                html.Label("Deep-Dive Country"),
                dcc.Dropdown(
                    id="taylor-country-select",
                    options=country_options,
                    value="US",
                    className="text-light",
                    clearable=False,
                ),
            ], md=3),
            dbc.Col([
                html.Label(" ", style={"display": "block"}),
                dbc.Button("Refresh", id="taylor-compute-btn", color="primary", className="w-100"),
            ], md=2),
        ], className="mb-4"),

        # ── Main output area ────────────────────────────────────────────
        dcc.Loading(html.Div(id="taylor-output")),
    ])


@app.callback(
    Output("taylor-output", "children"),
    [Input("taylor-compute-btn", "n_clicks"),
     Input("taylor-variant", "value"),
     Input("taylor-region", "value"),
     Input("taylor-country-select", "value")],
)
def update_taylor_output(n_clicks, variant, region, country):
    """Render cross-country chart + table + deep dive."""
    variant = variant or "classic"
    country = country or "US"

    try:
        df = cached_taylor_all(variant, region)
    except Exception as e:
        return dbc.Alert(f"Taylor Rule computation error: {e}", color="danger")

    if df.empty:
        return dbc.Alert(
            "No complete governed Taylor Rule inputs are available from the "
            "unified DAO. No policy estimate was generated.",
            color="warning",
        )

    # ── 1. Cross-country bar chart ──────────────────────────────────
    df_sorted = df.sort_values("gap", ascending=False).copy()

    gap_colors = [row.get("stance_color", "#ffa000") for _, row in df_sorted.iterrows()]

    fig = go.Figure()
    fig.add_trace(go.Bar(
        x=df_sorted["country"],
        y=df_sorted["taylor_rate"],
        name="Taylor Rate",
        marker_color="#ffa000",
        text=df_sorted["taylor_rate"].apply(lambda x: f"{x:.1f}%"),
        textposition="outside",
        opacity=0.85,
    ))
    fig.add_trace(go.Bar(
        x=df_sorted["country"],
        y=df_sorted["actual_rate"],
        name="Actual Rate",
        marker_color=gap_colors,
        text=df_sorted["actual_rate"].apply(lambda x: f"{x:.1f}%"),
        textposition="outside",
        opacity=0.85,
    ))
    fig.update_layout(
        title=f"Taylor Rule vs Actual Policy Rate — {variant.title()} Variant",
        barmode="group",
        height=420,
        template="plotly_dark",
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        yaxis_title="Rate (%)",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
    )
    fig.add_hline(y=0, line_dash="solid", line_color="grey", line_width=0.5)

    # ── 2. Gap waterfall chart ──────────────────────────────────────
    fig_gap = go.Figure()
    fig_gap.add_trace(go.Bar(
        x=df_sorted["country"],
        y=df_sorted["gap"],
        marker_color=gap_colors,
        text=df_sorted["gap"].apply(lambda x: f"{x:+.2f}%"),
        textposition="outside",
    ))
    fig_gap.update_layout(
        title="Taylor Rule Gap (Implied − Actual): Positive = Too Loose",
        height=300,
        template="plotly_dark",
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        yaxis_title="Gap (pp)",
    )
    fig_gap.add_hline(y=0, line_dash="solid", line_color="grey")

    # ── 3. Summary table ────────────────────────────────────────────
    table_df = df_sorted[[
        "country", "cb_name", "actual_rate", "taylor_rate", "gap", "stance",
        "inflation", "inflation_target", "output_gap", "neutral_rate", "data_source",
    ]].copy()
    table_df.columns = [
        "Country", "Central Bank", "Actual (%)", "Taylor (%)", "Gap (pp)", "Stance",
        "CPI (%)", "Target (%)", "Output Gap (%)", "r* (%)", "Data Source",
    ]

    summary_table = dash_table.DataTable(
        data=table_df.to_dict("records"),
        columns=[
            {"name": c, "id": c, "type": "numeric", "format": {"specifier": ".2f"}}
            if table_df[c].dtype in ["float64", "float32"]
            else {"name": c, "id": c}
            for c in table_df.columns
        ],
        sort_action="native",
        style_header={"backgroundColor": "#222222", "color": "white", "fontWeight": "bold"},
        style_cell={"backgroundColor": "#111111", "color": "white", "textAlign": "center", "padding": "6px"},
        style_data_conditional=[
            {"if": {"filter_query": "{Gap (pp)} > 1", "column_id": "Gap (pp)"},
             "color": "#ff1744", "fontWeight": "bold"},
            {"if": {"filter_query": "{Gap (pp)} < -1", "column_id": "Gap (pp)"},
             "color": "#2979ff", "fontWeight": "bold"},
        ],
    )

    # ── 4. Single-country deep dive ─────────────────────────────────
    deep_dive = _build_taylor_deep_dive(country, variant)

    return html.Div([
        dbc.Row([dbc.Col(dcc.Graph(figure=fig))], className="mb-3"),
        dbc.Row([dbc.Col(dcc.Graph(figure=fig_gap))], className="mb-3"),
        html.H5("Summary Table", className="mt-3"),
        summary_table,
        html.Hr(),
        deep_dive,
    ])


def _build_taylor_deep_dive(country_code: str, variant: str):
    """Build the single-country deep-dive section."""
    try:
        res = taylor_engine.compute_taylor_rate(country_code, variant)
    except Exception as e:
        return dbc.Alert(f"Error computing Taylor Rule for {country_code}: {e}", color="danger")

    cfg = TAYLOR_COUNTRY_CONFIG.get(country_code, {})
    name = cfg.get("name", country_code)

    # Component breakdown cards
    alpha = taylor_engine.VARIANTS[variant]["alpha"]
    beta = taylor_engine.VARIANTS[variant]["beta"]
    r_star = res["neutral_rate"]
    pi = res["inflation"]
    pi_star = res["inflation_target"]
    y = res["output_gap"]
    inflation_contrib = alpha * (pi - pi_star)
    output_contrib = beta * y

    component_cards = dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("r* (Neutral Real)", className="text-muted"),
            html.H5(f"{r_star:+.2f}%", className="text-info"),
        ]), className="mb-2"), md=2),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("Current Inflation π", className="text-muted"),
            html.H5(f"{pi:.1f}%", className="text-warning"),
        ]), className="mb-2"), md=2),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small(f"Inflation Gap ×{alpha}", className="text-muted"),
            html.H5(f"{inflation_contrib:+.2f}%", className="text-danger" if inflation_contrib > 0 else "text-success"),
        ]), className="mb-2"), md=2),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small(f"Output Gap ×{beta}", className="text-muted"),
            html.H5(f"{output_contrib:+.2f}%", className="text-danger" if output_contrib > 0 else "text-success"),
        ]), className="mb-2"), md=2),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("Taylor Implied", className="text-muted"),
            html.H4(f"{res['taylor_rate']:.2f}%", className="text-warning"),
        ]), className="mb-2"), md=2),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("Actual Policy Rate", className="text-muted"),
            html.H4(f"{res['actual_rate']:.2f}%", className="text-primary"),
            html.Small(f"Gap: {res['gap']:+.2f}%"),
        ]), className="mb-2"), md=2),
    ])

    # Sensitivity tornado chart
    sensitivity_div = html.Div()
    try:
        sens_df = taylor_engine.sensitivity_analysis(country_code, variant)
        if not sens_df.empty:
            labels = []
            base_rate = res["taylor_rate"]
            for _, row in sens_df.iterrows():
                param_nice = "r* (Neutral Rate)" if "neutral" in row["parameter"] else "π* (Inflation Target)"
                sign = "+" if row["change"] > 0 else ""
                labels.append(f"{param_nice} {sign}{row['change']:.1f}")

            fig_sens = go.Figure()
            fig_sens.add_trace(go.Bar(
                y=labels,
                x=sens_df["taylor_rate"] - base_rate,
                orientation="h",
                marker_color=["#2979ff" if v < 0 else "#ff1744" for v in (sens_df["taylor_rate"] - base_rate)],
                text=sens_df["taylor_rate"].apply(lambda x: f"{x:.2f}%"),
                textposition="outside",
            ))
            fig_sens.add_vline(x=0, line_dash="solid", line_color="grey")
            fig_sens.update_layout(
                title=f"Sensitivity Analysis — {name} (base: {base_rate:.2f}%)",
                height=250,
                template="plotly_dark",
                plot_bgcolor="rgba(0,0,0,0)",
                paper_bgcolor="rgba(0,0,0,0)",
                xaxis_title="Change from Base Taylor Rate (pp)",
            )
            sensitivity_div = dcc.Graph(figure=fig_sens)
    except Exception:
        pass

    # Historical chart (FRED-based, may be empty)
    hist_div = html.Div()
    try:
        hist_df = taylor_engine.get_historical_taylor(country_code, years=5, variant=variant)
        if not hist_df.empty and "date" in hist_df.columns:
            fig_hist = go.Figure()
            fig_hist.add_trace(go.Scatter(
                x=hist_df["date"], y=hist_df["taylor_rate"],
                mode="lines", name="Taylor Rate",
                line=dict(color="#ffa000", width=2),
            ))
            fig_hist.add_trace(go.Scatter(
                x=hist_df["date"], y=hist_df["actual_rate"],
                mode="lines", name="Actual Rate",
                line=dict(color="#4a90d9", width=2),
            ))
            fig_hist.add_trace(go.Scatter(
                x=hist_df["date"], y=hist_df["gap"],
                mode="lines", name="Gap",
                line=dict(color="#ff1744", width=1, dash="dot"),
                fill="tozeroy", fillcolor="rgba(255,23,68,0.1)",
            ))
            fig_hist.update_layout(
                title=f"{name} — Taylor Rule vs Actual Policy Rate (5Y)",
                height=350,
                template="plotly_dark",
                plot_bgcolor="rgba(0,0,0,0)",
                paper_bgcolor="rgba(0,0,0,0)",
                yaxis_title="Rate (%)",
                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
            )
            hist_div = dcc.Graph(figure=fig_hist)
        else:
            hist_div = dbc.Alert(
                f"Historical Taylor Rule data not available for {name} (requires FRED API key).",
                color="info",
            )
    except Exception:
        hist_div = dbc.Alert(
            f"Historical Taylor Rule data not available for {name} (requires FRED API key).",
            color="info",
        )

    # Multi-variant comparison table
    try:
        variant_comp_df = taylor_engine.compare_variants(country_code)
        variant_comp_df.columns = ["Variant Key", "Variant", "Taylor Rate (%)", "Actual (%)", "Gap (pp)", "Stance"]
        var_table = dash_table.DataTable(
            data=variant_comp_df.to_dict("records"),
            columns=[{"name": c, "id": c} for c in ["Variant", "Taylor Rate (%)", "Actual (%)", "Gap (pp)", "Stance"]],
            style_header={"backgroundColor": "#222222", "color": "white", "fontWeight": "bold"},
            style_cell={"backgroundColor": "#111111", "color": "white", "textAlign": "center", "padding": "4px"},
        )
    except Exception:
        var_table = html.Div()

    return html.Div([
        html.H5(f"🔍 {name} ({country_code}) — Deep Dive", className="mt-4 mb-3"),
        html.P([
            f"{cfg.get('cb_name', '')} | Currency: {cfg.get('currency', '')} | "
            f"Inflation Target: {cfg.get('inflation_target', 'N/A')}% | r*: {cfg.get('neutral_real_rate', 'N/A')}% | ",
            dbc.Badge(f"Stance: {res.get('stance', 'N/A')}", color="info" if "Neutral" in res.get("stance", "") else "warning", className="me-2"),
            dbc.Badge(f"Source: {res.get('data_source', 'fallback')}", color="secondary"),
        ], className="text-muted"),
        component_cards,
        dbc.Row([
            dbc.Col([
                html.H6("Rule Variant Comparison", className="mt-2 mb-2"),
                var_table,
                sensitivity_div,
            ], md=5),
            dbc.Col(hist_div, md=7),
        ], className="mt-3"),
    ])


@app.callback(
    Output("cb-probs-table-container", "children"),
    Input("cb-futures-source", "value")
)
def update_cb_probs_table(source):
    probs = rate_decision_engine.calculate_meeting_probabilities(rate_source=source)
    
    if probs.empty:
        return dbc.Alert(
            f"No complete governed {source} futures path or meetings are available "
            "from the unified DAO.",
            color="warning",
        )
        
    prob_table = dash_table.DataTable(
        data=probs.to_dict('records'),
        columns=[
            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} 
            if probs[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
            for i in probs.columns
        ],
        style_header={'backgroundColor': '#222222', 'color': 'white'}, 
        style_cell={'backgroundColor': '#111111', 'color': 'white'}
    )
    return prob_table


@app.callback(
    Output("cb-dots-chart-container", "children"),
    Input("rates-tabs", "active_tab")
)
def update_cb_dots_chart(active_tab):
    if active_tab != "tab-cb":
        return dash.no_update
        
    dots = rate_decision_engine.get_fomc_dot_plot()
    
    if dots.empty or "Year" not in dots.columns or not dots[["Median", "High", "Low"]].notna().any().any():
        return dbc.Alert(
            "No complete governed FOMC dot-plot inputs are available from "
            "the unified DAO.",
            color="warning",
        )
        
    fig = go.Figure()
    for col_name in ["Median", "High", "Low"]:
        fig.add_trace(go.Scatter(x=dots["Year"], y=dots[col_name], mode='lines+markers', name=col_name))
    fig.update_layout(title="FOMC Dot Plot Projections", height=300, template="plotly_dark", plot_bgcolor='rgba(0,0,0,0)', paper_bgcolor='rgba(0,0,0,0)')
    
    return dcc.Graph(figure=fig)


@app.callback(
    Output("cb-meetings-table-container", "children"),
    Input("rates-tabs", "active_tab")
)
def update_cb_meetings_table(active_tab):
    if active_tab != "tab-cb":
        return dash.no_update
        
    meetings = rate_decision_engine.get_cb_meeting_dates()
    
    if meetings.empty:
        return dbc.Alert(
            "No upcoming Central Bank meeting dates found via unified DAO.",
            color="info",
        )
        
    if "event_date" in meetings.columns:
        meetings["event_date"] = pd.to_datetime(meetings["event_date"]).dt.strftime("%Y-%m-%d")
        
    meetings_table = dash_table.DataTable(
        data=meetings.to_dict('records'),
        columns=[{"name": i, "id": i} for i in meetings.columns],
        style_header={'backgroundColor': '#222222', 'color': 'white'},
        style_cell={'backgroundColor': '#111111', 'color': 'white'}
    )
    return meetings_table

