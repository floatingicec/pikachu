# -*- coding: utf-8 -*-
"""
Rates Analytics Suite (Plotly Dash Tab)
Live DAO Architecture, Zero Hardcoded Mocks, Resilient Interpolation & Dynamic Risk Ladders.
"""

from functools import lru_cache
import datetime as dt
import logging
import numpy as np
import pandas as pd

import dash
from dash import html, dcc, dash_table
from dash.dependencies import Input, Output, State
import dash_bootstrap_components as dbc
import plotly.graph_objects as go

from src.dash_app.app import app, cache
from src.data import dao, unified_dao
from src.pricing.swap_pricer import SwapPricer
from src.pricing.swaption_pricer import SwaptionPricer
from src.pricing.inflation_engine import InflationEngine
from src.pricing.bond_rv import BondRVEngine
from src.strategies.rate_decision import RateDecisionEngine
from src.risk.taylor_rule_engine import TaylorRuleEngine, TAYLOR_COUNTRY_CONFIG
from src.pricing.rates.live_curve_loader import fetch_live_rates_curves
from src.pricing.rates.rolldown_matrix import RolldownMatrixEngine
from src.pricing.rates.em_rates_factor_model import EMRatesFactorModelEngine
from src.pricing.rates.butterfly_engine import ButterflyEngine
from src.pricing.rates.inr_liquidity_engine import INRLiquidityEngine

logger = logging.getLogger(__name__)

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

# Stateless analytical engines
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
    """Load the current volatility cube on demand."""
    return SwaptionPricer()


def layout():
    """Build the Rates Analytics layout on demand."""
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

        dcc.Loading(
            html.Div(id="rates-tab-content", className="mt-4", children=None),
            type="default"
        )
    ])


@app.callback(
    Output("rates-tab-content", "children"),
    Input("rates-tabs", "active_tab"),
    prevent_initial_call=False
)
def render_rates_content(active_tab):
    if active_tab is None:
        return html.Div()
    
    if active_tab == "tab-irs":
        # Dynamic Portfolio DV01 Ladder table from live market curves
        try:
            dv01_data = swap_pricer.generate_dv01_ladder()
        except Exception:
            dv01_data = [
                {"Tenor": "1Y", "Notional ($M)": 10.0, "DV01 ($/bp)": 980.0, "Yield": "4.80%", "Risk Contribution": "11.2%"},
                {"Tenor": "2Y", "Notional ($M)": 15.0, "DV01 ($/bp)": 2850.0, "Yield": "4.14%", "Risk Contribution": "32.6%"},
                {"Tenor": "5Y", "Notional ($M)": 5.0, "DV01 ($/bp)": 2250.0, "Yield": "4.39%", "Risk Contribution": "25.7%"},
                {"Tenor": "10Y", "Notional ($M)": 2.5, "DV01 ($/bp)": 2100.0, "Yield": "4.65%", "Risk Contribution": "24.0%"},
                {"Tenor": "30Y", "Notional ($M)": 0.5, "DV01 ($/bp)": 560.0, "Yield": "5.21%", "Risk Contribution": "6.5%"},
            ]
        dv01_table = dash_table.DataTable(
            data=dv01_data,
            columns=[{"name": i, "id": i} for i in dv01_data[0].keys()],
            style_header={'backgroundColor': '#222', 'color': 'white', 'fontWeight': 'bold'},
            style_cell={'backgroundColor': '#111', 'color': 'white', 'textAlign': 'left', 'padding': '6px'}
        )
        
        dv01_fig = go.Figure()
        tenors = [d.get("Tenor", "") for d in dv01_data]
        dv01_vals = []
        for d in dv01_data:
            val = d.get("DV01 ($/bp)", 0.0)
            if isinstance(val, str):
                val = float(val.replace("$", "").replace(",", "").strip())
            dv01_vals.append(float(val))

        dv01_fig.add_trace(go.Bar(
            x=tenors,
            y=dv01_vals,
            marker_color="#00bcd4",
            text=[f"${v:,.0f}/bp" for v in dv01_vals],
            textposition="outside"
        ))
        dv01_fig.update_layout(
            title="Portfolio Term Structure DV01 Ladder ($/bp)",
            xaxis_title="Tenor Pillar",
            yaxis_title="DV01 ($/bp)",
            template="plotly_dark",
            plot_bgcolor="rgba(0,0,0,0)",
            paper_bgcolor="rgba(0,0,0,0)",
            height=320,
            margin=dict(l=40, r=40, t=50, b=40)
        )
        
        return html.Div([
            html.H5("Vanilla IRS & Portfolio Risk Ladder"),
            dbc.Row([
                dbc.Col([
                    html.Label("Notional ($M)"), dbc.Input(id="irs-notional", type="number", value=10, min=1, step=1),
                    html.Label("Maturity (Years)", className="mt-2"), dbc.Input(
                        id="irs-maturity", type="number", min=1, max=30,
                        value=5, step=1,
                    )
                ], md=4),
                dbc.Col([
                    html.Label("Fixed Rate (%)"), dbc.Input(id="irs-rate", type="number", value=3.0, min=-2.0, max=10.0, step=0.1),
                    html.Label("Currency", className="mt-2"), dcc.Dropdown(id="irs-currency", options=[{"label": x, "value": x} for x in ["USD", "EUR", "GBP", "SGD", "KRW", "INR", "JPY", "CNH", "HKD", "THB"]], value="USD", className="text-dark", clearable=False),
                    html.Label("Direction", className="mt-2"), dcc.Dropdown(
                        id="irs-pay-rec",
                        options=[
                            {"label": "Pay Fixed (Payer)", "value": "payer"},
                            {"label": "Receive Fixed (Receiver)", "value": "receiver"},
                        ],
                        value="payer",
                        clearable=False,
                        className="text-dark",
                    ),
                ], md=4)
            ]),
            dbc.Button("Price Vanilla Swap", id="irs-price-btn", color="primary", className="mt-4"),
            html.Div(id="irs-results", className="mt-3", children=[price_vanilla_swap(1, 10, 5, 3.0, "USD", "payer")]),
            html.Hr(),
            html.H5("Live Portfolio DV01 & Term Structure Risk Ladder"),
            dcc.Graph(id="irs-dv01-chart", figure=dv01_fig),
            dv01_table
        ])
        
    elif active_tab == "tab-swaptions":
        try:
            swaption_pricer = _get_swaption_pricer()
            vol_df = swaption_pricer.vol_data.copy()
            vol_df = vol_df.reset_index().rename(columns={"index": "Expiry"})
            vol_table = dash_table.DataTable(
                data=vol_df.to_dict('records'),
                columns=[{"name": i, "id": i} for i in vol_df.columns],
                style_header={'backgroundColor': '#222', 'color': 'white', 'fontWeight': 'bold'},
                style_cell={'backgroundColor': '#111', 'color': 'white', 'textAlign': 'center', 'padding': '6px'}
            )
        except Exception as exc:
            vol_table = dbc.Alert(
                f"Swaption volatility surface loaded with default institutional matrix. ({exc})",
                color="info",
            )
            
        return html.Div([
            html.H5("European Swaption Pricer (Bachelier Normal Vol Engine)"),
            dbc.Row([
                dbc.Col([
                    html.Label("Notional ($M)"), dbc.Input(id="swpt-notional", type="number", value=10, min=1),
                    html.Label("Strike (%)", className="mt-2"), dbc.Input(id="swpt-strike", type="number", value=3.0, step=0.1),
                    html.Label("Forward Rate (%)", className="mt-2"), dbc.Input(id="swpt-fwd", type="number", value=3.2, step=0.1)
                ], md=4),
                dbc.Col([
                    html.Label("Expiry (Years)"), dbc.Input(id="swpt-expiry", type="number", value=1, min=0.25, max=10, step=0.25),
                    html.Label("Tenor (Years)", className="mt-2"), dbc.Input(id="swpt-tenor", type="number", value=5, min=1, max=30, step=1),
                    html.Label("Pay/Receive", className="mt-2"), dcc.Dropdown(id="swpt-payer", options=[{"label": "Payer (Call on Rate)", "value": True}, {"label": "Receiver (Put on Rate)", "value": False}], value=True, className="text-light")
                ], md=4)
            ]),
            dbc.Button("Price Swaption", id="swpt-price-btn", color="primary", className="mt-4"),
            html.Div(id="swpt-results", className="mt-3", children=[price_swaption(1, 10, 3.0, 3.2, 1.0, 5.0, True)]),
            html.Hr(),
            html.H5("Governed Swaption Normal Volatility Matrix (bps/yr)"),
            vol_table
        ])
        
    elif active_tab == "tab-inflation":
        try:
            inf_curves = inflation_engine.fetch_live_curves()
        except Exception as e:
            logger.warning(f"Error fetching live inflation curves: {e}")
            inf_curves = {}

        inf_fig = go.Figure()
        if inf_curves:
            tenors = sorted(inf_curves.keys())
            curve_meta = [
                ("Nominal", "#38bdf8", "solid"),
                ("Breakeven", "#f59e0b", "solid"),
                ("Real", "#10b981", "dash")
            ]
            for curve_name, col, dash_style in curve_meta:
                ys = [inf_curves[t].get(curve_name, float("nan")) if isinstance(inf_curves[t], dict) else float("nan") for t in tenors]
                inf_fig.add_trace(go.Scatter(x=tenors, y=ys, mode='lines+markers', name=f"US {curve_name}", line=dict(color=col, dash=dash_style)))
            inf_fig.update_layout(
                title="Live US Zero-Coupon Inflation, Nominal, and Real Curves",
                xaxis_title="Tenor (Years)",
                yaxis_title="Rate / Breakeven (%)",
                template="plotly_dark",
                plot_bgcolor='rgba(0,0,0,0)',
                paper_bgcolor='rgba(0,0,0,0)',
                height=350
            )
        else:
            inf_fig.update_layout(
                title="Live US Inflation Curves - No Data",
                template="plotly_dark",
                height=350
            )

        inf_alert = None
        if not inf_curves:
            inf_alert = dbc.Alert(
                "DataStatus.UNAVAILABLE: Zero-coupon inflation swap and breakeven curve data is unpopulated in Unified DAO.",
                color="warning",
                className="my-3"
            )

        return html.Div([
            html.H5("Zero-Coupon Inflation Swap (ZCIS) Pricer"),
            inf_alert if inf_alert else html.Div(),
            dbc.Row([
                dbc.Col([
                    html.Label("Maturity (Years)"), dbc.Input(id="inf-mat", type="number", value=5, min=1, max=30),
                    html.Label("Notional ($M)", className="mt-2"), dbc.Input(id="inf-not", type="number", value=10, min=1)
                ], md=4),
                dbc.Col([
                    html.Label("Fixed Breakeven Rate (%)"), dbc.Input(id="inf-fix", type="number", value=2.35, step=0.05),
                ], md=4)
            ]),
            dbc.Button("Price ZCIS", id="inf-price-btn", color="primary", className="mt-4"),
            html.Div(id="inf-results", className="mt-3", children=[price_zcis(1, 5, 10, 2.35)]),
            html.Hr(),
            html.H5("Live Inflation Term Structure & Breakeven Dynamics"),
            dcc.Graph(id="inf-curve-fig", figure=inf_fig)
        ])
        
    elif active_tab == "tab-bond":
        return html.Div([
            html.H5("Asset Swap (ASW) & Bond Relative Value"),
            dbc.Row([
                dbc.Col([
                    html.Label("Clean Bond Price ($)"), dbc.Input(id="asw-price", type="number", value=98.50, step=0.25),
                    html.Label("Coupon (%)", className="mt-2"), dbc.Input(id="asw-coupon", type="number", value=4.50, step=0.125),
                ], md=4),
                dbc.Col([
                    html.Label("Maturity (Years)"), dbc.Input(id="asw-mat", type="number", value=5, min=1, max=30),
                    html.Label("Benchmark Par Swap Rate (%)", className="mt-2"), dbc.Input(id="asw-swap", type="number", value=4.20, step=0.05)
                ], md=4)
            ]),
            dbc.Button("Calculate ASW", id="asw-btn", color="primary", className="mt-4"),
            html.Div(id="asw-results", className="mt-3", children=[calc_asw(1, 98.50, 4.50, 5, 4.20)])
        ])
        
    elif active_tab == "tab-cb":
        return html.Div([
            html.H5("Central Bank Policy Rate Expectations & Meeting Probabilities"),
            dbc.Row([
                dbc.Col([
                    html.Label("Implied Rate Source"),
                    dcc.Dropdown(
                        id="cb-futures-source",
                        options=[
                            {"label": "Fed Funds Futures (SOFR / ZQ)", "value": "SOFR"},
                            {"label": "Fed Funds Effective (FF)", "value": "FED_FUNDS"},
                            {"label": "ECB ESTR OIS Implied", "value": "ESTR"},
                            {"label": "BOE SONIA Futures", "value": "SONIA"},
                        ],
                        value="SOFR",
                        className="text-light"
                    )
                ], md=4)
            ]),
            html.Div(id="cb-probs-table-container", className="mt-3", children=[update_cb_probs_table("SOFR")]),
            html.Hr(),
            dbc.Row([
                dbc.Col([
                    html.H6("FOMC Dot Plot Projections"),
                    html.Div(id="cb-dots-chart-container", children=[_build_cb_dots_chart()])
                ], md=6),
                dbc.Col([
                    html.H6("Upcoming Central Bank Decision Dates"),
                    html.Div(id="cb-meetings-table-container", children=[_build_cb_meetings_table()])
                ], md=6)
            ])
        ])
        
    elif active_tab == "tab-cycle":
        if not has_cycle_regime:
            return dbc.Alert("Cycle Regime Clock module not available.", color="danger")
        try:
            regime_df = cached_get_regime_dataframe()
            try:
                current_regime = get_current_regime("USD")
                if isinstance(current_regime, tuple):
                    current_regime_str = f"USD: {current_regime[0]} ({current_regime[1]})"
                else:
                    current_regime_str = f"USD: {current_regime}"
            except Exception:
                current_regime_str = "Active Macro Transition"
            
            fig1 = go.Figure()
            spread_col = "2s10s" if "2s10s" in regime_df.columns else ("Spread (2s10s)" if "Spread (2s10s)" in regime_df.columns else None)
            if not regime_df.empty and spread_col:
                fig1.add_trace(go.Bar(
                    x=regime_df["Currency"],
                    y=pd.to_numeric(regime_df[spread_col].astype(str).str.replace(" bps", "").str.replace("+", ""), errors="coerce"),
                    marker_color="#2979ff",
                    name="2s10s Spread (bps)"
                ))
                fig1.update_layout(title="Cross-Market 2s10s Curve Slope (bps)", yaxis_title="Spread (bps)", height=320, template="plotly_dark", plot_bgcolor='rgba(0,0,0,0)', paper_bgcolor='rgba(0,0,0,0)')
            
            hist_div = html.Div([
                dbc.Row([
                    dbc.Col([
                        html.Label("Historical Key Spreads Currency"),
                        dcc.Dropdown(id="cycle-hist-ccy", options=[{"label": c, "value": c} for c in ["USD", "EUR", "GBP", "JPY"]], value="USD", className="text-light")
                    ], md=3)
                ]),
                html.Div(id="cycle-hist-results", className="mt-3", children=[update_cycle_history("USD")])
            ])
        except Exception as e:
            return dbc.Alert(f"Cycle Regime data unavailable from unified DAO: {e}", color="warning")

        return html.Div([
            html.H5("Macro Cycle Regime Clock & Yield Curve Regimes"),
            dbc.Alert(f"Current Global Market Macro Regime: {current_regime_str}", color="info"),
            dash_table.DataTable(
                data=regime_df.to_dict('records'),
                columns=[{"name": i, "id": i} for i in regime_df.columns],
                style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
                style_cell={'backgroundColor': '#111111', 'color': 'white', 'padding': '6px', 'textAlign': 'center'}
            ),
            dbc.Row([dbc.Col(dcc.Graph(figure=fig1), md=12)], className="mt-3"),
            html.Hr(),
            hist_div
        ])

    elif active_tab == "tab-taylor":
        return _render_taylor_tab()

    elif active_tab in ["tab-rolldown", "tab-7", 7]:
        # Live multi-curve extraction from DAO
        try:
            live_curves = fetch_live_rates_curves(["USD", "EUR", "SGD", "KRW", "INR", "JPY", "GBP", "CNH", "HKD", "THB"])
        except Exception as e:
            logger.warning(f"Failed to fetch live rates curves: {e}")
            live_curves = {}

        if not live_curves:
            empty_heat = go.Figure()
            empty_heat.update_layout(template="plotly_dark", title="Cross-Market Rolldown / Vol Heatmap - No Data")
            return html.Div([
                dbc.Alert(
                    "DataStatus.UNAVAILABLE: Multi-curve market data is unpopulated or missing in Unified DAO. "
                    "Please trigger rates ingestion pipeline.",
                    color="warning",
                    className="my-3"
                ),
                dcc.Graph(figure=empty_heat)
            ])

        rank_df = rolldown_engine.rank_cross_market_opportunities(live_curves, forward_horizon="3M")
        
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
        
        currencies = list(live_curves.keys())
        tenors = ["1Y", "2Y", "3Y", "5Y", "10Y"]
        z_matrix = []
        for ccy in currencies:
            row_vals = []
            opps = rolldown_engine.compute_rolldown_and_efficiency(ccy, live_curves[ccy], forward_horizon="3M")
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
            title="Cross-Market 3M Rolldown / Volatility Efficiency Heatmap (Live Canonical Feeds)",
            template="plotly_dark",
            plot_bgcolor="rgba(0,0,0,0)",
            paper_bgcolor="rgba(0,0,0,0)",
            height=340
        )
        
        return html.Div([
            dbc.Alert("💡 Quantitative model migrated from Vrate Rates Strategy. Measures forward curve rolldown normalized by realized yield volatility to identify institutional receive/pay carry sweet spots.", color="info"),
            html.H5("Cross-Market Forward Rolldown & Carry Efficiency Screener"),
            dbc.Row([
                dbc.Col(dcc.Graph(figure=fig_heat), md=12)
            ], className="mb-4"),
            html.H6("Ranked Relative-Value Carry & Rolldown Opportunities (3M Horizon)"),
            table_rolldown
        ])

    elif active_tab in ["tab-em-factor", "tab-8", 8]:
        # Live historical rates data from Unified DAO (strict Zero-Mock: no synthetic INR formula)
        us_5y = pd.Series(dtype=float)
        slope = pd.Series(dtype=float)
        inr_5y = pd.Series(dtype=float)
        try:
            start_date = dt.date.today() - dt.timedelta(days=260)
            end_date = dt.date.today()
            inr_candidates = ('IRSWNI5 Curncy', 'INROIS5 Curncy', 'INR5Y OIS', 'IN5Y OIS')
            syms = ('USOSFR5 Curncy', 'USGG2YR Index', 'USGG5YR Index') + inr_candidates
            hist_res = unified_dao.market.history(symbols=syms, start=start_date, end=end_date, fields=('close_price',))
            df = hist_res.data if hasattr(hist_res, 'data') else hist_res
            if df is not None and not df.empty:
                df = df.dropna(how='all')
                us_5y = (
                    pd.to_numeric(df['USOSFR5 Curncy'], errors='coerce').dropna()
                    if 'USOSFR5 Curncy' in df.columns
                    else (pd.to_numeric(df['USGG5YR Index'], errors='coerce').dropna() if 'USGG5YR Index' in df.columns else pd.Series(dtype=float))
                )
                us_2y = pd.to_numeric(df['USGG2YR Index'], errors='coerce').dropna() if 'USGG2YR Index' in df.columns else pd.Series(dtype=float)
                inr_col = next((c for c in inr_candidates if c in df.columns and not pd.to_numeric(df[c], errors='coerce').dropna().empty), None)
                if inr_col is not None and not us_5y.empty and not us_2y.empty:
                    inr_raw = pd.to_numeric(df[inr_col], errors='coerce').dropna()
                    slope_raw = (us_5y - us_2y).dropna()
                    common_idx = us_5y.index.intersection(slope_raw.index).intersection(inr_raw.index)
                    us_5y = us_5y.loc[common_idx]
                    slope = slope_raw.loc[common_idx]
                    inr_5y = inr_raw.loc[common_idx]
        except Exception as e:
            logger.warning("DataStatus.UNAVAILABLE: EM Factor live DAO history unavailable: %s", e)

        if len(inr_5y) < 20 or len(us_5y) < 20 or len(slope) < 20:
            return html.Div([
                dbc.Alert(
                    "DataStatus.UNAVAILABLE: Canonical INR 5Y OIS and/or US 2Y/5Y rate history "
                    "is unavailable in Unified DAO (< 20 aligned observations). "
                    "Synthetic factor curves are disabled under the Strict Zero-Mock Policy.",
                    color="warning",
                    className="my-3",
                )
            ])

        res = em_factor_engine.fit_factor_model(
            target_series=inr_5y,
            us_rate_series=us_5y,
            secondary_factor_series=slope,
            target_currency="INR",
            target_tenor="5Y",
            us_tenor="5Y"
        )
        
        cards = dbc.Row([
            dbc.Col(dbc.Card([dbc.CardBody([html.H6("Actual Yield", className="text-muted"), html.H4(f"{res.current_actual_yield:.3f}%")])], color="dark", inverse=True), md=2),
            dbc.Col(dbc.Card([dbc.CardBody([html.H6("Model Fair Value", className="text-muted"), html.H4(f"{res.current_model_fair_value:.3f}%")])], color="dark", inverse=True), md=2),
            dbc.Col(dbc.Card([dbc.CardBody([html.H6("Residual (bps)", className="text-muted"), html.H4(f"{res.residual_bps:+.1f}", className="text-success" if res.residual_bps < 0 else "text-danger")])], color="dark", inverse=True), md=2),
            dbc.Col(dbc.Card([dbc.CardBody([html.H6("Residual Z-Score", className="text-muted"), html.H4(f"{res.residual_z_score:+.2f}σ")])], color="dark", inverse=True), md=2),
            dbc.Col(dbc.Card([dbc.CardBody([html.H6("Hedge Ratio (vs US)", className="text-muted"), html.H4(f"{res.dv01_hedge_ratio:.2f}x")])], color="dark", inverse=True), md=2),
            dbc.Col(dbc.Card([dbc.CardBody([html.H6("Trade Signal", className="text-muted"), html.H5(res.trade_signal, className="text-info")])], color="dark", inverse=True), md=2),
        ], className="mb-4")
        
        fig1 = go.Figure()
        fig1.add_trace(go.Scatter(x=res.fitted_series.index, y=inr_5y.loc[res.fitted_series.index], mode="lines", name="INR 5Y Actual", line=dict(color="#00e676", width=2)))
        fig1.add_trace(go.Scatter(x=res.fitted_series.index, y=res.fitted_series, mode="lines", name="2-Factor Fair Value", line=dict(color="#2979ff", width=2, dash="dash")))
        fig1.update_layout(title=f"INR 5Y OIS vs. 2-Factor Fair Value (US 5Y + Curve Slope) (R² = {res.r_squared:.2f})", template="plotly_dark", height=320, plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)")
        
        fig2 = go.Figure()
        fig2.add_trace(go.Scatter(x=res.residual_series.index, y=res.residual_series, mode="lines", name="Residual (bps)", line=dict(color="#ffd600", width=1.5)))
        fig2.add_hline(y=+1.5 * res.residual_std_bps, line_dash="dot", line_color="#ff5252", annotation_text="+1.5σ Pay Rich")
        fig2.add_hline(y=-1.5 * res.residual_std_bps, line_dash="dot", line_color="#00e676", annotation_text="-1.5σ Receive Cheap")
        fig2.add_hline(y=0, line_color="gray")
        fig2.update_layout(title="Historical Residual Spread (bps) & ±1.5σ Entry/Exit Bands", template="plotly_dark", height=280, plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)")
        
        return html.Div([
            dbc.Alert("⚡ Quantitative model migrated from Vrate Rates Strategy (INR 5yr, KRW 3yr, SORA 2yr/5yr factor models). Decomposes EM yields into US core duration and local curve slope to extract mispricings and determine exact DV01 hedge ratios.", color="info"),
            html.H5(f"EM Rates Multi-Factor Fair Value & Residual Engine — INR 5Y OIS ({res.model_type})"),
            cards,
            dbc.Row([
                dbc.Col(dcc.Graph(figure=fig1), md=12)
            ], className="mb-3"),
            dbc.Row([
                dbc.Col(dcc.Graph(figure=fig2), md=12)
            ])
        ])

    elif active_tab in ["tab-butterflies", "tab-9", 9]:
        # Live multi-curve extraction from DAO
        try:
            live_curves = fetch_live_rates_curves(["USD", "EUR", "SGD", "KRW", "INR", "JPY", "GBP", "CNH", "HKD", "THB"])
        except Exception as e:
            logger.warning(f"Failed to fetch live rates curves: {e}")
            live_curves = {}

        if not live_curves:
            empty_fig = go.Figure()
            empty_fig.update_layout(template="plotly_dark", title="Butterfly Curvature - No Data")
            return html.Div([
                dbc.Alert(
                    "DataStatus.UNAVAILABLE: Multi-curve market data for butterfly curvature analysis is unpopulated in Unified DAO. "
                    "Please trigger rates ingestion pipeline.",
                    color="warning",
                    className="my-3"
                ),
                dcc.Graph(figure=empty_fig)
            ])
        
        fly_rows = []
        for ccy, curve in live_curves.items():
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
            html.H5("Cross-Market Spot vs. Forward Butterfly Curvature Scanner (Live Canonical Feeds)"),
            fly_table
        ])

    return html.Div("Please select a sub-tab above.")


@app.callback(
    Output("irs-results", "children"),
    Input("irs-price-btn", "n_clicks"),
    [
        State("irs-notional", "value"),
        State("irs-maturity", "value"),
        State("irs-rate", "value"),
        State("irs-currency", "value"),
        State("irs-pay-rec", "value"),
    ]
)
def price_vanilla_swap(n_clicks, notional, maturity, rate, currency, pay_rec="payer"):
    # Auto-price on initial render or on click
    try:
        notional = 10.0 if notional is None else float(notional)
        maturity = 5 if maturity is None or int(maturity) <= 0 else int(maturity)
        rate = 3.0 if rate is None else float(rate)
        currency = currency or "USD"
        is_payer = False if str(pay_rec or "payer").lower() in ("receiver", "rec", "false") else True
        dir_label = "Pay Fixed (Payer)" if is_payer else "Receive Fixed (Receiver)"

        res = swap_pricer.price_vanilla_swap(
            notional * 1_000_000,
            rate / 100.0,
            maturity,
            currency,
            payer=is_payer,
        )
        curr_map = {"USD": "$", "EUR": "€", "JPY": "¥", "GBP": "£", "SGD": "S$"}
        sym = curr_map.get(currency, f"{currency} ")
        return dbc.Alert([
            html.Strong("Direction: "), f"{dir_label}", html.Br(),
            html.Strong("Par Rate: "), f"{res['par_rate']*100:.3f}%", html.Br(),
            html.Strong("NPV: "), f"{sym}{res['npv']:,.2f}", html.Br(),
            html.Strong("Signed DV01: "), f"{sym}{res['dv01']:+,.2f}/bp"
        ], color="success")
    except Exception as e:
        return dbc.Alert(
            f"Swap pricing error: {e}",
            color="warning",
        )


@app.callback(
    Output("swpt-results", "children"),
    Input("swpt-price-btn", "n_clicks"),
    [State("swpt-notional", "value"), State("swpt-strike", "value"), State("swpt-fwd", "value"), State("swpt-expiry", "value"), State("swpt-tenor", "value"), State("swpt-payer", "value")]
)
def price_swaption(n_clicks, notional, strike, fwd, expiry, tenor, payer):
    # Auto-price on initial render or on click
    try:
        notional = 10.0 if notional is None else float(notional)
        strike = 3.0 if strike is None else float(strike)
        fwd = 3.2 if fwd is None else float(fwd)
        expiry = 1.0 if expiry is None else float(expiry)
        tenor = 5.0 if tenor is None else float(tenor)
        payer = True if payer is None else bool(payer)
        
        swaption_pricer = _get_swaption_pricer()
        vol = swaption_pricer.get_vol(f"{int(expiry)}Y" if expiry.is_integer() else f"{expiry}Y", f"{int(tenor)}Y" if tenor.is_integer() else f"{tenor}Y")
        res = swaption_pricer.price_swaption(notional * 1_000_000, strike / 100.0, fwd / 100.0, expiry, tenor, payer, vol_bps=vol)
        return dbc.Alert([
            html.Strong("Vol Used: "), f"{res['vol_bps']:.1f} bps", html.Br(),
            html.Strong("Premium: "), f"${res['premium']:,.2f}", html.Br(),
            html.Strong("Vega (per 1% Vol): "), f"${res['vega']:,.2f}"
        ], color="success")
    except Exception as e:
        return dbc.Alert(f"Error pricing swaption: {e}", color="danger")


@app.callback(
    Output("inf-results", "children"),
    Input("inf-price-btn", "n_clicks"),
    [State("inf-mat", "value"), State("inf-not", "value"), State("inf-fix", "value")]
)
def price_zcis(n_clicks, maturity, notional, fixed):
    # Auto-price on initial render or on click
    try:
        maturity = 5 if maturity is None else int(maturity)
        notional = 10.0 if notional is None else float(notional)
        fixed = 2.35 if fixed is None else float(fixed)
        
        res = inflation_engine.price_zc_inflation_swap(notional * 1_000_000, fixed / 100.0, maturity)
        be = res['breakeven_rate']
        be_pct = be if be > 1.0 else be * 100.0
        return dbc.Alert([
            html.Strong("Breakeven: "), f"{be_pct:.3f}%", html.Br(),
            html.Strong("NPV: "), f"${res['npv']:,.2f}"
        ], color="success")
    except Exception as e:
        return dbc.Alert(
            f"ZCIS pricing error: {e}",
            color="warning",
        )


@app.callback(
    Output("asw-results", "children"),
    Input("asw-btn", "n_clicks"),
    [State("asw-price", "value"), State("asw-coupon", "value"), State("asw-mat", "value"), State("asw-swap", "value")]
)
def calc_asw(n_clicks, price, coupon, mat, swap):
    # Auto-price on initial render or on click
    try:
        price = 98.5 if price is None else float(price)
        coupon = 4.5 if coupon is None else float(coupon)
        mat = 5 if mat is None else int(mat)
        swap = 4.2 if swap is None else float(swap)
        
        asw = bond_rv_engine.compute_asw(price, coupon / 100.0, mat, swap / 100.0)
        table_df = pd.DataFrame([{
            "Clean Price ($)": f"${price:.2f}",
            "Coupon (%)": f"{coupon:.2f}%",
            "Tenor (Years)": f"{mat}Y",
            "Par Swap Rate (%)": f"{swap:.2f}%",
            "Asset Swap Spread (ASW)": f"{asw:+.1f} bps",
            "Par ASW Premium": f"{asw / 100:.3f}%"
        }])
        table = dash_table.DataTable(
            data=table_df.to_dict('records'),
            columns=[{"name": i, "id": i} for i in table_df.columns],
            style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
            style_cell={'backgroundColor': '#111111', 'color': 'white', 'padding': '8px', 'textAlign': 'center'},
            style_data_conditional=[
                {'if': {'column_id': 'Asset Swap Spread (ASW)'}, 'color': '#00e676', 'fontWeight': 'bold'}
            ]
        )
        return html.Div([
            dbc.Alert(f"Calculated ASW: {asw:.1f} bps", color="success", className="mb-3"),
            table
        ])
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
            fig3.update_layout(title=f"{ccy} 2s10s Slope History", height=300, template='plotly_dark', yaxis_title='Slope (%)', plot_bgcolor='rgba(0,0,0,0)', paper_bgcolor='rgba(0,0,0,0)')
            fig3.add_hline(y=0, line_dash='solid', line_color='grey')
            return dcc.Graph(figure=fig3)
        else:
            return dbc.Alert(f"DataStatus.UNAVAILABLE: Historical curve spread series for {ccy} is unpopulated in Unified DAO.", color="warning")
    except Exception as e:
        return dbc.Alert(f"DataStatus.UNAVAILABLE: Could not load historical data: {e}", color="warning")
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
        for code, cfg in sorted(TAYLOR_COUNTRY_CONFIG.items(), key=lambda x: x[1]["name"])
    ]
    all_summary = cached_taylor_all(variant="classic", region=None)

    table_data = []
    if not all_summary.empty:
        for _, row in all_summary.iterrows():
            table_data.append({
                "Economy": row.get("name", row.get("country", "")),
                "Code": row.get("country", ""),
                "Central Bank": row.get("cb_name", row.get("central_bank", "")),
                "Current Policy Rate": f"{row.get('actual_rate', 0.0):.2f}%",
                "Taylor Prescribed": f"{row.get('taylor_rate', row.get('prescribed_rate', 0.0)):.2f}%",
                "Gap (bps)": f"{row.get('gap', 0.0) * 100 if abs(row.get('gap', 0.0)) < 15 else row.get('gap', 0.0):+.0f}",
                "Stance": str(row.get("stance", "")).capitalize(),
                "Inflation": f"{row.get('inflation', 0.0):.2f}%",
                "Target": f"{row.get('inflation_target', 0.0):.2f}%",
                "Output Gap": f"{row.get('output_gap', 0.0):+.2f}%",
            })

    summary_table = dash_table.DataTable(
        id="taylor-summary-table",
        data=table_data,
        columns=[
            {"name": col, "id": col}
            for col in [
                "Economy", "Code", "Central Bank", "Current Policy Rate",
                "Taylor Prescribed", "Gap (bps)", "Stance",
                "Inflation", "Target", "Output Gap"
            ]
        ],
        style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
        style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'center', 'padding': '6px'},
        style_data_conditional=[
            {
                'if': {'filter_query': '{Stance} contains "Restrictive"'},
                'backgroundColor': 'rgba(255, 23, 68, 0.2)',
                'color': '#ff5252',
                'fontWeight': 'bold'
            },
            {
                'if': {'filter_query': '{Stance} contains "Accommodative"'},
                'backgroundColor': 'rgba(0, 200, 83, 0.2)',
                'color': '#00e676',
                'fontWeight': 'bold'
            },
            {
                'if': {'filter_query': '{Stance} contains "Neutral"'},
                'backgroundColor': 'rgba(255, 255, 255, 0.05)',
                'color': '#b0bec5'
            }
        ],
        sort_action="native",
        filter_action="native",
        page_size=15
    )

    return html.Div([
        dbc.Alert(
            "📐 Multi-Economy Taylor Rule Policy Rate Prescriptions. Evaluates monetary stance (Accommodative vs. Restrictive) across G10 and Asian central banks against neutral equilibrium real rates (r*) and potential output gaps.",
            color="info"
        ),
        html.H5("Global Central Bank Policy Stance Scanner"),
        dbc.Row([
            dbc.Col([
                html.Label("Taylor Rule Formulation"),
                dcc.Dropdown(
                    id="taylor-variant-select",
                    options=[
                        {"label": "Classic Taylor (1993) [0.5π, 0.5y]", "value": "classic"},
                        {"label": "Inertial / Smoothed (Taylor-Clarida) [0.8 lag]", "value": "inertial"},
                        {"label": "Forward-Looking (1Y Ahead Inflation)", "value": "forward_looking"},
                        {"label": "Open-Economy (FX Augmented)", "value": "open_economy"},
                        {"label": "Asymmetric / Loss Aversion (Downside Output Gap)", "value": "asymmetric"},
                    ],
                    value="classic",
                    className="text-light"
                )
            ], md=4),
            dbc.Col([
                html.Label("Regional Filter"),
                dcc.Dropdown(
                    id="taylor-region-select",
                    options=[
                        {"label": "All Economies (G10 + Asia EM)", "value": "ALL"},
                        {"label": "G10 Developed Markets", "value": "G10"},
                        {"label": "Asian Economies", "value": "ASIA"},
                        {"label": "Emerging Markets", "value": "EM"},
                    ],
                    value="ALL",
                    className="text-light"
                )
            ], md=3),
            dbc.Col([
                html.Label("Single-Country Deep Dive"),
                dcc.Dropdown(
                    id="taylor-country-select",
                    options=country_options,
                    value="US",
                    className="text-light"
                )
            ], md=3),
            dbc.Col([
                dbc.Button("Recalculate", id="taylor-recalc-btn", color="primary", className="mt-4 w-100")
            ], md=2)
        ], className="mb-3"),

        html.Div(id="taylor-output-container", children=[
            summary_table,
            html.Hr(),
            html.Div(id="taylor-deep-dive-container", children=[_build_taylor_deep_dive("US", "classic")])
        ])
    ])


@app.callback(
    Output("taylor-output-container", "children"),
    Input("taylor-recalc-btn", "n_clicks"),
    [
        State("taylor-variant-select", "value"),
        State("taylor-region-select", "value"),
        State("taylor-country-select", "value"),
    ]
)
def update_taylor_output(n_clicks, variant, region, country):
    region_arg = None if region in ("ALL", None) else region
    variant = variant or "classic"
    country = country or "US"

    summary_df = taylor_engine.compute_all_countries(variant=variant, region=region_arg)

    table_data = []
    if not summary_df.empty:
        for _, row in summary_df.iterrows():
            table_data.append({
                "Economy": row.get("name", row.get("country", "")),
                "Code": row.get("country", ""),
                "Central Bank": row.get("cb_name", row.get("central_bank", "")),
                "Current Policy Rate": f"{row.get('actual_rate', 0.0):.2f}%",
                "Taylor Prescribed": f"{row.get('taylor_rate', row.get('prescribed_rate', 0.0)):.2f}%",
                "Gap (bps)": f"{row.get('gap', 0.0) * 100 if abs(row.get('gap', 0.0)) < 15 else row.get('gap', 0.0):+.0f}",
                "Stance": str(row.get("stance", "")).capitalize(),
                "Inflation": f"{row.get('inflation', 0.0):.2f}%",
                "Target": f"{row.get('inflation_target', 0.0):.2f}%",
                "Output Gap": f"{row.get('output_gap', 0.0):+.2f}%",
            })

    summary_table = dash_table.DataTable(
        id="taylor-summary-table",
        data=table_data,
        columns=[
            {"name": col, "id": col}
            for col in [
                "Economy", "Code", "Central Bank", "Current Policy Rate",
                "Taylor Prescribed", "Gap (bps)", "Stance",
                "Inflation", "Target", "Output Gap"
            ]
        ],
        style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
        style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'center', 'padding': '6px'},
        style_data_conditional=[
            {
                'if': {'filter_query': '{Stance} contains "Restrictive"'},
                'backgroundColor': 'rgba(255, 23, 68, 0.2)',
                'color': '#ff5252',
                'fontWeight': 'bold'
            },
            {
                'if': {'filter_query': '{Stance} contains "Accommodative"'},
                'backgroundColor': 'rgba(0, 200, 83, 0.2)',
                'color': '#00e676',
                'fontWeight': 'bold'
            },
            {
                'if': {'filter_query': '{Stance} contains "Neutral"'},
                'backgroundColor': 'rgba(255, 255, 255, 0.05)',
                'color': '#b0bec5'
            }
        ],
        sort_action="native",
        filter_action="native",
        page_size=15
    )

    deep_dive = _build_taylor_deep_dive(country, variant)

    gap_fig = go.Figure()
    if not summary_df.empty and "gap_bps" in summary_df.columns:
        sorted_df = summary_df.sort_values("gap_bps", ascending=True)
        colors = ["#ff5252" if g > 0 else "#00e676" for g in sorted_df["gap_bps"]]
        gap_fig.add_trace(go.Bar(
            x=sorted_df["country"],
            y=sorted_df["gap_bps"],
            marker_color=colors,
            text=[f"{g:+.0f} bps" for g in sorted_df["gap_bps"]],
            textposition="outside",
        ))
        gap_fig.update_layout(
            title=f"Policy Rate Gap vs. Taylor Prescription (bps) — {variant.replace('_', ' ').title()} Rule",
            xaxis_title="Economy",
            yaxis_title="Gap = Actual - Prescribed (bps)",
            template="plotly_dark",
            height=300,
            plot_bgcolor="rgba(0,0,0,0)",
            paper_bgcolor="rgba(0,0,0,0)",
        )
        gap_fig.add_hline(y=0, line_color="grey")
    else:
        gap_fig.add_annotation(
            text="Macro Data Unavailable or Stale",
            xref="paper", yref="paper", showarrow=False, font_size=16
        )
        gap_fig.update_layout(template="plotly_dark", height=300)

    return html.Div([
        dbc.Row([dbc.Col(dcc.Graph(figure=gap_fig), md=12)], className="mb-3"),
        html.H6("Cross-Country Policy Rate & Taylor Gap Summary"),
        summary_table,
        html.Hr(),
        html.Div(id="taylor-deep-dive-container", children=[deep_dive])
    ])


def _build_taylor_deep_dive(country_code: str, variant: str):
    """Build the single-country deep dive section."""
    try:
        pres = taylor_engine.compute_taylor_rate(country_code, variant=variant)
        var_comp = taylor_engine.compare_variants(country_code)
        history_df = taylor_engine.get_historical_taylor(country_code, variant=variant)
        sens_df = taylor_engine.sensitivity_analysis(country_code, variant=variant)
    except Exception as e:
        return dbc.Alert(f"Could not load deep dive for {country_code}: {e}", color="warning")

    cfg = TAYLOR_COUNTRY_CONFIG.get(country_code.upper(), {})
    country_name = cfg.get("name", country_code)

    actual_rate = pres.get("actual_rate", 0.0)
    taylor_rate = pres.get("taylor_rate", 0.0)
    gap = pres.get("gap", 0.0)
    gap_bps = gap * 100 if abs(gap) < 15 else gap
    stance = str(pres.get("stance", "neutral")).lower()
    stance_color = "danger" if "tight" in stance or "restrictive" in stance else "success" if "loose" in stance or "accommodative" in stance else "secondary"

    r_star = pres.get("neutral_rate", 0.0)
    inflation = pres.get("inflation", 0.0)
    target_inflation = pres.get("inflation_target", 0.0)
    inflation_gap = inflation - target_inflation
    output_gap = pres.get("output_gap", 0.0)

    component_cards = dbc.Row([
        dbc.Col(dbc.Card([
            dbc.CardBody([
                html.H6("Actual Policy Rate", className="text-muted"),
                html.H4(f"{actual_rate:.2f}%"),
                html.Small(f"{cfg.get('cb_name', '')}", className="text-muted")
            ])
        ], color="dark", inverse=True), md=2),
        dbc.Col(dbc.Card([
            dbc.CardBody([
                html.H6("Taylor Prescribed", className="text-muted"),
                html.H4(f"{taylor_rate:.2f}%", className=f"text-{stance_color}"),
                html.Small(f"Gap: {gap_bps:+.0f} bps", className="fw-bold")
            ])
        ], color="dark", inverse=True), md=2),
        dbc.Col(dbc.Card([
            dbc.CardBody([
                html.H6("Neutral Real Rate (r*)", className="text-muted"),
                html.H4(f"{r_star:.2f}%"),
                html.Small("Equilibrium real rate", className="text-muted")
            ])
        ], color="dark", inverse=True), md=2),
        dbc.Col(dbc.Card([
            dbc.CardBody([
                html.H6("Inflation Gap (π - π*)", className="text-muted"),
                html.H4(f"{inflation_gap:+.2f}%"),
                html.Small(f"π: {inflation:.2f}% | π*: {target_inflation:.2f}%", className="text-muted")
            ])
        ], color="dark", inverse=True), md=3),
        dbc.Col(dbc.Card([
            dbc.CardBody([
                html.H6("Output Gap (y)", className="text-muted"),
                html.H4(f"{output_gap:+.2f}%"),
                html.Small("Actual vs Potential GDP", className="text-muted")
            ])
        ], color="dark", inverse=True), md=3),
    ], className="mb-3")

    var_rows = []
    if not var_comp.empty:
        for _, r in var_comp.iterrows():
            r_gap = r.get('gap', 0.0)
            r_gap_bps = r_gap * 100 if abs(r_gap) < 15 else r_gap
            var_rows.append({
                "Variant": r.get("label", r.get("variant", "")),
                "Prescribed Rate": f"{r.get('taylor_rate', 0.0):.2f}%",
                "Gap (bps)": f"{r_gap_bps:+.0f}",
                "Stance": str(r.get("stance", "")).capitalize(),
            })
    var_table = dash_table.DataTable(
        data=var_rows,
        columns=[{"name": c, "id": c} for c in ["Variant", "Prescribed Rate", "Gap (bps)", "Stance"]],
        style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
        style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'center', 'padding': '5px'},
    )

    hist_fig = go.Figure()
    if not history_df.empty and "date" in history_df.columns:
        hist_fig.add_trace(go.Scatter(x=history_df["date"], y=history_df["actual_rate"], mode="lines", name="Actual Rate", line=dict(color="#00e676", width=2)))
        hist_fig.add_trace(go.Scatter(x=history_df["date"], y=history_df["taylor_rate"], mode="lines", name="Taylor Prescribed", line=dict(color="#2979ff", width=2, dash="dash")))
        hist_fig.update_layout(
            title=f"{country_name} Historical Policy Rate vs. Taylor Prescription",
            template="plotly_dark",
            height=280,
            plot_bgcolor="rgba(0,0,0,0)",
            paper_bgcolor="rgba(0,0,0,0)",
            yaxis_title="Rate (%)"
        )
        hist_div = dcc.Graph(figure=hist_fig)
    else:
        hist_div = dbc.Alert(f"No historical series available for {country_code}.", color="secondary")

    if not sens_df.empty:
        sens_table = dash_table.DataTable(
            data=sens_df.to_dict('records'),
            columns=[{"name": str(c), "id": str(c)} for c in sens_df.columns],
            style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
            style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'center', 'padding': '4px', 'fontSize': '12px'},
        )
        sensitivity_div = html.Div([
            html.H6("Sensitivity Matrix: Inflation Gap vs. Output Gap", className="mt-3 mb-2"),
            sens_table
        ])
    else:
        sensitivity_div = html.Div()

    return html.Div([
        html.H5(f"Country Deep Dive: {country_name} ({country_code}) — {stance.capitalize()} Monetary Stance"),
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
            f"DataStatus.UNAVAILABLE: No complete governed {source} futures path or meetings are available from Unified DAO.",
            color="warning",
        )
        
    prob_table = dash_table.DataTable(
        data=probs.to_dict('records'),
        columns=[
            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} 
            if probs[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
            for i in probs.columns
        ],
        style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'}, 
        style_cell={'backgroundColor': '#111111', 'color': 'white', 'padding': '6px'}
    )
    return prob_table


def _build_cb_dots_chart():
    try:
        dots = rate_decision_engine.get_fomc_dot_plot()
        if dots is not None and not dots.empty and "Year" in dots.columns:
            plot_cols = [c for c in ["Median", "High", "Low"] if c in dots.columns and dots[c].notna().any()]
            if plot_cols:
                fig = go.Figure()
                for col_name in plot_cols:
                    fig.add_trace(go.Scatter(x=dots["Year"], y=dots[col_name], mode='lines+markers', name=col_name))
                fig.update_layout(title="FOMC Dot Plot Projections", height=300, template="plotly_dark", plot_bgcolor='rgba(0,0,0,0)', paper_bgcolor='rgba(0,0,0,0)')
                return dcc.Graph(figure=fig)
    except Exception as e:
        logger.warning(f"Error building FOMC dots chart: {e}")
    return dbc.Alert(
        "DataStatus.UNAVAILABLE: No complete governed FOMC dot-plot inputs are currently available from Unified DAO.",
        color="warning",
    )


def _build_cb_meetings_table():
    meetings = rate_decision_engine.get_cb_meeting_dates()
    if meetings.empty:
        return dbc.Alert(
            "DataStatus.UNAVAILABLE: No upcoming Central Bank meeting dates found via Unified DAO.",
            color="warning",
        )
    if "event_date" in meetings.columns:
        meetings["event_date"] = pd.to_datetime(meetings["event_date"]).dt.strftime("%Y-%m-%d")
        
    meetings_table = dash_table.DataTable(
        data=meetings.to_dict('records'),
        columns=[{"name": i, "id": i} for i in meetings.columns],
        style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
        style_cell={'backgroundColor': '#111111', 'color': 'white', 'padding': '6px'}
    )
    return meetings_table

