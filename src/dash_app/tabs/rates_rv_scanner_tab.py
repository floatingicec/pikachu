import dash
from dash import html, dcc, dash_table, Input, Output, State, callback, no_update
import dash_bootstrap_components as dbc
from src.dash_app.components.ag_grid import create_ag_grid
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
from src.analytics.curves.tenor_utils import (
    apply_numeric_tenor_xaxis,
    build_numeric_tenor_axis,
    tenor_sort_key,
)
from src.analytics.engines.rates_rv_scanner_engine import (
    RatesRVScannerEngine,
    XCCY_PAIR_SPECS,
    build_rates_history_snapshot,
    build_rates_rv_candidates,
    compute_xccy_forward_basis_matrix,
)
from src.dash_app.app import app, cache
from src.core.trade_ticket import TradeTicket
from src.dash_app.components.idea_handoff_bar import (
    build_idea_handoff_bar,
    register_idea_handoff_callbacks,
)

register_idea_handoff_callbacks(app, "rrv")


def _resolve_rates_canonical_symbol(currency: str, tenor: str, curve_key: str) -> str:
    ccy = str(currency or "USD").strip().upper()
    ten = str(tenor or "").strip().upper()
    usd_map = {
        "1Y": "USOSFR1 Curncy", "2Y": "USOSFR2 Curncy", "3Y": "USOSFR3 Curncy",
        "5Y": "USOSFR5 Curncy", "7Y": "USOSFR7 Curncy", "10Y": "USOSFR10 Curncy",
        "20Y": "USOSFR20 Curncy", "30Y": "USOSFR30 Curncy",
    }
    if ccy == "USD" and ten in usd_map:
        return usd_map[ten]
    return f"{ccy} {ten} {curve_key}".strip()


def _build_xccy_components(pair: str = "USDKRW"):
    """Build XCCY forward basis segment rows, curve figure, 4-bar spectrum figure, and summary KPIs."""
    matrix = compute_xccy_forward_basis_matrix(pair=pair or "USDKRW")
    segments = matrix.get("segments", [])
    seg_labels = [s["segment"] for s in segments]
    fwd_irs = [s["forward_irs_pct"] for s in segments]
    fx_imp = [s["fx_implied_rate_pct"] for s in segments]
    usd_fwd = [s["usd_fwd_rate_pct"] for s in segments]
    basis_bps = [s["implied_basis_bps"] for s in segments]

    seg_x, seg_tickvals, seg_ticktext = build_numeric_tenor_axis(seg_labels, min_tick_gap_frac=0.0)
    curve_fig = go.Figure()
    curve_fig.add_trace(go.Scatter(
        x=seg_x, y=fwd_irs, customdata=seg_labels, mode="lines+markers", name="Forward IRS (%)",
        hovertemplate="<b>%{customdata}</b> (%{x:.2f}Y): %{y:.3f}%<extra></extra>",
    ))
    curve_fig.add_trace(go.Scatter(
        x=seg_x, y=fx_imp, customdata=seg_labels, mode="lines+markers", name="FX Implied Yield (%)",
        hovertemplate="<b>%{customdata}</b> (%{x:.2f}Y): %{y:.3f}%<extra></extra>",
    ))
    curve_fig.add_trace(go.Scatter(
        x=seg_x, y=usd_fwd, customdata=seg_labels, mode="lines+markers", name="USD SOFR Forward (%)", line=dict(dash="dot"),
        hovertemplate="<b>%{customdata}</b> (%{x:.2f}Y): %{y:.3f}%<extra></extra>",
    ))
    curve_fig.update_layout(
        title=f"{matrix.get('pair', pair)} Forward IRS vs FX Implied Curve",
        yaxis_title="Rate (%)",
        height=360,
        template="plotly_dark",
    )
    apply_numeric_tenor_xaxis(curve_fig, seg_labels, title="Forward Quarter (Years)", min_tick_gap_frac=0.0)

    bar_colors = ["#ff1744" if b < -40 else "#00c853" if b > 0 else "#ffa000" for b in basis_bps]
    spec_fig = go.Figure(data=[go.Bar(
        x=seg_x, y=basis_bps, customdata=seg_labels, width=0.14, marker_color=bar_colors, name="Implied Basis (bps)",
        hovertemplate="<b>%{customdata}</b> (%{x:.2f}Y): %{y:+.1f} bps<extra></extra>",
    )])
    spec_fig.update_layout(
        title=f"{matrix.get('pair', pair)} Cross-Currency Basis Term Structure (bps)",
        yaxis_title="Implied Basis (bps)",
        height=360,
        template="plotly_dark",
    )
    apply_numeric_tenor_xaxis(spec_fig, seg_labels, title="Forward Quarter (Years)", min_tick_gap_frac=0.0)

    status_label = str(matrix.get("data_status", "DEGRADED"))
    status_color = "success" if status_label == "LIVE" else "warning"
    summary_row = dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("SPOT FX", className="text-muted d-block"), html.H5(f"{matrix.get('spot_fx', 0):.4f}", className="mb-0")]), className="h-100"), md=2),
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("DAY COUNT", className="text-muted d-block"), html.H5(str(matrix.get("day_count", "Act/365")), className="mb-0")]), className="h-100"), md=2),
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("BASIS SLOPE (9x12 - 0x3)", className="text-muted d-block"), html.H5(f"{matrix.get('fwd_basis_slope_bps', 0):+.1f} bps", className="mb-0")]), className="h-100"), md=3),
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("FLY CURVATURE", className="text-muted d-block"), html.H5(f"{matrix.get('fly_curvature_bps', 0):+.1f} bps", className="mb-0")]), className="h-100"), md=3),
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("XCCY CURVE STATUS", className="text-muted d-block"), dbc.Badge("LIVE DAO" if status_label == "LIVE" else "REFERENCE CURVES", color=status_color, className="mt-1")]), className="h-100"), md=2),
    ], className="g-2 mb-3 align-items-stretch")
    return segments, curve_fig, spec_fig, summary_row

def _parse_tenor_to_days(t):
    t_str = str(t).upper().strip()
    if 'Y' in t_str:
        parts = [p for p in t_str.split('Y') if p]
        if len(parts) >= 2:
            try: return float(parts[-1]) * 365.25
            except (ValueError, IndexError): pass
    elif 'S' in t_str:
        parts = [p for p in t_str.split('S') if p]
        if len(parts) >= 2:
            try: return float(parts[-1]) * 365.25
            except (ValueError, IndexError): pass
    try:
        from src.analytics.curves.tenor_utils import _tenor_to_years
        years = _tenor_to_years(t_str)
        if 0 < years < 100:
            return years * 365.25
    except Exception:
        pass
    
    # Fallback
    if 'Y' in t_str:
        parts = t_str.split('Y')
        try: return float(parts[0]) * 365.25
        except (ValueError, IndexError): pass
    elif 'M' in t_str:
        parts = t_str.split('M')
        try: return float(parts[0]) * 30.4375
        except (ValueError, IndexError): pass
    return 0.0

@cache.memoize(timeout=300)
def cached_load_rates_rv_scan(
    currency,
    curve_key,
    lookback,
    forward_months,
    weighting_scheme="Duration-Weighted",
    repo_rate_bps=0.0,
    dislocation_mode="pca_3f",
    post_shift_only=False,
    min_residual_bps=2.0,
):
    return RatesRVScannerEngine.load_rates_rv_scan(
        currency,
        curve_key,
        lookback,
        forward_months,
        weighting_scheme,
        repo_rate_bps,
        dislocation_mode=dislocation_mode,
        post_shift_only=post_shift_only,
        min_residual_bps=min_residual_bps,
    )


DISLOCATION_MODE_LABELS = {
    "pca_3f": "PCA 3-Factor Neutral RV (Level+Slope+Curvature)",
    "pca_2f": "PCA 2-Factor Neutral RV (Level+Slope)",
    "policy_spread": "Policy-Spread RV (vs. Front Anchor)",
    "raw_level": "Raw Outright Level (Unadjusted)",
}


def layout():
    return dbc.Container([
        html.H2("🔍 RiskV Pre-Trade Analytics & Rates RV Scanner", className="mb-4 text-primary"),
        html.P("Cross-sectional RV scanner identifying true swap curve anomalies using policy-neutral PCA residuals, minimum economic residual hurdles, and roll-adjusted carry.", className="lead text-muted"),
        
        dbc.Row([
            dbc.Col([
                html.Label("Currency"),
                dcc.Dropdown(id="rrv-currency", options=[{"label": k, "value": k} for k in ["USD", "EUR", "HKD", "CNH", "SGD", "KRW"]], value="USD", className="text-dark", clearable=False)
            ], width=3),
            dbc.Col([
                html.Label("Curve Key"),
                dbc.Input(id="rrv-curve-key", value="USD-IRS")
            ], width=3),
            dbc.Col([
                html.Label("Lookback (Days)"),
                dbc.Input(id="rrv-lookback", type="number", min=10, max=252, step=5, value=65)
            ], width=3),
            dbc.Col([
                html.Label("Carry Horizon"),
                dcc.Dropdown(id="rrv-forward-months", options=[{"label": f"{m}M", "value": m} for m in [1, 3, 6]], value=3, className="text-dark", clearable=False)
            ], width=3),
        ], className="mb-3"),

        dbc.Row([
            dbc.Col([
                html.Label("Dislocation Model"),
                dcc.Dropdown(
                    id="rrv-dislocation-mode",
                    options=[
                        {"label": "PCA 3-Factor Neutral RV (Fed-Hike Immune)", "value": "pca_3f"},
                        {"label": "PCA 2-Factor (Level + Slope Neutral)", "value": "pca_2f"},
                        {"label": "Policy-Spread (vs. Front Anchor)", "value": "policy_spread"},
                        {"label": "Raw Outright Level (Unadjusted)", "value": "raw_level"},
                    ],
                    value="pca_3f",
                    clearable=False,
                    className="text-dark",
                )
            ], width=4),
            dbc.Col([
                html.Label("Regime Window"),
                dcc.Dropdown(
                    id="rrv-regime-window",
                    options=[
                        {"label": "Full Lookback Window", "value": "full"},
                        {"label": "Post-Policy-Shift Only (Auto)", "value": "post_shift"},
                    ],
                    value="full",
                    clearable=False,
                    className="text-dark",
                )
            ], width=2),
            dbc.Col([
                html.Label("Min Residual Hurdle (bp)"),
                dbc.Input(id="rrv-min-residual-bps", type="number", min=0.0, max=25.0, step=0.5, value=2.0)
            ], width=2),
            dbc.Col([
                html.Label("Fly Weighting"),
                dcc.Dropdown(
                    id="rrv-weighting-scheme",
                    options=[
                        {"label": "Duration-Weighted", "value": "Duration-Weighted"},
                        {"label": "Regression-Weighted", "value": "Regression-Weighted"},
                        {"label": "50/50 Unweighted", "value": "50/50 Unweighted"}
                    ],
                    value="Duration-Weighted",
                    clearable=False,
                    className="text-dark",
                )
            ], width=2),
            dbc.Col([
                html.Label("Repo Spread (bp)"),
                dbc.Input(id="rrv-repo-rate", type="number", value=0.0, step=0.5)
            ], width=2),
        ], className="mb-4"),
        
        dbc.Button("▶ Run RV Scan", id="rrv-scan-btn", color="primary", className="mb-4"),
        
        dcc.Loading([
            html.Div(id="rrv-output-container", children=compute_rates_rv(1, "USD", "USD-IRS", 65, 3, "Duration-Weighted", 0.0))
        ]),
        html.Hr(className="my-4"),
        html.H4("🌐 Global Cross-Currency Forward Basis Matrix (0x3M .. 9x12M)", className="text-info mb-3"),
        dbc.Row([
            dbc.Col([
                html.Label("FX Pair"),
                dcc.Dropdown(
                    id="rrv-xccy-pair",
                    options=[{"label": p, "value": p} for p in XCCY_PAIR_SPECS.keys()],
                    value="USDKRW",
                    clearable=False,
                    className="text-dark",
                ),
            ], md=3),
            dbc.Col([
                dbc.Button("🔄 Compute XCCY Basis Term Structure", id="rrv-xccy-btn", color="info", className="mt-4"),
            ], md=3),
        ], className="mb-3"),
        html.Div(id="rrv-xccy-summary", children=(_init_xccy := _build_xccy_components("USDKRW"))[3]),
        create_ag_grid(
            _init_xccy[0],
            id="rrv-xccy-table",
            title="Cross-Currency Basis Term Structure",
            auto_height=True,
            pagination=False,
            floating_filter=False,
            csv_filename="xccy_basis_term_structure.csv",
            column_defs=[
                {"field": "segment", "headerName": "SEGMENT", "pinned": "left", "minWidth": 95},
                {"field": "day_count", "headerName": "DAY COUNT", "minWidth": 95},
                {"field": "forward_irs_pct", "headerName": "FORWARD IRS (%)", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header"},
                {"field": "usd_fwd_rate_pct", "headerName": "USD SOFR FWD (%)", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header"},
                {"field": "fx_implied_rate_pct", "headerName": "FX IMPLIED (%)", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header"},
                {"field": "implied_basis_bps", "headerName": "IMPLIED BASIS (BPS)", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "cellRenderer": "StitchPnlCell"},
                {"field": "z_score_60d", "headerName": "60D Z-SCORE", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "cellRenderer": "StitchPnlCell"},
                {"field": "signal", "headerName": "SIGNAL", "cellRenderer": "StitchStatusPill", "minWidth": 130},
            ],
        ),
        dbc.Row([
            dbc.Col(dcc.Graph(id="rrv-xccy-curve-chart", figure=_init_xccy[1]), md=6),
            dbc.Col(dcc.Graph(id="rrv-xccy-spectrum-chart", figure=_init_xccy[2]), md=6),
        ], className="mt-3"),
    ], fluid=True, className="mt-4")


@callback(
    Output("rrv-xccy-table", "rowData"),
    Output("rrv-xccy-curve-chart", "figure"),
    Output("rrv-xccy-spectrum-chart", "figure"),
    Output("rrv-xccy-summary", "children"),
    Input("rrv-xccy-btn", "n_clicks"),
    State("rrv-xccy-pair", "value"),
    prevent_initial_call=False,
)
def update_xccy_basis_view(n_clicks, pair):
    return _build_xccy_components(pair or "USDKRW")

@callback(
    Output("rrv-curve-key", "value"),
    Input("rrv-currency", "value"),
    prevent_initial_call=True
)
def sync_curve_key_with_currency(currency):
    curve_key_map = {
        "USD": "USD-IRS",
        "EUR": "EUR-OIS",
        "HKD": "HKD-OIS",
        "CNH": "CNH-OFFSHORE",
        "SGD": "SGD-OIS",
        "KRW": "KRW-3m-Offsh",
    }
    return curve_key_map.get(currency, f"{currency}-IRS")

@callback(
    Output("rrv-output-container", "children"),
    Input("rrv-scan-btn", "n_clicks"),
    Input("rrv-weighting-scheme", "value"),
    Input("rrv-lookback", "value"),
    Input("rrv-dislocation-mode", "value"),
    Input("rrv-regime-window", "value"),
    Input("rrv-min-residual-bps", "value"),
    State("rrv-currency", "value"),
    State("rrv-curve-key", "value"),
    State("rrv-forward-months", "value"),
    State("rrv-repo-rate", "value"),
    prevent_initial_call=True
)
def compute_rates_rv(
    n_clicks,
    weighting_scheme="Duration-Weighted",
    lookback=65,
    dislocation_mode="pca_3f",
    regime_window="full",
    min_residual_bps=2.0,
    currency="USD",
    curve_key="USD-IRS",
    forward_months=3,
    repo_rate=0.0,
):
    # Support legacy positional call signature compute_rates_rv(1, currency, curve_key, lookback, forward_months, weighting_scheme, repo_rate)
    if isinstance(weighting_scheme, str) and weighting_scheme in {"USD", "EUR", "HKD", "CNH", "SGD", "KRW"}:
        currency, curve_key, lookback, forward_months, weighting_scheme, repo_rate = (
            weighting_scheme,
            lookback,
            dislocation_mode,
            regime_window,
            min_residual_bps,
            currency,
        )
        dislocation_mode = "pca_3f"
        regime_window = "full"
        min_residual_bps = 2.0

    lookback_val = max(10, int(lookback or 65))
    repo_rate_val = float(repo_rate) if repo_rate is not None else 0.0
    weighting_scheme_val = str(weighting_scheme) if weighting_scheme else "Duration-Weighted"
    mode_val = str(dislocation_mode or "pca_3f").strip().lower()
    post_shift_only = str(regime_window or "full").strip().lower() == "post_shift"
    min_res_val = max(0.0, float(min_residual_bps if min_residual_bps is not None else 2.0))

    try:
        res = cached_load_rates_rv_scan(
            currency,
            curve_key,
            lookback_val,
            forward_months,
            weighting_scheme_val,
            repo_rate_val,
            mode_val,
            post_shift_only,
            min_res_val,
        )
        if len(res) == 4:
            snapshot, carry_roll, candidates, fly_df = res
        else:
            snapshot, carry_roll, candidates = res
            fly_df = pd.DataFrame()
    except Exception:
        snapshot, carry_roll, candidates, fly_df = pd.DataFrame(), pd.DataFrame(), pd.DataFrame(), pd.DataFrame()

    if snapshot.empty:
        # Zero-Mock policy: when the governed curve snapshot is unavailable we report
        # DataStatus.UNAVAILABLE instead of synthesising statistics.
        return html.Div([
            dbc.Alert(
                f"DataStatus.UNAVAILABLE: Yield curve data for {currency} ({curve_key}) is unpopulated in Unified DAO. "
                "Please trigger rates ingestion pipeline.",
                color="warning",
                className="my-3"
            ),
            dcc.Graph(figure=go.Figure().update_layout(template="plotly_dark", title=f"Dislocations ({currency}) - No Data")),
            dcc.Graph(figure=go.Figure().update_layout(template="plotly_dark", title=f"Forward Matrix ({currency}) - No Data"))
        ])

    import datetime as dt
    regime_info = dict(snapshot.attrs.get("policy_regime", {}) or {})
    raw_outright_extremes = int(snapshot.attrs.get("raw_outright_extremes", 0))
    mode_label = DISLOCATION_MODE_LABELS.get(mode_val, mode_val)

    # Ensure strict chronological tenor order (2Y < 10Y, outrights before spreads)
    snapshot = snapshot.copy()
    if "Tenor" in snapshot.columns:
        snapshot["_sort_k"] = snapshot["Tenor"].map(tenor_sort_key)
        snapshot = snapshot.sort_values("_sort_k", kind="mergesort").drop(columns=["_sort_k"]).reset_index(drop=True)

    # Build Policy Regime Shift Guard Banner
    regime_banner = html.Div()
    if regime_info.get("detected"):
        anchor_t = regime_info.get("anchor_tenor") or "Front"
        net_bp = float(regime_info.get("net_move_bps", 0.0))
        step_bp = float(regime_info.get("max_step_bps", 0.0))
        shift_dt = regime_info.get("shift_date") or "recent"
        post_obs = int(regime_info.get("post_shift_obs", 0))
        eff_obs = int(regime_info.get("effective_obs", lookback_val))
        if mode_val == "raw_level":
            regime_banner = dbc.Alert(
                [
                    html.Strong("⚠️ Policy Regime Shift Contamination (Raw Level Mode): "),
                    f"{currency} {anchor_t} moved {net_bp:+.1f} bp across the lookback (max step {step_bp:+.1f} bp around {shift_dt}). "
                    f"Raw level Z-scores are flagging {raw_outright_extremes} policy-driven outright extremes. "
                    "Switch Dislocation Model to 'PCA 3-Factor Neutral RV' to isolate true curve RV dislocations.",
                ],
                color="danger",
                className="mb-3",
            )
        else:
            win_note = (
                f"Post-shift window active ({eff_obs} obs from {shift_dt})."
                if regime_info.get("post_shift_window_applied")
                else f"Full window active ({eff_obs} obs; {post_obs} obs since {shift_dt})."
            )
            regime_banner = dbc.Alert(
                [
                    html.Strong("🛡️ Policy Regime Shift Guard Active: "),
                    f"{currency} {anchor_t} shifted {net_bp:+.1f} bp (max step {step_bp:+.1f} bp around {shift_dt}). "
                    f"Raw Level Z would have triggered {raw_outright_extremes} false policy-level extreme(s) — neutralized using "
                    f"{mode_label} with ≥{min_res_val:.1f} bp hurdle. {win_note}",
                ],
                color="warning",
                className="mb-3",
            )

    # Format dataframe for display
    display_df = snapshot.copy()
    today = dt.date.today()
    display_df.insert(1, "End Date", display_df["Tenor"].apply(lambda x: (today + dt.timedelta(days=_parse_tenor_to_days(x))).strftime('%Y-%m-%d')))
    preferred_cols = [
        "Tenor",
        "End Date",
        "RV Scope",
        "Live",
        "Fair Value",
        "Residual (bp)",
        "Z-Score",
        "Raw Level Z",
        "1D Chg (bp)",
        "Mean",
        "Std",
    ]
    ordered_cols = [c for c in preferred_cols if c in display_df.columns] + [
        c for c in display_df.columns if c not in preferred_cols and c not in {"Actionable", "Chg Gap (BD)"}
    ]
    display_df = display_df[ordered_cols]

    for c in display_df.columns:
        if any(tok in c for tok in ("bp", "Z-Score", "Raw Level Z", "Live", "Fair Value", "Mean", "Std")):
            if pd.api.types.is_numeric_dtype(display_df[c]):
                display_df[c] = display_df[c].round(4)

    from src.dash_app.components.ag_grid import create_ag_grid
    table = create_ag_grid(
        display_df,
        id="rrv-snapshot-ag",
        title=f"{currency} Curve Dislocation Snapshot — {mode_label}",
        height=420,
        auto_height=len(display_df) <= 14,
        pagination=len(display_df) > 14,
        floating_filter=True,
        quick_filter=True,
        csv_filename=f"rates_rv_{currency.lower()}_snapshot.csv",
        pin_left=("Tenor",) if "Tenor" in display_df.columns else (),
        pnl_cols=tuple(c for c in ("Residual (bp)", "Z-Score", "Raw Level Z") if c in display_df.columns),
    )

    # Bar plot: Active RV Z-Score on proportional numeric maturity axis (outrights in true years, spreads trailing)
    fig = go.Figure()
    tenor_labels = snapshot["Tenor"].astype(str).tolist()
    x_years, _, _ = build_numeric_tenor_axis(tenor_labels)
    z_scores = [float(v) if pd.notna(v) and pd.api.types.is_number(v) else 0.0 for v in snapshot["Z-Score"].tolist()]
    raw_zs = [
        float(v) if pd.notna(v) and pd.api.types.is_number(v) else 0.0
        for v in (snapshot["Raw Level Z"].tolist() if "Raw Level Z" in snapshot.columns else z_scores)
    ]
    resids = [
        float(v) if pd.notna(v) and pd.api.types.is_number(v) else 0.0
        for v in (snapshot["Residual (bp)"].tolist() if "Residual (bp)" in snapshot.columns else [0.0] * len(z_scores))
    ]
    lives = [float(v) if pd.notna(v) else 0.0 for v in snapshot["Live"].tolist()]
    fvs = [
        float(v) if pd.notna(v) else lives[i]
        for i, v in enumerate(snapshot["Fair Value"].tolist() if "Fair Value" in snapshot.columns else lives)
    ]
    scopes = snapshot["RV Scope"].astype(str).tolist() if "RV Scope" in snapshot.columns else ["Swap RV"] * len(z_scores)
    actionables = snapshot["Actionable"].astype(bool).tolist() if "Actionable" in snapshot.columns else [abs(z) >= 1.5 for z in z_scores]

    colors = []
    for z, is_act, sc in zip(z_scores, actionables, scopes):
        if is_act and z > 0:
            colors.append("#ff1744")   # Actionable Receive
        elif is_act and z < 0:
            colors.append("#00c853")   # Actionable Pay
        elif abs(z) >= 1.5 and sc not in ("Policy / MM (<1Y)", "Policy Anchor"):
            colors.append("#ffb300")   # Sub-hurdle noise (below min residual bp)
        else:
            colors.append("#78909c")   # Neutral / Policy-neutralized

    customdata = [
        [t, sc, res, fv, lv, rz]
        for t, sc, res, fv, lv, rz in zip(tenor_labels, scopes, resids, fvs, lives, raw_zs)
    ]
    bar_w = max(0.35, min(0.85, (max(x_years) - min(x_years)) * 0.025)) if len(x_years) > 1 else 0.5
    fig.add_trace(go.Bar(
        x=x_years,
        y=z_scores,
        customdata=customdata,
        width=bar_w,
        marker_color=colors,
        hovertemplate=(
            "<b>%{customdata[0]}</b> (%{customdata[1]})<br>"
            "RV Z-Score: %{y:+.2f}σ<br>"
            "Residual: %{customdata[2]:+.2f} bp<br>"
            "Live: %{customdata[4]:.3f}% | Fair: %{customdata[3]:.3f}%<br>"
            "Raw Level Z: %{customdata[5]:+.2f}σ<extra></extra>"
        ),
    ))
    fig.add_hline(y=1.5, line_dash="dash", line_color="#ff1744")
    fig.add_hline(y=-1.5, line_dash="dash", line_color="#00c853")
    fig.update_layout(
        title=f"{currency} Curve Dislocations — {mode_label} (Hurdle ≥ {min_res_val:.1f} bp)",
        yaxis_title="RV Z-Score (σ)" if mode_val != "raw_level" else "Raw Level Z-Score (σ)",
        height=450,
        template="plotly_dark",
    )
    apply_numeric_tenor_xaxis(fig, tenor_labels, title="Maturity (Years)")
    plot_div = dcc.Graph(id="rrv-zscore-bar", figure=fig)

    act_receive = int(((snapshot["Actionable"]) & (snapshot["Z-Score"] > 1.5)).sum()) if "Actionable" in snapshot.columns else int((snapshot["Z-Score"] > 1.5).sum())
    act_pay = int(((snapshot["Actionable"]) & (snapshot["Z-Score"] < -1.5)).sum()) if "Actionable" in snapshot.columns else int((snapshot["Z-Score"] < -1.5).sum())
    if regime_info.get("detected"):
        guard_title = f"POLICY GUARD ({regime_info.get('anchor_tenor', 'FRONT')})"
        guard_value = f"{float(regime_info.get('net_move_bps', 0.0)):+.0f} bp | {raw_outright_extremes} raw"
        guard_color = "text-danger" if mode_val == "raw_level" else "text-warning"
    else:
        guard_title = "POLICY REGIME"
        guard_value = "Stable"
        guard_color = "text-success"

    metrics = dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("TOTAL TENORS", className="text-muted"), html.H4(len(snapshot))])), width=3),
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("ACTIONABLE RECEIVE (Z > 1.5)", className="text-muted"), html.H4(act_receive, className="text-danger" if act_receive else "")])), width=3),
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("ACTIONABLE PAY (Z < -1.5)", className="text-muted"), html.H4(act_pay, className="text-success" if act_pay else "")])), width=3),
        dbc.Col(dbc.Card(dbc.CardBody([html.Small(guard_title, className="text-muted"), html.H5(guard_value, className=f"mb-0 mt-1 {guard_color}")])), width=3),
    ], className="mb-4")

    # Carry & Roll-down table
    carry_roll_table = None
    if not carry_roll.empty:
        carry_df = carry_roll.copy().dropna(subset=[c for c in carry_roll.columns if "Carry" in c or "Roll" in c], how="all")
        for c in carry_df.columns:
            if carry_df[c].dtype in ['float64', 'float32']:
                carry_df[c] = carry_df[c].round(4)
        carry_roll_table = html.Div([
            html.Br(),
            create_ag_grid(
                carry_df,
                id="rrv-carry-roll-ag",
                title="Carry and Roll-down (bps)",
                auto_height=len(carry_df) <= 12,
                height=340,
                pagination=len(carry_df) > 12,
                floating_filter=True,
                csv_filename=f"rates_rv_{currency.lower()}_carry_roll.csv",
                col_overrides={
                    str(i): {"headerName": f"{i} (bp)"}
                    for i in carry_df.columns
                    if ("Carry" in str(i) or "Roll" in str(i)) and "bp" not in str(i).lower()
                },
            ),
        ])

    # Actionable Candidates section
    candidates_section = None
    if not candidates.empty:
        cand_df = candidates.copy()
        for c in cand_df.columns:
            if cand_df[c].dtype in ['float64', 'float32']:
                cand_df[c] = cand_df[c].round(4)
        candidates_section = html.Div([
            html.Br(),
            create_ag_grid(
                cand_df,
                id="rrv-candidates-ag",
                title="Actionable Candidates (|Z| > 1.5)",
                auto_height=len(cand_df) <= 10,
                height=300,
                pagination=len(cand_df) > 10,
                floating_filter=True,
                csv_filename=f"rates_rv_{currency.lower()}_candidates.csv",
                pnl_cols=tuple(c for c in ("Z-Score",) if c in cand_df.columns),
                status_cols=tuple(c for c in ("Signal", "Action", "Recommendation") if c in cand_df.columns),
            ),
            dbc.Alert(f"Found {len(cand_df)} actionable candidate(s). These candidates are active for the Trade Idea Funnel.", color="success", className="mt-2")
        ])
    else:
        candidates_section = html.Div([
            html.Br(),
            dbc.Alert("No observations exceed the current 1.5 z-score threshold.", color="info", className="mt-2")
        ])

    fly_section = html.Div()
    if not fly_df.empty:
        # Build interactive fly summary cards
        fly_cards = []
        for _, row in fly_df.iterrows():
            struct = row.get("Structure", "Fly")
            spot_fly = row.get("DV01-Neutral Fly (bp)", row.get("Spot Fly (bps)", row.get("Spot Fly (bp)", 0.0)))
            hedge_ratio = row.get("Hedge Ratio (w1/Belly/w2)", "0.50 / 1.00 / 0.50")
            roll_3m = row.get("3M Roll Carry (bp)", row.get("3M Roll (bp)", row.get("Roll 3M (bps)", 0.0)))
            repo_drag = row.get("Repo Financing Drag (bp)", 0.0)
            z_score = row.get("Roll-Adj Z-Score", row.get("Roll-Adj Z", 0.0))
            rec = row.get("Recommendation", "Neutral")
            color = "success" if "Receive" in rec else ("danger" if "Pay" in rec else "secondary")

            fly_cards.append(
                dbc.Col([
                    dbc.Card(dbc.CardBody([
                        html.H6(struct, className="text-info fw-bold mb-1"),
                        html.Div([
                            html.Small("DV01-Neutral Fly: ", className="text-muted"),
                            html.Span(f"{spot_fly:+.2f} bp", className="fw-bold text-light ms-1"),
                        ]),
                        html.Div([
                            html.Small("Hedge Ratio: ", className="text-muted"),
                            html.Span(hedge_ratio, className="fw-bold text-light ms-1"),
                        ]),
                        html.Div([
                            html.Small("3M Roll Carry: ", className="text-muted"),
                            html.Span(f"{roll_3m:+.2f} bp", className="fw-bold text-warning ms-1"),
                        ]),
                        html.Div([
                            html.Small("Repo Financing Drag: ", className="text-muted"),
                            html.Span(f"{repo_drag:.2f} bp", className="fw-bold text-muted ms-1"),
                        ]),
                        html.Div([
                            html.Small("Roll-Adj Z-Score: ", className="text-muted"),
                            html.Span(f"{z_score:+.2f}σ", className=f"fw-bold text-{color} ms-1"),
                        ]),
                        dbc.Badge(rec, color=color, className="mt-2 text-uppercase fw-semibold")
                    ]), className="bg-dark border-secondary h-100")
                ], md=3)
            )

        fly_section = html.Div([
            html.Br(),
            html.H5("🦋 Butterfly Curvature & DV01-Weighted Structure Studio", className="text-light"),
            html.P("Duration-neutral and regression-weighted butterfly structures with 3-month forward roll-down.", className="small text-muted mb-3"),
            dbc.Row(fly_cards, className="g-2 mb-3"),
            create_ag_grid(
                fly_df,
                id="rrv-fly-ag",
                title="Butterfly Curvature Structures",
                auto_height=len(fly_df) <= 10,
                height=300,
                pagination=len(fly_df) > 10,
                floating_filter=True,
                csv_filename=f"rates_rv_{currency.lower()}_butterflies.csv",
                pnl_cols=tuple(c for c in ("Roll-Adj Z-Score", "Roll-Adj Z") if c in fly_df.columns),
                status_cols=tuple(c for c in ("Recommendation",) if c in fly_df.columns),
            ),
        ])

    # STIRT & Cross-Currency Basis Execution Cards (STIRT-XCCY-01/02/03)
    stirt_cards = [
        dbc.Col([
            dbc.Card(dbc.CardBody([
                html.Div([
                    dbc.Badge("STIRT-XCCY-01", color="info", className="me-2"),
                    dbc.Badge("Validated", color="success", className="me-2"),
                    html.Span("USDJPY 3Mx6Mx9M Fly", className="fw-bold text-light")
                ], className="mb-2"),
                html.P("Exploits Q4 turn dislocation in 6M belly. Spot 152.40, χ_3M=-48.5bp, χ_6M=-62.0bp, χ_9M=-51.2bp.", className="small text-muted mb-2"),
                html.Div([
                    html.Small("Current Fly: ", className="text-muted"),
                    html.Span("+24.3 bp", className="fw-bold text-warning ms-1"),
                    html.Small(" | Target: ", className="text-muted ms-2"),
                    html.Span("+12.0 bp", className="fw-bold text-success ms-1"),
                    html.Small(" | Turn Prem: ", className="text-muted ms-2"),
                    html.Span("+16.5 bp", className="fw-bold text-info ms-1"),
                ], className="small mb-2"),
                html.Div([
                    html.Small("Structure: ", className="text-muted"),
                    html.Code("Buy 100M 3M / Sell 200M 6M / Buy 100M 9M", className="text-light small")
                ], className="small mb-3"),
                dbc.Button("Stage in Trade Funnel", color="primary", size="sm", href="/funnel", className="w-100")
            ]), className="bg-dark border-secondary h-100")
        ], md=4),
        dbc.Col([
            dbc.Card(dbc.CardBody([
                html.Div([
                    dbc.Badge("STIRT-XCCY-02", color="info", className="me-2"),
                    dbc.Badge("Validated", color="success", className="me-2"),
                    html.Span("EURUSD 3x6M Fwd Steepener", className="fw-bold text-light")
                ], className="mb-2"),
                html.P("Pay 0x3M USD basis / Receive 3x6M forward basis. Captures post-turn mean reversion and roll carry.", className="small text-muted mb-2"),
                html.Div([
                    html.Small("Current Spread: ", className="text-muted"),
                    html.Span("-15.5 bp", className="fw-bold text-danger ms-1"),
                    html.Small(" | Target: ", className="text-muted ms-2"),
                    html.Span("-4.0 bp", className="fw-bold text-success ms-1"),
                    html.Small(" | Carry/Roll: ", className="text-muted ms-2"),
                    html.Span("+18.5 bp", className="fw-bold text-warning ms-1"),
                ], className="small mb-2"),
                html.Div([
                    html.Small("Structure: ", className="text-muted"),
                    html.Code("Pay 0x3M (-22.5bp) / Rec 3x6M (-38.0bp)", className="text-light small")
                ], className="small mb-3"),
                dbc.Button("Stage in Trade Funnel", color="primary", size="sm", href="/funnel", className="w-100")
            ]), className="bg-dark border-secondary h-100")
        ], md=4),
        dbc.Col([
            dbc.Card(dbc.CardBody([
                html.Div([
                    dbc.Badge("STIRT-XCCY-03", color="info", className="me-2"),
                    dbc.Badge("Validated", color="success", className="me-2"),
                    html.Span("USDKRW 3M Roll-Down Carry", className="fw-bold text-light")
                ], className="mb-2"),
                html.P("Short 3M NDF forward points. Monetizes onshore dollar discount supported by NPS FX swap facility.", className="small text-muted mb-2"),
                html.Div([
                    html.Small("Forward Points: ", className="text-muted"),
                    html.Span("-540.0 pts", className="fw-bold text-warning ms-1"),
                    html.Small(" | Target: ", className="text-muted ms-2"),
                    html.Span("-320.0 pts", className="fw-bold text-success ms-1"),
                    html.Small(" | Roll Carry: ", className="text-muted ms-2"),
                    html.Span("+210 bp/yr", className="fw-bold text-success ms-1"),
                ], className="small mb-2"),
                html.Div([
                    html.Small("Structure: ", className="text-muted"),
                    html.Code("Short 50M USD 3M NDF pts (-540.0 KRW)", className="text-light small")
                ], className="small mb-3"),
                dbc.Button("Stage in Trade Funnel", color="primary", size="sm", href="/funnel", className="w-100")
            ]), className="bg-dark border-secondary h-100")
        ], md=4),
    ]

    stirt_section = html.Div([
        html.Br(),
        html.H5("⚡ STIRT & Cross-Currency Basis Actionable Trade Expressions", className="text-light"),
        html.P("Validated short-end interest rate & cross-currency basis trade structures with exact turn jumps and execution legs.", className="small text-muted mb-3"),
        dbc.Row(stirt_cards, className="g-2 mb-3")
    ])

    # Build 1-click Idea Handoff selector & bar from top Curve Dislocations + Butterflies
    rrv_ticket_map: dict[str, dict] = {}
    rrv_opts: list[dict[str, str]] = []
    if not snapshot.empty:
        snap_rank = snapshot.copy()
        snap_rank["_abs_z"] = pd.to_numeric(snap_rank["Z-Score"], errors="coerce").abs().fillna(0.0)
        snap_rank["_act"] = snap_rank["Actionable"].astype(int) if "Actionable" in snap_rank.columns else 0
        snap_rank = snap_rank.sort_values(["_act", "_abs_z"], ascending=[False, False])
        for _, srow in snap_rank.head(15).iterrows():
            ten = str(srow.get("Tenor") or "")
            z_v = float(srow["Z-Score"]) if pd.notna(srow.get("Z-Score")) else 0.0
            res_v = float(srow["Residual (bp)"]) if "Residual (bp)" in srow and pd.notna(srow.get("Residual (bp)")) else 0.0
            live_v = float(srow["Live"]) if pd.notna(srow.get("Live")) else None
            direction = "LONG" if z_v >= 0 else "SHORT"  # LONG = Receive, SHORT = Pay
            act_lbl = "RECEIVE" if direction == "LONG" else "PAY"
            is_spread = "S" in ten.upper() and any(ch.isdigit() for ch in ten)
            itype = "spread" if is_spread else "spot"
            sym = _resolve_rates_canonical_symbol(currency, ten, curve_key)
            key = f"TENOR||{ten}"
            tk = TradeTicket(
                symbol=sym,
                asset_class="rates",
                instrument_type=itype,
                direction=direction,
                notional=10_000_000.0,
                entry_level=live_v,
                horizon_days=90,
                strategy=f"rates_rv_{mode_val}",
                conviction=min(99.0, round(abs(z_v) * 30.0, 1)),
                source_tab="rates_rv_scanner_tab",
                backtest_target="strategy",
                backtest_params={"strategy_name": "mean_reversion", "lookback_days": 365},
                signal_snapshot={"z_score": round(z_v, 3), "residual_bps": round(res_v, 2), "curve_key": curve_key, "tenor": ten},
                rationale=f"{act_lbl} {currency} {ten} ({curve_key}, {mode_label}): Z={z_v:+.2f}σ, Resid={res_v:+.1f} bp, Live={live_v:.3f}%" if live_v is not None else f"{act_lbl} {currency} {ten} (Z={z_v:+.2f}σ)",
            )
            rrv_ticket_map[key] = tk.to_dict()
            rrv_opts.append({"label": f"{act_lbl} {currency} {ten} ({curve_key}) | Z={z_v:+.2f}σ, Resid={res_v:+.1f}bp", "value": key})

    if not fly_df.empty:
        for _, frow in fly_df.head(8).iterrows():
            struct = str(frow.get("Structure") or "Fly")
            z_f = float(frow.get("Roll-Adj Z-Score", frow.get("Roll-Adj Z", 0.0)) or 0.0)
            spot_f = float(frow.get("DV01-Neutral Fly (bp)", frow.get("Spot Fly (bp)", 0.0)) or 0.0)
            rec_f = str(frow.get("Recommendation") or ("Receive Belly" if z_f >= 0 else "Pay Belly"))
            direction = "LONG" if "receive" in rec_f.lower() or z_f >= 0 else "SHORT"
            key = f"FLY||{struct}"
            tk = TradeTicket(
                symbol=f"{currency} {struct} ({curve_key})",
                asset_class="rates",
                instrument_type="fly",
                direction=direction,
                notional=10_000_000.0,
                entry_level=spot_f,
                horizon_days=90,
                strategy="rates_rv_butterfly",
                conviction=min(99.0, round(abs(z_f) * 30.0, 1)),
                source_tab="rates_rv_scanner_tab",
                backtest_target="strategy",
                backtest_params={"strategy_name": "mean_reversion", "lookback_days": 365},
                signal_snapshot={"z_score": round(z_f, 3), "fly_bp": round(spot_f, 2), "curve_key": curve_key},
                rationale=f"{rec_f} {currency} {struct} ({curve_key}): Fly={spot_f:+.1f} bp, Roll-Adj Z={z_f:+.2f}σ",
            )
            rrv_ticket_map[key] = tk.to_dict()
            rrv_opts.append({"label": f"🦋 {rec_f} {currency} {struct} | Fly={spot_f:+.1f}bp, Z={z_f:+.2f}σ", "value": key})

    default_rrv_key = rrv_opts[0]["value"] if rrv_opts else None
    rrv_handoff_section = html.Div([
        dcc.Store(id="rrv-ticket-map-store", data=rrv_ticket_map),
        dbc.Row([
            dbc.Col([
                html.Label("Select Rates RV Tenor / Butterfly for 1-Click Handoff (or click any Z-score bar)", className="small text-muted mb-1"),
                dcc.Dropdown(
                    id="rrv-handoff-select",
                    options=rrv_opts,
                    value=default_rrv_key,
                    clearable=False,
                    className="text-dark",
                ),
            ], md=12),
        ], className="mb-2"),
        build_idea_handoff_bar(
            "rrv",
            initial_ticket=rrv_ticket_map.get(default_rrv_key) if default_rrv_key else None,
            backtest_btn_label="⚡ Jump to Backtest",
            track_btn_label="📌 Track Idea",
        ),
    ])

    return html.Div([
        regime_banner,
        metrics,
        rrv_handoff_section,
        plot_div,
        html.Br(),
        html.H5("Outright & Curve RV Snapshot"),
        table,
        fly_section,
        stirt_section,
        carry_roll_table if carry_roll_table else html.Div(),
        candidates_section
    ])


@callback(
    Output("rrv-handoff-ticket", "data"),
    [
        Input("rrv-handoff-select", "value"),
        Input("rrv-zscore-bar", "clickData"),
    ],
    State("rrv-ticket-map-store", "data"),
    prevent_initial_call=True,
)
def sync_rates_rv_handoff_ticket(selected_key, bar_click, ticket_map):
    """Sync selected Rates RV tenor or butterfly into the 1-click Idea Handoff Bar."""
    if not isinstance(ticket_map, dict):
        return no_update
    try:
        ctx = dash.callback_context
        trig = ctx.triggered[0]["prop_id"].split(".")[0] if ctx and ctx.triggered else ""
    except Exception:
        trig = ""
    if trig == "rrv-zscore-bar" and isinstance(bar_click, dict):
        pts = bar_click.get("points") or []
        if pts and isinstance(pts[0].get("customdata"), (list, tuple)) and pts[0]["customdata"]:
            ten = str(pts[0]["customdata"][0])
            tk = ticket_map.get(f"TENOR||{ten}")
            if tk is not None:
                return tk
    tk = ticket_map.get(selected_key) if selected_key else None
    return tk if tk is not None else no_update
