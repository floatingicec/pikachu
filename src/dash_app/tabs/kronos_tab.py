import dash
from dash import html, dcc, dash_table, Input, Output, State, callback, no_update
import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go

def layout():
    return dbc.Container([
        html.H2("🤖 Kronos AI Financial Forecast", className="mb-4 text-primary"),
        html.P("Foundation Model for the Language of Financial Markets (K-Lines). Predicts future price paths based on deep learning pattern recognition across 45+ global exchanges.", className="lead text-muted"),
        
        dbc.Card(dbc.CardBody([
            dbc.Row([
                dbc.Col([
                    html.Label("Ticker Symbol"),
                    dbc.Input(id="kronos-ticker", type="text", value="EURUSD Curncy", placeholder="e.g. EURUSD Curncy"),
                    html.Small("Must match a table/ticker in your daily_data database", className="text-muted"),
                    
                    html.Label("Model Size", className="mt-3"),
                    dbc.Select(id="kronos-model", options=[
                        {"label": "mini", "value": "mini"},
                        {"label": "small (standard)", "value": "small"},
                        {"label": "base (smarter)", "value": "base"}
                    ], value="small")
                ], width=4),
                dbc.Col([
                    html.Label("Lookback Context (Days)"),
                    dcc.Slider(id="kronos-lookback", min=100, max=512, step=10, value=400, marks={100:"100", 512:"512"}),
                    
                    html.Label("Forecast Horizon (Days)", className="mt-3"),
                    dcc.Slider(id="kronos-predict", min=5, max=60, step=1, value=10, marks={5:"5", 60:"60"})
                ], width=4),
                dbc.Col([
                    html.Label("Temperature (Variance)"),
                    dcc.Slider(id="kronos-temp", min=0.1, max=2.0, step=0.1, value=1.0, marks={0.1:"0.1", 2.0:"2.0"}),
                    
                    html.Label("Monte Carlo Paths", className="mt-3"),
                    dcc.Slider(id="kronos-samples", min=1, max=10, step=1, value=3, marks={1:"1", 10:"10"})
                ], width=4)
            ]),
            dbc.Button("🚀 Generate AI Forecast", id="generate-kronos-btn", color="primary", className="mt-4")
        ]), className="mb-4"),
        
        dcc.Loading([
            html.Div(id="kronos-output-container")
        ])
    ], fluid=True, className="mt-4")


@callback(
    Output("kronos-output-container", "children"),
    Input("generate-kronos-btn", "n_clicks"),
    State("kronos-ticker", "value"),
    State("kronos-model", "value"),
    State("kronos-lookback", "value"),
    State("kronos-predict", "value"),
    State("kronos-temp", "value"),
    State("kronos-samples", "value"),
    prevent_initial_call=True
)
def run_kronos_forecast(n_clicks, ticker, model_size, lookback, predict_days, temperature, samples):
    if not ticker:
        return html.Div("Please enter a ticker symbol.", className="text-warning")
        
    try:
        from sqlalchemy import create_engine
        from src.dashboard.engines.kronos_engine import KronosEngine
        
        sql_string_daily = "mysql+pymysql://Dbuser:Dbpw!23456@nas-cy:3307/daily_data"
        engine = create_engine(sql_string_daily)
        
        try:
            df = pd.read_sql(f"SELECT datetime, open_price as open, high_price as high, low_price as low, close_price as close FROM `{ticker}` ORDER BY datetime DESC LIMIT {lookback+50}", engine)
        except Exception as db_e:
            try:
                sql_fallback = "mysql+pymysql://Dbuser:Dbpw!23456@nas-cy:3306/string_daily_data"
                eng2 = create_engine(sql_fallback)
                df = pd.read_sql(f"SELECT datetime, open, high, low, close FROM daily_prices WHERE ticker='{ticker}' ORDER BY datetime DESC LIMIT {lookback+50}", eng2)
            except:
                return html.Div(f"Could not load data for '{ticker}' from the database.", className="text-danger")
                
        if df.empty:
            return html.Div(f"No historical data found for {ticker}", className="text-warning")
            
        df = df.sort_values('datetime').reset_index(drop=True)
        
        kronos = KronosEngine(model_size=model_size, max_context=512)
        res = kronos.forecast(
            df_prices=df,
            lookback_days=lookback,
            predict_days=predict_days,
            temperature=temperature,
            samples=samples
        )
        
        if not res.get("success", False):
            return html.Div(f"Forecast Error: {res.get('msg')}", className="text-danger")
            
        hist_df = res['historical_df']
        pred_df = res['forecast_df']
        
        fig = go.Figure()
        visible_hist = hist_df.tail(60)
        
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
        
        fig.add_trace(go.Scatter(
            x=pred_df.index, y=pred_df['close'],
            mode='lines+markers', name='Kronos AI Forecast',
            line=dict(color='#ff9f1c', width=3, dash='dashdot'),
            marker=dict(size=6, color='#ff9f1c')
        ))
        
        conn_x = [visible_hist.index[-1], pred_df.index[0]]
        conn_y = [visible_hist['close'].iloc[-1], pred_df['close'].iloc[0]]
        fig.add_trace(go.Scatter(
            x=conn_x, y=conn_y, mode='lines', 
            line=dict(color='#ff9f1c', width=3, dash='dashdot'), 
            showlegend=False
        ))

        fig.add_trace(go.Scatter(
            x=list(pred_df.index) + list(pred_df.index)[::-1],
            y=list(pred_df['high']) + list(pred_df['low'])[::-1],
            fill='toself',
            fillcolor='rgba(255, 159, 28, 0.15)',
            line=dict(color='rgba(255,255,255,0)'),
            hoverinfo="skip",
            name='Projected Range'
        ))

        fig.update_layout(
            title=dict(text=f"<b>{ticker}</b> - {predict_days} Day Forecast using Kronos-{model_size}", font=dict(size=20)),
            yaxis_title="Price",
            xaxis_title="Date",
            height=600,
            template="plotly_dark",
            hovermode="x unified",
            xaxis_rangeslider_visible=False,
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
            margin=dict(l=40, r=40, t=80, b=40)
        )
        
        ret = (res['forecast_target'] - res['last_price']) / res['last_price'] * 100
        expected_high = pred_df['high'].max()
        expected_low = pred_df['low'].min()
        
        metrics = dbc.Row([
            dbc.Col(dbc.Card(dbc.CardBody([html.Small("LAST SPOT PRICE", className="text-muted"), html.H4(f"{res['last_price']:.4f}")])), width=3),
            dbc.Col(dbc.Card(dbc.CardBody([html.Small("TARGET PRICE", className="text-muted"), html.H4(f"{res['forecast_target']:.4f}"), html.Small(f"{ret:+.2f}%")])), width=3),
            dbc.Col(dbc.Card(dbc.CardBody([html.Small("PROJECTED PEAK", className="text-muted"), html.H4(f"{expected_high:.4f}"), html.Small(f"{(expected_high-res['last_price'])/res['last_price']*100:+.2f}%")])), width=3),
            dbc.Col(dbc.Card(dbc.CardBody([html.Small("PROJECTED TROUGH", className="text-muted"), html.H4(f"{expected_low:.4f}"), html.Small(f"{(expected_low-res['last_price'])/res['last_price']*100:+.2f}%")])), width=3),
        ], className="mb-4")
        
        display_pred = pred_df.copy().reset_index()
        display_pred = display_pred.round(4)
        
        table = dash_table.DataTable(
            data=display_pred.to_dict('records'),
            columns=[{"name": str(i), "id": str(i)} for i in display_pred.columns],
            style_table={'overflowX': 'auto', 'maxHeight': '300px', 'overflowY': 'auto'},
            style_cell={'textAlign': 'left'},
            style_header={'backgroundColor': 'rgb(30, 30, 30)', 'color': 'white'},
            style_data={'backgroundColor': 'rgb(50, 50, 50)', 'color': 'white'},
        )
        
        return html.Div([
            metrics,
            dcc.Graph(figure=fig),
            html.Details([
                html.Summary("Show Raw Forecast Data"),
                html.Div(table, className="mt-2")
            ])
        ])

    except Exception as e:
        return html.Div(f"Error executing forecast: {e}", className="text-danger")
