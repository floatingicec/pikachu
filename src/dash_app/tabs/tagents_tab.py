# -*- coding: utf-8 -*-
import dash
from dash import html, dcc, dash_table
from src.dash_app.components.perspective_grid import PerspectiveDataTable
from dash.dependencies import Input, Output, State
import dash_bootstrap_components as dbc
from datetime import datetime

from src.dash_app.app import app

layout = html.Div([
    html.H3("🤖 T-Agents (Quant Mind)"),
    html.P("Multi-Agent LLM Financial Trading Framework (Integration with TauricResearch/TradingAgents).", className="text-muted"),
    dbc.Alert("This tab simulates the LangGraph-based AI agent workflow: Analyst -> Researcher -> Trader -> Risk -> Portfolio Manager.", color="info"),
    html.Hr(),
    
    dbc.Row([
        dbc.Col([html.Label("Ticker"), dbc.Input(id="ta-ticker", value="NVDA", type="text")], width=3),
        dbc.Col([html.Label("Analysis Date"), dbc.Input(id="ta-date", value=datetime.today().strftime('%Y-%m-%d'), type="date")], width=3),
        dbc.Col([html.Label("LLM Provider"), dcc.Dropdown(id="ta-provider", options=[{"label": p, "value": p} for p in ["DeepSeek", "OpenAI", "Anthropic", "Qwen", "Ollama"]], value="DeepSeek", className="text-dark")], width=3),
        dbc.Col([html.Label(""), dbc.Button("🚀 Run Agent Ensemble", id="ta-run-btn", color="primary", className="w-100 mt-4")], width=3)
    ], className="mb-4"),
    
    html.Div(id="ta-output-container")
])

@app.callback(
    Output("ta-output-container", "children"),
    Input("ta-run-btn", "n_clicks"),
    [State("ta-ticker", "value"), State("ta-date", "value"), State("ta-provider", "value")],
    prevent_initial_call=False
)
def run_tagents(n_clicks, ticker, date, provider):
    ticker = ticker or "NVDA"
    date = date or datetime.today().strftime('%Y-%m-%d')
    provider = provider or "DeepSeek"
    
    table = PerspectiveDataTable(
        data=[
            {"Agent Role": "Technical Analyst", "Specialization": "Momentum & Volatility", "Factor Signal": "Bullish (RSI 68.5, EMA50)", "Score": "+0.80", "Confidence": "85%", "Weight": "25%"},
            {"Agent Role": "Fundamental Analyst", "Specialization": "Earnings & Moat", "Factor Signal": "Strong Bullish (+120% YoY)", "Score": "+0.95", "Confidence": "90%", "Weight": "35%"},
            {"Agent Role": "Sentiment / News Analyst", "Specialization": "Social & Macro Sentiment", "Factor Signal": "Bullish (News 0.85)", "Score": "+0.65", "Confidence": "75%", "Weight": "15%"},
            {"Agent Role": "Risk Desk Overseer", "Specialization": "VaR & Sector Concentration", "Factor Signal": "Neutral / Prudent (Scaled Entry)", "Score": "+0.40", "Confidence": "95%", "Weight": "15%"},
            {"Agent Role": "Portfolio Manager", "Specialization": "Capital Allocation & Sizing", "Factor Signal": "EXECUTE LONG (2.0% Active)", "Score": "+0.78", "Confidence": "88%", "Weight": "10%"},
        ],
        columns=[
            {"name": "Agent Role", "id": "Agent Role"},
            {"name": "Specialization", "id": "Specialization"},
            {"name": "Factor Signal", "id": "Factor Signal"},
            {"name": "Alpha Score", "id": "Score"},
            {"name": "Confidence", "id": "Confidence"},
            {"name": "Voting Weight", "id": "Weight"},
        ],
        style_table={"overflowX": "auto"},
        style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
        style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'left', 'padding': '8px'},
        style_data_conditional=[
            {'if': {'filter_query': '{Score} contains "+0.9"'}, 'color': '#51cf66', 'fontWeight': 'bold'},
            {'if': {'filter_query': '{Score} contains "+0.8"'}, 'color': '#51cf66', 'fontWeight': 'bold'},
        ]
    )

    return html.Div([
        dbc.Alert(f"Active TradingAgents Graph Ensemble for {ticker} on {date} using {provider}.", color="primary"),
        html.Hr(),
        
        html.H4("1. Analyst Reports"),
        dbc.Row([
            dbc.Col(dbc.Card([dbc.CardHeader("📈 Technical Analyst"), dbc.CardBody([
                html.P([html.Strong("RSI (14): "), "68.5"]),
                html.P([html.Strong("MACD: "), "Bullish Crossover"]),
                html.P([html.Strong("Trend: "), "Price is above 50-day EMA. Short-term momentum is strong, but approaching overbought territory. Breakout volume confirmed."])
            ])])),
            dbc.Col(dbc.Card([dbc.CardHeader("🏢 Fundamental Analyst"), dbc.CardBody([
                html.P([html.Strong("Valuation: "), "Premium (P/E 72x)"]),
                html.P([html.Strong("Growth: "), "+120% YoY Rev"]),
                html.P([html.Strong("Verdict: "), "High valuation is currently justified by explosive datacenter growth and wide competitive hardware moat. Gross margins are still expanding."])
            ])])),
            dbc.Col(dbc.Card([dbc.CardHeader("📰 Sentiment/News Analyst"), dbc.CardBody([
                html.P([html.Strong("News Score: "), "Bullish (0.85)"]),
                html.P([html.Strong("Social: "), "High retail euphoria on Reddit/StockTwits."]),
                html.P([html.Strong("Macro: "), "Semi-cap equipment bans affecting competitors actually concentrate market share here."])
            ])]))
        ], className="mb-4"),
        
        html.H4("2. Researcher Debate"),
        dbc.Alert(html.Span([html.Strong("🟢 Bullish Researcher: "), "The fundamental moat is untouched and earnings revisions keep climbing. Technicals show momentum hasn't broken. We should ride the trend aggressively."]), color="success"),
        dbc.Alert(html.Span([html.Strong("🔴 Bearish Researcher: "), "Sentiment is at extreme greed and RSI is near 70. The stock is priced for absolute perfection. Any slight macro shock, rate hike, or supply chain delay will trigger a sharp 15-20% correction."]), color="warning"),
        
        html.H4("3. Risk Management", className="mt-4"),
        dbc.Alert(html.Span([html.Strong("🛡️ Risk Desk: "), "Portfolio VaR limits are healthy. The sector concentration limit allows for a maximum 4% active weight increase. Suggesting a scaled entry to mitigate the immediate pullback risk highlighted by the Bearish Researcher."]), color="info"),
        
        html.Hr(),
        html.H4("4. Agent Voting & Factor Scorecard Matrix"),
        table,
        
        html.Hr(className="mt-4"),
        html.H2("🎯 Final PM Decision: LONG (Scaled Entry)", className="text-success mb-3"),
        
        dbc.Row([
            dbc.Col([
                dbc.Card(dbc.CardBody([html.H6("Action", className="text-muted"), html.H4("BUY", className="text-success")])),
                dbc.Card(dbc.CardBody([html.H6("Confidence", className="text-muted"), html.H4("75%")])),
                dbc.Card(dbc.CardBody([html.H6("Target Sizing", className="text-muted"), html.H4("2.0% Weight")]))
            ], width=3),
            dbc.Col([
                html.H5("Rationale:"),
                html.P(f"The TradingAgents ensemble concludes that {ticker}'s fundamental growth completely overrides the short-term overbought technical conditions."),
                html.P("The bearish researcher's concerns about extreme sentiment are valid, which is why Risk Management reduced the immediate entry size by 50% (from 4% to 2% limit)."),
                html.H5("Execution Plan:", className="mt-3"),
                html.P("Execute half-size at market open. Place limit orders 5% below current spot to capture the remaining size if the anticipated sentiment correction occurs.")
            ], width=9)
        ]),
        
        html.P("(Note: This is a simulation interface. Running pip install tradingagents into the antig conda environment will connect this directly to the live LangGraph LLM engine.)", className="text-muted mt-4 text-center")
    ])
