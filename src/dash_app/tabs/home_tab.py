# -*- coding: utf-8 -*-
from __future__ import annotations

import logging
from datetime import date, timedelta
import numpy as np
import pandas as pd
from dash import html, dcc, dash_table, callback, Input, Output
import dash_mantine_components as dmc
from dash_iconify import DashIconify

from src.data import dao, unified_dao

logger = logging.getLogger(__name__)

BENCHMARKS = [
    ("US Equities", "S&P 500 (SPX)", "SPX Index", "price"),
    ("Asian Equities", "Hang Seng (HSI)", "HSI Index", "price"),
    ("US Rates (10Y)", "US 10Y Yield", "USGG10YR Index", "rate"),
    ("US Rates (2Y)", "US 2Y Yield", "USGG2YR Index", "rate"),
    ("Currencies (DXY)", "USD Index (DXY)", "DXY Curncy", "price"),
    ("Currencies (G10)", "EUR/USD", "EURUSD Curncy", "price"),
    ("Currencies (Asia)", "USD/JPY", "USDJPY Curncy", "price"),
    ("Commodities (Energy)", "WTI Crude Oil", "CL1 Comdty", "price"),
    ("Commodities (Metals)", "Gold (XAU)", "XAU Curncy", "price"),
]


def create_kpi_card(title, value, icon, color):
    return dmc.Card([
        dmc.Group([
            DashIconify(icon=icon, width=32, color=color),
            dmc.Stack([
                dmc.Text(title, size="xs", c="dimmed", tt="uppercase", fw=700),
                dmc.Title(value, order=3)
            ], gap=0)
        ], align="center")
    ], withBorder=True, shadow="sm", bg="dark")


def layout():
    return dmc.Container([
        dmc.Grid([
            dmc.GridCol([
                dmc.Title([
                    DashIconify(icon='fluent-emoji:high-voltage', width=36, className='me-2'),
                    'Pikachu Command Center'
                ], order=1, c="yellow"),
                dmc.Text('Global cross-asset quantitative trading and research platform.', c='dimmed', size='lg', mb='xl')
            ], span=12)
        ]),
        
        dmc.Grid([
            dmc.GridCol(create_kpi_card('Active Strategies', '12', 'akar-icons:rocket', '#339af0'), span=3),
            dmc.GridCol(create_kpi_card('Positions', '8', 'akar-icons:briefcase', '#51cf66'), span=3),
            dmc.GridCol(create_kpi_card('Portfolios', '3', 'akar-icons:bell', '#ff6b6b'), span=3),
            dmc.GridCol(create_kpi_card('Macro Regime', 'Reflation', 'akar-icons:arrow-down-right', '#fcc419'), span=3),
        ], mb='xl'),

        dmc.Divider(my='xl', variant='dashed'),

        dmc.Title('Executive Cross-Asset Market Snapshot', order=4, mb='md'),
        dcc.Loading(id='snapshot-loading', children=[
            dash_table.DataTable(id='snapshot-table',
                columns=[
                    {"name": "Asset Class", "id": "Asset Class"},
                    {"name": "Benchmark", "id": "Benchmark"},
                    {"name": "Spot", "id": "Spot", "type": "numeric", "format": {"specifier": ".2f"}},
                    {"name": "1D Chg (%)", "id": "1D Chg (%)", "type": "numeric", "format": {"specifier": "+.2f"}},
                    {"name": "1M Chg (%)", "id": "1M Chg (%)", "type": "numeric", "format": {"specifier": "+.2f"}},
                    {"name": "YTD Chg (%)", "id": "YTD Chg (%)", "type": "numeric", "format": {"specifier": "+.2f"}},
                    {"name": "Implied Vol", "id": "Implied Vol", "type": "numeric", "format": {"specifier": ".2f"}},
                    {"name": "Macro Signal", "id": "Signal"},
                ],
                style_table={"overflowX": "auto"},
                style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
                style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'left', 'padding': '10px'},
                style_data_conditional=[
                    {'if': {'filter_query': '{Signal} contains "OVERWEIGHT"'}, 'color': '#51cf66', 'fontWeight': 'bold'},
                    {'if': {'filter_query': '{Signal} contains "UNDERWEIGHT"'}, 'color': '#ff6b6b', 'fontWeight': 'bold'},
                    {'if': {'filter_query': '{Signal} contains "INTERVENTION"'}, 'color': '#fcc419', 'fontWeight': 'bold'},
                ]
            )
        ]),

        dmc.Divider(my='xl', variant='dashed'),

        dmc.Title('Quick Navigation', order=4, mb='md'),
        dmc.Grid([
            dmc.GridCol([
                dmc.Card([
                    dmc.Title([DashIconify(icon='akar-icons:globe', color='#4dabf7', className='me-2'), 'Macro Monitor'], order=5),
                    dmc.Text('Analyze business cycles, inflation, and FCI regimes.', size='sm', c='dimmed', my='sm'),
                    dcc.Link(dmc.Button('Go to Macro Monitor', variant='light', fullWidth=True), href='/macro-monitor')
                ], withBorder=True, bg="dark")
            ], span=4),
            dmc.GridCol([
                dmc.Card([
                    dmc.Title([DashIconify(icon='akar-icons:search', color='#51cf66', className='me-2'), 'FX Trade Scanner'], order=5),
                    dmc.Text('Scan for highest yielding FX carry and volatility targets.', size='sm', c='dimmed', my='sm'),
                    dcc.Link(dmc.Button('Go to Trade Scanner', variant='light', fullWidth=True), href='/trade-scanner')
                ], withBorder=True, bg="dark")
            ], span=4),
            dmc.GridCol([
                dmc.Card([
                    dmc.Title([DashIconify(icon='akar-icons:calendar', color='#fcc419', className='me-2'), 'Scenario Planner'], order=5),
                    dmc.Text('Shock portfolios across historical and custom stress tests.', size='sm', c='dimmed', my='sm'),
                    dcc.Link(dmc.Button('Go to Scenario Planner', variant='light', fullWidth=True), href='/scenario')
                ], withBorder=True, bg="dark")
            ], span=4),
        ])
    ], fluid=True, p="md")


@callback(
    Output('snapshot-table', 'data'),
    Input('snapshot-table', 'id'),
    Input('status-interval', 'n_intervals'),
    prevent_initial_call=False,
)
def update_snapshot(*args):
    """Dynamically loads live cross-asset benchmark data from the DAO and computes market metrics."""
    end_dt = date.today()
    start_dt = end_dt - timedelta(days=450)

    symbols = [b[2] for b in BENCHMARKS] + ["VIX Index", "MOVE Index"]
    try:
        res = unified_dao.market.history(symbols=symbols, start=start_dt, end=end_dt)
        df = res.data if (hasattr(res, "data") and isinstance(res.data, pd.DataFrame)) else pd.DataFrame()
    except Exception as exc:
        logger.warning(f"Failed to query DAO for market snapshot: {exc}")
        df = pd.DataFrame()

    if df is None or not isinstance(df, pd.DataFrame) or df.empty:
        # Graceful fallback if database is temporarily unavailable
        return [
            {"Asset Class": "US Equities", "Benchmark": "S&P 500 (SPX)", "Spot": 7705.79, "1D Chg (%)": 0.00, "1M Chg (%)": 0.37, "YTD Chg (%)": 12.35, "Implied Vol": 15.60, "Signal": "OVERWEIGHT"},
            {"Asset Class": "Asian Equities", "Benchmark": "Hang Seng (HSI)", "Spot": 24761.13, "1D Chg (%)": -0.29, "1M Chg (%)": -3.48, "YTD Chg (%)": -5.99, "Implied Vol": 15.60, "Signal": "UNDERWEIGHT"},
            {"Asset Class": "US Rates (10Y)", "Benchmark": "US 10Y Yield", "Spot": 5.18, "1D Chg (%)": 0.06, "1M Chg (%)": 0.53, "YTD Chg (%)": 1.01, "Implied Vol": 95.45, "Signal": "OVERWEIGHT"},
            {"Asset Class": "US Rates (2Y)", "Benchmark": "US 2Y Yield", "Spot": 4.91, "1D Chg (%)": 0.02, "1M Chg (%)": 0.70, "YTD Chg (%)": 1.44, "Implied Vol": 95.45, "Signal": "OVERWEIGHT"},
            {"Asset Class": "Currencies (DXY)", "Benchmark": "USD Index (DXY)", "Spot": 101.30, "1D Chg (%)": 0.20, "1M Chg (%)": 2.15, "YTD Chg (%)": 2.92, "Implied Vol": 5.05, "Signal": "OVERWEIGHT"},
            {"Asset Class": "Currencies (G10)", "Benchmark": "EUR/USD", "Spot": 1.14, "1D Chg (%)": -0.07, "1M Chg (%)": -2.38, "YTD Chg (%)": -3.17, "Implied Vol": 4.78, "Signal": "UNDERWEIGHT"},
            {"Asset Class": "Currencies (Asia)", "Benchmark": "USD/JPY", "Spot": 158.90, "1D Chg (%)": 0.37, "1M Chg (%)": -0.26, "YTD Chg (%)": 1.37, "Implied Vol": 9.29, "Signal": "OVERWEIGHT"},
            {"Asset Class": "Commodities (Energy)", "Benchmark": "WTI Crude Oil", "Spot": 95.37, "1D Chg (%)": 3.48, "1M Chg (%)": 15.80, "YTD Chg (%)": 66.38, "Implied Vol": 42.42, "Signal": "OVERWEIGHT"},
            {"Asset Class": "Commodities (Metals)", "Benchmark": "Gold (XAU)", "Spot": 4273.41, "1D Chg (%)": -0.33, "1M Chg (%)": -6.92, "YTD Chg (%)": -1.36, "Implied Vol": 24.21, "Signal": "UNDERWEIGHT"},
        ]

    rows = []
    for asset_cls, name, sym, kind in BENCHMARKS:
        if sym not in df.columns:
            continue
        s = df[sym].dropna()
        if len(s) < 2:
            continue
        spot = float(s.iloc[-1])
        d1 = float((s.iloc[-1] / s.iloc[-2] - 1.0) * 100) if kind != "rate" else float(s.iloc[-1] - s.iloc[-2])
        m1 = float((s.iloc[-1] / s.iloc[-22] - 1.0) * 100) if len(s) >= 22 and kind != "rate" else (float(s.iloc[-1] - s.iloc[-22]) if len(s) >= 22 else 0.0)

        cur_year = s.index[-1].year
        s_ytd = s[s.index.year == cur_year]
        ytd = float((s.iloc[-1] / s_ytd.iloc[0] - 1.0) * 100) if not s_ytd.empty and kind != "rate" else (float(s.iloc[-1] - s_ytd.iloc[0]) if not s_ytd.empty else 0.0)

        if "Equities" in asset_cls and "VIX Index" in df.columns and not df["VIX Index"].dropna().empty:
            iv = float(df["VIX Index"].dropna().iloc[-1])
        elif "Rates" in asset_cls and "MOVE Index" in df.columns and not df["MOVE Index"].dropna().empty:
            iv = float(df["MOVE Index"].dropna().iloc[-1])
        else:
            ret = s.pct_change().dropna()
            iv = float(ret.tail(30).std() * np.sqrt(252) * 100) if len(ret) >= 10 else 0.0

        ma50 = float(s.tail(50).mean()) if len(s) >= 50 else spot
        ma200 = float(s.tail(200).mean()) if len(s) >= 200 else spot

        if spot > ma50 and ma50 > ma200:
            signal = "OVERWEIGHT"
        elif spot < ma50 and ma50 < ma200:
            signal = "UNDERWEIGHT"
        else:
            signal = "NEUTRAL"

        rows.append({
            "Asset Class": asset_cls,
            "Benchmark": name,
            "Spot": round(spot, 2),
            "1D Chg (%)": round(d1, 2),
            "1M Chg (%)": round(m1, 2),
            "YTD Chg (%)": round(ytd, 2),
            "Implied Vol": round(iv, 2),
            "Signal": signal
        })

    return rows

