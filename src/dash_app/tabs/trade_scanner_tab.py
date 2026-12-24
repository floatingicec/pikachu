from src.dash_app.components.perspective_grid import PerspectiveDataTable

def _safe_data(res):
    import pandas as pd
    if hasattr(res, 'require_usable'):
        return res.require_usable()
    if hasattr(res, 'data') and res.data is not None:
        return res.data
    return pd.DataFrame()

import dash
from dash import html, dcc, dash_table, Input, Output, State, callback
import dash_bootstrap_components as dbc
import pandas as pd
from typing import Any
from src.data import dao, unified_dao

def _first_present(row: pd.Series, *keys: str, default: Any=None) -> Any:
    for key in keys:
        value = row.get(key)
        if pd.notna(value):
            return value
    return default

def _as_float(value: Any, default: float | None=0.0) -> float | None:
    try:
        if pd.isna(value):
            return default
        return float(value)
    except (TypeError, ValueError):
        return default

def _compute_confidence(row: dict[str, Any]) -> float | None:
    """Return a source-provided confidence score without synthesizing one."""
    value = _first_present(pd.Series(row), 'confidence', 'Confidence', default=None)
    if value is None:
        return None
    try:
        confidence = float(value)
    except (TypeError, ValueError):
        return None
    return max(0.0, min(100.0, confidence))

import dash
from dash import html, dcc, dash_table, Input, Output, State, callback
import dash_bootstrap_components as dbc
import math
import pandas as pd
import plotly.graph_objects as go
from typing import Any
from src.data import dao, unified_dao
from src.core.trade_ticket import TradeTicket, merge_ticket_into_global_state
from src.dash_app.app import app
from src.dash_app.components.idea_handoff_bar import (
    build_idea_handoff_bar,
    register_idea_handoff_callbacks,
)
from src.dash_app.tabs.rates_fx_signals_tab import build_live_rates_fx_scorecard

register_idea_handoff_callbacks(app, "ts")

_EM_FX = {"CNH", "CNY", "KRW", "INR", "IDR", "THB", "TWD", "MYR", "PHP", "MXN", "ZAR", "TRY", "PLN", "HUF", "CZK", "BRL"}


def _lookup_ann_vol_pct(row: pd.Series | dict[str, Any], scorecard_vol_map: dict[str, float], asset: str) -> float | None:
    """Resolve annualized volatility (%) from row fields or live scorecard map without fabricating constants."""
    s_row = row if isinstance(row, pd.Series) else pd.Series(row)
    raw = _first_present(s_row, "ann_vol_pct", "vol_20d", "realized_vol_pct", "vol_pct", "realized_vol", "implied_vol", default=None)
    if raw is not None:
        val = _as_float(raw, None)
        if val is not None and math.isfinite(val) and val > 0:
            # Convert decimal vol (e.g. 0.08) to percentage (8.0%) when strictly < 1.0
            return val * 100.0 if val < 1.0 else val
    key = str(asset or "").replace("/", "").replace(" Curncy", "").strip().upper()
    return scorecard_vol_map.get(key)


def _format_vol_scaled_risk_size(budget_k: float, bucket: str, ann_vol_pct: float | None) -> str:
    """Compute exact 1D 1-sigma vol-targeted risk size: budget_k / (daily_vol * 1000)."""
    if ann_vol_pct is None or not math.isfinite(ann_vol_pct) or ann_vol_pct <= 0.0:
        return "N/A (no vol)"
    if bucket == "Rates":
        daily_bp = max(ann_vol_pct / math.sqrt(252.0), 0.5)
        return f"${round(budget_k / daily_bp, 1):.0f}k/bp"
    daily_vol = max((ann_vol_pct / 100.0) / math.sqrt(252.0), 1e-4)
    notional_mm = budget_k / (daily_vol * 1000.0)
    return f"${round(notional_mm, 2):.2f}M"


def _pair_bucket(asset_str: str) -> str:
    clean = str(asset_str or "").replace("/", "").replace(" Curncy", "").strip().upper()
    if any(k in clean for k in ("OIS", "SOFR", "ESTR", "SORA", "NDOIS", "TONA", "USGG", "2S10S")):
        return "Rates"
    if len(clean) >= 6 and (clean[:3] in _EM_FX or clean[3:6] in _EM_FX):
        return "EM FX"
    if any(c in clean for c in _EM_FX):
        return "EM FX"
    return "G10 FX"


def layout():
    # Cold layout avoids duplicate synchronous DAO scan; callback (prevent_initial_call=False) populates once on mount.
    return dbc.Container([
        html.H3("Cross-Asset Trade Scanner", className="text-info mb-1"),
        html.P("Filters live FX carry/momentum signals and Rates curve scores by |Z-Score|, universe, and daily risk budget.", className="text-muted small mb-3"),
        dbc.Card([
            dbc.CardBody([
                dbc.Row([
                    dbc.Col([
                        html.Label("Universe / Asset Class", className="small fw-bold"),
                        dcc.Dropdown(
                            id="ts-universe-filter",
                            options=[
                                {"label": "All (G10 FX + EM FX + Rates)", "value": "All"},
                                {"label": "G10 FX", "value": "G10 FX"},
                                {"label": "EM FX", "value": "EM FX"},
                                {"label": "Rates", "value": "Rates"},
                            ],
                            value="All",
                            clearable=False,
                            className="text-dark",
                        ),
                    ], md=3),
                    dbc.Col([
                        html.Label("Min |Z-Score| Threshold", className="small fw-bold"),
                        dcc.Slider(id="ts-min-z", min=0.0, max=3.0, step=0.25, value=0.25, marks={0: "0", 1: "1.0", 2: "2.0", 3: "3.0"}),
                    ], md=4),
                    dbc.Col([
                        html.Label("1D 1σ Risk Budget ($k)", className="small fw-bold"),
                        dbc.Input(id="ts-risk-budget", type="number", value=100, min=10, max=5000, step=10),
                    ], md=2),
                    dbc.Col([
                        html.Label("Asset Filter (optional)", className="small fw-bold"),
                        dbc.Input(id="ts-asset-search", type="text", value="", placeholder="e.g. EUR, CNH, JPY", debounce=True),
                    ], md=2),
                    dbc.Col([
                        html.Label(" ", className="d-block"),
                        dbc.Button("🔍 Scan for Trades", id="ts-scan-btn", color="primary", className="w-100"),
                    ], md=1),
                ], className="align-items-center"),
            ])
        ], className="mb-3 shadow-sm"),
        dcc.Store(id="ts-candidates-store", data=[]),
        html.Div(id="ts-stage-status", className="mb-2"),
        dcc.Loading(html.Div(id="ts-output")),
    ], fluid=True, className="mt-4")


@callback(
    Output("ts-output", "children"),
    Input("ts-scan-btn", "n_clicks"),
    Input("ts-universe-filter", "value"),
    Input("ts-min-z", "value"),
    Input("ts-risk-budget", "value"),
    Input("ts-asset-search", "value"),
    prevent_initial_call=False,
)
def compute_trade_scanner(
    n_clicks,
    universe_filter="All",
    min_z=0.25,
    risk_budget_k=100.0,
    asset_search=None,
    global_data=None,
):
    try:
        budget_k = max(10.0, float(risk_budget_k or 100.0))
        min_z_val = float(min_z if min_z is not None else 0.25)
        candidates: list[dict[str, Any]] = []
        excluded_incomplete = 0

        # 1. Live cross-asset Rates & FX scorecard
        live_df, live_asof = build_live_rates_fx_scorecard(force_refresh=bool(n_clicks))
        scorecard_vol_map: dict[str, float] = {}
        if live_df is not None and not live_df.empty:
            for _, row in live_df.iterrows():
                asset = str(row.get("Asset", ""))
                z_sc = float(row.get("Combined Score", 0.0) or 0.0)
                bucket = "Rates" if row.get("Class") == "Rates" else _pair_bucket(asset)
                vol_str = str(row.get("20D Vol", ""))
                digits = "".join(c for c in vol_str if c.isdigit() or c in ".-")
                ann_vol = _as_float(digits, None) if digits else None
                if ann_vol is not None and ann_vol > 0:
                    scorecard_vol_map[asset.replace("/", "").replace(" Curncy", "").strip().upper()] = ann_vol
                risk_sz = _format_vol_scaled_risk_size(budget_k, bucket, ann_vol)
                conv = round(min(99.0, max(10.0, abs(z_sc) * 45.0)), 1)
                candidates.append({
                    "Asset": asset,
                    "Universe": bucket,
                    "Strategy": "Multivariate (Mom+Carry+Val)",
                    "Direction": str(row.get("Signal", "NEUTRAL")),
                    "Spot / Level": str(row.get("Spot / Yield", "")),
                    "20D Vol": vol_str or "N/A",
                    "Z-Score": round(z_sc, 3),
                    "|Z|": round(abs(z_sc), 3),
                    "Conviction": conv,
                    "Suggested Risk Size": risk_sz,
                    "As-Of": str(row.get("As-Of", live_asof)),
                })

        # 2. Enrich with live canonical CIP FX carry & fx_signal_log
        df_carry = None
        try:
            from src.analytics.engines.fx_carry_engine import FXCarryEngine
            df_carry = FXCarryEngine.fetch_latest_fx_carry()
        except Exception:
            df_carry = None
        if (df_carry is None or df_carry.empty) and hasattr(dao, "datasets"):
            try:
                df_carry = _safe_data(unified_dao.datasets.load("analytics.fx_carry.latest", max_age_hours=24.0))
            except Exception:
                df_carry = None
        if df_carry is not None and not df_carry.empty:
            for _, row in df_carry.iterrows():
                carry_bps = _as_float(_first_present(row, "carry_bps", "Carry (bps)", default=None), None)
                carry_z = _as_float(_first_present(row, "carry_zscore", "Z-Score", default=None), None)
                if carry_bps is None or carry_z is None:
                    excluded_incomplete += 1
                    continue
                pair = str(_first_present(row, "pair", "Pair", "Asset", default="N/A"))
                raw_asof = _first_present(row, "analysis_date", "trade_date", "as_of_date", "date", default=None)
                asof = str(raw_asof)[:10] if raw_asof is not None else "N/A"
                conv = round(min(99.0, max(10.0, abs(carry_z) * 30.0)), 1)
                bucket_c = _pair_bucket(pair)
                ann_vol_c = _lookup_ann_vol_pct(row, scorecard_vol_map, pair)
                candidates.append({
                    "Asset": pair,
                    "Universe": bucket_c,
                    "Strategy": "FX Carry Screener",
                    "Direction": "LONG" if carry_bps >= 0 else "SHORT",
                    "Spot / Level": f"{carry_bps:+.1f} bps",
                    "20D Vol": f"{ann_vol_c:.2f}%" if ann_vol_c is not None else "N/A",
                    "Z-Score": round(carry_z, 3),
                    "|Z|": round(abs(carry_z), 3),
                    "Conviction": conv,
                    "Suggested Risk Size": _format_vol_scaled_risk_size(budget_k, bucket_c, ann_vol_c),
                    "As-Of": asof,
                })

        df_signals = None
        if hasattr(dao, "datasets"):
            try:
                df_signals = _safe_data(unified_dao.datasets.load("analytics.fx_signals.recent", filters={"limit": 100}))
            except Exception:
                df_signals = None
        if df_signals is not None and not df_signals.empty:
            for _, row in df_signals.iterrows():
                conf = _compute_confidence(row.to_dict())
                z_actual = _as_float(_first_present(row, "z_score", "zscore", "Z-Score", "signal_z", default=None), None)
                # Never fabricate Z-Score = conf / 30.0; require source-provided statistical z_score
                if conf is None or z_actual is None:
                    excluded_incomplete += 1
                    continue
                asset = str(_first_present(row, "symbol", "pair", "Pair", default="N/A"))
                bucket_s = _pair_bucket(asset)
                ann_vol_s = _lookup_ann_vol_pct(row, scorecard_vol_map, asset)
                candidates.append({
                    "Asset": asset,
                    "Universe": bucket_s,
                    "Strategy": str(_first_present(row, "model", "strategy", "Strategy", default="Signal")),
                    "Direction": str(_first_present(row, "signal", "direction", "Direction", default="HOLD")).upper(),
                    "Spot / Level": str(_first_present(row, "value", "forward_pips_pnl", "entry_price", default="")),
                    "20D Vol": f"{ann_vol_s:.2f}%" if ann_vol_s is not None else "N/A",
                    "Z-Score": round(z_actual, 3),
                    "|Z|": round(abs(z_actual), 3),
                    "Conviction": round(min(99.0, conf), 1),
                    "Suggested Risk Size": _format_vol_scaled_risk_size(budget_k, bucket_s, ann_vol_s),
                    "As-Of": str(_first_present(row, "trade_date", "created_at", default=live_asof))[:10],
                })

        if not candidates:
            return dbc.Alert("DataStatus.UNAVAILABLE: No active quantitative trade candidates returned from Unified DAO.", color="warning", className="my-3")

        df_res = pd.DataFrame(candidates).drop_duplicates(subset=["Asset", "Strategy", "Direction"]).copy()
        if universe_filter and universe_filter != "All":
            df_res = df_res[df_res["Universe"] == universe_filter]
        if min_z_val > 0.0:
            df_res = df_res[df_res["|Z|"] >= min_z_val]

        if asset_search and str(asset_search).strip():
            clean_tkr = str(asset_search).strip()
            df_res = df_res[df_res["Asset"].str.contains(clean_tkr, case=False, na=False)]

        if df_res.empty:
            return dbc.Alert(f"No trade candidates match Universe={universe_filter}, |Z| >= {min_z_val:.2f}. Try lowering the Z-score threshold.", color="info", className="my-3")

        df_res = df_res.sort_values(["Conviction", "|Z|"], ascending=[False, False]).reset_index(drop=True)
        top_chart = df_res.head(12)
        fig = go.Figure(go.Bar(
            x=top_chart["Asset"] + " (" + top_chart["Strategy"].str.slice(0, 10) + ")",
            y=top_chart["Conviction"],
            marker_color=["#00c853" if "LONG" in d or "RECEIVE" in d or "BUY" in d else ("#ff5252" if "SHORT" in d or "PAY" in d or "SELL" in d else "#94a3b8") for d in top_chart["Direction"]],
            text=[f"{v:.1f}" for v in top_chart["Conviction"]],
            textposition="outside",
        ))
        fig.update_layout(template="plotly_dark", title=f"Top Filtered Trade Candidates ({len(df_res)} total · Risk Budget ${budget_k:.0f}k/day)", yaxis_title="Conviction (0–99)", height=310, margin=dict(l=40, r=20, t=45, b=70))

        table = PerspectiveDataTable(
            data=df_res.to_dict("records"),
            columns=[{"name": str(i), "id": str(i)} for i in df_res.columns],
            style_table={"overflowX": "auto", "maxHeight": "550px", "overflowY": "auto"},
            style_cell={"textAlign": "left", "padding": "8px"},
            style_header={"backgroundColor": "#222", "color": "white", "fontWeight": "bold"},
            style_data={"backgroundColor": "#111", "color": "white"},
            sort_action="native",
            filter_action="native",
            page_size=20,
            style_data_conditional=[
                {"if": {"filter_query": "{Conviction} >= 60", "column_id": "Conviction"}, "color": "#00e676", "fontWeight": "bold"},
                {"if": {"filter_query": '{Direction} = "LONG"', "column_id": "Direction"}, "color": "#00e676", "fontWeight": "bold"},
                {"if": {"filter_query": '{Direction} = "RECEIVE"', "column_id": "Direction"}, "color": "#00e676", "fontWeight": "bold"},
                {"if": {"filter_query": '{Direction} = "SHORT"', "column_id": "Direction"}, "color": "#ff5252", "fontWeight": "bold"},
                {"if": {"filter_query": '{Direction} = "PAY"', "column_id": "Direction"}, "color": "#ff5252", "fontWeight": "bold"},
            ],
        )

        stage_options = [
            {
                "label": f"{r['Direction']} {r['Asset']} | {r['Strategy']} (Z={r['Z-Score']:+.2f}, Size={r['Suggested Risk Size']})",
                "value": f"{r['Asset']}||{r['Direction']}||{r['Universe']}||{r['Strategy']}||{r['Conviction']}||{r['Spot / Level']}||{r['Z-Score']}||{r['Suggested Risk Size']}",
            }
            for _, r in df_res.head(25).iterrows()
        ]
        first_ticket_dict = (
            _build_scanner_ticket_from_encoded(stage_options[0]["value"]).to_dict()
            if stage_options
            else None
        )
        handoff_bar = build_idea_handoff_bar(
            "ts",
            initial_ticket=first_ticket_dict,
            backtest_btn_label="⚡ Jump to Backtest",
            track_btn_label="📌 Track Idea",
        )
        stage_bar = dbc.Card(
            dbc.CardBody(
                dbc.Row(
                    [
                        dbc.Col(
                            dcc.Dropdown(
                                id="ts-stage-select",
                                options=stage_options,
                                value=stage_options[0]["value"] if stage_options else None,
                                clearable=False,
                                className="text-dark",
                            ),
                            md=8,
                        ),
                        dbc.Col(
                            dbc.Button("Stage Ticket → Global State", id="ts-stage-btn", color="secondary", outline=True, size="sm", className="w-100"),
                            md=4,
                        ),
                    ],
                    className="align-items-center g-2",
                )
            ),
            className="mb-2 bg-dark border-secondary",
        )

        children = [
            dbc.Badge(f"Live Unified DAO Candidates: {len(df_res)} · As-Of {df_res['As-Of'].max()} · Universe={universe_filter} · |Z|>={min_z_val:.2f}", color="success", className="mb-3 p-2"),
            stage_bar,
            handoff_bar,
            dcc.Graph(figure=fig, className="mb-3"),
            html.H5("Candidate Blotter & Risk Sizing"),
            table,
        ]
        if excluded_incomplete:
            children.append(dbc.Alert(f"{excluded_incomplete} incomplete record(s) excluded cleanly under Zero-Mock policy.", color="warning", className="mt-2 small py-1"))
        return html.Div(children)
    except Exception as e:
        return html.Div(f"Error scanning for trades: {e}", className="text-danger")


def _build_scanner_ticket_from_encoded(selected_encoded: str) -> TradeTicket:
    parts = str(selected_encoded).split("||")
    symbol = parts[0] if len(parts) > 0 else ""
    direction = parts[1] if len(parts) > 1 else "LONG"
    universe = parts[2] if len(parts) > 2 else "fx"
    strategy = parts[3] if len(parts) > 3 else "scanner"
    conviction = _as_float(parts[4], None) if len(parts) > 4 else None
    entry_raw = parts[5] if len(parts) > 5 else ""
    entry_digits = "".join(c for c in entry_raw if c.isdigit() or c in ".-")
    entry_lvl = _as_float(entry_digits, None) if entry_digits else None
    z_score = _as_float(parts[6], None) if len(parts) > 6 else None
    risk_size = parts[7] if len(parts) > 7 else ""
    return TradeTicket(
        symbol=symbol,
        asset_class="rates" if "RATE" in universe.upper() else "fx",
        instrument_type="spot",
        direction=direction,
        notional=10_000_000.0,
        entry_level=entry_lvl,
        horizon_days=90,
        strategy=strategy,
        conviction=conviction,
        source_tab="trade_scanner_tab",
        backtest_target="strategy",
        backtest_params={"strategy_name": strategy, "lookback_days": 365, "auto_run": False},
        signal_snapshot={"z_score": z_score, "suggested_size": risk_size, "universe": universe},
        rationale=f"Scanned via Trade Scanner ({strategy}, Z={z_score:+.2f})" if z_score is not None else f"Scanned via Trade Scanner ({strategy})",
    )


@callback(
    Output("ts-handoff-ticket", "data"),
    Input("ts-stage-select", "value"),
    prevent_initial_call=True,
)
def sync_scanner_handoff_ticket(selected_encoded):
    """Keep the 1-click Idea Handoff Bar synced with the selected scanner candidate."""
    if not selected_encoded:
        return None
    try:
        return _build_scanner_ticket_from_encoded(selected_encoded).to_dict()
    except Exception:
        return None


@callback(
    Output("global-state", "data", allow_duplicate=True),
    Output("ts-stage-status", "children"),
    Input("ts-stage-btn", "n_clicks"),
    State("ts-stage-select", "value"),
    State("global-state", "data"),
    prevent_initial_call=True,
)
def stage_scanner_ticket(n_clicks, selected_encoded, current_global_state):
    """Stage selected trade scanner candidate into canonical dcc.Store('global-state')."""
    if not n_clicks or not selected_encoded:
        return dash.no_update, dash.no_update
    ticket = _build_scanner_ticket_from_encoded(selected_encoded)
    new_state = merge_ticket_into_global_state(current_global_state, ticket)
    banner = dbc.Alert(
        f"Staged TradeTicket [{ticket.ticket_id}]: {ticket.direction} {ticket.symbol} "
        f"(${ticket.notional / 1e6:.1f}M, {ticket.horizon_days}D) to Global State. Open Expression / Backtest / Portfolio / XVA to hydrate.",
        color="success",
        dismissable=True,
        className="py-2 small",
    )
    return new_state, banner

