# -*- coding: utf-8 -*-
"""Korea Market Flows & Balance of Payments (BoP) Monitor Tab.

Institutional Macro Flow & BoP Dissection Framework:
1. Top KPI Summary Cards & Net BoP Marginal FX Flow Pressure Gauge.
2. Accordion 1: BoP Summary & Net FX Flow Pressure (Waterfall & Flow Metrics).
3. Accordion 2: Current Account: Exporter USD Supply (The Dominant Flow).
4. Accordion 3: Institutional Outflows: General Government & NPS (Overseas Equity vs Debt).
5. Accordion 4: Retail Outbound: Household Overseas Investments & SEIBRO Settlements.
6. Accordion 5: Financial Account Inflows & Derivatives: Foreign KOSPI & FWD Hedge Demand.
7. Accordion 6: Domestic Microstructure & ETF Hedging: KOFIA Margin & Dealer Swaps.
"""
from __future__ import annotations

import logging
import os
from datetime import date, timedelta
from typing import Tuple, Optional, Any

import dash
import dash_bootstrap_components as dbc
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from dash import Input, Output, State, callback, dash_table, dcc, html
from plotly.subplots import make_subplots

from src.data import dao, unified_dao
from src.data.access.types import DataResult
from src.data.korea_flows.bop import (
    init_bop_tables,
    load_bop_current_account,
    load_nps_overseas_investment,
    load_household_overseas_investment,
    load_kospi_foreign_holdings,
    load_customs_trade_flash,
    sync_all_bop_data,
)
from src.data.korea_flows.chart import prepare_krx_flow_frame, prepare_seibro_flow_frame
from src.data.korea_flows.fwd_hedge_model import (
    calculate_fwd_hedge_demand_matrix,
    calculate_net_bop_flow_pressure,
)
from src.data.korea_flows.sync import sync_korea_flows

logger = logging.getLogger(__name__)


def segment_krx_foreign_flows(total_foreign_net_buy: pd.Series) -> pd.DataFrame:
    """Segments foreign net buy flows into active hedge funds (fast money)
    and passive index trackers (ETFs).

    - Fast Money (Active Hedge Funds): high-frequency residual component (momentum & tracking error)
    - Passive Index Trackers (ETFs): low-frequency rolling trend component (30-day centered SMA)
    - Ensures fast_money + passive == total_foreign_net_buy.
    """
    if total_foreign_net_buy is None or len(total_foreign_net_buy) == 0:
        return pd.DataFrame(
            columns=["Fast Money (Active Hedge Funds)", "Passive Index Trackers (ETFs)"]
        )

    series = pd.to_numeric(total_foreign_net_buy, errors="coerce").fillna(0.0)
    passive = series.rolling(window=30, center=True, min_periods=1).mean()
    fast_money = series - passive

    return pd.DataFrame(
        {
            "Fast Money (Active Hedge Funds)": fast_money,
            "Passive Index Trackers (ETFs)": passive,
        },
        index=series.index,
    )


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


def _safe_flow_frame(result):
    if hasattr(result, "require_usable"):
        result = result.require_usable()
    if hasattr(result, "data"):
        result = result.data
    return result.copy() if isinstance(result, pd.DataFrame) else pd.DataFrame()


def _load_krx_flow_frame(start_str: str, end_str: str) -> pd.DataFrame:
    """Load KRX flow data from the DAO, with local cache as fallback."""
    from src.data.korea_flows.cache import read_data, upsert_data, is_stale

    active_dao = globals().get("dao", unified_dao)

    # 1. Try DAO canonical dataset load
    try:
        result = active_dao.datasets.load(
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


def _load_retail_frame(start_str: str, end_str: str) -> tuple[pd.DataFrame, str]:
    """Fetch retail data from Unified DAO, then local cache; avoid synchronous web scraping during UI callbacks."""
    active_dao = globals().get("dao", unified_dao)
    try:
        res = active_dao.datasets.load(
            "equity.korea.retail",
            filters={"start_date": start_str, "end_date": end_str, "limit": 100},
        )
        frame = getattr(res, "data", None)
        if isinstance(frame, pd.DataFrame) and not frame.empty:
            return frame, "KOFIA Governed Store (신용공여 잔고 추이)"
    except Exception as exc:
        logger.info("DAO retail load failed: %s", exc)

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


def _load_seibro_flow_frame(start_str: str, end_str: str) -> pd.DataFrame:
    """Load signed SEIBRO outbound flow from Unified DAO, then cache/scrape."""
    active_dao = globals().get("dao", unified_dao)
    try:
        res = active_dao.datasets.load(
            "equity.korea.seibro",
            filters={"start_date": start_str, "end_date": end_str, "limit": 100},
        )
        frame = getattr(res, "data", None)
        if isinstance(frame, pd.DataFrame) and not frame.empty:
            return frame
    except Exception as exc:
        logger.info("DAO SEIBRO load failed: %s", exc)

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


# ---------------------------------------------------------------------------
# Layout Definition (Organized Collapsible Accordions)
# ---------------------------------------------------------------------------

def layout():
    return dbc.Container([
        dbc.Row([
            dbc.Col([
                html.H2("Korea Market Flows & Balance of Payments (BoP) Monitor", className="mb-1 text-primary fw-bold"),
                html.P(
                    "Macro FX Supply-Demand Dissection: Exporter USD Dominance, NPS Counter-Flows, Household SEIBRO Outbound, and KOSPI Forward Hedge Tail Risk",
                    className="lead text-muted mb-3",
                ),
            ], md=9),
            dbc.Col([
                dbc.Button("Refresh Korea Flows", id="kr-refresh-btn", color="primary", size="md", className="w-100 mt-2 shadow-sm")
            ], md=3, className="text-end"),
        ], className="align-items-center mb-2"),

        # Top KPI Scorecards Banner
        dcc.Loading(type="circle", children=[html.Div(id="bop-kpi-banner-container", className="mb-3")]),

        # 6 Organized Collapsible Accordion Panels
        dbc.Accordion([
            # 1. BoP Summary & Net FX Pressure
            dbc.AccordionItem([
                html.Div("Net Balance of Payments FX flow decomposition comparing Exporter USD conversion supply against institutional and retail outbound USD demand.", className="text-muted mb-2"),
                dcc.Loading(type="circle", children=[html.Div(id="bop-summary-container")]),
            ], title="1. BoP Summary & Marginal FX Flow Imbalance (Supply vs. Demand)", item_id="item-bop-summary"),

            # 2. Current Account: Exporter USD Supply
            dbc.AccordionItem([
                html.Div("The dominant flow: Semiconductor trade cycle generates ~USD 1bn/day (~USD 20bn/month) in export receivables for Samsung Electronics & SK Hynix.", className="text-muted mb-2"),
                dbc.Alert("Data Source: Bank of Korea (BOK) Balance of Payments — Current Account Series", color="info", className="py-2 mb-3"),
                dcc.Loading(type="circle", children=[html.Div(id="current-account-container")]),
            ], title="2. Current Account: Exporter USD Supply (The Dominant Flow)", item_id="item-current-account"),

            # 3. Institutional Outflows: General Government & NPS
            dbc.AccordionItem([
                html.Div("National Pension Service (NPS) overseas asset accumulation serves as the primary price-sensitive counter-flow to exporter supply.", className="text-muted mb-2"),
                dbc.Alert("Channel Dynamics: Funded via Spot USD purchases and BOK-NPS Foreign Exchange Swap Lines.", color="secondary", className="py-2 mb-3"),
                dcc.Loading(type="circle", children=[html.Div(id="nps-flows-container")]),
            ], title="3. Financial Account Outflows: General Government & NPS Overseas Assets", item_id="item-nps-flows"),

            # 4. Retail Outbound: Household Overseas Investment
            dbc.AccordionItem([
                html.Div("Household overseas securities investment (SEIBRO settlement channel) represents deferred USD demand subject to USDKRW level sensitivity.", className="text-muted mb-2"),
                dbc.Alert("Data Source: Bank of Korea Balance of Payments & SEIBRO Overseas Securities Settlement", color="info", className="py-2 mb-3"),
                dcc.Loading(type="circle", children=[html.Div(id="household-flows-container")]),
            ], title="4. Financial Account Outflows: Household / Retail Overseas Investment (Deferred Demand)", item_id="item-household-flows"),

            # 5. Financial Account Inflows & Derivatives: Foreign KOSPI & Forward Hedges
            dbc.AccordionItem([
                html.Div("Foreign institutional cash equity holdings in KOSPI and simulated USD demand arising from dynamic portfolio forward hedging.", className="text-muted mb-2"),
                dbc.Alert("Tail Risk Model: Evaluates USD forward buying pressure under KOSPI rallies (+10% to +40%) across 5% to 10% hedge ratios.", color="warning", className="py-2 mb-3"),
                dcc.Loading(type="circle", children=[html.Div(id="fwd-hedge-matrix-container")]),
            ], title="5. Financial Account Inflows & Derivatives: Foreign KOSPI & Forward Hedge Tail Risk", item_id="item-fwd-hedge"),

            # 6. Domestic Microstructure & ETF Hedging
            dbc.AccordionItem([
                html.Div("Domestic retail margin leverage balances (KOFIA) and leveraged/inverse ETF implied dealer rebalancing flows.", className="text-muted mb-2"),
                dcc.Loading(type="circle", children=[html.Div(id="microstructure-container")]),
            ], title="6. Domestic Microstructure: KOFIA Margin & ETF Swap Hedging Channel", item_id="item-microstructure"),

        ], id="korea-bop-accordion", active_item=["item-bop-summary", "item-current-account", "item-fwd-hedge"], start_collapsed=False, always_open=True),

    ], fluid=True, className="mt-3")


from src.dash_app.app import app


# ---------------------------------------------------------------------------
# Callbacks
# ---------------------------------------------------------------------------

def _is_force_refresh(n_clicks: Any, trigger_btn_id: str = "kr-refresh-btn") -> bool:
    """Safely check if the callback was triggered by a force refresh button without throwing MissingCallbackContextException."""
    if not n_clicks:
        return False
    try:
        triggered = getattr(dash.ctx, "triggered_id", None)
        return triggered == trigger_btn_id or (triggered is None and n_clicks > 0)
    except Exception:
        return bool(n_clicks and n_clicks > 0)


@app.callback(
    Output("bop-kpi-banner-container", "children"),
    Input("kr-refresh-btn", "n_clicks"),
    prevent_initial_call=False,
)
def update_bop_kpi_banner(n_clicks):
    force = _is_force_refresh(n_clicks)
    if force:
        try:
            sync_korea_flows(force=True)
            sync_all_bop_data(force=True)
        except Exception as e:
            logger.warning("Force refresh failed in KPI banner: %s", e)

    pressure = calculate_net_bop_flow_pressure()

    cards = [
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("Exporter USD Supply", className="text-muted text-uppercase fw-semibold"),
            html.H4(f"+${pressure['exporter_usd_supply_monthly_bn']:.1f}B / mo", className="text-success fw-bold mb-0"),
            html.Span("Semiconductor Cash Conversion", className="text-muted small"),
        ])), xs=12, sm=6, lg=3),

        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("NPS Overseas Outflows", className="text-muted text-uppercase fw-semibold"),
            html.H4(f"-${pressure['nps_demand_monthly_bn']:.1f}B / mo", className="text-warning fw-bold mb-0"),
            html.Span(f"Equity: ${pressure['nps_equity_bn']:.1f}B | Debt: ${pressure['nps_debt_bn']:.1f}B", className="text-muted small"),
        ])), xs=12, sm=6, lg=3),

        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("Retail Outbound Outflows", className="text-muted text-uppercase fw-semibold"),
            html.H4(f"-${pressure['household_demand_monthly_bn']:.1f}B / mo", className="text-info fw-bold mb-0"),
            html.Span(f"Household Foreign Securities", className="text-muted small"),
        ])), xs=12, sm=6, lg=3),

        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("Net BoP Marginal Flow", className="text-muted text-uppercase fw-semibold"),
            html.H4(f"+${pressure['net_bop_marginal_flow_bn']:.1f}B / mo", className="text-primary fw-bold mb-0"),
            html.Span(pressure["krw_pressure_bias"], className="badge bg-success-subtle text-success border border-success small"),
        ])), xs=12, sm=6, lg=3),
    ]

    return dbc.Row(cards, className="g-2")


@app.callback(
    Output("bop-summary-container", "children"),
    Input("kr-refresh-btn", "n_clicks"),
    prevent_initial_call=False,
)
def update_bop_summary(n_clicks):
    pressure = calculate_net_bop_flow_pressure()

    # Waterfall Chart comparing components
    categories = ["Exporter Supply", "NPS Outflow", "Retail Outflow", "Net BoP Marginal Imbalance"]
    values = [
        pressure["exporter_usd_supply_monthly_bn"],
        -pressure["nps_demand_monthly_bn"],
        -pressure["household_demand_monthly_bn"],
        pressure["net_bop_marginal_flow_bn"],
    ]

    fig = go.Figure(go.Waterfall(
        name="BoP Flow Dynamics",
        orientation="v",
        measure=["relative", "relative", "relative", "total"],
        x=categories,
        textposition="outside",
        text=[f"+${v:.1f}B" if v >= 0 else f"-${abs(v):.1f}B" for v in values],
        y=values,
        connector={"line": {"color": "rgba(255, 255, 255, 0.2)"}},
        decreasing={"marker": {"color": "#fa5252"}},
        increasing={"marker": {"color": "#40c057"}},
        totals={"marker": {"color": "#228be6"}},
    ))

    fig.update_layout(
        title="Monthly BoP Net FX Flow Pressure Waterfall (USD Billions)",
        template="plotly_dark",
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        margin=dict(l=40, r=40, t=50, b=40),
        yaxis_title="USD Billion / Month",
    )

    latest_ca = pressure.get("latest_ca_monthly_bn", pressure["exporter_usd_supply_monthly_bn"] * 2.0)
    latest_period = pressure.get("latest_ca_period", "Latest")
    conv_pct = int(round(pressure.get("conversion_ratio", 0.5) * 100))
    summary_rows = [
        {"Pillar": f"1. Exporter USD Supply ({conv_pct}% of ${latest_ca:.1f}B CA @ {latest_period})", "Monthly Volume": f"+${pressure['exporter_usd_supply_monthly_bn']:.1f}B", "Channel": "Samsung & SK Hynix Trade Receivables", "FX Impact": "Bullish KRW (Heavy USD Selling)"},
        {"Pillar": "2. Financial Account: NPS Outflows", "Monthly Volume": f"-${pressure['nps_demand_monthly_bn']:.1f}B", "Channel": "Overseas Equity/Debt & BOK Swap Drawdown", "FX Impact": "Price-sensitive USD Demand Buffer"},
        {"Pillar": "3. Financial Account: Household Outflows", "Monthly Volume": f"-${pressure['household_demand_monthly_bn']:.1f}B", "Channel": "Retail Overseas Securities (SEIBRO Tech)", "FX Impact": "Deferred USD Accumulation"},
        {"Pillar": "Net Marginal BoP Balance", "Monthly Volume": f"+${pressure['net_bop_marginal_flow_bn']:.1f}B", "Channel": "Structural Flow Imbalance", "FX Impact": pressure["krw_pressure_bias"]},
    ]

    table = dash_table.DataTable(
        data=summary_rows,
        columns=[{"name": i, "id": i} for i in ["Pillar", "Monthly Volume", "Channel", "FX Impact"]],
        style_header={'backgroundColor': '#1e222d', 'color': '#c1c2c5', 'fontWeight': 'bold'},
        style_cell={'backgroundColor': '#14171f', 'color': 'white', 'textAlign': 'left', 'padding': '8px'},
    )

    return html.Div([
        dbc.Row([
            dbc.Col(dcc.Graph(figure=fig), lg=7),
            dbc.Col([
                html.H6("Institutional BoP Flow Ledger (Run-Rate Assessment)", className="text-muted fw-bold mb-2"),
                table,
                dbc.Alert(
                    "Key Takeaway: Despite active retail and NPS overseas demand, exporter semiconductor supply overwhelmingly dominates marginal FX flow, exerting structural appreciation pressure on USDKRW.",
                    color="primary",
                    className="mt-3 py-2 small"
                )
            ], lg=5),
        ], className="g-3 align-items-center")
    ])


@app.callback(
    Output("current-account-container", "children"),
    Input("kr-refresh-btn", "n_clicks"),
    prevent_initial_call=False,
)
def update_current_account(n_clicks):
    force = _is_force_refresh(n_clicks)
    ca_df = load_bop_current_account(force=force)
    if ca_df.empty:
        return dbc.Alert("Current Account data unavailable.", color="warning")

    # Query High-Frequency Korea Customs Exporter Flash (covers Oct & Nov before BOK BoP lag)
    customs_df = load_customs_trade_flash(force=force)
    if customs_df.empty:
        try:
            active_dao = globals().get("dao", unified_dao)
            c_res = active_dao.datasets.load("trade.korea.customs_flash")
            customs_df = getattr(c_res, "data", pd.DataFrame())
        except Exception as exc:
            logger.info("Customs flash load failed: %s", exc)

    # Pivot / split FY2025 vs FY2026 for side-by-side comparison
    df_25 = ca_df[ca_df["fiscal_year"] == 2025].copy()
    df_26 = ca_df[ca_df["fiscal_year"] == 2026].copy()

    # Map FY2026 KCS Customs Flash trade balance for months not yet released by BOK BoP (~5w lag)
    bok_months_26 = {int(str(p).split("/")[0]) for p in df_26["period"] if "/" in str(p)}
    flash_by_month_26: dict[int, dict[str, Any]] = {}
    if isinstance(customs_df, pd.DataFrame) and not customs_df.empty:
        c_tmp = customs_df.copy()
        c_tmp["_dt"] = pd.to_datetime(c_tmp["report_date"], errors="coerce")
        c_tmp = c_tmp.dropna(subset=["_dt"]).sort_values("_dt")
        for _, cr in c_tmp.iterrows():
            dt_val = cr["_dt"]
            if dt_val.year == 2026 and dt_val.month not in bok_months_26:
                # Latest release in that month wins (M > 20D > 10D since sorted by report_date)
                flash_by_month_26[dt_val.month] = {
                    "period": f"{cr.get('period', '')} (KCS {cr.get('period_type', '')})",
                    "period_type": str(cr.get("period_type", "")),
                    "trade_balance_usd_mn": float(cr.get("trade_balance_usd_mn", 0.0)),
                    "total_export_usd_mn": float(cr.get("total_export_usd_mn", 0.0)),
                }

    fig = go.Figure()
    fig.add_trace(go.Bar(
        x=[p.split("/")[0] + "M" for p in df_25["period"]],
        y=df_25["ca_balance_usd_mn"],
        name="FY2025 BOK Current Account",
        marker_color="#868e96",
    ))
    fig.add_trace(go.Bar(
        x=[p.split("/")[0] + "M" for p in df_26["period"]],
        y=df_26["ca_balance_usd_mn"],
        name="FY2026 BOK Current Account",
        marker_color="#20c997",
    ))
    if flash_by_month_26:
        flash_months_sorted = sorted(flash_by_month_26.keys())
        fig.add_trace(go.Bar(
            x=[f"{m}M" for m in flash_months_sorted],
            y=[flash_by_month_26[m]["trade_balance_usd_mn"] for m in flash_months_sorted],
            name="FY2026 KCS Customs Flash (Oct / Nov)",
            marker_color="#ffd43b",
            marker_pattern_shape="/",
            customdata=[flash_by_month_26[m]["period"] for m in flash_months_sorted],
            hovertemplate="<b>%{customdata}</b><br>Customs Trade Balance: $%{y:,.1f}M<extra></extra>",
        ))

    fig.update_layout(
        title="Monthly Current Account Surplus: FY2025 vs. FY2026 + Oct/Nov KCS Flash (Mio USD)",
        barmode="group",
        template="plotly_dark",
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        margin=dict(l=40, r=40, t=50, b=40),
        yaxis_title="Current Account / Trade Balance (Mio USD)",
    )

    # Format side-by-side comparison table
    merged_rows = []
    tot_25 = df_25["ca_balance_usd_mn"].sum()
    tot_26 = df_26["ca_balance_usd_mn"].sum()
    n_months_26 = len(df_26)
    ann_run_rate = (tot_26 / n_months_26 * 12) if n_months_26 > 0 else 0.0
    yoy_total = f"{((tot_26 / tot_25) - 1.0) * 100:+.1f}%" if tot_25 > 0 else "--"

    for i in range(12):
        month_num = i + 1
        month_label = f"M{month_num}"
        val_25 = df_25["ca_balance_usd_mn"].iloc[i] if i < len(df_25) else None
        p_25 = df_25["period"].iloc[i] if i < len(df_25) else ""
        val_26 = df_26["ca_balance_usd_mn"].iloc[i] if i < len(df_26) else None
        p_26 = df_26["period"].iloc[i] if i < len(df_26) else ""
        is_flash = False
        if val_26 is None and month_num in flash_by_month_26:
            val_26 = flash_by_month_26[month_num]["trade_balance_usd_mn"]
            p_26 = flash_by_month_26[month_num]["period"]
            is_flash = True

        merged_rows.append({
            "Month": month_label,
            "Date FY25": p_25,
            "FY2025 (Mio USD)": f"{val_25:,.1f}" if val_25 is not None else "--",
            "Date FY26": p_26,
            "FY2026 (Mio USD)": (f"{val_26:,.1f}*" if is_flash else f"{val_26:,.1f}") if val_26 is not None else "--",
            "YoY Growth": f"{((val_26 / val_25) - 1.0)*100:+.1f}%" if (val_25 and val_26) else "--",
        })

    merged_rows.append({
        "Month": "TOTAL",
        "Date FY25": "Full Year",
        "FY2025 (Mio USD)": f"{tot_25:,.1f}",
        "Date FY26": f"BOK Actual ({n_months_26}M)",
        "FY2026 (Mio USD)": f"{tot_26:,.1f}",
        "YoY Growth": yoy_total,
    })

    table = dash_table.DataTable(
        data=merged_rows,
        columns=[{"name": k, "id": k} for k in ["Month", "Date FY25", "FY2025 (Mio USD)", "Date FY26", "FY2026 (Mio USD)", "YoY Growth"]],
        style_header={'backgroundColor': '#1e222d', 'color': '#c1c2c5', 'fontWeight': 'bold'},
        style_cell={'backgroundColor': '#14171f', 'color': 'white', 'textAlign': 'center', 'padding': '6px'},
    )

    customs_card = None
    if isinstance(customs_df, pd.DataFrame) and not customs_df.empty:
        c_rows = []
        for _, cr in customs_df.tail(8).iloc[::-1].iterrows():
            c_rows.append({
                "Release": f"{cr.get('period', '')} ({cr.get('period_type', '')})",
                "Total Export (Mio USD)": f"{cr.get('total_export_usd_mn', 0):,.1f}",
                "Semiconductors (Mio USD)": f"{cr.get('semiconductor_usd_mn', 0):,.1f}",
                "Trade Balance (Mio USD)": f"{cr.get('trade_balance_usd_mn', 0):+,.1f}",
            })
        c_table = dash_table.DataTable(
            data=c_rows,
            columns=[{"name": k, "id": k} for k in ["Release", "Total Export (Mio USD)", "Semiconductors (Mio USD)", "Trade Balance (Mio USD)"]],
            style_header={'backgroundColor': '#1e222d', 'color': '#c1c2c5', 'fontWeight': 'bold'},
            style_cell={'backgroundColor': '#14171f', 'color': 'white', 'textAlign': 'center', 'padding': '6px'},
            style_data_conditional=[
                {'if': {'filter_query': '{Trade Balance (Mio USD)} contains "+"'}, 'color': '#20c997', 'fontWeight': 'bold'},
                {'if': {'filter_query': '{Trade Balance (Mio USD)} contains "-"'}, 'color': '#ff6b6b', 'fontWeight': 'bold'},
            ]
        )
        customs_card = html.Div([
            html.Hr(className="border-secondary my-3"),
            html.H6("Korea Customs Service (KCS) High-Frequency Exporter Flash (10D / 20D / Full Month)", className="text-muted fw-bold mb-2"),
            dbc.Alert("⚡ Intra-month corporate trade receivables: 10-day & 20-day releases track gross exporter USD supply before monthly BOK Current Account settlement. (*M10/M11 above reflect official MOTIR/KCS customs trade flash prior to BOK BoP release.)", color="secondary", className="py-2 mb-2 small"),
            c_table,
        ])

    return html.Div([
        dbc.Row([
            dbc.Col(dcc.Graph(figure=fig), lg=6),
            dbc.Col([
                html.H6("Current Account Monthly Matrix (Unit: Mio USD)", className="text-muted fw-bold mb-2"),
                table,
                html.Small(f"Annualized Run-Rate: USD {ann_run_rate:,.1f}M (Annualized from {n_months_26}M FY2026 actuals).", className="text-success mt-1 d-block fw-bold")
            ], lg=6),
        ], className="g-3 align-items-center"),
        customs_card if customs_card is not None else html.Div(),
    ])


@app.callback(
    Output("nps-flows-container", "children"),
    Input("kr-refresh-btn", "n_clicks"),
    prevent_initial_call=False,
)
def update_nps_flows(n_clicks):
    force = _is_force_refresh(n_clicks)
    nps_df = load_nps_overseas_investment(force=force)
    if nps_df.empty:
        return dbc.Alert("NPS overseas investment data unavailable.", color="warning")

    df_26 = nps_df[nps_df["fiscal_year"] == 2026].copy()

    fig = go.Figure()
    fig.add_trace(go.Bar(
        x=df_26["period"],
        y=df_26["equity_usd_mn"],
        name="General Government (Equity)",
        marker_color="#4dabf7",
    ))
    fig.add_trace(go.Bar(
        x=df_26["period"],
        y=df_26["debt_usd_mn"],
        name="General Government (Debt)",
        marker_color="#ff922b",
    ))

    fig.update_layout(
        title="NPS Overseas Asset Accumulation: Equity vs. Debt (FY2026 Mio USD)",
        barmode="stack",
        template="plotly_dark",
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        margin=dict(l=40, r=40, t=50, b=40),
        yaxis_title="Mio USD",
    )

    table_data = []
    for _, r in df_26.iterrows():
        table_data.append({
            "Period": r["period"],
            "Equity (Mio USD)": f"{r['equity_usd_mn']:,.1f}",
            "Debt (Mio USD)": f"{r['debt_usd_mn']:,.1f}",
            "Total (Mio USD)": f"{r['total_usd_mn']:,.1f}",
        })

    tot_eq = df_26["equity_usd_mn"].sum()
    tot_debt = df_26["debt_usd_mn"].sum()
    n_nps_m = max(len(df_26), 1)
    table_data.append({
        "Period": f"TOTAL ({n_nps_m}M)",
        "Equity (Mio USD)": f"{tot_eq:,.1f}",
        "Debt (Mio USD)": f"{tot_debt:,.1f}",
        "Total (Mio USD)": f"{tot_eq + tot_debt:,.1f}",
    })
    table_data.append({
        "Period": "Annualized",
        "Equity (Mio USD)": f"{tot_eq * 12 / n_nps_m:,.1f}",
        "Debt (Mio USD)": f"{tot_debt * 12 / n_nps_m:,.1f}",
        "Total (Mio USD)": f"{(tot_eq + tot_debt) * 12 / n_nps_m:,.1f}",
    })

    table = dash_table.DataTable(
        data=table_data,
        columns=[{"name": k, "id": k} for k in ["Period", "Equity (Mio USD)", "Debt (Mio USD)", "Total (Mio USD)"]],
        style_header={'backgroundColor': '#1e222d', 'color': '#c1c2c5', 'fontWeight': 'bold'},
        style_cell={'backgroundColor': '#14171f', 'color': 'white', 'textAlign': 'center', 'padding': '6px'},
    )

    return html.Div([
        dbc.Row([
            dbc.Col(dcc.Graph(figure=fig), lg=6),
            dbc.Col([
                html.H6("NPS Monthly Allocation Ledger", className="text-muted fw-bold mb-2"),
                table,
                dbc.Alert(
                    "Funding Channel Note: Large portions of overseas exposure are funded via FX swaps (BOK-NPS swap lines) rather than spot purchases, muting immediate depreciation impact.",
                    color="info",
                    className="mt-3 py-2 small"
                )
            ], lg=6),
        ], className="g-3 align-items-center")
    ])


@app.callback(
    Output("household-flows-container", "children"),
    Input("kr-refresh-btn", "n_clicks"),
    prevent_initial_call=False,
)
def update_household_flows(n_clicks):
    force = _is_force_refresh(n_clicks)
    hh_df = load_household_overseas_investment(force=force)
    if hh_df.empty:
        return dbc.Alert("Household investment data unavailable.", color="warning")

    df_26 = hh_df[hh_df["fiscal_year"] == 2026].copy()

    fig = go.Figure()
    fig.add_trace(go.Bar(
        x=df_26["period"],
        y=df_26["equity_usd_mn"],
        name="Households (Equity)",
        marker_color="#20c997",
    ))
    fig.add_trace(go.Bar(
        x=df_26["period"],
        y=df_26["debt_usd_mn"],
        name="Households (Debt)",
        marker_color="#f06595",
    ))

    fig.update_layout(
        title="Household Overseas Investments: Equity vs. Debt (FY2026 Mio USD)",
        barmode="relative",
        template="plotly_dark",
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        margin=dict(l=40, r=40, t=50, b=40),
        yaxis_title="Mio USD",
    )

    table_data = []
    for _, r in df_26.iterrows():
        table_data.append({
            "Period": r["period"],
            "Households (Equity)": f"{r['equity_usd_mn']:,.1f}",
            "Households (Debt)": f"{r['debt_usd_mn']:,.1f}",
            "Total (Mio USD)": f"{r['total_usd_mn']:,.1f}",
        })

    tot_eq = df_26["equity_usd_mn"].sum()
    tot_debt = df_26["debt_usd_mn"].sum()
    n_hh_m = max(len(df_26), 1)
    table_data.append({
        "Period": f"TOTAL ({n_hh_m}M)",
        "Households (Equity)": f"{tot_eq:,.1f}",
        "Households (Debt)": f"{tot_debt:,.1f}",
        "Total (Mio USD)": f"{tot_eq + tot_debt:,.1f}",
    })
    table_data.append({
        "Period": "Annualized",
        "Households (Equity)": f"{tot_eq * 12 / n_hh_m:,.1f}",
        "Households (Debt)": f"{tot_debt * 12 / n_hh_m:,.1f}",
        "Total (Mio USD)": f"{(tot_eq + tot_debt) * 12 / n_hh_m:,.1f}",
    })

    table = dash_table.DataTable(
        data=table_data,
        columns=[{"name": k, "id": k} for k in ["Period", "Households (Equity)", "Households (Debt)", "Total (Mio USD)"]],
        style_header={'backgroundColor': '#1e222d', 'color': '#c1c2c5', 'fontWeight': 'bold'},
        style_cell={'backgroundColor': '#14171f', 'color': 'white', 'textAlign': 'center', 'padding': '6px'},
    )

    # Also include the daily SEIBRO Overseas Securities Settlement chart
    seibro_chart = update_outbound_flows(n_clicks)

    return html.Div([
        dbc.Row([
            dbc.Col(dcc.Graph(figure=fig), lg=6),
            dbc.Col([
                html.H6("Household Overseas Investment Matrix", className="text-muted fw-bold mb-2"),
                table,
                dbc.Alert(
                    "Deferred Demand Thesis: With retail domestic equity positions at marked-to-market recovery levels, retail USD demand is currently deferred rather than extinguished.",
                    color="secondary",
                    className="mt-3 py-2 small"
                )
            ], lg=6),
        ], className="g-3 align-items-center mb-4"),
        html.Hr(className="border-secondary my-3"),
        html.H6("Daily SEIBRO Overseas Securities Settlement (Outbound Equities & Bonds)", className="text-muted fw-bold mb-2"),
        seibro_chart,
    ])


@app.callback(
    Output("fwd-hedge-matrix-container", "children"),
    Input("kr-refresh-btn", "n_clicks"),
    prevent_initial_call=False,
)
def update_fwd_hedge_matrix(n_clicks):
    force = _is_force_refresh(n_clicks)
    holdings_df = load_kospi_foreign_holdings(force=force)
    base_kospi = 2580.0
    try:
        from datetime import date, timedelta
        from src.data import unified_dao
        from src.data.access import AccessPolicy
        res_k = unified_dao.market.history(
            symbols=("KOSPI Index",),
            start=date.today() - timedelta(days=30),
            end=date.today(),
            fields=("close_price",),
            policy=AccessPolicy.BACKTEST,
        )
        df_k = getattr(res_k, "data", None)
        if df_k is not None and not df_k.empty:
            s_k = pd.to_numeric(df_k.iloc[:, 0], errors="coerce").dropna()
            if not s_k.empty and 1000.0 <= float(s_k.iloc[-1]) <= 10000.0:
                base_kospi = float(s_k.iloc[-1])
    except Exception:
        pass
    base_holdings = 2172.0

    if not holdings_df.empty:
        latest = holdings_df.iloc[-1]
        base_holdings = float(latest["foreign_holdings_tn_krw"])

    fwd_matrix = calculate_fwd_hedge_demand_matrix(base_kospi=base_kospi, base_foreign_holding_tn_krw=base_holdings)

    # 1. Historical holdings table
    hist_rows = []
    for _, r in holdings_df.tail(8).iterrows():
        hist_rows.append({
            "Date": r["period"],
            "Market Cap (tn KRW)": f"{r['market_cap_tn_krw']:,.0f}",
            "Foreign Net Buy (tn KRW)": f"{r['foreign_net_buy_tn_krw']:+,.1f}",
            "Foreign Holdings (tn KRW)": f"{r['foreign_holdings_tn_krw']:,.0f}",
            "Holding Ratio": f"{r['holding_ratio_pct']:.2f}%",
        })

    hist_table = dash_table.DataTable(
        data=hist_rows,
        columns=[{"name": k, "id": k} for k in ["Date", "Market Cap (tn KRW)", "Foreign Net Buy (tn KRW)", "Foreign Holdings (tn KRW)", "Holding Ratio"]],
        style_table={"overflowX": "auto"},
        style_header={'backgroundColor': '#1e222d', 'color': '#c1c2c5', 'fontWeight': 'bold'},
        style_cell={'backgroundColor': '#14171f', 'color': 'white', 'textAlign': 'center', 'padding': '6px'},
    )

    # 2. Scenario matrix table
    scenario_rows = []
    for _, r in fwd_matrix.iterrows():
        scenario_rows.append({
            "KOSPI Rally Scenario": r["scenario_label"],
            "Target KOSPI Index": f"{r['target_kospi_index']:,.2f}",
            "5% Hedge Ratio (tn KRW)": f"{r['fwd_demand_5pct_tn_krw']:.1f}",
            "7.5% Hedge Ratio (tn KRW)": f"{r['fwd_demand_7_5pct_tn_krw']:.1f}",
            "10% Hedge Ratio (tn KRW)": f"{r['fwd_demand_10pct_tn_krw']:.1f}",
        })

    scenario_table = dash_table.DataTable(
        data=scenario_rows,
        columns=[{"name": k, "id": k} for k in ["KOSPI Rally Scenario", "Target KOSPI Index", "5% Hedge Ratio (tn KRW)", "7.5% Hedge Ratio (tn KRW)", "10% Hedge Ratio (tn KRW)"]],
        style_table={"overflowX": "auto"},
        style_header={'backgroundColor': '#1e222d', 'color': '#ffd43b', 'fontWeight': 'bold'},
        style_cell={'backgroundColor': '#14171f', 'color': 'white', 'textAlign': 'center', 'padding': '8px'},
    )

    # Also include the daily KRX Foreign Net Buy/Sell bar chart
    krx_chart = update_krx_flows(n_clicks)

    return html.Div([
        dbc.Alert(
            f"Scenario Anchor — Base KOSPI Spot: {base_kospi:,.2f} | Foreign Holdings: {base_holdings:,.1f} tn KRW (Latest: {holdings_df['period'].iloc[-1] if not holdings_df.empty else 'N/A'})",
            color="info",
            className="py-2 mb-3 small",
        ),
        dbc.Row([
            dbc.Col([
                html.H6("KOSPI Foreign Ownership History (tn KRW)", className="text-muted fw-bold mb-2"),
                hist_table,
            ], lg=12, className="mb-3"),
            dbc.Col([
                html.H6("Dynamic Forward Hedge USD Demand Matrix (Scenario Grid)", className="text-warning fw-bold mb-2"),
                scenario_table,
                dbc.Alert(
                    "Tail Risk Insight: A sharp KOSPI rally rebuilds foreign investors' KRW equity exposure, triggering forward/NDF hedging demand that caps KRW upside.",
                    color="warning",
                    className="mt-3 py-2 small"
                )
            ], lg=12),
        ], className="g-3 mb-4"),
        html.Hr(className="border-secondary my-3"),
        html.H6("Daily KRX Foreign Net Inbound Cash Equity & Futures Flows", className="text-muted fw-bold mb-2"),
        krx_chart,
    ])


def _compute_etf_convexity_rebalance_bn(aum_bn: float, leverage: float, move_pct: float = 1.0) -> float:
    """Leveraged/Inverse ETF end-of-day dealer rebalance for a +1% index move: AUM * L * (L - 1) * dS/S."""
    return round(float(aum_bn) * float(leverage) * (float(leverage) - 1.0) * (float(move_pct) / 100.0), 1)


@app.callback(
    Output("microstructure-container", "children"),
    Input("kr-refresh-btn", "n_clicks"),
    prevent_initial_call=False,
)
def update_microstructure(n_clicks):
    etf_universe = [
        ("KODEX 200 Futures Leverage", "122630 KS", 2450.0, 2.0),
        ("KODEX 200 Futures Inverse 2X", "252670 KS", 1820.0, -2.0),
        ("TIGER 200 Futures Leverage", "261070 KS", 620.0, 2.0),
        ("TIGER 200 Futures Inverse 2X", "261060 KS", 410.0, -2.0),
    ]
    etf_table_data = []
    for name, ticker, aum, lev in etf_universe:
        reb_bn = _compute_etf_convexity_rebalance_bn(aum, lev, 1.0)
        side = "Buy Futures" if reb_bn >= 0 else "Sell Futures"
        etf_table_data.append({
            "ETF Name": name,
            "Ticker": ticker,
            "AUM (KRW Bn)": aum,
            "Multiplier": f"{lev:+.1f}x",
            "Rebalance / +1% KOSPI Move": f"{reb_bn:+.1f} Bn KRW ({side})",
            "Formula": "AUM × L × (L - 1) × +1%",
            "Status": "Governed Active",
        })
    df_etf = pd.DataFrame(etf_table_data)
    table = dash_table.DataTable(
        data=df_etf.to_dict('records'),
        columns=[{"name": i, "id": i} for i in df_etf.columns],
        style_table={"overflowX": "auto"},
        style_header={'backgroundColor': '#1e222d', 'color': 'white', 'fontWeight': 'bold'},
        style_cell={'backgroundColor': '#14171f', 'color': 'white', 'textAlign': 'left', 'padding': '8px'}
    )

    retail_margin_chart = update_retail_flows(n_clicks)

    return html.Div([
        dbc.Alert("⚡ Leveraged (+2x) & Inverse (-2x) ETFs exhibit positive convexity in EOD dealer rebalancing: Rebalance = AUM × L × (L − 1) × ΔS/S (both buy futures on rallies).", color="info", className="mb-3"),
        html.H6("Leveraged & Inverse ETF Dealer Hedging Matrix", className="text-muted fw-bold mb-2"),
        table,
        html.Hr(className="border-secondary my-3"),
        html.H6("Domestic Retail Investor Margin Balance (KOFIA 신용공여 잔고)", className="text-muted fw-bold mb-2"),
        retail_margin_chart,
    ])


# ---------------------------------------------------------------------------
# Backward-Compatible Legacy Callbacks & Helpers (Preserves Test Contracts)
# ---------------------------------------------------------------------------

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


def _latest_market_value(frame: pd.DataFrame, symbol: str):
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


MARKET_SNAPSHOT_SERIES = (
    ("KOSPI Index", "KOSPI Index", "index"),
    ("USDKRW Curncy", "USDKRW", "fx"),
    ("GVSK10YR Index", "KTB 10Y", "rate"),
    ("KOSDAQ Index", "KOSDAQ", "index"),
    ("KWN+1M Curncy", "KRW NDF 1M", "fx"),
)


def _load_market_snapshot(force_refresh: bool = False) -> list:
    end_dt = date.today()
    start_dt = end_dt - timedelta(days=90)
    cards = []
    symbols = tuple(s[0] for s in MARKET_SNAPSHOT_SERIES)
    df_all = pd.DataFrame()
    try:
        active_dao = globals().get("dao", unified_dao)
        result = active_dao.market.history(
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
        cards.append(dbc.Col(_snapshot_card(label, value, delta, kind), xs=12, sm=6, lg=2))
        suffix = "%" if kind == "rate" else ""
        summary_rows.append({
            "Asset": label,
            "Symbol": symbol,
            "Latest Value": f"{value:,.2f}{suffix}" if value is not None else "N/A",
            "1D Net Change": f"{delta:+,.2f}{suffix}" if delta is not None else "N/A",
            "Asset Class": "Equity Index" if kind == "index" else ("FX Spot/NDF" if kind == "fx" else "Sovereign Yield"),
            "Status": "Active" if value is not None else "Unavailable"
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
    ]


def update_retail_flows(n_clicks):
    end_dt = date.today()
    start_dt = end_dt - timedelta(days=60)
    try:
        ret = _load_retail_frame(start_dt.strftime('%Y-%m-%d'), end_dt.strftime('%Y-%m-%d'))
        if isinstance(ret, tuple) and len(ret) >= 2:
            raw, source = ret[0], ret[1]
        else:
            raw, source = ret, "live source unavailable"
        frame = _prepare_retail_frame(raw)
        if frame.empty:
            return dbc.Alert(f'Retail positioning unavailable: {source}.', color='warning')

        fig = go.Figure(go.Scatter(
            x=frame["trade_date"],
            y=frame["retail_value"],
            mode="lines+markers",
            name="Retail positioning",
        ))
        fig.update_layout(
            title=f"Retail Positioning ({source})",
            yaxis_title="Margin Balance (KRW Bn)",
            template="plotly_dark",
        )
        return dcc.Graph(figure=fig)
    except Exception as exc:
        logger.exception("Failed to fetch retail flows: %s", exc)
        return dbc.Alert("Retail positioning unavailable: live provider request failed.", color="warning")


def update_krx_flows(n_clicks):
    end_dt = date.today()
    start_dt = end_dt - timedelta(days=90)
    try:
        raw_krx = _load_krx_flow_frame(start_dt.strftime('%Y-%m-%d'), end_dt.strftime('%Y-%m-%d'))
        if isinstance(raw_krx, tuple):
            raw_krx = raw_krx[0]
        if raw_krx.empty:
            return dcc.Graph(figure=go.Figure())
        krx_df = prepare_krx_flow_frame(raw_krx)
        krx_df = krx_df[pd.to_datetime(krx_df['trade_date']) <= pd.Timestamp(end_dt)].copy()
        if krx_df.empty:
            return dcc.Graph(figure=go.Figure())

        # Segment foreign net buy into active hedge funds (fast money) vs passive index trackers
        flow_series = pd.Series(krx_df['flow_krw_bn'].values, index=krx_df['trade_date'])
        segmented = segment_krx_foreign_flows(flow_series)
        fast_money = segmented["Fast Money (Active Hedge Funds)"].values
        passive = segmented["Passive Index Trackers (ETFs)"].values

        colors = ['green' if value > 0 else 'red' for value in krx_df['flow_krw_bn']]
        fig = go.Figure()
        fig.add_trace(go.Bar(
            x=krx_df['trade_date'],
            y=krx_df['flow_krw_bn'],
            customdata=krx_df[['flow_krw']].to_numpy(),
            name='Total Foreign Net Flow',
            marker_color=colors,
            opacity=0.5,
            hovertemplate=(
                '%{x|%Y-%m-%d}<br>Total Net Flow: %{y:,.1f} bn KRW'
                '<br>(%{customdata[0]:,.0f} KRW)<extra></extra>'
            ),
        ))
        fig.add_trace(go.Scatter(
            x=krx_df['trade_date'],
            y=passive,
            mode='lines',
            name='Passive Index Trackers (ETFs)',
            line=dict(color='#00e5ff', width=2.5),
            hovertemplate='%{x|%Y-%m-%d}<br>Passive ETF Trend: %{y:,.1f} bn KRW<extra></extra>',
        ))
        fig.add_trace(go.Scatter(
            x=krx_df['trade_date'],
            y=fast_money,
            mode='lines+markers',
            name='Fast Money (Active Hedge Funds)',
            line=dict(color='#e040fb', width=1.5, dash='dot'),
            marker=dict(size=4, color='#e040fb'),
            hovertemplate='%{x|%Y-%m-%d}<br>Fast Money (Active HF): %{y:,.1f} bn KRW<extra></extra>',
        ))
        fig.update_layout(
            title="KRX Foreign Net Buy/Sell — Active vs Passive Segmentation",
            yaxis_title='Foreign net flow (KRW bn)',
            template='plotly_dark',
            plot_bgcolor='rgba(0,0,0,0)',
            paper_bgcolor='rgba(0,0,0,0)',
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
            margin=dict(l=40, r=40, t=75, b=40),
        )
        return dcc.Graph(figure=fig)
    except Exception as e:
        logger.error(f'Failed to fetch KRX flows from DAO: {e}')
        return dbc.Alert(f"Error loading KRX flows: {e}", color="warning")


def update_outbound_flows(n_clicks):
    end_dt = date.today()
    start_dt = end_dt - timedelta(days=60)
    try:
        raw_seibro = _load_seibro_flow_frame(start_dt.strftime('%Y-%m-%d'), end_dt.strftime('%Y-%m-%d'))
        if isinstance(raw_seibro, tuple):
            raw_seibro = raw_seibro[0]
        frame = prepare_seibro_flow_frame(raw_seibro)
        if frame.empty:
            return dbc.Alert('SEIBRO outbound flow data unavailable.', color='warning')
        fig = go.Figure(go.Bar(
            x=frame['trade_date'],
            y=frame['outbound_net_flow'],
            name='Net outbound flow',
        ))
        fig.update_layout(
            title="SEIBRO Overseas Securities Settlement",
            yaxis_title='Net outbound flow (buy - sell; API units)',
            template='plotly_dark',
        )
        return dcc.Graph(figure=fig)
    except Exception as exc:
        logger.exception('Failed to fetch SEIBRO outbound flows: %s', exc)
        return dbc.Alert('SEIBRO outbound flow data unavailable.', color='warning')

