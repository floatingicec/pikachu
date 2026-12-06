from __future__ import annotations

import datetime as dt
import json
import math
import time
from typing import Any

import dash_bootstrap_components as dbc
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from dash import Input, Output, dcc, html
from sqlalchemy import text

from src.dash_app.app import app
from src.dash_app.components.perspective_grid import PerspectiveDataTable
from src.data import unified_dao
from src.data.access.types import AccessPolicy

_SCORECARD_CACHE: dict[str, Any] = {"ts": 0.0, "df": pd.DataFrame(), "as_of": ""}
_CACHE_TTL_SEC = 120.0

_FX_UNIVERSE: tuple[tuple[str, str, bool], ...] = (
    ("EURUSD Curncy", "EUR/USD", False),
    ("USDJPY Curncy", "USD/JPY", True),
    ("GBPUSD Curncy", "GBP/USD", False),
    ("AUDUSD Curncy", "AUD/USD", False),
    ("USDCAD Curncy", "USD/CAD", True),
    ("USDCHF Curncy", "USD/CHF", True),
    ("USDCNH Curncy", "USD/CNH", True),
    ("USDKRW Curncy", "USD/KRW", True),
    ("USDSGD Curncy", "USD/SGD", True),
    ("USDTHB Curncy", "USD/THB", True),
)

_RATES_CURVES: tuple[tuple[str, str, str], ...] = (
    ("USD-OIS", "5Y", "USD OIS 5Y"),
    ("EUR-OIS", "5Y", "EUR ESTR 5Y"),
    ("SGD-OIS", "5Y", "SGD SORA 5Y"),
    ("INR-OFFSHORE", "5Y", "INR NDOIS 5Y"),
    ("CNY-3m-Offsh", "5Y", "CNH OIS 5Y"),
    ("JPY-OIS", "5Y", "JPY TONA 5Y"),
)


def _zscore_last(arr: np.ndarray, lookback: int = 252) -> float:
    sub = arr[-lookback:] if len(arr) > lookback else arr
    if len(sub) < 10:
        return 0.0
    sd = float(np.std(sub, ddof=1))
    if sd <= 1e-12:
        return 0.0
    return float((sub[-1] - np.mean(sub)) / sd)


def _fetch_policy_rates_map() -> dict[str, float]:
    """Pull latest front-end policy/OIS rates per currency from curve_objects for FX carry scores."""
    curve_ccy = {
        "USD-OIS": "USD",
        "EUR-OIS": "EUR",
        "SGD-OIS": "SGD",
        "INR-OFFSHORE": "INR",
        "CNY-3m-Offsh": "CNH",
        "JPY-OIS": "JPY",
        "GBP-OIS": "GBP",
        "AUD-OIS": "AUD",
        "CAD-OIS": "CAD",
        "CHF-OIS": "CHF",
        "KRW-OFFSHORE": "KRW",
        "THB-OFFSHORE": "THB",
    }
    rates: dict[str, float] = {}
    try:
        eng = unified_dao._get_components().query._canonical_store.engine
        keys = tuple(curve_ccy.keys())
        placeholders = ",".join(f"'{k}'" for k in keys)
        sql = (
            f"SELECT c.curve_key, c.tenor_rates FROM curve_objects c "
            f"INNER JOIN (SELECT curve_key, MAX(as_of_date) AS max_d FROM curve_objects WHERE curve_key IN ({placeholders}) GROUP BY curve_key) m "
            f"ON c.curve_key = m.curve_key AND c.as_of_date = m.max_d"
        )
        with eng.connect() as conn:
            for ck, raw_t in conn.execute(text(sql)).fetchall():
                td = json.loads(raw_t) if isinstance(raw_t, str) else raw_t
                if not isinstance(td, dict):
                    continue
                val = td.get("3M") or td.get("1M") or td.get("1Y")
                if val is not None:
                    rates[curve_ccy[str(ck)]] = float(val)
    except Exception:
        pass
    return rates


def build_live_rates_fx_scorecard(force_refresh: bool = False) -> tuple[pd.DataFrame, str]:
    """Build live Rates & FX Multivariate Scorecard from Unified DAO & canonical curve_objects."""
    now = time.monotonic()
    if not force_refresh and not _SCORECARD_CACHE["df"].empty and (now - _SCORECARD_CACHE["ts"]) < _CACHE_TTL_SEC:
        return _SCORECARD_CACHE["df"].copy(), str(_SCORECARD_CACHE["as_of"])

    now_utc = dt.datetime.now(dt.timezone.utc)
    end_d = dt.date.today()
    start_d = end_d - dt.timedelta(days=400)
    ccy_rates = _fetch_policy_rates_map()
    usd_rate = ccy_rates.get("USD", 4.30)

    rows: list[dict[str, Any]] = []
    latest_dates: list[str] = []

    # 1. FX Universe
    fx_syms = tuple(sym for sym, _, _ in _FX_UNIVERSE)
    try:
        res_fx = unified_dao.market.history(
            symbols=fx_syms,
            start=start_d,
            end=end_d,
            fields=("close_price",),
            policy=AccessPolicy.BACKTEST,
            knowledge_cutoff=now_utc,
        )
        fx_df = res_fx.data if res_fx is not None and res_fx.data is not None else pd.DataFrame()
    except Exception:
        fx_df = pd.DataFrame()

    if not fx_df.empty:
        for sym, label, usd_base in _FX_UNIVERSE:
            if sym not in fx_df.columns:
                continue
            ser = pd.to_numeric(fx_df[sym], errors="coerce").dropna()
            if len(ser) < 30:
                continue
            arr = ser.to_numpy(dtype=float)
            as_of = pd.Timestamp(ser.index[-1]).strftime("%Y-%m-%d")
            latest_dates.append(as_of)

            r20 = (arr[-1] / arr[-21] - 1.0) if len(arr) > 21 and arr[-21] > 0 else 0.0
            r60 = (arr[-1] / arr[-61] - 1.0) if len(arr) > 61 and arr[-61] > 0 else r20
            rets = np.diff(np.log(np.maximum(arr, 1e-9)))
            vol_20 = float(np.std(rets[-20:], ddof=1) * math.sqrt(252.0)) if len(rets) >= 20 else 0.08
            daily_vol = max(vol_20 / math.sqrt(252.0), 1e-4)
            mom_z = float(np.clip((0.5 * r20 / (daily_vol * math.sqrt(20.0)) + 0.5 * r60 / (daily_vol * math.sqrt(60.0))), -3.5, 3.5))
            val_z = float(np.clip(-_zscore_last(arr, 252), -3.5, 3.5))

            foreign_ccy = label.split("/")[1] if usd_base else label.split("/")[0]
            f_rate = ccy_rates.get(foreign_ccy)
            if f_rate is not None:
                carry_diff = (usd_rate - f_rate) if usd_base else (f_rate - usd_rate)
                carry_z = float(np.clip(carry_diff / 1.5, -3.0, 3.0))
            else:
                carry_z = 0.0

            combined = 0.45 * mom_z + 0.30 * carry_z + 0.25 * val_z
            signal = "LONG" if combined >= 0.35 else ("SHORT" if combined <= -0.35 else "NEUTRAL")
            # Risk size for $100k 1D 1-sigma daily VaR target
            size_m = round(0.10 / daily_vol, 2) if abs(combined) >= 0.2 else 0.0

            rows.append({
                "Class": "FX",
                "Asset": label,
                "Spot / Yield": f"{arr[-1]:.4f}",
                "Mom (Z)": round(mom_z, 2),
                "Carry (Z)": round(carry_z, 2),
                "Val (Z)": round(val_z, 2),
                "20D Vol": f"{vol_20 * 100:.2f}%",
                "Combined Score": round(combined, 3),
                "Signal": signal,
                "Risk Size": f"${size_m:.1f}M" if size_m > 0 else "Flat",
                "As-Of": as_of,
            })

    # 2. Rates Universe from canonical curve_objects
    try:
        eng = unified_dao._get_components().query._canonical_store.engine
        with eng.connect() as conn:
            for ck, tenor, r_label in _RATES_CURVES:
                c_rows = conn.execute(
                    text("SELECT as_of_date, tenor_rates FROM curve_objects WHERE curve_key = :ck ORDER BY as_of_date DESC LIMIT 260"),
                    {"ck": ck},
                ).fetchall()
                if len(c_rows) < 25:
                    continue
                pts = []
                slopes = []
                for d_val, raw_t in reversed(c_rows):
                    td = json.loads(raw_t) if isinstance(raw_t, str) else raw_t
                    if not isinstance(td, dict) or tenor not in td:
                        continue
                    y5 = float(td[tenor])
                    y1 = float(td.get("1Y") or td.get("3M") or y5)
                    pts.append((pd.Timestamp(d_val).strftime("%Y-%m-%d"), y5))
                    slopes.append(y5 - y1)
                if len(pts) < 25:
                    continue
                y_arr = np.asarray([p[1] for p in pts], dtype=float)
                s_arr = np.asarray(slopes, dtype=float)
                as_of = pts[-1][0]
                latest_dates.append(as_of)

                dy = np.diff(y_arr) * 100.0  # daily bps change
                vol_bp_day = max(float(np.std(dy[-20:], ddof=1)), 0.5) if len(dy) >= 20 else 3.0
                vol_bp_ann = vol_bp_day * math.sqrt(252.0)
                # Receive signal = yields falling (+), or high carry slope (+), or cheap high yield (+)
                chg20_bp = (y_arr[-1] - y_arr[-21]) * 100.0 if len(y_arr) > 21 else 0.0
                mom_z = float(np.clip(-chg20_bp / (vol_bp_day * math.sqrt(20.0)), -3.5, 3.5))
                carry_z = float(np.clip(s_arr[-1] / 0.75, -3.0, 3.0))
                val_z = float(np.clip(_zscore_last(y_arr, 252), -3.5, 3.5))
                combined = 0.40 * mom_z + 0.35 * carry_z + 0.25 * val_z
                signal = "RECEIVE" if combined >= 0.35 else ("PAY" if combined <= -0.35 else "NEUTRAL")
                dv01_k = round(100.0 / vol_bp_day, 1) if abs(combined) >= 0.2 else 0.0

                rows.append({
                    "Class": "Rates",
                    "Asset": r_label,
                    "Spot / Yield": f"{y_arr[-1]:.3f}%",
                    "Mom (Z)": round(mom_z, 2),
                    "Carry (Z)": round(carry_z, 2),
                    "Val (Z)": round(val_z, 2),
                    "20D Vol": f"{vol_bp_ann:.1f} bp",
                    "Combined Score": round(combined, 3),
                    "Signal": signal,
                    "Risk Size": f"${dv01_k:.0f}k/bp" if dv01_k > 0 else "Flat",
                    "As-Of": as_of,
                })
    except Exception:
        pass

    df_out = pd.DataFrame(rows)
    if not df_out.empty:
        df_out = df_out.sort_values("Combined Score", key=lambda s: s.abs(), ascending=False).reset_index(drop=True)
    max_as_of = max(latest_dates) if latest_dates else "UNAVAILABLE"
    _SCORECARD_CACHE.update({"ts": now, "df": df_out.copy(), "as_of": max_as_of})
    return df_out, max_as_of


def layout():
    return html.Div([
        dbc.Row([
            dbc.Col([
                html.H4("Cross-Asset Rates & FX Multivariate Scorecard", className="text-info mb-1"),
                html.P("Live z-scored Momentum, Carry, and Mean-Reversion signals sized for $100k 1D 1σ risk budget.", className="text-muted small mb-0"),
            ], md=7),
            dbc.Col([
                html.Div(id="rfx-asof-badge", className="text-md-end mt-2 mt-md-0")
            ], md=5),
        ], className="mb-3 align-items-center"),
        dbc.Card([
            dbc.CardBody([
                dbc.Row([
                    dbc.Col([
                        html.Label("Asset Class", className="small fw-bold"),
                        dbc.RadioItems(
                            id="rfx-class-filter",
                            options=[
                                {"label": "All (FX + Rates)", "value": "All"},
                                {"label": "FX", "value": "FX"},
                                {"label": "Rates", "value": "Rates"},
                            ],
                            value="All",
                            inline=True,
                        ),
                    ], md=5),
                    dbc.Col([
                        html.Label("Min |Combined Score|", className="small fw-bold"),
                        dcc.Slider(id="rfx-min-score", min=0.0, max=1.5, step=0.1, value=0.0, marks={0: "0", 0.5: "0.5", 1.0: "1.0", 1.5: "1.5"}),
                    ], md=5),
                    dbc.Col([
                        html.Label(" ", className="d-block"),
                        dbc.Button("🔄 Refresh Signals", id="rfx-refresh-btn", color="primary", size="sm", className="w-100"),
                    ], md=2),
                ], className="align-items-center")
            ])
        ], className="mb-3 shadow-sm"),
        dcc.Loading(html.Div(id="rfx-scorecard-content")),
    ], className="p-3")


@app.callback(
    Output("rfx-scorecard-content", "children"),
    Output("rfx-asof-badge", "children"),
    Input("rfx-class-filter", "value"),
    Input("rfx-min-score", "value"),
    Input("rfx-refresh-btn", "n_clicks"),
    prevent_initial_call=False,
)
def update_rates_fx_scorecard(class_filter="All", min_score=0.0, n_clicks=0):
    ctx_trig = ""
    try:
        from dash import callback_context
        ctx_trig = callback_context.triggered[0]["prop_id"] if callback_context.triggered else ""
    except Exception:
        pass
    force = "rfx-refresh-btn" in str(ctx_trig)
    df, as_of = build_live_rates_fx_scorecard(force_refresh=force)
    if df.empty:
        return (
            dbc.Alert("DataStatus.UNAVAILABLE: No canonical FX or Rates history returned from Unified DAO.", color="warning"),
            dbc.Badge("Feed Unavailable", color="warning", className="p-2"),
        )

    sub = df.copy()
    if class_filter and class_filter != "All":
        sub = sub[sub["Class"] == class_filter]
    thresh = float(min_score or 0.0)
    if thresh > 0:
        sub = sub[sub["Combined Score"].abs() >= thresh]

    badge = dbc.Badge(f"⚡ LIVE UNIFIED DAO · As-Of {as_of} · {len(sub)} Active Signals", color="success", className="p-2")
    if sub.empty:
        return dbc.Alert("No signals match current filter criteria.", color="info"), badge

    colors = ["#00e676" if s > 0.35 else ("#ff5252" if s < -0.35 else "#94a3b8") for s in sub["Combined Score"]]
    fig = go.Figure(go.Bar(
        x=sub["Asset"],
        y=sub["Combined Score"],
        marker_color=colors,
        text=[f"{v:+.2f}" for v in sub["Combined Score"]],
        textposition="outside",
    ))
    fig.add_hline(y=0.35, line_dash="dot", line_color="#00e676")
    fig.add_hline(y=-0.35, line_dash="dot", line_color="#ff5252")
    fig.update_layout(template="plotly_dark", title="Multivariate Combined Signal Convictions (Z-Score)", yaxis_title="Combined Score", height=320, margin=dict(l=40, r=20, t=45, b=40))

    table = PerspectiveDataTable(
        data=sub.to_dict("records"),
        columns=[{"name": c, "id": c} for c in sub.columns],
        style_table={"overflowX": "auto"},
        style_header={"backgroundColor": "#222", "color": "white", "fontWeight": "bold"},
        style_cell={"backgroundColor": "#111", "color": "white", "textAlign": "right", "padding": "8px"},
        style_cell_conditional=[{"if": {"column_id": c}, "textAlign": "left"} for c in ("Class", "Asset", "Signal", "As-Of")],
        page_size=20,
    )
    return html.Div([dcc.Graph(figure=fig, className="mb-3"), table]), badge


