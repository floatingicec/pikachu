from dash import html, dcc
import dash_mantine_components as dmc
from dash_iconify import DashIconify

def get_layout():
    """Return the main layout of the Dash app using Mantine AppShell, mirroring the Streamlit Pikachy UI groupings."""
    
    sidebar = dmc.AppShellNavbar(
        p="md",
        children=[
            dmc.ScrollArea([
                dmc.Select(
                    id="theme-selector",
                    label="Theme",
                    data=[
                        {"label": "CYBORG (Command Center)", "value": "cyborg"},
                        {"label": "SLATE (Midnight)", "value": "slate"},
                        {"label": "SUPERHERO (Flat Blue)", "value": "superhero"},
                        {"label": "VAPOR (Cyberpunk)", "value": "vapor"},
                        {"label": "SOLAR (Solarized Dark)", "value": "solar"},
                    ],
                    value="cyborg",
                    mb="xl",
                    size="sm"
                ),
                
                dmc.TextInput(
                    id="master-ticker",
                    label="Global Context",
                    placeholder="Master Ticker (e.g. SPX)",
                    mb="xl",
                    size="sm",
                    leftSection=DashIconify(icon="akar-icons:search")
                ),
                
                dmc.NavLink(label="Home", href="/", leftSection=DashIconify(icon="akar-icons:home")),
                
                html.Div(id="sidebar-status-card", className="mt-4 mb-2"),
                dcc.Interval(id="status-interval", interval=60000, n_intervals=0),
                
                dmc.Divider(my="sm", variant="dashed"),
                dmc.Text("DATA HUB", size="xs", fw=700, c="dimmed", mb="sm", mt="md"),
                dmc.NavLink(label="Database Viewer", href="/database", leftSection=DashIconify(icon="akar-icons:server")),
                dmc.NavLink(label="Curve Hub", href="/curve-hub", leftSection=DashIconify(icon="akar-icons:statistic-up")),
                dmc.NavLink(label="Curve Cache Monitor", href="/curve-monitor", leftSection=DashIconify(icon="akar-icons:arrow-cycle")),
                dmc.NavLink(label="Worksheet Dashboard", href="/database", leftSection=DashIconify(icon="akar-icons:file")),      # Mapped to Database
                dmc.NavLink(label="Variable & Universe Workshop", href="/variable-workshop", leftSection=DashIconify(icon="akar-icons:settings-horizontal")),
                dmc.NavLink(label="Data Ingestion Pipeline", href="/data-ingestion", leftSection=DashIconify(icon="akar-icons:download")),
                dmc.Divider(my="sm", variant="dashed"),
                dmc.Text("EQUITIES", size="xs", fw=700, c="dimmed", mb="sm", mt="md"),
                dmc.NavLink(label="Equities Monitor", href="/equity", leftSection=DashIconify(icon="akar-icons:graph")),
                
                dmc.Divider(my="sm", variant="dashed"),
                dmc.Text("RATES", size="xs", fw=700, c="dimmed", mb="sm", mt="md"),
                dmc.NavLink(label="Rates Analytics", href="/rates", leftSection=DashIconify(icon="akar-icons:statistic-up")),
                
                dmc.Divider(my="sm", variant="dashed"),
                dmc.Text("FX", size="xs", fw=700, c="dimmed", mb="sm", mt="md"),
                dmc.NavLink(label="FX Volatility", href="/fxvol", leftSection=DashIconify(icon="akar-icons:arrow-right-left")),
                dmc.NavLink(label="CFETS Model", href="/cfets", leftSection=DashIconify(icon="akar-icons:flag")),
                dmc.NavLink(label="BFIX Prediction", href="/bfix", leftSection=DashIconify(icon="akar-icons:money")),
                
                dmc.Divider(my="sm", variant="dashed"),
                dmc.Text("ANALYSIS: MACRO CONTEXT", size="xs", fw=700, c="dimmed", mb="sm", mt="md"),
                dmc.NavLink(label="Economics", href="/macro-monitor", leftSection=DashIconify(icon="akar-icons:book")),
                dmc.NavLink(label="Macro Monitor Board", href="/macro-monitor", leftSection=DashIconify(icon="akar-icons:globe")),
                dmc.NavLink(label="Macro Surprise", href="/macro-surprise", leftSection=DashIconify(icon="akar-icons:bell")),
                dmc.NavLink(label="CB Policy Tracker", href="/cb-policy", leftSection=DashIconify(icon="akar-icons:bank")),
                dmc.NavLink(label="9-Angle Macro Scoring", href="/macro-scoring", leftSection=DashIconify(icon="akar-icons:star")),
                
                dmc.Divider(my="sm", variant="dashed"),
                dmc.Text("ANALYSIS: MARKET EVIDENCE", size="xs", fw=700, c="dimmed", mb="sm", mt="md"),
                dmc.NavLink(label="Data Analysis", href="/database", leftSection=DashIconify(icon="akar-icons:search")),
                dmc.NavLink(label="Cross-Asset Correlation", href="/cross-asset", leftSection=DashIconify(icon="akar-icons:network")),
                dmc.NavLink(label="CFTC COT Positioning", href="/cross-asset", leftSection=DashIconify(icon="akar-icons:people-group")),
                dmc.NavLink(label="Event Study Analyzer", href="/event-study", leftSection=DashIconify(icon="akar-icons:book")),
                dmc.NavLink(label="Bond Issuance Monitor", href="/bond-issuance", leftSection=DashIconify(icon="akar-icons:money")),
                dmc.NavLink(label="Seasonality Scanner", href="/seasonality", leftSection=DashIconify(icon="akar-icons:calendar")),
                dmc.NavLink(label="Vision Quant Scorer", href="/vision", leftSection=DashIconify(icon="akar-icons:eye")),
                
                dmc.Divider(my="sm", variant="dashed"),
                dmc.Text("PLANNING: IDEA SOURCING", size="xs", fw=700, c="dimmed", mb="sm", mt="md"),
                dmc.NavLink(label="FX Trade Scanner", href="/trade-scanner", leftSection=DashIconify(icon="akar-icons:search")),
                dmc.NavLink(label="Signal Radar", href="/signals", leftSection=DashIconify(icon="akar-icons:radar")),
                dmc.NavLink(label="Event Playbook", href="/pretrade", leftSection=DashIconify(icon="akar-icons:clipboard")),
                
                dmc.Divider(my="sm", variant="dashed"),
                dmc.Text("PLANNING: TRADE DESIGN & RISK", size="xs", fw=700, c="dimmed", mb="sm", mt="md"),
                dmc.NavLink(label="Trade Idea Funnel", href="/idea-funnel", leftSection=DashIconify(icon="akar-icons:filter")),
                dmc.NavLink(label="Trade Expression Optimizer", href="/trade-expression", leftSection=DashIconify(icon="akar-icons:pencil")),
                dmc.NavLink(label="QuantLib Pricer", href="/quantlib", leftSection=DashIconify(icon="akar-icons:calculator")),
                dmc.NavLink(label="Scenario Planner", href="/scenario", leftSection=DashIconify(icon="akar-icons:calendar")),
                dmc.NavLink(label="RiskV Pre-Trade Analytics", href="/rates-rv", leftSection=DashIconify(icon="akar-icons:shield")),
                dmc.NavLink(label="Monte Carlo", href="/monte-carlo", leftSection=DashIconify(icon="akar-icons:random")),
                
                dmc.Divider(my="sm", variant="dashed"),
                dmc.Text("PLANNING: VALIDATION", size="xs", fw=700, c="dimmed", mb="sm", mt="md"),
                dmc.NavLink(label="Strategy Backtester", href="/backtest", leftSection=DashIconify(icon="akar-icons:history")),
                
                dmc.Divider(my="sm", variant="dashed"),
                dmc.Text("COMMODITIES", size="xs", fw=700, c="dimmed", mb="sm", mt="md"),
                dmc.NavLink(label="Commodity Monitor", href="/commodity", leftSection=DashIconify(icon="akar-icons:shopping-bag")),
                dmc.NavLink(label="T-Agents (Quant Mind)", href="/tagents", leftSection=DashIconify(icon="akar-icons:robot")),
                
                dmc.Divider(my="sm", variant="dashed"),
                dmc.Text("AI", size="xs", fw=700, c="dimmed", mb="sm", mt="md"),
                dmc.NavLink(label="AI Command Center", href="/ai-command", leftSection=DashIconify(icon="akar-icons:dashboard")),
                dmc.NavLink(label="Reference Library", href="/ai-reference", leftSection=DashIconify(icon="akar-icons:book")),
                dmc.NavLink(label="Quantamental Engine", href="/quantamental", leftSection=DashIconify(icon="akar-icons:cpu")),
                dmc.NavLink(label="LLM Macro Assistant", href="/llm", leftSection=DashIconify(icon="akar-icons:chat-dots")),
                dmc.NavLink(label="Kronos AI Forecast", href="/kronos", leftSection=DashIconify(icon="akar-icons:clock")),
                dmc.NavLink(label="Obsidian News Vault", href="/obsidian", leftSection=DashIconify(icon="akar-icons:folder")),
                
                dmc.Divider(my="sm", variant="dashed"),
                dmc.Text("OTHER ENGINES", size="xs", fw=700, c="dimmed", mb="sm", mt="md"),
                dmc.NavLink(label="FX Carry Model", href="/fx-carry", leftSection=DashIconify(icon="akar-icons:dollar")),
                dmc.NavLink(label="DeMark", href="/demark", leftSection=DashIconify(icon="akar-icons:arrow-up-right")),
                
                
                dmc.Divider(my="sm", variant="dashed"),
                dmc.Text("SYSTEM (DASH-ONLY LINKS)", size="xs", fw=700, c="dimmed", mb="sm", mt="md"),
                dmc.NavLink(label="PDF Parser", href="/pdf-parser", leftSection=DashIconify(icon="akar-icons:file")),
                dmc.NavLink(label="Portfolio Manager", href="/portfolio", leftSection=DashIconify(icon="akar-icons:briefcase")),
                dmc.NavLink(label="CTA Analysis", href="/cta", leftSection=DashIconify(icon="akar-icons:trend-up")),
                dmc.NavLink(label="Vol Lab", href="/vol-lab", leftSection=DashIconify(icon="akar-icons:flask")),
            ], offsetScrollbars=True, style={"height": "100%"})
        ],
    )

    header = dmc.AppShellHeader(
        px="md",
        children=[
            dmc.Group([
                DashIconify(icon="fluent-emoji:high-voltage", width=30),
                dmc.Title("Pikachu Command Center", order=3, c="yellow")
            ], align="center", h="100%")
        ]
    )
    
    main = dmc.AppShellMain(
        children=[
            dcc.Loading(
                id="global-loading",
                type="dot",
                color="#00d4ff",
                overlay_style={"visibility":"visible", "filter": "blur(2px)", "backgroundColor": "rgba(0, 0, 0, 0.5)"},
                children=html.Div(id="page-content", style={"padding": "20px"})
            )
        ]
    )

    return dmc.MantineProvider(
        forceColorScheme="dark",
        theme={"primaryColor": "cyan"},
        children=[
            dcc.Location(id="url"),
            dcc.Store(id="global-state", storage_type="session"),
            html.Div(id="global-notifications"),
            
            dmc.AppShell(
                navbar={"width": 280, "breakpoint": "sm"},
                header={"height": 60},
                padding="md",
                children=[
                    header,
                    sidebar,
                    main
                ]
            )
        ]
    )
