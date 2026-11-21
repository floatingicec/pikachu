import dash
from dash import html, dcc, dash_table, Input, Output, State, callback, no_update
from src.dash_app.components.perspective_grid import PerspectiveDataTable
import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px

def compute_cfets_content():
    import numpy as np
    from src.pricing.bfix_engine import BASKET_WEIGHTS
    
    cfets_idx = pd.Series(dtype=float)
    df_cny = pd.DataFrame()
    try:
        from src.analytics.engines.cfets_engine import CFETSEngine
        df_raw = CFETSEngine.fetch_raw_prices()
        if not df_raw.empty:
            df_cny, df_raw_wide = CFETSEngine.pivot_and_convert(df_raw)
            cfets_idx = CFETSEngine.compute_cfets_index(df_cny)
    except Exception:
        pass

    if cfets_idx.empty or len(cfets_idx) < 2:
        return dbc.Alert(
            "DataStatus.UNAVAILABLE: CFETS RMB historical market data is unpopulated or insufficient in Unified DAO. "
            "Trigger data ingestion to view live fixing index attribution.",
            color="warning",
            className="my-3",
        )

    curr_val = float(cfets_idx.iloc[-1])
    prev_val = float(cfets_idx.iloc[-2]) if len(cfets_idx) > 1 else curr_val
    chg = curr_val - prev_val
    pct_chg = (chg / prev_val * 100) if prev_val != 0 else 0.0
    
    val_1y_ago = float(cfets_idx.iloc[-252]) if len(cfets_idx) > 252 else float(cfets_idx.iloc[0])
    pct_chg_1y = ((curr_val - val_1y_ago) / val_1y_ago * 100) if val_1y_ago != 0 else 0.0

    metrics = dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("CFETS RMB INDEX", className="text-muted"),
            html.H3(f"{curr_val:.2f}"),
            html.Small(f"{chg:+.2f} ({pct_chg:+.2f}%)", style={"color": "#00c853" if chg > 0 else "#ff1744"})
        ])), width=4),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("1-YEAR CHANGE", className="text-muted"),
            html.H3(f"{pct_chg_1y:+.2f}%", style={"color": "#00c853" if pct_chg_1y > 0 else "#ff1744"})
        ])), width=4),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("CURRENCY PAIRS", className="text-muted"),
            html.H3(len(BASKET_WEIGHTS))
        ])), width=4),
    ], className="mb-4")
    
    # Weight Pie Chart
    pie_fig = go.Figure(data=[go.Pie(
        labels=list(BASKET_WEIGHTS.keys()),
        values=list(BASKET_WEIGHTS.values()),
        hole=.3,
        textinfo='label+percent'
    )])
    pie_fig.update_layout(title="2024 CFETS Weights", height=350, template="plotly_dark", margin=dict(l=20, r=20, t=40, b=20))
    
    # Index Chart
    idx_fig = go.Figure()
    idx_fig.add_trace(go.Scatter(x=cfets_idx.index, y=cfets_idx.values, mode="lines", name="CFETS RMB", line=dict(color="#e53935", width=2)))
    idx_fig.update_layout(title="CFETS RMB Index (Historical)", height=400, template="plotly_dark", yaxis_title="Index (Base=100)")
    
    # Contribution Table
    contrib_data = []
    for pair, weight in BASKET_WEIGHTS.items():
        if not df_cny.empty and pair in df_cny.columns:
            series = df_cny[pair].dropna()
            if len(series) > 21:
                cur_rt = series.iloc[-1]
                m1_rt = series.iloc[-21]
                ret = (cur_rt - m1_rt) / m1_rt
                w_contrib = ret * weight * 100
                contrib_data.append({
                    "Currency": pair.replace("CNY", ""),
                    "Weight": f"{weight:.2%}",
                    "1M Return": f"{ret:.2%}",
                    "Index Contrib (bps)": round(w_contrib * 100, 1)
                })
        else:
            contrib_data.append({
                "Currency": pair.replace("CNY", ""),
                "Weight": f"{weight:.2%}",
                "1M Return": "N/A",
                "Index Contrib (bps)": np.nan
            })
                
    contrib_df = pd.DataFrame(contrib_data).sort_values("Index Contrib (bps)", ascending=False)
    
    table = PerspectiveDataTable(
        data=contrib_df.to_dict('records'),
        columns=[
            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if contrib_df[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
            for i in contrib_df.columns
        ],
        style_table={'overflowX': 'auto', 'maxHeight': '350px', 'overflowY': 'auto'},
        style_cell={'textAlign': 'left'},
        style_header={'backgroundColor': 'rgb(30, 30, 30)', 'color': 'white'},
        style_data={'backgroundColor': 'rgb(50, 50, 50)', 'color': 'white'},
        style_data_conditional=[
            {'if': {'filter_query': '{Index Contrib (bps)} > 0', 'column_id': 'Index Contrib (bps)'}, 'color': '#00c853'},
            {'if': {'filter_query': '{Index Contrib (bps)} < 0', 'column_id': 'Index Contrib (bps)'}, 'color': '#ff1744'},
        ]
    )

    return html.Div([
        metrics,
        dbc.Row([
            dbc.Col(dcc.Graph(id="cfets-history-chart", figure=idx_fig), width=8),
            dbc.Col(dcc.Graph(id="cfets-weights-pie", figure=pie_fig), width=4),
        ], className="mb-4"),
        html.H5("1M Return Contribution"),
        table
    ])


@callback(
    Output("cfets-output-container", "children"),
    Input("cfets-refresh-btn", "n_clicks"),
    prevent_initial_call=True
)
def compute_cfets(n_clicks):
    if not n_clicks:
        return no_update
    return compute_cfets_content()


import dash
from dash import html, dcc, dash_table, Input, Output, State, callback, no_update
import dash_bootstrap_components as dbc
import pandas as pd
import numpy as np
import plotly.graph_objects as go
import plotly.express as px
from datetime import date, timedelta

from src.analytics.engines.currency_basket_engine import (
    CurrencyBasketEngine,
    BASKET_DEFINITIONS,
)

DEFAULT_TENORS = ['1M', '3M', '6M', '12M']


def compute_cfets_content():
    from src.pricing.bfix_engine import BASKET_WEIGHTS
    
    cfets_idx = pd.Series(dtype=float)
    df_cny = pd.DataFrame()
    try:
        from src.analytics.engines.cfets_engine import CFETSEngine
        df_raw = CFETSEngine.fetch_raw_prices()
        if not df_raw.empty:
            df_cny, df_raw_wide = CFETSEngine.pivot_and_convert(df_raw)
            cfets_idx = CFETSEngine.compute_cfets_index(df_cny)
    except Exception:
        pass

    if cfets_idx.empty or len(cfets_idx) < 2:
        return dbc.Alert(
            "DataStatus.UNAVAILABLE: CFETS RMB historical market data is unpopulated or insufficient in Unified DAO. "
            "Trigger data ingestion to view live fixing index attribution.",
            color="warning",
            className="my-3",
        )

    curr_val = float(cfets_idx.iloc[-1])
    prev_val = float(cfets_idx.iloc[-2]) if len(cfets_idx) > 1 else curr_val
    chg = curr_val - prev_val
    pct_chg = (chg / prev_val * 100) if prev_val != 0 else 0.0
    
    val_1y_ago = float(cfets_idx.iloc[-252]) if len(cfets_idx) > 252 else float(cfets_idx.iloc[0])
    pct_chg_1y = ((curr_val - val_1y_ago) / val_1y_ago * 100) if val_1y_ago != 0 else 0.0

    metrics = dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("CFETS RMB INDEX", className="text-muted"),
            html.H3(f"{curr_val:.2f}"),
            html.Small(f"{chg:+.2f} ({pct_chg:+.2f}%)", style={"color": "#00c853" if chg > 0 else "#ff1744"})
        ])), width=4),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("1-YEAR CHANGE", className="text-muted"),
            html.H3(f"{pct_chg_1y:+.2f}%", style={"color": "#00c853" if pct_chg_1y > 0 else "#ff1744"})
        ])), width=4),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("CURRENCY PAIRS", className="text-muted"),
            html.H3(len(BASKET_WEIGHTS))
        ])), width=4),
    ], className="mb-4")
    
    # Weight Pie Chart
    pie_fig = go.Figure(data=[go.Pie(
        labels=list(BASKET_WEIGHTS.keys()),
        values=list(BASKET_WEIGHTS.values()),
        hole=.3,
        textinfo='label+percent'
    )])
    pie_fig.update_layout(title="2024 CFETS Weights", height=350, template="plotly_dark", margin=dict(l=20, r=20, t=40, b=20))
    
    # Index Chart
    idx_fig = go.Figure()
    idx_fig.add_trace(go.Scatter(x=cfets_idx.index, y=cfets_idx.values, mode="lines", name="CFETS RMB", line=dict(color="#e53935", width=2)))
    idx_fig.update_layout(title="CFETS RMB Index (Historical)", height=400, template="plotly_dark", yaxis_title="Index (Base=100)")
    
    # Contribution Table
    contrib_data = []
    for pair, weight in BASKET_WEIGHTS.items():
        if not df_cny.empty and pair in df_cny.columns:
            series = df_cny[pair].dropna()
            if len(series) > 21:
                cur_rt = series.iloc[-1]
                m1_rt = series.iloc[-21]
                ret = (cur_rt - m1_rt) / m1_rt
                w_contrib = ret * weight * 100
                contrib_data.append({
                    "Currency": pair.replace("CNY", ""),
                    "Weight": f"{weight:.2%}",
                    "1M Return": f"{ret:.2%}",
                    "Index Contrib (bps)": round(w_contrib * 100, 1)
                })
        else:
            contrib_data.append({
                "Currency": pair.replace("CNY", ""),
                "Weight": f"{weight:.2%}",
                "1M Return": "N/A",
                "Index Contrib (bps)": np.nan
            })
                
    contrib_df = pd.DataFrame(contrib_data).sort_values("Index Contrib (bps)", ascending=False)
    
    table = PerspectiveDataTable(
        data=contrib_df.to_dict('records'),
        columns=[
            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if contrib_df[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
            for i in contrib_df.columns
        ],
        style_table={'overflowX': 'auto', 'maxHeight': '350px', 'overflowY': 'auto'},
        style_cell={'textAlign': 'left'},
        style_header={'backgroundColor': 'rgb(30, 30, 30)', 'color': 'white'},
        style_data={'backgroundColor': 'rgb(50, 50, 50)', 'color': 'white'},
        style_data_conditional=[
            {'if': {'filter_query': '{Index Contrib (bps)} > 0', 'column_id': 'Index Contrib (bps)'}, 'color': '#00c853'},
            {'if': {'filter_query': '{Index Contrib (bps)} < 0', 'column_id': 'Index Contrib (bps)'}, 'color': '#ff1744'},
        ]
    )

    return html.Div([
        metrics,
        dbc.Row([
            dbc.Col(dcc.Graph(id="cfets-history-chart", figure=idx_fig), width=8),
            dbc.Col(dcc.Graph(id="cfets-weights-pie", figure=pie_fig), width=4),
        ], className="mb-4"),
        html.H5("1M Return Contribution"),
        table
    ])


@callback(
    Output("cfets-output-container", "children"),
    Input("cfets-refresh-btn", "n_clicks"),
    prevent_initial_call=True
)
def compute_cfets(n_clicks):
    if not n_clicks:
        return no_update
    return compute_cfets_content()


# -----------------------------------------------------------------------------
# Regional Currency Basket & Forward Monitor (CFETS, SGD, THB, TWD)
# -----------------------------------------------------------------------------

@callback(
    Output("basket-weights-editor-table", "data"),
    Input("basket-weights-selector", "value"),
    Input("basket-weights-reset-btn", "n_clicks"),
    Input("basket-weights-normalize-btn", "n_clicks"),
    Input("basket-weights-add-row-btn", "n_clicks"),
    State("basket-weights-editor-table", "data"),
    State("basket-weights-new-ccy", "value"),
    State("basket-weights-new-weight", "value"),
    prevent_initial_call=True
)
def manage_basket_weights(basket_key, n_reset, n_norm, n_add, current_data, new_ccy, new_weight):
    ctx = dash.callback_context
    triggered_id = ctx.triggered[0]["prop_id"].split(".")[0] if ctx.triggered else ""

    current_data = current_data or []

    if triggered_id == "basket-weights-add-row-btn":
        # Add new row from inputs or default empty row
        ccy_to_add = str(new_ccy or "USD").strip().upper()
        weight_to_add = float(new_weight) if new_weight is not None else 5.0
        return current_data + [{"Currency": ccy_to_add, "Weight (%)": weight_to_add}]

    if triggered_id == "basket-weights-normalize-btn" and current_data:
        # Scale sum of weights to 100%
        valid_rows = []
        total_w = 0.0
        for r in current_data:
            try:
                w = float(r.get("Weight (%)", 0.0))
                total_w += w
                valid_rows.append((r.get("Currency", ""), w))
            except Exception:
                pass
        if total_w > 0:
            return [{"Currency": ccy, "Weight (%)": round((w / total_w) * 100.0, 2)} for ccy, w in valid_rows]
        return current_data

    # Load default weights for chosen basket (checking custom_baskets first)
    try:
        from src.data.basket_manager import load_custom_baskets
        custom_b = load_custom_baskets()
        if basket_key in custom_b:
            weights_dict = custom_b[basket_key].get('weights', {})
            return [
                {"Currency": ccy, "Weight (%)": round(float(w) * 100.0, 4)}
                for ccy, w in weights_dict.items()
            ]
    except Exception:
        pass

    b_info = BASKET_DEFINITIONS.get(basket_key, BASKET_DEFINITIONS['CFETS'])
    weights_dict = b_info['weights']
    return [
        {"Currency": ccy, "Weight (%)": round(float(w) * 100.0, 4)}
        for ccy, w in weights_dict.items()
    ]


@callback(
    Output("basket-trajectory-graph", "figure"),
    Output("basket-forward-curve-graph", "figure"),
    Output("basket-components-ts-graph", "figure"),
    Output("basket-forward-summary-table", "data"),
    Output("basket-metrics-container", "children"),
    Input("basket-recalculate-btn", "n_clicks"),
    State("basket-horizon-radio", "value"),
    State("basket-visible-checkboxes", "value"),
    State("basket-base-date-cfets", "date"),
    State("basket-base-date-sgd", "date"),
    State("basket-base-date-thb", "date"),
    State("basket-base-date-twd", "date"),
    State("basket-forward-tenors-checklist", "value"),
    State("basket-weights-selector", "value"),
    State("basket-weights-editor-table", "data"),
)
def update_currency_baskets(
    n_clicks, horizon_days,
    visible_baskets,
    date_cfets, date_sgd, date_thb, date_twd,
    selected_tenors, active_basket_for_weights, edited_table_data
):
    horizon_days = int(horizon_days or 180)
    visible_baskets = list(visible_baskets or ['CFETS', 'SGD', 'THB', 'TWD'])
    selected_tenors = tuple(selected_tenors or DEFAULT_TENORS)

    # Parse edited custom weights for the active basket
    custom_w_map = {}
    if edited_table_data:
        total = 0.0
        parsed = {}
        for row in edited_table_data:
            ccy = str(row.get("Currency", "")).strip().upper()
            try:
                w = float(row.get("Weight (%)", 0.0)) / 100.0
                if ccy and w > 0:
                    parsed[ccy] = w
                    total += w
            except Exception:
                pass
        if total > 0:
            custom_w_map = {c: w / total for c, w in parsed.items()}

    # Fetch spot rates from Unified DAO
    extra_ccys = list(custom_w_map.keys()) if custom_w_map else []
    try:
        df_spots = CurrencyBasketEngine.fetch_spot_rates(
            lookback_days=horizon_days,
            extra_currencies=extra_ccys
        )
    except Exception as e:
        empty_fig = go.Figure()
        empty_fig.update_layout(
            template="plotly_dark",
            title=f"DataStatus.UNAVAILABLE: {e}",
            annotations=[dict(text="Market rates unavailable in DAO", showarrow=False, xref="paper", yref="paper", x=0.5, y=0.5)]
        )
        return empty_fig, empty_fig, empty_fig, [], dbc.Alert(f"DataStatus.UNAVAILABLE: {e}", color="danger")

    # Compute geometric basket series for all 4 currencies
    base_dates = {
        'CFETS': date_cfets,
        'SGD': date_sgd,
        'THB': date_thb,
        'TWD': date_twd,
    }

    basket_series_dict = {}
    colors = {'CFETS': '#ff1744', 'SGD': '#00e5ff', 'THB': '#ff9100', 'TWD': '#00e676'}

    traj_fig = go.Figure()

    for b_key in ['CFETS', 'SGD', 'THB', 'TWD']:
        if b_key not in visible_baskets:
            continue
        w_dict = custom_w_map if (b_key == active_basket_for_weights and custom_w_map) else None
        b_series = CurrencyBasketEngine.compute_basket_series(
            usd_rates=df_spots,
            basket_key=b_key,
            custom_weights=w_dict,
            base_date=base_dates.get(b_key),
        )
        if not b_series.empty:
            basket_series_dict[b_key] = b_series
            traj_fig.add_trace(go.Scatter(
                x=b_series.index,
                y=b_series.values,
                mode='lines',
                name=f"{b_key} Basket",
                line=dict(color=colors.get(b_key, '#ffffff'), width=2.5)
            ))

    traj_fig.add_hline(y=100.0, line_dash="dash", line_color="gray", annotation_text="Base 100.0 Anchor")
    traj_fig.update_layout(
        title=f"Asian Currency Baskets — Geometric Trajectory ({horizon_days}D Horizon, User-Anchored to 100.0)",
        height=420,
        template="plotly_dark",
        xaxis_title="Date",
        yaxis_title="Basket Level (Anchor = 100.0)",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        margin=dict(l=40, r=40, t=60, b=40)
    )

    # Build individual constituent time-series chart (% change over horizon)
    ts_fig = go.Figure()
    # Pick the top constituent currencies across the active basket or core peers
    active_b_info = BASKET_DEFINITIONS.get(active_basket_for_weights, BASKET_DEFINITIONS['CFETS'])
    target_weights = custom_w_map if custom_w_map else active_b_info['weights']
    top_ccys = sorted(target_weights.keys(), key=lambda c: target_weights.get(c, 0.0), reverse=True)[:8]

    # Include key regional peers if not present
    for must_have in ['CNY', 'SGD', 'THB', 'TWD', 'USD', 'EUR', 'JPY']:
        if must_have in df_spots.columns and must_have not in top_ccys:
            top_ccys.append(must_have)

    palette = px.colors.qualitative.Plotly
    for idx, ccy in enumerate(top_ccys):
        if ccy in df_spots.columns:
            s_usd = df_spots[ccy].dropna()
            if len(s_usd) >= 2:
                # Normalize to % change from start of horizon
                t0_val = float(s_usd.iloc[0])
                if t0_val > 0:
                    pct_series = ((s_usd / t0_val) - 1.0) * 100.0
                    ts_fig.add_trace(go.Scatter(
                        x=pct_series.index,
                        y=pct_series.values,
                        mode='lines',
                        name=f"{ccy} vs USD (% chg)",
                        line=dict(color=palette[idx % len(palette)], width=1.8)
                    ))

    ts_fig.add_hline(y=0.0, line_dash="dash", line_color="gray")
    ts_fig.update_layout(
        title=f"Constituent Currencies Time Series (% Change vs USD over {horizon_days}D)",
        height=420,
        template="plotly_dark",
        xaxis_title="Date",
        yaxis_title="Cumulative Return (%)",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        margin=dict(l=40, r=40, t=60, b=40)
    )

    # Build forward term structure curves from fx_forwards
    fwd_fig = go.Figure()
    summary_table_rows = []

    for b_key in ['CFETS', 'SGD', 'THB', 'TWD']:
        if b_key not in visible_baskets:
            continue
        w_dict = custom_w_map if (b_key == active_basket_for_weights and custom_w_map) else None
        fwd_res = CurrencyBasketEngine.fetch_basket_forward_curve(
            basket_key=b_key,
            custom_weights=w_dict,
            tenors=selected_tenors,
        )
        curve = fwd_res.get('curve', [])
        if curve:
            x_tenors = ['Spot'] + [item['tenor'] for item in curve]
            y_levels = [100.0] + [item['forward_level'] for item in curve]

            fwd_fig.add_trace(go.Scatter(
                x=x_tenors,
                y=y_levels,
                mode='lines+markers',
                name=f"{b_key} Fwd Curve",
                line=dict(color=colors.get(b_key, '#ffffff'), width=2)
            ))

            for item in curve:
                summary_table_rows.append({
                    "Basket": b_key,
                    "Tenor": item['tenor'],
                    "Forward Level": item['forward_level'],
                    "Fwd Points (pips)": item['forward_points_pips'],
                    "Implied Carry (% p.a.)": item['implied_carry_pa'],
                })

    fwd_fig.update_layout(
        title="Basket Forward Curves Implied from Market Outrights (fx_forwards)",
        height=420,
        template="plotly_dark",
        xaxis_title="Tenor Milestone",
        yaxis_title="Implied Forward Level",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        margin=dict(l=40, r=40, t=60, b=40)
    )

    # Metric KPI cards
    metric_cols = []
    for b_key in ['CFETS', 'SGD', 'THB', 'TWD']:
        s = basket_series_dict.get(b_key)
        if s is not None and len(s) >= 2:
            latest = float(s.iloc[-1])
            start_val = float(s.iloc[0])
            cum_ret = ((latest / start_val) - 1.0) * 100.0
            metric_cols.append(
                dbc.Col(
                    dbc.Card(
                        dbc.CardBody([
                            html.Small(f"{b_key} BASKET", className="text-muted fw-bold"),
                            html.H4(f"{latest:.2f}", className="my-1"),
                            html.Span(
                                f"{cum_ret:+.2f}% ({horizon_days}d)",
                                style={"color": "#00e676" if cum_ret >= 0 else "#ff1744", "fontWeight": "bold"}
                            )
                        ]),
                        className="border-secondary"
                    ),
                    width=3
                )
            )

    metrics_row = dbc.Row(metric_cols, className="mb-3")
    return traj_fig, fwd_fig, ts_fig, summary_table_rows, metrics_row


# -----------------------------------------------------------------------------
# Forward Basket Range & Trade Idea Explorer Callback
# -----------------------------------------------------------------------------

@callback(
    Output("fwd-range-stats-strip", "children"),
    Output("fwd-basket-range-graph", "figure"),
    Output("fwd-basket-trade-idea-card", "children"),
    Input("fwd-range-basket-select", "value"),
    Input("fwd-range-tenor-select", "value"),
    Input("fwd-range-horizon-radio", "value"),
)
def update_forward_basket_range_and_trade_idea(basket_key, tenor, lookback_days):
    basket_key = basket_key or "THB"
    tenor = tenor or "6M"
    lookback_days = int(lookback_days or 180)

    # 1. Fetch forward basket time series & range stats
    ts_data = CurrencyBasketEngine.compute_forward_basket_timeseries(
        basket_key=basket_key,
        tenor=tenor,
        lookback_days=lookback_days,
    )

    if not ts_data or not ts_data.get('dates'):
        empty_fig = go.Figure()
        empty_fig.update_layout(
            template="plotly_dark",
            title="Forward Basket History Unavailable",
            annotations=[dict(text="No forward quote history found in database", showarrow=False, xref="paper", yref="paper", x=0.5, y=0.5)]
        )
        return html.Div(), empty_fig, dbc.Alert("Forward basket history unavailable.", color="warning")

    dates = ts_data['dates']
    fwd_vals = ts_data['fwd_series']
    spot_vals = ts_data['spot_series']
    stats = ts_data['range_stats']

    # 2. Build Range Statistics Strip (Min, 25%, Median, Current, 75%, Max, Z-Score)
    stats_strip = dbc.Row([
        dbc.Col([
            dbc.Card(dbc.CardBody([
                html.Small("Current Forward Level", className="text-muted text-uppercase fw-bold"),
                html.H4(f"{stats['current']:.2f}", className="text-warning mb-0"),
                html.Small(f"Percentile: {stats['percentile']:.0f}%", className="text-info fw-semibold"),
            ]), className="bg-dark border-warning text-center"),
        ], md=2),
        dbc.Col([
            dbc.Card(dbc.CardBody([
                html.Small(f"{lookback_days}D Range Low", className="text-muted text-uppercase fw-bold"),
                html.H4(f"{stats['min']:.2f}", className="text-danger mb-0"),
                html.Small("Historical Floor", className="text-muted"),
            ]), className="bg-dark border-secondary text-center"),
        ], md=2),
        dbc.Col([
            dbc.Card(dbc.CardBody([
                html.Small(f"{lookback_days}D Median Level", className="text-muted text-uppercase fw-bold"),
                html.H4(f"{stats['median']:.2f}", className="text-primary mb-0"),
                html.Small("Range Midpoint", className="text-muted"),
            ]), className="bg-dark border-secondary text-center"),
        ], md=2),
        dbc.Col([
            dbc.Card(dbc.CardBody([
                html.Small(f"{lookback_days}D Range High", className="text-muted text-uppercase fw-bold"),
                html.H4(f"{stats['max']:.2f}", className="text-success mb-0"),
                html.Small("Historical Ceiling", className="text-muted"),
            ]), className="bg-dark border-secondary text-center"),
        ], md=2),
        dbc.Col([
            dbc.Card(dbc.CardBody([
                html.Small("Statistical Z-Score", className="text-muted text-uppercase fw-bold"),
                html.H4(f"{stats['z_score']:+.2f}σ", className="text-warning mb-0" if abs(stats['z_score']) >= 1.5 else "text-light mb-0"),
                html.Small("Oversold / Extreme" if stats['z_score'] <= -1.2 else ("Overbought / Extended" if stats['z_score'] >= 1.2 else "Neutral Band"), className="text-muted"),
            ]), className="bg-dark border-secondary text-center"),
        ], md=2),
        dbc.Col([
            dbc.Card(dbc.CardBody([
                html.Small("Spot vs Fwd Basis", className="text-muted text-uppercase fw-bold"),
                html.H4(f"{(fwd_vals[-1] - spot_vals[-1]):+.2f}", className="text-info mb-0"),
                html.Small("Carry Implied Spread", className="text-muted"),
            ]), className="bg-dark border-secondary text-center"),
        ], md=2),
    ], className="g-2")

    # 3. Build Range Chart with Envelope Bands and Spot Comparison
    range_fig = go.Figure()

    # Range envelope: Max & Min fill
    range_fig.add_trace(go.Scatter(
        x=dates,
        y=[stats['max']] * len(dates),
        mode='lines',
        name=f'{lookback_days}D High ({stats["max"]:.2f})',
        line=dict(color='rgba(0, 230, 118, 0.4)', dash='dash', width=1.5),
    ))
    range_fig.add_trace(go.Scatter(
        x=dates,
        y=[stats['min']] * len(dates),
        mode='lines',
        name=f'{lookback_days}D Low ({stats["min"]:.2f})',
        line=dict(color='rgba(255, 23, 68, 0.4)', dash='dash', width=1.5),
        fill='tonexty',
        fillcolor='rgba(255, 255, 255, 0.03)',
    ))
    # Median reference line
    range_fig.add_trace(go.Scatter(
        x=dates,
        y=[stats['median']] * len(dates),
        mode='lines',
        name=f'{lookback_days}D Median ({stats["median"]:.2f})',
        line=dict(color='rgba(56, 189, 248, 0.6)', dash='dot', width=1.5),
    ))
    # Spot Basket comparison trace
    range_fig.add_trace(go.Scatter(
        x=dates,
        y=spot_vals,
        mode='lines',
        name=f'{basket_key} Spot Basket',
        line=dict(color='rgba(156, 163, 175, 0.8)', width=1.8),
    ))
    # 6M Forward Basket Main Trajectory Trace
    range_fig.add_trace(go.Scatter(
        x=dates,
        y=fwd_vals,
        mode='lines',
        name=f'{basket_key} {tenor} Forward Basket',
        line=dict(color='#ff9100' if basket_key == 'THB' else '#00e5ff', width=3.0),
    ))

    range_fig.update_layout(
        title=f"{basket_key} {tenor} Forward Basket vs Spot Trajectory with {lookback_days}D Statistical Range Bands",
        height=450,
        template="plotly_dark",
        xaxis_title="Date",
        yaxis_title="Basket Level (Base = 100.0)",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        margin=dict(l=40, r=40, t=60, b=40),
        hovermode="x unified",
    )

    # 4. Generate Quantitative Trade Idea Card
    idea = CurrencyBasketEngine.generate_forward_basket_trade_idea(
        basket_key=basket_key,
        tenor=tenor,
        lookback_days=lookback_days,
    )

    direction_color = "success" if idea.get('direction') == "LONG" else ("danger" if idea.get('direction') == "SHORT" else "info")
    badge_label = f"💡 ACTIONABLE {idea.get('direction')} TRADE IDEA"

    hedge_table_rows = [
        html.Tr([
            html.Td(h['constituent'], className="fw-bold text-info"),
            html.Td(f"{h['weight_pct']:.1f}%"),
            html.Td(h['action'], className="text-light"),
            html.Td(html.Code(h['outright_leg'], className="text-warning bg-transparent")),
        ])
        for h in idea.get('hedges', [])
    ]

    trade_card = dbc.Card([
        dbc.CardHeader([
            dbc.Badge(badge_label, color=direction_color, className="me-2 fs-6"),
            html.Span(idea.get('action'), className="fw-bold text-light fs-6 align-middle"),
        ], className="bg-transparent border-bottom border-secondary"),
        dbc.CardBody([
            dbc.Row([
                dbc.Col([
                    html.H6("Executive Trade Rationale", className="text-warning fw-bold mb-2"),
                    html.P(idea.get('rationale'), className="text-light small mb-3"),
                    dbc.Row([
                        dbc.Col([
                            html.Small("Entry Level", className="text-muted d-block"),
                            html.Span(f"{idea.get('entry'):.2f}", className="fw-bold text-light fs-5"),
                        ], width=3),
                        dbc.Col([
                            html.Small("Take-Profit Target", className="text-muted d-block"),
                            html.Span(f"{idea.get('target'):.2f} (+{idea.get('potential_gain_pct'):.1f}%)", className="fw-bold text-success fs-5"),
                        ], width=4),
                        dbc.Col([
                            html.Small("Stop-Loss (Invalidation)", className="text-muted d-block"),
                            html.Span(f"{idea.get('stop'):.2f} (-{idea.get('potential_loss_pct'):.1f}%)", className="fw-bold text-danger fs-5"),
                        ], width=3),
                        dbc.Col([
                            html.Small("Risk / Reward", className="text-muted d-block"),
                            html.Span(idea.get('risk_reward'), className="fw-bold text-warning fs-5"),
                        ], width=2),
                    ], className="p-2 rounded bg-black mb-3 border border-secondary"),
                ], md=7),
                dbc.Col([
                    html.H6("Constituent Forward Outright Hedge Composition", className="text-info fw-bold mb-2"),
                    dbc.Table([
                        html.Thead(html.Tr([
                            html.Th("Constituent"),
                            html.Th("Weight"),
                            html.Th("Hedge Action"),
                            html.Th("Contract Leg"),
                        ])),
                        html.Tbody(hedge_table_rows[:6]),
                    ], size="sm", bordered=True, hover=True, responsive=True, className="table-dark small mb-0"),
                ], md=5),
            ]),
        ]),
    ], className="border-warning shadow")

    return stats_strip, range_fig, trade_card


def layout():
    default_base_date = (date.today() - timedelta(days=180)).isoformat()
    init_weights = [
        {"Currency": ccy, "Weight (%)": round(float(w) * 100.0, 2)}
        for ccy, w in BASKET_DEFINITIONS['CFETS']['weights'].items()
    ]

    return dbc.Container([
        html.H2("🇨🇳 CFETS Model & Regional Currency Basket Monitor", className="mb-2 text-primary"),
        html.P(
            "Track geometric trade-weighted currency baskets (CFETS, SGD, THB, TWD), "
            "customize constituent weights, set independent base dates (100.0 anchor), "
            "and inspect forward curves implied from market outrights.",
            className="lead text-muted mb-4"
        ),

        # Section 1: Regional Currency Basket & Forward Monitor
        dbc.Card([
            dbc.CardHeader(html.H4("🌐 Regional Currency Basket & Implied Forward Curves", className="mb-0 text-info")),
            dbc.CardBody([
                # Control row 1: Horizon & Base Dates
                dbc.Row([
                    dbc.Col([
                        html.Label("Horizon Lookback:", className="fw-bold text-light"),
                        dbc.RadioItems(
                            id="basket-horizon-radio",
                            options=[
                                {"label": "90 Days", "value": 90},
                                {"label": "180 Days (Default)", "value": 180},
                                {"label": "1 Year (365D)", "value": 365},
                            ],
                            value=180,
                            inline=True,
                            className="mt-1"
                        )
                    ], width=4),

                    dbc.Col([
                        html.Label("CFETS Base Date (100.0):", className="fw-bold small text-danger"),
                        dcc.DatePickerSingle(
                            id="basket-base-date-cfets",
                            date=default_base_date,
                            display_format="YYYY-MM-DD",
                            className="ms-1"
                        ),
                    ], width=2),

                    dbc.Col([
                        html.Label("SGD Base Date (100.0):", className="fw-bold small text-info"),
                        dcc.DatePickerSingle(
                            id="basket-base-date-sgd",
                            date=default_base_date,
                            display_format="YYYY-MM-DD",
                            className="ms-1"
                        ),
                    ], width=2),

                    dbc.Col([
                        html.Label("THB Base Date (100.0):", className="fw-bold small text-warning"),
                        dcc.DatePickerSingle(
                            id="basket-base-date-thb",
                            date=default_base_date,
                            display_format="YYYY-MM-DD",
                            className="ms-1"
                        ),
                    ], width=2),

                    dbc.Col([
                        html.Label("TWD Base Date (100.0):", className="fw-bold small text-success"),
                        dcc.DatePickerSingle(
                            id="basket-base-date-twd",
                            date=default_base_date,
                            display_format="YYYY-MM-DD",
                            className="ms-1"
                        ),
                    ], width=2),
                ], className="mb-3 align-items-center"),

                # Control row 2: Basket Selector Checkboxes & Forward Tenors Checkboxes
                dbc.Row([
                    dbc.Col([
                        html.Label("Visible Currency Baskets (Checkboxes):", className="fw-bold text-light"),
                        dbc.Checklist(
                            id="basket-visible-checkboxes",
                            options=[
                                {"label": "🇨🇳 CFETS RMB", "value": "CFETS"},
                                {"label": "🇸🇬 Singapore SGD (S$NEER)", "value": "SGD"},
                                {"label": "🇹🇭 Thailand THB (BOT NEER)", "value": "THB"},
                                {"label": "🇹🇼 Taiwan TWD (CBC NEER)", "value": "TWD"},
                            ],
                            value=['CFETS', 'SGD', 'THB', 'TWD'],
                            inline=True,
                            switch=False,
                            className="mt-1 text-light"
                        )
                    ], width=6),

                    dbc.Col([
                        html.Label("Forward Tenors to Monitor (Checkboxes):", className="fw-bold text-light"),
                        dbc.Checklist(
                            id="basket-forward-tenors-checklist",
                            options=[
                                {"label": "1W", "value": "1W"},
                                {"label": "1M", "value": "1M"},
                                {"label": "3M", "value": "3M"},
                                {"label": "6M", "value": "6M"},
                                {"label": "12M", "value": "12M"},
                            ],
                            value=['1M', '3M', '6M', '12M'],
                            inline=True,
                            switch=False,
                            className="mt-1 text-light"
                        )
                    ], width=4),

                    dbc.Col([
                        html.Br(),
                        dbc.Button(
                            "🔄 Recalculate Baskets",
                            id="basket-recalculate-btn",
                            color="success",
                            className="w-100 fw-bold mt-1"
                        )
                    ], width=2)
                ], className="mb-4 align-items-center"),

                # Interactive Constituent & Weights Editor Accordion
                dbc.Accordion([
                    dbc.AccordionItem([
                        dbc.Row([
                            dbc.Col([
                                html.Label("Active Basket to Edit:", className="fw-bold text-light"),
                                dcc.Dropdown(
                                    id="basket-weights-selector",
                                    options=[
                                        {"label": "🇨🇳 CFETS RMB Index", "value": "CFETS"},
                                        {"label": "🇸🇬 Singapore Dollar (S$NEER)", "value": "SGD"},
                                        {"label": "🇹🇭 Thai Baht (BOT NEER)", "value": "THB"},
                                        {"label": "🇹🇼 Taiwan Dollar (CBC NEER)", "value": "TWD"},
                                    ],
                                    value="CFETS",
                                    clearable=False,
                                    className="text-dark mb-2"
                                ),
                                dbc.ButtonGroup([
                                    dbc.Button("⚖️ Normalize to 100%", id="basket-weights-normalize-btn", color="primary", size="sm"),
                                    dbc.Button("🔄 Reset Defaults", id="basket-weights-reset-btn", color="secondary", size="sm"),
                                ], className="mb-2"),
                            ], width=4),

                            dbc.Col([
                                html.Label("Editable Constituents & Percentage Weights:", className="fw-bold text-light"),
                                dash_table.DataTable(
                                    id="basket-weights-editor-table",
                                    data=init_weights,
                                    columns=[
                                        {"name": "Currency", "id": "Currency", "editable": True},
                                        {"name": "Weight (%)", "id": "Weight (%)", "editable": True, "type": "numeric"},
                                    ],
                                    editable=True,
                                    row_deletable=True,
                                    style_table={'overflowX': 'auto', 'maxHeight': '220px', 'overflowY': 'auto'},
                                    style_cell={'textAlign': 'center', 'padding': '5px'},
                                    style_header={'backgroundColor': 'rgb(30, 30, 30)', 'color': 'white', 'fontWeight': 'bold'},
                                    style_data={'backgroundColor': 'rgb(45, 45, 45)', 'color': 'white'},
                                ),
                                # Add Row Controls
                                dbc.InputGroup([
                                    dbc.InputGroupText("Add Currency:"),
                                    dbc.Input(id="basket-weights-new-ccy", placeholder="e.g. KRW, JPY, EUR", type="text", style={"maxWidth": "150px"}),
                                    dbc.InputGroupText("Weight (%):"),
                                    dbc.Input(id="basket-weights-new-weight", placeholder="5.0", type="number", step=0.1, style={"maxWidth": "100px"}),
                                    dbc.Button("➕ Add Row", id="basket-weights-add-row-btn", color="info"),
                                ], size="sm", className="mt-2 mb-1"),
                                html.Small("Tip: Type a currency & weight, click '➕ Add Row'. Click cell to edit, 'X' to delete. Use 'Normalize to 100%' when done.", className="text-muted")
                            ], width=8)
                        ])
                    ], title="⚙️ Customize Basket Constituents & Weights (Click to expand)")
                ], start_collapsed=True, className="mb-4"),

                # Loading Wrapper around dynamic content so graphs render immediately on page load
                dcc.Loading(
                    id="basket-loading-spinner",
                    type="default",
                    children=[
                        # Dynamic Metric Cards Container
                        html.Div(id="basket-metrics-container"),

                        # Charts Row 1: Baskets Geometric Trajectory & Forward Curves
                        dbc.Row([
                            dbc.Col(dcc.Graph(id="basket-trajectory-graph"), width=6),
                            dbc.Col(dcc.Graph(id="basket-forward-curve-graph"), width=6),
                        ], className="mb-4"),

                        # Charts Row 2: Underlying Constituent Currencies Time Series
                        dbc.Row([
                            dbc.Col(dcc.Graph(id="basket-components-ts-graph"), width=12),
                        ], className="mb-4"),

                        # Forward Term Structure & Implied Carry Table
                        html.H5("📊 Basket Forward Points & Implied Carry Yields", className="text-light mt-2"),
                        dash_table.DataTable(
                            id="basket-forward-summary-table",
                            columns=[
                                {"name": "Basket", "id": "Basket"},
                                {"name": "Tenor", "id": "Tenor"},
                                {"name": "Forward Level", "id": "Forward Level", "type": "numeric", "format": {"specifier": ".4f"}},
                                {"name": "Fwd Points (pips)", "id": "Fwd Points (pips)", "type": "numeric", "format": {"specifier": ".2f"}},
                                {"name": "Implied Carry (% p.a.)", "id": "Implied Carry (% p.a.)", "type": "numeric", "format": {"specifier": "+.2f"}},
                            ],
                            style_table={'overflowX': 'auto'},
                            style_cell={'textAlign': 'left', 'padding': '8px'},
                            style_header={'backgroundColor': 'rgb(30, 30, 30)', 'color': 'white', 'fontWeight': 'bold'},
                            style_data={'backgroundColor': 'rgb(45, 45, 45)', 'color': 'white'},
                            style_data_conditional=[
                                {'if': {'filter_query': '{Implied Carry (% p.a.)} > 0', 'column_id': 'Implied Carry (% p.a.)'}, 'color': '#00e676'},
                                {'if': {'filter_query': '{Implied Carry (% p.a.)} < 0', 'column_id': 'Implied Carry (% p.a.)'}, 'color': '#ff1744'},
                            ]
                        ),

                        html.Hr(className="my-4 border-secondary"),

                        # ---------------------------------------------------------
                        # Section 1.3: 6-Month Forward Basket Range & Trade Idea Explorer
                        # ---------------------------------------------------------
                        html.Div([
                            html.Div([
                                html.Span("🎯 ", style={"fontSize": "1.5rem"}),
                                html.H4("Forward Basket Range & Trade Idea Explorer (6M Tenor)", className="d-inline-block text-warning me-3"),
                                dbc.Badge("Live Quantitative Trade Ideation", color="info", className="align-middle"),
                            ], className="mb-2"),
                            html.P(
                                "Historical 180-day time series tracking of the forward basket trajectory against spot, "
                                "statistical trading range bands (Min, Median, Max, ±1.5σ), and automated trade structure recommendation.",
                                className="small text-muted mb-3"
                            ),

                            # Controls
                            dbc.Row([
                                dbc.Col([
                                    dbc.Label("Select Target Basket for Trade Idea", className="small text-muted fw-bold"),
                                    dcc.Dropdown(
                                        id="fwd-range-basket-select",
                                        options=[
                                            {"label": "🇹🇭 Thai Baht (THB NEER Basket)", "value": "THB"},
                                            {"label": "🇸🇬 Singapore Dollar (SGD S$NEER Basket)", "value": "SGD"},
                                            {"label": "🇨🇳 CFETS RMB Index", "value": "CFETS"},
                                            {"label": "🇹🇼 Taiwan Dollar (TWD NEER Basket)", "value": "TWD"},
                                        ],
                                        value="THB",
                                        clearable=False,
                                        className="text-dark",
                                    ),
                                ], md=4),
                                dbc.Col([
                                    dbc.Label("Forward Tenor", className="small text-muted fw-bold"),
                                    dcc.Dropdown(
                                        id="fwd-range-tenor-select",
                                        options=[
                                            {"label": "6-Month Forward (6M) ⭐", "value": "6M"},
                                            {"label": "3-Month Forward (3M)", "value": "3M"},
                                            {"label": "12-Month Forward (12M)", "value": "12M"},
                                            {"label": "1-Month Forward (1M)", "value": "1M"},
                                        ],
                                        value="6M",
                                        clearable=False,
                                        className="text-dark",
                                    ),
                                ], md=3),
                                dbc.Col([
                                    dbc.Label("Lookback Window", className="small text-muted fw-bold"),
                                    dbc.RadioItems(
                                        id="fwd-range-horizon-radio",
                                        options=[
                                            {"label": "90 Days", "value": 90},
                                            {"label": "180 Days (6M)", "value": 180},
                                            {"label": "1 Year", "value": 365},
                                        ],
                                        value=180,
                                        inline=True,
                                        className="mt-2 text-light",
                                    ),
                                ], md=5),
                            ], className="g-2 mb-3"),

                            # Range Statistics Metric Strip
                            html.Div(id="fwd-range-stats-strip", className="mb-3"),

                            # Chart: 6M Forward Basket vs Spot Trajectory & Range Envelopes
                            dcc.Graph(id="fwd-basket-range-graph", className="mb-4"),

                            # Trade Idea Recommendation Card
                            html.Div(id="fwd-basket-trade-idea-card"),
                        ], className="p-3 rounded bg-dark border border-warning shadow-sm mt-4"),
                    ]
                )
            ])
        ], className="mb-5 border-primary shadow"),

        # Section 2: Original Official CFETS Detailed Breakdown
        dbc.Card([
            dbc.CardHeader(html.H4("🏛️ Official CFETS Benchmark Replication & Fix Attribution", className="mb-0 text-light")),
            dbc.CardBody([
                dbc.Button("🔄 Recalculate Official CFETS", id="cfets-refresh-btn", color="outline-primary", className="mb-3"),
                dcc.Loading([
                    html.Div(id="cfets-output-container")
                ])
            ])
        ], className="border-secondary")
    ], fluid=True, className="mt-4")


