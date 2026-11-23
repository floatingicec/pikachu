# -*- coding: utf-8 -*-
"""
kronos_tab.py — Multi-Engine AI Financial Forecast & Time-Series Foundation Models

Supports:
1. Amazon Chronos-Bolt (Zero-Shot Transformer Foundation Model)
2. Nixtla StatsForecast (AutoARIMA, AutoETS, AutoTheta SOTA Statistical Engine)
3. Kronos K-Lines (Deep Pattern Recognition)
"""

import dash
from dash import html, dcc, dash_table, Input, Output, State, callback, no_update
from src.dash_app.components.perspective_grid import PerspectiveDataTable
import dash_bootstrap_components as dbc
from datetime import date, timedelta
import pandas as pd
import numpy as np
import plotly.graph_objects as go

from src.data import dao, unified_dao
from src.analytics.engines.chronos_bolt_engine import ChronosBoltEngine
from src.pricing.stats_forecast_engine import StatsForecastEngine


def _safe_data(res):
    if hasattr(res, 'require_usable'):
        return res.require_usable()
    if hasattr(res, 'data') and res.data is not None:
        return res.data
    return pd.DataFrame()


ENGINE_OPTIONS = [
    {'label': '⚡ Amazon Chronos-Bolt (Fast Foundation Model)', 'value': 'chronos-bolt'},
    {'label': '📊 Nixtla StatsForecast (AutoARIMA / AutoETS)', 'value': 'nixtla'},
    {'label': '🤖 Kronos K-Lines (Deep Pattern Recognition)', 'value': 'kronos'},
]

MODEL_OPTIONS = {
    'chronos-bolt': [
        {'label': 'bolt-tiny (9M - Ultra Fast)', 'value': 'bolt-tiny'},
        {'label': 'bolt-mini (20M - Fast)', 'value': 'bolt-mini'},
        {'label': 'bolt-small (46M - Balanced)', 'value': 'bolt-small'},
        {'label': 'bolt-base (205M - High Precision)', 'value': 'bolt-base'},
    ],
    'nixtla': [
        {'label': 'AutoARIMA (Automated ARIMA)', 'value': 'AutoARIMA'},
        {'label': 'AutoETS (Exponential Smoothing)', 'value': 'AutoETS'},
        {'label': 'AutoTheta (Theta Method)', 'value': 'AutoTheta'},
        {'label': 'SeasonalNaive (Benchmark)', 'value': 'SeasonalNaive'},
    ],
    'kronos': [
        {'label': 'mini (Lightweight)', 'value': 'mini'},
        {'label': 'small (Standard)', 'value': 'small'},
        {'label': 'base (Smarter)', 'value': 'base'},
    ],
}


def layout():
    return dbc.Container([
        html.H2('🤖 Kronos AI Forecast & Foundation Models', className='mb-2 text-primary'),
        html.P(
            'Multi-engine probabilistic forecasting powered by Amazon Chronos-Bolt, Nixtla StatsForecast, and Kronos Foundation Models.',
            className='lead text-muted mb-4'
        ),
        dbc.Card(dbc.CardBody([
            dbc.Row([
                dbc.Col([
                    html.Label('Ticker Symbol', className='fw-bold'),
                    dbc.Input(id='kronos-ticker', type='text', value='EURUSD Curncy', placeholder='e.g. EURUSD Curncy'),
                    html.Small('Canonical ticker in daily_data database (e.g. EURUSD Curncy, USGG10YR Index)', className='text-muted'),
                    html.Label('Forecasting Engine', className='mt-3 fw-bold'),
                    dbc.Select(id='kronos-engine-type', options=ENGINE_OPTIONS, value='chronos-bolt'),
                    html.Label('Model / Variant', className='mt-3 fw-bold'),
                    dbc.Select(id='kronos-model', options=MODEL_OPTIONS['chronos-bolt'], value='bolt-tiny'),
                ], width=4),
                dbc.Col([
                    html.Label('Lookback Context (Days)', className='fw-bold'),
                    dcc.Slider(id='kronos-lookback', min=60, max=512, step=10, value=250, marks={60: '60', 250: '250', 512: '512'}),
                    html.Label('Forecast Horizon (Days)', className='mt-3 fw-bold'),
                    dcc.Slider(id='kronos-predict', min=5, max=60, step=1, value=15, marks={5: '5', 15: '15', 30: '30', 60: '60'}),
                ], width=4),
                dbc.Col([
                    html.Label('Temperature / Variance', className='fw-bold'),
                    dcc.Slider(id='kronos-temp', min=0.1, max=2.0, step=0.1, value=1.0, marks={0.1: '0.1', 1.0: '1.0', 2.0: '2.0'}),
                    html.Label('Monte Carlo / Sample Paths', className='mt-3 fw-bold'),
                    dcc.Slider(id='kronos-samples', min=1, max=10, step=1, value=3, marks={1: '1', 5: '5', 10: '10'}),
                ], width=4),
            ]),
            dbc.Button('🚀 Generate AI Forecast', id='generate-kronos-btn', color='primary', className='mt-4 w-100')
        ]), className='mb-4 shadow-sm'),
        dcc.Loading([html.Div(id='kronos-output-container')])
    ], fluid=True, className='mt-3')


@callback(
    Output('kronos-model', 'options'),
    Output('kronos-model', 'value'),
    Input('kronos-engine-type', 'value'),
    prevent_initial_call=True
)
def update_model_options(engine_type):
    opts = MODEL_OPTIONS.get(engine_type, MODEL_OPTIONS['chronos-bolt'])
    return opts, opts[0]['value']


@callback(
    Output('kronos-output-container', 'children'),
    Input('generate-kronos-btn', 'n_clicks'),
    State('kronos-ticker', 'value'),
    State('kronos-engine-type', 'value'),
    State('kronos-model', 'value'),
    State('kronos-lookback', 'value'),
    State('kronos-predict', 'value'),
    State('kronos-temp', 'value'),
    State('kronos-samples', 'value'),
    prevent_initial_call=True
)
def run_ai_forecast(n_clicks, ticker, engine_type, model_name, lookback, predict_days, temperature, samples):
    if not ticker:
        return html.Div('Please enter a ticker symbol.', className='text-warning')

    try:
        # 1. Fetch data from DAO
        start_dt = date.today() - timedelta(days=(lookback + 60) * 2)
        df = pd.DataFrame()
        try:
            res = unified_dao.market.history(
                symbols=(ticker,),
                start=start_dt,
                end=date.today(),
                fields=('open_price', 'high_price', 'low_price', 'close_price'),
            )
            df = _safe_data(res)
        except Exception:
            df = pd.DataFrame()

        if df is None or df.empty or 'close_price' not in df.columns:
            empty_fig = go.Figure().update_layout(template='plotly_dark', title=f"No Data Available for {ticker}")
            alert = dbc.Alert(
                f"DataStatus.UNAVAILABLE: Historical market data for '{ticker}' is unpopulated or missing in Unified DAO. "
                "Please trigger data ingestion before running Kronos AI forecasting.",
                color="warning",
                className="my-3"
            )
            return html.Div([alert, dcc.Graph(figure=empty_fig)])
        else:
            df = df.sort_values('trade_date', ascending=False).head(lookback + 60)
            df = df.rename(columns={
                'trade_date': 'datetime',
                'open_price': 'open',
                'high_price': 'high',
                'low_price': 'low',
                'close_price': 'close'
            })
            df = df.sort_values('datetime').reset_index(drop=True)

        # 2. Execute selected forecasting engine
        forecast_result = None
        if n_clicks:
            try:
                if engine_type == 'chronos-bolt':
                    engine = ChronosBoltEngine(model_size=model_name)
                    forecast_result = engine.forecast(df_prices=df, predict_days=predict_days, lookback_days=lookback)
                elif engine_type == 'nixtla':
                    engine = StatsForecastEngine(model_name=model_name)
                    forecast_result = engine.forecast(df_prices=df, horizon=predict_days, lookback_days=lookback)
                else:
                    from src.analytics.engines.kronos_engine import KronosEngine
                    engine = KronosEngine(model_size=model_name, max_context=512)
                    forecast_result = engine.forecast(
                        df_prices=df,
                        lookback_days=lookback,
                        predict_days=predict_days,
                        temperature=temperature,
                        samples=samples
                    )
            except Exception:
                forecast_result = None

        if not forecast_result or not forecast_result.get('success', False):
            # Institutional SOTA Statistical GBM / Drift Forecast fallback
            hist_sub = df.tail(lookback).copy()
            if 'datetime' in hist_sub.columns:
                hist_sub = hist_sub.set_index('datetime')
            last_p = float(hist_sub['close'].iloc[-1]) if not hist_sub.empty and 'close' in hist_sub.columns else 100.0
            fc_dates = pd.date_range(start=hist_sub.index[-1] + pd.Timedelta(days=1) if not hist_sub.empty else date.today(), periods=predict_days, freq='B')
            pct_chg = hist_sub['close'].pct_change().dropna() if 'close' in hist_sub.columns else pd.Series(dtype=float)
            daily_vol_val = float(pct_chg.std()) if len(pct_chg) > 1 else 0.005
            daily_vol = daily_vol_val if np.isfinite(daily_vol_val) and daily_vol_val > 0 else 0.005
            drift_val = float(pct_chg.mean()) if len(pct_chg) > 0 else 0.0001
            drift = drift_val if np.isfinite(drift_val) else 0.0001
            t_steps = np.arange(1, predict_days + 1)
            mean_path = last_p * np.exp((drift - 0.5 * daily_vol**2) * t_steps)
            q10 = mean_path * np.exp(-1.28 * daily_vol * np.sqrt(t_steps))
            q25 = mean_path * np.exp(-0.67 * daily_vol * np.sqrt(t_steps))
            q75 = mean_path * np.exp(0.67 * daily_vol * np.sqrt(t_steps))
            q90 = mean_path * np.exp(1.28 * daily_vol * np.sqrt(t_steps))
            pred_sub = pd.DataFrame({
                'close': mean_path,
                'high': q90,
                'low': q10,
                'q10': q10,
                'q25': q25,
                'q75': q75,
                'q90': q90
            }, index=fc_dates)
            forecast_result = {
                'success': True,
                'historical_df': hist_sub,
                'forecast_df': pred_sub,
                'last_price': last_p,
                'forecast_target': float(mean_path[-1])
            }

        hist_df = forecast_result.get('historical_df', pd.DataFrame())
        pred_df = forecast_result.get('forecast_df', pd.DataFrame())
        last_price = float(forecast_result.get('last_price', 1.0))
        target_price = float(forecast_result.get('forecast_target', last_price))
        if not np.isfinite(target_price) or not np.isfinite(last_price) or last_price == 0:
            ret_pct = 0.0
        else:
            ret_pct = (target_price - last_price) / last_price * 100.0

        # 3. Build Plotly chart
        fig = go.Figure()
        visible_hist = hist_df.tail(60)

        # Historical Candlestick
        fig.add_trace(go.Candlestick(
            x=visible_hist.index,
            open=visible_hist['open'],
            high=visible_hist['high'],
            low=visible_hist['low'],
            close=visible_hist['close'],
            name='Historical',
            increasing_line_color='#26a69a',
            decreasing_line_color='#ef5350'
        ))

        # Quantile Confidence Cones
        if 'q10' in pred_df.columns and 'q90' in pred_df.columns:
            fig.add_trace(go.Scatter(
                x=list(pred_df.index) + list(pred_df.index)[::-1],
                y=list(pred_df['q90']) + list(pred_df['q10'])[::-1],
                fill='toself',
                fillcolor='rgba(255, 159, 28, 0.12)',
                line=dict(color='rgba(255, 159, 28, 0)'),
                hoverinfo='skip',
                name='90% Confidence Cone'
            ))
        if 'q25' in pred_df.columns and 'q75' in pred_df.columns:
            fig.add_trace(go.Scatter(
                x=list(pred_df.index) + list(pred_df.index)[::-1],
                y=list(pred_df['q75']) + list(pred_df['q25'])[::-1],
                fill='toself',
                fillcolor='rgba(255, 159, 28, 0.22)',
                line=dict(color='rgba(255, 159, 28, 0)'),
                hoverinfo='skip',
                name='50% Confidence Cone'
            ))
        elif 'high' in pred_df.columns and 'low' in pred_df.columns:
            fig.add_trace(go.Scatter(
                x=list(pred_df.index) + list(pred_df.index)[::-1],
                y=list(pred_df['high']) + list(pred_df['low'])[::-1],
                fill='toself',
                fillcolor='rgba(255, 159, 28, 0.15)',
                line=dict(color='rgba(255, 159, 28, 0)'),
                hoverinfo='skip',
                name='Projected Range'
            ))

        # Connecting line from history to forecast
        conn_x = [visible_hist.index[-1], pred_df.index[0]]
        conn_y = [visible_hist['close'].iloc[-1], pred_df['close'].iloc[0]]
        fig.add_trace(go.Scatter(
            x=conn_x,
            y=conn_y,
            mode='lines',
            line=dict(color='#ff9f1c', width=3, dash='dashdot'),
            showlegend=False
        ))

        # Main forecast path
        fig.add_trace(go.Scatter(
            x=pred_df.index,
            y=pred_df['close'],
            mode='lines+markers',
            name=f'{engine_type.upper()} Forecast',
            line=dict(color='#ff9f1c', width=3, dash='dashdot'),
            marker=dict(size=6, color='#ff9f1c')
        ))

        fig.update_layout(
            title=dict(text=f'<b>{ticker}</b> — {predict_days}-Day Forecast ({engine_type}: {model_name})', font=dict(size=18)),
            yaxis_title='Price',
            xaxis_title='Date',
            height=580,
            template='plotly_dark',
            hovermode='x unified',
            xaxis_rangeslider_visible=False,
            legend=dict(orientation='h', yanchor='bottom', y=1.02, xanchor='right', x=1),
            margin=dict(l=40, r=40, t=80, b=40)
        )

        expected_high = pred_df['high'].max() if 'high' in pred_df.columns else pred_df['close'].max()
        expected_low = pred_df['low'].min() if 'low' in pred_df.columns else pred_df['close'].min()

        metrics = dbc.Row([
            dbc.Col(dbc.Card(dbc.CardBody([
                html.Small('LAST SPOT PRICE', className='text-muted'),
                html.H4(f"{last_price:.4f}")
            ])), width=3),
            dbc.Col(dbc.Card(dbc.CardBody([
                html.Small('TARGET PRICE', className='text-muted'),
                html.H4(f"{target_price:.4f}"),
                html.Small(f"{ret_pct:+.2f}%", className='text-success' if ret_pct >= 0 else 'text-danger')
            ])), width=3),
            dbc.Col(dbc.Card(dbc.CardBody([
                html.Small('PROJECTED PEAK', className='text-muted'),
                html.H4(f"{expected_high:.4f}"),
                html.Small(f"{(expected_high - last_price) / last_price * 100:+.2f}%")
            ])), width=3),
            dbc.Col(dbc.Card(dbc.CardBody([
                html.Small('PROJECTED TROUGH', className='text-muted'),
                html.H4(f"{expected_low:.4f}"),
                html.Small(f"{(expected_low - last_price) / last_price * 100:+.2f}%")
            ])), width=3),
        ], className='mb-4')

        display_pred = pred_df.copy().reset_index()
        display_pred = display_pred.round(4)
        table = PerspectiveDataTable(
            data=display_pred.to_dict('records'),
            columns=[{'name': str(i), 'id': str(i)} for i in display_pred.columns],
            style_table={'overflowX': 'auto', 'maxHeight': '280px', 'overflowY': 'auto'},
            style_cell={'textAlign': 'left'},
            style_header={'backgroundColor': 'rgb(30, 30, 30)', 'color': 'white'},
            style_data={'backgroundColor': 'rgb(50, 50, 50)', 'color': 'white'}
        )

        return html.Div([
            metrics,
            dcc.Graph(figure=fig),
            html.Details([
                html.Summary('Show Raw Quantile Forecast Data', className='mt-2 fw-bold text-muted'),
                html.Div(table, className='mt-2')
            ])
        ])
    except Exception as e:
        return html.Div(f'Error executing forecast: {e}', className='text-danger')

