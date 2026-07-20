import dash
from dash import html, dcc, dash_table, Input, Output, callback
import dash_bootstrap_components as dbc
import plotly.graph_objects as go
import pandas as pd
from src.dash_app.app import cache

from src.risk.cb_policy_monitor import CBPolicyMonitor

@cache.memoize(timeout=300)
def cached_fetch_all():
    monitor = CBPolicyMonitor()
    monitor.refresh()
    return monitor

def layout():
    return dbc.Container([
        html.H2("🏦 Central Bank Policy Tracker", className="mb-4 text-primary"),
        html.P("Live monetary policy expectations, rate paths, and divergence mapping.", className="lead text-muted"),
        
        dbc.Button("Refresh Policy Data", id="cb-refresh-btn", color="primary", className="mb-4"),
        
        dcc.Loading(html.Div(id="cb-policy-output"))
    ], fluid=True, className="mt-4")


@callback(
    Output("cb-policy-output", "children"),
    Input("cb-refresh-btn", "n_clicks")
)
def fetch_cb_policy(n_clicks):
    if not n_clicks:
        return dash.no_update
    
    try:
        monitor = cached_fetch_all()
    except Exception as e:
        return html.Div(f"Error fetching CB policy: {e}", className="text-danger")

    if monitor is None:
        return html.Div("No data.", className="text-warning")

    # Fed Snapshot
    try:
        snap = monitor.get_fed_snapshot()
        if snap:
            kpi_cards = dbc.Row([
                dbc.Col(dbc.Card(dbc.CardBody([
                    html.Small("Fed Funds Rate", className="text-muted"), 
                    html.H4(f"{snap['current_rate']:.2f}%", className="text-primary"),
                    html.Small(f"Target range: {snap['current_range']}")
                ])), width=3),
                dbc.Col(dbc.Card(dbc.CardBody([
                    html.Small("Next FOMC", className="text-muted"), 
                    html.H4(snap["next_meeting"], className="text-info")
                ])), width=3),
                dbc.Col(dbc.Card(dbc.CardBody([
                    html.Small("Taylor Rule Est.", className="text-muted"), 
                    html.H4(f"{snap['taylor_rule_estimate']:.2f}%", className="text-warning"),
                    html.Small(f"Gap: {snap['taylor_rule_estimate'] - snap['current_rate']:+.2f}%")
                ])), width=3),
                dbc.Col(dbc.Card(dbc.CardBody([
                    html.Small("GDP Nowcast", className="text-muted"), 
                    html.H4(f"{snap['gdp_nowcast']:.1f}%", className="text-success"),
                    html.Small("Atlanta Fed GDPNow")
                ])), width=3),
            ], className="mb-4")
            
            labels = ["Cut 50bp", "Cut 25bp", "Hold", "Hike 25bp", "Hike 50bp"]
            probs = [
                snap.get("cut_50bp_prob", 0),
                snap.get("cut_25bp_prob", 0),
                snap.get("hold_prob", 0),
                snap.get("hike_25bp_prob", 0),
                snap.get("hike_50bp_prob", 0),
            ]
            colors = ["#ff1744", "#ffa000", "#00c853", "#ffa000", "#ff1744"]
            
            prob_cols = []
            for label, prob, color in zip(labels, probs, colors):
                prob_cols.append(dbc.Col(
                    html.Div([
                        html.Div(f"{prob:.0f}%", style={"fontSize": "24px", "fontWeight": "bold", "color": color}),
                        html.Div(label, style={"fontSize": "11px", "color": "#a0aec0"})
                    ], style={"textAlign": "center", "padding": "12px", "borderRadius": "8px", "backgroundColor": f"{color}15", "border": f"1px solid {color}40"}),
                    width=2
                ))
                
            prob_row = dbc.Row(prob_cols, className="justify-content-center mb-3")
            caption = html.Small(f"Source: {snap['source']} | Last updated: {snap['last_updated']} | Unemployment: {snap['unemployment']}% | Output gap: {snap['output_gap']:+.2f}pp", className="text-muted")
            
            fed_div = html.Div([
                html.H4("Federal Reserve — Policy Rate Snapshot"),
                html.P("Market-implied probabilities from Kalshi / Polymarket", className="text-muted"),
                kpi_cards,
                html.H5("Implied Probabilities — Next FOMC", className="mt-4"),
                prob_row,
                caption
            ])
        else:
            fed_div = html.Div("No Fed Funds data.", className="text-warning")
    except Exception as e:
        fed_div = html.Div(f"Error parsing Fed snapshot: {e}", className="text-danger")

    # Breakevens
    try:
        be_df = monitor.get_breakeven()
        if be_df is not None and not be_df.empty:
            be_fig = go.Figure()
            colors = ["#4a90d9", "#ff6b6b", "#ffa000", "#00c853", "#a855f7"]
            for i, col in enumerate(be_df.columns):
                be_fig.add_trace(go.Scatter(x=be_df.index, y=be_df[col], mode="lines", name=f"{col} Breakeven", line=dict(color=colors[i % len(colors)])))
                last_val = float(be_df[col].iloc[-1])
                last_date = be_df.index[-1]
                be_fig.add_annotation(
                    x=last_date, y=last_val, text=f"{col}: {last_val:.2f}%",
                    showarrow=True, arrowhead=2, arrowsize=1, ax=40, ay=-20 * i,
                    font=dict(size=10, color=colors[i % len(colors)])
                )
            be_fig.update_layout(title="US Breakeven Inflation Rate (%)", height=350, template="plotly_dark", yaxis_title="Breakeven Rate (%)")
            be_fig.add_hline(y=2.0, line_dash="dot", line_color="#00c853", annotation_text="Fed Target")
            
            be_table_df = be_df.tail(5).copy()
            be_table_df.index = be_table_df.index.strftime('%Y-%m-%d')
            be_table_df = be_table_df.reset_index().rename(columns={"index": "Date"})
            for col in be_df.columns:
                be_table_df[col] = be_table_df[col].apply(lambda x: f"{x:.2f}%")
            be_table = dash_table.DataTable(
                data=be_table_df.to_dict('records'), columns=[{"name": str(i), "id": str(i)} for i in be_table_df.columns],
                style_table={'overflowX': 'auto'}, style_cell={'textAlign': 'left'},
                style_header={'backgroundColor': 'rgb(30, 30, 30)', 'color': 'white'}, style_data={'backgroundColor': 'rgb(50, 50, 50)', 'color': 'white'}
            )
            be_div = html.Div([html.H4("Breakeven Inflation Trends"), html.P("Market-implied inflation expectations by tenor", className="text-muted"), dcc.Graph(figure=be_fig), be_table])
        else:
            be_div = html.Div("No Breakeven data.", className="text-warning")
    except Exception as e:
        be_div = html.Div(f"Error parsing Breakevens: {e}", className="text-danger")

    # Real Yields
    try:
        ry_df = monitor.get_real_yields()
        if ry_df is not None and not ry_df.empty:
            ry_fig = go.Figure()
            colors = ["#4a90d9", "#ff6b6b", "#ffa000", "#00c853", "#a855f7"]
            for i, col in enumerate(ry_df.columns):
                ry_fig.add_trace(go.Scatter(x=ry_df.index, y=ry_df[col], mode="lines", name=f"{col} Real", line=dict(color=colors[i % len(colors)])))
            ry_fig.update_layout(title="US Real Yields by Tenor (%)", height=350, template="plotly_dark", yaxis_title="Real Yield (%)")
            ry_fig.add_hline(y=0, line_dash="solid", line_color="#78909c")
            
            ry_table_df = ry_df.tail(5).copy()
            ry_table_df.index = ry_table_df.index.strftime('%Y-%m-%d')
            ry_table_df = ry_table_df.reset_index().rename(columns={"index": "Date"})
            for col in ry_df.columns:
                ry_table_df[col] = ry_table_df[col].apply(lambda x: f"{x:.2f}%")
            ry_table = dash_table.DataTable(
                data=ry_table_df.to_dict('records'), columns=[{"name": str(i), "id": str(i)} for i in ry_table_df.columns],
                style_table={'overflowX': 'auto'}, style_cell={'textAlign': 'left'},
                style_header={'backgroundColor': 'rgb(30, 30, 30)', 'color': 'white'}, style_data={'backgroundColor': 'rgb(50, 50, 50)', 'color': 'white'}
            )
            ry_div = html.Div([html.H4("USD Real Yields"), html.P("Nominal yield minus breakeven inflation = real yield", className="text-muted"), dcc.Graph(figure=ry_fig), ry_table])
        else:
            ry_div = html.Div("No Real Yield data.", className="text-warning")
    except Exception as e:
        ry_div = html.Div(f"Error parsing Real Yields: {e}", className="text-danger")

    # Policy Divergence
    try:
        yc = monitor.get_yield_comparison()
        div_df = monitor.get_divergence()
        
        div_children = [html.H4("Cross-Currency Policy Divergence"), html.P("Dispersion of 2Y government bond yields across currencies", className="text-muted")]
        if not yc.empty:
            yc_fig = go.Figure()
            colors_list = ["#ff1744" if v > 3 else "#ffa000" if v > 1.5 else "#00c853" for v in yc["yield_2Y_pct"]]
            yc_fig.add_trace(go.Bar(
                x=yc["ccy"] + " (" + yc["code"] + ")", y=yc["yield_2Y_pct"],
                marker_color=colors_list, text=yc["yield_2Y_pct"].round(2).astype(str) + "%", textposition="outside"
            ))
            yc_fig.update_layout(title="2Y Government Bond Yield by Currency", height=300, template="plotly_dark", yaxis_title="Yield (%)")
            div_children.append(dcc.Graph(figure=yc_fig))
            
        if not div_df.empty:
            div_fig = go.Figure()
            colors = ["#4a90d9", "#ff6b6b", "#ffa000", "#00c853", "#a855f7"]
            for col in div_df.columns:
                name = col.replace("divergence_", "")
                color_idx = ["2Y", "5Y", "10Y"].index(name) % len(colors) if name in ["2Y", "5Y", "10Y"] else -1
                line_color = colors[color_idx] if color_idx != -1 else "#78909c"
                div_fig.add_trace(go.Scatter(x=div_df.index, y=div_df[col], mode="lines", name=name, line=dict(color=line_color)))
            div_fig.update_layout(title="Cross-Currency Yield Dispersion (Std Dev %)", height=300, template="plotly_dark", yaxis_title="Std Dev (%)")
            div_children.append(dcc.Graph(figure=div_fig))
            
        if not yc.empty:
            yc_disp = yc.copy()
            yc_disp["yield_2Y_pct"] = yc_disp["yield_2Y_pct"].apply(lambda x: f"{x:.2f}%")
            yc_table = dash_table.DataTable(
                data=yc_disp.to_dict('records'), columns=[{"name": str(i), "id": str(i)} for i in yc_disp.columns],
                style_table={'overflowX': 'auto'}, style_cell={'textAlign': 'left'},
                style_header={'backgroundColor': 'rgb(30, 30, 30)', 'color': 'white'}, style_data={'backgroundColor': 'rgb(50, 50, 50)', 'color': 'white'}
            )
            div_children.append(html.Div([html.H5("Yield Comparison Details", className="mt-4"), yc_table]))
            
        if len(div_children) == 2:
            div_div = html.Div("No Policy Divergence data.", className="text-warning")
        else:
            div_div = html.Div(div_children)
    except Exception as e:
        div_div = html.Div(f"Error parsing Policy Divergence: {e}", className="text-danger")

    # OIS
    try:
        ois_df = monitor.get_ois_curve()
        if ois_df is not None and not ois_df.empty:
            ois_pct = ois_df * 100 if ois_df.max().max() < 1 else ois_df
            ois_fig = go.Figure()
            for col in ois_pct.columns:
                ois_fig.add_trace(go.Scatter(x=ois_pct.index, y=ois_pct[col], mode="lines", name=col))
            ois_fig.update_layout(title="USD OIS Swap Rates (%)", height=350, template="plotly_dark", yaxis_title="Rate (%)")
            ois_div = html.Div([html.H4("USD OIS Swap Curve"), html.P("Market-implied path for SONIA/SOFR rates", className="text-muted"), dcc.Graph(figure=ois_fig)])
        else:
            ois_div = dbc.Alert("USD OIS swap curve data is currently unavailable from the upstream provider. For the most recent implied rate path, please refer to the breakeven and real yield charts above.", color="warning")
    except Exception as e:
        ois_div = html.Div(f"Error parsing OIS: {e}", className="text-danger")


    return html.Div([
        dbc.Row([dbc.Col(fed_div, width=12)], className="mb-5"),
        dbc.Row([dbc.Col(be_div, width=6), dbc.Col(ry_div, width=6)], className="mb-5"),
        dbc.Row([dbc.Col(div_div, width=12)], className="mb-5"),
        dbc.Row([dbc.Col(ois_div, width=12)], className="mb-4"),
    ])
