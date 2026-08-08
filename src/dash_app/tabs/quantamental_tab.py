import dash
from dash import html, dcc, dash_table, Input, Output, State, callback, no_update
import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go
from src.data import dao
from src.dashboard.dao_views import close_history
import datetime as dt

def _create_vintage_layout():
    return html.Div([
        html.H5("Vintage Data vs. Final Series"),
        html.P("Visualizing unrevised, point-in-time economic releases versus the final revised series. Uses US CPI YOY as an example.", className="text-muted"),
        
        dbc.Button("Load Vintage Data", id="q-vintage-btn", color="primary", className="mb-3"),
        
        dcc.Loading([
            html.Div(id="q-vintage-output")
        ])
    ])

def _create_macro_beta_layout():
    asset_class_map = {
        "US Equities (SPX)": "SPX Index",
        "US 10Y Treasuries": "USGG10YR Index", 
        "EURUSD": "EUR Curncy", 
        "Gold": "XAU Curncy"
    }
    
    return html.Div([
        html.H5("Macro-to-Asset Translation (Dynamic Beta)"),
        html.P("Mapping how economic pillars drive specific asset classes.", className="text-muted"),
        
        dbc.Row([
            dbc.Col([
                html.Label("Asset Class"),
                dbc.Select(id="q-beta-asset", options=[{"label": k, "value": v} for k, v in asset_class_map.items()], value="SPX Index")
            ], width=4),
            dbc.Col([
                html.Label("Lookback Window (Months)"),
                dcc.Slider(id="q-beta-lookback", min=12, max=60, step=12, value=36, marks={12:"1Y", 36:"3Y", 60:"5Y"})
            ], width=4),
            dbc.Col([
                dbc.Button("Calculate Betas", id="q-beta-btn", color="primary", className="mt-4")
            ], width=4)
        ], className="mb-4"),
        
        dcc.Loading([
            html.Div(id="q-beta-output")
        ])
    ])

def _create_fundamental_rank_layout():
    return html.Div([
        html.H5("Cross-Sectional Fundamental Ranking"),
        html.P("Ranking G10 countries by their fundamental metrics using live recent data.", className="text-muted"),
        
        dbc.Button("Generate Rankings", id="q-rank-btn", color="primary", className="mb-3"),
        
        dcc.Loading([
            html.Div(id="q-rank-output")
        ])
    ])

def layout():
    return dbc.Container([
        html.H2("🤖 Quantamental Engine", className="mb-4 text-primary"),
        html.P("Integrates point-in-time vintage data, dynamic macroeconomic betas, and cross-sectional fundamental ranking.", className="lead text-muted"),
        
        dbc.Tabs(
            [
                dbc.Tab(
                    label="Vintage Data & Nowcasting",
                    tab_id="quantamental-vintage-tab",
                    children=[
                        html.Div(
                            _create_vintage_layout(),
                            className="p-3 border border-top-0 rounded-bottom",
                        )
                    ],
                ),
                dbc.Tab(
                    label="Macro-to-Asset Translation",
                    tab_id="quantamental-macro-beta-tab",
                    children=[
                        html.Div(
                            _create_macro_beta_layout(),
                            className="p-3 border border-top-0 rounded-bottom",
                        )
                    ],
                ),
                dbc.Tab(
                    label="Cross-Sectional Ranking",
                    tab_id="quantamental-ranking-tab",
                    children=[
                        html.Div(
                            _create_fundamental_rank_layout(),
                            className="p-3 border border-top-0 rounded-bottom",
                        )
                    ],
                ),
            ],
            active_tab="quantamental-vintage-tab",
        )
    ], fluid=True, className="mt-4")


# --- Callbacks ---

@callback(
    Output("q-vintage-output", "children"),
    Input("q-vintage-btn", "n_clicks"),
    prevent_initial_call=False
)
def compute_vintage(n_clicks):
    start_date = dt.datetime.now() - dt.timedelta(days=365 * 3)
    end_date = dt.datetime.now()
    
    try:
        df_macro = close_history(
            ("CPI YOY Index",),
            start=start_date,
            end=end_date,
        ).require_usable()
        if df_macro is None or df_macro.empty or 'CPI YOY Index' not in df_macro.columns:
            return html.Div("Failed to fetch live CPI data. DB might be offline.", className="text-warning")
            
        return dbc.Alert(
            "Point-in-time CPI vintage and nowcast datasets are not yet "
            "registered in the Unified DAO. This analysis is blocked rather "
            "than displaying simulated revisions.",
            color="danger",
        )
    except Exception as e:
        return html.Div(f"Error: {e}", className="text-danger")
@callback(
    Output("q-beta-output", "children"),
    Input("q-beta-btn", "n_clicks"),
    State("q-beta-asset", "value"),
    State("q-beta-lookback", "value"),
    prevent_initial_call=False
)
def compute_macro_betas(n_clicks, ticker, lookback):
    end_date = dt.datetime.now()
    st_date = end_date - pd.DateOffset(months=lookback)
    
    try:
        proxy_tickers = [ticker, 'SPX Index', 'USGG2YR Index'] 
        df_assets = close_history(
            proxy_tickers,
            start=st_date,
            end=end_date,
        ).require_usable()
        
        if df_assets is None or df_assets.empty:
            return html.Div("No data available.", className="text-warning")
            
        df_assets = df_assets.ffill().dropna()
        returns = df_assets.ffill().pct_change().dropna()
        
        if all(t in returns.columns for t in proxy_tickers):
            window = 60
            cov_growth = returns[ticker].rolling(window).cov(returns['SPX Index'])
            var_growth = returns['SPX Index'].rolling(window).var()
            growth_beta = (cov_growth / var_growth).dropna()
            
            cov_inf = returns[ticker].rolling(window).cov(returns['USGG2YR Index'])
            var_inf = returns['USGG2YR Index'].rolling(window).var()
            inflation_beta = (cov_inf / var_inf).dropna()
            
            fig2 = go.Figure()
            fig2.add_trace(go.Scatter(x=growth_beta.index, y=growth_beta.values, name="Growth Beta Proxy (SPX)", fill='tozeroy', line=dict(color='#00c853')))
            fig2.add_trace(go.Scatter(x=inflation_beta.index, y=inflation_beta.values, name="Rates Beta Proxy (US2Y)", fill='tozeroy', line=dict(color='#ff1744')))
            
            fig2.update_layout(title=f"Dynamic Macro Betas for {ticker}", height=450, template="plotly_dark", xaxis_title="Date", yaxis_title="Beta Sensitivity")
            return dcc.Graph(figure=fig2)
        else:
            return html.Div("Insufficient data fetched to calculate betas.", className="text-warning")
    except Exception as e:
        return html.Div(f"Error: {e}", className="text-danger")
@callback(
    Output("q-rank-output", "children"),
    Input("q-rank-btn", "n_clicks"),
    prevent_initial_call=False
)
def compute_rankings(n_clicks):
    countries = {
        "US": "USGG10YR Index", 
        "Eurozone": "GDBR10 Index", 
        "Japan": "GJGB10 Index", 
        "UK": "GUKG10 Index", 
        "Australia": "GACG10 Index", 
        "Canada": "GCAN10YR Index", 
        "Switzerland": "GSWISS10 Index"
    }
    
    end_dt = dt.datetime.now()
    start_dt = end_dt - dt.timedelta(days=90)
    
    try:
        tickers = list(countries.values())
        df_yields = close_history(
            tickers,
            start=start_dt,
            end=end_dt,
        ).require_usable()
        
        if df_yields is None or df_yields.empty:
            return html.Div("Failed to fetch sovereign yield data.", className="text-warning")
            
        df_yields = df_yields.ffill()
        ranking_data = []
        
        for country, ticker in countries.items():
            if ticker in df_yields.columns:
                series = df_yields[ticker].dropna()
                if len(series) > 10:
                    current_yield = series.iloc[-1]
                    yield_1m_ago = series.iloc[-21] if len(series) >= 21 else series.iloc[0]
                    momentum = current_yield - yield_1m_ago
                    
                    ranking_data.append({
                        "Country": country,
                        "Current Yield": current_yield,
                        "1M Momentum": momentum,
                    })
                    
        if not ranking_data:
            return html.Div("Not enough yield data to calculate rankings.", className="text-warning")
            
        ranking_df = pd.DataFrame(ranking_data)
        
        for col in ["Current Yield", "1M Momentum"]:
            mean_val = ranking_df[col].mean()
            std_val = ranking_df[col].std()
            if std_val > 0:
                ranking_df[f"{col} (Z)"] = (ranking_df[col] - mean_val) / std_val
            else:
                ranking_df[f"{col} (Z)"] = 0
                
        ranking_df["Composite Z-Score"] = ranking_df[["Current Yield (Z)", "1M Momentum (Z)"]].mean(axis=1)
        ranking_df = ranking_df.sort_values(by="Composite Z-Score", ascending=False).round(2)
        
        table = dash_table.DataTable(
            data=ranking_df.to_dict('records'),
            columns=[
            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if ranking_df[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
            for i in ranking_df.columns
        ],
            style_table={'overflowX': 'auto'},
            style_cell={'textAlign': 'left'},
            style_header={'backgroundColor': 'rgb(30, 30, 30)', 'color': 'white'},
            style_data={'backgroundColor': 'rgb(50, 50, 50)', 'color': 'white'},
            style_data_conditional=[
                {'if': {'filter_query': '{Composite Z-Score} > 0', 'column_id': 'Composite Z-Score'}, 'color': '#00c853', 'fontWeight': 'bold'},
                {'if': {'filter_query': '{Composite Z-Score} < 0', 'column_id': 'Composite Z-Score'}, 'color': '#ff1744', 'fontWeight': 'bold'},
            ]
        )
        
        return table
    except Exception as e:
        return html.Div(f"Error: {e}", className="text-danger")


