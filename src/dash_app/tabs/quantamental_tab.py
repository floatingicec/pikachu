from __future__ import annotations

import datetime as dt
import dash
from dash import html, dcc, dash_table, Input, Output, State, callback, no_update
import dash_bootstrap_components as dbc
import numpy as np
import pandas as pd
import plotly.graph_objects as go

from src.dash_app.components.perspective_grid import PerspectiveDataTable
from src.data import dao, unified_dao
from src.data.access import AccessPolicy
from src.analytics.dao_views import close_history


def _safe_data(res):
    if hasattr(res, "require_usable"):
        return res.require_usable()
    if hasattr(res, "data") and res.data is not None:
        return res.data
    return pd.DataFrame()


def _resilient_close_panel(symbols: list[str], start: dt.datetime, end: dt.datetime) -> pd.DataFrame:
    """Fetch wide close_price panel cleanly, tolerating individual missing symbols."""
    try:
        df = _safe_data(close_history(symbols, start=start, end=end))
        if df is not None and not df.empty:
            return df.sort_index()
    except Exception:
        pass

    cols = {}
    for sym in symbols:
        try:
            sub = _safe_data(close_history([sym], start=start, end=end))
            if sub is not None and not sub.empty:
                if sym in sub.columns:
                    cols[sym] = pd.to_numeric(sub[sym], errors="coerce")
                else:
                    cols[sym] = pd.to_numeric(sub.iloc[:, 0], errors="coerce")
        except Exception:
            continue
    return pd.DataFrame(cols).sort_index() if cols else pd.DataFrame()


def _build_vintage_comparison_view():
    """Render real canonical macro indicator history and equity momentum/nowcast proxies."""
    sections = [
        dbc.Alert(
            "Canonical Macro & Market Nowcast (Unified DAO). Unrevised Bloomberg PIT consensus EPS revision feeds require live BQL; no synthetic revision series are shown.",
            color="info",
            className="py-2 small mb-3",
        )
    ]

    # 1. Real Canonical Macro Indicators from DAO
    cn_df = pd.DataFrame()
    try:
        res = unified_dao.datasets.load(
            "macro.indicators.history",
            filters={"country_code": "CN", "start_date": dt.date.today() - dt.timedelta(days=1500)},
        )
        cn_df = _safe_data(res)
    except Exception:
        cn_df = pd.DataFrame()

    if cn_df is not None and not cn_df.empty and {"report_date", "indicator_code", "metric_value"}.issubset(cn_df.columns):
        piv = cn_df.pivot_table(index="report_date", columns="indicator_code", values="metric_value", aggfunc="last")
        piv.index = pd.to_datetime(piv.index, errors="coerce")
        piv = piv[piv.index.notna()].sort_index()
        fig = go.Figure()
        colors = {"CN_CORE_CPI_YOY": "#00d2ff", "CN_PPI_RM_YOY": "#ff9800", "CN_M2_YOY_PCT": "#10b981", "CN_FAI_YTD_YOY_PCT": "#a855f7"}
        for col in ("CN_CORE_CPI_YOY", "CN_PPI_RM_YOY", "CN_M2_YOY_PCT", "CN_FAI_YTD_YOY_PCT"):
            if col in piv.columns:
                s = pd.to_numeric(piv[col], errors="coerce").dropna()
                fig.add_trace(go.Scatter(x=s.index, y=s.values, mode="lines+markers", name=col, line=dict(color=colors.get(col, "#94a3b8"), width=2)))
        fig.update_layout(
            title=f"Canonical Macro Releases Trajectory (As-Of {str(piv.index.max())[:10]})",
            height=340,
            template="plotly_dark",
            yaxis_title="YoY (%) / Level",
        )
        sections.append(dcc.Graph(figure=fig))

        summary_rows = []
        for col in piv.columns:
            s = pd.to_numeric(piv[col], errors="coerce").dropna()
            if len(s) >= 2:
                summary_rows.append({
                    "Indicator": str(col),
                    "As-Of": str(s.index.max())[:10],
                    "Latest": round(float(s.iloc[-1]), 2),
                    "Prior": round(float(s.iloc[-2]), 2),
                    "1-Print Chg (pp)": round(float(s.iloc[-1] - s.iloc[-2]), 2),
                    "Trailing 12M Mean": round(float(s.tail(12).mean()), 2),
                })
        if summary_rows:
            s_df = pd.DataFrame(summary_rows)
            sections.append(html.H6("Canonical Macro Release Audit", className="mt-3 mb-2 text-light"))
            sections.append(PerspectiveDataTable(
                data=s_df.to_dict("records"),
                columns=[{"name": c, "id": c} for c in s_df.columns],
                style_header={"backgroundColor": "#222222", "color": "white", "fontWeight": "bold"},
                style_cell={"backgroundColor": "#111111", "color": "white", "textAlign": "left", "padding": "6px"},
                page_size=10,
            ))

    # 2. Canonical Market Nowcast (Equities & Benchmarks)
    nowcast_syms = ["SPX Index", "NDX Index", "NVDA US Equity", "AAPL US Equity", "MSFT US Equity"]
    px_df = _resilient_close_panel(nowcast_syms, dt.datetime.now() - dt.timedelta(days=260), dt.datetime.now())
    if not px_df.empty:
        nc_rows = []
        for sym in nowcast_syms:
            if sym not in px_df.columns:
                continue
            s = pd.to_numeric(px_df[sym], errors="coerce").dropna()
            if len(s) < 25:
                continue
            r1m = (s.iloc[-1] / s.iloc[-22] - 1.0) * 100.0 if len(s) >= 22 else 0.0
            r3m = (s.iloc[-1] / s.iloc[-64] - 1.0) * 100.0 if len(s) >= 64 else r1m
            vol = s.pct_change().dropna().tail(60).std(ddof=1) * np.sqrt(252.0) * 100.0
            nc_rows.append({
                "Asset": sym,
                "As-Of": str(s.index.max())[:10],
                "Spot": round(float(s.iloc[-1]), 2),
                "1M Nowcast Ret (%)": round(float(r1m), 2),
                "3M Nowcast Ret (%)": round(float(r3m), 2),
                "60D Vol (%)": round(float(vol), 2),
            })
        if nc_rows:
            nc_df = pd.DataFrame(nc_rows)
            sections.append(html.H6("Equity & Index Market-Implied Momentum Nowcast", className="mt-4 mb-2 text-light"))
            sections.append(PerspectiveDataTable(
                data=nc_df.to_dict("records"),
                columns=[{"name": c, "id": c} for c in nc_df.columns],
                style_header={"backgroundColor": "#222222", "color": "white", "fontWeight": "bold"},
                style_cell={"backgroundColor": "#111111", "color": "white", "textAlign": "left", "padding": "6px"},
                page_size=10,
            ))

    if len(sections) == 1:
        sections.append(dbc.Alert("DataStatus.UNAVAILABLE: No canonical macro indicator or market history available in DAO.", color="warning"))
    return html.Div(sections)


def _create_vintage_layout():
    return html.Div([
        html.H5("Vintage Data & Nowcasting"),
        html.P("Canonical macro indicator releases paired with live equity momentum/volatility nowcasts.", className="text-muted"),
        dbc.Button("Reload Vintage Data", id="q-vintage-btn", color="primary", className="mb-3"),
        dcc.Loading([html.Div(
            dbc.Alert("Loading canonical macro vintage & momentum nowcast...", color="secondary", className="py-2 small"),
            id="q-vintage-output",
        )]),
    ])


def _create_macro_beta_layout():
    asset_class_map = {
        "US Equities (SPX)": "SPX Index",
        "Nasdaq 100 (NDX)": "NDX Index",
        "NVIDIA (NVDA)": "NVDA US Equity",
        "US 10Y Treasuries": "USGG10YR Index",
        "EURUSD": "EURUSD Curncy",
        "Gold (XAU)": "XAU Curncy",
    }
    return html.Div([
        html.H5("Macro-to-Asset Translation (Orthogonal Multi-Factor Beta)"),
        html.P("Regresses target asset daily returns against independent macro/market factors (no self-regression) with OLS R² and t-statistics.", className="text-muted"),
        dbc.Row([
            dbc.Col([html.Label("Asset Class"), dbc.Select(id="q-beta-asset", options=[{"label": k, "value": v} for (k, v) in asset_class_map.items()], value="SPX Index")], width=4),
            dbc.Col([html.Label("Lookback Window (Months)"), dcc.Slider(id="q-beta-lookback", min=12, max=60, step=12, value=36, marks={12: "1Y", 36: "3Y", 60: "5Y"})], width=4),
            dbc.Col([dbc.Button("Calculate Betas", id="q-beta-btn", color="primary", className="mt-4")], width=4),
        ], className="mb-4"),
        dcc.Loading([html.Div(id="q-beta-output")]),
    ])


def _create_fundamental_rank_layout():
    return html.Div([
        html.H5("Cross-Sectional Quantitative & Sovereign Factor Ranking"),
        html.P("Ranks sovereign rates AND equity/cross-asset factor leaders by Value, Quality/Low-Vol, and Momentum Z-scores via Unified DAO.", className="text-muted"),
        dbc.Button("Generate Rankings", id="q-rank-btn", color="primary", className="mb-3"),
        dcc.Loading([html.Div(id="q-rank-output")]),
    ])


def layout():
    return dbc.Container([
        html.H2("🤖 Quantamental Engine", className="mb-4 text-primary"),
        html.P("Integrates canonical macro vintages, orthogonal macro factor betas, and cross-sectional multi-factor rankings.", className="lead text-muted"),
        dbc.Tabs([
            dbc.Tab(label="Vintage Data & Nowcasting", tab_id="quantamental-vintage-tab", children=[html.Div(_create_vintage_layout(), className="p-3 border border-top-0 rounded-bottom")]),
            dbc.Tab(label="Macro-to-Asset Translation", tab_id="quantamental-macro-beta-tab", children=[html.Div(_create_macro_beta_layout(), className="p-3 border border-top-0 rounded-bottom")]),
            dbc.Tab(label="Cross-Sectional Ranking", tab_id="quantamental-ranking-tab", children=[html.Div(_create_fundamental_rank_layout(), className="p-3 border border-top-0 rounded-bottom")]),
        ], active_tab="quantamental-vintage-tab"),
    ], fluid=True, className="mt-4")


@callback(Output("q-vintage-output", "children"), Input("q-vintage-btn", "n_clicks"), prevent_initial_call=False)
def compute_vintage(n_clicks):
    return _build_vintage_comparison_view()


@callback(
    Output("q-beta-output", "children"),
    Input("q-beta-btn", "n_clicks"),
    Input("q-beta-asset", "value"),
    State("q-beta-lookback", "value"),
    prevent_initial_call=False,
)
def compute_macro_betas(n_clicks, ticker, lookback=36):
    target = ticker or "SPX Index"
    lb_months = int(lookback or 36)
    end_date = dt.datetime.now()
    st_date = end_date - pd.DateOffset(months=lb_months)
    # Orthogonal macro factors (never regress target onto itself)
    factor_defs = [
        ("USGG2YR Index", "2Y Policy Rate (bp/100)", "diff", "#ff1744"),
        ("USGGBE10 Index", "10Y Inflation BE (bp/100)", "diff", "#ffa000"),
        ("DXY Curncy", "USD Factor (DXY %)", "pct", "#00d2ff"),
        ("HG1 Comdty", "Global Cyclicals (Copper %)", "pct", "#00c853"),
        ("VIX Index", "Equity Vol Regime (VIX pts)", "diff", "#a855f7"),
    ]
    factors = [(sym, lbl, mode, col) for sym, lbl, mode, col in factor_defs if sym != target]
    all_syms = [target] + [f[0] for f in factors]
    try:
        df_px = _resilient_close_panel(all_syms, st_date, end_date)
        if df_px.empty or target not in df_px.columns:
            return dbc.Alert(f"DataStatus.UNAVAILABLE: Market history unavailable for {target}.", color="warning")

        y_px = df_px[target].dropna()
        y_is_rate = any(k in target for k in ("USGG", "GDBR", "GJGB", "GUKG", "GCAN", "GSWISS"))
        y_ret = y_px.diff() if y_is_rate else y_px.pct_change()
        y_ret = y_ret.dropna()

        fig = go.Figure()
        ols_rows = []
        window = 60
        for sym, lbl, mode, color in factors:
            if sym not in df_px.columns:
                continue
            f_px = df_px[sym].dropna()
            f_ret = (f_px.diff() / 100.0) if mode == "diff" else f_px.pct_change()
            aligned = pd.concat([y_ret.rename("y"), f_ret.rename("x")], axis=1).dropna()
            if len(aligned) < 40:
                continue
            x = aligned["x"].to_numpy(dtype=float)
            y = aligned["y"].to_numpy(dtype=float)
            var_x = float(np.var(x, ddof=1))
            if var_x <= 1e-12:
                continue
            cov_xy = float(np.cov(x, y, ddof=1)[0, 1])
            beta = cov_xy / var_x
            corr = float(np.corrcoef(x, y)[0, 1])
            r2 = corr ** 2
            n_obs = len(x)
            t_stat = corr * np.sqrt(max(n_obs - 2, 1) / max(1.0 - r2, 1e-9))

            ols_rows.append({
                "Macro Factor": lbl,
                "Ticker": sym,
                "OLS Beta": round(beta, 3),
                "Correlation": round(corr, 3),
                "R²": round(r2, 3),
                "t-Stat": round(t_stat, 2),
                "Obs (Days)": n_obs,
            })

            roll_cov = aligned["y"].rolling(window, min_periods=20).cov(aligned["x"])
            roll_var = aligned["x"].rolling(window, min_periods=20).var().replace(0.0, np.nan)
            roll_beta = (roll_cov / roll_var).dropna()
            if not roll_beta.empty:
                fig.add_trace(go.Scatter(x=roll_beta.index, y=roll_beta.values, name=lbl, line=dict(color=color, width=2)))

        if not ols_rows:
            return dbc.Alert(f"Insufficient overlapping history to compute orthogonal macro betas for {target}.", color="warning")

        fig.update_layout(
            title=f"60D Rolling Orthogonal Macro Factor Betas for {target} (No Self-Regression)",
            height=400,
            template="plotly_dark",
            xaxis_title="Date",
            yaxis_title="Rolling Factor Beta",
        )
        fig.add_hline(y=0, line_dash="dash", line_color="#64748b")
        ols_df = pd.DataFrame(ols_rows).sort_values("R²", ascending=False)
        table = PerspectiveDataTable(
            data=ols_df.to_dict("records"),
            columns=[{"name": c, "id": c} for c in ols_df.columns],
            style_header={"backgroundColor": "#222222", "color": "white", "fontWeight": "bold"},
            style_cell={"backgroundColor": "#111111", "color": "white", "textAlign": "left", "padding": "6px"},
        )
        return html.Div([dcc.Graph(figure=fig, className="mb-3"), table])
    except Exception as e:
        return dbc.Alert(f"Error computing orthogonal macro betas: {e}", color="danger")


@callback(Output("q-rank-output", "children"), Input("q-rank-btn", "n_clicks"), prevent_initial_call=False)
def compute_rankings(n_clicks):
    sovereigns = {
        "US 10Y": "USGG10YR Index",
        "Germany 10Y": "GDBR10 Index",
        "Japan 10Y": "GJGB10 Index",
        "UK 10Y": "GUKG10 Index",
        "Canada 10Y": "GCAN10YR Index",
        "Switzerland 10Y": "GSWISS10 Index",
    }
    equities = ["NVDA US Equity", "AAPL US Equity", "MSFT US Equity", "SPX Index", "NDX Index", "HYG US Equity", "XAU Curncy"]
    end_dt = dt.datetime.now()
    start_dt = end_dt - dt.timedelta(days=300)
    try:
        all_tickers = list(sovereigns.values()) + equities
        df_px = _resilient_close_panel(all_tickers, start_dt, end_dt)
        if df_px.empty:
            return dbc.Alert("DataStatus.UNAVAILABLE: Canonical yield and equity data unavailable.", color="warning")

        sections = []

        # 1. Cross-Sectional Sovereign Yield Rankings
        sov_rows = []
        for country, ticker in sovereigns.items():
            if ticker not in df_px.columns:
                continue
            s = pd.to_numeric(df_px[ticker], errors="coerce").dropna()
            if len(s) < 22:
                continue
            cur_y = float(s.iloc[-1])
            mom_1m_bps = (cur_y - float(s.iloc[-22])) * 100.0
            mom_3m_bps = (cur_y - float(s.iloc[-64])) * 100.0 if len(s) >= 64 else mom_1m_bps
            sov_rows.append({
                "Sovereign": country,
                "Ticker": ticker,
                "Yield (%)": round(cur_y, 3),
                "1M Δ (bps)": round(mom_1m_bps, 1),
                "3M Δ (bps)": round(mom_3m_bps, 1),
                "As-Of": str(s.index.max())[:10],
            })
        if sov_rows:
            sov_df = pd.DataFrame(sov_rows)
            for col in ("Yield (%)", "1M Δ (bps)"):
                sd = float(sov_df[col].std(ddof=1)) if len(sov_df) > 1 else 0.0
                if sd > 1e-9:
                    sov_df[f"{col} (Z)"] = ((sov_df[col] - sov_df[col].mean()) / sd).round(2)
            sov_df = sov_df.sort_values("Yield (%)", ascending=False)
            sections.append(html.H6("G10 Sovereign 10Y Carry & Momentum Ranking", className="text-info mb-2"))
            sections.append(PerspectiveDataTable(
                data=sov_df.to_dict("records"),
                columns=[{"name": c, "id": c} for c in sov_df.columns],
                style_header={"backgroundColor": "#222222", "color": "white", "fontWeight": "bold"},
                style_cell={"backgroundColor": "#111111", "color": "white", "textAlign": "left", "padding": "6px"},
                page_size=10,
            ))

        # 2. Equity & Cross-Asset Factor Rankings (Value / Quality / Momentum)
        eq_rows = []
        for sym in equities:
            if sym not in df_px.columns:
                continue
            s = pd.to_numeric(df_px[sym], errors="coerce").dropna()
            if len(s) < 60:
                continue
            spot = float(s.iloc[-1])
            ret_1m = (spot / float(s.iloc[-22]) - 1.0) * 100.0 if len(s) >= 22 else 0.0
            ret_3m = (spot / float(s.iloc[-64]) - 1.0) * 100.0 if len(s) >= 64 else ret_1m
            ann_vol = float(s.pct_change().dropna().tail(60).std(ddof=1) * np.sqrt(252.0) * 100.0)
            ma200 = float(s.tail(200).mean())
            dist_ma = (spot / ma200 - 1.0) * 100.0 if ma200 > 0 else 0.0
            eq_rows.append({
                "Asset": sym,
                "Spot": round(spot, 2),
                "1M Mom (%)": round(ret_1m, 2),
                "3M Mom (%)": round(ret_3m, 2),
                "60D Vol (%)": round(ann_vol, 2),
                "Value (vs 200D MA%)": round(-dist_ma, 2),
                "Sharpe-Mom": round(ret_3m / max(ann_vol, 1.0), 2),
                "As-Of": str(s.index.max())[:10],
            })
        if eq_rows:
            eq_df = pd.DataFrame(eq_rows)
            for src_col, z_col in (("3M Mom (%)", "Mom (Z)"), ("Value (vs 200D MA%)", "Value (Z)"), ("60D Vol (%)", "LowVol (Z)")):
                sd = float(eq_df[src_col].std(ddof=1)) if len(eq_df) > 1 else 0.0
                if sd > 1e-9:
                    z = (eq_df[src_col] - eq_df[src_col].mean()) / sd
                    if z_col == "LowVol (Z)":
                        z = -z
                    eq_df[z_col] = z.round(2)
                else:
                    eq_df[z_col] = 0.0
            eq_df["Composite Rank Score"] = (0.45 * eq_df["Mom (Z)"] + 0.30 * eq_df["LowVol (Z)"] + 0.25 * eq_df["Value (Z)"]).round(2)
            eq_df = eq_df.sort_values("Composite Rank Score", ascending=False).reset_index(drop=True)
            eq_df.insert(0, "Rank", range(1, len(eq_df) + 1))

            fig_rank = go.Figure(go.Bar(
                x=eq_df["Asset"],
                y=eq_df["Composite Rank Score"],
                marker_color=["#00c853" if v >= 0 else "#ff5252" for v in eq_df["Composite Rank Score"]],
                text=[f"{v:+.2f}" for v in eq_df["Composite Rank Score"]],
                textposition="outside",
            ))
            fig_rank.update_layout(title="Multi-Factor Composite Ranking Score (Momentum + Low-Vol Quality + Value)", template="plotly_dark", height=320)
            sections.append(html.H6("Equity & Cross-Asset Multi-Factor Ranking", className="text-info mt-4 mb-2"))
            sections.append(PerspectiveDataTable(
                data=eq_df.to_dict("records"),
                columns=[{"name": c, "id": c} for c in eq_df.columns],
                style_header={"backgroundColor": "#222222", "color": "white", "fontWeight": "bold"},
                style_cell={"backgroundColor": "#111111", "color": "white", "textAlign": "left", "padding": "6px"},
                page_size=10,
            ))
            sections.append(dcc.Graph(figure=fig_rank, className="mt-3"))

        if not sections:
            return dbc.Alert("No usable sovereign or equity ranking data returned from DAO.", color="warning")
        return html.Div(sections)
    except Exception as e:
        return dbc.Alert(f"Error generating rankings: {e}", color="danger")
