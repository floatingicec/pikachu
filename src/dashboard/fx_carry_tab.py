"""
fx_carry_tab.py — FX Carry Model Dashboard Tab

Displays FX carry analysis from the fx_carry_analysis SQL table:
- KPI panel with latest carry (bps) and vol-adjusted carry ratio per pair
- Bar chart of carry z-scores by pair (green/red)
- Time series of carry z-scores over the last year
- Carry trade drawdown monitor (long top-3 / short bottom-3 basket)
- Full data table with all metrics
"""
from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from sqlalchemy import create_engine, text

from src.core.cfg_base import sql_string
from src.dashboard.utils import apply_plotly_theme

_PAIRS: list[str] = [
    "EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "NZDUSD",
    "USDCAD", "USDCHF", "USDCNH", "USDSGD", "USDKRW", "USDINR",
]


@st.cache_data(ttl=600)
def _fetch_fx_carry_data() -> pd.DataFrame:
    """Load all fx_carry_analysis data from the database."""
    engine = create_engine(f"{sql_string}pikachu_v2")
    query = text("""
        SELECT pair, analysis_date, carry_bps, carry_zscore,
               fwd_zscore, basis_zscore
        FROM fx_carry_analysis
        ORDER BY analysis_date, pair
    """)
    with engine.connect() as conn:
        result = conn.execute(query)
        df = pd.DataFrame(result.fetchall(), columns=result.keys())
    if df.empty:
        return df
    df["analysis_date"] = pd.to_datetime(df["analysis_date"], errors="coerce")
    # Convert decimal columns to numeric (DB returns decimal.Decimal / NULL objects)
    for col in ["carry_bps", "carry_zscore", "fwd_zscore", "basis_zscore"]:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    return df


def _compute_basket_pnl(
    df: pd.DataFrame,
    top_n: int = 3,
    bottom_n: int = 3,
) -> pd.Series:
    """Compute cumulative basket P&L: long top-N / short bottom-N by carry_zscore.

    Each day, go long the *top_n* pairs with highest carry_zscore and short
    the *bottom_n* with lowest. Equal-weight, daily rebalance.
    Uses z-score level as a proxy for pair ranking signal strength.
    """
    pivot = df.pivot_table(
        index="analysis_date", columns="pair", values="carry_zscore"
    )
    daily_pnl = pd.Series(0.0, index=pivot.index)

    for date, row in pivot.iterrows():
        valid = row.dropna().sort_values()
        if len(valid) < top_n + bottom_n:
            continue
        short_pairs = valid.head(bottom_n)
        long_pairs = valid.tail(top_n)
        weights = pd.Series(0.0, index=row.index)
        for p in long_pairs.index:
            weights[p] = 1.0 / top_n
        for p in short_pairs.index:
            weights[p] = -1.0 / bottom_n
        daily_pnl[date] = (weights * row).sum()

    return daily_pnl.cumsum()


def _compute_drawdowns(pnl: pd.Series) -> pd.DataFrame:
    """Compute drawdown series from cumulative P&L."""
    running_max = pnl.expanding().max()
    drawdown = pnl - running_max
    return pd.DataFrame({
        "cumulative_pnl": pnl,
        "running_max": running_max,
        "drawdown": drawdown,
    })


def _render_kpi_panel(df: pd.DataFrame) -> None:
    """Render KPI metrics: latest carry (bps) and vol-adjusted carry ratio."""
    latest = df.loc[df.groupby("pair")["analysis_date"].idxmax()].copy()
    latest = latest.set_index("pair")

    for pair in _PAIRS:
        if pair not in latest.index:
            continue
        pair_df = df[df["pair"] == pair]["carry_bps"].dropna()
        if len(pair_df) < 21:
            continue
        carry_vol = pair_df.diff().rolling(21).std().iloc[-1]
        latest.loc[pair, "vol_adj_carry_ratio"] = (
            latest.loc[pair, "carry_bps"] / carry_vol if pd.notna(carry_vol) and carry_vol != 0 else None
        )

    st.markdown("### Key Metrics")
    cols = st.columns(4)
    for i, pair in enumerate(_PAIRS):
        if pair not in latest.index:
            with cols[i % 4]:
                st.metric(pair, "—")
            continue
        row = latest.loc[pair]
        carry = row.get("carry_bps")
        vol_adj = row.get("vol_adj_carry_ratio")
        carry_str = f"{carry:.1f}" if pd.notna(carry) else "—"
        delta_str = f"vol-adj: {vol_adj:.2f}" if pd.notna(vol_adj) else None
        with cols[i % 4]:
            st.metric(pair, carry_str, delta=delta_str)


def _render_zscore_bar_chart(df: pd.DataFrame) -> None:
    """Bar chart of latest carry z-scores by pair, green (positive) / red (negative)."""
    latest = df.loc[df.groupby("pair")["analysis_date"].idxmax()].copy()
    latest = latest.dropna(subset=["carry_zscore"])
    if latest.empty:
        st.info("No carry z-score data.")
        return

    latest = latest.sort_values("carry_zscore")
    colors = ["#00c853" if v >= 0 else "#ff1744" for v in latest["carry_zscore"]]
    fig = go.Figure()
    fig.add_trace(go.Bar(
        x=latest["pair"],
        y=latest["carry_zscore"],
        marker_color=colors,
        text=latest["carry_zscore"].round(2),
        textposition="outside",
    ))
    apply_plotly_theme(fig)
    fig.update_layout(
        title="Latest Carry Z-Score by Pair",
        yaxis_title="Carry Z-Score",
        height=350,
        margin=dict(l=40, r=20, t=30, b=40),
    )
    fig.add_hline(y=0, line_dash="solid", line_color="#78909c")
    st.plotly_chart(fig, width="stretch")


def _render_zscore_time_series(df: pd.DataFrame) -> None:
    """Time series of carry z-scores over the last 12 months."""
    cutoff = df["analysis_date"].max() - pd.DateOffset(years=1)
    recent = df[df["analysis_date"] >= cutoff].copy()
    if recent.empty:
        st.info("Insufficient history for time series.")
        return

    fig = go.Figure()
    colors = ["#4361ee", "#00d4ff", "#00f5d4", "#ff6b6b", "#ffbe0b",
              "#a3afbf", "#f72585", "#4cc9f0", "#f8961e", "#90be6d", "#7209b7"]
    for idx, pair in enumerate(_PAIRS):
        pair_df = recent[recent["pair"] == pair].dropna(subset=["carry_zscore"])
        if pair_df.empty:
            continue
        fig.add_trace(go.Scatter(
            x=pair_df["analysis_date"],
            y=pair_df["carry_zscore"],
            mode="lines",
            name=pair,
            line=dict(width=1.5, color=colors[idx % len(colors)]),
        ))
    apply_plotly_theme(fig)
    fig.update_layout(
        title="Carry Z-Score Time Series (Last 12 Months)",
        yaxis_title="Carry Z-Score",
        height=400,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        margin=dict(l=40, r=20, t=30, b=40),
    )
    fig.add_hline(y=0, line_dash="solid", line_color="#78909c")
    st.plotly_chart(fig, width="stretch")


def _render_drawdown_monitor(df: pd.DataFrame) -> None:
    """Carry trade drawdown with peak-to-trough shading."""
    pnl = _compute_basket_pnl(df)
    if pnl.empty:
        st.info("Insufficient data to compute drawdown.")
        return

    dd_df = _compute_drawdowns(pnl)

    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=dd_df.index,
        y=dd_df["cumulative_pnl"],
        mode="lines",
        name="Cumulative P&L",
        line=dict(color="#4361ee", width=2),
    ))
    fig.add_trace(go.Scatter(
        x=dd_df.index,
        y=dd_df["drawdown"],
        mode="lines",
        name="Drawdown",
        line=dict(color="#ff1744", width=1),
        fill="tozeroy",
        fillcolor="rgba(255, 23, 68, 0.15)",
    ))
    apply_plotly_theme(fig)
    fig.update_layout(
        title="Carry Trade Drawdown (Long Top-3 / Short Bottom-3)",
        yaxis_title="Cumulative Z-Score P&L",
        height=400,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        margin=dict(l=40, r=20, t=30, b=40),
    )
    st.plotly_chart(fig, width="stretch")


def render_fx_carry_tab() -> None:
    """Render the FX Carry Model dashboard tab."""
    st.markdown("### FX Carry Model")
    st.markdown(
        "*Carry analysis, z-score monitor, and carry trade drawdown tracking "
        "from the fx_carry_analysis table*"
    )
    st.markdown("---")

    refresh = st.button("Refresh Data", type="primary", key="fx_carry_refresh")

    with st.spinner("Loading FX carry data..."):
        df = _fetch_fx_carry_data()

    if df.empty:
        st.warning("No data available in `fx_carry_analysis` table.")
        return

    st.success(
        f"Loaded {len(df):,} rows across {df['pair'].nunique()} pairs "
        f"(latest: {df['analysis_date'].max().date()})"
    )

    _render_kpi_panel(df)
    st.markdown("---")

    col_left, col_right = st.columns(2)
    with col_left:
        _render_zscore_bar_chart(df)
    with col_right:
        _render_zscore_time_series(df)

    st.markdown("---")
    _render_drawdown_monitor(df)
    st.markdown("---")

    st.markdown("### Full Data Table")
    display = df.sort_values(["analysis_date", "pair"], ascending=[False, True])
    st.dataframe(
        display,
        column_config={
            "pair": "Pair",
            "analysis_date": st.column_config.DateColumn("Trade Date"),
            "carry_bps": st.column_config.NumberColumn("Carry (bps)", format="%.1f"),
            "carry_zscore": st.column_config.NumberColumn("Carry Z-Score", format="%.2f"),
            "fwd_zscore": st.column_config.NumberColumn("Fwd Z-Score", format="%.2f"),
            "basis_zscore": st.column_config.NumberColumn("Basis Z-Score", format="%.2f"),
        },
        hide_index=True,
        width="stretch",
        height=400,
    )
