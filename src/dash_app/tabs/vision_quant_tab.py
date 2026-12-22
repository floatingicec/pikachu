import datetime as dt
import logging
import os
import base64

logger = logging.getLogger(__name__)
import dash
from dash import html, dcc, dash_table, Input, Output, State, callback
import dash_bootstrap_components as dbc
import numpy as np
import pandas as pd
import plotly.graph_objects as go

from src.dash_app.app import background_callback_manager
from src.dash_app.components.perspective_grid import PerspectiveDataTable
from src.data import dao, unified_dao


class VisionQuantEngine:
    """Quantitative multi-factor scoring and canonical registry/market data engine for /vision-quant."""

    DEFAULT_UNIVERSE = ["NVDA US Equity", "AAPL US Equity", "MSFT US Equity", "SPX Index", "NDX Index", "HYG US Equity"]

    def get_assets_universe(self, tickers: list[str] | None = None) -> list[dict]:
        targets = list(tickers or self.DEFAULT_UNIVERSE)
        resolved = []
        for t in targets:
            meta = dao.registry.resolve_ticker(t)
            resolved.append({"ticker": t, "meta": meta})
        return resolved

    def compute_price_history(self, ticker: str, lookback: int = 252) -> pd.Series:
        from src.data.access.live_helpers import load_live_history

        end_dt = dt.date.today()
        start_dt = end_dt - dt.timedelta(days=int(lookback))
        res = load_live_history(
            dao,
            symbols=(ticker,),
            start=start_dt,
            end=end_dt,
            fields=("close_price",),
        )
        df = getattr(res, "data", res)
        if df is None or (hasattr(df, "empty") and df.empty):
            return pd.Series(dtype=float)
        if {"trade_date", "close_price"}.issubset(df.columns):
            sub = df.sort_values("trade_date")
            return pd.to_numeric(sub["close_price"], errors="coerce").dropna()
        col = ticker if ticker in df.columns else df.columns[0]
        return pd.to_numeric(df[col], errors="coerce").dropna()

    def compute_factor_scores(self, tickers: list[str] | None = None, lookback: int = 260) -> pd.DataFrame:
        universe = list(tickers or self.DEFAULT_UNIVERSE)
        end_dt = dt.date.today()
        start_dt = end_dt - dt.timedelta(days=int(lookback))
        bench_s = pd.Series(dtype=float)
        series_map: dict[str, pd.Series] = {}

        for sym in universe + (["SPX Index"] if "SPX Index" not in universe else []):
            try:
                from src.data.access.live_helpers import load_live_history

                res = load_live_history(unified_dao, symbols=(sym,), start=start_dt, end=end_dt, fields=("close_price",))
                df = getattr(res, "data", res)
                if df is None or getattr(df, "empty", True):
                    continue
                if {"trade_date", "close_price"}.issubset(df.columns):
                    sub = df.dropna(subset=["trade_date", "close_price"]).drop_duplicates("trade_date", keep="last")
                    s = pd.to_numeric(sub.set_index(pd.to_datetime(sub["trade_date"]))["close_price"], errors="coerce").sort_index().dropna()
                else:
                    col = sym if sym in df.columns else df.columns[0]
                    s = pd.to_numeric(df[col], errors="coerce").dropna()
                    s.index = pd.to_datetime(s.index)
                    s = s.sort_index()
                if len(s) >= 30:
                    series_map[sym] = s
            except Exception:
                continue

        if "SPX Index" in series_map:
            bench_s = series_map["SPX Index"].pct_change().dropna()

        rows = []
        for sym in universe:
            s = series_map.get(sym)
            if s is None or len(s) < 30:
                continue
            rets = s.pct_change().dropna()
            spot = float(s.iloc[-1])
            ret_1m = (spot / float(s.iloc[-22]) - 1.0) * 100.0 if len(s) >= 22 else 0.0
            ret_3m = (spot / float(s.iloc[-64]) - 1.0) * 100.0 if len(s) >= 64 else ret_1m
            vol_60d = float(rets.tail(60).std(ddof=1) * np.sqrt(252.0) * 100.0)
            ma200 = float(s.tail(200).mean())
            mean_rev_val = -(spot / ma200 - 1.0) * 100.0 if ma200 > 0 else 0.0

            beta_spx = 1.0
            if sym != "SPX Index" and not bench_s.empty:
                aligned = pd.concat([rets.rename("a"), bench_s.rename("b")], axis=1).dropna().tail(120)
                if len(aligned) >= 20 and float(aligned["b"].var(ddof=1)) > 1e-12:
                    beta_spx = float(aligned["a"].cov(aligned["b"]) / aligned["b"].var(ddof=1))

            rows.append({
                "Asset": sym,
                "Spot": round(spot, 2),
                "1M Ret (%)": round(ret_1m, 2),
                "3M Ret (%)": round(ret_3m, 2),
                "60D Vol (%)": round(vol_60d, 2),
                "Beta vs SPX": round(beta_spx, 2),
                "Value (vs 200D MA%)": round(mean_rev_val, 2),
                "As-Of": str(s.index.max())[:10],
            })

        if not rows:
            return pd.DataFrame()
        df_out = pd.DataFrame(rows)
        for src_col, z_col in (("3M Ret (%)", "Mom (Z)"), ("Value (vs 200D MA%)", "Value (Z)"), ("60D Vol (%)", "LowVol (Z)")):
            sd = float(df_out[src_col].std(ddof=1)) if len(df_out) > 1 else 0.0
            if sd > 1e-9:
                z = (df_out[src_col] - df_out[src_col].mean()) / sd
                if z_col == "LowVol (Z)":
                    z = -z
                df_out[z_col] = z.round(2)
            else:
                df_out[z_col] = 0.0
        df_out["Factor Score"] = (0.45 * df_out["Mom (Z)"] + 0.30 * df_out["LowVol (Z)"] + 0.25 * df_out["Value (Z)"]).round(2)
        return df_out.sort_values("Factor Score", ascending=False).reset_index(drop=True)


def _default_vision_chart():
    fig = go.Figure()
    fig.update_layout(
        title="OCR Feature Extraction Model Confidence",
        height=260,
        template="plotly_dark",
        annotations=[
            dict(
                text="Upload a chart image to extract OCR metrics,<br>or inspect Live Factor Scores on the right",
                xref="paper",
                yref="paper",
                x=0.5,
                y=0.5,
                showarrow=False,
                font=dict(size=12, color="#cbd5e1"),
            )
        ],
        margin=dict(l=30, r=20, t=40, b=30),
    )
    return fig


def _build_live_factor_panel(tickers: list[str] | None = None):
    try:
        df = VisionQuantEngine().compute_factor_scores(tickers=tickers)
    except Exception as exc:
        return dbc.Alert(f"Factor Scorer error: {exc}", color="danger")

    if df.empty:
        return dbc.Alert("DataStatus.UNAVAILABLE: Canonical market factor series unavailable in Unified DAO.", color="warning")

    fig = go.Figure(go.Bar(
        x=df["Asset"],
        y=df["Factor Score"],
        marker_color=["#00c853" if v >= 0 else "#ff5252" for v in df["Factor Score"]],
        text=[f"{v:+.2f}" for v in df["Factor Score"]],
        textposition="outside",
    ))
    fig.update_layout(
        title=f"Live Cross-Asset Multi-Factor Score & Beta Decomposition (As-Of {df['As-Of'].iloc[0]})",
        template="plotly_dark",
        height=310,
        yaxis_title="Composite Factor Score (Z)",
        margin=dict(l=40, r=20, t=45, b=40),
    )
    table = PerspectiveDataTable(
        data=df.to_dict("records"),
        columns=[{"name": c, "id": c} for c in df.columns],
        style_header={"backgroundColor": "#222222", "color": "white", "fontWeight": "bold"},
        style_cell={"backgroundColor": "#111111", "color": "white", "textAlign": "left", "padding": "6px"},
        page_size=10,
    )
    return html.Div([dcc.Graph(figure=fig, className="mb-3"), table])


def layout():
    universe_opts = [{"label": t, "value": t} for t in VisionQuantEngine.DEFAULT_UNIVERSE + ["EURUSD Curncy", "XAU Curncy"]]
    return dbc.Container([
        html.H3("Vision Quant Scorer & Factor Decomposition", className="text-info mb-1"),
        html.P("Combines live multi-factor equity/asset scoring (Momentum, Value, Low-Vol, SPX Beta) with chart OCR & Vision LLM analysis.", className="small text-muted mb-3"),
        dbc.Row([
            dbc.Col([
                dbc.Card([
                    dbc.CardHeader(html.H6("Chart Image OCR & Vision QA", className="mb-0 text-light")),
                    dbc.CardBody([
                        html.Div([
                            dcc.Upload(
                                id="vision-upload",
                                children=html.Div([
                                    "Drag and Drop or ",
                                    html.A("Select an Image", className="text-info fw-bold"),
                                ]),
                                style={
                                    "width": "100%",
                                    "padding": "28px 16px",
                                    "borderWidth": "2px",
                                    "borderStyle": "dashed",
                                    "borderRadius": "10px",
                                    "textAlign": "center",
                                    "margin": "0 0 16px 0",
                                    "position": "relative",
                                    "zIndex": 1,
                                    "cursor": "pointer",
                                },
                                multiple=False,
                            ),
                        ], style={"position": "relative", "zIndex": 1}),
                        html.Div([
                            dbc.Textarea(id="vision-prompt", placeholder="Ask a question about the image (optional)...", rows=3, className="mb-3"),
                            dbc.Button("Analyze Image", id="vision-submit-btn", color="primary", className="w-100"),
                        ], style={"position": "relative", "zIndex": 5}),
                        html.Div(id="vision-preview", className="mt-3"),
                        dcc.Loading(html.Div(id="vision-output", className="mt-3", children=dcc.Graph(figure=_default_vision_chart()))),
                    ]),
                ], className="bg-dark border-secondary h-100"),
            ], md=5),
            dbc.Col([
                dbc.Card([
                    dbc.CardHeader(html.H6("Live Quantitative Factor Scores & Beta Decomposition", className="mb-0 text-info")),
                    dbc.CardBody([
                        dbc.Row([
                            dbc.Col([
                                dcc.Dropdown(
                                    id="vision-factor-tickers",
                                    options=universe_opts,
                                    value=list(VisionQuantEngine.DEFAULT_UNIVERSE),
                                    multi=True,
                                    className="text-dark",
                                )
                            ], md=9),
                            dbc.Col([
                                dbc.Button("Run Factor Scorer", id="vision-factor-btn", color="success", className="w-100")
                            ], md=3),
                        ], className="mb-3 g-2"),
                        dcc.Loading(html.Div(
                            dbc.Alert("Loading live quantitative factor scores from Unified DAO...", color="secondary", className="py-2 small"),
                            id="vision-factor-output",
                        )),
                    ]),
                ], className="bg-dark border-secondary h-100"),
            ], md=7),
        ], className="g-3"),
    ], fluid=True, className="mt-4")


def render_vision_quant_tab():
    """Compatibility helper for unit tests."""
    return layout()


@callback(
    Output("vision-preview", "children"),
    Input("vision-upload", "contents"),
    State("vision-upload", "filename"),
    prevent_initial_call=False,
)
def update_preview(contents, filename):
    if contents is None:
        return html.Div()
    return html.Div([
        html.H6(f"Preview: {filename}", className="text-light"),
        html.Img(src=contents, style={"maxWidth": "100%", "maxHeight": "260px", "borderRadius": "5px"}),
    ])


@callback(
    Output("vision-factor-output", "children"),
    Input("vision-factor-btn", "n_clicks"),
    State("vision-factor-tickers", "value"),
    prevent_initial_call=False,
)
def update_factor_scores(n_clicks, tickers):
    return _build_live_factor_panel(tickers=tickers)


@callback(
    Output("vision-output", "children"),
    Input("vision-submit-btn", "n_clicks"),
    State("vision-upload", "contents"),
    State("vision-prompt", "value"),
    prevent_initial_call=True,
)
def analyze_image(n_clicks, contents, prompt):
    if not contents:
        return dbc.Alert(
            "No chart image uploaded yet. Upload a PNG/JPG chart above to run Vision LLM OCR, or use the Live Factor Scorer panel on the right.",
            color="warning",
        )
    if not prompt:
        prompt = "Extract all key financial metrics, axes, trends, and trading insights from this chart."

    try:
        try:
            from openai import OpenAI
        except (ImportError, ModuleNotFoundError, Exception) as exc:
            if "openai" in str(exc).lower() or isinstance(exc, (ImportError, ModuleNotFoundError)):
                return dbc.Alert(f"OpenAI package is not installed: {exc}", color="warning")
            raise
        from src.core.llm_profiles import get_active_profile, get_backup_profile, profile_to_provider_config
        from src.core.llm_providers import build_openai_compatible_http_client, normalize_openai_compatible_base_url

        profile = get_active_profile()
        config = profile_to_provider_config(profile)

        def _call_vision(prof_cfg, prof_dict):
            b_url = normalize_openai_compatible_base_url(prof_cfg.base_url) if prof_cfg.base_url else None
            k = prof_cfg.api_key or os.getenv("OPENAI_API_KEY", "dummy-key")
            m = prof_cfg.model or "gemini-3.7-flash-high"

            headers = {}
            if b_url and ("rosematcha" in b_url or "nas-cy" in b_url):
                cf_aig_auth = (os.getenv("CF_AIG_AUTHORIZATION") or "").strip()
                if cf_aig_auth:
                    headers["cf-aig-authorization"] = cf_aig_auth
                else:
                    logger.warning("CF_AIG_AUTHORIZATION env var is not set; omitting cf-aig-authorization header.")

            c_kwargs = {"api_key": k}
            if b_url:
                c_kwargs["base_url"] = b_url
                c_kwargs["http_client"] = build_openai_compatible_http_client(b_url, timeout=35.0)
                if headers:
                    c_kwargs["default_headers"] = headers

            c = OpenAI(**c_kwargs)
            res = c.chat.completions.create(
                model=m,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {"type": "image_url", "image_url": {"url": contents}},
                        ],
                    }
                ],
                max_tokens=prof_cfg.max_tokens or 1024,
                temperature=prof_cfg.temperature or 0.2,
            )
            return res.choices[0].message.content, prof_dict.get("name", "Active Profile"), m

        is_failover = False
        try:
            reply, used_engine, used_model = _call_vision(config, profile)
        except Exception as primary_err:
            backup = get_backup_profile()
            if backup and backup.get("name") != profile.get("name"):
                backup_cfg = profile_to_provider_config(backup)
                reply, used_engine, used_model = _call_vision(backup_cfg, backup)
                is_failover = True
            else:
                raise primary_err

        engine_label = f"Engine: {used_engine} (Backup Failover)" if is_failover else f"Engine: {used_engine}"

        return dbc.Alert([
            html.H5("Vision Agent Analysis", className="alert-heading"),
            html.Small(f"{engine_label} | Model: {used_model}", className="text-light d-block mb-2"),
            html.P(f"User Prompt: {prompt}"),
            html.Hr(),
            html.P(reply),
        ], color="info")

    except Exception as e:
        return dbc.Alert(f"API Error: {str(e)}", color="danger")
