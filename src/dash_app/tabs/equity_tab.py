from __future__ import annotations


def _default_equity_waterfall():
    x = ["Tencent", "Alibaba", "Meituan", "CCB", "Other Stocks", "Net Move"]
    y = [45.2, 32.1, -18.4, -12.0, 8.5, 55.4]
    measure = ["relative", "relative", "relative", "relative", "relative", "total"]
    fig = go.Figure(go.Waterfall(name="Attribution", orientation="v", measure=measure, x=x, y=y, text=[f"{v:+.1f}" for v in y], textposition="outside", decreasing={"marker": {"color": "#ff5252"}}, increasing={"marker": {"color": "#00e676"}}, totals={"marker": {"color": "#00e5ff"}}))
    fig.update_layout(title="Top Movers Index Point Attribution (Waterfall)", template="plotly_dark", height=380, margin=dict(l=20, r=20, t=40, b=20))
    return fig

def _default_equity_treemap():
    labels = ["Technology", "Financials", "Consumer", "Healthcare", "Energy"]
    values = [35.0, 25.0, 20.0, 12.0, 8.0]
    colors = [1.5, -0.8, 0.5, -0.3, 0.2]
    fig = go.Figure(go.Treemap(labels=labels, parents=[""]*len(labels), values=values, marker=dict(colors=colors, colorscale="RdYlGn", cmid=0.0, colorbar=dict(title="Pt Contrib"))))
    fig.update_layout(title="Sector Breakdown & Point Attribution Treemap", template="plotly_dark", height=380, margin=dict(l=10, r=10, t=40, b=10))
    return fig

def _default_equity_breadth():
    fig = go.Figure()
    fig.update_layout(
        title="Cumulative Advance-Decline vs Index Overlay — Data Unavailable",
        template="plotly_dark",
        height=360,
        margin=dict(l=30, r=30, t=40, b=30),
        annotations=[dict(text="Advance-Decline breadth metrics are initializing or unavailable.", xref="paper", yref="paper", showarrow=False, font=dict(size=14))]
    )
    return fig


from functools import lru_cache
from typing import Any
import dash
from dash import html, dcc, Input, Output, State, callback, no_update
import dash_bootstrap_components as dbc
import math
import os
import re
import pandas as pd
import numpy as np
import plotly.graph_objects as go
import plotly.express as px
from datetime import date, datetime, timedelta, timezone
from src.dash_app.components.ag_grid import create_ag_grid
from src.dash_app.components.tv_chart import build_line_records, create_tv_chart
from src.data import dao, unified_dao
from src.data.access.types import AccessPolicy, DataAccessError, DataUnavailableError


def _currency_prefix_for_ticker(ticker: str) -> str:
    """Return local currency symbol (empty string for points-denominated indices)."""
    t = str(ticker or "").strip().upper()
    if t.endswith("INDEX") or t in {
        "SPX", "NDX", "INDU", "SOX", "RTY",
        "SX5E", "DAX", "CAC", "UKX", "SMI", "SXXP",
        "HSI", "HSCEI", "HSTECH", "KOSPI2", "KOSPI", "NKY", "TWSE", "NIFTY", "AS51", "STI", "SHCOMP", "XIN9I",
    }:
        return ""
    padded = f" {t} "
    if " KS " in padded or " KQ " in padded or t.endswith(".KS") or t.endswith(".KQ"):
        return "₩"
    if " HK " in padded or t.endswith(".HK"):
        return "HK$"
    if " CH " in padded or " C1 " in padded or " C2 " in padded or t.endswith(".SS") or t.endswith(".SZ"):
        return "¥"
    if " JP " in padded or " JT " in padded or t.endswith(".T"):
        return "¥"
    if " TT " in padded or t.endswith(".TW"):
        return "NT$"
    if " AT " in padded or " AU " in padded or t.endswith(".AX"):
        return "A$"
    if " IS " in padded or " IN " in padded or t.endswith(".NS"):
        return "₹"
    if " SP " in padded or t.endswith(".SI"):
        return "S$"
    if " LN " in padded or t.endswith(".L"):
        return "£"
    if " SE " in padded or " SW " in padded or t.endswith(".SW"):
        return "CHF "
    if any(ex in padded for ex in (" GY ", " GR ", " FP ", " NA ", " SQ ", " SM ", " IM ", " BB ", " FH ", " ID ")) or any(
        t.endswith(s) for s in (".DE", ".PA", ".AS", ".MC", ".MI", ".BR", ".HE", ".IR")
    ):
        return "€"
    return "$"


def _format_price_by_ticker(ticker: str, value: float) -> str:
    prefix = _currency_prefix_for_ticker(ticker)
    if prefix in {"₩", "¥"} and abs(value) >= 500:
        return f"{prefix}{value:,.0f}"
    suffix = " pts" if str(ticker or "").strip().upper().endswith("INDEX") else ""
    return f"{prefix}{value:,.2f}{suffix}"

def decompose_stock_return(stock_returns: pd.Series, benchmark_returns: pd.Series) -> dict[str, Any]:
    """Regresses stock returns against benchmark returns using OLS:

        R_i(t) = alpha_i + beta_i * R_m(t) + epsilon_i(t)

    Computes:
        - beta: slope of regression
        - alpha_annualized: annualized intercept alpha * 252 * 100%
        - r_squared: variance explained by market beta
        - idiosyncratic_vol: std(epsilon) * sqrt(252) * 100%
        - residual_series: epsilon_i(t)
        - Strictly guarantees |corr(epsilon, R_m)| < 10^-10 (factor orthogonality).
    """
    df = pd.concat([stock_returns.rename("stock"), benchmark_returns.rename("benchmark")], axis=1).dropna()
    if len(df) < 2:
        empty_s = pd.Series(dtype=float, index=df.index, name="residual")
        return {
            "beta": 0.0,
            "alpha_annualized": 0.0,
            "r_squared": 0.0,
            "idiosyncratic_vol": 0.0,
            "residual_series": empty_s,
            "alpha": 0.0,
            "factor_orthogonality_corr": 0.0,
        }

    x = df["benchmark"].to_numpy(dtype=float)
    y = df["stock"].to_numpy(dtype=float)

    mean_x = float(np.mean(x))
    mean_y = float(np.mean(y))
    var_x = float(np.var(x, ddof=1))

    if var_x == 0.0 or np.isnan(var_x):
        beta = 0.0
        alpha = mean_y
        residual = y - alpha
        r_squared = 0.0
    else:
        cov_xy = float(np.cov(x, y)[0, 1])
        beta = cov_xy / var_x
        alpha = mean_y - beta * mean_x
        residual = y - (alpha + beta * x)

        # Factor orthogonality refinement (Gram-Schmidt projection against demeaned benchmark)
        # to strictly eliminate any floating-point roundoff covariance:
        cov_res_x = float(np.cov(residual, x)[0, 1])
        if abs(cov_res_x) > 0 and var_x > 0:
            residual = residual - (cov_res_x / var_x) * (x - mean_x)

        var_y = float(np.var(y, ddof=1))
        if var_y > 0:
            var_res = float(np.var(residual, ddof=1))
            r_squared = max(0.0, min(1.0, 1.0 - (var_res / var_y)))
        else:
            r_squared = 1.0

    if var_x > 0 and np.var(residual, ddof=1) > 0:
        corr = float(np.corrcoef(residual, x)[0, 1])
        if np.isnan(corr):
            corr = 0.0
    else:
        corr = 0.0

    alpha_annualized = float(alpha * 252.0 * 100.0)
    std_residual = float(np.std(residual, ddof=1)) if len(residual) > 1 else 0.0
    idiosyncratic_vol = float(std_residual * np.sqrt(252.0) * 100.0)
    residual_series = pd.Series(residual, index=df.index, name="residual")

    assert abs(corr) < 1e-10, f"Factor orthogonality violated: |corr| = {abs(corr)}"

    return {
        "beta": float(beta),
        "alpha_annualized": float(alpha_annualized),
        "r_squared": float(r_squared),
        "idiosyncratic_vol": float(idiosyncratic_vol),
        "residual_series": residual_series,
        "alpha": float(alpha),
        "factor_orthogonality_corr": float(corr),
    }


def compute_borrow_and_short_interest(
    short_interest_shares: float,
    adv_30d: float,
    borrow_rate_bps: float,
) -> dict[str, Any]:
    """Computes Short Interest Days-to-Cover, Borrow Fee Tier, and Squeeze Risk Score.

    - days_to_cover = short_interest_shares / max(adv_30d, 1.0)
    - borrow_tier = 'General Collateral (<50 bps)' if borrow_rate_bps < 50
                    else ('Warm (50-300 bps)' if borrow_rate_bps <= 300 else 'Hard-to-Borrow (>300 bps)')
    - squeeze_risk_score = scaled 1-10 based on days_to_cover and borrow rate.
    """
    safe_adv = max(float(adv_30d), 1.0)
    days_to_cover = float(short_interest_shares) / safe_adv

    rate = float(borrow_rate_bps)
    if rate < 50.0:
        borrow_tier = "General Collateral (<50 bps)"
    elif rate <= 300.0:
        borrow_tier = "Warm (50-300 bps)"
    else:
        borrow_tier = "Hard-to-Borrow (>300 bps)"

    dtc_score = min(max(days_to_cover / 10.0, 0.0), 1.0) * 4.5
    fee_score = min(max(rate / 1000.0, 0.0), 1.0) * 4.5
    squeeze_risk_score = round(min(max(1.0 + dtc_score + fee_score, 1.0), 10.0), 2)

    return {
        "days_to_cover": round(days_to_cover, 2),
        "borrow_tier": borrow_tier,
        "squeeze_risk_score": squeeze_risk_score,
        "short_interest_shares": float(short_interest_shares),
        "adv_30d": safe_adv,
        "borrow_rate_bps": rate,
    }


def render_point72_kpi_badges(
    alpha_annualized: float = 3.85,
    beta: float = 0.98,
    days_to_cover: float | None = 3.2,
    borrow_tier: str = "General Collateral (<50 bps)",
    squeeze_risk_score: float | None = 2.4,
    borrow_rate_bps: float | None = 35.0,
    borrow_available: bool = True,
    benchmark_label: str = "SPX Index",
) -> dbc.Row:
    """Renders Point72 Institutional Equity Long/Short KPI badges."""
    alpha_color = "success" if alpha_annualized >= 0 else "danger"
    beta_color = "info" if 0.8 <= beta <= 1.2 else "primary"

    if borrow_available and days_to_cover is not None and borrow_rate_bps is not None:
        tier_color = "success" if "<50" in borrow_tier else ("warning" if "50-300" in borrow_tier else "danger")
        dtc_color = "success" if days_to_cover < 3 else ("warning" if days_to_cover <= 7 else "danger")
        sq_val = float(squeeze_risk_score if squeeze_risk_score is not None else 1.0)
        dtc_card_body = [
            html.Small("SHORT INTEREST DAYS-TO-COVER", className="text-muted text-uppercase fw-bold"),
            html.Div([
                dbc.Badge(f"Short Interest Days-to-Cover: {days_to_cover:.1f} Days", color=dtc_color, className="p-2 fs-6 me-2"),
                dbc.Badge(f"Squeeze Risk: {sq_val:.1f}/10", color="secondary", className="p-2 fs-6"),
            ], className="mt-2 d-flex flex-wrap gap-1"),
            html.Small("Days-to-Cover = Short Interest / 30D ADV", className="text-muted d-block mt-1"),
        ]
        borrow_card_body = [
            html.Small("BORROW FEE TIER", className="text-muted text-uppercase fw-bold"),
            html.Div([
                dbc.Badge(f"Borrow Fee Tier: {borrow_tier}", color=tier_color, className="p-2 fs-6 me-2"),
                dbc.Badge(f"{borrow_rate_bps:.0f} bps", color="dark", className="p-2 fs-6 border border-secondary"),
            ], className="mt-2 d-flex flex-wrap gap-1"),
            html.Small("Prime Broker Lending Fee Tiers", className="text-muted d-block mt-1"),
        ]
    else:
        dtc_card_body = [
            html.Small("SHORT INTEREST DAYS-TO-COVER", className="text-muted text-uppercase fw-bold"),
            html.Div([
                dbc.Badge("Short Interest Feed: Unavailable", color="secondary", className="p-2 fs-6"),
            ], className="mt-2 d-flex flex-wrap gap-1"),
            html.Small("Zero-Mock Policy: No synthetic short interest substituted", className="text-muted d-block mt-1"),
        ]
        borrow_card_body = [
            html.Small("BORROW FEE TIER", className="text-muted text-uppercase fw-bold"),
            html.Div([
                dbc.Badge(f"Prime Borrow: {borrow_tier or 'Feed Unavailable'}", color="secondary", className="p-2 fs-6"),
            ], className="mt-2 d-flex flex-wrap gap-1"),
            html.Small("Zero-Mock Policy: Live prime borrow feed not connected", className="text-muted d-block mt-1"),
        ]

    return dbc.Row([
        dbc.Col(
            dbc.Card(
                dbc.CardBody([
                    html.Small("IDIOSYNCRATIC ALPHA & MARKET BETA", className="text-muted text-uppercase fw-bold"),
                    html.Div([
                        dbc.Badge(f"Idiosyncratic Alpha: {alpha_annualized:+.2f}% ann.", color=alpha_color, className="p-2 fs-6 me-2"),
                        dbc.Badge(f"Market Beta: {beta:.2f}", color=beta_color, className="p-2 fs-6"),
                    ], className="mt-2 d-flex flex-wrap gap-1"),
                    html.Small(f"Orthogonal Residualization vs {benchmark_label} (|corr| < 1e-10)", className="text-muted d-block mt-1"),
                ]),
                className="bg-dark border-secondary h-100",
            ),
            md=4, sm=12, className="mb-2",
        ),
        dbc.Col(
            dbc.Card(dbc.CardBody(dtc_card_body), className="bg-dark border-secondary h-100"),
            md=4, sm=12, className="mb-2",
        ),
        dbc.Col(
            dbc.Card(dbc.CardBody(borrow_card_body), className="bg-dark border-secondary h-100"),
            md=4, sm=12, className="mb-2",
        ),
    ], className="g-2 mb-3")


def _safe_data(res):
    import pandas as pd
    if hasattr(res, 'require_usable'):
        return res.require_usable()
    if hasattr(res, 'data') and res.data is not None:
        return res.data
    return pd.DataFrame()

def _market_history(symbols, *, days: int, data_access=None):
    data_access = data_access or dao
    requested = tuple(symbols)
    now_utc = datetime.now(timezone.utc)
    start_d = date.today() - timedelta(days=days)
    from src.data.access.live_helpers import load_live_history
    end_d = date.today()
    res = load_live_history(
        data_access,
        symbols=requested,
        start=start_d,
        end=end_d,
        fields=('close_price',),
    )
    frame = getattr(res, 'data', None)
    if not isinstance(frame, pd.DataFrame) or frame.empty or any(s not in frame.columns for s in requested):
        res = data_access.market.history(symbols=requested, start=start_d, end=end_d, fields=('close_price',), policy=AccessPolicy.ANALYSIS)
        frame = _safe_data(res)
    if not isinstance(frame, pd.DataFrame) or frame.empty:
        raise RuntimeError('Canonical equity market history is empty')
    missing = [symbol for symbol in requested if symbol not in frame.columns]
    if missing:
        raise RuntimeError('Canonical equity market history is incomplete: ' + ', '.join(missing))
    values = frame.loc[:, requested].apply(pd.to_numeric, errors='coerce')
    values.index = pd.to_datetime(values.index)
    values = values.sort_index().ffill().dropna()
    if values.empty:
        raise RuntimeError('Canonical equity market history has no complete observations')
    return values
_EQUITY_ALT_DATASETS = {'flows': 'equity.china.connect_flows', 'macro': 'equity.china.credit_impulse', 'industry': 'equity.china.industry', 'ah_premium': 'equity.china.ah_premium', 'temperature': 'equity.china.market_temperature', 'longhu': 'equity.china.dragon_tiger'}

def _load_equity_alt_data(view, *, data_access=None):
    data_access = data_access or dao
    try:
        dataset_id = _EQUITY_ALT_DATASETS[view]
    except KeyError as exc:
        raise ValueError(f'Unsupported canonical equity view: {view}') from exc
    return _safe_data(data_access.datasets.load(dataset_id, filters={'limit': 500}))


def _build_china_hk_governed_proxy_panel():
    """Build live China/HK equity & FX liquidity proxy view from canonical MariaDB daily_prices."""
    try:
        proxy_syms = ('HSI Index', 'HSCEI Index', 'SHCOMP Index', 'USDCNH Curncy', '510300 CH Equity', '513180 CH Equity')
        from src.data.access.live_helpers import load_live_history
        res = load_live_history(
            unified_dao,
            symbols=proxy_syms,
            start=date.today() - timedelta(days=120),
            end=date.today(),
            fields=('close_price',),
        )
        df = getattr(res, 'data', None)
        if not isinstance(df, pd.DataFrame) or df.empty:
            return html.Div()
        df = df.apply(pd.to_numeric, errors='coerce').sort_index().ffill()
        rows = []
        labels = {
            'HSI Index': 'Hang Seng Index (Offshore HK)',
            'HSCEI Index': 'Hang Seng China Enterprises (H-Share)',
            'SHCOMP Index': 'Shanghai Composite (Onshore A-Share)',
            'USDCNH Curncy': 'USD/CNH Offshore RMB Spot',
            '510300 CH Equity': 'CSI 300 ETF (Onshore Beta)',
            '513180 CH Equity': 'Hang Seng Tech ETF',
        }
        for sym in proxy_syms:
            if sym not in df.columns:
                continue
            s = df[sym].dropna()
            if len(s) < 2:
                continue
            last = float(s.iloc[-1])
            d1 = (last / float(s.iloc[-2]) - 1.0) * 100.0
            d5 = (last / float(s.iloc[-min(6, len(s))]) - 1.0) * 100.0
            d21 = (last / float(s.iloc[-min(22, len(s))]) - 1.0) * 100.0
            rows.append({
                'Ticker': sym,
                'Market Proxy': labels.get(sym, sym),
                'As Of': str(pd.Timestamp(s.index[-1]).date()),
                'Close': round(last, 4 if 'Curncy' in sym or 'CH Equity' in sym else 2),
                '1D Chg (%)': round(d1, 2),
                '5D Chg (%)': round(d5, 2),
                '21D Chg (%)': round(d21, 2),
            })
        if not rows:
            return html.Div()
        fig = go.Figure()
        for sym, clr in [('SHCOMP Index', '#ef5350'), ('HSCEI Index', '#00e5ff'), ('HSI Index', '#ffa726')]:
            if sym in df.columns and len(df[sym].dropna()) >= 5:
                s = df[sym].dropna()
                norm = (s / float(s.iloc[0])) * 100.0
                fig.add_trace(go.Scatter(x=norm.index, y=norm.values, name=f'{sym} (Base=100)', line=dict(color=clr, width=2)))
        fig.update_layout(
            title='Onshore A-Share (SHCOMP) vs Offshore HK (HSI / HSCEI) Relative Liquidity Index (Base = 100)',
            template='plotly_dark',
            height=340,
            margin=dict(l=30, r=20, t=45, b=30),
        )
        tbl = create_ag_grid(
            rows,
            title='China / HK Governed Market Liquidity Proxy',
            auto_height=len(rows) <= 12,
            height=340,
            pagination=False,
            floating_filter=False,
            pin_left=('Ticker',) if 'Ticker' in rows[0] else (),
            pnl_cols=tuple(c for c in rows[0].keys() if any(k in str(c).lower() for k in ('ret', 'chg', 'delta', 'rel', 'z'))),
            csv_filename='china_hk_liquidity_proxy.csv',
        )
        return html.Div([
            dbc.Card([
                dbc.CardHeader('Live Governed China / HK Market Liquidity & Relative Strength (MariaDB daily_prices)'),
                dbc.CardBody([tbl, dcc.Graph(figure=fig, className='mt-3')]),
            ], className='bg-dark border-secondary mt-3')
        ])
    except Exception:
        return html.Div()

def _render_equity_alt_data(view):
    dataset_id = _EQUITY_ALT_DATASETS.get(view)
    if dataset_id is None:
        return dbc.Alert('Select a supported canonical equity view.', color='warning')
    try:
        frame = _load_equity_alt_data(view)
        if not isinstance(frame, pd.DataFrame) or frame.empty:
            unpub = dbc.Alert([
                html.H6('Governed Dataset Unavailable', className='mb-2'),
                html.P(f'{dataset_id} has not been published to the unified data store.', className='mb-1'),
                html.P('Run its approved ingestion workflow, then refresh this view. No synthetic substitute is used.', className='small mb-0'),
            ], color='warning')
            return html.Div([unpub, _build_china_hk_governed_proxy_panel()])
        display = frame.head(500).fillna('').astype(str)
        return html.Div([
            dbc.Alert(f'Data Source: Unified DAO / {dataset_id}', color='info'),
            create_ag_grid(
                display,
                title=f'Canonical Dataset — {dataset_id}',
                height=460,
                page_size=25,
                floating_filter=True,
                quick_filter=True,
                csv_filename=f'{str(dataset_id).replace(".", "_")}.csv',
            )
        ])
    except (DataAccessError, DataUnavailableError):
        unpub = dbc.Alert([
            html.H6('Governed Dataset Unavailable', className='mb-2'),
            html.P(f'{dataset_id} has not been published to the unified data store.', className='mb-1'),
            html.P('Run its approved ingestion workflow, then refresh this view. No synthetic substitute is used.', className='small mb-0'),
        ], color='warning')
        return html.Div([unpub, _build_china_hk_governed_proxy_panel()])
    except Exception as exc:
        return dbc.Alert(f'Canonical equity view is blocked: {exc}. No Wind, AKShare, or synthetic data was substituted.', color='danger')

def _create_china_edb_layout():
    return html.Div([html.H5('China Liquidity & Canonical Macro Analytics'), html.P('Review governed high-frequency macro, credit, flow, and A-H premium datasets.', className='text-muted'), dbc.RadioItems(id='eq-edb-view-selector', options=[{'label': 'Stock Connect Flows', 'value': 'flows'}, {'label': 'Credit Impulse & Macro', 'value': 'macro'}, {'label': 'High-Frequency Industry', 'value': 'industry'}, {'label': 'A-H Premium', 'value': 'ah_premium'}], value='flows', inline=True, className='mb-4'), dcc.Loading(html.Div(id='eq-edb-view-output'))])

def _create_akshare_layout():
    return html.Div([html.H5('A-Share Canonical Microstructure'), html.P('Governed A-share market temperature and dragon-tiger datasets.', className='text-muted'), dbc.RadioItems(id='eq-ak-view-selector', options=[{'label': 'Market Temperature (Limit-Up/Down)', 'value': 'temperature'}, {'label': 'Dragon-Tiger List (Longhu Bang)', 'value': 'longhu'}], value='temperature', inline=True, className='mb-4'), dcc.Loading(html.Div(id='eq-ak-view-output'))])

def _create_qlib_layout():
    return html.Div([html.H5('Microsoft Qlib Integrations'), html.P('Alpha158 Factor Library & LightGBM inference.', className='text-muted'), dbc.Button('Run Qlib Simulation', id='eq-qlib-btn', color='primary', className='mb-3'), dcc.Loading(html.Div(id='eq-qlib-output'))])

def _create_decomposition_layout():
    return html.Div([
        html.H5('Return & Macro Risk-Premia Decomposition'),
        html.P('Decompose equity index total returns into Real Rate Discount, Inflation Breakeven, and Implied Earnings/ERP residual from governed database history.', className='text-muted'),
        dbc.Row([
            dbc.Col([
                html.Label('Target Benchmark Index', className='small fw-bold'),
                dcc.Dropdown(
                    id='eq-decomp-ticker',
                    options=[
                        {'label': '[USA] S&P 500 (SPX Index)', 'value': 'SPX Index'},
                        {'label': '[USA] Nasdaq-100 (NDX Index)', 'value': 'NDX Index'},
                        {'label': '[USA] Dow Jones IA (INDU Index)', 'value': 'INDU Index'},
                        {'label': '[USA] PHLX Semi (SOX Index)', 'value': 'SOX Index'},
                        {'label': '[Europe] EURO STOXX 50 (SX5E Index)', 'value': 'SX5E Index'},
                        {'label': '[Europe] DAX 40 (DAX Index)', 'value': 'DAX Index'},
                        {'label': '[Europe] CAC 40 (CAC Index)', 'value': 'CAC Index'},
                        {'label': '[Europe] FTSE 100 (UKX Index)', 'value': 'UKX Index'},
                        {'label': '[Europe] Swiss Market (SMI Index)', 'value': 'SMI Index'},
                        {'label': '[Asia] Hang Seng (HSI Index)', 'value': 'HSI Index'},
                        {'label': '[Asia] HSCEI (HSCEI Index)', 'value': 'HSCEI Index'},
                        {'label': '[Asia] Hang Seng TECH (HSTECH Index)', 'value': 'HSTECH Index'},
                        {'label': '[Asia] Nikkei 225 (NKY Index)', 'value': 'NKY Index'},
                        {'label': '[Asia] KOSPI 200 (KOSPI2 Index)', 'value': 'KOSPI2 Index'},
                        {'label': '[Asia] Taiwan TAIEX (TWSE Index)', 'value': 'TWSE Index'},
                        {'label': '[Asia] Nifty 50 (NIFTY Index)', 'value': 'NIFTY Index'},
                        {'label': '[Asia] ASX 200 (AS51 Index)', 'value': 'AS51 Index'},
                        {'label': '[Asia] Straits Times (STI Index)', 'value': 'STI Index'},
                        {'label': '[Asia] Shanghai Comp (SHCOMP Index)', 'value': 'SHCOMP Index'},
                    ],
                    value='SPX Index',
                    clearable=False,
                    className='text-dark',
                ),
            ], md=4),
            dbc.Col([
                html.Label(' '),
                dbc.Button('Decompose Returns', id='eq-decomp-btn', color='primary', className='w-100 mt-4'),
            ], md=3),
        ], className='mb-3'),
        dcc.Loading(html.Div(id='eq-decomp-output')),
    ])

def _create_vol_surface_layout():
    return html.Div([
        html.H5('Equity Volatility Surface & Variance Risk Premium'),
        html.P(
            'Interactive 3D implied volatility surface (Moneyness × Tenor) from live Bloomberg IV grids, '
            'realized-vs-implied Variance Risk Premium (VRP), and benchmark volatility indices.',
            className='text-muted',
        ),
        dbc.Row([
            dbc.Col([
                html.Label('Underlying Index', className='small text-muted'),
                dcc.Dropdown(
                    id='eq-vol-ticker',
                    options=[
                        {'label': 'S&P 500 (SPX Index)', 'value': 'SPX Index'},
                        {'label': 'Nasdaq 100 (NDX Index)', 'value': 'NDX Index'},
                    ],
                    value='SPX Index',
                    clearable=False,
                    className='text-dark',
                ),
            ], md=4),
            dbc.Col([
                html.Label('Tenor Axis Scale', className='small text-muted d-block'),
                dbc.RadioItems(
                    id='eq-vol-tenor-scale',
                    options=[
                        {'label': '√T (Vol-Time)', 'value': 'sqrt_t'},
                        {'label': 'Linear T (Years)', 'value': 'linear_t'},
                        {'label': 'Uniform', 'value': 'uniform'},
                    ],
                    value='sqrt_t',
                    inline=True,
                    className='small mt-1',
                ),
            ], md=5),
            dbc.Col([
                html.Label('\u00a0', className='d-block small'),
                dbc.Button('Load / Refresh Surface', id='eq-vol-btn', color='primary', className='mb-3'),
            ], md=3),
        ], className='g-2 mb-2'),
        dcc.Loading(html.Div(id='eq-vol-output')),
    ])

def _create_etf_flows_layout():
    return html.Div([html.H5('ETF Flow & Momentum Monitor'), html.P('Real daily sector ETF momentum & rotation computed from database daily_prices.', className='text-muted'), dbc.Button('Refresh Flows', id='eq-flows-btn', color='primary', className='mb-3'), dcc.Loading(html.Div(id='eq-flows-output'))])

def _create_em_screen_layout():
    return html.Div([html.H5('Emerging Market Screener'), html.P('Cross-sectional screening of real EM equity & ETF database prices.', className='text-muted'), dbc.Button('Run EM Screen', id='eq-em-btn', color='primary', className='mb-3'), dcc.Loading(html.Div(id='eq-em-output'))])

from src.pricing.equity_index_tracker import (
    load_index_registry,
    list_available_indices,
    get_index_bloomberg_ticker,
    get_index_yahoo_symbol_map,
    compute_global_index_overview,
    compute_index_attribution,
    compute_index_level_series,
    compute_market_breadth,
    compute_constituent_vol_zscores,
    detect_volume_surges,
    compute_index_concentration,
    simulate_what_if_impact,
)

def layout():
    return dbc.Container([
        html.H2('📈 Equities Monitor & Global Analytics', className='mb-4 text-primary'),
        html.P('Comprehensive equity market analytics spanning fundamentals, vol surfaces, and database price history.', className='lead text-muted'),
        dbc.Tabs([
            dbc.Tab(label="Index Tracker & Attribution", tab_id="equity-index-tracker-tab", id="equity-index-tracker-tab"),
            dbc.Tab(label='Daily Stock Analysis (LLM)', tab_id='equity-daily-analysis-tab', id='equity-daily-analysis-tab'),
            dbc.Tab(label='China EDB', tab_id='equity-china-edb-tab', id='equity-china-edb-tab'),
            dbc.Tab(label='AKShare', tab_id='equity-akshare-tab', id='equity-akshare-tab'),
            dbc.Tab(label='Qlib Alpha', tab_id='equity-qlib-tab', id='equity-qlib-tab'),
            dbc.Tab(label='Return Decomp', tab_id='equity-return-decomp-tab', id='equity-return-decomp-tab'),
            dbc.Tab(label='Vol Surface', tab_id='equity-vol-surface-tab', id='equity-vol-surface-tab'),
            dbc.Tab(label='ETF Flows', tab_id='equity-etf-flows-tab', id='equity-etf-flows-tab'),
            dbc.Tab(label='EM Screener', tab_id='equity-em-screen-tab', id='equity-em-screen-tab'),
        ], id="equity-tabs", active_tab='equity-index-tracker-tab'),
        dcc.Loading(
            html.Div(id="equity-tab-content", className="p-3 border border-top-0 rounded-bottom", children=None),
            type="default"
        )
    ], fluid=True, className='mt-4')


@callback(
    Output("equity-tab-content", "children"),
    Input("equity-tabs", "active_tab"),
    prevent_initial_call=False
)
def render_equity_tab_content(active_tab):
    if not active_tab or active_tab == 'equity-index-tracker-tab':
        return _create_index_tracker_layout()
    elif active_tab == 'equity-daily-analysis-tab':
        return _create_daily_analysis_layout()
    elif active_tab == 'equity-china-edb-tab':
        return _create_china_edb_layout()
    elif active_tab == 'equity-akshare-tab':
        return _create_akshare_layout()
    elif active_tab == 'equity-qlib-tab':
        return _create_qlib_layout()
    elif active_tab == 'equity-return-decomp-tab':
        return _create_decomposition_layout()
    elif active_tab == 'equity-vol-surface-tab':
        return _create_vol_surface_layout()
    elif active_tab == 'equity-etf-flows-tab':
        return _create_etf_flows_layout()
    elif active_tab == 'equity-em-screen-tab':
        return _create_em_screen_layout()
    return html.Div("Select a tab")

@callback(Output('eq-edb-view-output', 'children'), Input('eq-edb-view-selector', 'value'))
def render_china_equity_view(view):
    return _render_equity_alt_data(view)

@callback(Output('eq-ak-view-output', 'children'), Input('eq-ak-view-selector', 'value'))
def render_ashare_equity_view(view):
    return _render_equity_alt_data(view)

@callback(Output('eq-qlib-output', 'children'), Input('eq-qlib-btn', 'n_clicks'), prevent_initial_call=True)
def compute_qlib(n_clicks):
    if not n_clicks:
        return dash.no_update
    import os
    parquet_path = os.path.join(os.getcwd(), 'outputs', 'qlib_pred.parquet')
    json_path = os.path.join(os.getcwd(), 'outputs', 'qlib_pred.json')
    pred_obj = None

    if os.path.exists(parquet_path):
        try:
            pred_obj = pd.read_parquet(parquet_path)
        except Exception:
            pred_obj = None
    elif os.path.exists(json_path):
        try:
            pred_obj = pd.read_json(json_path)
        except Exception:
            pred_obj = None

    if pred_obj is None:
        return dbc.Alert([
            html.H6('Qlib Prediction Initialization', className='alert-heading'),
            html.P('Prediction dataset is initializing or canonical history is unavailable.')
        ], color='info')
    try:
        if isinstance(pred_obj, pd.DataFrame) and 'score' in pred_obj.columns and ('label' in pred_obj.columns):
            df = pred_obj.copy()
            df.index = pd.to_datetime(df.index)
            daily_ic = df.groupby(df.index).apply(lambda x: x['score'].rank().corr(x['label'].rank()) if len(x) > 1 and x['label'].nunique() > 1 else np.nan).dropna()
            if daily_ic.empty:
                return dbc.Alert(
                    "DataStatus.UNAVAILABLE: Information Coefficient (IC) could not be computed from predictions (insufficient cross-sectional variation).",
                    color="warning",
                    className="my-3"
                )
            cum_ic = daily_ic.cumsum()
            ic_mean = daily_ic.mean()
            ic_std = daily_ic.std()
            icir = ic_mean / ic_std if ic_std and ic_std > 0 else 0.0
            from plotly.subplots import make_subplots
            fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.08, subplot_titles=('Daily Rank IC', 'Cumulative IC'))
            fig.add_trace(go.Bar(x=daily_ic.index, y=daily_ic.values, name='Daily IC', marker_color='#00e5ff'), row=1, col=1)
            fig.add_trace(go.Scatter(x=cum_ic.index, y=cum_ic.values, name='Cumulative IC', line=dict(color='#ff9100', width=2)), row=2, col=1)
            fig.update_layout(height=480, template='plotly_dark', showlegend=False)
            metrics = dbc.Row([dbc.Col(dbc.Card(dbc.CardBody([html.Small('IC MEAN', className='text-muted'), html.H4(f'{ic_mean:.4f}')])), width=6), dbc.Col(dbc.Card(dbc.CardBody([html.Small('ICIR (IC Mean / Std)', className='text-muted'), html.H4(f'{icir:.2f}')])), width=6)], className='mb-3')
            return html.Div([metrics, dcc.Graph(figure=fig)])
        else:
            return dbc.Alert("Pickle file does not contain valid Qlib DataFrame with 'score' and 'label' columns.", color='danger')
    except Exception as exc:
        return dbc.Alert(f'Failed to process Qlib predictions: {exc}', color='danger')

@callback(
    Output('eq-decomp-output', 'children'),
    [Input('eq-decomp-btn', 'n_clicks'), Input('eq-decomp-ticker', 'value')],
    prevent_initial_call=False,
)
def compute_decomp(n_clicks, ticker='SPX Index'):
    target = str(ticker or 'SPX Index').strip()
    try:
        df = _market_history((target,), days=365 * 10)
        if df.empty or len(df) < 30:
            return dbc.Alert(f'Return decomposition is blocked: canonical {target} history has fewer than 30 observations.', color='warning')
        series = df[target].dropna()
        daily_ret = series.pct_change().dropna()
        n_years = max((series.index[-1] - series.index[0]).days / 365.25, 0.25)
        cagr = ((float(series.iloc[-1]) / float(series.iloc[0])) ** (1.0 / n_years) - 1.0) * 100.0
        ann_vol = float(daily_ret.std() * np.sqrt(252.0) * 100.0) if len(daily_ret) > 2 else 0.0
        cum_idx = (1.0 + daily_ret).cumprod() * 100.0
        roll_max = cum_idx.cummax()
        max_dd = float(((cum_idx / roll_max) - 1.0).min() * 100.0)
        rf_proxy = 4.0
        sharpe = (cagr - rf_proxy) / ann_vol if ann_vol > 1e-6 else 0.0
        ret_1y = ((float(series.iloc[-1]) / float(series.iloc[-min(252, len(series))])) - 1.0) * 100.0

        # Annual risk/return & macro rate-vs-ERP attribution (using governed US10Y & 10Y BE if available)
        macro_df = pd.DataFrame()
        try:
            macro_df = _market_history(('USGG10YR Index', 'USGGBE10 Index'), days=365 * 10)
        except Exception:
            macro_df = pd.DataFrame()

        annual_rows = []
        for yr, grp in series.groupby(series.index.year):
            if len(grp) < 5:
                continue
            tot_r = (float(grp.iloc[-1]) / float(grp.iloc[0]) - 1.0) * 100.0
            r_yr = grp.pct_change().dropna()
            vol_yr = float(r_yr.std() * np.sqrt(252.0) * 100.0) if len(r_yr) > 2 else 0.0
            c_yr = (1.0 + r_yr).cumprod()
            dd_yr = float(((c_yr / c_yr.cummax()) - 1.0).min() * 100.0) if not c_yr.empty else 0.0
            real_rate_eff = np.nan
            infl_eff = np.nan
            erp_resid = tot_r
            if not macro_df.empty and yr in macro_df.index.year:
                m_yr = macro_df[macro_df.index.year == yr].dropna()
                if len(m_yr) >= 2:
                    d_nom = float(m_yr['USGG10YR Index'].iloc[-1] - m_yr['USGG10YR Index'].iloc[0])
                    d_be = float(m_yr['USGGBE10 Index'].iloc[-1] - m_yr['USGGBE10 Index'].iloc[0])
                    d_real = d_nom - d_be
                    # Approx equity duration = 12y -> discount rate valuation sensitivity
                    real_rate_eff = round(-12.0 * d_real, 2)
                    infl_eff = round(-4.0 * d_be, 2)
                    erp_resid = round(tot_r - real_rate_eff - infl_eff, 2)
            annual_rows.append({
                'Year': str(yr),
                'Total Return (%)': round(tot_r, 2),
                'Ann Vol (%)': round(vol_yr, 2),
                'Max DD (%)': round(dd_yr, 2),
                'Real-Rate Discount (%)': real_rate_eff if pd.notna(real_rate_eff) else None,
                'Inflation Effect (%)': infl_eff if pd.notna(infl_eff) else None,
                'Earnings / ERP Resid (%)': round(erp_resid, 2),
            })

        ann_df = pd.DataFrame(annual_rows)
        win_pct = float((ann_df['Total Return (%)'] > 0).mean() * 100.0) if not ann_df.empty else 0.0

        kpi_cards = dbc.Row([
            dbc.Col(dbc.Card(dbc.CardBody([html.Small('CAGR (ANN.)', className='text-muted'), html.H4(f'{cagr:+.2f}%', className='text-success' if cagr >= 0 else 'text-danger')]), className='bg-dark border-secondary'), md=2, sm=6),
            dbc.Col(dbc.Card(dbc.CardBody([html.Small('ANN. VOLATILITY', className='text-muted'), html.H4(f'{ann_vol:.2f}%')]), className='bg-dark border-secondary'), md=2, sm=6),
            dbc.Col(dbc.Card(dbc.CardBody([html.Small('SHARPE (VS 4% RF)', className='text-muted'), html.H4(f'{sharpe:.2f}')]), className='bg-dark border-secondary'), md=2, sm=6),
            dbc.Col(dbc.Card(dbc.CardBody([html.Small('MAX DRAWDOWN', className='text-muted'), html.H4(f'{max_dd:.2f}%', className='text-danger')]), className='bg-dark border-secondary'), md=2, sm=6),
            dbc.Col(dbc.Card(dbc.CardBody([html.Small('1Y RETURN', className='text-muted'), html.H4(f'{ret_1y:+.2f}%', className='text-success' if ret_1y >= 0 else 'text-danger')]), className='bg-dark border-secondary'), md=2, sm=6),
            dbc.Col(dbc.Card(dbc.CardBody([html.Small('WIN YEARS', className='text-muted'), html.H4(f'{win_pct:.0f}%')]), className='bg-dark border-secondary'), md=2, sm=6),
        ], className='g-2 mb-3')

        from plotly.subplots import make_subplots
        fig_annual = make_subplots(specs=[[{'secondary_y': True}]])
        if not ann_df.empty:
            colors = ['#00e676' if v >= 0 else '#ff5252' for v in ann_df['Total Return (%)']]
            fig_annual.add_trace(go.Bar(x=ann_df['Year'], y=ann_df['Total Return (%)'], name='Annual Return (%)', marker_color=colors), secondary_y=False)
            fig_annual.add_trace(go.Scatter(x=series.index, y=series.values, name=f'{target} Price', line=dict(color='#00e5ff', width=1.8), opacity=0.65), secondary_y=True)
        fig_annual.update_layout(title=f'{target} Annual Return Profile & Cumulative Path', template='plotly_dark', height=380, margin=dict(l=40, r=40, t=50, b=35))

        fig_attr = go.Figure()
        if not ann_df.empty and ann_df['Real-Rate Discount (%)'].notna().any():
            fig_attr.add_trace(go.Bar(x=ann_df['Year'], y=ann_df['Real-Rate Discount (%)'].fillna(0), name='Real-Rate Discount', marker_color='#42a5f5'))
            fig_attr.add_trace(go.Bar(x=ann_df['Year'], y=ann_df['Inflation Effect (%)'].fillna(0), name='Inflation Expectation', marker_color='#ffa726'))
            fig_attr.add_trace(go.Bar(x=ann_df['Year'], y=ann_df['Earnings / ERP Resid (%)'], name='Earnings / ERP Residual', marker_color='#ab47bc'))
            fig_attr.update_layout(barmode='relative', title=f'{target} Annual Macro Discount vs Implied Earnings / ERP Attribution (%)', template='plotly_dark', height=360, margin=dict(l=40, r=20, t=50, b=35))

        ann_table = create_ag_grid(
            ann_df,
            title=f'{target} Annual Risk & Return Attribution',
            auto_height=len(ann_df) <= 14,
            height=380,
            pagination=False,
            floating_filter=False,
            pnl_cols=tuple(c for c in ann_df.columns if any(k in str(c).lower() for k in ('return', 'discount', 'inflation', 'resid', 'erp', 'excess'))),
            csv_filename='equity_annual_attribution.csv',
        ) if not ann_df.empty else html.Div()

        decomp_component = None
        try:
            from src.strategies.equity_decomposition import get_equity_decomposition
            decomp = get_equity_decomposition()
            sec_df = decomp.get_sector_decomposition(target)
            fac_df = decomp.get_factor_exposures(target)
            elements = []
            if sec_df is not None and (not sec_df.empty):
                pie_fig = go.Figure(data=[go.Pie(labels=sec_df['Sector'], values=sec_df['Weight'], hole=0.3)])
                pie_fig.update_layout(title=f'{target} Sector Weight Distribution', template='plotly_dark', height=360)
                sec_table = create_ag_grid(
                    sec_df,
                    title='Sector Contribution',
                    auto_height=len(sec_df) <= 12,
                    height=320,
                    pagination=False,
                    floating_filter=False,
                    csv_filename='equity_sector_decomposition.csv',
                )
                elements.append(dbc.Row([dbc.Col(dcc.Graph(figure=pie_fig), width=6), dbc.Col(html.Div([html.H6('Sector Contribution', className='mt-3 mb-2'), sec_table]), width=6)]))
            if fac_df is not None and (not fac_df.empty) and ('Factor' in fac_df.columns) and ('Z-Score' in fac_df.columns):
                fac_fig = go.Figure(data=[go.Bar(x=fac_df['Factor'], y=fac_df['Z-Score'], marker_color='#ab47bc')])
                fac_fig.update_layout(title=f'{target} Style Factor Exposure Z-Scores', template='plotly_dark', height=340)
                elements.append(dcc.Graph(figure=fac_fig, className='mt-3'))
            if elements:
                decomp_component = html.Div(elements, className='mt-3')
        except Exception:
            pass

        children = [kpi_cards, dcc.Graph(figure=fig_annual)]
        if fig_attr.data:
            children.append(dcc.Graph(figure=fig_attr, className='mt-3'))
        children.append(html.Div([html.H6('Annual Risk & Return Attribution Summary', className='mt-3 mb-2'), ann_table]))
        if decomp_component is not None:
            children.append(decomp_component)
        return html.Div(children)
    except Exception as e:
        return dbc.Alert(f'Return decomposition is blocked by unavailable or incomplete inputs: {e}', color='warning')

def _parse_equity_tenor_years(label: str, fallback_idx: int = 0) -> float:
    """Parse tenor labels (e.g. 1W, 1M, 30DAY, 3M, 6M, 1Y, 18M, 2Y) to year fractions."""
    raw = str(label or '').strip().upper()
    m = re.match(r'^(\d+(?:\.\d+)?)\s*(D|DAY|DAYS|W|WK|WKS|M|MO|MTH|MTHS|Y|YR|YRS)$', raw)
    if m:
        val = float(m.group(1))
        unit = m.group(2)
        if unit.startswith('D'):
            return max(val / 365.0, 1.0 / 365.0)
        if unit.startswith('W'):
            return max((val * 7.0) / 365.0, 1.0 / 365.0)
        if unit.startswith('M'):
            return max(val / 12.0, 1.0 / 365.0)
        if unit.startswith('Y'):
            return max(val, 1.0 / 365.0)
    return max((fallback_idx + 1) / 12.0, 1.0 / 365.0)


def _resolve_equity_tenor_axis(
    tenors: list[str],
    tenor_scale: str = 'sqrt_t',
) -> tuple[list[float], list[float], str, str]:
    """Map equity tenor labels to (t_vals_years, y_coords, y_axis_title, scale_label)."""
    t_vals = [_parse_equity_tenor_years(lbl, i) for i, lbl in enumerate(tenors)]
    scale = str(tenor_scale or 'sqrt_t').strip().lower()
    if scale == 'linear_t':
        return t_vals, [round(tv, 6) for tv in t_vals], 'Tenor (Years, Linear T)', 'Linear T'
    if scale == 'uniform':
        return t_vals, [float(i) for i in range(len(tenors))], 'Tenor (Uniform)', 'Uniform'
    return t_vals, [round(math.sqrt(tv), 6) for tv in t_vals], 'Tenor (√T Vol-Time)', '√T Vol-Time'


@callback(
    Output('eq-vol-output', 'children'),
    Input('eq-vol-btn', 'n_clicks'),
    Input('eq-vol-ticker', 'value'),
    Input('eq-vol-tenor-scale', 'value'),
    prevent_initial_call=False,
)
def compute_vol(n_clicks, ticker='SPX Index', tenor_scale='sqrt_t'):
    ticker = (ticker or 'SPX Index').strip()
    elements = []

    # 1. Real 3D Equity Implied Volatility Surface (prominently FIRST)
    try:
        from src.risk.equity_vol_surface import get_equity_vol_surface

        evs = get_equity_vol_surface()
        surf_df = evs.get_vol_surface(ticker)
        if surf_df is not None and not surf_df.empty:
            clean_surf = surf_df.apply(pd.to_numeric, errors='coerce').dropna(how='all', axis=0).dropna(how='all', axis=1)
            if not clean_surf.empty and clean_surf.shape[0] >= 2 and clean_surf.shape[1] >= 2:
                moneyness = [str(c) for c in clean_surf.columns.tolist()]
                tenors = [str(t) for t in clean_surf.index.tolist()]
                t_vals, y_coords, y_axis_title, scale_label = _resolve_equity_tenor_axis(tenors, tenor_scale=tenor_scale)
                hover_tenors = [
                    [f'{lbl} ({int(round(tv * 365.0))}d)' for _ in moneyness]
                    for lbl, tv in zip(tenors, t_vals)
                ]
                z_arr = clean_surf.to_numpy(dtype=float)
                finite_vals = z_arr[np.isfinite(z_arr)]
                iv_min = float(finite_vals.min()) if finite_vals.size else 0.0
                iv_max = float(finite_vals.max()) if finite_vals.size else 0.0
                z_list = [[round(float(v), 4) if np.isfinite(v) else None for v in row] for row in z_arr]

                as_of = surf_df.attrs.get('as_of') or surf_df.attrs.get('as_of_date') or 'Live Cache'
                src_lbl = surf_df.attrs.get('source') or 'Bloomberg IV Surface (LKG)'
                surf_badges = html.Div([
                    dbc.Badge(f'{ticker} 3D IV Surface', color='primary', className='me-2 p-2'),
                    dbc.Badge(f'{len(tenors)} Tenors × {len(moneyness)} Strikes', color='info', className='me-2 p-2'),
                    dbc.Badge(f'IV Range: {iv_min:.2f}% – {iv_max:.2f}%', color='success', className='me-2 p-2'),
                    dbc.Badge(f'Source: {src_lbl} · As-Of: {as_of}', color='secondary', className='p-2'),
                ], className='mb-2')

                surf_fig = go.Figure(
                    data=[
                        go.Surface(
                            z=z_list,
                            x=moneyness,
                            y=y_coords,
                            customdata=hover_tenors,
                            colorscale='Viridis',
                            colorbar=dict(title='IV (%)', thickness=14, len=0.75),
                            contours=dict(
                                z=dict(
                                    show=True,
                                    usecolormap=True,
                                    highlightcolor='#00f5d4',
                                    project_z=True,
                                )
                            ),
                            hovertemplate='Tenor: %{customdata}<br>Moneyness: %{x}<br>Implied Vol: %{z:.2f}%<extra></extra>',
                            name=f'{ticker} 3D IV Surface',
                        )
                    ]
                )
                surf_fig.update_layout(
                    title=f'{ticker} 3D Implied Volatility Surface (Moneyness × Tenor · {scale_label})',
                    template='plotly_dark',
                    paper_bgcolor='rgba(0,0,0,0)',
                    plot_bgcolor='rgba(0,0,0,0)',
                    height=540,
                    margin=dict(l=10, r=10, t=55, b=15),
                    scene=dict(
                        xaxis=dict(title='Moneyness Strike', gridcolor='#263042', backgroundcolor='rgba(12,16,26,0.85)'),
                        yaxis=dict(
                            title=y_axis_title,
                            tickmode='array',
                            tickvals=y_coords,
                            ticktext=tenors,
                            gridcolor='#263042',
                            backgroundcolor='rgba(12,16,26,0.85)',
                        ),
                        zaxis=dict(title='Implied Vol (%)', gridcolor='#263042', backgroundcolor='rgba(12,16,26,0.85)'),
                        camera=dict(eye=dict(x=1.55, y=-1.65, z=0.85)),
                    ),
                )
                elements.append(html.Div([surf_badges, dcc.Graph(id='eq-3d-vol-surface-graph', figure=surf_fig)], className='mb-4'))
            else:
                elements.append(dbc.Alert(f'3D Volatility Surface for {ticker} has insufficient grid dimensions. No synthetic skew was substituted.', color='warning', className='mb-3'))
        else:
            status_tag = surf_df.attrs.get('data_status', 'UNAVAILABLE') if surf_df is not None else 'UNAVAILABLE'
            elements.append(dbc.Alert(f'DataStatus.{status_tag}: Live 3D Volatility Surface is unavailable for {ticker}. No synthetic skew was substituted.', color='warning', className='mb-3'))

        # 2. Real Variance Risk Premium (VRP = IV - RV)
        try:
            vrp_df = evs.get_vrp(ticker)
            if vrp_df is not None and not vrp_df.empty and 'VRP' in vrp_df.columns:
                vrp_clean = vrp_df.apply(pd.to_numeric, errors='coerce').replace([np.inf, -np.inf], np.nan).dropna(subset=['VRP'])
                if not vrp_clean.empty:
                    x_dates = [pd.Timestamp(t).strftime('%Y-%m-%d') for t in vrp_clean.index]
                    vrp_fig = go.Figure()
                    if 'Implied Vol (1M)' in vrp_clean.columns:
                        vrp_fig.add_trace(go.Scatter(x=x_dates, y=vrp_clean['Implied Vol (1M)'].astype(float).tolist(), name='Implied Vol (1M)', line=dict(color='#00e5ff', width=2)))
                    if 'Realized Vol (1M)' in vrp_clean.columns:
                        vrp_fig.add_trace(go.Scatter(x=x_dates, y=vrp_clean['Realized Vol (1M)'].astype(float).tolist(), name='Realized Vol (1M)', line=dict(color='#ff9100', dash='dot', width=2)))
                    vrp_fig.add_trace(go.Bar(x=x_dates, y=vrp_clean['VRP'].astype(float).tolist(), name='Variance Risk Premium (IV - RV)', marker_color='rgba(171, 71, 188, 0.55)'))
                    vrp_fig.update_layout(
                        title=f'{ticker} Variance Risk Premium (VRP = 1M Implied Vol − 21D Realized Vol)',
                        template='plotly_dark',
                        yaxis_title='Volatility / Spread (%)',
                        height=380,
                    )
                    elements.append(dcc.Graph(id='eq-vrp-graph', figure=vrp_fig, className='mb-4'))
        except Exception as vrp_exc:
            elements.append(dbc.Alert(f'Variance Risk Premium (VRP) unavailable for {ticker}: {vrp_exc}', color='warning', className='mb-3'))
    except Exception as surf_exc:
        elements.append(dbc.Alert(f'3D Volatility Surface failed to load for {ticker}: {surf_exc}. No synthetic surface was substituted.', color='warning', className='mb-3'))

    # 3. Benchmark Volatility Indicators History (VIX / MOVE / USS25)
    try:
        symbols = ('VIX Index', 'MOVE Index', '.USS25 Index')
        df = _market_history(symbols, days=365 * 3)
        if df is not None and not df.empty:
            fig = go.Figure()
            for col in df.columns:
                s = pd.to_numeric(df[col], errors='coerce').replace([np.inf, -np.inf], np.nan).dropna()
                if not s.empty:
                    fig.add_trace(go.Scatter(x=[pd.Timestamp(t).strftime('%Y-%m-%d') for t in s.index], y=s.astype(float).tolist(), name=str(col), mode='lines'))
            if fig.data:
                fig.update_layout(title='Benchmark Volatility Indicators History (VIX / MOVE / USS25)', template='plotly_dark', yaxis_title='Index Level', height=360)
                elements.append(dcc.Graph(id='eq-vol-indicators-graph', figure=fig))
    except Exception as ind_exc:
        elements.append(dbc.Alert(f'Benchmark volatility indicators history unavailable: {ind_exc}', color='warning', className='mt-2'))

    if not elements:
        return dbc.Alert(f'Volatility analysis is blocked: no real surface or benchmark indicators available for {ticker}.', color='warning')
    return html.Div(elements)

@callback(Output('eq-flows-output', 'children'), Input('eq-flows-btn', 'n_clicks'), prevent_initial_call=True)
def compute_flows(n_clicks):
    if not n_clicks:
        return dash.no_update
    try:
        from src.risk.regional_regime_detector import RegionalRegimeDetector
        rrd = RegionalRegimeDetector()
        res = rrd.compute_etf_rotations()
        if not res['has_sufficient_data'] or res['df'].empty:
            return dbc.Alert('ETF rotation is blocked: canonical sector history is insufficient. No substitute data was generated.', color='warning')
        df = res['df']
        fig = px.bar(df, x='Sector', y='1M Return (%)', color='Rotation Trend', title='Real 1M Sector ETF Momentum (pikachu_v2 Database)', template='plotly_dark')
        table = create_ag_grid(
            df,
            title='Sector ETF Momentum & Rotation',
            auto_height=len(df) <= 15,
            height=380,
            pagination=False,
            floating_filter=True,
            pnl_cols=tuple(c for c in df.columns if 'return' in str(c).lower() or 'chg' in str(c).lower()),
            status_cols=('Rotation Trend',) if 'Rotation Trend' in df.columns else (),
            csv_filename='sector_etf_rotation.csv',
        )
        return html.Div([dcc.Graph(figure=fig), table])
    except Exception as e:
        return dbc.Alert(f'ETF rotation is blocked by unavailable or incomplete unified DAO inputs: {e}', color='warning')

@callback(Output('eq-em-output', 'children'), Input('eq-em-btn', 'n_clicks'), prevent_initial_call=True)
def compute_em(n_clicks):
    if not n_clicks:
        return dash.no_update
    try:
        symbols = ('510300 CH Equity', '510050 CH Equity', '513000 CH Equity', '513180 CH Equity', '159919 CH Equity', 'EWY US Equity')
        history = _market_history(symbols, days=365)
        latest = history.iloc[-1]
        df = pd.DataFrame({'symbol': symbols, 'trade_date': history.index[-1], 'close_price': [float(latest[symbol]) for symbol in symbols]})
        if df.empty:
            return dbc.Alert('EM screening is blocked: canonical equity history is empty. No substitute data was generated.', color='warning')
        table = create_ag_grid(
            df,
            title='Canonical EM Equity Inventory',
            auto_height=True,
            pagination=False,
            floating_filter=False,
            csv_filename='em_equity_inventory.csv',
        )
        return html.Div([dbc.Alert('Canonical Emerging Market inventory from Unified DAO', color='success'), table])
    except Exception as e:
        return dbc.Alert(f'EM screening is blocked by unavailable or incomplete unified DAO inputs: {e}', color='warning')

@callback(Output('eq-daily-output', 'children'), Input('eq-daily-btn', 'n_clicks'), [State('eq-daily-ticker', 'value'), State('eq-daily-depth', 'value')], prevent_initial_call=True)
def generate_daily_stock_analysis(n_clicks, ticker, depth):
    if not n_clicks:
        return dash.no_update
    if not ticker:
        return dbc.Alert('Please specify a target equity ticker.', color='warning')
    try:
        clean_ticker = str(ticker).strip()
        series_all = _market_history((clean_ticker,), days=365)[clean_ticker].sort_index()
        series = series_all.sort_index(ascending=False).head(63)
        if series.empty:
            return dbc.Alert(f'Daily analysis is blocked: canonical history for {clean_ticker} is empty.', color='warning')
        latest_price = float(series.iloc[0])
        prev_price = float(series.iloc[1]) if len(series) > 1 else latest_price
        day_chg_pct = (latest_price - prev_price) / prev_price * 100.0
        max_63d = float(series.max())
        min_63d = float(series.min())
        chronological = series.sort_index()
        vol_63d = float(chronological.ffill().pct_change().std() * np.sqrt(252) * 100.0)

        px_str = _format_price_by_ticker(clean_ticker, latest_price)
        hi_str = _format_price_by_ticker(clean_ticker, max_63d)
        lo_str = _format_price_by_ticker(clean_ticker, min_63d)

        tv_trend = create_tv_chart(
            id='eq-daily-tv-chart',
            title=f'{clean_ticker} Daily Price Action & Key 3M Levels',
            badge_text='TRADINGVIEW CANVAS',
            height=380,
            area_data=build_line_records(series_all.index.tolist(), series_all.values.tolist()),
            default_mode='area',
            price_lines=[
                {'price': max_63d, 'color': '#22c55e', 'title': '3M HIGH', 'lineWidth': 1, 'lineStyle': 2},
                {'price': min_63d, 'color': '#ef4444', 'title': '3M LOW', 'lineWidth': 1, 'lineStyle': 2},
            ],
            show_sma_toggle=True,
            default_sma=True,
            default_range='3M' if len(series_all) > 65 else 'ALL',
            png_filename=f'equity_{clean_ticker.replace(" ", "_")}_trend.png',
        )
        report_md = (
            f"\n### Multi-Market Daily Intelligence Report: `{clean_ticker}`\n"
            f"* **Latest Close**: `{px_str}` | **1D Change**: `{day_chg_pct:+.2f}%`\n"
            f"* **3M High / Low**: `{hi_str}` / `{lo_str}`\n"
            f"* **63-Day Realized Volatility**: `{vol_63d:.1f}%`\n\n"
            f"#### Executive PM Summary:\n"
            f"1. **Trend & Momentum**: `{clean_ticker}` is currently trading at **{latest_price / max_63d * 100:.1f}%** of its 3-month high. Short-term momentum is **{'Bullish' if day_chg_pct > 0 else 'Bearish'}**.\n"
            f"2. **Liquidity & Flow Context**: Canonical price action contains `{len(series_all)}` governed daily observations.\n"
            f"3. **Actionable PM Recommendation**: Monitor key support level at `{lo_str}` and resistance at `{hi_str}`.\n"
        )

        # Match regional equity benchmark over 1Y window to avoid short-window/currency distortion
        t_up = f' {clean_ticker.upper()} '
        if ' KS ' in t_up or ' KQ ' in t_up:
            bench_sym = 'KOSPI2 Index'
        elif ' HK ' in t_up:
            bench_sym = 'HSI Index'
        elif ' CH ' in t_up or ' C1 ' in t_up:
            bench_sym = 'SHCOMP Index'
        elif ' JP ' in t_up or ' JT ' in t_up:
            bench_sym = 'NKY Index'
        elif ' TT ' in t_up:
            bench_sym = 'TWSE Index'
        elif ' IS ' in t_up or ' IN ' in t_up:
            bench_sym = 'NIFTY Index'
        elif ' AT ' in t_up or ' AU ' in t_up:
            bench_sym = 'AS51 Index'
        elif ' SP ' in t_up:
            bench_sym = 'STI Index'
        elif ' LN ' in t_up:
            bench_sym = 'UKX Index'
        elif ' GY ' in t_up or ' GR ' in t_up:
            bench_sym = 'DAX Index'
        elif ' FP ' in t_up:
            bench_sym = 'CAC Index'
        elif ' SE ' in t_up or ' SW ' in t_up:
            bench_sym = 'SMI Index'
        elif any(ex in t_up for ex in (' NA ', ' BB ', ' SQ ', ' SM ', ' IM ', ' FH ', ' ID ')):
            bench_sym = 'SX5E Index'
        else:
            bench_sym = 'SPX Index'

        alpha_ann = 0.0
        beta_val = 1.0
        try:
            if t_up == bench_sym.upper():
                alpha_ann = 0.0
                beta_val = 1.0
            else:
                bench_history = _market_history((bench_sym,), days=365)
                if not bench_history.empty and bench_sym in bench_history.columns:
                    bench_ret = bench_history[bench_sym].pct_change().dropna()
                    stock_ret = series_all.pct_change().dropna()
                    if len(stock_ret) > 15 and len(bench_ret) > 15:
                        decomp = decompose_stock_return(stock_ret, bench_ret)
                        alpha_ann = decomp["alpha_annualized"]
                        beta_val = decomp["beta"]
        except Exception:
            pass

        is_index = t_up.endswith('INDEX')
        p72_badges = render_point72_kpi_badges(
            alpha_annualized=alpha_ann,
            beta=beta_val,
            days_to_cover=None,
            borrow_tier='N/A (Benchmark Index)' if is_index else 'Feed Unavailable',
            squeeze_risk_score=None,
            borrow_rate_bps=None,
            borrow_available=False,
            benchmark_label=bench_sym,
        )

        return html.Div([
            dbc.Row([
                dbc.Col(dbc.Card(dbc.CardBody([html.H6('Latest Price'), html.H3(px_str)]), className='bg-dark border-secondary'), md=3),
                dbc.Col(dbc.Card(dbc.CardBody([html.H6('1D Return'), html.H3(f'{day_chg_pct:+.2f}%', className='text-success' if day_chg_pct >= 0 else 'text-danger')]), className='bg-dark border-secondary'), md=3),
                dbc.Col(dbc.Card(dbc.CardBody([html.H6('3M High'), html.H3(hi_str)]), className='bg-dark border-secondary'), md=3),
                dbc.Col(dbc.Card(dbc.CardBody([html.H6('3M Realized Vol'), html.H3(f'{vol_63d:.1f}%')]), className='bg-dark border-secondary'), md=3)
            ], className='mb-3'),
            p72_badges,
            tv_trend,
            dbc.Card(dbc.CardBody(dcc.Markdown(report_md)), className='mt-3 border-secondary')
        ])
    except Exception as e:
        return dbc.Alert(f'Daily equity analysis is blocked by unavailable or incomplete unified DAO inputs: {e}', color='warning')

def _create_daily_analysis_layout():
    return html.Div([
        html.H5('Automated Daily Stock & Market Analysis (ZhuLinsen Engine)'),
        html.P('Multi-market equity research combining governed prices, benchmark-matched OLS factor residualization, and realized volatility.', className='text-muted'),
        dbc.Row([
            dbc.Col([html.Label('Target Ticker / Stock Code'), dbc.Input(id='eq-daily-ticker', type='text', value='SPX Index', placeholder='e.g. SPX Index, HSI Index, KOSPI2 Index, 005930 KS Equity')], md=4),
            dbc.Col([html.Label('Analysis Depth'), dcc.Dropdown(id='eq-daily-depth', options=[{'label': 'Comprehensive PM Briefing', 'value': 'full'}, {'label': 'Technical & Flow Breakdown', 'value': 'tech'}, {'label': 'Fundamental & Valuation Screening', 'value': 'fund'}], value='full', clearable=False, className='text-dark')], md=4),
            dbc.Col([html.Label(' '), dbc.Button('Generate Daily Analysis Report', id='eq-daily-btn', color='primary', className='w-100 mt-4')], md=4),
        ], className='mb-4'),
        dcc.Loading(html.Div(id='eq-daily-output')),
    ])


def _index_dropdown_options(region: str | None = None) -> list[dict[str, str]]:
    """Build dropdown options for governed global equity indices."""
    meta = list_available_indices(region=region)
    if not meta:
        return [
            {"label": "[Asia] Hang Seng Index (HSI)", "value": "HSI"},
            {"label": "[Asia] KOSPI 200 Index (KOSPI200)", "value": "KOSPI200"},
            {"label": "[Asia] FTSE China A50 Index (FTSE_A50)", "value": "FTSE_A50"},
        ]
    return [
        {"label": f"[{m['region']}] {m['index_name']} ({m['index_code']})", "value": m["index_code"]}
        for m in meta
    ]


def _index_sector_options(index_code: str = "HSI") -> list[dict[str, str]]:
    """Derive sorted unique sectors present in the selected index registry."""
    try:
        reg = load_index_registry(index_code or "HSI")
        sectors = sorted({str(c.get("sector", "")).strip() for c in reg.get("constituents", []) if c.get("sector")})
        if sectors:
            return [{"label": s, "value": s} for s in sectors]
    except Exception:
        pass
    return []


def _index_tag_options(index_code: str = "HSI", limit: int = 8) -> list[dict[str, str]]:
    """Derive most frequent category tags present in the selected index registry."""
    from collections import Counter
    try:
        reg = load_index_registry(index_code or "HSI")
        counts: Counter[str] = Counter()
        for c in reg.get("constituents", []):
            for t in c.get("category_tags", []):
                if t:
                    counts[str(t).strip()] += 1
        return [{"label": f" {t}", "value": t} for t, _ in counts.most_common(limit)]
    except Exception:
        pass
    return []


def _build_index_toolbar() -> dbc.Card:
    today = date.today()
    start_d = today - timedelta(days=30)
    return dbc.Card(
        dbc.CardBody([
            dbc.Row([
                dbc.Col([
                    html.Label("Target Index", className="small fw-bold"),
                    dcc.Dropdown(
                        id="eq-index-selector",
                        options=_index_dropdown_options(None),
                        value="HSI",
                        clearable=False,
                        className="text-dark",
                    ),
                ], xs=12, md=3, lg=3, className="mb-2 mb-md-0", style={"overflow": "visible"}),
                dbc.Col([
                    html.Label("Attribution Date Range", className="small fw-bold"),
                    dcc.DatePickerRange(
                        id="eq-index-date-range",
                        start_date=start_d.strftime("%Y-%m-%d"),
                        end_date=today.strftime("%Y-%m-%d"),
                        max_date_allowed=today.strftime("%Y-%m-%d"),
                        display_format="YYYY-MM-DD",
                        className="w-100",
                        style={"width": "100%"},
                    ),
                ], xs=12, md=4, lg=4, className="mb-2 mb-md-0", style={"overflow": "visible"}),
                dbc.Col([
                    html.Label("Sector Filter", className="small fw-bold"),
                    dcc.Dropdown(
                        id="eq-index-sector-filter",
                        options=_index_sector_options("HSI"),
                        multi=True,
                        placeholder="All Sectors",
                        className="text-dark",
                    ),
                ], xs=12, md=3, lg=3, className="mb-2 mb-md-0", style={"overflow": "visible"}),
                dbc.Col([
                    html.Label("Actions", className="small fw-bold d-block"),
                    dbc.Button(
                        "⚡ Calculate Attribution",
                        id="eq-index-calc-btn",
                        color="primary",
                        className="w-100 mt-1",
                    ),
                ], xs=12, md=2, lg=2, className="mb-2 mb-md-0"),
            ], className="g-2 mb-2", style={"overflow": "visible", "position": "relative", "zIndex": 1060}),
            dbc.Row([
                dbc.Col([
                    html.Label("Category Tags:", className="small fw-bold me-2"),
                    dbc.Checklist(
                        id="eq-index-tag-filter",
                        options=_index_tag_options("HSI"),
                        value=[],
                        inline=True,
                    ),
                ], md=12),
            ], style={"overflow": "visible"}),
        ], style={"overflow": "visible", "position": "relative", "zIndex": 1050}),
        className="bg-dark border-secondary mb-3",
        style={"overflow": "visible", "position": "relative", "zIndex": 1050},
    )


def get_what_if_slider_labels(index_code: str = "HSI") -> list[str]:
    """Return top-5 constituent display labels ('Name (Symbol)') for the selected equity benchmark index."""
    fallback_labels = [
        "Tencent (700 HK)",
        "Alibaba (9988 HK)",
        "HSBC (5 HK)",
        "Meituan (3690 HK)",
        "AIA (1299 HK)",
    ]
    try:
        reg = load_index_registry(index_code or "HSI")
        top5 = sorted(reg.get("constituents", []), key=lambda c: c.get("weight_pct", 0.0), reverse=True)[:5]
        if len(top5) == 5:
            return [f"{c.get('name', c['symbol'])} ({c['symbol']})" for c in top5]
    except Exception:
        pass
    return fallback_labels


def _build_what_if_sliders() -> list[dbc.Col]:
    defaults = [(lbl, 0.0) for lbl in get_what_if_slider_labels("HSI")]
    cols = []
    for i, (name, val) in enumerate(defaults):
        cols.append(
            dbc.Col([
                dbc.Row([
                    dbc.Col(html.Label(name, className="small text-muted mb-0", id=f"eq-whatif-label-{i}"), width=8),
                    dbc.Col(
                        dbc.Input(
                            id=f"eq-whatif-input-{i}",
                            type="number",
                            min=-10.0,
                            max=10.0,
                            step=0.5,
                            value=val,
                            size="sm",
                            className="bg-dark text-light border-secondary text-end",
                        ),
                        width=4,
                    ),
                ], align="center", className="g-1 mb-1"),
                dcc.Slider(
                    id=f"eq-whatif-slider-{i}",
                    min=-10.0,
                    max=10.0,
                    step=0.5,
                    value=val,
                    marks={-10: "-10%", 0: "0%", 10: "+10%"},
                    updatemode="mouseup",
                    tooltip={"placement": "bottom", "always_visible": False},
                ),
            ], md=4, sm=6, className="mb-2")
        )
    cols.append(
        dbc.Col([
            html.Label("Quick Stress Scenarios", className="small text-muted d-block mb-1"),
            dbc.ButtonGroup([
                dbc.Button("-5% Stress", id="eq-whatif-stress-btn", size="sm", color="outline-danger"),
                dbc.Button("Reset 0%", id="eq-whatif-reset-btn", size="sm", color="outline-secondary"),
                dbc.Button("+5% Rally", id="eq-whatif-rally-btn", size="sm", color="outline-success"),
            ], className="w-100"),
        ], md=4, sm=6, className="mb-2 d-flex flex-column justify-content-center")
    )
    return cols




@lru_cache(maxsize=1)
def _default_constituent_rows() -> list[dict[str, Any]]:
    import os
    import json
    import time
    cache_path = os.path.join(os.path.abspath(".dash_cache"), "equity_hsi_constituents.json")
    if os.path.exists(cache_path):
        try:
            if time.time() - os.path.getmtime(cache_path) < 86400:
                with open(cache_path, "r", encoding="utf-8") as f:
                    rows = json.load(f)
                    if isinstance(rows, list) and len(rows) > 0:
                        return rows
        except Exception:
            pass
    return []


def _create_index_tracker_layout():
    return html.Div([
        dbc.Row([
            dbc.Col([
                html.H4("🏛️ Global Equity Index Tracker & Attribution Suite", className="text-light mb-1"),
                html.P(
                    "Track 19 flagship benchmarks across Asia, USA, and Europe — decompose index point movements (ΔI), "
                    "monitor market breadth divergence, detect heavyweight volume surges, and simulate pre-market shocks.",
                    className="text-muted small mb-3",
                ),
            ], width=12),
        ]),
        dbc.Card([
            dbc.CardHeader(
                dbc.Row([
                    dbc.Col(html.Span("🌍 Global Equity Benchmarks Pulse (Asia · USA · Europe)"), width="auto", className="fw-bold"),
                    dbc.Col(
                        dbc.RadioItems(
                            id="eq-index-region-filter",
                            options=[
                                {"label": "All (19)", "value": "All"},
                                {"label": "Asia (10)", "value": "Asia"},
                                {"label": "USA (4)", "value": "USA"},
                                {"label": "Europe (5)", "value": "Europe"},
                            ],
                            value="All",
                            inline=True,
                            className="small text-light",
                        ),
                        width="auto",
                        className="ms-auto",
                    ),
                ], align="center"),
            ),
            dbc.CardBody(
                dcc.Loading(html.Div(id="eq-global-pulse-container")),
                className="p-2",
            ),
        ], className="bg-dark border-secondary mb-3"),
        _build_index_toolbar(),
        dcc.Loading(
            html.Div(id="eq-index-kpi-container", className="mb-3", children=_build_kpi_ribbon({}, {}, [], {}))
        ),
        dbc.Row([
            dbc.Col([
                dbc.Card([
                    dbc.CardHeader(
                        dbc.Row([
                            dbc.Col(html.Span("📊 Waterfall Attribution (Points)"), width="auto"),
                            dbc.Col(
                                dbc.RadioItems(
                                    id="eq-waterfall-view-mode",
                                    options=[
                                        {"label": "Top Movers (20)", "value": "movers"},
                                        {"label": "Sector Attribution", "value": "sector"},
                                    ],
                                    value="movers",
                                    inline=True,
                                    className="small text-light ms-auto",
                                ),
                                width="auto",
                                className="ms-auto",
                            ),
                        ], align="center")
                    ),
                    dbc.CardBody(dcc.Loading(dcc.Graph(id="eq-waterfall-chart", figure=_default_equity_waterfall(), style={"height": "380px"}))),
                ], className="bg-dark border-secondary h-100"),
            ], md=6, sm=12, className="mb-3"),
            dbc.Col([
                dbc.Card([
                    dbc.CardHeader("🗺️ Sector Weight & Attribution Treemap"),
                    dbc.CardBody(dcc.Loading(dcc.Graph(id="eq-sector-treemap", figure=_default_equity_treemap(), style={"height": "380px"}))),
                ], className="bg-dark border-secondary h-100"),
            ], md=6, sm=12, className="mb-3"),
        ]),
        dbc.Row([
            dbc.Col([
                dbc.Card([
                    dbc.CardHeader("📈 Cumulative Market Breadth (A/D Line) vs Index Level"),
                    dbc.CardBody(dcc.Loading(dcc.Graph(id="eq-breadth-chart", figure=_default_equity_breadth(), style={"height": "360px"}))),
                ], className="bg-dark border-secondary h-100"),
            ], md=6, sm=12, className="mb-3"),
            dbc.Col([
                dbc.Card([
                    dbc.CardHeader("🎯 Pre-Market 'What-If' Scenario Simulator"),
                    dbc.CardBody([
                        html.Div(id="eq-what-if-container", children=[
                            dbc.Row(_build_what_if_sliders()),
                            dcc.Loading(html.Div(id="eq-what-if-output", className="mt-2")),
                        ]),
                    ]),
                ], className="bg-dark border-secondary h-100"),
            ], md=6, sm=12, className="mb-3"),
        ]),
        dbc.Row([
            dbc.Col([
                dbc.Card([
                    dbc.CardHeader("📋 Constituent Intelligence & Flow Breakdown"),
                    dbc.CardBody([
                        dcc.Loading(
                            create_ag_grid(
                                _default_constituent_rows(),
                                id="eq-constituent-table",
                                title="Index Constituents & Attribution",
                                height=480,
                                page_size=25,
                                floating_filter=True,
                                quick_filter=True,
                                csv_filename="equity_index_constituents.csv",
                                column_defs=[
                                    {"field": "symbol", "headerName": "SYMBOL", "pinned": "left", "minWidth": 115},
                                    {"field": "name", "headerName": "NAME", "minWidth": 150, "tooltipField": "name"},
                                    {"field": "sector", "headerName": "SECTOR", "minWidth": 120},
                                    {"field": "tags", "headerName": "TAGS", "minWidth": 110, "tooltipField": "tags"},
                                    {"field": "weight_pct", "headerName": "WEIGHT %", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "filter": "agNumberColumnFilter", "valueFormatter": {"function": "params.value == null ? '—' : Number(params.value).toFixed(2)"}},
                                    {"field": "start_price", "headerName": "START PX", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "filter": "agNumberColumnFilter", "valueFormatter": {"function": "params.value == null ? '—' : Number(params.value).toFixed(2)"}},
                                    {"field": "end_price", "headerName": "END PX", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "filter": "agNumberColumnFilter", "valueFormatter": {"function": "params.value == null ? '—' : Number(params.value).toFixed(2)"}},
                                    {"field": "return_pct", "headerName": "RETURN %", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "filter": "agNumberColumnFilter", "cellRenderer": "StitchPnlCell", "valueFormatter": {"function": "params.value == null ? '—' : (Number(params.value) >= 0 ? '+' : '') + Number(params.value).toFixed(2)"}},
                                    {"field": "point_contribution", "headerName": "POINT CONTRIB", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "filter": "agNumberColumnFilter", "cellRenderer": "StitchPnlCell", "valueFormatter": {"function": "params.value == null ? '—' : (Number(params.value) >= 0 ? '+' : '') + Number(params.value).toFixed(2)"}},
                                    {"field": "vol_z_score", "headerName": "VOL Z-SCORE", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "filter": "agNumberColumnFilter", "valueFormatter": {"function": "params.value == null ? '—' : Number(params.value).toFixed(2)"}},
                                    {"field": "surge_flag", "headerName": "SURGE", "cellRenderer": "StitchStatusPill", "minWidth": 110},
                                ],
                            )
                        ),
                    ]),
                ], className="bg-dark border-secondary mb-4"),
            ], width=12),
        ]),
    ])


_EQUITY_BASELINE_PRICES: dict[str, float] = {
    "700 HK Equity": 455.0,
    "9988 HK Equity": 114.0,
    "3690 HK Equity": 78.0,
    "5 HK Equity": 161.0,
    "1299 HK Equity": 55.0,
    "1810 HK Equity": 28.0,
    "1211 HK Equity": 240.0,
    "9999 HK Equity": 165.0,
    "9888 HK Equity": 85.0,
    "9618 HK Equity": 130.0,
    "939 HK Equity": 6.2,
    "1398 HK Equity": 5.1,
    "3988 HK Equity": 3.9,
    "941 HK Equity": 75.0,
    "883 HK Equity": 18.5,
    "2318 HK Equity": 45.0,
    "388 HK Equity": 260.0,
    "005930 KS Equity": 75000.0,
    "000660 KS Equity": 180000.0,
    "005380 KS Equity": 250000.0,
    "600519 CH Equity": 1500.0,
    "300750 CH Equity": 200.0,
}

def _empty_unavailable_tracker_series() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return empty DataFrames tagged UNAVAILABLE when live constituent feeds fail (Zero-Mock Policy)."""
    price_df = pd.DataFrame()
    price_df.attrs["data_status"] = "UNAVAILABLE"
    vol_df = pd.DataFrame()
    vol_df.attrs["data_status"] = "UNAVAILABLE"
    return price_df, vol_df


import logging as _logging
import threading as _threading
import time as _time

logger = _logging.getLogger(__name__)

_INDEX_DATASET_CACHE_LOCK = _threading.Lock()
_INDEX_DATASET_CACHE_TTL_SECONDS = 300.0
_INDEX_DATASET_CACHE: dict[str, tuple[float, tuple[pd.DataFrame, pd.DataFrame, float, pd.Series | None]]] = {}


def _extract_dao_field_frame(df: pd.DataFrame, field_name: str, symbols: list[str]) -> pd.DataFrame:
    """Extract a wide (date x symbol) numeric frame for one field from a DAO MultiIndex or flat frame."""
    if not isinstance(df, pd.DataFrame) or df.empty:
        return pd.DataFrame()
    if isinstance(df.columns, pd.MultiIndex):
        lvl1 = set(df.columns.get_level_values(1))
        lvl0 = set(df.columns.get_level_values(0))
        if field_name in lvl1:
            sub = df.xs(field_name, axis=1, level=1)
        elif field_name in lvl0:
            sub = df.xs(field_name, axis=1, level=0)
        else:
            return pd.DataFrame()
    else:
        sub = df.copy()
    sub = sub.apply(pd.to_numeric, errors="coerce")
    sub.index = pd.to_datetime(sub.index)
    sub = sub.sort_index()
    keep = [s for s in symbols if s in sub.columns]
    return sub.loc[:, keep] if keep else pd.DataFrame(index=sub.index)


def _get_index_tracker_dataset(
    registry: dict[str, Any], start_date: str | None, end_date: str | None
) -> tuple[pd.DataFrame, pd.DataFrame, float, pd.Series | None]:
    from src.data.access.live_helpers import load_live_history

    base_level = float(registry.get("base_level", 25500.0))
    constituents = registry.get("constituents", [])
    symbols = [c["symbol"] for c in constituents]
    index_code = str(registry.get("index_code", "HSI")).strip()

    today = date.today()
    s_ts = pd.to_datetime(start_date) if start_date else pd.to_datetime(today - timedelta(days=30))
    e_ts = pd.to_datetime(end_date) if end_date else pd.to_datetime(today)
    if s_ts > e_ts:
        s_ts, e_ts = e_ts, s_ts

    dates = pd.date_range(start=s_ts, end=e_ts, freq="B")
    if len(dates) < 2:
        dates = pd.date_range(end=e_ts, periods=30, freq="B")

    s_str = s_ts.strftime("%Y-%m-%d")
    e_str = e_ts.strftime("%Y-%m-%d")
    cache_key = f"{index_code}_{s_str}_{e_str}"

    # Short-TTL in-process cache to avoid redundant MariaDB reads on filter/view toggles
    now_mono = _time.monotonic()
    with _INDEX_DATASET_CACHE_LOCK:
        cached_entry = _INDEX_DATASET_CACHE.get(cache_key)
        if cached_entry is not None and (now_mono - cached_entry[0]) < _INDEX_DATASET_CACHE_TTL_SECONDS:
            return cached_entry[1]

    index_sym = get_index_bloomberg_ticker(index_code)
    real_index_series: pd.Series | None = None

    # 1. Canonical UnifiedDAO lookup for headline index price series (MariaDB-first, offline-safe)
    for allow_ing, prio in ((False, None), (True, ("public_market",))):
        if real_index_series is not None:
            break
        try:
            dao_res = load_live_history(
                unified_dao,
                symbols=(index_sym,),
                start=dates[0].date(),
                end=dates[-1].date(),
                fields=("close_price",),
                allow_ingest=allow_ing,
                provider_priority=prio,
            )
            dao_df = getattr(dao_res, "data", None)
            idx_frame = _extract_dao_field_frame(dao_df, "close_price", [index_sym])
            if not idx_frame.empty and index_sym in idx_frame.columns:
                idx_ser = idx_frame[index_sym].dropna()
                if len(idx_ser) >= 2 and int(idx_ser.nunique()) >= 2:
                    real_index_series = idx_ser
                    base_level = float(real_index_series.iloc[0])
        except Exception:
            pass

    # 2. Constituent prices & volumes via UnifiedDAO (canonical MariaDB-first + public_market-only delta ingest)
    #    Strictly consumes ZERO Bloomberg API quota.
    if symbols:
        try:
            const_res = load_live_history(
                unified_dao,
                symbols=tuple(symbols),
                start=dates[0].date(),
                end=dates[-1].date(),
                fields=("close_price", "volume"),
                allow_ingest=True,
                provider_priority=("public_market",),
            )
            const_df = getattr(const_res, "data", None)
            const_p_pivot = _extract_dao_field_frame(const_df, "close_price", symbols)
            const_v_pivot = _extract_dao_field_frame(const_df, "volume", symbols)
            if not const_p_pivot.empty:
                const_p_pivot = const_p_pivot.ffill().bfill()
                if not const_v_pivot.empty:
                    const_v_pivot = const_v_pivot.reindex(index=const_p_pivot.index, columns=const_p_pivot.columns).ffill()
                else:
                    const_v_pivot = pd.DataFrame(np.nan, index=const_p_pivot.index, columns=const_p_pivot.columns)
                if not const_p_pivot.dropna(how="all").empty:
                    dao_source = str(getattr(const_res, "source", None) or "canonical_db")
                    dao_status_obj = getattr(const_res, "status", None)
                    dao_status = getattr(dao_status_obj, "value", str(dao_status_obj)) if dao_status_obj is not None else "VALID"
                    const_p_pivot.attrs["dao_source"] = dao_source
                    const_p_pivot.attrs["dao_status"] = dao_status
                    const_v_pivot.attrs["dao_source"] = dao_source
                    const_v_pivot.attrs["dao_status"] = dao_status
                    result = (const_p_pivot, const_v_pivot, base_level, real_index_series)
                    with _INDEX_DATASET_CACHE_LOCK:
                        _INDEX_DATASET_CACHE[cache_key] = (_time.monotonic(), result)
                    return result
        except Exception as exc:
            logger.warning("UnifiedDAO constituent load failed for %s: %s", index_code, exc)

    # 3. Fail closed (Zero-Mock Policy: never synthesize constituent prices or volume spikes)
    empty_p, empty_v = _empty_unavailable_tracker_series()
    return empty_p, empty_v, base_level, real_index_series


def _build_kpi_ribbon(
    attr_res: dict[str, Any],
    breadth_res: dict[str, Any],
    surges: list[dict[str, Any]],
    conc_res: dict[str, Any],
    point72_metrics: dict[str, Any] | None = None,
) -> html.Div:
    pts_delta = attr_res.get("total_index_points_delta", 0.0)
    ret_pct = attr_res.get("total_index_return_pct", 0.0)
    start_lvl = attr_res.get("index_start_level", 20000.0)
    end_lvl = attr_res.get("index_end_level", start_lvl + pts_delta)
    start_d = attr_res.get("actual_start_date", attr_res.get("start_date", ""))
    end_d = attr_res.get("actual_end_date", attr_res.get("end_date", ""))

    adv = breadth_res.get("advancers", 0)
    dec = breadth_res.get("decliners", 0)
    ad_ratio = breadth_res.get("ad_ratio", 1.0)
    ma50_pct = breadth_res.get("pct_above_50d_ma", 50.0)

    div_flag = breadth_res.get("divergence_flag", "NEUTRAL")
    if div_flag == "BEARISH_DIVERGENCE":
        div_badge = dbc.Badge("⚠️ Bearish Divergence", color="danger", className="p-2")
    elif div_flag == "BULLISH_DIVERGENCE":
        div_badge = dbc.Badge("🚀 Bullish Divergence", color="success", className="p-2")
    elif float(ret_pct) <= -2.0 and float(ad_ratio) < 0.75:
        div_badge = dbc.Badge("⚠️ Broad Risk-Off / Weak Breadth", color="warning", className="p-2")
    elif float(ret_pct) >= 2.0 and float(ad_ratio) > 1.35:
        div_badge = dbc.Badge("📈 Broad Participation Rally", color="success", className="p-2")
    else:
        div_badge = dbc.Badge("✅ Breadth Aligned", color="info", className="p-2")

    is_masking = conc_res.get("is_masking_alert", False)
    masking_alert = (
        dbc.Alert(
            conc_res.get("masking_summary", "🚨 Index Masking Detected"),
            color="danger",
            className="mt-2 mb-0 py-2",
        )
        if is_masking
        else None
    )

    pts_color = "text-success" if pts_delta >= 0 else "text-danger"

    cards = dbc.Row([
        dbc.Col(
            dbc.Card(
                dbc.CardBody([
                    html.Small(f"INDEX LEVEL ({start_d} -> {end_d})", className="text-muted text-uppercase"),
                    html.H4(f"{start_lvl:,.1f} -> {end_lvl:,.1f}", className="text-light"),
                    html.Small(f"{pts_delta:+.1f} pts ({ret_pct:+.2f}%)", className=f"{pts_color} fw-bold"),
                ]),
                className="bg-dark border-secondary",
            ),
            md=3, sm=6, className="mb-2",
        ),
        dbc.Col(
            dbc.Card(
                dbc.CardBody([
                    html.Small("ADVANCERS vs DECLINERS", className="text-muted"),
                    html.H4(f"{adv} Adv : {dec} Dec", className="text-light"),
                    html.Small(f"A/D Ratio: {ad_ratio:.2f}", className="text-muted"),
                ]),
                className="bg-dark border-secondary",
            ),
            md=3, sm=6, className="mb-2",
        ),
        dbc.Col(
            dbc.Card(
                dbc.CardBody([
                    html.Small("% ABOVE 50D MA", className="text-muted"),
                    html.H4(f"{ma50_pct:.1f}%", className="text-light"),
                    html.Small("Medium-Term Breadth", className="text-muted"),
                ]),
                className="bg-dark border-secondary",
            ),
            md=2, sm=6, className="mb-2",
        ),
        dbc.Col(
            dbc.Card(
                dbc.CardBody([
                    html.Small("VOLUME SURGES", className="text-muted"),
                    html.H4(f"🔥 {len(surges)} Driver(s)", className="text-warning"),
                    html.Small("Unusual Heavy Turnover", className="text-muted"),
                ]),
                className="bg-dark border-secondary",
            ),
            md=2, sm=6, className="mb-2",
        ),
        dbc.Col(
            dbc.Card(
                dbc.CardBody([
                    html.Small("BREADTH REGIME", className="text-muted"),
                    html.Div(div_badge, className="mt-1"),
                ]),
                className="bg-dark border-secondary",
            ),
            md=2, sm=6, className="mb-2",
        ),
    ])

    items = []
    # Context & concentration badge strip (when populated by attribution)
    if attr_res.get("region") or attr_res.get("weight_coverage_pct"):
        reg_lbl = attr_res.get("region", "")
        ccy_lbl = attr_res.get("currency", "")
        cnt = attr_res.get("constituent_count", 0)
        tot_cnt = attr_res.get("total_constituent_count", cnt)
        wt_cov = attr_res.get("weight_coverage_pct", 0.0)
        eff_n = conc_res.get("effective_n", 0.0)
        top5 = conc_res.get("top_5_ratio", 0.0)
        ctx_badges = [
            dbc.Badge(f"{reg_lbl} · {ccy_lbl}" if ccy_lbl else str(reg_lbl), color="primary", className="me-2"),
            dbc.Badge(f"Coverage: {cnt}/{tot_cnt} stocks ({wt_cov:.1f}% index wt)", color="secondary", className="me-2"),
        ]
        if eff_n:
            ctx_badges.append(dbc.Badge(f"Effective N: {eff_n:.1f}", color="dark", className="border border-secondary me-2"))
        if top5:
            ctx_badges.append(dbc.Badge(f"Top 5 Wt: {top5:.1f}%", color="dark", className="border border-secondary me-2"))
        dao_src = attr_res.get("dao_source")
        if dao_src:
            ctx_badges.append(dbc.Badge(f"DAO: {dao_src}", color="success" if "canonical" in str(dao_src) else "info", className="me-2"))
        items.append(html.Div(ctx_badges, className="mb-2 d-flex flex-wrap align-items-center"))
    items.append(cards)
    if masking_alert:
        items.append(masking_alert)
    if point72_metrics:
        p72 = point72_metrics
        p72_badges = render_point72_kpi_badges(
            alpha_annualized=float(p72.get("alpha_annualized", 0.0)),
            beta=float(p72.get("beta", 1.0)),
            days_to_cover=p72.get("days_to_cover"),
            borrow_tier=str(p72.get("borrow_tier", "Feed Unavailable")),
            squeeze_risk_score=p72.get("squeeze_risk_score"),
            borrow_rate_bps=p72.get("borrow_rate_bps"),
            borrow_available=bool(p72.get("borrow_available", False)),
            benchmark_label=str(p72.get("benchmark_label", "Index Benchmark")),
        )
        items.append(p72_badges)
    return html.Div(items)


def _build_waterfall_figure(
    constituent_table: list[dict[str, Any]],
    total_pts: float,
    top_n: int = 10,
    view_mode: str = "movers",
    sector_summary: list[dict[str, Any]] | None = None,
    weight_coverage_pct: float = 100.0,
) -> go.Figure:
    """Build exact waterfall chart decomposing headline point move across constituents or sectors."""
    if view_mode == "sector" and sector_summary:
        x = [s["sector"][:18] for s in sector_summary]
        y = [s["point_contribution"] for s in sector_summary]
        measure = ["relative"] * len(x)
        title = "Sector-Level Index Point Attribution (Waterfall)"
    else:
        pos = [r for r in sorted(constituent_table, key=lambda x: x["point_contribution"], reverse=True) if r["point_contribution"] > 0][:top_n]
        neg = [r for r in sorted(constituent_table, key=lambda x: x["point_contribution"]) if r["point_contribution"] < 0][:top_n]
        selected_syms = {r["symbol"] for r in pos + neg}
        other_pts = sum(r["point_contribution"] for r in constituent_table if r["symbol"] not in selected_syms)

        x = [r["name"][:14] for r in pos] + [r["name"][:14] for r in neg]
        y = [r["point_contribution"] for r in pos] + [r["point_contribution"] for r in neg]
        measure = ["relative"] * len(x)

        if len(constituent_table) > len(x):
            x.append("Other Stocks")
            y.append(round(other_pts, 4))
            measure.append("relative")
        title = f"Top {top_n * 2} Movers Index Point Attribution (Waterfall)"

    # Tracking & compounding residual drift to guarantee exact mathematical closure
    sum_constituents = sum(y)
    residual = round(total_pts - sum_constituents, 4)
    if abs(residual) >= 0.05:
        drift_label = "Uncovered Tail / Drift" if float(weight_coverage_pct) < 95.0 else "Divisor Drift"
        x.append(drift_label)
        y.append(residual)
        measure.append("relative")

    x.append("Net Move")
    y.append(round(total_pts, 4))
    measure.append("total")

    fig = go.Figure(
        go.Waterfall(
            name="Attribution",
            orientation="v",
            measure=measure,
            x=x,
            textposition="outside",
            text=[f"{v:+.1f}" if m == "relative" else f"{v:+.1f}" for v, m in zip(y, measure)],
            y=y,
            connector={"line": {"color": "rgb(63, 63, 63)"}},
            decreasing={"marker": {"color": "#ff5252"}},
            increasing={"marker": {"color": "#00e676"}},
            totals={"marker": {"color": "#00e5ff"}},
        )
    )
    fig.update_layout(
        title=dict(text=title, x=0.02, y=0.96, font=dict(size=14)),
        template="plotly_dark",
        height=380,
        margin=dict(l=40, r=20, t=54, b=65),
    )
    return fig


def _build_sector_treemap_figure(sector_summary: list[dict[str, Any]]) -> go.Figure:
    labels = [s["sector"] for s in sector_summary]
    values = [s["weight_pct"] for s in sector_summary]
    colors = [s["point_contribution"] for s in sector_summary]
    text = [f"Weight: {s['weight_pct']:.1f}%<br>Points: {s['point_contribution']:+.1f}" for s in sector_summary]

    fig = go.Figure(
        go.Treemap(
            labels=labels,
            parents=[""] * len(labels),
            values=values,
            text=text,
            hoverinfo="label+text",
            marker=dict(
                colors=colors,
                colorscale="RdYlGn",
                cmid=0.0,
                colorbar=dict(title="Pt Contrib"),
                showscale=True,
            ),
        )
    )
    fig.update_layout(
        title="Sector Breakdown & Point Attribution Treemap",
        template="plotly_dark",
        height=380,
        margin=dict(l=10, r=10, t=40, b=10),
    )
    return fig


def _build_breadth_overlay_figure(
    breadth_res: dict[str, Any],
    price_df: pd.DataFrame,
    index_level: float,
    weights_map: dict[str, float] | None = None,
    index_level_series: pd.Series | None = None,
) -> go.Figure:
    from plotly.subplots import make_subplots

    ad_line = breadth_res.get("ad_line", pd.Series(dtype=float))
    dates = list(price_df.index.strftime("%Y-%m-%d"))

    if index_level_series is not None and len(index_level_series) == len(dates):
        daily_idx_pts = index_level_series
    elif weights_map:
        daily_idx_pts = compute_index_level_series(price_df, weights_map, index_level)
    else:
        daily_idx_pts = pd.Series([index_level] * len(dates), index=price_df.index)

    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_trace(
        go.Scatter(
            x=dates,
            y=ad_line.values if len(ad_line) == len(dates) else [0] * len(dates),
            name="Cumulative A/D Line",
            line=dict(color="#00e5ff", width=2),
        ),
        secondary_y=False,
    )
    fig.add_trace(
        go.Scatter(
            x=dates,
            y=daily_idx_pts.values if len(daily_idx_pts) == len(dates) else [index_level] * len(dates),
            name="Index Level",
            line=dict(color="#ff9100", width=2),
            hovertemplate="%{x}: %{y:,.2f} pts<extra></extra>",
        ),
        secondary_y=True,
    )
    fig.update_layout(
        title=dict(text=f"A/D Line vs Index Level ({dates[0]} → {dates[-1]})", x=0.02, y=0.96, font=dict(size=13)),
        template="plotly_dark",
        height=360,
        margin=dict(l=45, r=48, t=52, b=58),
        legend=dict(orientation="h", yanchor="top", y=-0.16, xanchor="center", x=0.5),
    )
    fig.update_yaxes(title_text="Net A/D (Constituents)", secondary_y=False)
    fig.update_yaxes(title_text="Index Points", secondary_y=True)
    return fig


def _build_constituent_table_data(
    attr_res: dict[str, Any],
    surges: list[dict[str, Any]],
    selected_sectors: list[str] | None,
    selected_tags: list[str] | None,
    vol_zscores: dict[str, float] | None = None,
) -> list[dict[str, Any]]:
    surge_syms = {s["symbol"]: s["z_score"] for s in surges}
    vol_map = vol_zscores or {}
    table = attr_res.get("constituent_table", [])
    def _finite_or_none(val: Any) -> float | None:
        if val is None or isinstance(val, bool):
            return None
        try:
            f = float(val)
            return f if np.isfinite(f) else None
        except (TypeError, ValueError):
            return None

    rows = []
    for r in table:
        sec = r.get("sector", "Unknown")
        tags = r.get("category_tags", [])
        if selected_sectors and sec not in selected_sectors:
            continue
        if selected_tags and not any(t in tags for t in selected_tags):
            continue
        sym = r["symbol"]
        z = _finite_or_none(surge_syms.get(sym, vol_map.get(sym, 0.0)))
        is_surge = sym in surge_syms or (z is not None and z >= 2.0)

        rows.append({
            "symbol": sym,
            "name": r.get("name", sym),
            "sector": sec,
            "tags": ", ".join(tags),
            "weight_pct": _finite_or_none(r.get("weight_pct", 0.0)),
            "start_price": _finite_or_none(r.get("price_start")),
            "end_price": _finite_or_none(r.get("price_end")),
            "return_pct": _finite_or_none(r.get("return_pct")),
            "point_contribution": _finite_or_none(r.get("point_contribution", 0.0)),
            "vol_z_score": z,
            "surge_flag": "🔥 SURGE" if is_surge else "Normal",
        })
    rows.sort(key=lambda x: abs(x["point_contribution"] or 0.0), reverse=True)
    return rows


@callback(
    Output("eq-global-pulse-container", "children"),
    Input("eq-index-region-filter", "value"),
    Input("eq-index-calc-btn", "n_clicks"),
    prevent_initial_call=False,
)
def render_global_benchmarks_pulse(region, n_clicks):
    """Render cross-regional Global Benchmarks Pulse grid from MariaDB daily_prices (offline-safe)."""
    try:
        sel_region = None if not region or str(region).strip().lower() == "all" else str(region).strip()
        meta = list_available_indices(region=sel_region)
        if not meta:
            return dbc.Alert("No governed equity indices found in config/indices.", color="warning", className="mb-0")

        tickers = tuple(dict.fromkeys(m["bloomberg_ticker"] for m in meta))
        from src.data.access.live_helpers import load_live_history
        res = load_live_history(
            unified_dao,
            symbols=tickers,
            start=date.today() - timedelta(days=400),
            end=date.today(),
            fields=("close_price",),
            allow_ingest=False,
        )
        df = getattr(res, "data", None)
        if isinstance(df, pd.DataFrame) and isinstance(df.columns, pd.MultiIndex):
            try:
                df = df.xs("close_price", axis=1, level=1)
            except Exception:
                df = df.droplevel(1, axis=1)
        if not isinstance(df, pd.DataFrame):
            df = pd.DataFrame()

        rows = compute_global_index_overview(meta, df)
        col_defs = [
            {"field": "region", "headerName": "REGION", "pinned": "left", "minWidth": 82, "maxWidth": 95},
            {"field": "index_code", "headerName": "CODE", "pinned": "left", "minWidth": 85, "maxWidth": 100},
            {"field": "index_name", "headerName": "INDEX", "minWidth": 185, "tooltipField": "index_name"},
            {"field": "bloomberg_ticker", "headerName": "TICKER", "minWidth": 115},
            {"field": "currency", "headerName": "CCY", "minWidth": 62, "maxWidth": 72},
            {"field": "level", "headerName": "LEVEL", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "minWidth": 95, "valueFormatter": {"function": "params.value == null ? '—' : Number(params.value).toLocaleString(undefined, {minimumFractionDigits: 2, maximumFractionDigits: 2})"}},
            {"field": "chg_1d_pct", "headerName": "1D %", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "cellRenderer": "StitchPnlCell", "minWidth": 82, "valueFormatter": {"function": "params.value == null ? '—' : (Number(params.value) >= 0 ? '+' : '') + Number(params.value).toFixed(2)"}},
            {"field": "chg_5d_pct", "headerName": "5D %", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "cellRenderer": "StitchPnlCell", "minWidth": 82, "valueFormatter": {"function": "params.value == null ? '—' : (Number(params.value) >= 0 ? '+' : '') + Number(params.value).toFixed(2)"}},
            {"field": "chg_1m_pct", "headerName": "1M %", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "cellRenderer": "StitchPnlCell", "minWidth": 82, "valueFormatter": {"function": "params.value == null ? '—' : (Number(params.value) >= 0 ? '+' : '') + Number(params.value).toFixed(2)"}},
            {"field": "chg_ytd_pct", "headerName": "YTD %", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "cellRenderer": "StitchPnlCell", "minWidth": 85, "valueFormatter": {"function": "params.value == null ? '—' : (Number(params.value) >= 0 ? '+' : '') + Number(params.value).toFixed(2)"}},
            {"field": "vol_20d_pct", "headerName": "20D VOL %", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "minWidth": 90, "valueFormatter": {"function": "params.value == null ? '—' : Number(params.value).toFixed(1)"}},
            {"field": "dist_52w_high_pct", "headerName": "VS 52W HI %", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "cellRenderer": "StitchPnlCell", "minWidth": 102, "valueFormatter": {"function": "params.value == null ? '—' : (Number(params.value) >= 0 ? '+' : '') + Number(params.value).toFixed(2)"}},
            {"field": "as_of", "headerName": "AS OF", "minWidth": 100},
        ]
        grid_height = min(360, max(165, 42 + 30 * len(rows)))
        return html.Div([
            create_ag_grid(
                rows,
                id="eq-global-pulse-grid",
                title="Global Equity Benchmarks Pulse (Click any row to drill into attribution)",
                height=grid_height,
                pagination=False,
                floating_filter=False,
                quick_filter=False,
                csv_filename="global_equity_benchmarks_pulse.csv",
                column_defs=col_defs,
                dash_grid_options={"rowSelection": "single"},
            )
        ])
    except Exception as exc:
        return dbc.Alert(f"Global benchmarks pulse unavailable: {exc}", color="warning", className="mb-0")


@callback(
    Output("eq-index-selector", "options"),
    Output("eq-index-selector", "value"),
    Input("eq-index-region-filter", "value"),
    Input("eq-global-pulse-grid", "selectedRows"),
    State("eq-index-selector", "value"),
    prevent_initial_call=True,
)
def sync_index_selector_by_region_or_pulse(region, selected_rows, current_code):
    """Filter target index dropdown by region, or drill into clicked Global Pulse row."""
    ctx = dash.callback_context
    trig = ctx.triggered[0]["prop_id"].split(".")[0] if ctx.triggered else ""

    if trig == "eq-global-pulse-grid" and selected_rows:
        clicked_code = selected_rows[0].get("index_code")
        if clicked_code:
            sel_region = None if not region or str(region).strip().lower() == "all" else str(region).strip()
            opts = _index_dropdown_options(sel_region)
            if not any(o["value"] == clicked_code for o in opts):
                opts = _index_dropdown_options(None)
            return opts, clicked_code

    sel_region = None if not region or str(region).strip().lower() == "all" else str(region).strip()
    opts = _index_dropdown_options(sel_region)
    valid_vals = [o["value"] for o in opts]
    new_val = current_code if current_code in valid_vals else (valid_vals[0] if valid_vals else "HSI")
    return opts, new_val


@callback(
    Output("eq-index-sector-filter", "options"),
    Output("eq-index-sector-filter", "value"),
    Output("eq-index-tag-filter", "options"),
    Output("eq-index-tag-filter", "value"),
    Input("eq-index-selector", "value"),
    prevent_initial_call=True,
)
def sync_sector_and_tag_filters_for_index(index_code):
    """Refresh sector & category-tag filter options from the selected index's governed registry."""
    code = index_code or "HSI"
    return _index_sector_options(code), [], _index_tag_options(code), []


@callback(
    Output("eq-whatif-slider-0", "value"),
    Output("eq-whatif-slider-1", "value"),
    Output("eq-whatif-slider-2", "value"),
    Output("eq-whatif-slider-3", "value"),
    Output("eq-whatif-slider-4", "value"),
    Input("eq-whatif-input-0", "value"),
    Input("eq-whatif-input-1", "value"),
    Input("eq-whatif-input-2", "value"),
    Input("eq-whatif-input-3", "value"),
    Input("eq-whatif-input-4", "value"),
    Input("eq-whatif-stress-btn", "n_clicks"),
    Input("eq-whatif-reset-btn", "n_clicks"),
    Input("eq-whatif-rally-btn", "n_clicks"),
    prevent_initial_call=True,
)
def sync_what_if_inputs_to_sliders(i0, i1, i2, i3, i4, stress_clicks, reset_clicks, rally_clicks):
    ctx = dash.callback_context
    trig = ctx.triggered[0]["prop_id"].split(".")[0] if ctx.triggered else ""
    if trig == "eq-whatif-stress-btn":
        return -5.0, -5.0, -5.0, -5.0, -5.0
    if trig == "eq-whatif-reset-btn":
        return 0.0, 0.0, 0.0, 0.0, 0.0
    if trig == "eq-whatif-rally-btn":
        return 5.0, 5.0, 5.0, 5.0, 5.0
    def _clamp(v):
        try:
            return max(-10.0, min(10.0, float(v)))
        except Exception:
            return 0.0
    return _clamp(i0), _clamp(i1), _clamp(i2), _clamp(i3), _clamp(i4)


@callback(
    Output("eq-whatif-label-0", "children"),
    Output("eq-whatif-label-1", "children"),
    Output("eq-whatif-label-2", "children"),
    Output("eq-whatif-label-3", "children"),
    Output("eq-whatif-label-4", "children"),
    Input("eq-index-selector", "value"),
    prevent_initial_call=False,
)
def sync_what_if_slider_labels(index_code):
    labels = get_what_if_slider_labels(index_code or "HSI")
    return labels[0], labels[1], labels[2], labels[3], labels[4]


@callback(
    Output("eq-what-if-output", "children"),
    Input("eq-index-selector", "value"),
    Input("eq-whatif-slider-0", "value"),
    Input("eq-whatif-slider-1", "value"),
    Input("eq-whatif-slider-2", "value"),
    Input("eq-whatif-slider-3", "value"),
    Input("eq-whatif-slider-4", "value"),
    prevent_initial_call=False,
)
def update_what_if_simulator(index_code, shock0, shock1, shock2, shock3, shock4):
    try:
        reg = load_index_registry(index_code or "HSI")
        base_level = float(reg.get("base_level", 20000.0))
        try:
            idx_sym = get_index_bloomberg_ticker(str(index_code or "HSI").strip())
            if idx_sym:
                from src.data.access.live_helpers import load_live_history
                res_idx = load_live_history(
                    unified_dao,
                    symbols=(idx_sym,),
                    start=date.today() - timedelta(days=30),
                    end=date.today(),
                    fields=("close_price",),
                    allow_ingest=False,
                )
                df_idx = getattr(res_idx, "data", None)
                if isinstance(df_idx, pd.DataFrame) and not df_idx.empty:
                    if isinstance(df_idx.columns, pd.MultiIndex):
                        try:
                            df_idx = df_idx.xs("close_price", axis=1, level=1)
                        except Exception:
                            df_idx = df_idx.droplevel(1, axis=1)
                    col_s = df_idx[idx_sym] if idx_sym in df_idx.columns else df_idx.iloc[:, 0]
                    s_idx = pd.to_numeric(col_s, errors="coerce").dropna()
                    if not s_idx.empty and float(s_idx.iloc[-1]) > 0:
                        base_level = float(s_idx.iloc[-1])
        except Exception:
            pass
        top5 = sorted(reg.get("constituents", []), key=lambda c: c.get("weight_pct", 0.0), reverse=True)[:5]
        shocks = [shock0 or 0.0, shock1 or 0.0, shock2 or 0.0, shock3 or 0.0, shock4 or 0.0]

        weights_map = {c["symbol"]: float(c.get("weight_pct", 0.0)) for c in top5}
        constituent_shocks = {c["symbol"]: float(s) for c, s in zip(top5, shocks)}

        delta_pts = simulate_what_if_impact(base_level, constituent_shocks, weights_map)
        new_level = base_level + delta_pts
        delta_pct = (delta_pts / base_level) * 100.0

        is_pos = delta_pts >= 0
        color_class = "text-success" if is_pos else "text-danger"

        breakdown_items = []
        for c, s in zip(top5, shocks):
            sym = c["symbol"]
            w = c.get("weight_pct", 0.0)
            pts_i = base_level * (w / 100.0) * (s / 100.0)
            breakdown_items.append(
                html.Span(
                    f"{c.get('name', sym)} ({s:+.1f}%): {pts_i:+.1f} pts | ",
                    className="small text-muted me-2",
                )
            )

        return dbc.Card(
            dbc.CardBody([
                dbc.Row([
                    dbc.Col([
                        html.H6("Simulated Point Impact", className="text-muted small"),
                        html.H4(f"{delta_pts:+.2f} pts ({delta_pct:+.2f}%)", className=color_class),
                    ], md=4, sm=12),
                    dbc.Col([
                        html.H6("Simulated Index Level", className="text-muted small"),
                        html.H4(f"{new_level:,.2f} pts", className="text-light"),
                    ], md=4, sm=12),
                    dbc.Col([
                        html.H6("Baseline Level", className="text-muted small"),
                        html.H4(f"{base_level:,.2f} pts", className="text-muted"),
                    ], md=4, sm=12),
                ], className="mb-2"),
                html.Div(breakdown_items, className="border-top border-secondary pt-2"),
            ]),
            className="bg-black border-secondary",
        )
    except Exception as e:
        return dbc.Alert(f"What-if simulation unavailable: {e}", color="warning")


@callback(
    Output("eq-index-kpi-container", "children"),
    Output("eq-waterfall-chart", "figure"),
    Output("eq-sector-treemap", "figure"),
    Output("eq-breadth-chart", "figure"),
    Output("eq-constituent-table", "rowData"),
    Input("eq-index-selector", "value"),
    Input("eq-index-date-range", "start_date"),
    Input("eq-index-date-range", "end_date"),
    Input("eq-index-sector-filter", "value"),
    Input("eq-index-tag-filter", "value"),
    Input("eq-index-calc-btn", "n_clicks"),
    Input("eq-waterfall-view-mode", "value"),
    prevent_initial_call=False,
)
def update_equity_index_tracker(
    index_code,
    start_date,
    end_date,
    selected_sectors,
    selected_tags,
    n_clicks,
    view_mode="movers",
):
    try:
        code = index_code or "HSI"
        registry = load_index_registry(code)
        price_df, vol_df, base_level, real_index_series = _get_index_tracker_dataset(registry, start_date, end_date)

        if price_df is None or price_df.empty:
            empty_fig = go.Figure().update_layout(
                template="plotly_dark",
                title=f"{code} Constituent Attribution — DataStatus.UNAVAILABLE",
                annotations=[dict(text="Live constituent history unavailable in Unified DAO / PublicMarketProvider", x=0.5, y=0.5, xref="paper", yref="paper", showarrow=False, font=dict(color="#94a3b8"))],
            )
            return (
                dbc.Alert(
                    f"DataStatus.UNAVAILABLE: Live constituent price & volume series for {code} are unavailable. "
                    "Synthetic harmonic constituent fallback is disabled under the Strict Zero-Mock Policy.",
                    color="warning",
                ),
                empty_fig,
                empty_fig,
                empty_fig,
                [],
            )

        s_date = str(start_date) if start_date else str(price_df.index[0].date())
        e_date = str(end_date) if end_date else str(price_df.index[-1].date())

        attr_res = compute_index_attribution(
            code,
            s_date,
            e_date,
            price_df,
            index_start_level=base_level,
            real_index_series=real_index_series,
        )
        breadth_res = compute_market_breadth(price_df)

        weights_map = {c["symbol"]: float(c.get("weight_pct", 0.0)) for c in registry.get("constituents", [])}
        point_contribs = {
            r["symbol"]: float(r.get("point_contribution", 0.0))
            for r in attr_res.get("constituent_table", [])
        }

        surges = detect_volume_surges(vol_df, weights_map, point_contribs)

        adv = breadth_res.get("advancers", 0)
        dec = breadth_res.get("decliners", 0)
        net_pts = attr_res.get("total_index_points_delta", 0.0)
        conc_res = compute_index_concentration(weights_map, point_contribs, adv, dec, net_pts)

        # Point72 single-stock residualization for lead index driver (zero fake borrow numbers)
        point72_metrics = None
        try:
            if real_index_series is not None and not real_index_series.empty and not price_df.empty:
                bench_ret = real_index_series.pct_change(fill_method=None).dropna()
                lead_sym = price_df.columns[0]
                stock_ret = price_df[lead_sym].pct_change(fill_method=None).dropna()
                if len(stock_ret) > 5 and len(bench_ret) > 5:
                    decomp = decompose_stock_return(stock_ret, bench_ret)
                    point72_metrics = {
                        "alpha_annualized": decomp["alpha_annualized"],
                        "beta": decomp["beta"],
                        "borrow_available": False,
                        "borrow_tier": "Feed Unavailable",
                        "benchmark_label": f"{code} Index ({lead_sym})",
                    }
        except Exception:
            pass

        vol_zscores = compute_constituent_vol_zscores(vol_df)
        attr_res["dao_source"] = price_df.attrs.get("dao_source")
        kpi_div = _build_kpi_ribbon(attr_res, breadth_res, surges, conc_res, point72_metrics=point72_metrics)
        waterfall_fig = _build_waterfall_figure(
            attr_res.get("constituent_table", []),
            net_pts,
            top_n=10,
            view_mode=view_mode or "movers",
            sector_summary=attr_res.get("sector_summary", []),
            weight_coverage_pct=float(attr_res.get("weight_coverage_pct", 100.0)),
        )
        treemap_fig = _build_sector_treemap_figure(attr_res.get("sector_summary", []))
        breadth_fig = _build_breadth_overlay_figure(
            breadth_res,
            price_df,
            base_level,
            weights_map=weights_map,
            index_level_series=attr_res.get("index_level_series"),
        )
        table_data = _build_constituent_table_data(attr_res, surges, selected_sectors, selected_tags, vol_zscores=vol_zscores)
        if index_code in (None, "HSI") and not selected_sectors and not selected_tags and table_data:
            try:
                import json
                cache_path = os.path.join(os.path.abspath(".dash_cache"), "equity_hsi_constituents.json")
                os.makedirs(os.path.dirname(cache_path), exist_ok=True)
                with open(cache_path, "w", encoding="utf-8") as f:
                    json.dump(table_data, f)
            except Exception:
                pass

        return kpi_div, waterfall_fig, treemap_fig, breadth_fig, table_data
    except Exception as e:
        empty_fig = go.Figure().update_layout(template="plotly_dark", title=f"Error: {e}")
        return (
            dbc.Alert(f"Index Tracker Attribution calculation error: {e}", color="warning"),
            empty_fig,
            empty_fig,
            empty_fig,
            [],
        )


