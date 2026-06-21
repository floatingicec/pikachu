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
from sqlalchemy import create_engine, text

from src.core.cfg_base import sql_string
from src.dashboard.utils import apply_plotly_theme
from src.pricing.bfix_engine import BASKET_WEIGHTS

_LOOKBACK_DAYS: int = 365  # Reduced from 730 for query performance

_CURRENCIES: list[str] = list(BASKET_WEIGHTS.keys())

_SYMBOL_MAP: dict[str, str] = {
    ccy: f"{ccy}USD Curncy" if ccy in ("EUR", "GBP", "AUD", "NZD") else f"USD{ccy} Curncy"
    for ccy in _CURRENCIES
}
# Override: DB uses USDCNH (offshore), not USDCNY (onshore)
_SYMBOL_MAP["CNY"] = "USDCNH Curncy"
# Remove currencies not available in daily_prices
for _missing in ["AED", "DKK", "RUB"]:
    if _missing in _SYMBOL_MAP:
        del _SYMBOL_MAP[_missing]

_BASE_CCY: set[str] = {"EUR", "GBP", "AUD", "NZD"}


@st.cache_data(ttl=600)
def _fetch_raw_prices() -> pd.DataFrame:
    """Fetch all FX spot rates from daily_prices for basket currencies + USDCNH."""
    engine = create_engine(f"{sql_string}pikachu_v2")
    symbols = list(_SYMBOL_MAP.values())
    start_date = (pd.Timestamp.today() - pd.DateOffset(days=_LOOKBACK_DAYS)).strftime("%Y-%m-%d")

    query = text("""
        SELECT symbol, trade_date, close_price
        FROM daily_prices
        WHERE symbol IN :symbols
          AND field = 'OHLC'
          AND trade_date >= :start_date
    """)

    with engine.connect() as conn:
        df = pd.read_sql(query, conn, params={
            "symbols": tuple(symbols),
            "start_date": start_date,
        })

    if not df.empty:
        df["trade_date"] = pd.to_datetime(df["trade_date"])
        # Convert decimal to float (DB returns decimal.Decimal)
        if "close_price" in df.columns:
            df["close_price"] = pd.to_numeric(df["close_price"], errors="coerce")

    return df


def _pivot_and_convert(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Pivot raw data and convert all rates to CNY per foreign currency.

    Returns (rates_cny, pivot_original) where:
    - rates_cny:      dates x currencies, values in CNY per unit of foreign currency
    - pivot_original: dates x symbols, values in original quote terms
    """
    pivot = df.pivot_table(
        index="trade_date", columns="symbol", values="close_price", aggfunc="first",
    )
    pivot = pivot.sort_index()

    if "USDCNH Curncy" not in pivot.columns:
        return pd.DataFrame(), pivot

    usdcny = pivot["USDCNH Curncy"]
    rates_cny = pd.DataFrame(index=pivot.index)

    for ccy in _SYMBOL_MAP:
        symbol = _SYMBOL_MAP[ccy]
        if symbol not in pivot.columns:
            continue
        if ccy in _BASE_CCY:
            rates_cny[ccy] = pivot[symbol] * usdcny
        else:
            rates_cny[ccy] = usdcny / pivot[symbol]

    return rates_cny, pivot


def _compute_cfets_index(rates_cny: pd.DataFrame) -> pd.Series:
    """Compute implied CFETS index from CNY-denominated rates.

    CFETS = 100 / sum(weight_c * rate_c_today / rate_c_base) * sum(weights)
    """
    weights = pd.Series(BASKET_WEIGHTS)
    # Only use currencies actually present in rates_cny
    common = [c for c in rates_cny.columns if c in weights.index]
    if not common:
        return pd.Series(dtype=float)
    weights = weights[common]
    valid = rates_cny[common].dropna(how="any")
    if valid.empty:
        return pd.Series(dtype=float)

    base = valid.iloc[0]
    contributions = valid.div(base) * weights
    index = 100.0 / contributions.sum(axis=1) * weights.sum()
    index.name = "CFETS Index"
    return index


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
    st.plotly_chart(fig, width='stretch')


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
        symbol = _SYMBOL_MAP.get(ccy)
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
    st.plotly_chart(fig, width='stretch')


def _render_correlation_heatmap(
    rates_cny: pd.DataFrame,
    index: pd.Series,
) -> None:
    """Render 21d rolling correlation heatmap between CFETS index and currencies."""
    valid = rates_cny.loc[index.index].dropna(how="any")
    if valid.empty or len(valid) < 22:
        st.info("Insufficient data for correlation heatmap (need 21+ days).")
        return

    returns = pd.DataFrame({"CFETS": index.pct_change()})
    for ccy in _SYMBOL_MAP:
        returns[ccy] = valid[ccy].pct_change()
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
    st.plotly_chart(fig, width='stretch')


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

    rates_cny, pivot = _pivot_and_convert(df)
    index = _compute_cfets_index(rates_cny)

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
