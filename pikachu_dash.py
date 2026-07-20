import ssl
import os

_original_create_default_context = ssl.create_default_context

def _patched_create_default_context(purpose=None, *, cafile=None, capath=None, cadata=None):
    try:
        return _original_create_default_context(purpose, cafile=cafile, capath=capath, cadata=cadata)
    except ssl.SSLError:
        ctx = ssl._create_unverified_context(cafile=cafile, capath=capath, cadata=cadata)
        return ctx

ssl.create_default_context = _patched_create_default_context

import dash
from dash import html
import dash_bootstrap_components as dbc
from dash.dependencies import Input, Output, State
from src.dash_app.app import app
from src.dash_app.layout import get_layout
from src.dash_app.tabs import home_tab, fx_carry_tab, macro_surprise_tab, macro_scoring_tab, macro_monitor_tab, commodity_tab, macro_alert_tab
from src.dash_app.tabs import portfolio_tab, ai_command_center_tab, llm_tab
from src.dash_app.tabs import rates_tab, curve_hub_tab, curve_monitor_tab
from src.dash_app.tabs import backtest_tab, event_study_tab
from src.dash_app.tabs import fxvol_tab, vol_lab_tab
from src.dash_app.tabs import ai_reference_library_tab, trade_idea_funnel_tab, tagents_tab
from src.dash_app.tabs import quantlib_tab, monte_carlo_tab, scenario_tab
from src.dash_app.tabs import cross_asset_tab, signal_radar_tab, kronos_tab, cta_analysis_tab, seasonality_tab
from src.dash_app.tabs import cfets_tab, quantamental_tab, demark_tab, rates_rv_scanner_tab, equity_tab
from src.dash_app.tabs import cb_policy_tab, bond_issuance_tab, trade_scanner_tab, trade_expression_tab, pikachu_pretrade_tabs, xva_tab
from src.dash_app.tabs import database_tab, data_ingestion_tab, variable_workshop_tab, pdf_to_md_tab, obsidian_tab, vision_quant_tab, bfix_tab

app.layout = get_layout()

@app.callback(Output('page-content', 'children'),
              [Input('url', 'pathname')])
def display_page(pathname):
    if pathname == '/':
        return home_tab.layout()
    elif pathname == '/fx-carry':
        return fx_carry_tab.layout
    elif pathname == '/bfix':
        return bfix_tab.layout
    elif pathname == '/macro-surprise':
        return macro_surprise_tab.layout
    elif pathname == '/macro-scoring':
        return macro_scoring_tab.layout
    elif pathname == '/macro-monitor':
        return macro_monitor_tab.layout
    elif pathname == '/commodity':
        return commodity_tab.layout
    elif pathname == '/macro-alert':
        return macro_alert_tab.layout
    elif pathname == '/portfolio':
        return portfolio_tab.layout
    elif pathname == '/ai-command':
        return ai_command_center_tab.layout
    elif pathname == '/llm':
        return llm_tab.layout
    elif pathname == '/rates':
        return rates_tab.layout
    elif pathname == '/curve-hub':
        return curve_hub_tab.layout
    elif pathname == '/curve-monitor':
        return curve_monitor_tab.layout
    elif pathname == '/backtest':
        return backtest_tab.layout
    elif pathname == '/event-study':
        return event_study_tab.layout
    elif pathname == '/fxvol':
        return fxvol_tab.layout()
    elif pathname == '/vol-lab':
        return vol_lab_tab.layout
    elif pathname == "/ai-reference":
        return ai_reference_library_tab.layout
    elif pathname == "/idea-funnel":
        return trade_idea_funnel_tab.layout
    elif pathname == "/tagents":
        return tagents_tab.layout
    elif pathname == '/quantlib':
        return quantlib_tab.layout()
    elif pathname == '/xva':
        return xva_tab.layout
    elif pathname == "/monte-carlo":
        return monte_carlo_tab.layout()
    elif pathname == "/scenario":
        return scenario_tab.layout()
    elif pathname == "/cross-asset":
        return cross_asset_tab.layout()
    elif pathname == "/signals":
        return signal_radar_tab.layout()
    elif pathname == "/kronos":
        return kronos_tab.layout()
    elif pathname == "/cta":
        return cta_analysis_tab.layout()
    elif pathname == "/seasonality":
        return seasonality_tab.layout()
    elif pathname == "/cfets":
        return cfets_tab.layout()
    elif pathname == "/quantamental":
        return quantamental_tab.layout()
    elif pathname == "/demark":
        return demark_tab.layout()
    elif pathname == "/rates-rv":
        return rates_rv_scanner_tab.layout()
    elif pathname == "/equity":
        return equity_tab.layout()
    elif pathname == "/cb-policy":
        return cb_policy_tab.layout()
    elif pathname == "/bond-issuance":
        return bond_issuance_tab.layout()
    elif pathname == "/trade-scanner":
        return trade_scanner_tab.layout()
    elif pathname == "/trade-expression":
        return trade_expression_tab.layout()
    elif pathname == "/pretrade":
        return pikachu_pretrade_tabs.layout()
    elif pathname == "/database":
        return database_tab.layout()
    elif pathname == "/data-ingestion":
        return data_ingestion_tab.layout()
    elif pathname == "/variable-workshop":
        return variable_workshop_tab.layout
    elif pathname == "/pdf-parser":
        return pdf_to_md_tab.layout()
    elif pathname == "/obsidian":
        return obsidian_tab.layout()
    elif pathname == "/vision":
        return vision_quant_tab.layout()
    return html.Div(
        [
            html.H1("404: Not found", className="text-danger"),
            html.Hr(),
            html.P(f"The pathname {pathname} was not recognised...")
        ])

# Example global notification hook
@app.callback(
    Output("global-notifications", "children"),
    Input("url", "pathname"),
    prevent_initial_call=True
)
def handle_route_change_notification(pathname):
    # This acts as a global hook. We can extend it to listen to other triggers.
    if pathname == "/":
        return dbc.Toast(
            "Welcome back to Pikachu Command Center.",
            id="toast-welcome",
            header="System Online",
            is_open=True,
            dismissable=True,
            icon="success",
            duration=4000,
            style={"position": "fixed", "top": 66, "right": 10, "width": 350, "zIndex": 1050},
        )
    return dash.no_update


@app.callback(
    Output("global-state", "data"),
    Input("master-ticker", "value"),
    State("global-state", "data")
)
def update_global_state(ticker, current_data):
    data = current_data or {}
    if ticker:
        data["master_ticker"] = ticker.upper()
    return data

def _dash_debug_enabled():
    return os.getenv("DASH_DEBUG", "").strip().lower() in {"1", "true", "yes", "on"}


if __name__ == '__main__':
    app.run(debug=_dash_debug_enabled(), port=int(os.getenv("DASH_PORT", "8050")))


@app.callback(
    dash.dependencies.Output("sidebar-status-card", "children"),
    dash.dependencies.Input("status-interval", "n_intervals")
)
def update_status_card(n):
    from src.dashboard.utils import get_services_status
    from dash import html
    
    status = get_services_status()
    sql_icon = "🟢" if status["sql"] else "🔴"
    bbg_icon = "🟢" if status["bloomberg"] else "🔴"
    wind_icon = "🟢" if status["wind"] else "🔴"
    
    return html.Div([
        html.Div("📶 DataHub Status", style={
            'fontSize': '0.85em', 'fontWeight': 'bold', 'color': '#ffc107', 
            'marginBottom': '8px', 'textTransform': 'uppercase', 'letterSpacing': '0.5px'
        }),
        html.Div([
            html.Span("SQL Server"), 
            html.Span(f"{sql_icon} {'Online' if status['sql'] else 'Offline'}", style={'fontWeight': 'bold'})
        ], style={'fontSize': '0.85em', 'display': 'flex', 'justifyContent': 'space-between', 'marginBottom': '4px', 'color': '#C1C2C5'}),
        html.Div([
            html.Span("Bloomberg"), 
            html.Span(f"{bbg_icon} {'Online' if status['bloomberg'] else 'Offline'}", style={'fontWeight': 'bold'})
        ], style={'fontSize': '0.85em', 'display': 'flex', 'justifyContent': 'space-between', 'marginBottom': '4px', 'color': '#C1C2C5'}),
        html.Div([
            html.Span("Wind API"), 
            html.Span(f"{wind_icon} {'Online' if status['wind'] else 'Offline'}", style={'fontWeight': 'bold'})
        ], style={'fontSize': '0.85em', 'display': 'flex', 'justifyContent': 'space-between', 'color': '#C1C2C5'})
    ], style={
        'padding': '12px', 'backgroundColor': '#25262B', 'borderRadius': '6px', 
        'border': '1px solid #2C2E33', 'color': '#C1C2C5'
    })
