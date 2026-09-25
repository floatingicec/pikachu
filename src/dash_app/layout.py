# -*- coding: utf-8 -*-
from src.dash_app.components.copilot_widget import render_copilot_fab
from datetime import date, timedelta
from dash import html, dcc, Input, Output, callback
import dash_mantine_components as dmc
from dash_iconify import DashIconify
from src.data import dao
from src.data.access import DataStatus

# Re-defined SIDEBAR_GROUPS for consistency
SIDEBAR_GROUPS = [
    {"value": "data-hub", "label": "DATA HUB", "links": [("Database Viewer", "/database", "akar-icons:server"), ("Curve Hub", "/curve-hub", "akar-icons:statistic-up"), ("Curve Cache Monitor", "/curve-monitor", "akar-icons:arrow-cycle"), ("Variable & Universe Workshop", "/variable-workshop", "akar-icons:settings-horizontal"), ("Data Ingestion Pipeline", "/data-ingestion", "akar-icons:download")]},
    {"value": "equities", "label": "EQUITIES", "links": [("Equities Monitor", "/equity", "akar-icons:graph"), ("Korea Market Flows", "/korea-flows", "akar-icons:statistic-up")]},
    {"value": "rates", "label": "RATES", "links": [("Rates Analytics", "/rates", "akar-icons:statistic-up")]},
    {"value": "fx", "label": "FX", "links": [("FX Volatility", "/fxvol", "akar-icons:arrow-right-left"), ("CFETS Model", "/cfets", "akar-icons:flag"), ("BFIX Prediction", "/bfix", "akar-icons:money")]},
    {"value": "macro-context", "label": "ANALYSIS: MACRO CONTEXT", "links": [("Economics", "/macro-monitor", "akar-icons:book"), ("Macro Monitor Board", "/macro-monitor", "akar-icons:globe"), ("Macro Surprise", "/macro-surprise", "akar-icons:bell"), ("CB Policy Tracker", "/cb-policy", "akar-icons:bank"), ("9-Angle Macro Scoring", "/macro-scoring", "akar-icons:star")]},
    {"value": "market-evidence", "label": "ANALYSIS: MARKET EVIDENCE", "links": [("Data Analysis", "/data-analysis", "akar-icons:search"), ("Cross-Asset Correlation", "/cross-asset", "akar-icons:network"), ("CFTC COT Positioning", "/cross-asset", "akar-icons:people-group"), ("Event Study Analyzer", "/event-study", "akar-icons:book"), ("Bond Issuance Monitor", "/bond-issuance", "akar-icons:money"), ("Seasonality Scanner", "/seasonality", "akar-icons:calendar"), ("Vision Quant Scorer", "/vision-quant", "akar-icons:eye")]},
    {"value": "idea-sourcing", "label": "PLANNING: IDEA SOURCING", "links": [("FX Trade Scanner", "/trade-scanner", "akar-icons:search"), ("Signal Radar", "/signal-radar", "akar-icons:radar"), ("Event Playbook", "/pretrade", "akar-icons:clipboard")]},
    {"value": "trade-design", "label": "PLANNING: TRADE DESIGN & RISK", "links": [("Trade Idea Funnel", "/funnel", "akar-icons:filter"), ("Trade Expression Optimizer", "/trade-expression", "akar-icons:pencil"), ("QuantLib Pricer", "/quantlib", "akar-icons:calculator"), ("Scenario Planner", "/scenario", "akar-icons:calendar"), ("RiskV Pre-Trade Analytics", "/rates-rv", "akar-icons:shield"), ("Monte Carlo", "/monte-carlo", "akar-icons:random")]},
]

PATH_TO_GROUP = {href: g["value"] for g in SIDEBAR_GROUPS for label, href, icon in g["links"]}

def get_layout():
    header = dmc.AppShellHeader(
        children=[dmc.Group([dmc.Group([DashIconify(icon='fluent-emoji:high-voltage', width=30), dmc.Title('Pikachu Command Center', c='yellow', order=3), html.Div(id='global-activity-indicator', style={'marginLeft': '15px'})], align='center'), html.Div(id='header-datafeed-status', style={'display': 'flex', 'gap': '6px', 'alignItems': 'center'})], align='center', h='100%', justify='space-between')], px='md'
    )
    sidebar = dmc.AppShellNavbar(
        children=[dcc.Interval(id='status-interval', interval=60000, n_intervals=0), dmc.ScrollArea(children=[dmc.Select(id='theme-selector', data=[{'label': 'CYBORG (Command Center)', 'value': 'cyborg'}, {'label': 'SLATE (Midnight)', 'value': 'slate'}, {'label': 'SUPERHERO (Flat Blue)', 'value': 'superhero'}, {'label': 'VAPOR (Cyberpunk)', 'value': 'vapor'}, {'label': 'SOLAR (Solarized Dark)', 'value': 'solar'}], label='Theme', mb='xl', size='sm', value='cyborg'), dmc.TextInput(id='master-ticker', label='Global Context', leftSection=DashIconify(icon='akar-icons:search'), mb='xl', placeholder='Master Ticker (e.g. SPX)', size='sm'), dmc.NavLink(href='/', label='Home', leftSection=DashIconify(icon='akar-icons:home')), html.Div(children=[dmc.Accordion(children=[dmc.AccordionItem(children=[dmc.AccordionControl(dmc.Text(children=g['label'], c='dimmed', fw=700, size='xs')), dmc.AccordionPanel(dmc.Stack(children=[dmc.NavLink(href=h, label=l, leftSection=DashIconify(icon=i)) for l, h, i in g['links']], gap=0))], value=g['value']) for g in SIDEBAR_GROUPS], id='sidebar-accordion', chevronPosition='right', multiple=False)], id='sidebar-nav')], offsetScrollbars=True, style={'height': '100%'})], p='md'
    )
    main = dmc.AppShellMain([html.Div(id='page-content', style={'padding': '20px'})])
    
    return dmc.MantineProvider(
        theme={'primaryColor': 'cyan'},
        forceColorScheme='dark',
        children=[
            dcc.Location(id='url', refresh=False),
            dcc.Store(id='global-state', storage_type='session'),
            dcc.Store(id='copilot-ui-action-bus'),
            html.Div(id='global-notifications'),
            dmc.AppShell(
                navbar={"width": 255, "breakpoint": "sm", "zIndex": 10},
                header={"height": 60, "zIndex": 20},
                padding="md",
                style={"zIndex": 1},
                children=[header, sidebar, main, render_copilot_fab()],
            )
        ]
    )
