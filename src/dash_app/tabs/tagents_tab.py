# -*- coding: utf-8 -*-
"""T-Agents (Quant Mind) Autonomous Debate Workbench — Research & Staging Only."""

from __future__ import annotations

from datetime import date
from typing import Any

import dash_bootstrap_components as dbc
from dash import Input, Output, State, dcc, html

from src.core.llm_executor import run_bounded_llm
from src.core.llm_profiles import get_active_profile, get_backup_profile
from src.core.trading_agents_graph import run_trading_agents_debate
from src.dash_app.app import app
from src.dash_app.components.perspective_grid import PerspectiveDataTable
from src.data.access.types import DataStatus


def build_provider_dropdown_options() -> list[dict[str, str]]:
    """Build LLM gateway profile options grounded in configured active/backup profiles."""
    active_prof = None
    backup_prof = None
    try:
        active_prof = get_active_profile()
    except Exception:
        active_prof = None
    try:
        backup_prof = get_backup_profile()
    except Exception:
        backup_prof = None

    active_name = (
        f"Active Profile ({active_prof.get('provider')}:{active_prof.get('model')})"
        if isinstance(active_prof, dict) and active_prof.get("provider")
        else "Active Profile (Auto / Quant Fallback)"
    )
    backup_name = (
        f"Backup Profile ({backup_prof.get('provider')}:{backup_prof.get('model')})"
        if isinstance(backup_prof, dict) and backup_prof.get("provider")
        else "Backup Profile (Failover)"
    )
    return [
        {"label": active_name, "value": "active"},
        {"label": backup_name, "value": "backup"},
        {"label": "Deterministic Quantitative Mode (No LLM)", "value": "quant_only"},
    ]


def _governance_banner() -> dbc.Alert:
    return dbc.Alert(
        [
            html.Strong("GOVERNANCE GUARDRAIL — Research & Staging Only — No Live Execution. "),
            html.Span(
                "This module executes a read-only multi-agent research-only debate over canonical UnifiedDAO series and SidecarStore RAG evidence. "
                "Live order routing is disabled (can_execute_trade=False).",
                className="small",
            ),
        ],
        color="warning",
        className="mb-3 border-warning",
    )


def render_debate_result(result: dict[str, Any]) -> html.Div:
    """Render structured multi-agent LangGraph debate output with zero fabricated metrics."""
    if not isinstance(result, dict):
        return html.Div(
            [
                _governance_banner(),
                dbc.Alert("No TradingAgents result payload available.", color="warning"),
            ]
        )

    ticker = str(result.get("ticker") or "")
    canonical = str(result.get("canonical_ticker") or ticker)
    as_of_date = str(result.get("as_of_date") or "")
    data_status = str(result.get("data_status") or DataStatus.UNAVAILABLE.value)
    llm_status = dict(result.get("llm_status") or {})
    engine_mode = str(llm_status.get("mode") or "Quantitative Evidence Mode (Deterministic)")
    analysts = dict(result.get("analyst_reports") or {})
    risk = dict(result.get("risk_assessment") or {})
    decision = dict(result.get("final_decision") or {})
    scorecard = list(result.get("scorecard") or [])
    debate_history = list(result.get("debate_history") or [])
    warnings = list(result.get("warnings") or [])

    if data_status == DataStatus.UNAVAILABLE.value:
        return html.Div(
            [
                _governance_banner(),
                dbc.Alert(
                    [
                        html.H5("DataStatus.UNAVAILABLE — Abstaining Without Synthetic Metrics", className="alert-heading fw-bold"),
                        html.P(
                            f"Ticker '{ticker}' (canonical '{canonical}') returned no usable historical series in UnifiedDAO as of {as_of_date}. "
                            f"Verdict: {decision.get('action', 'ABSTAIN_DATA_UNAVAILABLE')}. "
                            "Status: research-only (can_execute_trade=False).",
                            className="mb-1",
                        ),
                        html.Small(
                            " | ".join(str(w) for w in warnings) if warnings else "Verify symbol in Data Hub or trigger ingestion.",
                            className="d-block",
                        ),
                    ],
                    color="danger",
                    className="mb-3",
                ),
            ]
        )

    ev_pkt = dict(result.get("evidence_packet") or {})
    metrics = dict(ev_pkt.get("price_metrics") or {})
    obs_count = ev_pkt.get("observations", 0)
    data_source = ev_pkt.get("source", "unified_dao")

    tech = dict(analysts.get("technical") or {})
    macro = dict(analysts.get("macro_fundamental") or {})
    sent = dict(analysts.get("sentiment_research") or {})

    table = PerspectiveDataTable(
        id="ta-scorecard-table",
        data=scorecard,
        columns=[
            {"name": "Agent Role", "id": "Agent Role"},
            {"name": "Specialization", "id": "Specialization"},
            {"name": "Factor Signal", "id": "Factor Signal"},
            {"name": "Alpha Score", "id": "Score"},
            {"name": "Confidence", "id": "Confidence"},
            {"name": "Voting Weight", "id": "Weight"},
        ],
        style_table={"overflowX": "auto"},
        style_header={"backgroundColor": "#1e293b", "color": "#f8fafc", "fontWeight": "bold"},
        style_cell={"backgroundColor": "#0f172a", "color": "#e2e8f0", "textAlign": "left", "padding": "8px"},
    )

    debate_cards = []
    for rd in debate_history:
        debate_cards.append(
            dbc.Row(
                [
                    dbc.Col(
                        dbc.Alert(
                            [html.Strong(f"🟢 Bullish Researcher (R{rd.get('round', 1)}): "), str(rd.get("bull_argument", ""))],
                            color="success",
                            className="mb-2",
                        ),
                        md=6,
                    ),
                    dbc.Col(
                        dbc.Alert(
                            [html.Strong(f"🔴 Bearish Researcher (R{rd.get('round', 1)}): "), str(rd.get("bear_argument", ""))],
                            color="danger",
                            className="mb-2",
                        ),
                        md=6,
                    ),
                ]
            )
        )

    action = str(decision.get("action", "HOLD"))
    action_color = "text-success" if action == "LONG" else ("text-danger" if action == "SHORT" else "text-warning")

    return html.Div(
        [
            _governance_banner(),
            dbc.Alert(
                [
                    html.Strong(f"Ensemble Completed — {ticker} ({canonical}) as of {as_of_date} | "),
                    html.Span(f"DataStatus: {data_status} ({obs_count} DAO obs, {data_source}) | "),
                    html.Span(f"Engine: Quantitative Evidence — {engine_mode} | "),
                    html.Span("Mode: research-only (can_execute_trade=False)"),
                ],
                color="info",
                className="mb-3",
            ),
            html.H4("1. Quantitative Evidence & Analyst Reports", className="text-light mt-2"),
            dbc.Row(
                [
                    dbc.Col(
                        dbc.Card(
                            [
                                dbc.CardHeader("📈 Technical Analyst", className="fw-bold text-info"),
                                dbc.CardBody(
                                    [
                                        html.P([html.Strong("Last Spot: "), f"{metrics.get('last_price', 'N/A')}"]),
                                        html.P([html.Strong("RSI (14): "), f"{metrics.get('rsi_14', 'N/A')}"]),
                                        html.P([html.Strong("Signal: "), f"{tech.get('signal', 'N/A')} ({tech.get('score', 0.0):+.2f})"]),
                                        html.Small(str(tech.get("summary", "")), className="text-light"),
                                    ]
                                ),
                            ],
                            className="bg-dark border-secondary h-100",
                        ),
                        md=4,
                    ),
                    dbc.Col(
                        dbc.Card(
                            [
                                dbc.CardHeader("🌐 Macro & Regime Analyst", className="fw-bold text-info"),
                                dbc.CardBody(
                                    [
                                        html.P([html.Strong("60D Return: "), f"{metrics.get('return_60d_pct', 'N/A')}%"]),
                                        html.P([html.Strong("20D Ann Vol: "), f"{metrics.get('realized_vol_20d_ann', 'N/A')}%"]),
                                        html.P([html.Strong("Signal: "), f"{macro.get('signal', 'N/A')} ({macro.get('score', 0.0):+.2f})"]),
                                        html.Small(str(macro.get("summary", "")), className="text-light"),
                                    ]
                                ),
                            ],
                            className="bg-dark border-secondary h-100",
                        ),
                        md=4,
                    ),
                    dbc.Col(
                        dbc.Card(
                            [
                                dbc.CardHeader("📰 Sentiment & RAG Analyst", className="fw-bold text-info"),
                                dbc.CardBody(
                                    [
                                        html.P([html.Strong("Matched Sidecars: "), f"{sent.get('matched_docs', 0)} docs"]),
                                        html.P([html.Strong("5D Flow Proxy: "), f"{metrics.get('return_5d_pct', 'N/A')}%"]),
                                        html.P([html.Strong("Signal: "), f"{sent.get('signal', 'N/A')} ({sent.get('score', 0.0):+.2f})"]),
                                        html.Small(str(sent.get("summary", "")), className="text-light"),
                                    ]
                                ),
                            ],
                            className="bg-dark border-secondary h-100",
                        ),
                        md=4,
                    ),
                ],
                className="mb-4 g-3",
            ),
            html.H4("2. Adversarial Bull vs Bear Debate", className="text-light"),
            html.Div(debate_cards, className="mb-3"),
            html.H4("3. Risk Desk & VaR Sizing", className="text-light mt-3"),
            dbc.Alert(
                [
                    html.Strong(f"🛡️ Risk Desk ({risk.get('risk_regime', 'NORMAL')}): "),
                    html.Span(str(risk.get("summary", ""))),
                ],
                color="secondary",
                className="mb-4 text-light",
            ),
            html.H4("4. Agent Voting & Factor Scorecard Matrix", className="text-light"),
            table,
            html.Hr(className="mt-4"),
            html.H3(
                f"🎯 Research Verdict: {action} ({decision.get('target_weight_pct', 0.0):.2f}% Research Sizing)",
                className=f"{action_color} mb-3",
            ),
            dbc.Row(
                [
                    dbc.Col(
                        dbc.Card(
                            dbc.CardBody(
                                [
                                    html.H6("Action (Research-Only)", className="text-muted"),
                                    html.H4(action, className=action_color),
                                ]
                            ),
                            className="bg-dark border-secondary",
                        ),
                        md=2,
                    ),
                    dbc.Col(
                        dbc.Card(
                            dbc.CardBody(
                                [
                                    html.H6("Confidence", className="text-muted"),
                                    html.H4(f"{decision.get('confidence_pct', 0.0):.1f}%", className="text-light"),
                                ]
                            ),
                            className="bg-dark border-secondary",
                        ),
                        md=2,
                    ),
                    dbc.Col(
                        dbc.Card(
                            dbc.CardBody(
                                [
                                    html.H6("Research Sizing", className="text-muted"),
                                    html.H4(f"{decision.get('target_weight_pct', 0.0):.2f}%", className="text-info"),
                                ]
                            ),
                            className="bg-dark border-secondary",
                        ),
                        md=2,
                    ),
                    dbc.Col(
                        dbc.Card(
                            dbc.CardBody(
                                [
                                    html.H6("Rationale & Staging Plan", className="text-info fw-bold"),
                                    html.P(str(decision.get("rationale", "")), className="small text-light mb-1"),
                                    html.Small(str(decision.get("execution_plan", "")), className="text-warning"),
                                ]
                            ),
                            className="bg-dark border-secondary",
                        ),
                        md=6,
                    ),
                ],
                className="g-3",
            ),
        ]
    )


layout = html.Div(
    [
        dbc.Row(
            [
                dbc.Col(
                    [
                        html.Label("Ticker (DAO Canonical / Alias)", className="text-light fw-bold"),
                        dbc.Input(
                            id="ta-ticker",
                            value="",
                            type="text",
                            placeholder="e.g. NVDA, AAPL, USDJPY Curncy, SPX Index",
                        ),
                    ],
                    md=3,
                ),
                dbc.Col(
                    [
                        html.Label("Analysis Date", className="text-light fw-bold"),
                        dbc.Input(
                            id="ta-date",
                            value=date.today().strftime("%Y-%m-%d"),
                            type="date",
                        ),
                    ],
                    md=2,
                ),
                dbc.Col(
                    [
                        html.Label("LLM Gateway Profile", className="text-light fw-bold"),
                        dcc.Dropdown(
                            id="ta-provider",
                            options=build_provider_dropdown_options(),
                            value="active",
                            clearable=False,
                            className="text-dark",
                        ),
                    ],
                    md=3,
                ),
                dbc.Col(
                    [
                        html.Label("Debate Mode", className="text-light fw-bold"),
                        dcc.Dropdown(
                            id="ta-mode",
                            options=[
                                {"label": "Quantitative Evidence (Fast)", "value": "quant"},
                                {"label": "Live LLM Debate + Quant", "value": "llm"},
                            ],
                            value="quant",
                            clearable=False,
                            className="text-dark",
                        ),
                    ],
                    md=2,
                ),
                dbc.Col(
                    [
                        html.Label("Rounds", className="text-light fw-bold"),
                        dcc.Dropdown(
                            id="ta-rounds",
                            options=[
                                {"label": "1 Round", "value": 1},
                                {"label": "2 Rounds", "value": 2},
                                {"label": "3 Rounds", "value": 3},
                            ],
                            value=2,
                            clearable=False,
                            className="text-dark",
                        ),
                    ],
                    md=1,
                ),
                dbc.Col(
                    [
                        html.Label("Execute", className="d-block text-light fw-bold"),
                        dbc.Button(
                            "🚀 Run Ensemble",
                            id="ta-run-btn",
                            color="primary",
                            className="w-100 fw-bold",
                        ),
                    ],
                    md=1,
                ),
            ],
            className="mb-4 g-2",
        ),
        dcc.Store(id="ta-session-store", storage_type="session"),
        dcc.Loading(
            html.Div(
                id="ta-output-container",
                children=[
                    _governance_banner(),
                    dbc.Alert(
                        "Enter any governed ticker (e.g. NVDA, AAPL, USDJPY Curncy, SPX Index) and click '🚀 Run Ensemble' to launch the research-only LangGraph debate.",
                        color="info",
                    ),
                ],
            )
        ),
    ],
    className="p-3",
)


@app.callback(
    Output("ta-output-container", "children"),
    Output("ta-session-store", "data"),
    Input("ta-run-btn", "n_clicks"),
    State("ta-ticker", "value"),
    State("ta-date", "value"),
    State("ta-provider", "value"),
    State("ta-mode", "value"),
    State("ta-rounds", "value"),
    prevent_initial_call=True,
)
def run_tagents(
    n_clicks,
    ticker,
    as_of_date,
    provider="active",
    mode="quant",
    rounds=2,
):
    """Execute the live LangGraph TradingAgents research-only debate."""
    clean_ticker = (ticker or "").strip()
    clean_date = (as_of_date or date.today().strftime("%Y-%m-%d")).strip()
    if not clean_ticker:
        unavail_payload = {
            "ticker": "",
            "canonical_ticker": "",
            "as_of_date": clean_date,
            "data_status": DataStatus.UNAVAILABLE.value,
            "research_only": True,
            "can_execute_trade": False,
            "final_decision": {"action": "ABSTAIN_DATA_UNAVAILABLE"},
            "warnings": ["Enter a governed ticker symbol before running the ensemble debate."],
        }
        return render_debate_result(unavail_payload), unavail_payload
    clean_provider = provider or "active"
    use_llm = (mode == "llm") and (clean_provider != "quant_only")
    try:
        if use_llm:
            result = run_bounded_llm(
                run_trading_agents_debate,
                ticker=clean_ticker,
                as_of_date=clean_date,
                provider=clean_provider,
                use_llm=True,
                debate_rounds=int(rounds or 2),
                timeout_seconds=60.0,
                label="TradingAgents LLM debate",
            )
        else:
            result = run_trading_agents_debate(
                ticker=clean_ticker,
                as_of_date=clean_date,
                provider=clean_provider,
                use_llm=False,
                debate_rounds=int(rounds or 2),
            )
    except Exception as exc:
        err_payload = {
            "ticker": clean_ticker,
            "canonical_ticker": clean_ticker,
            "as_of_date": clean_date,
            "data_status": DataStatus.UNAVAILABLE.value,
            "research_only": True,
            "can_execute_trade": False,
            "final_decision": {"action": "ABSTAIN_DATA_UNAVAILABLE"},
            "warnings": [str(exc)],
        }
        return render_debate_result(err_payload), err_payload
    rendered = render_debate_result(result)
    return rendered, result
