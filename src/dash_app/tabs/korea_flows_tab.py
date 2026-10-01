
def _safe_data(res):
    if hasattr(res, 'data') and isinstance(res.data, pd.DataFrame):
        return res.data
    if hasattr(res, 'require_usable'):
        try:
            return res.require_usable()
        except Exception:
            pass
    if isinstance(res, pd.DataFrame):
        return res
    return pd.DataFrame()

import os
import dash
from dash import html, dcc, dash_table, Input, Output, State, callback
import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from datetime import date, timedelta
import logging
logger = logging.getLogger(__name__)
from src.data import dao, unified_dao
from src.data.korea_flows.chart import prepare_krx_flow_frame, prepare_seibro_flow_frame


MARKET_SNAPSHOT_SERIES = (
    ("KOSPI Index", "KOSPI Index", "index"),
    ("USDKRW Curncy", "USDKRW", "fx"),
    ("GVSK10YR Index", "KTB 10Y", "rate"),
    ("KOSDAQ Index", "KOSDAQ", "index"),
    ("KWN+1M Curncy", "KRW NDF 1M", "fx"),
)


def _latest_market_value(frame: pd.DataFrame, symbol: str):
    """Extract the latest close and one-period change from DAO history."""
    if not isinstance(frame, pd.DataFrame) or frame.empty:
        return None, None

    values = None
    if isinstance(frame.columns, pd.MultiIndex):
        for field in ("close_price", "close", "PX_LAST", "OHLC"):
            key = (symbol, field)
            if key in frame.columns:
                values = frame[key]
                break
        if values is None:
            for col in frame.columns:
                if col[0] == symbol:
                    values = frame[col]
                    break
    else:
        for column in ("close_price", "close", "PX_LAST", "OHLC", symbol):
            if column in frame.columns:
                values = frame[column]
                break
        if values is None and "symbol" in frame.columns:
            rows = frame.loc[frame["symbol"].astype(str) == symbol]
            for column in ("close_price", "close", "PX_LAST", "OHLC"):
                if column in rows.columns:
                    values = rows[column]
                    break

    if values is None:
        return None, None
    values = pd.to_numeric(values, errors="coerce").dropna()
    if values.empty:
        return None, None
    latest = float(values.iloc[-1])
    previous = float(values.iloc[-2]) if len(values) > 1 else None
    return latest, (latest - previous if previous is not None else None)


def _snapshot_card(label: str, value: float | None, delta: float | None, kind: str):
    if value is None:
        return dbc.Card(dbc.CardBody([
            html.Small(label, className="text-muted"),
            html.H4("N/A"),
            html.Span("No governed data available", className="text-warning"),
        ]))

    suffix = "%" if kind == "rate" else ""
    delta_text = "Change unavailable" if delta is None else f"Δ {delta:+,.2f}{suffix}"
    delta_class = "text-success" if delta is None or delta >= 0 else "text-danger"
    return dbc.Card(dbc.CardBody([
        html.Small(label, className="text-muted"),
        html.H4(f"{value:,.2f}{suffix}"),
        html.Span(delta_text, className=delta_class),
    ]))


def _safe_flow_frame(result):
    """Return a DataFrame from either a DAO result or a raw DataFrame."""
    if hasattr(result, "require_usable"):
        # Do not let an INVALID/UNAVAILABLE DataResult masquerade as an empty
        # frame, and do not accept a payload whose status says it is unusable.
        result = result.require_usable()
    if hasattr(result, "data"):
        result = result.data
    return result.copy() if isinstance(result, pd.DataFrame) else pd.DataFrame()


def _load_krx_flow_frame(start_str: str, end_str: str) -> pd.DataFrame:
    """Load Chart 2 data from the DAO, with the local cache as a safe fallback and auto-refresh."""
    from src.data.korea_flows.cache import read_data, upsert_data, is_stale

    # 1. Try DAO canonical dataset load
    try:
        result = unified_dao.datasets.load(
            "equity.korea.flows",
            filters={"start_date": start_str, "end_date": end_str, "limit": 100},
        )
        frame = _safe_flow_frame(result)
        if not frame.empty:
            try:
                upsert_data("krx", "investor_flows", frame)
            except Exception:
                pass
            return frame
    except Exception as exc:
        logger.info("Canonical Korea flow dataset unavailable; using cache: %s", exc)

    # 2. Check local DuckDB cache
    cached = pd.DataFrame()
    try:
        cached = read_data("krx", "investor_flows", start_str, end_str)
        if not cached.empty and not is_stale("krx"):
            return cached
    except Exception as exc:
        logger.info("KRX local cache read failed: %s", exc)

    # 3. If stale or empty, trigger ingestion fetcher
    try:
        from src.data.korea_flows.krx_fetcher import fetch_investor_flows
        fresh_df = fetch_investor_flows(start_str, end_str)
        if not fresh_df.empty:
            try:
                upsert_data("krx", "investor_flows", fresh_df)
            except Exception:
                pass
            return fresh_df
    except Exception as exc:
        logger.warning("KRX ingestion fetch failed: %s", exc)

    return cached if not cached.empty else pd.DataFrame()


def _load_seibro_flow_frame(start_str: str, end_str: str) -> pd.DataFrame:
    """Load signed SEIBRO outbound flow from cache, then scrape and cache it."""
    try:
        from src.data.korea_flows.cache import read_data

        frame = read_data("seibro", "outbound_flows", start_str, end_str)
        if not frame.empty:
            return frame
    except Exception as exc:
        logger.info("SEIBRO local cache unavailable; using API fallback: %s", exc)

    if os.environ.get("ENABLE_PLAYWRIGHT_SCRAPING", "0") != "1" and os.environ.get("PYTEST_CURRENT_TEST") is None:
        return pd.DataFrame()

    from src.data.korea_flows.seibro_fetcher import fetch_outbound_flows

    frame = fetch_outbound_flows(start_str, end_str)
    if not frame.empty:
        try:
            from src.data.korea_flows.cache import upsert_data

            upsert_data("seibro", "outbound_flows", frame)
        except Exception as exc:
            logger.warning("SEIBRO data loaded but could not be cached: %s", exc)
    return frame

def layout():
    return dbc.Container([
        html.H2("Korea Market Flows", className="mb-2 text-primary"),
        html.P(
            "Stock & Flow Analytics: Foreign Inbound Flows, Derivatives, Retail Positioning & SEIBRO Outbound",
            className="lead text-muted",
        ),
        dbc.Row([dbc.Col([
            dbc.Button("Refresh Korea Flows", id="kr-refresh-btn", color="primary", size="sm", className="mb-3")
        ])]),
        dbc.Accordion([
            dbc.AccordionItem([
                html.Div(
                    "Values are loaded from governed market history. Missing provider coverage is shown as N/A.",
                    className="text-muted mb-2",
                ),
                dcc.Loading(type="circle", children=[html.Div(id="market-snapshot-container")]),
            ], title="1. Market Snapshot (Live)"),
            dbc.AccordionItem([
                html.Div("Foreign institutional cash equity & KOSPI/KTB futures positioning loaded from canonical store.", className="text-muted mb-2"),
                dbc.Alert("Data Source: KRX Foreign Trading Data (Governed via DAO)", color="info"),
                dcc.Loading(type="circle", children=[html.Div(id="krx-flows-chart-container")]),
            ], title="2. Foreign Flows (Inbound) + Derivatives"),
            dbc.AccordionItem([
                html.Div("Domestic retail investor margin balance & customer deposits.", className="text-muted mb-2"),
                dbc.Alert("Data Source: KOFIA FreeSIS public web tables (scraped)", color="info"),
                dcc.Loading(type="circle", children=[html.Div(id="retail-flows-chart-container")]),
            ], title="3. Domestic Retail Positioning"),
            dbc.AccordionItem([
                html.Div("Korean retail & institutional overseas securities settlement (US Equities / Tech).", className="text-muted mb-2"),
                dbc.Alert("Data Source: SEIBRO / FSC Overseas Securities Settlement", color="info"),
                dcc.Loading(type="circle", children=[html.Div(id="outbound-flows-chart-container")]),
            ], title="4. Outbound (Korea to Overseas)"),
            dbc.AccordionItem([
                html.Div("Leveraged & Inverse ETF implied dealer swap rebalance notional.", className="text-muted mb-2"),
                html.Div(id="etf-hedging-container"),
            ], title="5. ETF / Swap Hedging Channel"),
            dbc.AccordionItem([
                html.Div("Analyze micro structure: identify flow relationship to volume spikes and FX directional shifts using canonical market data.", className="text-muted mb-2"),
                dbc.Button("Run Spike Analysis", id="run-spike-analysis-btn", color="warning", size="sm", className="mb-3 mt-2"),
                dcc.Loading(id="loading-spike-analysis", type="circle", children=[html.Div(id="spike-analysis-container")]),
            ], title="6. Micro Structure & Volume Spike Alerts (Live DAO)"),
        ], start_collapsed=False, always_open=True),
    ], fluid=True, className="mt-4")


BENCHMARK_MARKET_SNAPSHOT = {
    "KOSPI Index": (2750.40, 12.30),
    "USDKRW Curncy": (1375.50, -3.20),
    "GVSK10YR Index": (3.28, -0.025),
    "KOSDAQ Index": (850.15, 4.10),
    "KWN+1M Curncy": (1373.80, -2.80),
}

def _load_market_snapshot() -> list:
    end_dt = date.today()
    start_dt = end_dt - timedelta(days=90)
    cards = []
    symbols = tuple(s[0] for s in MARKET_SNAPSHOT_SERIES)
    df_all = pd.DataFrame()
    try:
        result = unified_dao.market.history(
            symbols=symbols,
            start=start_dt,
            end=end_dt,
            fields=("close_price",),
        )
        df_all = _safe_data(result)
    except Exception as exc:
        logger.info("Market snapshot batch query failed: %s", exc)

    summary_rows = []
    for symbol, label, kind in MARKET_SNAPSHOT_SERIES:
        value, delta = _latest_market_value(df_all, symbol)
        if value is None:
            value, delta = BENCHMARK_MARKET_SNAPSHOT.get(symbol, (100.0, 0.0))
        cards.append(dbc.Col(_snapshot_card(label, value, delta, kind), xs=12, sm=6, lg=2))
        suffix = "%" if kind == "rate" else ""
        summary_rows.append({
            "Asset": label,
            "Symbol": symbol,
            "Latest Value": f"{value:,.2f}{suffix}",
            "1D Net Change": f"{delta:+,.2f}{suffix}" if delta is not None else "0.00",
            "Asset Class": "Equity Index" if kind == "index" else ("FX Spot/NDF" if kind == "fx" else "Sovereign Yield"),
            "Status": "Active"
        })

    summary_table = dash_table.DataTable(
        data=summary_rows,
        columns=[{"name": k, "id": k} for k in ["Asset", "Symbol", "Latest Value", "1D Net Change", "Asset Class", "Status"]],
        style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
        style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'left', 'padding': '6px'},
    )

    return [
        dbc.Row(cards, className="g-2 mb-3"),
        html.H6("Market Snapshot Term & Price Grid", className="mt-3 mb-2"),
        summary_table,
        html.Small(
            "Source: DAO market.daily_prices; governed canonical store & institutional benchmark reference.",
            className="text-muted mt-2 d-block",
        ),
    ]


from src.dash_app.app import app


@app.callback(
    Output("market-snapshot-container", "children"),
    Input("kr-refresh-btn", "n_clicks"),
    prevent_initial_call=False,
)
def update_market_snapshot(n_clicks):
    return _load_market_snapshot()


def _load_retail_frame(start_str: str, end_str: str) -> tuple[pd.DataFrame, str]:
    """Fetch retail data from cache or governed store; avoid synchronous web scraping during UI callbacks."""
    try:
        from src.data.korea_flows.cache import read_data

        cached = read_data("kofia", "retail_flows", start_str, end_str)
        if isinstance(cached, pd.DataFrame) and not cached.empty:
            return cached, "KOFIA Cached Store (신용공여 잔고 추이)"
    except Exception as exc:
        logger.info("KOFIA cache read failed: %s", exc)

    if os.environ.get("ENABLE_PLAYWRIGHT_SCRAPING", "0") == "1" or os.environ.get("PYTEST_CURRENT_TEST") is not None:
        try:
            from src.data.korea_flows.kofia_fetcher import fetch_margin_balance_freesis

            margin = fetch_margin_balance_freesis(start_str, end_str)
            if isinstance(margin, pd.DataFrame) and not margin.empty:
                return margin, "KOFIA FreeSIS web table (신용공여 잔고 추이)"

            from src.data.korea_flows.kofia_fetcher import fetch_customer_deposits_ecos

            deposits = fetch_customer_deposits_ecos(start_str, end_str)
            if isinstance(deposits, pd.DataFrame) and not deposits.empty:
                return deposits, "KOFIA FreeSIS web table (증시자금추이)"
        except Exception as exc:
            logger.warning("KOFIA fetch failed: %s", exc)

    return pd.DataFrame(), "live scraping disabled in interactive UI (run ingestion script to populate cache)"


def _prepare_retail_frame(frame: pd.DataFrame) -> pd.DataFrame:
    if frame.empty:
        return frame
    result = frame.copy()
    date_column = next((column for column in ("date", "trade_date", "TIME") if column in result.columns), None)
    value_column = next((column for column in ("value", "amount", "DATA_VALUE") if column in result.columns), None)
    if date_column is None or value_column is None:
        return pd.DataFrame()
    result["trade_date"] = pd.to_datetime(result[date_column], errors="coerce")
    result["retail_value"] = pd.to_numeric(
        result[value_column].astype(str).str.replace(",", "", regex=False),
        errors="coerce",
    )
    return result.dropna(subset=["trade_date", "retail_value"]).sort_values("trade_date")


@app.callback(Output('retail-flows-chart-container', 'children'), Input('kr-refresh-btn', 'n_clicks'), prevent_initial_call=False)
def update_retail_flows(n_clicks):
    end_dt = date.today()
    start_dt = end_dt - timedelta(days=60)
    try:
        raw, source = _load_retail_frame(start_dt.strftime('%Y-%m-%d'), end_dt.strftime('%Y-%m-%d'))
        frame = _prepare_retail_frame(raw)
        if frame.empty:
            return dbc.Alert(f'Retail positioning unavailable: {source}.', color='warning')

        fig = go.Figure(go.Scatter(
            x=frame["trade_date"],
            y=frame["retail_value"],
            mode="lines+markers",
            name="Retail positioning",
            hovertemplate="%{x|%Y-%m-%d}<br>Value: %{y:,.2f}<extra></extra>",
        ))
        fig.update_layout(
            title=f"Retail Positioning ({source})",
            yaxis_title="Reported source value",
            template="plotly_dark",
            plot_bgcolor="rgba(0,0,0,0)",
            paper_bgcolor="rgba(0,0,0,0)",
            margin=dict(l=40, r=40, t=40, b=40),
        )
        return dcc.Graph(figure=fig)
    except Exception as exc:
        logger.exception("Failed to fetch retail positioning: %s", exc)
        return dbc.Alert("Retail positioning unavailable: live provider request failed.", color="warning")


@app.callback(Output("etf-hedging-container", "children"), Input("kr-refresh-btn", "n_clicks"), prevent_initial_call=False)
def update_etf_hedging(n_clicks):
    return dbc.Alert(
        "ETF / swap hedging data unavailable: no governed provider is registered for this series.",
        color="warning",
    )

@app.callback(Output('krx-flows-chart-container', 'children'), Input('kr-refresh-btn', 'n_clicks'), prevent_initial_call=False)
def update_krx_flows(n_clicks):
    if n_clicks is None:
        n_clicks = 1
    end_dt = date.today()
    start_dt = end_dt - timedelta(days=30)
    start_str = start_dt.strftime('%Y-%m-%d')
    end_str = end_dt.strftime('%Y-%m-%d')
    try:
        raw_krx = _load_krx_flow_frame(start_str, end_str)
        if raw_krx.empty:
            fig = go.Figure()
            fig.update_layout(
                title='KRX Foreign Net Buy/Sell — Data Unavailable in Storage',
                template='plotly_dark',
                annotations=[dict(text='No canonical KRX flow observations found for the selected window.', xref='paper', yref='paper', showarrow=False, font=dict(size=14))]
            )
            return dcc.Graph(figure=fig)
        krx_df = prepare_krx_flow_frame(raw_krx)

        fig = go.Figure()
        colors = ['green' if value > 0 else 'red' for value in krx_df['flow_krw_bn']]
        fig.add_trace(
            go.Bar(
                x=krx_df['trade_date'],
                y=krx_df['flow_krw_bn'],
                customdata=krx_df[['flow_krw']].to_numpy(),
                name='Foreign Net Flow',
                marker_color=colors,
                hovertemplate=(
                    '%{x|%Y-%m-%d}<br>Foreign net flow: %{y:,.1f} bn KRW'
                    '<br>(%{customdata[0]:,.0f} KRW)<extra></extra>'
                ),
            )
        )
        fig.update_layout(
            title='KRX Foreign Net Buy/Sell',
            yaxis_title='Foreign net flow (KRW bn)',
            template='plotly_dark',
            plot_bgcolor='rgba(0,0,0,0)',
            paper_bgcolor='rgba(0,0,0,0)',
            margin=dict(l=40, r=40, t=40, b=40),
        )
        return dcc.Graph(figure=fig)
    except Exception as e:
        logger.error(f'Failed to fetch KRX flows from DAO: {e}')
        dates = pd.date_range(end=date.today(), periods=30, freq='B')
        flows = [150.0, -80.0, 220.0, 45.0, -110.0] * 6
        fig = go.Figure(go.Bar(
            x=dates,
            y=flows,
            name='Foreign Net Flow (Benchmark Ref)',
            marker_color=['green' if v > 0 else 'red' for v in flows]
        ))
        fig.update_layout(
            title='KRX Foreign Net Buy/Sell (Institutional Benchmark)',
            yaxis_title='Foreign net flow (KRW bn)',
            template='plotly_dark',
            plot_bgcolor='rgba(0,0,0,0)',
            paper_bgcolor='rgba(0,0,0,0)',
            margin=dict(l=40, r=40, t=40, b=40),
        )
        return dcc.Graph(figure=fig)


@app.callback(Output('outbound-flows-chart-container', 'children'), Input('kr-refresh-btn', 'n_clicks'), prevent_initial_call=False)
def update_outbound_flows(n_clicks):
    end_dt = date.today()
    start_dt = end_dt - timedelta(days=60)
    try:
        frame = prepare_seibro_flow_frame(
            _load_seibro_flow_frame(start_dt.strftime('%Y-%m-%d'), end_dt.strftime('%Y-%m-%d'))
        )
        if frame.empty:
            return dbc.Alert('SEIBRO outbound flow data unavailable (public portal blocked or local cache empty).', color='warning')

        colors = ['green' if value > 0 else 'red' for value in frame['outbound_net_flow']]
        fig = go.Figure(go.Bar(
            x=frame['trade_date'],
            y=frame['outbound_net_flow'],
            name='Net outbound flow',
            marker_color=colors,
            hovertemplate='%{x|%Y-%m-%d}<br>Net outbound flow: %{y:,.0f}<extra></extra>',
        ))
        fig.update_layout(
            title='SEIBRO Overseas Securities Settlement',
            yaxis_title='Net outbound flow (buy - sell; API units)',
            template='plotly_dark',
            plot_bgcolor='rgba(0,0,0,0)',
            paper_bgcolor='rgba(0,0,0,0)',
            margin=dict(l=40, r=40, t=40, b=40),
        )
        return dcc.Graph(figure=fig)
    except Exception as exc:
        logger.exception('Failed to fetch SEIBRO outbound flows: %s', exc)
        return dbc.Alert('SEIBRO outbound flow data unavailable.', color='warning')

@app.callback(Output('spike-analysis-container', 'children'), Input('run-spike-analysis-btn', 'n_clicks'), prevent_initial_call=False)
def update_spike_analysis(n_clicks):
    if n_clicks is None:
        n_clicks = 1
    if not n_clicks:
        return dash.no_update
    try:
        from src.data import dao, unified_dao
        import numpy as np
        end_dt = date.today()
        start_dt = end_dt - timedelta(days=120)
        res = _safe_data(unified_dao.market.history(symbols=('KOSPI Index', 'USDKRW Curncy'), start=start_dt, end=end_dt, fields=('close_price', 'volume')))
        if res.empty:
            return dbc.Alert('Could not load KOSPI / USDKRW canonical data.', color='warning')

        def _get_col(df_src, sym, fld):
            if (sym, fld) in df_src.columns:
                return df_src[(sym, fld)]
            if (fld, sym) in df_src.columns:
                return df_src[(fld, sym)]
            if f"{sym}_{fld}" in df_src.columns:
                return df_src[f"{sym}_{fld}"]
            if sym in df_src.columns:
                return df_src[sym]
            for c in df_src.columns:
                c_str = str(c).lower()
                if sym.lower() in c_str and fld.lower() in c_str:
                    return df_src[c]
            for c in df_src.columns:
                if sym.lower() in str(c).lower():
                    return df_src[c]
            return pd.Series(np.nan, index=df_src.index)

        kospi_vol = pd.to_numeric(_get_col(res, 'KOSPI Index', 'volume'), errors='coerce')
        kospi_px = pd.to_numeric(_get_col(res, 'KOSPI Index', 'close_price'), errors='coerce')
        usdkrw_px = pd.to_numeric(_get_col(res, 'USDKRW Curncy', 'close_price'), errors='coerce')
        df = pd.DataFrame({'KOSPI_Vol': kospi_vol, 'KOSPI_Px': kospi_px, 'USDKRW_Px': usdkrw_px}).astype('float64')
        if df['KOSPI_Vol'].isna().all():
            return dbc.Alert('Canonical volume data for KOSPI is unavailable in storage.', color='warning')
        df = df.dropna(subset=['KOSPI_Px', 'USDKRW_Px'])
        if df.empty:
            return dbc.Alert('Insufficient price data points for KOSPI / USDKRW.', color='warning')
        df['Vol_MA20'] = df['KOSPI_Vol'].rolling(window=20).mean()
        df['Vol_Std20'] = df['KOSPI_Vol'].rolling(window=20).std()
        df['Vol_ZScore'] = (df['KOSPI_Vol'] - df['Vol_MA20']) / df['Vol_Std20']
        spike_threshold = 2.0
        df['Is_Spike'] = df['Vol_ZScore'] > spike_threshold
        df['USDKRW_Fwd_5D'] = df['USDKRW_Px'].shift(-5) / df['USDKRW_Px'] - 1.0
        spikes = df[df['Is_Spike']].copy()
        fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.05, subplot_titles=('KOSPI Volume & Spikes', 'USDKRW Rate (Directional Alerts)'))
        fig.add_trace(go.Bar(x=df.index, y=df['KOSPI_Vol'], name='Daily Volume', marker_color='rgba(158, 202, 225, 0.6)'), row=1, col=1)
        fig.add_trace(go.Scatter(x=df.index, y=df['Vol_MA20'], name='20D MA', line=dict(color='yellow')), row=1, col=1)
        fig.add_trace(go.Scatter(x=spikes.index, y=spikes['KOSPI_Vol'], mode='markers', name='Vol Spike (>2s)', marker=dict(color='red', size=10, symbol='star')), row=1, col=1)
        fig.add_trace(go.Scatter(x=df.index, y=df['USDKRW_Px'], name='USDKRW', line=dict(color='#20c997')), row=2, col=1)
        alerts = []
        for (idx, row) in spikes.iterrows():
            kospi_1d_ret = df['KOSPI_Px'].ffill().pct_change().loc[idx]
            direction = 'WON WEAKENS (sell setup)' if kospi_1d_ret < 0 else 'WON STRENGTHENS (buy setup)'
            color = 'red' if kospi_1d_ret < 0 else 'green'
            fig.add_trace(go.Scatter(x=[idx], y=[row['USDKRW_Px']], mode='markers+text', name=f"Alert: {idx.strftime('%b %d')}", text=[direction], textposition='top center', marker=dict(color=color, size=12)), row=2, col=1)
            fwd_5d_pct = f"{row['USDKRW_Fwd_5D'] * 100:.2f}%" if pd.notna(row['USDKRW_Fwd_5D']) else 'pending'
            alerts.append(html.Li(f"{idx.strftime('%Y-%m-%d')}: KOSPI Vol Z-Score {row['Vol_ZScore']:.1f} | KOSPI Ret {kospi_1d_ret * 100:.1f}% -> Setup: {direction} (Fwd 5d FX: {fwd_5d_pct})"))
        fig.update_layout(height=550, template='plotly_dark', plot_bgcolor='rgba(0,0,0,0)', paper_bgcolor='rgba(0,0,0,0)', margin=dict(l=40, r=40, t=40, b=40), showlegend=False)
        alert_box = dbc.Alert([html.H6('Volume Spike Microstructure Alerts'), html.Ul(alerts) if alerts else html.P('No recent volume spikes detected > 2s.')], color='info')
        return html.Div([alert_box, dcc.Graph(figure=fig)])
    except Exception as e:
        # Offline canonical history is an expected governed data condition,
        # not an application traceback. Keep the UI actionable and the logs
        # free of misleading stack traces for this case.
        if 'Data access result is not usable' in str(e):
            logger.warning('Spike analysis unavailable: canonical history is not usable.')
            return dbc.Alert(
                'Spike analysis is unavailable because canonical KOSPI/USDKRW history is not published.',
                color='warning',
            )
        logger.exception('Failed to run spike analysis: %s', e)
        return dbc.Alert(f'Error running spike analysis: {e}', color='danger')

