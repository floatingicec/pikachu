# -*- coding: utf-8 -*-
from __future__ import annotations

import pandas as pd
import numpy as np
import plotly.graph_objects as go
import plotly.express as px
from datetime import date, timedelta
from dash import html, dcc, dash_table, Input, Output, State, callback
import dash_mantine_components as dmc
from dash_iconify import DashIconify

from src.data import dao
from src.data.access.types import AccessPolicy, DataAccessError, DataUnavailableError

def _default_equity_waterfall():
    x = ["Tencent", "Alibaba", "Meituan", "CCB", "Other Stocks", "Net Move"]
    y = [45.2, 32.1, -18.4, -12.0, 8.5, 55.4]
    measure = ["relative", "relative", "relative", "relative", "relative", "total"]
    fig = go.Figure(go.Waterfall(name="Attribution", orientation="v", measure=measure, x=x, y=y, text=[f"{v:+.1f}" for v in y], textposition="outside", decreasing={"marker": {"color": "#ff5252"}}, increasing={"marker": {"color": "#00e676"}}, totals={"marker": {"color": "#00e5ff"}}))
    fig.update_layout(title="Top Movers Index Point Attribution (Waterfall)", template="plotly_dark", height=380, margin=dict(l=20, r=20, t=40, b=20))
    return fig

def _default_equity_treemap():
    labels = ["Technology", "Financials", "Consumer", "Healthcare", "Energy"]
    values = [35.0, 25.0, 20.0, 12.0, 8.0]
    colors = [1.5, -0.8, 0.5, -0.3, 0.2]
    fig = go.Figure(go.Treemap(labels=labels, parents=[""]*len(labels), values=values, marker=dict(colors=colors, colorscale="RdYlGn", cmid=0.0, colorbar=dict(title="Pt Contrib"))))
    fig.update_layout(title="Sector Breakdown & Point Attribution Treemap", template="plotly_dark", height=380, margin=dict(l=10, r=10, t=40, b=10))
    return fig

def layout():
    return dmc.Container([
        dmc.Title("📈 Global Equities Analytics", order=2, mb="md", c="cyan"),
        dmc.Text("Comprehensive equity market analytics spanning fundamentals, vol surfaces, and database price history.", c="dimmed", mb="lg"),
        
        dmc.Tabs(
            id="equity-tabs",
            value="index-tracker",
            children=[
                dmc.TabsList([
                    dmc.TabsTab("Index Tracker & Attribution", value="index-tracker"),
                    dmc.TabsTab("Daily Stock Analysis", value="daily-analysis"),
                ]),
                dmc.TabsPanel(
                    dmc.Container([
                        dmc.Grid([
                            dmc.GridCol([
                                dmc.Card([
                                    dmc.Text("📊 Top Movers Index Point Attribution (Waterfall)", fw=700, mb="sm"),
                                    dcc.Loading(dcc.Graph(id="eq-waterfall-chart", figure=_default_equity_waterfall(), style={"height": "380px"})),
                                ], withBorder=True, bg="dark"),
                            ], span=6),
                            dmc.GridCol([
                                dmc.Card([
                                    dmc.Text("🗺️ Sector Weight & Attribution Treemap", fw=700, mb="sm"),
                                    dcc.Loading(dcc.Graph(id="eq-sector-treemap", figure=_default_equity_treemap(), style={"height": "380px"})),
                                ], withBorder=True, bg="dark"),
                            ], span=6),
                        ], gutter="md"),
                    ], fluid=True, mt="md"),
                    value="index-tracker",
                ),
                dmc.TabsPanel(
                    dmc.Container([
                        dmc.Text("Daily Stock Analysis Engine", size="lg", fw=600, mt="md"),
                        dmc.Grid([
                            dmc.GridCol([
                                dmc.TextInput(id="eq-daily-ticker", label="Ticker", value="SPX Index"),
                                dmc.Button("Generate Analysis", id="eq-daily-btn", mt="md", color="blue")
                            ], span=3),
                            dmc.GridCol([
                                dcc.Loading(html.Div(id="eq-daily-output", children=[], style={"marginTop": "20px"})),
                            ], span=9)
                        ], mt="md")
                    ], fluid=True, mt="md"),
                    value="daily-analysis",
                ),
            ],
        ),
    ], fluid=True, p="md")
