"""
cfets_tab.py — CFETS Basket Tracker Dashboard Tab

Displays the implied CFETS (China Foreign Exchange Trade System) index
calculated from a 24-currency basket using daily FX spot rates.
"""
from __future__ import annotations

import pandas as pd
import numpy as np
import plotly.graph_objects as go
import streamlit as st

from src.dashboard.utils import apply_plotly_theme
from src.pricing.bfix_engine import BASKET_WEIGHTS
from src.dashboard.engines.cfets_engine import CFETSEngine

@st.cache_data(ttl=600)
def _fetch_raw_prices() -> pd.DataFrame:
    return CFETSEngine.fetch_raw_prices()


def _render_kpi_cards(index: pd.Series) -> None:
    """Render KPI cards: latest index level, daily change, YTD change."""
    latest = index.iloc[-1]

    if len(index) >= 2:
        prev = index.iloc[-2]
        daily_chg = latest - prev
        daily_pct = daily_chg / prev * 100
    else:
        daily_chg = np.nan
        daily_pct = np.nan

    ytd_start = index[index.index >= pd.Timestamp(f"{pd.Timestamp.today().year}-01-01")]
    if len(ytd_start) >= 2:
        ytd_chg = latest - ytd_start.iloc[0]
        ytd_pct = ytd_chg / ytd_start.iloc[0] * 100
    else:
        ytd_chg = np.nan
        ytd_pct = np.nan

    st.markdown("### Key Metrics")
    col1, col2, col3 = st.columns(3)
    col1.metric(
        "CFETS Index",
        f"{latest:.2f}",
        delta=f"{daily_chg:+.2f}" if not pd.isna(daily_chg) else None,
    )
    col2.metric(
        "Daily Change",
        f"{daily_chg:+.2f}" if not pd.isna(daily_chg) else "—",
        delta=f"{daily_pct:+.2f}%" if not pd.isna(daily_pct) else None,
    )
    col3.metric(
        "YTD Change",
        f"{ytd_chg:+.2f}" if not pd.isna(ytd_chg) else "—",
        delta=f"{ytd_pct:+.2f}%" if not pd.isna(ytd_pct) else None,
    )


def _render_weight_pie_chart() -> None:
    """Render a pie chart of CFETS basket weights."""
    weights = pd.Series(BASKET_WEIGHTS).sort_values(ascending=False)

    fig = go.Figure()
    fig.add_trace(go.Pie(
        labels=weights.index,
        values=weights.values,
        textinfo="label+percent",
        textposition="outside",
        hole=0.4,
    ))
    apply_plotly_theme(fig)
    fig.update_layout(
        title="CFETS Basket Weights",
        height=400,
        margin=dict(l=20, r=20, t=30, b=20),
        showlegend=False,
    )
    st.plotly_chart(fig, use_container_width=True)


def _render_contribution_table(
    rates_cny: pd.DataFrame,
    pivot: pd.DataFrame,
) -> None:
    """Render table with weight, latest rate, and contribution per currency."""
    valid = rates_cny.dropna(how="any")
    if valid.empty:
        st.info("Insufficient data for contribution table.")
        return

    latest_date = valid.index[-1]
    prev_date = valid.index[-2] if len(valid) > 1 else latest_date
    latest_cny = valid.loc[latest_date]
    prev_cny = valid.loc[prev_date]
    weights = pd.Series(BASKET_WEIGHTS)
    common = [c for c in latest_cny.index if c in weights.index]
    if not common:
        return
    weights = weights[common]
    base = valid[common].iloc[0]
    total_contrib = (latest_cny[common] / base * weights).sum()

    rows = []
    for ccy in common:
        symbol_map = CFETSEngine._get_symbol_map()
        symbol = symbol_map.get(ccy)
        rate_today = pivot.loc[latest_date, symbol] if symbol and symbol in pivot.columns else np.nan
        cny_rate = latest_cny[ccy]
        cny_prev = prev_cny[ccy]
        daily_pct = (cny_rate / cny_prev - 1) * 100 if cny_prev != 0 else np.nan
        contrib = weights[ccy] * (cny_rate / base[ccy]) / total_contrib * 100

        rows.append({
            "Currency": ccy,
            "Weight": f"{weights[ccy]*100:.2f}%",
            "FX Rate": f"{rate_today:.4f}" if not pd.isna(rate_today) else "—",
            "Cny Δ%": f"{daily_pct:+.3f}" if not pd.isna(daily_pct) else "—",
            "Idx Contrib": f"{contrib:.2f}%",
        })

    st.markdown("### Currency Contributions")
    st.dataframe(pd.DataFrame(rows), hide_index=True, width='stretch')


def _render_index_chart(index: pd.Series) -> None:
    """Render time series chart of the implied CFETS index."""
    if index.empty:
        st.info("No index data available.")
        return

    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=index.index,
        y=index.values,
        mode="lines",
        name="CFETS Index",
        line=dict(color="#4361ee", width=2),
    ))
    apply_plotly_theme(fig)
    fig.update_layout(
        title="Implied CFETS Index Time Series",
        yaxis_title="Index Level",
        height=400,
        margin=dict(l=40, r=20, t=30, b=40),
    )
    st.plotly_chart(fig, use_container_width=True)


def _render_correlation_heatmap(
    rates_cny: pd.DataFrame,
    index: pd.Series,
) -> None:
    """Render 21d rolling correlation heatmap between CFETS index and currencies."""
    valid = rates_cny.loc[index.index].dropna(how="any")
    if valid.empty or len(valid) < 22:
        st.info("Insufficient data for correlation heatmap (need 21+ days).")
        return

    returns = pd.DataFrame({"CFETS": index.ffill().pct_change()})
    symbol_map = CFETSEngine._get_symbol_map()
    for ccy in symbol_map:
        if ccy in valid.columns:
            returns[ccy] = valid[ccy].ffill().pct_change()
    returns = returns.dropna()

    recent = returns.tail(21)
    corr_matrix = recent.corr()

    fig = go.Figure(data=go.Heatmap(
        z=corr_matrix.values,
        x=corr_matrix.columns,
        y=corr_matrix.columns,
        colorscale="RdBu_r",
        zmin=-1,
        zmax=1,
        text=np.round(corr_matrix.values, 2),
        texttemplate="%{text}",
        textfont=dict(size=9),
    ))
    apply_plotly_theme(fig)
    fig.update_layout(
        title="21-Day Rolling Correlation Matrix",
        height=550,
        margin=dict(l=40, r=20, t=30, b=80),
    )
    st.plotly_chart(fig, use_container_width=True)


def render_cfets_tab() -> None:
    """Render the CFETS Basket Tracker dashboard tab."""
    st.markdown("### CFETS Basket Tracker")
    st.markdown(
        "*Implied CFETS index calculated from a 24-currency basket "
        "using daily FX spot rates*"
    )
    st.markdown("---")

    with st.spinner("Loading FX spot data..."):
        df = _fetch_raw_prices()

    if df.empty:
        st.warning(
            "No FX data available in `daily_prices` table. "
            "Check that Bloomberg data has been ingested."
        )
        return

    rates_cny, pivot = CFETSEngine.pivot_and_convert(df)
    index = CFETSEngine.compute_cfets_index(rates_cny)

    if index.empty:
        st.warning(
            "Could not compute CFETS index — insufficient overlapping data "
            "across basket currencies."
        )
        return

    st.success(
        f"Loaded {len(df):,} rows | "
        f"{len(index)} trading days | "
        f"Latest: {index.index[-1].date()}"
    )

    _render_kpi_cards(index)
    st.markdown("---")

    col_left, col_right = st.columns([1, 1.5])
    with col_left:
        _render_weight_pie_chart()
    with col_right:
        _render_contribution_table(rates_cny, pivot)

    st.markdown("---")
    _render_index_chart(index)
    st.markdown("---")
    _render_correlation_heatmap(rates_cny, index)

