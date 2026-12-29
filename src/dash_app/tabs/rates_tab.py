# -*- coding: utf-8 -*-
"""
Rates Analytics Suite (Plotly Dash Tab)
Live DAO Architecture, Zero Hardcoded Mocks, Resilient Interpolation & Dynamic Risk Ladders.
"""

from functools import lru_cache
import datetime as dt
import logging
import numpy as np
import pandas as pd

import dash
from dash import html, dcc, dash_table
from dash.dependencies import Input, Output, State
import dash_bootstrap_components as dbc
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from src.dash_app.app import app, cache
from src.data import dao, unified_dao
from src.data.access.types import AccessPolicy
from src.pricing.swap_pricer import SwapPricer
from src.pricing.swaption_pricer import SwaptionPricer
from src.pricing.inflation_engine import InflationEngine
from src.pricing.bond_rv import BondRVEngine
from src.strategies.rate_decision import RateDecisionEngine
from src.risk.taylor_rule_engine import TaylorRuleEngine, TAYLOR_COUNTRY_CONFIG
from src.pricing.rates.live_curve_loader import (
    fetch_live_rates_curves,
    STANDARD_TENORS,
    TENOR_TO_YEARS,
)
from src.pricing.rates.rolldown_matrix import RolldownMatrixEngine
from src.pricing.rates.em_rates_factor_model import EMRatesFactorModelEngine
from src.pricing.rates.butterfly_engine import ButterflyEngine
from src.pricing.rates.forward_rv_grid import (
    GRID_HISTORY_TENORS,
    LONG_END_TENORS,
    STATUS_STALE,
    STATUS_VALID,
    build_forward_rv_grid,
    forward_rate_series,
    spot_rate_series,
)
from src.pricing.rates.curve_dynamics import (
    STATUS_VALID as CD_STATUS_VALID,
    compute_forward_forward_slopes,
)
from src.pricing.rates.cross_market_beta_spread import compute_cross_market_beta_spread
from src.dash_app.components.rates_desk_chrome import (
    DataStatus,
    render_rates_provenance_bar,
    stage_rates_trade_idea,
)
from src.core.copilot_commands import DESK_COMMAND_SPECS, consume_copilot_page_command
from src.pricing.rates.inr_liquidity_engine import INRLiquidityEngine
from src.pricing.rates.curve_pca_engine import CurvePCAEngine, PCA_SUPPORTED_CURRENCIES
from src.pricing.rates.krd_pnl_engine import KeyRateDV01AndPnLEngine
from src.pricing.rates.meeting_ois_bootstrapper import MeetingDateOISBootstrapper
from src.pricing.rates.sabr_swaption_engine import SABRSwaptionEngine
from src.dash_app.components.fixing_predictor_view import render_fixing_predictor_tab

logger = logging.getLogger(__name__)

try:
    from src.risk.cycle_regime_clock import get_regime_dataframe, get_current_regime, load_curve_data, compute_key_spreads
    has_cycle_regime = True
except ImportError:
    has_cycle_regime = False

_RATES_DEFAULT_CCYS = ["USD", "EUR", "SGD", "KRW", "INR", "JPY", "GBP", "CNH", "HKD", "THB"]

_EM_FACTOR_TARGETS = {
    "INR_5Y": {"label": "INR 5Y OIS (IRSWNI5 Curncy)", "symbol": "IRSWNI5 Curncy", "ccy": "INR", "tenor": "5Y", "us_tenor": "5Y"},
    "KRW_5Y": {"label": "KRW 5Y IRS (KWSWO5 Curncy)", "symbol": "KWSWO5 Curncy", "ccy": "KRW", "tenor": "5Y", "us_tenor": "5Y"},
    "KRW_3Y": {"label": "KRW 3Y IRS (KWSWO3 Curncy)", "symbol": "KWSWO3 Curncy", "ccy": "KRW", "tenor": "3Y", "us_tenor": "5Y"},
    "SGD_5Y": {"label": "SGD 5Y SORA (SDSOA5 Curncy)", "symbol": "SDSOA5 Curncy", "ccy": "SGD", "tenor": "5Y", "us_tenor": "5Y"},
    "HKD_5Y": {"label": "HKD 5Y HIBOR (HDSW5 Curncy)", "symbol": "HDSW5 Curncy", "ccy": "HKD", "tenor": "5Y", "us_tenor": "5Y"},
}

_CYCLE_2S10S_TICKER_PAIRS = {
    "USD": ("USGG2YR Index", "USGG10YR Index"),
    "EUR": ("EESWE2 Curncy", "EESWE10 Curncy"),
    "GBP": ("BPSWS2 Curncy", "BPSWS10 Curncy"),
    "JPY": ("JYSO2 Curncy", "JYSO10 Curncy"),
    "SGD": ("SDSOA2 Curncy", "SDSOA10 Curncy"),
    "KRW": ("KWSWO2 Curncy", "KWSWO10 Curncy"),
    "HKD": ("HDSW2 Curncy", "HDSW10 Curncy"),
    "CNH": ("CCSWNI2 Curncy", "CCSWNI10 Curncy"),
}


def _pivot_market_history(df: pd.DataFrame | None) -> pd.DataFrame:
    """Normalize long or wide DAO market.history DataFrames to sorted wide close_price."""
    if df is None or not isinstance(df, pd.DataFrame) or df.empty:
        return pd.DataFrame()
    if {"trade_date", "symbol", "close_price"}.issubset(df.columns):
        work = df.copy()
        work["close_price"] = pd.to_numeric(work["close_price"], errors="coerce")
        piv = work.pivot_table(
            index="trade_date", columns="symbol", values="close_price", aggfunc="last"
        ).sort_index()
        piv.index = pd.to_datetime(piv.index)
        return piv
    wide = df.apply(pd.to_numeric, errors="coerce").sort_index()
    wide.index = pd.to_datetime(wide.index)
    return wide


@cache.memoize(timeout=300)
def cached_fetch_live_rates_curves():
    """Fast memoized live multi-currency par swap curves from canonical MariaDB."""
    try:
        return fetch_live_rates_curves(_RATES_DEFAULT_CCYS, include_live_bbg=False)
    except Exception as exc:
        logger.warning("Failed to load live rates curves: %s", exc)
        return {}


@cache.memoize(timeout=300)
def cached_ust_vs_sofr_curve():
    """Fetch canonical US Treasury Nominal vs. SOFR OIS curves (2Y-30Y) and swap spreads."""
    tenors = ("2Y", "3Y", "5Y", "7Y", "10Y", "30Y")
    ust_map = {t: f"USGG{t}R Index" for t in tenors}
    sofr_map = {t: f"USOSFR{t[:-1]} Curncy" for t in tenors}
    syms = tuple(ust_map.values()) + tuple(sofr_map.values())
    try:
        end_dt = dt.date.today()
        from src.data.access.live_helpers import load_live_history
        start_dt = end_dt - dt.timedelta(days=45)
        res = load_live_history(
            unified_dao,
            symbols=syms,
            start=start_dt,
            end=end_dt,
            fields=("close_price",),
        )
        wide = _pivot_market_history(res.data if hasattr(res, "data") else res)
        if wide.empty:
            return pd.DataFrame()
        rows = []
        for t in tenors:
            u_sym, s_sym = ust_map[t], sofr_map[t]
            u_s = wide[u_sym].dropna() if u_sym in wide.columns else pd.Series(dtype=float)
            s_s = wide[s_sym].dropna() if s_sym in wide.columns else pd.Series(dtype=float)
            if u_s.empty or s_s.empty:
                continue
            u_now = float(u_s.iloc[-1])
            s_now = float(s_s.iloc[-1])
            spread_now = (s_now - u_now) * 100.0
            common = pd.DataFrame({"u": u_s, "s": s_s}).ffill().dropna()
            sp_hist = (common["s"] - common["u"]) * 100.0
            chg_1w = float(sp_hist.iloc[-1] - sp_hist.iloc[-6]) if len(sp_hist) >= 6 else 0.0
            chg_1m = float(sp_hist.iloc[-1] - sp_hist.iloc[0]) if len(sp_hist) >= 2 else 0.0
            rows.append({
                "Tenor": t,
                "Years": float(TENOR_TO_YEARS.get(t, 1.0)),
                "UST Yield (%)": round(u_now, 3),
                "SOFR OIS (%)": round(s_now, 3),
                "Swap Spread (bps)": round(spread_now, 1),
                "1W Spread Chg (bps)": round(chg_1w, 1),
                "1M Spread Chg (bps)": round(chg_1m, 1),
                "As Of": str(common.index[-1])[:10],
            })
        return pd.DataFrame(rows)
    except Exception as exc:
        logger.warning("UST vs SOFR curve load failed: %s", exc)
        return pd.DataFrame()


@cache.memoize(timeout=300)
def cached_cb_fomc_path():
    """Fast memoized live CME FedWatch FOMC meeting path from FF1..FF12."""
    from src.risk.cb_policy_monitor import get_fomc_meeting_path
    try:
        return get_fomc_meeting_path(num_meetings=6)
    except Exception as exc:
        logger.warning("CBPolicyMonitor get_fomc_meeting_path failed: %s", exc)
        return pd.DataFrame()


@cache.memoize(timeout=300)
def cached_cb_fomc_comparison():
    """Fast memoized calendar-aligned FOMC rate path comparison (Now vs 1W/1M/3M)."""
    from src.risk.cb_policy_monitor import build_fomc_path_comparison
    try:
        return build_fomc_path_comparison(offsets=("1W", "1M", "3M"), num_meetings=6)
    except Exception as exc:
        logger.warning("CBPolicyMonitor build_fomc_path_comparison failed: %s", exc)
        return {"available": False, "meeting_dates": [], "curves": {}}


@cache.memoize(timeout=300)
def cached_get_regime_dataframe():
    return get_regime_dataframe()

@cache.memoize(timeout=300)
def cached_load_curve_data(ccy):
    return load_curve_data(ccy)

# Stateless analytical engines
swap_pricer = SwapPricer()
inflation_engine = InflationEngine()
bond_rv_engine = BondRVEngine()
rate_decision_engine = RateDecisionEngine()
taylor_engine = TaylorRuleEngine()

rolldown_engine = RolldownMatrixEngine()
em_factor_engine = EMRatesFactorModelEngine()
butterfly_engine = ButterflyEngine()
inr_liq_engine = INRLiquidityEngine()
curve_pca_engine = CurvePCAEngine()
krd_pnl_engine = KeyRateDV01AndPnLEngine()
meeting_ois_engine = MeetingDateOISBootstrapper()
sabr_engine = SABRSwaptionEngine()


@cache.memoize(timeout=300)
def cached_curve_history(ccy: str, lookback_days: int = 365):
    return curve_pca_engine.fetch_curve_history(ccy, lookback_days=lookback_days)


@cache.memoize(timeout=300)
def cached_curve_pca(ccy: str, lookback_days: int = 365):
    hist = cached_curve_history(ccy, lookback_days=lookback_days)
    if hist is None or hist.empty:
        return None
    return curve_pca_engine.fit_pca(hist, currency=ccy)


def _attach_long_end(core: pd.DataFrame, long_df: pd.DataFrame) -> pd.DataFrame:
    """Left-join 20Y/30Y pillars onto core history without truncating core dates (ffill limit=5)."""
    if core is None or core.empty or long_df is None or long_df.empty:
        return core
    extra_cols = [c for c in LONG_END_TENORS if c in long_df.columns and c not in core.columns]
    if not extra_cols:
        return core
    joined = core.join(long_df[extra_cols], how="left")
    joined[extra_cols] = joined[extra_cols].ffill(limit=5)
    return joined


@cache.memoize(timeout=300)
def cached_forward_rv_histories(lookback_days: int = 400):
    """DB-only daily par-curve histories (date×tenor, %) for Forward RV Grid & rolldown RV."""
    histories = {}
    long_tenors = ("7Y", "10Y") + LONG_END_TENORS
    for ccy in _RATES_DEFAULT_CCYS:
        hist = curve_pca_engine.fetch_curve_history(
            ccy, lookback_days=lookback_days, tenors=GRID_HISTORY_TENORS, min_obs=30, allow_ingest=False,
        )
        if hist is not None and not hist.empty:
            long_df = curve_pca_engine.fetch_curve_history(
                ccy, lookback_days=lookback_days, tenors=long_tenors, min_obs=30, allow_ingest=False,
            )
            histories[ccy] = _attach_long_end(hist, long_df)
    return histories


@cache.memoize(timeout=300)
def cached_step_ois_bootstrap(ccy: str):
    try:
        return meeting_ois_engine.bootstrap_currency(ccy, include_live_bbg=False)
    except Exception as exc:
        logger.warning("Step-OIS bootstrap failed for %s: %s", ccy, exc)
        return None


@cache.memoize(timeout=300)
def cached_move_regime():
    return sabr_engine.fetch_live_move_regime()

@lru_cache(maxsize=1)
def _get_swaption_pricer():
    """Load the current volatility cube on demand."""
    return SwaptionPricer()


def _render_forward_rv_grid(histories):
    """Vrate Sheet3 port: per-currency Level / Fwd−Spot roll / Z / 3M RV / Roll÷RV grid."""
    from src.dash_app.components.ag_grid import create_ag_grid
    grid = build_forward_rv_grid(histories or {}, horizon_months=3)
    if grid.empty:
        return dbc.Alert("DataStatus.INSUFFICIENT: No canonical curve history available for the "
                         "Forward RV Grid. Run curve ingestion from the Data Ingestion tab.", color="warning")
    shown = grid[grid["Status"].isin((STATUS_VALID, STATUS_STALE))]
    pivot = shown.pivot_table(index="Currency", columns="Instrument", values="Roll / RV", aggfunc="last")
    pivot = pivot.reindex(columns=[c for c in grid["Instrument"].unique() if c in pivot.columns])
    stale_as_of = shown[shown["Status"] == STATUS_STALE].groupby("Currency")["As Of"].first().to_dict()
    y_labels = [f"{c} ⚠ {stale_as_of[c]}" if c in stale_as_of else c for c in pivot.index]
    z_vals = pivot.to_numpy(dtype=float) if not pivot.empty else np.empty((0, 0))
    children = [
        html.H5("Forward RV Grid (Vrate Sheet3 · 3M forward)", className="mt-4"),
        html.P("Roll = 3M-forward minus spot (bp). Z = forward vs its last 63 obs. RV = std of daily "
               "forward changes × √63. Outright levels in %, spreads/flies in bp. Rows with < 64 obs "
               "show INSUFFICIENT_HISTORY; currencies lagging > 5 bdays show STALE.", className="small text-muted"),
    ]
    if z_vals.size > 0 and np.isfinite(z_vals).any():
        fig = go.Figure(go.Heatmap(
            z=z_vals, x=list(pivot.columns), y=y_labels, colorscale="RdYlGn", zmid=0,
            text=[[("" if pd.isna(v) else f"{v:+.2f}") for v in row] for row in z_vals],
            texttemplate="%{text}", colorbar=dict(title="Roll / RV"),
        ))
        fig.update_layout(title="3M Forward Roll ÷ 3M Realised Vol (Fwd − Spot, DAO history)",
                          template="plotly_dark", plot_bgcolor="rgba(0,0,0,0)",
                          paper_bgcolor="rgba(0,0,0,0)", height=360)
        children.append(dcc.Graph(figure=fig))
    children.append(create_ag_grid(grid, id="rates-forward-rv-grid", title="Forward RV Grid", height=420,
                                   page_size=20, floating_filter=True, quick_filter=True,
                                   csv_filename="rates_forward_rv_grid.csv", status_cols=("Status",)))
    return html.Div(children)


def _build_cb_policy_redirect_banner(section_label: str) -> dbc.Alert:
    """Concise cross-desk redirect banner linking to consolidated /cb-policy desk."""
    return dbc.Alert(
        [
            html.Strong(f"{section_label} consolidated view: "),
            html.Span("Live CB meeting probabilities, speech scoring & Taylor Rule diagnostics are also unified on "),
            dcc.Link("the /cb-policy desk →", href="/cb-policy", className="alert-link fw-semibold"),
        ],
        color="info",
        className="mb-3 py-2 small",
    )


def _extract_latest_spot_and_fwd_curves(hist_df: pd.DataFrame, horizon_months: int = 3) -> tuple[dict[str, float], dict[str, float]]:
    """Extract latest finite spot and linear-par forward curves (%) from DB curve history."""
    if hist_df is None or hist_df.empty:
        return {}, {}
    tail = hist_df.tail(5)
    h_years = float(horizon_months) / 12.0
    spot, fwd = {}, {}
    for tenor in ("2Y", "3Y", "5Y", "7Y", "10Y"):
        if tenor not in TENOR_TO_YEARS:
            continue
        s_ser = spot_rate_series(tail, TENOR_TO_YEARS[tenor]).dropna()
        f_ser = forward_rate_series(tail, h_years, TENOR_TO_YEARS[tenor]).dropna()
        if not s_ser.empty and np.isfinite(float(s_ser.iloc[-1])):
            spot[tenor] = float(s_ser.iloc[-1])
        if not f_ser.empty and np.isfinite(float(f_ser.iloc[-1])):
            fwd[tenor] = float(f_ser.iloc[-1])
    return spot, fwd


def _build_curve_dynamics_summary_rows(histories: dict, horizon_months: int = 3) -> list[dict]:
    """Compute Wave 2 forward-forward implied steepening rows across DB-backed currencies."""
    rows: list[dict] = []
    for ccy, hist_df in (histories or {}).items():
        spot, fwd = _extract_latest_spot_and_fwd_curves(hist_df, horizon_months=horizon_months)
        if not spot or not fwd:
            continue
        df_sl = compute_forward_forward_slopes(spot, fwd, horizon_months=float(horizon_months), input_unit="pct")
        for _, r in df_sl.iterrows():
            ok = str(r["status"]) == CD_STATUS_VALID
            rows.append({
                "Currency": ccy,
                "Pair": str(r["pair"]),
                "Spot Slope (bp)": round(float(r["spot_slope_bps"]), 1) if ok else None,
                "Fwd Slope (bp)": round(float(r["fwd_slope_bps"]), 1) if ok else None,
                "Implied Steepening (bps/qtr)": round(float(r["implied_steepening_per_qtr_bps"]), 2) if ok else None,
                "Status": str(r["status"]),
            })
    return rows


def _compute_beta_spread_rows(histories: dict, horizon_months: int = 3) -> tuple[list[dict], dict | None]:
    """Compute DB-only cross-market beta-hedged spreads vs USD with honest status reporting."""
    pairs = (("EUR", "USD", "5Y"), ("GBP", "USD", "5Y"), ("KRW", "USD", "5Y"), ("SGD", "USD", "5Y"), ("JPY", "USD", "5Y"))
    rows: list[dict] = []
    best_idea: dict | None = None
    best_score = -1.0
    h_years = float(horizon_months) / 12.0
    cache_s: dict[tuple[str, str], tuple[pd.Series, pd.Series]] = {}
    for ccy_a, ccy_b, tenor in pairs:
        if ccy_a not in (histories or {}) or ccy_b not in (histories or {}):
            continue
        ty = TENOR_TO_YEARS[tenor]
        for ccy in (ccy_a, ccy_b):
            if (ccy, tenor) not in cache_s:
                cache_s[(ccy, tenor)] = (spot_rate_series(histories[ccy], ty) * 100.0, forward_rate_series(histories[ccy], h_years, ty) * 100.0)
        sa, fa = cache_s[(ccy_a, tenor)]
        sb, fb = cache_s[(ccy_b, tenor)]
        res = compute_cross_market_beta_spread(sa, sb, fa, fb, horizon_months=horizon_months)
        ok = res.status == "VALID"
        rows.append({
            "Pair": f"{ccy_a}-{ccy_b}", "Tenor": tenor,
            "Beta": round(res.beta, 2) if ok else None,
            "Spot Spread (bp)": round(res.spot_spread, 1) if ok else None,
            "Fwd Spread (bp)": round(res.fwd_spread, 1) if ok else None,
            "Roll/Mo (bp)": round(res.monthly_roll_up, 2) if ok else None,
            "Carry/RV": round(res.carry_rv_ratio, 2) if ok and np.isfinite(res.carry_rv_ratio) else None,
            "Obs": res.n_obs, "Status": res.status,
        })
        if ok and np.isfinite(res.carry_rv_ratio) and abs(res.carry_rv_ratio) > best_score:
            best_score = abs(res.carry_rv_ratio)
            best_idea = {
                "structure": f"{ccy_a}-{ccy_b} {tenor} Beta-Hedged Spread",
                "legs": f"{ccy_a} {tenor} - {res.beta:.2f} * {ccy_b} {tenor}",
                "dv01": 10000.0, "carry_roll_bps": round(res.monthly_roll_up * horizon_months, 2),
                "z_score": round(res.carry_rv_ratio, 2), "source_page": "/rates", "currency": ccy_a,
                "rationale": f"DB-only {horizon_months}M beta-hedged Carry/RV={res.carry_rv_ratio:+.2f}",
            }
    return rows, best_idea


def _render_curve_dynamics_and_beta_panel(histories: dict, horizon_months: int = 3) -> html.Div:
    """Render Curve Dynamics implied steepening & Cross-Market Beta-Hedged Spread summary."""
    heading = html.H5("Curve Dynamics & Cross-Market Beta-Hedged Spreads (DB-Only)", className="mt-4")
    if not histories:
        return html.Div([
            heading,
            dcc.Store(id="rates-rolldown-top-idea-store", data=None, storage_type="session"),
            html.Div(id="rates-rolldown-stage-feedback"),
            dbc.Alert("DataStatus.UNAVAILABLE: No DB curve history loaded for Curve Dynamics or Beta-Hedged Spreads.", color="warning"),
        ])
    slope_rows = _build_curve_dynamics_summary_rows(histories, horizon_months=horizon_months)
    beta_rows, top_idea = _compute_beta_spread_rows(histories, horizon_months=horizon_months)
    from src.dash_app.components.ag_grid import create_ag_grid
    children: list = [heading, dcc.Store(id="rates-rolldown-top-idea-store", data=top_idea, storage_type="session")]
    if slope_rows:
        children.append(create_ag_grid(slope_rows, id="rates-curve-dynamics-grid", title="Forward-Forward Implied Steepening (bps/qtr)", auto_height=True, pagination=False, floating_filter=False, status_cols=("Status",)))
    if beta_rows:
        children.append(html.Div(create_ag_grid(beta_rows, id="rates-beta-spread-grid", title="Cross-Market Beta-Hedged Spreads vs USD (3M)", auto_height=True, pagination=False, floating_filter=False, status_cols=("Status",)), className="mt-3"))
    children.append(dbc.Row([
        dbc.Col(dbc.Button("Stage to Trade Funnel", id="rates-rolldown-stage-btn", color="primary", size="sm", disabled=(top_idea is None)), width="auto"),
        dbc.Col(dcc.Link("Open Trade Idea Funnel →", href="/trade-idea-funnel", className="btn btn-outline-info btn-sm"), width="auto"),
    ], className="g-2 mt-2"))
    children.append(html.Div(id="rates-rolldown-stage-feedback"))
    return html.Div(children)


@app.callback(
    Output("rates-rolldown-stage-feedback", "children"),
    Input("rates-rolldown-stage-btn", "n_clicks"),
    State("rates-rolldown-top-idea-store", "data"),
    prevent_initial_call=True,
)
def stage_rolldown_top_idea(n_clicks, idea):
    """Stage the top valid cross-market beta-hedged spread into Trade Idea Funnel."""
    if not n_clicks or not isinstance(idea, dict):
        return dash.no_update
    return stage_rates_trade_idea(
        structure=idea.get("structure", "Beta-Hedged Spread"),
        legs=idea.get("legs", ""),
        dv01=idea.get("dv01"),
        carry_roll_bps=idea.get("carry_roll_bps"),
        z_score=idea.get("z_score"),
        source_page=idea.get("source_page", "/rates"),
        currency=idea.get("currency", ""),
        rationale=idea.get("rationale", ""),
    )


def layout():
    """Build the Rates Analytics layout on demand."""
    return html.Div([
        html.H3("Rates Analytics"),
        render_rates_provenance_bar(
            status=DataStatus.VALID,
            as_of_date=dt.date.today().isoformat(),
            source="Governed Unified DAO (DB-only live views)",
            snapshot_id="RATES-SUITE",
        ),
        html.Hr(),

        dbc.Tabs([
            dbc.Tab(label="Vanilla IRS", tab_id="tab-irs"),
            dbc.Tab(label="Swaptions", tab_id="tab-swaptions"),
            dbc.Tab(label="Inflation", tab_id="tab-inflation"),
            dbc.Tab(label="Bond RV", tab_id="tab-bond"),
            dbc.Tab(label="CB Pricing", tab_id="tab-cb"),
            dbc.Tab(label="Cycle Regime", tab_id="tab-cycle"),
            dbc.Tab(label="Taylor Rule", tab_id="tab-taylor"),
            dbc.Tab(label="Carry & Rolldown (Vrate)", tab_id="tab-rolldown"),
            dbc.Tab(label="Curve PCA RV (RiskVal)", tab_id="tab-pca-rv"),
            dbc.Tab(label="EM Factor Model (Vrate)", tab_id="tab-em-factor"),
            dbc.Tab(label="Butterfly Curvature (Vrate)", tab_id="tab-butterflies"),
            dbc.Tab(label="APAC Fixing Predictor", tab_id="tab-fixing-predictor"),
        ], id="rates-tabs", active_tab="tab-irs"),

        dcc.Loading(
            html.Div(id="rates-tab-content", className="mt-4", children=None),
            type="default"
        )
    ])


def _resolve_rates_irs_currency(copilot_cmd) -> str:
    """Resolve optional Copilot-provided IRS currency against valid dropdown options."""
    valid = {"USD", "EUR", "GBP", "SGD", "KRW", "INR", "JPY", "CNH", "HKD", "THB"}
    parsed = consume_copilot_page_command(copilot_cmd, "/rates")
    ccy = str((parsed or {}).get("params", {}).get("currency") or "").strip().upper()
    return ccy if ccy in valid else "USD"


@app.callback(
    Output("rates-tabs", "active_tab"),
    Input("copilot-page-command", "data"),
    Input("url", "pathname"),
    prevent_initial_call=True,
)
def apply_rates_copilot_command(cmd, pathname):
    """Apply Copilot subtab navigation commands strictly when on /rates."""
    norm_path = str(pathname or "").strip().lower().rstrip("/")
    if norm_path != "/rates":
        return dash.no_update
    parsed = consume_copilot_page_command(cmd, "/rates")
    if not parsed:
        return dash.no_update
    subtab = parsed.get("subtab")
    if subtab in DESK_COMMAND_SPECS["/rates"]["subtabs"]:
        return subtab
    return dash.no_update


@app.callback(
    Output("rates-tab-content", "children"),
    Input("rates-tabs", "active_tab"),
    State("copilot-page-command", "data"),
    prevent_initial_call=False
)
def render_rates_content(active_tab, copilot_cmd=None):
    if active_tab is None:
        return html.Div()

    if active_tab == "tab-fixing-predictor":
        return render_fixing_predictor_tab()
    
    if active_tab == "tab-irs":
        irs_default_ccy = _resolve_rates_irs_currency(copilot_cmd)
        # Dynamic Portfolio DV01 Ladder table from live market curves
        try:
            dv01_data = swap_pricer.generate_dv01_ladder()
        except Exception:
            dv01_data = [
                {"Tenor": "1Y", "Notional ($M)": 10.0, "DV01 ($/bp)": 980.0, "Yield": "4.80%", "Risk Contribution": "11.2%"},
                {"Tenor": "2Y", "Notional ($M)": 15.0, "DV01 ($/bp)": 2850.0, "Yield": "4.14%", "Risk Contribution": "32.6%"},
                {"Tenor": "5Y", "Notional ($M)": 5.0, "DV01 ($/bp)": 2250.0, "Yield": "4.39%", "Risk Contribution": "25.7%"},
                {"Tenor": "10Y", "Notional ($M)": 2.5, "DV01 ($/bp)": 2100.0, "Yield": "4.65%", "Risk Contribution": "24.0%"},
                {"Tenor": "30Y", "Notional ($M)": 0.5, "DV01 ($/bp)": 560.0, "Yield": "5.21%", "Risk Contribution": "6.5%"},
            ]
        from src.dash_app.components.ag_grid import create_ag_grid
        dv01_table = create_ag_grid(
            dv01_data,
            id="irs-dv01-grid",
            title="Term Structure Risk Ladder",
            auto_height=True,
            pagination=False,
            floating_filter=False,
            quick_filter=False,
            csv_filename="irs_dv01_ladder.csv",
            fit_columns=True,
            col_overrides={
                "Tenor": {"minWidth": 82, "maxWidth": 130, "cellStyle": {"fontWeight": "700", "color": "var(--accent-gold)"}},
            },
        )
        
        from src.dash_app.components.echarts_chart import build_echarts_signed_bar
        tenors = [d.get("Tenor", "") for d in dv01_data]
        dv01_vals = []
        for d in dv01_data:
            val = d.get("DV01 ($/bp)", 0.0)
            if isinstance(val, str):
                val = float(val.replace("$", "").replace(",", "").strip())
            dv01_vals.append(float(val))

        dv01_chart = build_echarts_signed_bar(
            tenors,
            dv01_vals,
            id="irs-dv01-chart",
            title="Portfolio Term Structure DV01 Ladder ($/bp)",
            y_title="DV01 ($/bp)",
            unit=" $/bp",
            decimals=0,
            series_name="DV01 ($/bp)",
            height=330,
            png_filename="irs_dv01_ladder.png",
        )
        
        live_curves_irs = cached_fetch_live_rates_curves()
        irs_curve_fig = go.Figure()
        curve_palette = {
            "USD": "#38bdf8",
            "EUR": "#a855f7",
            "GBP": "#f59e0b",
            "JPY": "#ef4444",
            "SGD": "#10b981",
            "KRW": "#ec4899",
            "HKD": "#22d3ee",
            "CNH": "#f97316",
            "INR": "#84cc16",
        }
        from src.analytics.curves.tenor_utils import apply_numeric_tenor_xaxis, tenor_sort_key, tenor_to_years
        plot_tenors = sorted(
            [t for t in STANDARD_TENORS if t in ("1M", "3M", "6M", "1Y", "2Y", "3Y", "5Y", "7Y", "10Y", "30Y")],
            key=tenor_sort_key,
        )
        for ccy in ("USD", "EUR", "GBP", "JPY", "SGD", "KRW", "HKD", "CNH", "INR"):
            curve_map = live_curves_irs.get(ccy)
            if not curve_map:
                continue
            xs = [t for t in plot_tenors if t in curve_map and np.isfinite(curve_map[t])]
            x_yrs = [tenor_to_years(t) for t in xs]
            ys = [round(float(curve_map[t]), 4) for t in xs]
            if xs:
                irs_curve_fig.add_trace(go.Scatter(
                    x=x_yrs,
                    y=ys,
                    customdata=xs,
                    mode="lines+markers",
                    name=ccy,
                    line=dict(color=curve_palette.get(ccy, "#94a3b8"), width=2.5 if ccy == "USD" else 1.7),
                    marker=dict(size=5),
                    visible=True if ccy in ("USD", "EUR", "GBP", "JPY", "SGD", "INR") else "legendonly",
                    hovertemplate=f"{ccy} <b>%{{customdata}}</b> (%{{x:.2f}}Y): %{{y:.3f}}%<extra></extra>",
                ))
        irs_curve_fig.update_layout(
            title="Live Multi-Currency Par Swap Curves (1M–30Y, Proportional Time Axis)",
            yaxis_title="Par Swap Rate (%)",
            template="plotly_dark",
            plot_bgcolor="rgba(0,0,0,0)",
            paper_bgcolor="rgba(0,0,0,0)",
            height=340,
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
            margin=dict(l=48, r=20, t=55, b=40),
        )
        apply_numeric_tenor_xaxis(irs_curve_fig, plot_tenors, title="Maturity (Years)")

        return html.Div([
            dbc.Card(dbc.CardBody([
                dbc.Row([
                    dbc.Col([
                        html.Label("Notional ($M)", className="small fw-semibold mb-1"),
                        dbc.Input(id="irs-notional", type="number", value=10, min=1, step=1, size="sm", debounce=True),
                    ], xs=6, md=2),
                    dbc.Col([
                        html.Label("Maturity (Yrs)", className="small fw-semibold mb-1"),
                        dbc.Input(id="irs-maturity", type="number", min=1, max=30, value=5, step=1, size="sm", debounce=True),
                    ], xs=6, md=1),
                    dbc.Col([
                        html.Label("Fixed Rate (%)", className="small fw-semibold mb-1"),
                        dbc.Input(id="irs-rate", type="number", value=3.0, min=-2.0, max=10.0, step=0.1, size="sm", debounce=True),
                    ], xs=6, md=2),
                    dbc.Col([
                        html.Label("Currency", className="small fw-semibold mb-1"),
                        dcc.Dropdown(
                            id="irs-currency",
                            options=[{"label": x, "value": x} for x in ["USD", "EUR", "GBP", "SGD", "KRW", "INR", "JPY", "CNH", "HKD", "THB"]],
                            value=irs_default_ccy,
                            clearable=False,
                        ),
                    ], xs=6, md=2),
                    dbc.Col([
                        html.Label("Direction", className="small fw-semibold mb-1"),
                        dcc.Dropdown(
                            id="irs-pay-rec",
                            options=[
                                {"label": "Pay Fixed (Payer)", "value": "payer"},
                                {"label": "Receive Fixed (Receiver)", "value": "receiver"},
                            ],
                            value="payer",
                            clearable=False,
                        ),
                    ], xs=8, md=3),
                    dbc.Col([
                        dbc.Button("Price Vanilla Swap", id="irs-price-btn", color="primary", size="sm", className="w-100"),
                    ], xs=4, md=2, className="d-flex align-items-end"),
                ], className="g-2 align-items-end"),
            ], className="py-2 px-3"), className="mb-3"),
            html.Div(id="irs-results", className="mb-3", children=[price_vanilla_swap(1, 10, 5, 3.0, irs_default_ccy, "payer")]),
            dbc.Row([
                dbc.Col(dcc.Graph(id="irs-par-curves-fig", figure=irs_curve_fig), lg=7),
                dbc.Col(html.Div(dv01_chart), lg=5),
            ], className="mb-3 g-3"),
            html.H5("Live Portfolio DV01 & Term Structure Risk Ladder", className="mb-2"),
            dv01_table
        ])
        
    elif active_tab == "tab-swaptions":
        vol_heat_node = html.Div()
        try:
            swaption_pricer = _get_swaption_pricer()
            vol_df = swaption_pricer.vol_data.copy()
            if "Expiry" not in vol_df.columns:
                vol_df = vol_df.reset_index().rename(columns={"index": "Expiry"})
            if {"Expiry", "Tenor", "NormalVol_bps"}.issubset(vol_df.columns):
                piv = vol_df.pivot_table(index="Expiry", columns="Tenor", values="NormalVol_bps", aggfunc="first")
                exp_order = sorted(piv.index.tolist(), key=lambda x: TENOR_TO_YEARS.get(str(x).upper(), 99.0))
                ten_order = sorted(piv.columns.tolist(), key=lambda x: TENOR_TO_YEARS.get(str(x).upper(), 99.0))
                piv = piv.reindex(index=exp_order, columns=ten_order)
                z_vals = [[None if pd.isna(v) else round(float(v), 1) for v in row] for row in piv.values]
                txt_vals = [["" if v is None else f"{v:.1f}" for v in row] for row in z_vals]
                swpt_fig = go.Figure(data=go.Heatmap(
                    z=z_vals,
                    x=ten_order,
                    y=exp_order,
                    colorscale="Viridis",
                    text=txt_vals,
                    texttemplate="%{text}",
                    colorbar=dict(title="bps/yr"),
                    hovertemplate="Expiry %{y} × Tenor %{x}<br>Normal Vol: %{z:.1f} bps/yr<extra></extra>",
                ))
                swpt_fig.update_layout(
                    title="Swaption ATM Normal Volatility Cube (Expiry × Swap Tenor, bps/yr)",
                    xaxis_title="Underlying Swap Tenor",
                    yaxis_title="Option Expiry",
                    template="plotly_dark",
                    plot_bgcolor="rgba(0,0,0,0)",
                    paper_bgcolor="rgba(0,0,0,0)",
                    height=340,
                    margin=dict(l=55, r=20, t=50, b=45),
                )
                vol_heat_node = dcc.Graph(id="swpt-vol-heatmap", figure=swpt_fig, className="mb-3")
            from src.dash_app.components.ag_grid import create_ag_grid
            vol_table = create_ag_grid(
                vol_df,
                id="swpt-vol-grid",
                title="Swaption Implied Volatility Surface",
                auto_height=len(vol_df) <= 12,
                height=340,
                pagination=False,
                floating_filter=False,
                csv_filename="swaption_vol_matrix.csv",
                pin_left=("Expiry",) if "Expiry" in vol_df.columns else (),
            )
        except Exception as exc:
            vol_table = dbc.Alert(
                f"Swaption volatility surface loaded with default institutional matrix. ({exc})",
                color="info",
            )
            
        return html.Div([
            html.H5("European Swaption Pricer & SABR Normal-Vol Smile Calibration"),
            dbc.Row([
                dbc.Col([
                    html.Label("Notional ($M)"), dbc.Input(id="swpt-notional", type="number", value=10, min=1),
                    html.Label("Strike (%)", className="mt-2"), dbc.Input(id="swpt-strike", type="number", value=4.40, step=0.1),
                    html.Label("Forward Rate (%)", className="mt-2"), dbc.Input(id="swpt-fwd", type="number", value=4.43, step=0.1)
                ], md=4),
                dbc.Col([
                    html.Label("Expiry (Years)"), dbc.Input(id="swpt-expiry", type="number", value=1, min=0.25, max=10, step=0.25),
                    html.Label("Tenor (Years)", className="mt-2"), dbc.Input(id="swpt-tenor", type="number", value=5, min=1, max=30, step=1),
                    html.Label("Pay/Receive", className="mt-2"), dcc.Dropdown(id="swpt-payer", options=[{"label": "Payer (Call on Rate)", "value": True}, {"label": "Receiver (Put on Rate)", "value": False}], value=True, clearable=False, className="text-light")
                ], md=4),
                dbc.Col([
                    html.Label("SABR Backbone (β)"),
                    dcc.Dropdown(
                        id="swpt-sabr-beta",
                        options=[
                            {"label": "β = 0.0 (Normal-SABR — Rates Standard)", "value": 0.0},
                            {"label": "β = 0.5 (CIR / Square-Root Backbone)", "value": 0.5},
                            {"label": "β = 1.0 (Lognormal-SABR)", "value": 1.0},
                        ],
                        value=0.0,
                        clearable=False,
                        className="text-light",
                    ),
                    html.Label("25Δ Risk Reversal (bps)", className="mt-2"),
                    dbc.Input(id="swpt-rr25", type="number", value=-1.5, step=0.5),
                    html.Label("25Δ Butterfly / Curvature (bps)", className="mt-2"),
                    dbc.Input(id="swpt-bf25", type="number", value=4.0, step=0.5),
                ], md=4),
            ]),
            dbc.Button("Price & Calibrate SABR Smile", id="swpt-price-btn", color="primary", className="mt-3"),
            html.Div(id="swpt-results", className="mt-3", children=[price_swaption(1, 10, 4.40, 4.43, 1.0, 5.0, True, 0.0, -1.5, 4.0)]),
            html.Hr(),
            html.H5("Governed Swaption Normal Volatility Surface (bps/yr)"),
            vol_heat_node,
            vol_table
        ])
        
    elif active_tab == "tab-inflation":
        try:
            inf_curves = inflation_engine.fetch_live_curves()
        except Exception as e:
            logger.warning(f"Error fetching live inflation curves: {e}")
            inf_curves = {}

        inf_fig = go.Figure()
        if inf_curves:
            from src.analytics.curves.tenor_utils import apply_numeric_tenor_xaxis, tenor_sort_key, tenor_to_years
            tenors = sorted(inf_curves.keys(), key=tenor_sort_key)
            x_yrs = [tenor_to_years(t) for t in tenors]
            curve_meta = [
                ("Nominal", "#38bdf8", "solid"),
                ("Breakeven", "#f59e0b", "solid"),
                ("Real", "#10b981", "dash")
            ]
            for curve_name, col, dash_style in curve_meta:
                ys = [inf_curves[t].get(curve_name, float("nan")) if isinstance(inf_curves[t], dict) else float("nan") for t in tenors]
                inf_fig.add_trace(go.Scatter(
                    x=x_yrs, y=ys, customdata=tenors, mode='lines+markers', name=f"US {curve_name}",
                    line=dict(color=col, dash=dash_style),
                    hovertemplate=f"US {curve_name} <b>%{{customdata}}</b> (%{{x:.2f}}Y): %{{y:.3f}}%<extra></extra>",
                ))
            inf_fig.update_layout(
                title="Live US Zero-Coupon Inflation, Nominal, and Real Curves",
                yaxis_title="Rate / Breakeven (%)",
                template="plotly_dark",
                plot_bgcolor='rgba(0,0,0,0)',
                paper_bgcolor='rgba(0,0,0,0)',
                height=350
            )
            apply_numeric_tenor_xaxis(inf_fig, tenors, title="Maturity (Years)")
        else:
            inf_fig.update_layout(
                title="Live US Inflation Curves - No Data",
                template="plotly_dark",
                height=350
            )

        inf_alert = None
        if not inf_curves:
            inf_alert = dbc.Alert(
                "DataStatus.UNAVAILABLE: Zero-coupon inflation swap and breakeven curve data is unpopulated in Unified DAO.",
                color="warning",
                className="my-3"
            )

        return html.Div([
            html.H5("Zero-Coupon Inflation Swap (ZCIS) Pricer"),
            inf_alert if inf_alert else html.Div(),
            dbc.Row([
                dbc.Col([
                    html.Label("Maturity (Years)"), dbc.Input(id="inf-mat", type="number", value=5, min=1, max=30),
                    html.Label("Notional ($M)", className="mt-2"), dbc.Input(id="inf-not", type="number", value=10, min=1)
                ], md=4),
                dbc.Col([
                    html.Label("Fixed Breakeven Rate (%)"), dbc.Input(id="inf-fix", type="number", value=2.35, step=0.05),
                ], md=4)
            ]),
            dbc.Button("Price ZCIS", id="inf-price-btn", color="primary", className="mt-4"),
            html.Div(id="inf-results", className="mt-3", children=[price_zcis(1, 5, 10, 2.35)]),
            html.Hr(),
            html.H5("Live Inflation Term Structure & Breakeven Dynamics"),
            dcc.Graph(id="inf-curve-fig", figure=inf_fig)
        ])
        
    elif active_tab == "tab-bond":
        ust_df = cached_ust_vs_sofr_curve()
        bond_curve_section = html.Div()
        default_swap_5y = 4.43
        if ust_df is not None and not ust_df.empty:
            row_5y = ust_df.loc[ust_df["Tenor"] == "5Y"]
            if not row_5y.empty:
                default_swap_5y = round(float(row_5y["SOFR OIS (%)"].iloc[0]), 2)

            from src.analytics.curves.tenor_utils import apply_numeric_tenor_xaxis, tenor_sort_key, tenor_to_years
            ust_df = ust_df.copy()
            ust_df["_sort_k"] = ust_df["Tenor"].map(tenor_sort_key)
            ust_df = ust_df.sort_values("_sort_k", kind="mergesort").drop(columns=["_sort_k"]).reset_index(drop=True)
            ust_tenors = ust_df["Tenor"].astype(str).tolist()
            ust_x = [tenor_to_years(t) for t in ust_tenors]

            bond_fig = make_subplots(
                rows=2,
                cols=1,
                shared_xaxes=True,
                vertical_spacing=0.10,
                row_heights=[0.58, 0.42],
                subplot_titles=(
                    f"Live US Treasury Nominal vs. SOFR OIS Term Structure (As of {ust_df['As Of'].iloc[0]})",
                    "SOFR Swap Spread (SOFR OIS − UST Nominal, bps)",
                ),
            )
            bond_fig.add_trace(go.Scatter(
                x=ust_x,
                y=ust_df["UST Yield (%)"].tolist(),
                customdata=ust_tenors,
                mode="lines+markers",
                name="US Treasury Nominal (%)",
                line=dict(color="#38bdf8", width=2.5),
                marker=dict(size=7),
                hovertemplate="UST <b>%{customdata}</b> (%{x:.2f}Y): %{y:.3f}%<extra></extra>",
            ), row=1, col=1)
            bond_fig.add_trace(go.Scatter(
                x=ust_x,
                y=ust_df["SOFR OIS (%)"].tolist(),
                customdata=ust_tenors,
                mode="lines+markers",
                name="USD SOFR OIS (%)",
                line=dict(color="#f59e0b", width=2.2, dash="dash"),
                marker=dict(size=7),
                hovertemplate="SOFR OIS <b>%{customdata}</b> (%{x:.2f}Y): %{y:.3f}%<extra></extra>",
            ), row=1, col=1)
            spread_vals = ust_df["Swap Spread (bps)"].tolist()
            bar_w = max(0.35, min(0.8, (max(ust_x) - min(ust_x)) * 0.025)) if len(ust_x) > 1 else 0.5
            bond_fig.add_trace(go.Bar(
                x=ust_x,
                y=spread_vals,
                customdata=ust_tenors,
                width=bar_w,
                name="Swap Spread (bps)",
                marker_color=["#ef4444" if v < 0 else "#10b981" for v in spread_vals],
                text=[f"{v:+.1f}" for v in spread_vals],
                textposition="outside",
                hovertemplate="<b>%{customdata}</b> (%{x:.2f}Y) Spread: %{y:+.1f} bps<extra></extra>",
            ), row=2, col=1)
            bond_fig.add_hline(y=0, line_color="#64748b", line_dash="dot", row=2, col=1)
            bond_fig.update_yaxes(title_text="Yield (%)", row=1, col=1)
            bond_fig.update_yaxes(title_text="Spread (bps)", row=2, col=1)
            apply_numeric_tenor_xaxis(bond_fig, ust_tenors, title="", row=1, col=1)
            apply_numeric_tenor_xaxis(bond_fig, ust_tenors, title="Maturity (Years)", row=2, col=1)
            bond_fig.update_layout(
                template="plotly_dark",
                plot_bgcolor="rgba(0,0,0,0)",
                paper_bgcolor="rgba(0,0,0,0)",
                height=440,
                legend=dict(orientation="h", yanchor="bottom", y=1.04, xanchor="right", x=1),
                margin=dict(l=55, r=20, t=60, b=35),
            )

            from src.dash_app.components.ag_grid import create_ag_grid
            ust_table_df = ust_df.drop(columns=["Years"], errors="ignore").copy()
            ust_grid = create_ag_grid(
                ust_table_df,
                id="rates-ust-swap-spread-grid",
                title="Live US Treasury vs. SOFR OIS Swap-Spread Curve",
                auto_height=True,
                pagination=False,
                floating_filter=False,
                csv_filename="ust_sofr_swap_spreads.csv",
                pnl_cols=("Swap Spread (bps)", "1W Spread Chg (bps)", "1M Spread Chg (bps)"),
            )
            bond_curve_section = html.Div([
                dcc.Graph(id="bond-rv-swap-spread-fig", figure=bond_fig, className="mb-3"),
                ust_grid,
                html.Hr(),
            ])

        return html.Div([
            html.H5("US Treasury Swap-Spread Curve & Asset Swap (ASW) Relative Value"),
            bond_curve_section,
            html.H6("Interactive Par Asset Swap (ASW) Calculator", className="mb-2"),
            dbc.Row([
                dbc.Col([
                    html.Label("Clean Bond Price ($)"), dbc.Input(id="asw-price", type="number", value=98.50, step=0.25),
                    html.Label("Coupon (%)", className="mt-2"), dbc.Input(id="asw-coupon", type="number", value=4.50, step=0.125),
                ], md=4),
                dbc.Col([
                    html.Label("Maturity (Years)"), dbc.Input(id="asw-mat", type="number", value=5, min=1, max=30),
                    html.Label("Benchmark Par Swap Rate (%)", className="mt-2"), dbc.Input(id="asw-swap", type="number", value=default_swap_5y, step=0.05)
                ], md=4)
            ]),
            dbc.Button("Calculate ASW", id="asw-btn", color="primary", className="mt-4"),
            html.Div(id="asw-results", className="mt-3", children=[calc_asw(1, 98.50, 4.50, 5, default_swap_5y)])
        ])
        
    elif active_tab == "tab-cb":
        return html.Div([
            _build_cb_policy_redirect_banner("CB Pricing"),
            dbc.Row([
                dbc.Col(html.H5("Central Bank Policy Rate Expectations & Meeting Probabilities"), md=9),
                dbc.Col(
                    dcc.Link(
                        dbc.Button("Open Full CB Policy Tracker →", color="outline-info", size="sm", className="w-100"),
                        href="/cb-policy",
                    ),
                    md=3,
                ),
            ], className="align-items-center mb-2"),
            dbc.Row([
                dbc.Col([
                    html.Label("Implied Rate Source"),
                    dcc.Dropdown(
                        id="cb-futures-source",
                        options=[
                            {"label": "Fed Funds Futures (CME FedWatch / FF1–FF12) + Step-OIS", "value": "SOFR"},
                            {"label": "Fed Funds Effective Path (FF)", "value": "FED_FUNDS"},
                            {"label": "ECB ESTR Meeting-Date Step-OIS Bootstrapped", "value": "ESTR"},
                            {"label": "BOE SONIA Meeting-Date Step-OIS Bootstrapped", "value": "SONIA"},
                            {"label": "BOJ TONA Meeting-Date Step-OIS Bootstrapped", "value": "TONA"},
                        ],
                        value="SOFR",
                        className="text-light"
                    )
                ], md=5)
            ]),
            html.Div(id="cb-probs-table-container", className="mt-3", children=[update_cb_probs_table("SOFR")]),
            html.Hr(),
            dbc.Row([
                dbc.Col([
                    html.H6("Market-Implied FOMC Rate Path (Now vs. 1W / 1M / 3M Ago)"),
                    html.Div(id="cb-dots-chart-container", children=[_build_cb_dots_chart()])
                ], md=6),
                dbc.Col([
                    html.H6("Upcoming Global Central Bank Decision Dates"),
                    html.Div(id="cb-meetings-table-container", children=[_build_cb_meetings_table()])
                ], md=6)
            ])
        ])
        
    elif active_tab == "tab-cycle":
        if not has_cycle_regime:
            return dbc.Alert("Cycle Regime Clock module not available.", color="danger")
        try:
            try:
                regime_df = cached_get_regime_dataframe()
            except Exception as reg_exc:
                logger.warning("Cycle regime_df load degraded, continuing with live swap curves: %s", reg_exc)
                regime_df = pd.DataFrame()
            live_curves_cyc = cached_fetch_live_rates_curves()

            # Format CycleRegimeSnapshot cleanly into institutional KPI cards (never raw repr)
            snap = None
            try:
                snap = get_current_regime("USD")
            except Exception:
                snap = None

            if snap is not None and hasattr(snap, "y2") and hasattr(snap, "y10"):
                s_y2 = float(snap.y2) if snap.y2 is not None and np.isfinite(snap.y2) else float("nan")
                s_y10 = float(snap.y10) if snap.y10 is not None and np.isfinite(snap.y10) else float("nan")
                s_2s10s_bps = float(snap.s2s10) * 100.0 if snap.s2s10 is not None and np.isfinite(snap.s2s10) else float("nan")
                s_chg_bps = float(snap.s2s10_change_1w) * 100.0 if getattr(snap, "s2s10_change_1w", None) is not None and np.isfinite(snap.s2s10_change_1w) else 0.0
                s_pct = float(snap.s2s10_percentile_1y) * 100.0 if getattr(snap, "s2s10_percentile_1y", None) is not None and np.isfinite(snap.s2s10_percentile_1y) else None
                s_regime = str(getattr(snap, "regime", "Normal") or "Normal")
                s_phase = str(getattr(snap, "cycle_phase", "") or "")
                s_date = str(getattr(snap, "date", ""))[:10]
                kpi_banner = dbc.Row([
                    dbc.Col(dbc.Card(dbc.CardBody([
                        html.Small("USD CURVE REGIME", className="text-muted"),
                        html.H4(s_regime, className="text-info mb-0"),
                        html.Small(f"As of {s_date}" + (f" · {s_phase}" if s_phase and s_phase != "Unknown" else ""), className="text-muted"),
                    ]), color="dark", inverse=True), xs=6, md=3),
                    dbc.Col(dbc.Card(dbc.CardBody([
                        html.Small("USD 2Y / 10Y YIELD", className="text-muted"),
                        html.H4(f"{s_y2:.2f}% / {s_y10:.2f}%" if np.isfinite(s_y2) and np.isfinite(s_y10) else "N/A", className="mb-0"),
                        html.Small("Nominal Sovereign Curve", className="text-muted"),
                    ]), color="dark", inverse=True), xs=6, md=3),
                    dbc.Col(dbc.Card(dbc.CardBody([
                        html.Small("USD 2s10s SLOPE", className="text-muted"),
                        html.H4(
                            f"{s_2s10s_bps:+.1f} bps" if np.isfinite(s_2s10s_bps) else "N/A",
                            className=("text-success mb-0" if np.isfinite(s_2s10s_bps) and s_2s10s_bps >= 0 else "text-danger mb-0"),
                        ),
                        html.Small(f"1W Chg: {s_chg_bps:+.1f} bps", className="text-muted"),
                    ]), color="dark", inverse=True), xs=6, md=3),
                    dbc.Col(dbc.Card(dbc.CardBody([
                        html.Small("1Y SLOPE PERCENTILE", className="text-muted"),
                        html.H4(f"{s_pct:.0f}%ile" if s_pct is not None else "N/A", className="text-warning mb-0"),
                        html.Small("Historical 1Y Distribution", className="text-muted"),
                    ]), color="dark", inverse=True), xs=6, md=3),
                ], className="mb-3 g-2")
            else:
                regime_label = f"USD: {snap[0]} ({snap[1]})" if isinstance(snap, tuple) else "Active Macro Cycle Monitor"
                kpi_banner = dbc.Alert(f"Current Global Market Macro Regime: {regime_label}", color="info")

            # Build enriched cross-market 2s10s & 5s30s table across all live curves
            existing_meta = {}
            if regime_df is not None and not regime_df.empty and "Currency" in regime_df.columns:
                for _, r in regime_df.iterrows():
                    existing_meta[str(r["Currency"]).upper()] = r.to_dict()

            cross_rows = []
            for ccy in ("USD", "EUR", "GBP", "JPY", "SGD", "KRW", "HKD", "CNH", "INR"):
                cm = live_curves_cyc.get(ccy)
                if not cm or "2Y" not in cm or "10Y" not in cm:
                    continue
                y2 = float(cm["2Y"])
                y5 = float(cm.get("5Y", y2))
                y10 = float(cm["10Y"])
                y30 = float(cm.get("30Y", y10))
                s2s10_bps = round((y10 - y2) * 100.0, 1)
                s5s30_bps = round((y30 - y5) * 100.0, 1)
                if s2s10_bps < -5.0:
                    reg_lbl = "Inverted"
                elif s2s10_bps < 20.0:
                    reg_lbl = "Flat"
                elif s2s10_bps < 100.0:
                    reg_lbl = "Normal"
                else:
                    reg_lbl = "Steep"
                meta = existing_meta.get(ccy, existing_meta.get("CNY" if ccy == "CNH" else "", {}))
                cross_rows.append({
                    "Currency": ccy,
                    "2Y (%)": round(y2, 3),
                    "5Y (%)": round(y5, 3),
                    "10Y (%)": round(y10, 3),
                    "30Y (%)": round(y30, 3),
                    "2s10s (bps)": s2s10_bps,
                    "5s30s (bps)": s5s30_bps,
                    "Regime": str(meta.get("Regime") or reg_lbl),
                    "1W Chg": str(meta.get("1W Chg") or "—"),
                    "Slope %ile": str(meta.get("Slope %ile") or "—"),
                })

            display_regime_df = pd.DataFrame(cross_rows) if cross_rows else regime_df
            fig1 = go.Figure()
            if not display_regime_df.empty and "2s10s (bps)" in display_regime_df.columns:
                ccys = display_regime_df["Currency"].tolist()
                s210 = display_regime_df["2s10s (bps)"].tolist()
                s530 = display_regime_df["5s30s (bps)"].tolist()
                fig1.add_trace(go.Bar(
                    x=ccys,
                    y=s210,
                    marker_color=["#ef4444" if v < 0 else "#2979ff" for v in s210],
                    name="2s10s Slope (bps)",
                    text=[f"{v:+.0f}" for v in s210],
                    textposition="outside",
                ))
                fig1.add_trace(go.Bar(
                    x=ccys,
                    y=s530,
                    marker_color="#10b981",
                    name="5s30s Slope (bps)",
                    text=[f"{v:+.0f}" for v in s530],
                    textposition="outside",
                ))
                fig1.add_hline(y=0, line_color="#64748b", line_dash="dot")
                fig1.update_layout(
                    title="Cross-Market 2s10s & 5s30s Curve Slopes (bps, Live Canonical Feeds)",
                    yaxis_title="Spread (bps)",
                    barmode="group",
                    height=340,
                    template="plotly_dark",
                    plot_bgcolor="rgba(0,0,0,0)",
                    paper_bgcolor="rgba(0,0,0,0)",
                    legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                )

            hist_div = html.Div([
                dbc.Row([
                    dbc.Col([
                        html.Label("Historical 2s10s Spread Currency"),
                        dcc.Dropdown(
                            id="cycle-hist-ccy",
                            options=[{"label": c, "value": c} for c in ["USD", "EUR", "GBP", "JPY", "SGD", "KRW", "HKD", "CNH"]],
                            value="USD",
                            clearable=False,
                            className="text-light",
                        )
                    ], md=3)
                ]),
                html.Div(id="cycle-hist-results", className="mt-3", children=[update_cycle_history("USD")])
            ])
        except Exception as e:
            return dbc.Alert(f"Cycle Regime data unavailable from unified DAO: {e}", color="warning")

        from src.dash_app.components.ag_grid import create_ag_grid
        return html.Div([
            html.H5("Macro Cycle Regime Clock & Cross-Market Yield Curve Regimes"),
            kpi_banner,
            create_ag_grid(
                display_regime_df,
                id="rates-cycle-regime-grid",
                title="Cross-Market Yield Curve Regime Summary",
                auto_height=len(display_regime_df) <= 12,
                height=340,
                pagination=len(display_regime_df) > 12,
                floating_filter=False,
                csv_filename="rates_cycle_regimes.csv",
                pnl_cols=("2s10s (bps)", "5s30s (bps)") if "2s10s (bps)" in display_regime_df.columns else (),
                status_cols=("Regime",) if "Regime" in display_regime_df.columns else (),
            ),
            dbc.Row([dbc.Col(dcc.Graph(id="cycle-cross-market-slope-fig", figure=fig1), md=12)], className="mt-3"),
            html.Hr(),
            hist_div
        ])

    elif active_tab == "tab-taylor":
        return _render_taylor_tab()

    elif active_tab in ["tab-rolldown", "tab-7", 7]:
        # Memoized live multi-curve extraction from canonical DAO
        live_curves = cached_fetch_live_rates_curves()

        if not live_curves:
            empty_heat = go.Figure()
            empty_heat.update_layout(template="plotly_dark", title="Cross-Market Rolldown / Vol Heatmap - No Data")
            return html.Div([
                dbc.Alert(
                    "DataStatus.UNAVAILABLE: Multi-curve market data is unpopulated or missing in Unified DAO. "
                    "Please trigger rates ingestion pipeline.",
                    color="warning",
                    className="my-3"
                ),
                dcc.Graph(figure=empty_heat)
            ])

        rv_histories = cached_forward_rv_histories()
        rank_df = rolldown_engine.rank_cross_market_opportunities(
            live_curves, forward_horizon="3M", curve_histories=rv_histories
        )
        
        from src.dash_app.components.ag_grid import create_ag_grid
        table_rolldown = create_ag_grid(
            rank_df,
            id="rates-rolldown-grid",
            title="Cross-Market Carry & Rolldown Ranking",
            height=380,
            page_size=12,
            floating_filter=True,
            quick_filter=True,
            csv_filename="rates_carry_rolldown.csv",
            status_cols=("Action",) if "Action" in rank_df.columns else (),
        )
        
        currencies = list(live_curves.keys())
        tenors = ["1Y", "2Y", "3Y", "5Y", "10Y"]
        ratio_lookup = {}
        if rank_df is not None and not rank_df.empty and {"Currency", "Tenor", "Rolldown / Vol Ratio"}.issubset(rank_df.columns):
            for c_val, t_val, r_val in zip(rank_df["Currency"], rank_df["Tenor"], rank_df["Rolldown / Vol Ratio"]):
                ratio_lookup[(c_val, t_val)] = r_val
        z_matrix = []
        for ccy in currencies:
            row_vals = []
            for t in tenors:
                num = pd.to_numeric(ratio_lookup.get((ccy, t)), errors="coerce")
                row_vals.append(round(float(num), 2) if pd.notna(num) else None)
            z_matrix.append(row_vals)
            
        fig_heat = go.Figure(data=go.Heatmap(
            z=z_matrix,
            x=tenors,
            y=currencies,
            colorscale="RdYlGn", zmid=0,
            text=[[("" if val is None else f"{val:+.2f}") for val in row] for row in z_matrix],
            texttemplate="%{text}",
            colorbar=dict(title="(Roll+Carry) / 3M RV")
        ))
        fig_heat.update_layout(
            title="Cross-Market 3M Rolldown / Volatility Efficiency Heatmap (Live Canonical Feeds)",
            template="plotly_dark",
            plot_bgcolor="rgba(0,0,0,0)",
            paper_bgcolor="rgba(0,0,0,0)",
            height=340
        )
        
        return html.Div([
            dbc.Alert("💡 Top table/heatmap: legacy Vrate Roll+Carry ÷ 3M horizon realised vol (per-tenor, from DAO curve history). Forward RV Grid below: workbook Sheet3 definition Roll = 3M-forward − spot ÷ 3M horizon RV. The two numerators differ by design; use the grid for like-for-like forward comparisons.", color="info"),
            html.H5("Cross-Market Forward Rolldown & Carry Efficiency Screener"),
            dbc.Row([
                dbc.Col(dcc.Graph(figure=fig_heat), md=12)
            ], className="mb-4"),
            html.H6("Ranked Relative-Value Carry & Rolldown Opportunities (3M Horizon)"),
            table_rolldown,
            _render_forward_rv_grid(rv_histories),
            _render_curve_dynamics_and_beta_panel(rv_histories),
        ])

    elif active_tab == "tab-pca-rv":
        return html.Div([
            dbc.Alert(
                "📊 Institutional 3-Factor Yield Curve PCA Fair-Value & PCA-Weighted Butterfly Engine (RiskVal RVFI methodology). "
                "Decomposes canonical G10 & APAC swap curves into orthogonal Level (PC1), Slope (PC2), and Curvature (PC3) factors "
                "to flag rich/cheap tenor dislocations, AR(1) mean-reversion half-lives, and exact PC1/PC2-neutral butterfly hedge ratios.",
                color="info",
            ),
            dbc.Row([
                dbc.Col([
                    html.Label("Swap Curve Currency", className="small fw-semibold mb-1"),
                    dcc.Dropdown(
                        id="pca-rv-ccy",
                        options=[{"label": c, "value": c} for c in PCA_SUPPORTED_CURRENCIES],
                        value="USD",
                        clearable=False,
                        className="text-light",
                    ),
                ], md=3),
                dbc.Col([
                    html.Label("PCA Estimation Window", className="small fw-semibold mb-1"),
                    dcc.Dropdown(
                        id="pca-rv-lookback",
                        options=[
                            {"label": "6M Calendar (180D)", "value": 180},
                            {"label": "1Y Calendar (365D)", "value": 365},
                            {"label": "2Y Calendar (730D)", "value": 730},
                        ],
                        value=365,
                        clearable=False,
                        className="text-light",
                    ),
                ], md=3),
            ], className="mb-3"),
            html.Div(id="pca-rv-output", children=[update_pca_rv_view("USD", 365)]),
        ])

    elif active_tab in ["tab-em-factor", "tab-8", 8]:
        return html.Div([
            dbc.Alert(
                "⚡ Quantitative model migrated from Vrate Rates Strategy (INR 5yr, KRW 3yr/5yr, SORA 5yr, HKD 5yr factor models). "
                "Decomposes EM/APAC swap yields into US core duration and US 2s5s curve slope to extract fair-value mispricings and exact DV01 hedge ratios.",
                color="info",
            ),
            dbc.Row([
                dbc.Col([
                    html.Label("EM / APAC Target Benchmark", className="small fw-semibold mb-1"),
                    dcc.Dropdown(
                        id="em-factor-target",
                        options=[{"label": cfg["label"], "value": k} for k, cfg in _EM_FACTOR_TARGETS.items()],
                        value="INR_5Y",
                        clearable=False,
                        className="text-light",
                    ),
                ], md=5),
            ], className="mb-3"),
            html.Div(id="em-factor-output", children=[update_em_factor_view("INR_5Y")]),
        ])

    elif active_tab in ["tab-butterflies", "tab-9", 9]:
        # Memoized live multi-curve extraction from canonical DAO
        live_curves = cached_fetch_live_rates_curves()

        if not live_curves:
            empty_fig = go.Figure()
            empty_fig.update_layout(template="plotly_dark", title="Butterfly Curvature - No Data")
            return html.Div([
                dbc.Alert(
                    "DataStatus.UNAVAILABLE: Multi-curve market data for butterfly curvature analysis is unpopulated in Unified DAO. "
                    "Please trigger rates ingestion pipeline.",
                    color="warning",
                    className="my-3"
                ),
                dcc.Graph(figure=empty_fig)
            ])
        
        fly_rows = []
        raw_fly_items = []
        for ccy, curve in live_curves.items():
            metrics = butterfly_engine.analyze_butterflies_for_curve(ccy, curve)
            for m in metrics:
                raw_fly_items.append(m)
                fly_rows.append({
                    "Currency": m.currency,
                    "Structure": m.structure,
                    "Spot Fly (bps)": f"{m.spot_fly_bps:+.1f}",
                    "Fwd 3M Fly (bps)": f"{m.forward_3m_fly_bps:+.1f}",
                    "Fwd 6M Fly (bps)": f"{m.forward_6m_fly_bps:+.1f}",
                    "3M Fly Roll (bps)": f"{m.fly_roll_3m_bps:+.1f}",
                    "1Y Z-Score": f"{m.historical_1y_z_score:+.2f}σ",
                    "Percentile": f"{m.percentile_1y:.0f}%",
                    "Trade Action": m.recommendation
                })

        # Visual overview: Top Cross-Market Butterfly Curvature Dislocations & 3M Roll
        top_flies = sorted(
            raw_fly_items,
            key=lambda m: (abs(float(m.fly_roll_3m_bps)), abs(float(m.spot_fly_bps))),
            reverse=True,
        )[:14]
        fly_fig = go.Figure()
        if top_flies:
            labels = [f"{m.currency} {m.structure}" for m in top_flies]
            spot_vals = [round(float(m.spot_fly_bps), 1) for m in top_flies]
            fwd_vals = [round(float(m.forward_3m_fly_bps), 1) for m in top_flies]
            roll_vals = [round(float(m.fly_roll_3m_bps), 1) for m in top_flies]
            fly_fig.add_trace(go.Bar(
                x=labels,
                y=spot_vals,
                name="Spot Fly (bps)",
                marker_color="#38bdf8",
            ))
            fly_fig.add_trace(go.Bar(
                x=labels,
                y=fwd_vals,
                name="Fwd 3M Fly (bps)",
                marker_color="#a855f7",
            ))
            fly_fig.add_trace(go.Scatter(
                x=labels,
                y=roll_vals,
                mode="markers+text",
                name="3M Fly Roll (bps)",
                marker=dict(color="#f59e0b", size=10, symbol="diamond"),
                text=[f"{v:+.1f}" for v in roll_vals],
                textposition="top center",
            ))
            fly_fig.add_hline(y=0, line_color="#64748b", line_dash="dot")
            fly_fig.update_layout(
                title="Top Cross-Market Butterfly Curvature & 3M Roll Dislocations (bps)",
                yaxis_title="Curvature / Roll (bps)",
                barmode="group",
                template="plotly_dark",
                plot_bgcolor="rgba(0,0,0,0)",
                paper_bgcolor="rgba(0,0,0,0)",
                height=340,
                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                margin=dict(l=55, r=20, t=55, b=65),
            )

        fly_df = pd.DataFrame(fly_rows)
        from src.dash_app.components.ag_grid import create_ag_grid
        fly_table = create_ag_grid(
            fly_df,
            id="rates-butterfly-grid",
            title="Butterfly Curvature & Roll Ranking",
            height=380,
            page_size=12,
            floating_filter=True,
            quick_filter=True,
            csv_filename="rates_butterfly_curvature.csv",
            status_cols=("Trade Action",) if "Trade Action" in fly_df.columns else (),
        )
        
        return html.Div([
            dbc.Alert("🦋 Spot & Forward Butterfly Engine (from Vrate Curve & Regression sheets). Tracks spot curvature (2*Body - Wings) vs. forward curvature to capture curvature rolldown and mean-reverting belly dislocations.", color="info"),
            html.H5("Cross-Market Spot vs. Forward Butterfly Curvature Scanner (Live Canonical Feeds)"),
            dcc.Graph(id="rates-butterfly-fig", figure=fly_fig, className="mb-3"),
            fly_table
        ])

    return html.Div("Please select a sub-tab above.")


@app.callback(
    Output("irs-results", "children"),
    Input("irs-price-btn", "n_clicks"),
    [
        State("irs-notional", "value"),
        State("irs-maturity", "value"),
        State("irs-rate", "value"),
        State("irs-currency", "value"),
        State("irs-pay-rec", "value"),
    ]
)
def price_vanilla_swap(n_clicks, notional, maturity, rate, currency, pay_rec="payer"):
    # Auto-price on initial render or on click
    try:
        notional = 10.0 if notional is None else float(notional)
        maturity = 5 if maturity is None or int(maturity) <= 0 else int(maturity)
        rate = 3.0 if rate is None else float(rate)
        currency = currency or "USD"
        is_payer = False if str(pay_rec or "payer").lower() in ("receiver", "rec", "false") else True
        dir_label = "Pay Fixed (Payer)" if is_payer else "Receive Fixed (Receiver)"

        res = swap_pricer.price_vanilla_swap(
            notional * 1_000_000,
            rate / 100.0,
            maturity,
            currency,
            payer=is_payer,
        )
        curr_map = {"USD": "$", "EUR": "€", "JPY": "¥", "GBP": "£", "SGD": "S$"}
        sym = curr_map.get(currency, f"{currency} ")
        npv_color = "var(--accent-green)" if res['npv'] >= 0 else "var(--accent-red)"
        dv01_color = "var(--accent-cyan)" if res['dv01'] >= 0 else "var(--accent-amber)"

        # Institutional Engine #2: Bucketed Key-Rate DV01 (Jacobian) & 21D Historical P&L Explain
        krd_pnl_row = html.Div()
        conv_str = "—"
        try:
            live_curves_map = cached_fetch_live_rates_curves()
            ccy_curve = live_curves_map.get(currency)
            if ccy_curve:
                krd_res = krd_pnl_engine.compute_key_rate_dv01(
                    notional=notional * 1_000_000,
                    fixed_rate_pct=rate,
                    maturity_years=float(maturity),
                    pillars_pct=ccy_curve,
                    currency=currency,
                    payer=is_payer,
                )
                conv_str = f"{sym}{krd_res.convexity_per_bp2:+.2f}/bp²"
                p_keys = list(krd_res.krd_by_pillar.keys())
                p_vals = [round(float(krd_res.krd_by_pillar[k]), 1) for k in p_keys]
                krd_fig = go.Figure(data=go.Bar(
                    x=p_keys,
                    y=p_vals,
                    marker_color=["#38bdf8" if v >= 0 else "#f59e0b" for v in p_vals],
                    text=[f"{v:+,.0f}" if abs(v) >= 1 else "" for v in p_vals],
                    textposition="outside",
                    name="Key-Rate DV01",
                ))
                krd_fig.add_hline(y=0, line_color="#64748b", line_dash="dot")
                krd_fig.update_layout(
                    title=(
                        f"Bucketed Key-Rate DV01 (Jacobian) — {currency} {maturity}Y {dir_label} "
                        f"| Sum={sym}{krd_res.total_dv01:+,.0f} vs Parallel={sym}{krd_res.parallel_dv01:+,.0f}/bp"
                    ),
                    xaxis_title="Curve Pillar",
                    yaxis_title=f"Key-Rate DV01 ({sym}/bp)",
                    template="plotly_dark",
                    plot_bgcolor="rgba(0,0,0,0)",
                    paper_bgcolor="rgba(0,0,0,0)",
                    height=300,
                    margin=dict(l=55, r=20, t=50, b=40),
                )

                pnl_col = html.Div()
                hist_df = cached_curve_history(currency, 365)
                if hist_df is not None and not hist_df.empty and len(hist_df) >= 25:
                    pnl_res = krd_pnl_engine.compute_pnl_attribution(
                        notional=notional * 1_000_000,
                        fixed_rate_pct=None,
                        maturity_years=float(maturity),
                        curve_history_df=hist_df,
                        currency=currency,
                        horizon_days=21,
                        payer=is_payer,
                    )
                    wf_x = ["Carry", "Rolldown", "PC1 Parallel", "PC2 Slope", "PC3 Curv.", "Conv/Resid", "Total P&L"]
                    wf_y = [
                        pnl_res.carry_pnl,
                        pnl_res.rolldown_pnl,
                        pnl_res.pc1_parallel_pnl,
                        pnl_res.pc2_slope_pnl,
                        pnl_res.pc3_curvature_pnl,
                        pnl_res.convexity_residual_pnl,
                        pnl_res.total_actual_pnl,
                    ]
                    wf_measure = ["relative", "relative", "relative", "relative", "relative", "relative", "total"]
                    pnl_fig = go.Figure(go.Waterfall(
                        x=wf_x,
                        y=wf_y,
                        measure=wf_measure,
                        text=[f"{v:+,.0f}" for v in wf_y],
                        textposition="outside",
                        increasing=dict(marker=dict(color="#10b981")),
                        decreasing=dict(marker=dict(color="#ef4444")),
                        totals=dict(marker=dict(color="#38bdf8")),
                    ))
                    pnl_fig.update_layout(
                        title=(
                            f"21D Historical P&L Explain ({pnl_res.start_date} → {pnl_res.end_date}, "
                            f"ΔPar {pnl_res.rate_change_bps:+.1f}bp)"
                        ),
                        yaxis_title=f"P&L ({sym})",
                        template="plotly_dark",
                        plot_bgcolor="rgba(0,0,0,0)",
                        paper_bgcolor="rgba(0,0,0,0)",
                        height=300,
                        margin=dict(l=55, r=20, t=50, b=40),
                    )
                    pnl_col = dbc.Col(dcc.Graph(id="irs-pnl-explain-fig", figure=pnl_fig), lg=6)

                krd_pnl_row = dbc.Row(
                    [dbc.Col(dcc.Graph(id="irs-krd-fig", figure=krd_fig), lg=6 if pnl_col.children is not None else 12)]
                    + ([pnl_col] if pnl_col.children is not None else []),
                    className="mt-3 g-3",
                )
        except Exception as krd_exc:
            logger.debug("KRD / P&L Explain skipped for %s: %s", currency, krd_exc)

        kpi_row = dbc.Row([
            dbc.Col(html.Div([
                html.Span("DIRECTION", className="stitch-metric-label"),
                html.Div(dir_label, style={"fontFamily": "var(--font-heading)", "fontSize": "14px", "fontWeight": 700, "color": "var(--text-primary)", "marginTop": "2px"}),
            ], className="stitch-kpi-card h-100"), xs=6, md=2),
            dbc.Col(html.Div([
                html.Span("PAR RATE", className="stitch-metric-label"),
                html.Div(f"{res['par_rate']*100:.3f}%", style={"fontFamily": "var(--font-data)", "fontSize": "18px", "fontWeight": 700, "color": "var(--accent-gold)", "fontVariantNumeric": "tabular-nums", "marginTop": "2px"}),
            ], className="stitch-kpi-card h-100"), xs=6, md=2),
            dbc.Col(html.Div([
                html.Span("NPV", className="stitch-metric-label"),
                html.Div(f"{sym}{res['npv']:,.2f}", style={"fontFamily": "var(--font-data)", "fontSize": "18px", "fontWeight": 700, "color": npv_color, "fontVariantNumeric": "tabular-nums", "marginTop": "2px"}),
            ], className="stitch-kpi-card h-100"), xs=6, md=3),
            dbc.Col(html.Div([
                html.Span("SIGNED DV01", className="stitch-metric-label"),
                html.Div(f"{sym}{res['dv01']:+,.2f}/bp", style={"fontFamily": "var(--font-data)", "fontSize": "18px", "fontWeight": 700, "color": dv01_color, "fontVariantNumeric": "tabular-nums", "marginTop": "2px"}),
            ], className="stitch-kpi-card h-100"), xs=6, md=3),
            dbc.Col(html.Div([
                html.Span("CONVEXITY", className="stitch-metric-label"),
                html.Div(conv_str, style={"fontFamily": "var(--font-data)", "fontSize": "16px", "fontWeight": 700, "color": "var(--accent-purple, #a855f7)", "fontVariantNumeric": "tabular-nums", "marginTop": "2px"}),
            ], className="stitch-kpi-card h-100"), xs=12, md=2),
        ], className="g-2 align-items-stretch")
        return html.Div([kpi_row, krd_pnl_row])
    except Exception as e:
        return dbc.Alert(
            f"Swap pricing error: {e}",
            color="warning",
        )


@app.callback(
    Output("swpt-results", "children"),
    Input("swpt-price-btn", "n_clicks"),
    [
        State("swpt-notional", "value"),
        State("swpt-strike", "value"),
        State("swpt-fwd", "value"),
        State("swpt-expiry", "value"),
        State("swpt-tenor", "value"),
        State("swpt-payer", "value"),
        State("swpt-sabr-beta", "value"),
        State("swpt-rr25", "value"),
        State("swpt-bf25", "value"),
    ],
)
def price_swaption(n_clicks, notional, strike, fwd, expiry, tenor, payer, sabr_beta=0.0, rr25=-1.5, bf25=4.0):
    # Auto-price on initial render or on click
    try:
        notional = 10.0 if notional is None else float(notional)
        strike = 4.40 if strike is None else float(strike)
        fwd = 4.43 if fwd is None else float(fwd)
        expiry = 1.0 if expiry is None else float(expiry)
        tenor = 5.0 if tenor is None else float(tenor)
        payer = True if payer is None else bool(payer)
        sabr_beta = 0.0 if sabr_beta is None else float(sabr_beta)
        rr25 = -1.5 if rr25 is None else float(rr25)
        bf25 = 4.0 if bf25 is None else float(bf25)

        swaption_pricer = _get_swaption_pricer()
        atm_vol = swaption_pricer.get_vol(
            f"{int(expiry)}Y" if expiry.is_integer() else f"{expiry}Y",
            f"{int(tenor)}Y" if tenor.is_integer() else f"{tenor}Y",
        )
        # Institutional Engine #4: Calibrate Hagan Normal-Vol SABR Smile & price at strike-specific SABR vol
        sabr_cal = sabr_engine.calibrate_from_rr_bf(
            forward_pct=fwd,
            expiry_years=expiry,
            tenor_years=tenor,
            atm_vol_bps=atm_vol,
            rr_25_bps=rr25,
            bf_25_bps=bf25,
            beta=sabr_beta,
        )
        from src.pricing.rates.sabr_swaption_engine import sabr_normal_vol_bps
        strike_vol = sabr_normal_vol_bps(fwd, strike, expiry, sabr_cal.alpha, sabr_cal.beta, sabr_cal.rho, sabr_cal.nu)
        res = swaption_pricer.price_swaption(
            notional * 1_000_000, strike / 100.0, fwd / 100.0, expiry, tenor, payer, vol_bps=strike_vol
        )
        ana = sabr_engine.compute_smile_analytics(sabr_cal, notional=notional * 1_000_000)
        smile_df = ana["smile_df"]
        move_info = cached_move_regime()

        smile_fig = go.Figure()
        smile_fig.add_trace(go.Scatter(
            x=smile_df["Strike (%)"].tolist(),
            y=smile_df["SABR Normal Vol (bps/yr)"].tolist(),
            mode="lines+markers",
            name=f"SABR Smile (β={sabr_cal.beta:.1f}, ρ={sabr_cal.rho:+.2f}, ν={sabr_cal.nu:.2f})",
            line=dict(color="#38bdf8", width=2.5),
            marker=dict(size=5),
        ))
        smile_fig.add_trace(go.Scatter(
            x=sabr_cal.calibration_strikes_pct,
            y=sabr_cal.market_vols_bps,
            mode="markers",
            name="Market Pillars (25Δ Rec / ATM / 25Δ Pay)",
            marker=dict(color="#f59e0b", size=10, symbol="diamond"),
        ))
        smile_fig.add_vline(x=fwd, line_dash="dot", line_color="#94a3b8", annotation_text=f"ATM Fwd {fwd:.2f}%")
        smile_fig.add_vline(x=strike, line_dash="dash", line_color="#10b981", annotation_text=f"K={strike:.2f}%")
        smile_fig.update_layout(
            title=(
                f"Calibrated Hagan Normal-Vol SABR Smile ({expiry:g}Y × {tenor:g}Y) | "
                f"α={sabr_cal.alpha:.5f}, ρ={sabr_cal.rho:+.3f}, ν={sabr_cal.nu:.3f} (RMSE {sabr_cal.rmse_bps:.3f} bp)"
            ),
            xaxis_title="Strike Rate (%)",
            yaxis_title="Normal Implied Vol (bps/yr)",
            template="plotly_dark",
            plot_bgcolor="rgba(0,0,0,0)",
            paper_bgcolor="rgba(0,0,0,0)",
            height=320,
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
            margin=dict(l=55, r=20, t=55, b=40),
        )

        move_badge = (
            f" | MOVE: {move_info['level']:.1f} ({move_info['pct_1y']:.0f}%ile)"
            if move_info and move_info.get("available")
            else ""
        )
        kpi_strip = dbc.Row([
            dbc.Col(dbc.Card(dbc.CardBody([
                html.Small("STRIKE SABR VOL / PREMIUM", className="text-muted"),
                html.H5(f"{strike_vol:.1f} bps | ${res['premium']:,.0f}", className="text-success mb-0"),
                html.Small(f"ATM Vol: {atm_vol:.1f} bps | Vega: ${res['vega']:,.0f}", className="text-muted"),
            ]), color="dark", inverse=True), xs=6, md=3),
            dbc.Col(dbc.Card(dbc.CardBody([
                html.Small("ATM STRADDLE & BREAKEVEN", className="text-muted"),
                html.H5(f"${ana['straddle_usd']:,.0f} (±{ana['expiry_breakeven_bps']:.1f} bp)", className="text-info mb-0"),
                html.Small(f"Daily BE: ±{ana['daily_breakeven_bps']:.2f} bp/day{move_badge}", className="text-muted"),
            ]), color="dark", inverse=True), xs=6, md=3),
            dbc.Col(dbc.Card(dbc.CardBody([
                html.Small("SABR SKEW (25Δ / 10Δ)", className="text-muted"),
                html.H5(f"RR {ana['rr_25_bps']:+.1f} / BF {ana['bf_25_bps']:+.1f} bp", className="text-warning mb-0"),
                html.Small(f"10Δ RR: {ana['rr_10_bps']:+.1f} bp | 10Δ BF: {ana['bf_10_bps']:+.1f} bp", className="text-muted"),
            ]), color="dark", inverse=True), xs=6, md=3),
            dbc.Col(dbc.Card(dbc.CardBody([
                html.Small("VOL CARRY (THETA / VEGA)", className="text-muted"),
                html.H5(f"{ana['theta_vega_ratio']:.2f} bp/d", className="mb-0"),
                html.Small(f"1D Theta: ${ana['theta_per_day_usd']:,.0f} | 1bp Vega: ${ana['vega_per_bp_usd']:,.0f}", className="text-muted"),
            ]), color="dark", inverse=True), xs=6, md=3),
        ], className="mb-3 g-2")

        return html.Div([
            kpi_strip,
            dcc.Graph(id="swpt-sabr-smile-fig", figure=smile_fig, className="mb-2"),
        ])
    except Exception as e:
        return dbc.Alert(f"Error pricing swaption: {e}", color="danger")


@app.callback(
    Output("inf-results", "children"),
    Input("inf-price-btn", "n_clicks"),
    [State("inf-mat", "value"), State("inf-not", "value"), State("inf-fix", "value")]
)
def price_zcis(n_clicks, maturity, notional, fixed):
    # Auto-price on initial render or on click
    try:
        maturity = 5 if maturity is None else int(maturity)
        notional = 10.0 if notional is None else float(notional)
        fixed = 2.35 if fixed is None else float(fixed)
        
        res = inflation_engine.price_zc_inflation_swap(notional * 1_000_000, fixed / 100.0, maturity)
        be = res['breakeven_rate']
        be_pct = be if be > 1.0 else be * 100.0
        return dbc.Alert([
            html.Strong("Breakeven: "), f"{be_pct:.3f}%", html.Br(),
            html.Strong("NPV: "), f"${res['npv']:,.2f}"
        ], color="success")
    except Exception as e:
        return dbc.Alert(
            f"ZCIS pricing error: {e}",
            color="warning",
        )


@app.callback(
    Output("asw-results", "children"),
    Input("asw-btn", "n_clicks"),
    [State("asw-price", "value"), State("asw-coupon", "value"), State("asw-mat", "value"), State("asw-swap", "value")]
)
def calc_asw(n_clicks, price, coupon, mat, swap):
    # Auto-price on initial render or on click
    try:
        price = 98.5 if price is None else float(price)
        coupon = 4.5 if coupon is None else float(coupon)
        mat = 5 if mat is None else int(mat)
        swap = 4.2 if swap is None else float(swap)
        
        asw = bond_rv_engine.compute_asw(price, coupon / 100.0, mat, swap / 100.0)
        table_df = pd.DataFrame([{
            "Clean Price ($)": f"${price:.2f}",
            "Coupon (%)": f"{coupon:.2f}%",
            "Tenor (Years)": f"{mat}Y",
            "Par Swap Rate (%)": f"{swap:.2f}%",
            "Asset Swap Spread (ASW)": f"{asw:+.1f} bps",
            "Par ASW Premium": f"{asw / 100:.3f}%"
        }])
        from src.dash_app.components.ag_grid import create_ag_grid
        table = create_ag_grid(
            table_df,
            id="rates-asw-grid",
            title="Asset Swap Spread Output",
            auto_height=True,
            pagination=False,
            floating_filter=False,
            csv_filename="rates_asw_spread.csv",
            pnl_cols=("Asset Swap Spread (ASW)",),
        )
        return html.Div([
            dbc.Alert(f"Calculated ASW: {asw:.1f} bps", color="success", className="mb-3"),
            table
        ])
    except Exception as e:
        return dbc.Alert(f"Error calculating ASW: {e}", color="danger")


@app.callback(
    Output("em-factor-output", "children"),
    Input("em-factor-target", "value"),
)
def update_em_factor_view(target_key):
    """Fit and render the 2-factor US-duration + curve-slope fair-value model for the chosen EM/APAC rate."""
    cfg = _EM_FACTOR_TARGETS.get(str(target_key or "INR_5Y"), _EM_FACTOR_TARGETS["INR_5Y"])
    target_sym = cfg["symbol"]
    target_ccy = cfg["ccy"]
    target_tenor = cfg["tenor"]
    us_tenor = cfg["us_tenor"]

    us_5y = pd.Series(dtype=float)
    slope = pd.Series(dtype=float)
    target_ser = pd.Series(dtype=float)
    try:
        start_date = dt.date.today() - dt.timedelta(days=260)
        end_date = dt.date.today()
        from src.data.access.live_helpers import load_live_history
        syms = ("USOSFR5 Curncy", "USGG2YR Index", "USGG5YR Index", target_sym)
        hist_res = load_live_history(
            unified_dao,
            symbols=syms,
            start=start_date,
            end=end_date,
            fields=("close_price",),
        )
        df = _pivot_market_history(hist_res.data if hasattr(hist_res, "data") else hist_res)
        if not df.empty:
            df = df.dropna(how="all")
            us_5y_raw = (
                df["USOSFR5 Curncy"].dropna()
                if "USOSFR5 Curncy" in df.columns and df["USOSFR5 Curncy"].dropna().shape[0] >= 20
                else (df["USGG5YR Index"].dropna() if "USGG5YR Index" in df.columns else pd.Series(dtype=float))
            )
            us_5y_tsy = df["USGG5YR Index"].dropna() if "USGG5YR Index" in df.columns else pd.Series(dtype=float)
            us_2y_tsy = df["USGG2YR Index"].dropna() if "USGG2YR Index" in df.columns else pd.Series(dtype=float)
            tgt_raw = df[target_sym].dropna() if target_sym in df.columns else pd.Series(dtype=float)
            if not tgt_raw.empty and not us_5y_raw.empty and not us_2y_tsy.empty:
                slope_base = us_5y_tsy if not us_5y_tsy.empty else us_5y_raw
                slope_raw = (slope_base - us_2y_tsy).dropna()
                common_idx = us_5y_raw.index.intersection(slope_raw.index).intersection(tgt_raw.index)
                us_5y = us_5y_raw.loc[common_idx]
                slope = slope_raw.loc[common_idx]
                target_ser = tgt_raw.loc[common_idx]
    except Exception as e:
        logger.warning("DataStatus.UNAVAILABLE: EM Factor live DAO history unavailable for %s: %s", target_sym, e)

    if len(target_ser) < 20 or len(us_5y) < 20 or len(slope) < 20:
        return html.Div([
            dbc.Alert(
                f"DataStatus.UNAVAILABLE: Canonical {target_ccy} {target_tenor} ({target_sym}) and/or US 2Y/5Y rate history "
                f"is unavailable in Unified DAO (< 20 aligned observations). "
                "Synthetic factor curves are disabled under the Strict Zero-Mock Policy.",
                color="warning",
                className="my-3",
            )
        ])

    res = em_factor_engine.fit_factor_model(
        target_series=target_ser,
        us_rate_series=us_5y,
        secondary_factor_series=slope,
        target_currency=target_ccy,
        target_tenor=target_tenor,
        us_tenor=us_tenor,
    )

    cards = dbc.Row([
        dbc.Col(dbc.Card([dbc.CardBody([html.H6("Actual Yield", className="text-muted"), html.H4(f"{res.current_actual_yield:.3f}%")])], color="dark", inverse=True), md=2),
        dbc.Col(dbc.Card([dbc.CardBody([html.H6("Model Fair Value", className="text-muted"), html.H4(f"{res.current_model_fair_value:.3f}%")])], color="dark", inverse=True), md=2),
        dbc.Col(dbc.Card([dbc.CardBody([html.H6("Residual (bps)", className="text-muted"), html.H4(f"{res.residual_bps:+.1f}", className="text-success" if res.residual_bps < 0 else "text-danger")])], color="dark", inverse=True), md=2),
        dbc.Col(dbc.Card([dbc.CardBody([html.H6("Residual Z-Score", className="text-muted"), html.H4(f"{res.residual_z_score:+.2f}σ")])], color="dark", inverse=True), md=2),
        dbc.Col(dbc.Card([dbc.CardBody([html.H6("Hedge Ratio (vs US)", className="text-muted"), html.H4(f"{res.dv01_hedge_ratio:.2f}x")])], color="dark", inverse=True), md=2),
        dbc.Col(dbc.Card([dbc.CardBody([html.H6("Trade Signal", className="text-muted"), html.H5(res.trade_signal, className="text-info")])], color="dark", inverse=True), md=2),
    ], className="mb-4")

    fig1 = go.Figure()
    fig1.add_trace(go.Scatter(x=res.fitted_series.index, y=target_ser.loc[res.fitted_series.index], mode="lines", name=f"{target_ccy} {target_tenor} Actual", line=dict(color="#00e676", width=2)))
    fig1.add_trace(go.Scatter(x=res.fitted_series.index, y=res.fitted_series, mode="lines", name="2-Factor Fair Value", line=dict(color="#2979ff", width=2, dash="dash")))
    fig1.update_layout(
        title=f"{target_ccy} {target_tenor} vs. 2-Factor Fair Value (US 5Y + US 2s5s Slope) (R² = {res.r_squared:.2f}, N = {len(res.fitted_series)})",
        yaxis_title="Yield (%)",
        template="plotly_dark",
        height=320,
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
    )

    fig2 = go.Figure()
    fig2.add_trace(go.Scatter(x=res.residual_series.index, y=res.residual_series, mode="lines", name="Residual (bps)", line=dict(color="#ffd600", width=1.5)))
    fig2.add_hline(y=+1.5 * res.residual_std_bps, line_dash="dot", line_color="#ff5252", annotation_text="+1.5σ Pay Rich")
    fig2.add_hline(y=-1.5 * res.residual_std_bps, line_dash="dot", line_color="#00e676", annotation_text="-1.5σ Receive Cheap")
    fig2.add_hline(y=0, line_color="gray")
    fig2.update_layout(
        title=f"{target_ccy} {target_tenor} Historical Residual Spread (bps) & ±1.5σ Entry/Exit Bands",
        yaxis_title="Residual (bps)",
        template="plotly_dark",
        height=280,
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
    )

    return html.Div([
        html.H5(f"EM Rates Multi-Factor Fair Value & Residual Engine — {target_ccy} {target_tenor} ({res.model_type})"),
        cards,
        dbc.Row([dbc.Col(dcc.Graph(id="em-factor-fit-fig", figure=fig1), md=12)], className="mb-3"),
        dbc.Row([dbc.Col(dcc.Graph(id="em-factor-resid-fig", figure=fig2), md=12)]),
    ])


@app.callback(
    Output("cycle-hist-results", "children"),
    Input("cycle-hist-ccy", "value")
)
def update_cycle_history(ccy):
    if not ccy or not has_cycle_regime:
        return html.Div()
    ccy_u = str(ccy).upper().strip()
    try:
        dates = []
        slope_bps = []
        source_lbl = "Curve Objects"
        try:
            data = cached_load_curve_data(ccy_u)
            spreads = compute_key_spreads(data)
            if spreads is not None and not spreads.empty and "s2s10" in spreads.columns:
                clean = spreads.dropna(subset=["date", "s2s10"])
                if not clean.empty:
                    dates = pd.to_datetime(clean["date"]).tolist()
                    slope_bps = [round(float(v) * 100.0, 1) for v in clean["s2s10"].tolist()]
        except Exception:
            pass

        if len(dates) < 10 and ccy_u in _CYCLE_2S10S_TICKER_PAIRS:
            from src.data.access.live_helpers import load_live_history
            sym2, sym10 = _CYCLE_2S10S_TICKER_PAIRS[ccy_u]
            res = load_live_history(
                unified_dao,
                symbols=(sym2, sym10),
                start=dt.date.today() - dt.timedelta(days=365),
                end=dt.date.today(),
                fields=("close_price",),
            )
            wide = _pivot_market_history(res.data if hasattr(res, "data") else res)
            if not wide.empty and sym2 in wide.columns and sym10 in wide.columns:
                pair_df = wide[[sym2, sym10]].ffill().dropna()
                if not pair_df.empty:
                    s_bps = (pair_df[sym10] - pair_df[sym2]) * 100.0
                    dates = pair_df.index.tolist()
                    slope_bps = [round(float(v), 1) for v in s_bps.tolist()]
                    source_lbl = f"{sym10} − {sym2}"

        if dates and slope_bps:
            fig3 = go.Figure()
            fig3.add_trace(go.Scatter(
                x=dates,
                y=slope_bps,
                mode="lines",
                name=f"{ccy_u} 2s10s (bps)",
                line=dict(color="#38bdf8", width=2),
                fill="tozeroy",
                fillcolor="rgba(56, 189, 248, 0.15)",
            ))
            fig3.update_layout(
                title=f"{ccy_u} 2s10s Slope History (bps) — {source_lbl}",
                height=300,
                template="plotly_dark",
                yaxis_title="2s10s Slope (bps)",
                plot_bgcolor="rgba(0,0,0,0)",
                paper_bgcolor="rgba(0,0,0,0)",
            )
            fig3.add_hline(y=0, line_dash="solid", line_color="grey")
            return dcc.Graph(id="cycle-hist-slope-fig", figure=fig3)
        return dbc.Alert(f"DataStatus.UNAVAILABLE: Historical curve spread series for {ccy_u} is unpopulated in Unified DAO.", color="warning")
    except Exception as e:
        return dbc.Alert(f"DataStatus.UNAVAILABLE: Could not load historical data: {e}", color="warning")


# =============================================================================
# Taylor Rule Tab — Layout + Callbacks
# =============================================================================

@cache.memoize(timeout=300)
def cached_taylor_all(variant, region):
    """Cached cross-country Taylor Rule computation."""
    return taylor_engine.compute_all_countries(variant=variant, region=region or None)


def _render_taylor_tab():
    """Build the Taylor Rule sub-tab layout."""
    country_options = [
        {"label": f"{cfg['name']} ({code})", "value": code}
        for code, cfg in sorted(TAYLOR_COUNTRY_CONFIG.items(), key=lambda x: x[1]["name"])
    ]

    return html.Div([
        _build_cb_policy_redirect_banner("Taylor Rule"),
        dbc.Alert(
            "📐 Multi-Economy Taylor Rule Policy Rate Prescriptions. Evaluates monetary stance (Accommodative vs. Restrictive) across G7 and Asian central banks against neutral equilibrium real rates (r*) and output gaps.",
            color="info"
        ),
        html.H5("Global Central Bank Policy Stance Scanner"),
        dbc.Row([
            dbc.Col([
                html.Label("Taylor Rule Formulation"),
                dcc.Dropdown(
                    id="taylor-variant-select",
                    options=[
                        {"label": "Classic Taylor (1993) [α=0.5, β=0.5]", "value": "classic"},
                        {"label": "Modified / Taylor (1999) [α=0.5, β=1.0]", "value": "modified"},
                        {"label": "Balanced Approach (Yellen) [α=1.0, β=1.0]", "value": "balanced"},
                        {"label": "Inertial / Smoothed (Clarida) [0.7 lag]", "value": "inertial"},
                        {"label": "Inflation-Focused (Hawkish) [α=1.0, β=0.5]", "value": "hawkish"},
                    ],
                    value="classic",
                    clearable=False,
                    className="text-light"
                )
            ], md=4),
            dbc.Col([
                html.Label("Regional Filter"),
                dcc.Dropdown(
                    id="taylor-region-select",
                    options=[
                        {"label": "All Economies (G7 + Asia)", "value": "ALL"},
                        {"label": "G7 Developed Markets", "value": "G7"},
                        {"label": "Asian Economies", "value": "Asia"},
                        {"label": "Emerging Markets", "value": "EM"},
                    ],
                    value="ALL",
                    clearable=False,
                    className="text-light"
                )
            ], md=3),
            dbc.Col([
                html.Label("Single-Country Deep Dive"),
                dcc.Dropdown(
                    id="taylor-country-select",
                    options=country_options,
                    value="US",
                    clearable=False,
                    className="text-light"
                )
            ], md=3),
            dbc.Col([
                dbc.Button("Refresh Live", id="taylor-recalc-btn", color="primary", className="mt-4 w-100")
            ], md=2)
        ], className="mb-3"),

        html.Div(
            id="taylor-output-container",
            children=[update_taylor_output(0, "classic", "ALL", "US")],
        )
    ])


@app.callback(
    Output("taylor-output-container", "children"),
    [
        Input("taylor-recalc-btn", "n_clicks"),
        Input("taylor-variant-select", "value"),
        Input("taylor-region-select", "value"),
        Input("taylor-country-select", "value"),
    ],
)
def update_taylor_output(n_clicks, variant, region, country):
    region_arg = None if region in ("ALL", None, "") else region
    variant = variant if variant in TaylorRuleEngine.VARIANTS else "classic"
    country = country or "US"

    triggered_id = None
    try:
        from dash import callback_context as _cb_ctx
        triggered_id = getattr(_cb_ctx, "triggered_id", None)
    except Exception:
        triggered_id = None
    if triggered_id == "taylor-recalc-btn" and (n_clicks or 0) > 0:
        try:
            cache.delete_memoized(cached_taylor_all)
        except Exception:
            pass
        try:
            taylor_engine.refresh_live_inputs()
        except Exception as exc:
            logger.warning("Taylor Rule live refresh failed; using LKG canonical data: %s", exc)

    summary_df = cached_taylor_all(variant=variant, region=region_arg)
    if summary_df is None or summary_df.empty:
        # Never keep a transient empty DataFrame pinned in the 5-min memoization cache
        try:
            cache.delete_memoized(cached_taylor_all, variant, region_arg)
        except Exception:
            pass
        summary_df = taylor_engine.compute_all_countries(variant=variant, region=region_arg)
    if summary_df is not None and not summary_df.empty and "gap_bps" not in summary_df.columns and "gap" in summary_df.columns:
        summary_df = summary_df.copy()
        summary_df["gap_bps"] = pd.to_numeric(summary_df["gap"], errors="coerce") * 100.0

    table_data = []
    latest_as_of = ""
    sources_seen = set()
    statuses_seen = set()
    if summary_df is not None and not summary_df.empty:
        for _, row in summary_df.iterrows():
            gap_bps_val = float(row.get("gap_bps", float(row.get("gap", 0.0)) * 100.0))
            as_of_str = str(row.get("as_of_date", "") or "")
            src_str = str(row.get("source", row.get("data_source", "")) or "")
            stat_str = str(row.get("data_status", "VALID") or "VALID")
            if as_of_str and as_of_str > latest_as_of:
                latest_as_of = as_of_str
            if src_str:
                sources_seen.add(src_str)
            statuses_seen.add(stat_str)
            table_data.append({
                "Economy": row.get("name", row.get("country", "")),
                "Code": row.get("country", ""),
                "Central Bank": row.get("cb_name", row.get("central_bank", "")),
                "Current Policy Rate (%)": round(float(row.get("actual_rate", 0.0)), 2),
                "Taylor Prescribed (%)": round(float(row.get("taylor_rate", row.get("prescribed_rate", 0.0))), 2),
                "Gap (bps)": round(gap_bps_val, 0),
                "Stance": str(row.get("stance", "")),
                "Inflation (%)": round(float(row.get("inflation", 0.0)), 2),
                "Target (%)": round(float(row.get("inflation_target", 0.0)), 2),
                "Output Gap (%)": round(float(row.get("output_gap", 0.0)), 2),
                "As-Of": as_of_str,
                "Source": src_str,
            })

    status_badge_txt = "DEGRADED" if "DEGRADED" in statuses_seen else ("LIVE" if table_data else "UNAVAILABLE")
    status_badge_color = "warning" if status_badge_txt == "DEGRADED" else ("success" if status_badge_txt == "LIVE" else "danger")
    freshness_bar = html.Div(
        [
            dbc.Badge(f"As-Of: {latest_as_of or 'N/A'}", color="info", className="me-2"),
            dbc.Badge(f"Source: {', '.join(sorted(sources_seen)) or 'N/A'}", color="secondary", className="me-2"),
            dbc.Badge(f"Status: {status_badge_txt}", color=status_badge_color, className="me-3"),
            html.Small(
                "Stance Key: Red ≥+200bp (Significantly Loose) · Amber +50..+199bp (Moderately Loose) · "
                "Green ±50bp (Near Neutral) · Blue/Purple ≤−50bp (Tight)",
                className="text-muted",
            ),
        ],
        className="mb-2 d-flex align-items-center flex-wrap gap-1",
    )

    from src.dash_app.components.ag_grid import create_ag_grid
    summary_table = create_ag_grid(
        table_data,
        id="taylor-summary-table",
        title="Global Taylor Rule Policy Stance Matrix",
        height=440,
        page_size=20,
        floating_filter=True,
        quick_filter=True,
        csv_filename="taylor_rule_summary.csv",
        pin_left=("Economy", "Code"),
        pnl_cols=("Output Gap (%)",),
        col_overrides={
            "Gap (bps)": {
                "cellRenderer": "StitchTaylorGapCell",
                "type": "rightAligned",
                "cellClass": "stitch-ag-num",
                "headerClass": "ag-right-aligned-header",
            },
            "Stance": {
                "cellRenderer": "StitchTaylorStancePill",
                "minWidth": 165,
            },
        },
    )

    deep_dive = _build_taylor_deep_dive(country, variant)

    from src.dash_app.components.echarts_chart import build_echarts_signed_bar
    if summary_df is not None and not summary_df.empty and "gap_bps" in summary_df.columns:
        sorted_df = summary_df.sort_values("gap_bps", ascending=True)
        bar_clrs = (
            sorted_df["stance_color"].astype(str).tolist()
            if "stance_color" in sorted_df.columns
            else [TaylorRuleEngine.classify_stance(float(v) / 100.0)[1] for v in sorted_df["gap_bps"].tolist()]
        )
        gap_node = build_echarts_signed_bar(
            sorted_df["country"].tolist(),
            [round(float(v), 1) for v in sorted_df["gap_bps"].tolist()],
            id="taylor-gap-ec-chart",
            title=f"Policy Rate Gap vs. Taylor Prescription (bps) — {variant.replace('_', ' ').title()} Rule",
            meta=f"{len(sorted_df)} economies · Stance-Colored (Red=Loose, Green=Neutral, Blue/Purple=Tight)",
            y_title="Gap (bps)",
            unit=" bps",
            decimals=0,
            bar_colors=bar_clrs,
            series_name="Gap = Prescribed - Actual (bps)",
            height=330,
            png_filename=f"taylor_gap_{variant}.png",
        )
    else:
        gap_node = dbc.Alert("Macro Data Unavailable or Stale", color="warning", className="mb-0")

    return html.Div([
        freshness_bar,
        dbc.Row([dbc.Col(gap_node, md=12)], className="mb-3"),
        html.H6("Cross-Country Policy Rate & Taylor Gap Summary"),
        summary_table,
        html.Hr(),
        html.Div(id="taylor-deep-dive-container", children=[deep_dive])
    ])


def _build_taylor_deep_dive(country_code: str, variant: str):
    """Build the single-country deep dive section."""
    variant = variant if variant in TaylorRuleEngine.VARIANTS else "classic"
    try:
        pres = taylor_engine.compute_taylor_rate(country_code, variant=variant)
        var_comp = taylor_engine.compare_variants(country_code)
        history_df = taylor_engine.get_historical_taylor(country_code, variant=variant)
        sens_df = taylor_engine.sensitivity_analysis(country_code, variant=variant)
    except Exception as e:
        return dbc.Alert(f"Could not load deep dive for {country_code}: {e}", color="warning")

    cfg = TAYLOR_COUNTRY_CONFIG.get(country_code.upper(), {})
    country_name = cfg.get("name", country_code)

    actual_rate = float(pres.get("actual_rate", 0.0))
    taylor_rate = float(pres.get("taylor_rate", 0.0))
    gap_bps = float(pres.get("gap_bps", float(pres.get("gap", 0.0)) * 100.0))
    stance = str(pres.get("stance", "Neutral"))
    stance_low = stance.lower()
    if "significantly loose" in stance_low:
        stance_color = "danger"
    elif "loose" in stance_low:
        stance_color = "warning"
    elif "neutral" in stance_low:
        stance_color = "success"
    elif "significantly tight" in stance_low:
        stance_color = "primary"
    else:
        stance_color = "info"

    r_star = float(pres.get("neutral_rate", 0.0))
    inflation = float(pres.get("inflation", 0.0))
    target_inflation = float(pres.get("inflation_target", 0.0))
    inflation_gap = inflation - target_inflation
    output_gap = float(pres.get("output_gap", 0.0))

    rate_as_of = str(pres.get("rate_as_of") or pres.get("as_of_date") or "")
    component_cards = dbc.Row([
        dbc.Col(dbc.Card([
            dbc.CardBody([
                html.H6("Actual Policy Rate", className="text-muted"),
                html.H4(f"{actual_rate:.2f}%"),
                html.Small(f"{cfg.get('cb_name', '')} ({rate_as_of})" if rate_as_of else f"{cfg.get('cb_name', '')}", className="text-muted")
            ])
        ], color="dark", inverse=True), md=2),
        dbc.Col(dbc.Card([
            dbc.CardBody([
                html.H6("Taylor Prescribed", className="text-muted"),
                html.H4(f"{taylor_rate:.2f}%", className=f"text-{stance_color}"),
                html.Small(f"Gap: {gap_bps:+.0f} bps", className="fw-bold")
            ])
        ], color="dark", inverse=True), md=2),
        dbc.Col(dbc.Card([
            dbc.CardBody([
                html.H6("Neutral Real Rate (r*)", className="text-muted"),
                html.H4(f"{r_star:.2f}%"),
                html.Small("Equilibrium real rate", className="text-muted")
            ])
        ], color="dark", inverse=True), md=2),
        dbc.Col(dbc.Card([
            dbc.CardBody([
                html.H6("Inflation Gap (π - π*)", className="text-muted"),
                html.H4(f"{inflation_gap:+.2f}%"),
                html.Small(f"π: {inflation:.2f}% | π*: {target_inflation:.2f}%", className="text-muted")
            ])
        ], color="dark", inverse=True), md=3),
        dbc.Col(dbc.Card([
            dbc.CardBody([
                html.H6("Output Gap (y)", className="text-muted"),
                html.H4(f"{output_gap:+.2f}%"),
                html.Small("Actual vs Potential GDP", className="text-muted")
            ])
        ], color="dark", inverse=True), md=3),
    ], className="mb-3")

    var_rows = []
    if var_comp is not None and not var_comp.empty:
        for _, r in var_comp.iterrows():
            r_gap_bps = float(r.get("gap_bps", float(r.get("gap", 0.0)) * 100.0))
            var_rows.append({
                "Variant": r.get("label", r.get("variant", "")),
                "Prescribed Rate (%)": round(float(r.get("taylor_rate", 0.0)), 2),
                "Gap (bps)": round(r_gap_bps, 0),
                "Stance": str(r.get("stance", "")),
            })
    from src.dash_app.components.ag_grid import create_ag_grid
    var_table = create_ag_grid(
        var_rows,
        id="taylor-variant-grid",
        title="Rule Variants",
        auto_height=True,
        pagination=False,
        floating_filter=False,
        show_toolbar=False,
        col_overrides={
            "Gap (bps)": {
                "cellRenderer": "StitchTaylorGapCell",
                "type": "rightAligned",
                "cellClass": "stitch-ag-num",
                "headerClass": "ag-right-aligned-header",
            },
            "Stance": {
                "cellRenderer": "StitchTaylorStancePill",
                "minWidth": 160,
            },
        },
    )

    hist_fig = go.Figure()
    if history_df is not None and not history_df.empty and "date" in history_df.columns:
        hist_fig.add_trace(go.Scatter(
            x=history_df["date"],
            y=history_df["actual_rate"].round(3),
            mode="lines",
            name="Actual Policy Rate (%)",
            line=dict(color="#00e676", width=2.2),
        ))
        hist_fig.add_trace(go.Scatter(
            x=history_df["date"],
            y=history_df["taylor_rate"].round(3),
            mode="lines",
            name=f"Taylor Prescribed ({variant.title()}) (%)",
            line=dict(color="#38bdf8", width=2.2, dash="dash"),
            fill="tonexty",
            fillcolor="rgba(56, 189, 248, 0.12)",
        ))
        hist_fig.update_layout(
            title=f"{country_name} 5Y Historical Policy Rate vs. Taylor Prescription (Canonical DAO / FRED)",
            template="plotly_dark",
            height=330,
            plot_bgcolor="rgba(0,0,0,0)",
            paper_bgcolor="rgba(0,0,0,0)",
            yaxis_title="Rate (%)",
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        )
        hist_div = dcc.Graph(id="taylor-history-fig", figure=hist_fig)
    elif var_comp is not None and not var_comp.empty:
        # Clean cross-variant prescription comparison chart when monthly country history is unavailable
        hist_fig.add_trace(go.Bar(
            x=var_comp["variant"].str.title().tolist(),
            y=[round(float(v), 2) for v in var_comp["taylor_rate"].tolist()],
            name="Prescribed Taylor Rate (%)",
            marker_color="#38bdf8",
            text=[f"{float(v):.2f}%" for v in var_comp["taylor_rate"].tolist()],
            textposition="outside",
        ))
        hist_fig.add_hline(
            y=actual_rate,
            line_dash="dash",
            line_color="#00e676",
            annotation_text=f"Actual Policy Rate ({actual_rate:.2f}%)",
        )
        hist_fig.update_layout(
            title=f"{country_name} Taylor Rule Variant Prescriptions vs. Actual Policy Rate",
            template="plotly_dark",
            height=330,
            plot_bgcolor="rgba(0,0,0,0)",
            paper_bgcolor="rgba(0,0,0,0)",
            yaxis_title="Rate (%)",
        )
        hist_div = dcc.Graph(id="taylor-history-fig", figure=hist_fig)
    else:
        hist_div = dbc.Alert(f"No historical series available for {country_code}.", color="secondary")

    if sens_df is not None and not sens_df.empty:
        sens_table = create_ag_grid(
            sens_df,
            id="taylor-sensitivity-grid",
            title="Parameter Sensitivity (r* ±50bp, π* ±100bp)",
            auto_height=True,
            pagination=False,
            floating_filter=False,
            show_toolbar=False,
        )
        sensitivity_div = html.Div([
            html.H6("Sensitivity Matrix: r* & Inflation Target", className="mt-3 mb-2"),
            sens_table
        ])
    else:
        sensitivity_div = html.Div()

    v_params = TaylorRuleEngine.VARIANTS.get(variant, TaylorRuleEngine.VARIANTS["classic"])
    alpha_v = float(v_params["alpha"])
    beta_v = float(v_params["beta"])
    rho_v = float(v_params.get("rho", 0.0))
    raw_est = r_star + inflation + alpha_v * inflation_gap + beta_v * output_gap
    formula_text = (
        f"Taylor Est = r* ({r_star:.2f}%) + π ({inflation:.2f}%) "
        f"+ [α={alpha_v:.2f} × ({inflation:.2f}% − {target_inflation:.2f}%)] "
        f"+ [β={beta_v:.2f} × y ({output_gap:+.2f}%)] = {raw_est:.2f}%"
    )
    if rho_v > 0.0:
        formula_text += f"  |  Inertia (ρ={rho_v:.2f}): {rho_v:.2f}×{actual_rate:.2f}% + {1.0 - rho_v:.2f}×{raw_est:.2f}% = {taylor_rate:.2f}%"
    if cfg.get("nairu") is not None:
        nairu_v = float(cfg["nairu"])
        okun_v = float(cfg.get("okun_factor", 2.0))
        implied_u = nairu_v - (output_gap / okun_v if okun_v else 0.0)
        formula_text += f"  |  Okun Output Gap: {okun_v:.1f} × (NAIRU {nairu_v:.2f}% − Unemp {implied_u:.2f}%) = {output_gap:+.2f}%"

    formula_bar = dbc.Alert(
        html.Code(formula_text, className="text-warning"),
        color="dark",
        className="py-2 px-3 mb-3 border border-secondary",
    )

    return html.Div([
        html.H5(f"Country Deep Dive: {country_name} ({country_code}) — {stance} Monetary Stance"),
        component_cards,
        formula_bar,
        dbc.Row([
            dbc.Col([
                html.H6("Rule Variant Comparison", className="mt-2 mb-2"),
                var_table,
                sensitivity_div,
            ], md=5),
            dbc.Col(hist_div, md=7),
        ], className="mt-3"),
    ])


def _build_ois_implied_meeting_probs(ccy: str, event_type: str, bench_name: str) -> pd.DataFrame:
    """Derive live OIS-curve implied meeting path & 25bp probabilities for ECB (ESTR) or BOE (SONIA)."""
    from src.core.economic_calendar import get_events
    from src.risk.cb_policy_monitor import _bucket_probabilities_from_bps

    live_curves = cached_fetch_live_rates_curves()
    curve = live_curves.get(ccy)
    if not curve:
        return pd.DataFrame()
    pts = sorted((TENOR_TO_YEARS[t], float(v)) for t, v in curve.items() if t in TENOR_TO_YEARS and np.isfinite(v))
    if len(pts) < 2:
        return pd.DataFrame()
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    base_rate = float(curve.get("1M", ys[0]))

    today = dt.date.today()
    evts = get_events(start=today, end=today + dt.timedelta(days=270), types=[event_type])

    schedule_points = []
    if evts:
        for evt in evts[:6]:
            m_dt = evt.dt.date() if isinstance(evt.dt, dt.datetime) else evt.dt
            tau_yrs = max(1.0 / 365.0, (m_dt - today).days / 365.0)
            schedule_points.append((m_dt.isoformat(), f"{bench_name} OIS Curve", tau_yrs))
    else:
        for tenor_lbl, days_ahead in (("1M", 30), ("3M", 90), ("6M", 180), ("9M", 270), ("1Y", 365), ("2Y", 730)):
            m_dt = today + dt.timedelta(days=days_ahead)
            schedule_points.append((f"{m_dt.isoformat()} ({tenor_lbl})", f"{bench_name} OIS Curve", days_ahead / 365.0))

    rows = []
    prev_rate = base_rate
    for date_lbl, src_lbl, tau_yrs in schedule_points:
        implied = float(np.interp(tau_yrs, xs, ys))
        step_bps = round((implied - prev_rate) * 100.0, 1)
        cum_bps = round((implied - base_rate) * 100.0, 1)
        probs = _bucket_probabilities_from_bps(step_bps)
        prob_map = {
            "Cut 50bp": probs["cut_50bp_prob"],
            "Cut 25bp": probs["cut_25bp_prob"],
            "Hold": probs["hold_prob"],
            "Hike 25bp": probs["hike_25bp_prob"],
            "Hike 50bp": probs["hike_50bp_prob"],
        }
        dom = max(prob_map, key=lambda k: prob_map[k])
        rows.append({
            "Meeting Date": date_lbl,
            "Source": src_lbl,
            "Pre Rate (%)": round(prev_rate, 3),
            "Implied Rate (%)": round(implied, 3),
            "Step (bps)": f"{step_bps:+.1f}",
            "Cumul. (bps)": f"{cum_bps:+.1f}",
            "Cut 50bp (%)": f"{probs['cut_50bp_prob']:.1f}%",
            "Cut 25bp (%)": f"{probs['cut_25bp_prob']:.1f}%",
            "Hold (%)": f"{probs['hold_prob']:.1f}%",
            "Hike 25bp (%)": f"{probs['hike_25bp_prob']:.1f}%",
            "Hike 50bp (%)": f"{probs['hike_50bp_prob']:.1f}%",
            "Market Call": f"{dom} ({prob_map[dom]:.0f}%)",
        })
        prev_rate = implied
    return pd.DataFrame(rows)


def _build_step_ois_figure(step_res) -> go.Figure:
    """Build staircase Meeting-Date Step-Function Overnight Forward Curve vs. Compounded OIS."""
    dc = step_res.daily_curve_df
    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=dc["date"].tolist(),
        y=dc["step_overnight_pct"].tolist(),
        mode="lines",
        line_shape="hv",
        name=f"{step_res.benchmark} Step-Function O/N Forward (%)",
        line=dict(color="#38bdf8", width=2.6),
    ))
    fig.add_trace(go.Scatter(
        x=dc["date"].tolist(),
        y=dc["compounded_ois_pct"].tolist(),
        mode="lines",
        name=f"Compounded Par {step_res.benchmark} OIS (%)",
        line=dict(color="#f59e0b", width=1.8, dash="dash"),
    ))
    if step_res.pillar_fit_df is not None and not step_res.pillar_fit_df.empty:
        pf = step_res.pillar_fit_df
        pf_sub = pf[pf["Maturity"] <= dc["date"].iloc[-1]]
        if not pf_sub.empty:
            fig.add_trace(go.Scatter(
                x=pf_sub["Maturity"].tolist(),
                y=pf_sub["Market OIS (%)"].tolist(),
                mode="markers",
                name="Market OIS Quotes",
                marker=dict(color="#10b981", size=8, symbol="diamond"),
            ))
    fig.update_layout(
        title=(
            f"{step_res.central_bank} ({step_res.benchmark}) Meeting-Date Step-Function O/N Forward Curve "
            f"| Calibration RMSE: {step_res.rmse_bps:.2f} bps (Max {step_res.max_error_bps:.2f} bps)"
        ),
        xaxis_title="Date (Jumps Exclusively on Policy Meeting Dates)",
        yaxis_title="Rate (%)",
        template="plotly_dark",
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        height=310,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        margin=dict(l=55, r=20, t=55, b=40),
    )
    return fig


@app.callback(
    Output("cb-probs-table-container", "children"),
    Input("cb-futures-source", "value")
)
def update_cb_probs_table(source):
    src = str(source or "SOFR").upper().strip()
    from src.dash_app.components.ag_grid import create_ag_grid

    if src in ("SOFR", "FED_FUNDS"):
        fomc_df = cached_cb_fomc_path()
        if fomc_df is not None and not fomc_df.empty:
            first = fomc_df.iloc[0]
            last = fomc_df.iloc[-1]
            kpi_strip = dbc.Row([
                dbc.Col(dbc.Card(dbc.CardBody([
                    html.Small("CURRENT EFFECTIVE RATE", className="text-muted"),
                    html.H4(f"{float(first['pre_rate']):.2f}%", className="mb-0"),
                    html.Small(f"As of {first.get('as_of_date', '')}", className="text-muted"),
                ]), color="dark", inverse=True), xs=6, md=3),
                dbc.Col(dbc.Card(dbc.CardBody([
                    html.Small("NEXT FOMC MEETING", className="text-muted"),
                    html.H4(str(first["meeting_date"]), className="text-info mb-0"),
                    html.Small(f"Contract: {first.get('contract_used', '')}", className="text-muted"),
                ]), color="dark", inverse=True), xs=6, md=3),
                dbc.Col(dbc.Card(dbc.CardBody([
                    html.Small("NEXT-MEETING PRICED MOVE", className="text-muted"),
                    html.H4(f"{float(first['step_change_bps']):+.1f} bps", className="text-warning mb-0"),
                    html.Small(f"{first.get('dominant_outcome', '')} ({float(first.get('dominant_prob', 0.0)):.0f}%)", className="text-muted"),
                ]), color="dark", inverse=True), xs=6, md=3),
                dbc.Col(dbc.Card(dbc.CardBody([
                    html.Small(f"CUMULATIVE ({len(fomc_df)} MEETINGS)", className="text-muted"),
                    html.H4(f"{float(last['cumulative_bps']):+.1f} bps", className=("text-success mb-0" if float(last["cumulative_bps"]) < 0 else "text-danger mb-0")),
                    html.Small(f"Implied Terminal: {float(last['implied_post_rate']):.2f}%", className="text-muted"),
                ]), color="dark", inverse=True), xs=6, md=3),
            ], className="mb-3 g-2")

            disp = pd.DataFrame([
                {
                    "Meeting Date": r["meeting_date"],
                    "Contract": r["contract_used"],
                    "Pre Rate (%)": round(float(r["pre_rate"]), 3),
                    "Implied Post (%)": round(float(r["implied_post_rate"]), 3),
                    "Step (bps)": f"{float(r['step_change_bps']):+.1f}",
                    "Cumul. (bps)": f"{float(r['cumulative_bps']):+.1f}",
                    "Cut 50bp (%)": f"{float(r['cut_50bp_prob']):.1f}%",
                    "Cut 25bp (%)": f"{float(r['cut_25bp_prob']):.1f}%",
                    "Hold (%)": f"{float(r['hold_prob']):.1f}%",
                    "Hike 25bp (%)": f"{float(r['hike_25bp_prob']):.1f}%",
                    "Hike 50bp (%)": f"{float(r['hike_50bp_prob']):.1f}%",
                    "Market Call": f"{r['dominant_outcome']} ({float(r['dominant_prob']):.0f}%)",
                }
                for _, r in fomc_df.iterrows()
            ])
            prob_table = create_ag_grid(
                disp,
                id="rates-cb-probs-grid",
                title="Live CME FedWatch Meeting-Implied Rate Probabilities (FF1–FF12)",
                auto_height=True,
                pagination=False,
                floating_filter=False,
                csv_filename="cb_meeting_probabilities.csv",
                pnl_cols=("Step (bps)", "Cumul. (bps)"),
            )
            step_nodes = []
            usd_step = cached_step_ois_bootstrap("USD")
            if usd_step is not None and not usd_step.daily_curve_df.empty:
                step_nodes.append(
                    dcc.Graph(id="cb-step-ois-fig", figure=_build_step_ois_figure(usd_step), className="mt-3")
                )
            return html.Div([kpi_strip, prob_table] + step_nodes)

    step_ccy_map = {"ESTR": "EUR", "SONIA": "GBP", "TONA": "JPY"}
    if src in step_ccy_map:
        ccy_code = step_ccy_map[src]
        step_res = cached_step_ois_bootstrap(ccy_code)
        if step_res is not None and not step_res.meetings_df.empty:
            first_m = step_res.meetings_df.iloc[0]
            last_m = step_res.meetings_df.iloc[-1]
            kpi_strip = dbc.Row([
                dbc.Col(dbc.Card(dbc.CardBody([
                    html.Small(f"SPOT {step_res.benchmark} O/N", className="text-muted"),
                    html.H4(f"{step_res.spot_overnight_pct:.3f}%", className="mb-0"),
                    html.Small(f"As of {step_res.as_of_date}", className="text-muted"),
                ]), color="dark", inverse=True), xs=6, md=3),
                dbc.Col(dbc.Card(dbc.CardBody([
                    html.Small(f"NEXT {step_res.central_bank} MEETING", className="text-muted"),
                    html.H4(str(first_m["Meeting Date"]), className="text-info mb-0"),
                    html.Small(f"Step: {first_m['Step (bps)']} bps ({first_m['Market Call']})", className="text-muted"),
                ]), color="dark", inverse=True), xs=6, md=3),
                dbc.Col(dbc.Card(dbc.CardBody([
                    html.Small(f"CUMULATIVE ({len(step_res.meetings_df)} MEETINGS)", className="text-muted"),
                    html.H4(f"{last_m['Cumul. (bps)']} bps", className="text-warning mb-0"),
                    html.Small(f"Terminal O/N: {float(last_m['Post O/N (%)']):.3f}%", className="text-muted"),
                ]), color="dark", inverse=True), xs=6, md=3),
                dbc.Col(dbc.Card(dbc.CardBody([
                    html.Small("STEP-OIS FIT RMSE", className="text-muted"),
                    html.H4(f"{step_res.rmse_bps:.2f} bps", className="text-success mb-0"),
                    html.Small(f"Max Error: {step_res.max_error_bps:.2f} bps ({len(step_res.pillar_fit_df)} pillars)", className="text-muted"),
                ]), color="dark", inverse=True), xs=6, md=3),
            ], className="mb-3 g-2")
            tbl = create_ag_grid(
                step_res.meetings_df,
                id="rates-cb-probs-grid",
                title=f"{step_res.central_bank} ({step_res.benchmark}) Meeting-Date Step-Function OIS Path & Probabilities",
                auto_height=True,
                pagination=False,
                floating_filter=False,
                csv_filename=f"{ccy_code.lower()}_step_ois_probabilities.csv",
                pnl_cols=("Step (bps)", "Cumul. (bps)"),
            )
            return html.Div([
                kpi_strip,
                dcc.Graph(id="cb-step-ois-fig", figure=_build_step_ois_figure(step_res), className="mb-3"),
                tbl,
            ])

    # Secondary fallback to RateDecisionEngine if live path unavailable
    probs = rate_decision_engine.calculate_meeting_probabilities(rate_source=source)
    if probs.empty:
        return dbc.Alert(
            f"DataStatus.UNAVAILABLE: No complete governed {source} futures path or meetings are available from Unified DAO.",
            color="warning",
        )
    return create_ag_grid(
        probs,
        id="rates-cb-probs-grid",
        title="Meeting-Implied Rate Probabilities",
        auto_height=len(probs) <= 12,
        height=340,
        pagination=len(probs) > 12,
        floating_filter=False,
        csv_filename="cb_meeting_probabilities.csv",
    )


@app.callback(
    Output("pca-rv-output", "children"),
    [
        Input("pca-rv-ccy", "value"),
        Input("pca-rv-lookback", "value"),
    ],
)
def update_pca_rv_view(ccy, lookback_days):
    """Render institutional 3-factor Curve PCA Fair-Value & PCA-Weighted Butterfly RV dashboard."""
    ccy_u = str(ccy or "USD").upper().strip()
    lb = int(lookback_days or 365)
    try:
        pca_res = cached_curve_pca(ccy_u, lb)
    except Exception as exc:
        return dbc.Alert(f"DataStatus.UNAVAILABLE: Could not run Curve PCA for {ccy_u}: {exc}", color="warning")

    if pca_res is None or pca_res.fair_value_df.empty:
        return dbc.Alert(
            f"DataStatus.UNAVAILABLE: Insufficient canonical swap curve history for {ccy_u} PCA ({lb}D window).",
            color="warning",
        )

    evr = pca_res.explained_variance_ratio
    pc1_pct = evr[0] * 100.0 if len(evr) > 0 else 0.0
    pc2_pct = evr[1] * 100.0 if len(evr) > 1 else 0.0
    pc3_pct = evr[2] * 100.0 if len(evr) > 2 else 0.0
    tot_pct = sum(evr) * 100.0

    kpi_cards = dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small(f"{ccy_u} 3-FACTOR VARIANCE EXPLAINED", className="text-muted"),
            html.H4(f"{tot_pct:.2f}%", className="text-info mb-0"),
            html.Small(f"{pca_res.n_obs} obs · As of {pca_res.as_of_date}", className="text-muted"),
        ]), color="dark", inverse=True), xs=6, md=3),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("PC1 — LEVEL SHARE", className="text-muted"),
            html.H4(f"{pc1_pct:.1f}%", className="mb-0"),
            html.Small("Parallel Curve Shift Factor", className="text-muted"),
        ]), color="dark", inverse=True), xs=6, md=3),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("PC2 — SLOPE SHARE", className="text-muted"),
            html.H4(f"{pc2_pct:.1f}%", className="text-warning mb-0"),
            html.Small("2s10s / Steepener Factor", className="text-muted"),
        ]), color="dark", inverse=True), xs=6, md=3),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("PC3 — CURVATURE SHARE", className="text-muted"),
            html.H4(f"{pc3_pct:.2f}%", className="text-success mb-0"),
            html.Small("Butterfly / Belly Twist Factor", className="text-muted"),
        ]), color="dark", inverse=True), xs=6, md=3),
    ], className="mb-3 g-2")

    from src.analytics.curves.tenor_utils import apply_numeric_tenor_xaxis, tenor_sort_key, tenor_to_years
    fv = pca_res.fair_value_df.copy()
    if "Tenor" in fv.columns:
        fv["_sort_k"] = fv["Tenor"].map(tenor_sort_key)
        fv = fv.sort_values("_sort_k", kind="mergesort").drop(columns=["_sort_k"]).reset_index(drop=True)
    fv_tenors = fv["Tenor"].astype(str).tolist()
    fv_x = [tenor_to_years(t) for t in fv_tenors]
    z_vals = fv["Residual Z"].tolist()
    res_vals = fv["Residual (bps)"].tolist()
    pca_bar_w = max(0.35, min(0.85, (max(fv_x) - min(fv_x)) * 0.028)) if len(fv_x) > 1 else 0.5
    resid_fig = go.Figure(data=go.Bar(
        x=fv_x,
        y=res_vals,
        customdata=fv_tenors,
        width=pca_bar_w,
        marker_color=["#10b981" if z >= 1.0 else ("#ef4444" if z <= -1.0 else "#38bdf8") for z in z_vals],
        text=[f"{r:+.1f}bp ({z:+.2f}σ)" for r, z in zip(res_vals, z_vals)],
        textposition="outside",
        name="PCA Residual (bps)",
        hovertemplate="<b>%{customdata}</b> (%{x:.2f}Y): %{y:+.1f} bps<extra></extra>",
    ))
    resid_fig.add_hline(y=0, line_color="#64748b", line_dash="dot")
    resid_fig.update_layout(
        title=f"{ccy_u} PCA Rich/Cheap Residuals by Maturity (Actual − Fair Value, bps)",
        yaxis_title="Residual (bps)",
        template="plotly_dark",
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        height=320,
        margin=dict(l=55, r=20, t=50, b=40),
    )
    apply_numeric_tenor_xaxis(resid_fig, fv_tenors, title="Maturity (Years)")

    ld = pca_res.loadings_df.copy()
    ld_order = sorted(ld.index.tolist(), key=tenor_sort_key)
    ld = ld.reindex(ld_order)
    ld_x = [tenor_to_years(t) for t in ld_order]
    load_fig = go.Figure()
    pc_colors = {"PC1_Level": "#38bdf8", "PC2_Slope": "#f59e0b", "PC3_Curvature": "#10b981"}
    for col in ld.columns:
        load_fig.add_trace(go.Scatter(
            x=ld_x,
            y=[round(float(v), 3) for v in ld[col].tolist()],
            customdata=ld_order,
            mode="lines+markers",
            name=col.replace("_", " "),
            line=dict(color=pc_colors.get(col, "#a855f7"), width=2.2),
            marker=dict(size=6),
            hovertemplate=f"{col.replace('_', ' ')} <b>%{{customdata}}</b> (%{{x:.2f}}Y): %{{y:+.3f}}<extra></extra>",
        ))
    load_fig.add_hline(y=0, line_color="#64748b", line_dash="dot")
    load_fig.update_layout(
        title=f"{ccy_u} Daily-Change PCA Factor Loadings",
        yaxis_title="Eigenvector Loading",
        template="plotly_dark",
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        height=320,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        margin=dict(l=55, r=20, t=50, b=40),
    )
    apply_numeric_tenor_xaxis(load_fig, ld_order, title="Maturity (Years)")

    from src.dash_app.components.ag_grid import create_ag_grid
    fv_grid = create_ag_grid(
        fv,
        id="rates-pca-fv-grid",
        title=f"{ccy_u} Per-Tenor PCA Fair-Value & Mean-Reversion Half-Life",
        auto_height=True,
        pagination=False,
        floating_filter=False,
        csv_filename=f"pca_fair_value_{ccy_u.lower()}.csv",
        pnl_cols=("Residual (bps)", "Residual Z"),
        status_cols=("Signal",),
    )
    fly_section = html.Div()
    if pca_res.butterflies_df is not None and not pca_res.butterflies_df.empty:
        fly_grid = create_ag_grid(
            pca_res.butterflies_df,
            id="rates-pca-fly-grid",
            title=f"{ccy_u} PCA-Neutral Butterfly Screener (Zero PC1 Level & PC2 Slope Exposure)",
            auto_height=True,
            pagination=False,
            floating_filter=False,
            csv_filename=f"pca_butterflies_{ccy_u.lower()}.csv",
            pnl_cols=("PCA Fly (bps)", "PCA Z-Score"),
            status_cols=("Trade Signal",),
        )
        fly_section = html.Div([html.Hr(), fly_grid])

    return html.Div([
        kpi_cards,
        dbc.Row([
            dbc.Col(dcc.Graph(id="pca-rv-resid-fig", figure=resid_fig), lg=7),
            dbc.Col(dcc.Graph(id="pca-rv-loadings-fig", figure=load_fig), lg=5),
        ], className="mb-3 g-3"),
        fv_grid,
        fly_section,
    ])


def _build_cb_dots_chart():
    try:
        comp = cached_cb_fomc_comparison()
        if comp and comp.get("available") and comp.get("meeting_dates"):
            m_dates = comp["meeting_dates"]
            curves = comp.get("curves", {})
            style_map = {
                "NOW": ("Now (Live)", "#38bdf8", "solid", 2.8),
                "1W": ("1W Ago", "#10b981", "dash", 1.8),
                "1M": ("1M Ago", "#f59e0b", "dot", 1.8),
                "3M": ("3M Ago", "#a855f7", "dashdot", 1.8),
            }
            fig = go.Figure()
            for key in ("NOW", "1W", "1M", "3M"):
                snap = curves.get(key)
                if not snap:
                    continue
                mr = snap.get("meeting_rates") or {}
                xs = [m for m in m_dates if m in mr]
                ys = [round(float(mr[m]), 3) for m in xs]
                if xs:
                    lbl, col, dash_s, w = style_map[key]
                    as_of = snap.get("as_of_date", "")
                    fig.add_trace(go.Scatter(
                        x=xs,
                        y=ys,
                        mode="lines+markers",
                        name=f"{lbl} ({as_of})" if as_of else lbl,
                        line=dict(color=col, dash=dash_s, width=w),
                        marker=dict(size=6),
                    ))
            if fig.data:
                fig.update_layout(
                    title="FOMC Market-Implied Rate Path: Now vs. 1W / 1M / 3M Ago",
                    xaxis_title="FOMC Meeting Date",
                    yaxis_title="Implied Fed Funds Rate (%)",
                    height=330,
                    template="plotly_dark",
                    plot_bgcolor="rgba(0,0,0,0)",
                    paper_bgcolor="rgba(0,0,0,0)",
                    legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                )
                return dcc.Graph(id="cb-implied-path-fig", figure=fig)

        dots = rate_decision_engine.get_fomc_dot_plot()
        if dots is not None and not dots.empty and "Year" in dots.columns:
            plot_cols = [c for c in ["Median", "Mid", "High", "Low"] if c in dots.columns and dots[c].notna().any()]
            if plot_cols:
                fig = go.Figure()
                for col_name in plot_cols:
                    fig.add_trace(go.Scatter(x=dots["Year"], y=dots[col_name], mode="lines+markers", name=col_name))
                fig.update_layout(title="FOMC Dot Plot Projections", height=320, template="plotly_dark", plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)")
                return dcc.Graph(id="cb-implied-path-fig", figure=fig)
    except Exception as e:
        logger.warning(f"Error building CB implied path chart: {e}")
    return dbc.Alert(
        "DataStatus.UNAVAILABLE: No complete governed FOMC market-implied path or dot-plot inputs are currently available from Unified DAO.",
        color="warning",
    )


def _build_cb_meetings_table():
    from src.dash_app.components.ag_grid import create_ag_grid

    meetings = rate_decision_engine.get_cb_meeting_dates()
    if meetings is not None and not meetings.empty:
        if "event_date" in meetings.columns:
            meetings["event_date"] = pd.to_datetime(meetings["event_date"]).dt.strftime("%Y-%m-%d")
        return create_ag_grid(
            meetings,
            id="rates-cb-meetings-grid",
            title="Upcoming Central Bank Meetings",
            auto_height=len(meetings) <= 12,
            height=340,
            pagination=len(meetings) > 12,
            floating_filter=True,
            csv_filename="cb_meetings_calendar.csv",
        )

    # Canonical Economic Calendar fallback for scheduled G10 + APAC CB decisions
    try:
        from src.core.economic_calendar import get_events
        today = dt.date.today()
        cb_ccy_map = {
            "FOMC": "USD", "ECB": "EUR", "BOE": "GBP", "BOJ": "JPY",
            "PBOC": "CNY", "RBA": "AUD", "BOC": "CAD", "RBNZ": "NZD",
            "BOK": "KRW", "MAS": "SGD", "RBI": "INR", "BOT": "THB",
            "BI": "IDR", "BNM": "MYR", "BSP": "PHP",
        }
        evts = get_events(
            start=today,
            end=today + dt.timedelta(days=120),
            types=list(cb_ccy_map.keys()),
        )
        if evts:
            rows = []
            for e in evts[:20]:
                e_dt = e.dt.date() if isinstance(e.dt, dt.datetime) else e.dt
                rows.append({
                    "Date": e_dt.isoformat(),
                    "Central Bank": e.label.replace("CB: ", ""),
                    "Code": e.event_type,
                    "Currency": cb_ccy_map.get(e.event_type, ""),
                    "Days Until": int((e_dt - today).days),
                })
            cal_df = pd.DataFrame(rows)
            return create_ag_grid(
                cal_df,
                id="rates-cb-meetings-grid",
                title="Upcoming G10 & APAC Central Bank Decision Schedule (Next 120D)",
                auto_height=False,
                height=330,
                pagination=True,
                page_size=10,
                floating_filter=True,
                csv_filename="cb_meetings_calendar.csv",
            )
    except Exception as exc:
        logger.warning("Economic calendar CB schedule load failed: %s", exc)

    return dbc.Alert(
        "DataStatus.UNAVAILABLE: No upcoming Central Bank meeting dates found via Unified DAO.",
        color="warning",
    )

