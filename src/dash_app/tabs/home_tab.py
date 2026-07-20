from dash import html, dcc
import dash_mantine_components as dmc
from dash_iconify import DashIconify
import pandas as pd
import datetime as _dt
from src.dashboard.engines.portfolio_engine import PortfolioEngine

def create_kpi_card(title, value, icon, color):
    return dmc.Card(
        withBorder=True,
        shadow="sm",
        radius="md",
        p="lg",
        children=[
            dmc.Group([
                dmc.ThemeIcon(
                    DashIconify(icon=icon, width=24),
                    size=48,
                    radius="md",
                    color=color,
                    variant="light"
                ),
                html.Div([
                    dmc.Text(title, size="sm", c="dimmed", fw=500, tt="uppercase"),
                    dmc.Text(value, size="xl", fw=700, mt=5)
                ])
            ], align="center")
        ]
    )

def layout():
    # Fetch Live Data
    try:
        engine = PortfolioEngine()
        ports = engine.get_portfolios()
        num_ports = len(ports) if ports is not None else 0
        
        # Positions
        try:
            pos_df = engine.get_positions(1)
            num_positions = len(pos_df[pos_df['quantity'] != 0]) if pos_df is not None else 0
        except:
            num_positions = 0
            
    except Exception:
        num_ports, num_positions = 0, 0
        
    try:
        from src.dashboard.engines.macro_monitor_engine import MacroMonitorEngine
        regime_df = MacroMonitorEngine.get_regime_probabilities(30)
        current_regime = regime_df['Dominant_Regime'].iloc[-1] if not regime_df.empty else "Unknown"
    except Exception:
        current_regime = "Unknown"
        
    try:
        from src.dash_app.tabs.signal_radar_tab import load_signals
        active_signals = len(load_signals())
    except:
        active_signals = 0

    return dmc.Container([
        dmc.Group([
            DashIconify(icon="fluent-emoji:high-voltage", width=40),
            dmc.Title("Pikachu Command Center", order=1, c="yellow")
        ], mb="xl"),
        
        dmc.Text("Global cross-asset quantitative trading & research platform.", c="dimmed", size="lg", mb="xl"),
        
        dmc.SimpleGrid(
            cols={"base": 1, "sm": 2, "lg": 4},
            spacing="lg",
            children=[
                create_kpi_card("Active Strategies", str(active_signals), "akar-icons:rocket", "blue"),
                create_kpi_card("Positions", str(num_positions), "akar-icons:briefcase", "green"),
                create_kpi_card("Portfolios", str(num_ports), "akar-icons:bell", "red"),
                create_kpi_card("Macro Regime", str(current_regime), "akar-icons:arrow-down-right", "orange"),
            ]
        ),
    
    dmc.Divider(my="xl", variant="dashed"),
    
    dmc.Title("Quick Navigation", order=3, mb="md"),
    
    dmc.SimpleGrid(
        cols={"base": 1, "sm": 2, "lg": 3},
        spacing="md",
        children=[
            dmc.Card(
                withBorder=True, radius="md",
                children=[
                    dmc.Group([DashIconify(icon="akar-icons:globe", color="#4dabf7"), dmc.Text("Macro Monitor", fw=600)]),
                    dmc.Text("Analyze business cycles, inflation, and FCI regimes.", size="sm", c="dimmed", mt="sm"),
                    dcc.Link(dmc.Button("Go", variant="light", color="blue", fullWidth=True, mt="md"), href="/macro-monitor")
                ]
            ),
            dmc.Card(
                withBorder=True, radius="md",
                children=[
                    dmc.Group([DashIconify(icon="akar-icons:search", color="#51cf66"), dmc.Text("FX Trade Scanner", fw=600)]),
                    dmc.Text("Scan for highest yielding FX carry and volatility targets.", size="sm", c="dimmed", mt="sm"),
                    dcc.Link(dmc.Button("Go", variant="light", color="green", fullWidth=True, mt="md"), href="/trade-scanner")
                ]
            ),
            dmc.Card(
                withBorder=True, radius="md",
                children=[
                    dmc.Group([DashIconify(icon="akar-icons:calendar", color="#fcc419"), dmc.Text("Scenario Planner", fw=600)]),
                    dmc.Text("Shock portfolios across historical and custom stress tests.", size="sm", c="dimmed", mt="sm"),
                    dcc.Link(dmc.Button("Go", variant="light", color="yellow", fullWidth=True, mt="md"), href="/scenario")
                ]
            ),
        ])
    ], fluid=True, mt="xl")
