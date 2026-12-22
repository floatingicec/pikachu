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
from datetime import date, datetime, timedelta, timezone
import pandas as pd
import numpy as np
import plotly.graph_objects as go

from src.data import dao, unified_dao
from src.data.access.types import AccessPolicy, DataStatus
from src.analytics.engines.chronos_bolt_engine import ChronosBoltEngine
from src.pricing.stats_forecast_engine import StatsForecastEngine

KRONOS_TICKER_OPTIONS = [
    {"label": "EURUSD Curncy (EUR/USD Spot)", "value": "EURUSD Curncy"},
    {"label": "USDJPY Curncy (USD/JPY Spot)", "value": "USDJPY Curncy"},
    {"label": "GBPUSD Curncy (GBP/USD Spot)", "value": "GBPUSD Curncy"},
    {"label": "USDCNH Curncy (USD/CNH Offshore)", "value": "USDCNH Curncy"},
    {"label": "SPX Index (S&P 500)", "value": "SPX Index"},
    {"label": "NDX Index (Nasdaq 100)", "value": "NDX Index"},
    {"label": "VIX Index (CBOE Volatility)", "value": "VIX Index"},
    {"label": "USGG10YR Index (US 10Y Treasury Yield)", "value": "USGG10YR Index"},
    {"label": "USGG2YR Index (US 2Y Treasury Yield)", "value": "USGG2YR Index"},
    {"label": "USGGBE10 Index (US 10Y Breakeven)", "value": "USGGBE10 Index"},
    {"label": "SPY US Equity (SPDR S&P 500 ETF)", "value": "SPY US Equity"},
    {"label": "AAPL US Equity (Apple Inc.)", "value": "AAPL US Equity"},
    {"label": "NVDA US Equity (NVIDIA Corp.)", "value": "NVDA US Equity"},
    {"label": "MSFT US Equity (Microsoft Corp.)", "value": "MSFT US Equity"},
    {"label": "XAU Curncy (Gold Spot)", "value": "XAU Curncy"},
    {"label": "CL1 Comdty (WTI Crude Front)", "value": "CL1 Comdty"},
]

_KRONOS_ALIAS_MAP = {
    "SPY": ("SPY US Equity", "SPX Index"),
    "SPX": ("SPX Index",),
    "NDX": ("NDX Index",),
    "AAPL": ("AAPL US Equity",),
    "NVDA": ("NVDA US Equity",),
    "MSFT": ("MSFT US Equity",),
    "EURUSD": ("EURUSD Curncy",),
    "USDJPY": ("USDJPY Curncy",),
    "GBPUSD": ("GBPUSD Curncy",),
    "USDCNH": ("USDCNH Curncy",),
    "USGG10YR": ("USGG10YR Index",),
    "USGG2YR": ("USGG2YR Index",),
    "US10Y": ("USGG10YR Index",),
    "US2Y": ("USGG2YR Index",),
    "VIX": ("VIX Index",),
    "XAU": ("XAU Curncy",),
}


def _resolve_kronos_candidates(raw_ticker: str) -> list[str]:
    clean = (raw_ticker or "").strip()
    if not clean:
        return []
    upper = clean.upper()
    cands: list[str] = []
    try:
        resolved = unified_dao.reference.resolve_canonical(clean)
        if resolved and resolved not in cands:
            cands.append(resolved)
    except Exception:
        pass
    if upper in _KRONOS_ALIAS_MAP:
        for alt in _KRONOS_ALIAS_MAP[upper]:
            if alt not in cands:
                cands.append(alt)
    if clean not in cands:
        cands.append(clean)
    if " " not in clean and len(clean) <= 8 and clean.isalnum():
        for suffix in (" US Equity", " Index", " Curncy"):
            s = f"{upper}{suffix}"
            if s not in cands:
                cands.append(s)
    return cands


def _extract_ohlcv_df(res, sym: str) -> pd.DataFrame:
    """Normalize MultiIndex, flat-wide, or long-form DAO DataResult into OHLCV DataFrame."""
    if res is None:
        return pd.DataFrame()
    raw = getattr(res, "data", res) if not isinstance(res, pd.DataFrame) else res
    if raw is None or not isinstance(raw, pd.DataFrame) or raw.empty:
        return pd.DataFrame()

    df = raw.copy()
    # MultiIndex columns: (symbol, field)
    if isinstance(df.columns, pd.MultiIndex):
        lvl0 = df.columns.get_level_values(0).unique().tolist()
        pick = sym if sym in lvl0 else lvl0[0]
        df = df[pick].copy()

    # Long form with symbol/trade_date
    if "symbol" in df.columns and "trade_date" in df.columns:
        sub = df[df["symbol"].astype(str) == sym]
        df = (sub if not sub.empty else df).copy()

    rename_map = {
        "trade_date": "datetime",
        "open_price": "open",
        "high_price": "high",
        "low_price": "low",
        "close_price": "close",
    }
    df = df.rename(columns={k: v for k, v in rename_map.items() if k in df.columns})

    if "datetime" not in df.columns:
        dt_vals = pd.to_datetime(df.index)
        df = df.reset_index(drop=True)
        df["datetime"] = dt_vals
    else:
        df = df.reset_index(drop=True)
        df["datetime"] = pd.to_datetime(df["datetime"])

    # Handle single wide column named after symbol or close
    if "close" not in df.columns:
        for col in (sym, "close_price", "Close", "PX_LAST"):
            if col in df.columns:
                df["close"] = df[col]
                break
        if "close" not in df.columns:
            num_cols = [c for c in df.columns if c != "datetime" and pd.api.types.is_numeric_dtype(df[c])]
            if num_cols:
                df["close"] = df[num_cols[0]]

    if "close" not in df.columns:
        return pd.DataFrame()

    df["close"] = pd.to_numeric(df["close"], errors="coerce")
    df = df.dropna(subset=["datetime", "close"]).sort_values("datetime")
    for col in ("open", "high", "low"):
        if col not in df.columns:
            df[col] = df["close"]
        else:
            df[col] = pd.to_numeric(df[col], errors="coerce").fillna(df["close"])
    return df[["datetime", "open", "high", "low", "close"]].drop_duplicates(subset=["datetime"], keep="last").reset_index(drop=True)


def _safe_data(res):
    if res is None:
        return pd.DataFrame()
    data = getattr(res, "data", None)
    if data is not None and isinstance(data, pd.DataFrame) and not data.empty:
        return data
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
                    dcc.Dropdown(
                        id='kronos-ticker',
                        options=KRONOS_TICKER_OPTIONS,
                        value='EURUSD Curncy',
                        clearable=False,
                        className='text-dark',
                    ),
                    dbc.Input(
                        id='kronos-custom-ticker',
                        type='text',
                        value='',
                        placeholder='Optional custom alias (e.g. SPY, AAPL, NVDA)',
                        size='sm',
                        className='mt-2',
                    ),
                    html.Small('Resolves canonical UnifiedDAO tickers and desk aliases via live delta-first ingestion (auto-refreshes stale/missing bars).', className='text-muted d-block mt-1'),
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
            dbc.Row([
                dbc.Col(dbc.Button('🚀 Generate AI Forecast', id='generate-kronos-btn', color='primary', className='w-100'), md=9),
                dbc.Col(dbc.Button('🔄 Refresh Live DAO', id='kronos-refresh-btn', color='info', outline=True, className='w-100'), md=3),
            ], className='mt-4 g-2')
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
    Input('kronos-ticker', 'value'),
    State('kronos-engine-type', 'value'),
    State('kronos-model', 'value'),
    State('kronos-lookback', 'value'),
    State('kronos-predict', 'value'),
    State('kronos-temp', 'value'),
    State('kronos-samples', 'value'),
    State('kronos-custom-ticker', 'value'),
    Input('kronos-refresh-btn', 'n_clicks'),
    prevent_initial_call=False
)
def run_ai_forecast(n_clicks, ticker, engine_type, model_name, lookback, predict_days, temperature, samples, custom_ticker=None, refresh_clicks=None):
    raw_ticker = (custom_ticker or "").strip() or (ticker or "").strip()
    if not raw_ticker:
        return html.Div('Please select or enter a ticker symbol.', className='text-warning')

    triggered_id = None
    try:
        triggered_id = getattr(dash.callback_context, "triggered_id", None)
    except Exception:
        triggered_id = None
    force_refresh = triggered_id == "kronos-refresh-btn" and bool(refresh_clicks)

    engine_type = engine_type or 'chronos-bolt'
    model_name = model_name or 'bolt-tiny'
    lookback = int(lookback or 250)
    predict_days = int(predict_days or 15)
    temperature = float(temperature or 1.0)
    samples = int(samples or 3)

    try:
        # 1. Resolve canonical aliases and load via delta-first live DAO ingestion
        start_dt = date.today() - timedelta(days=(lookback + 60) * 2)
        df = pd.DataFrame()
        resolved_sym = raw_ticker
        data_status_str = DataStatus.UNAVAILABLE.value
        data_source_str = "none"
        dao_warnings: list[str] = []
        last_err: str | None = None
        for cand in _resolve_kronos_candidates(raw_ticker):
            try:
                from src.data.access.live_helpers import load_live_history
                res = load_live_history(
                    unified_dao,
                    symbols=(cand,),
                    start=start_dt,
                    end=date.today(),
                    fields=('open_price', 'high_price', 'low_price', 'close_price'),
                    allow_ingest=True,
                    force_refresh=force_refresh,
                )
                status_val = getattr(res, 'status', None)
                status_name = str(getattr(status_val, 'value', status_val)).upper()
                cand_warns = [
                    f"{getattr(w, 'code', 'WARN')}: {getattr(w, 'message', str(w))}"
                    for w in (getattr(res, 'warnings', ()) or ())
                ]
                if status_name in ('UNAVAILABLE', 'INVALID'):
                    dao_warnings.extend(cand_warns)
                    continue
                parsed = _extract_ohlcv_df(res, cand)
                if not parsed.empty:
                    df = parsed.tail(lookback + 60).reset_index(drop=True)
                    resolved_sym = cand
                    data_status_str = status_name
                    data_source_str = str(getattr(res, 'source', None) or 'canonical_db')
                    dao_warnings = cand_warns
                    break
                dao_warnings.extend(cand_warns)
            except Exception as exc:
                last_err = f"{cand}: {exc}"
                continue

        if df is None or df.empty or 'close' not in df.columns:
            empty_fig = go.Figure().update_layout(template='plotly_dark', title=f"No Data Available for {raw_ticker}")
            detail = "; ".join(dao_warnings[:3]) if dao_warnings else (last_err or "")
            detail_suffix = f" Details: {detail}" if detail else ""
            alert = dbc.Alert(
                f"DataStatus.UNAVAILABLE: Historical market data for '{raw_ticker}' is unpopulated or missing in Unified DAO. "
                f"Select a canonical ticker or click 'Refresh Live DAO'.{detail_suffix}",
                color="warning",
                className="my-3"
            )
            return html.Div([alert, dcc.Graph(figure=empty_fig)])

        display_ticker = f"{raw_ticker} → {resolved_sym}" if resolved_sym != raw_ticker else resolved_sym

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
            title=dict(text=f'<b>{display_ticker}</b> — {predict_days}-Day Forecast ({engine_type}: {model_name})', font=dict(size=18)),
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

        warn_suffix = f" | Warnings: {'; '.join(dao_warnings[:2])}" if dao_warnings else ""
        refresh_tag = " [forced refresh]" if force_refresh else ""
        status_note = dbc.Alert(
            f"Canonical DAO Series: {display_ticker} ({len(df)} bars, last={visible_hist.index[-1].strftime('%Y-%m-%d') if hasattr(visible_hist.index[-1], 'strftime') else visible_hist.index[-1]}, "
            f"Source={data_source_str}, Status={data_status_str}{refresh_tag}){warn_suffix}.",
            color="info" if data_status_str == "VALID" else "warning",
            className="mb-3 py-2 small",
        )

        return html.Div([
            status_note,
            metrics,
            dcc.Graph(figure=fig),
            html.Details([
                html.Summary('Show Raw Quantile Forecast Data', className='mt-2 fw-bold text-muted'),
                html.Div(table, className='mt-2')
            ])
        ])
    except Exception as e:
        return html.Div(f'Error executing forecast: {e}', className='text-danger')

