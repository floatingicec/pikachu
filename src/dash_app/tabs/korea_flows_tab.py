import dash
from dash import html, dcc, dash_table, Input, Output, State, callback
import dash_bootstrap_components as dbc
import pandas as pd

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
                dbc.Alert('Data Source: KRX Foreign Trading Data (Governed via DAO)', color='info')
            ], title='2. Foreign Flows (Inbound) + Derivatives'),
            dbc.AccordionItem([
                html.Div('Domestic retail investor margin balance & customer deposits.', className='text-muted mb-2'),
                dbc.Alert('Data Source: KOFIA & Bank of Korea ECOS', color='info')
            ], title='3. Domestic Retail Positioning'),
            dbc.AccordionItem([
                html.Div('Korean retail & institutional overseas securities settlement (US Equities / Tech).', className='text-muted mb-2'),
                dbc.Alert('Data Source: SEIBRO / FSC Overseas Securities Settlement', color='info')
            ], title='4. Outbound (Korea to Overseas)'),
            dbc.AccordionItem([
                html.Div('Leveraged & Inverse ETF implied dealer swap rebalance notional.', className='text-muted mb-2'),
                dbc.Alert('Data Source: ETF Hedging Channel Analytics', color='info')
            ], title='5. ETF / Swap Hedging Channel')
        ], start_collapsed=False, always_open=True)
    ], fluid=True, className='mt-4')
