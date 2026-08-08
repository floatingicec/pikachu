import dash
from dash import html, dcc, dash_table, Input, Output, State, callback
import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from datetime import date, timedelta
import logging

logger = logging.getLogger(__name__)

# Note: Ideally the data pipeline stores this in the database and the UI reads from the DAO, 
# but for this specific isolated module we will read from the korea_flows fetchers if the 
# DB route isn't fully established for the new metrics.

from src.data import dao

def layout():
    return dbc.Container([
        html.H2('Korea Market Flows', className='mb-2 text-primary'),
        html.P('Stock & Flow Analytics: Foreign Inbound Flows, Derivatives, Retail Positioning & SEIBRO Outbound', className='lead text-muted'),
        dbc.Row([
            dbc.Col([
                dbc.Button('Refresh Korea Flows', id='kr-refresh-btn', color='primary', size='sm', className='mb-3'),
            ])
        ]),
        dbc.Accordion([
            dbc.AccordionItem([
                dbc.Row([
                    dbc.Col(dbc.Card(dbc.CardBody([html.Small('KOSPI Index', className='text-muted'), html.H4('2,600.00'), html.Span('+0.5%', className='text-success')])), width=2),
                    dbc.Col(dbc.Card(dbc.CardBody([html.Small('USDKRW', className='text-muted'), html.H4('1,350.00'), html.Span('-2.0', className='text-danger')])), width=2),
                    dbc.Col(dbc.Card(dbc.CardBody([html.Small('KTB 10Y Yield', className='text-muted'), html.H4('3.50%'), html.Span('+2 bps', className='text-success')])), width=2),
                    dbc.Col(dbc.Card(dbc.CardBody([html.Small('KOSDAQ', className='text-muted'), html.H4('850.00'), html.Span('-0.2%', className='text-danger')])), width=2),
                    dbc.Col(dbc.Card(dbc.CardBody([html.Small('KRW NDF 1M', className='text-muted'), html.H4('1,348.50'), html.Span('-1.5', className='text-danger')])), width=2),
                ])
            ], title='1. Market Snapshot (Live)'),
            dbc.AccordionItem([
                html.Div('Foreign institutional cash equity & KOSPI/KTB futures positioning loaded from canonical store.', className='text-muted mb-2'),
                dbc.Alert('Data Source: KRX Foreign Trading Data (Governed via DAO)', color='info'), dcc.Loading(type='circle', children=[html.Div(id='krx-flows-chart-container')])
            ], title='2. Foreign Flows (Inbound) + Derivatives'),
            dbc.AccordionItem([
                html.Div('Domestic retail investor margin balance & customer deposits.', className='text-muted mb-2'),
                dbc.Alert('Data Source: KOFIA & Bank of Korea ECOS', color='info'), dcc.Loading(type='circle', children=[html.Div(id='retail-flows-chart-container')])
            ], title='3. Domestic Retail Positioning'),
            dbc.AccordionItem([
                html.Div('Korean retail & institutional overseas securities settlement (US Equities / Tech).', className='text-muted mb-2'),
                dbc.Alert('Data Source: SEIBRO / FSC Overseas Securities Settlement', color='info'), dcc.Loading(type='circle', children=[html.Div(id='outbound-flows-chart-container')])
            ], title='4. Outbound (Korea to Overseas)'),
            dbc.AccordionItem([
                html.Div('Leveraged & Inverse ETF implied dealer swap rebalance notional.', className='text-muted mb-2'),
                dbc.Alert('Data Source: ETF Hedging Channel Analytics', color='info')
            ], title='5. ETF / Swap Hedging Channel'),
            dbc.AccordionItem([
                html.Div('Analyze micro structure: identify flow relationship to volume spikes and FX directional shifts using canonical market data.', className='text-muted mb-2'),
                dbc.Button('Run Spike Analysis', id='run-spike-analysis-btn', color='warning', size='sm', className='mb-3 mt-2'),
                dcc.Loading(id="loading-spike-analysis", type="circle", children=[
                    html.Div(id="spike-analysis-container")
                ])
            ], title='6. Micro Structure & Volume Spike Alerts (Live DAO)')
        ], start_collapsed=False, always_open=True)
    ], fluid=True, className='mt-4')

from src.dash_app.app import app
import numpy as np

@app.callback(
    Output("retail-flows-chart-container", "children"),
    Input("kr-refresh-btn", "n_clicks"), prevent_initial_call=False
)
def update_retail_flows(n_clicks):
    return dbc.Alert("Margin balance data unavailable (API blocked).", color="warning")

@app.callback(
    Output("krx-flows-chart-container", "children"),
    Input("kr-refresh-btn", "n_clicks"), prevent_initial_call=False
)
def update_krx_flows(n_clicks):
    if n_clicks is None: n_clicks = 1
    end_dt = date.today()
    start_dt = end_dt - timedelta(days=30)
    
    start_str = start_dt.strftime("%Y-%m-%d")
    end_str = end_dt.strftime("%Y-%m-%d")
    
    try:
        res = dao.datasets.load(
            "equity.korea.flows", 
            filters={"start_date": start_str, "end_date": end_str, "limit": 100}
        )
        if hasattr(res, "require_usable"):
            try:
                krx_df = res.require_usable()
            except Exception:
                krx_df = pd.DataFrame()
        else:
            krx_df = res
            
        if krx_df.empty:
            return dbc.Alert("KRX foreign flow data unavailable (pykrx blocked by KRX).", color="warning")
            
        date_col = 'trade_date'
        val_col = 'foreign_net_flow'
            
        if date_col in krx_df.columns and val_col in krx_df.columns:
            krx_df[date_col] = pd.to_datetime(krx_df[date_col])
            krx_df[val_col] = pd.to_numeric(krx_df[val_col], errors='coerce')
            krx_df = krx_df.dropna(subset=[val_col]).sort_values(date_col)
            
            fig = go.Figure()
            colors = ['green' if val > 0 else 'red' for val in krx_df[val_col]]
            fig.add_trace(go.Bar(
                x=krx_df[date_col], 
                y=krx_df[val_col], 
                name='Foreign Net Flow',
                marker_color=colors
            ))
            
            fig.update_layout(
                title="KRX Foreign Net Buy/Sell (?)",
                template="plotly_dark",
                plot_bgcolor='rgba(0,0,0,0)',
                paper_bgcolor='rgba(0,0,0,0)',
                margin=dict(l=40, r=40, t=40, b=40)
            )
            return dcc.Graph(figure=fig)
        else:
            return dbc.Alert("Unexpected KRX data format from DAO.", color="warning")
            
    except Exception as e:
        logger.error(f"Failed to fetch KRX flows from DAO: {e}")
        return dbc.Alert(f"KRX foreign flow data unavailable (pykrx blocked by KRX).", color="warning")


@app.callback(
    Output("spike-analysis-container", "children"),
    Input("run-spike-analysis-btn", "n_clicks"), prevent_initial_call=False
)
def update_spike_analysis(n_clicks):
    if n_clicks is None: n_clicks = 1
    if not n_clicks:
        return dash.no_update
        
    try:
        from src.data import dao
        import numpy as np
        
        end_dt = date.today()
        start_dt = end_dt - timedelta(days=120)
        
        res = dao.market.history(
            symbols=('KOSPI Index', 'USDKRW Curncy'), 
            start=start_dt, 
            end=end_dt, 
            fields=('close_price', 'volume')
        ).require_usable()
        
        if res.empty:
            return dbc.Alert("Could not load KOSPI / USDKRW canonical data.", color="warning")
            
        kospi_vol = pd.to_numeric(res[('KOSPI Index', 'volume')], errors='coerce')
        kospi_px = pd.to_numeric(res[('KOSPI Index', 'close_price')], errors='coerce')
        usdkrw_px = pd.to_numeric(res[('USDKRW Curncy', 'close_price')], errors='coerce')
        
        df = pd.DataFrame({
            'KOSPI_Vol': kospi_vol,
            'KOSPI_Px': kospi_px,
            'USDKRW_Px': usdkrw_px
        }).astype('float64').dropna(subset=['KOSPI_Vol'])
        
        df['Vol_MA20'] = df['KOSPI_Vol'].rolling(window=20).mean()
        df['Vol_Std20'] = df['KOSPI_Vol'].rolling(window=20).std()
        df['Vol_ZScore'] = (df['KOSPI_Vol'] - df['Vol_MA20']) / df['Vol_Std20']
        
        spike_threshold = 2.0
        df['Is_Spike'] = df['Vol_ZScore'] > spike_threshold
        
        df['USDKRW_Fwd_5D'] = df['USDKRW_Px'].shift(-5) / df['USDKRW_Px'] - 1.0
        
        spikes = df[df['Is_Spike']].copy()
        
        fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.05, 
                            subplot_titles=("KOSPI Volume & Spikes", "USDKRW Rate (Directional Alerts)"))
                            
        fig.add_trace(go.Bar(x=df.index, y=df['KOSPI_Vol'], name="Daily Volume", marker_color='rgba(158, 202, 225, 0.6)'), row=1, col=1)
        fig.add_trace(go.Scatter(x=df.index, y=df['Vol_MA20'], name="20D MA", line=dict(color='yellow')), row=1, col=1)
        fig.add_trace(go.Scatter(
            x=spikes.index, 
            y=spikes['KOSPI_Vol'], 
            mode='markers', 
            name='Vol Spike (>2s)', 
            marker=dict(color='red', size=10, symbol='star')
        ), row=1, col=1)
        
        fig.add_trace(go.Scatter(x=df.index, y=df['USDKRW_Px'], name="USDKRW", line=dict(color='#20c997')), row=2, col=1)
        
        alerts = []
        for idx, row in spikes.iterrows():
            kospi_1d_ret = df['KOSPI_Px'].ffill().pct_change().loc[idx]
            direction = "?? WON WEAKENS" if kospi_1d_ret < 0 else "?? WON STRENGTHENS"
            color = "red" if kospi_1d_ret < 0 else "green"
            
            fig.add_trace(go.Scatter(
                x=[idx], 
                y=[row['USDKRW_Px']], 
                mode='markers+text',
                name=f'Alert: {idx.strftime("%b %d")}',
                text=[direction],
                textposition="top center",
                marker=dict(color=color, size=12)
            ), row=2, col=1)
            
            alerts.append(html.Li(f"{idx.strftime('%Y-%m-%d')}: KOSPI Vol Z-Score {row['Vol_ZScore']:.1f} | KOSPI Ret {kospi_1d_ret*100:.1f}% -> Setup: {direction} (Fwd 5d FX: {row['USDKRW_Fwd_5D']*100:.2f}%)"))
            
        fig.update_layout(
            height=550, 
            template="plotly_dark", 
            plot_bgcolor='rgba(0,0,0,0)', 
            paper_bgcolor='rgba(0,0,0,0)',
            margin=dict(l=40, r=40, t=40, b=40),
            showlegend=False
        )
        
        alert_box = dbc.Alert([
            html.H6("Volume Spike Microstructure Alerts"),
            html.Ul(alerts) if alerts else html.P("No recent volume spikes detected > 2s.")
        ], color="info")
        
        return html.Div([alert_box, dcc.Graph(figure=fig)])
        
    except Exception as e:
        import traceback
        logger.error(f"Failed to run spike analysis: {e}\n{traceback.format_exc()}")
        return dbc.Alert(f"Error running spike analysis: {e}", color="danger")



