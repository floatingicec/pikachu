"""
demark_tab.py — DeMark TD Sequential Dashboard Tab

Interactive analysis of TD Sequential indicators on FX pairs:
- Select an FX pair and fetch 300 days of OHLC data
- TD Setup (bullish/bearish bars) and TD Countdown (1–13 progression)
- Buy/Sell signal detection with Plotly chart and signal table
- KPI cards, signal table, and text interpretation
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from sqlalchemy import create_engine, text

from src.core.cfg_base import sql_string
from src.dashboard.utils import apply_plotly_theme
from src.pricing.demark import (
    get_signal_summary,
    td_buy_signals,
    td_countdown,
    td_sell_signals,
    td_setup,
)

_PAIRS: list[str] = [
    "EURUSD", "USDJPY", "GBPUSD", "USDCNH", "AUDUSD",
    "USDCAD", "NZDUSD", "USDCHF",
]


@st.cache_data(ttl=600)
def _fetch_data(pair: str) -> pd.DataFrame:
    engine = create_engine(f"{sql_string}pikachu_v2")
    symbol = f"{pair} Curncy"
    query = text("""
        SELECT trade_date, close_price, high_price, low_price
        FROM daily_prices
        WHERE symbol = :symbol
          AND field LIKE '%OHLC%'
        ORDER BY trade_date DESC
        LIMIT 300
    """)
    with engine.connect() as conn:
        result = conn.execute(query, {"symbol": symbol})
        df = pd.DataFrame(result.fetchall(), columns=result.keys())
    if df.empty:
        return df
    df["trade_date"] = pd.to_datetime(df["trade_date"], errors="coerce")
    # Convert decimal columns to float (DB returns decimal.Decimal)
    for col in ["close_price", "high_price", "low_price"]:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df.sort_values("trade_date").reset_index(drop=True)
    df = df.drop_duplicates(subset=["trade_date"]).tail(300)
    return df


def _run_demark_analysis(
    df: pd.DataFrame,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, dict] | None:
    close_vals = df["close_price"].values.astype(float)
    high_vals = df["high_price"].values.astype(float)
    low_vals = df["low_price"].values.astype(float)

    if len(close_vals) < 10:
        return None

    setup = td_setup(close_vals)
    countdown = td_countdown(high_vals, low_vals, close_vals)
    buy = td_buy_signals(close_vals, high_vals, low_vals)
    sell = td_sell_signals(close_vals, high_vals, low_vals)
    summary = get_signal_summary(close_vals, high_vals, low_vals)

    return setup, countdown, buy, sell, summary


def _render_kpi_cards(summary: dict) -> None:
    cols = st.columns(4)
    with cols[0]:
        st.metric("Latest Setup", int(summary["current_td_setup"]))
    with cols[1]:
        st.metric("Latest Countdown", int(summary["current_td_sequential"]))
    with cols[2]:
        buy_active = summary["buy_signal_active"]
        st.metric("Buy Signal", "Active" if buy_active else "None")
    with cols[3]:
        sell_active = summary["sell_signal_active"]
        st.metric("Sell Signal", "Active" if sell_active else "None")


def _render_price_chart(
    df: pd.DataFrame,
    setup: np.ndarray,
    countdown: np.ndarray,
    buy: np.ndarray,
    sell: np.ndarray,
) -> None:
    fig = go.Figure()

    fig.add_trace(go.Scatter(
        x=df["trade_date"],
        y=df["close_price"],
        mode="lines",
        name="Close",
        line=dict(color="#4361ee", width=2),
    ))

    setup_scale = df["close_price"].std() * 0.08
    setup_bar_y = np.where(setup > 0, setup * setup_scale, 0)
    setup_bar_y_neg = np.where(setup < 0, setup * setup_scale, 0)

    bar_colors = ["#00c853" if v > 0 else "#ff1744" if v < 0 else "rgba(0,0,0,0)"
                  for v in setup]

    fig.add_trace(go.Bar(
        x=df["trade_date"],
        y=setup_bar_y,
        name="Bullish Setup",
        marker_color="#00c853",
        opacity=0.45,
        yaxis="y2",
    ))
    fig.add_trace(go.Bar(
        x=df["trade_date"],
        y=setup_bar_y_neg,
        name="Bearish Setup",
        marker_color="#ff1744",
        opacity=0.45,
        yaxis="y2",
    ))

    cd13_mask = np.abs(countdown) >= 13
    if cd13_mask.any():
        fig.add_trace(go.Scatter(
            x=df["trade_date"][cd13_mask],
            y=df["close_price"][cd13_mask],
            mode="markers+text",
            name="CD-13",
            marker=dict(symbol="star", size=14, color="#ffbe0b",
                        line=dict(color="#000", width=1)),
            text=[str(v) for v in countdown[cd13_mask]],
            textposition="top center",
            textfont=dict(size=9, color="#ffbe0b"),
        ))

    buy_mask = buy == 1
    if buy_mask.any():
        fig.add_trace(go.Scatter(
            x=df["trade_date"][buy_mask],
            y=df["close_price"][buy_mask],
            mode="markers",
            name="Buy Signal",
            marker=dict(symbol="triangle-up", size=12, color="#00c853"),
        ))

    sell_mask = sell == -1
    if sell_mask.any():
        fig.add_trace(go.Scatter(
            x=df["trade_date"][sell_mask],
            y=df["close_price"][sell_mask],
            mode="markers",
            name="Sell Signal",
            marker=dict(symbol="triangle-down", size=12, color="#ff1744"),
        ))

    apply_plotly_theme(fig)
    fig.update_layout(
        title="TD Sequential — Price, Setup & Countdown",
        height=500,
        yaxis=dict(title="Price"),
        yaxis2=dict(
            title="Setup Strength",
            overlaying="y",
            side="right",
            showgrid=False,
            visible=False,
        ),
        hovermode="x unified",
        legend=dict(
            orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1,
        ),
        margin=dict(l=40, r=20, t=40, b=40),
    )
    st.plotly_chart(fig, width="stretch")


def _render_signal_table(
    df: pd.DataFrame,
    setup: np.ndarray,
    countdown: np.ndarray,
    buy: np.ndarray,
    sell: np.ndarray,
) -> None:
    signal_df = df[["trade_date", "close_price", "high_price", "low_price"]].copy()
    signal_df["Setup"] = setup
    signal_df["Countdown"] = countdown
    signal_df["Signal"] = "—"
    signal_df.loc[buy == 1, "Signal"] = "BUY"
    signal_df.loc[sell == -1, "Signal"] = "SELL"

    signal_df = signal_df.tail(40).iloc[::-1].reset_index(drop=True)

    st.markdown("### Signal Table")
    st.dataframe(
        signal_df,
        column_config={
            "trade_date": st.column_config.DateColumn("Trade Date"),
            "close_price": st.column_config.NumberColumn("Close", format="%.5f"),
            "high_price": st.column_config.NumberColumn("High", format="%.5f"),
            "low_price": st.column_config.NumberColumn("Low", format="%.5f"),
            "Setup": st.column_config.NumberColumn("Setup"),
            "Countdown": st.column_config.NumberColumn("Countdown"),
            "Signal": "Signal",
        },
        hide_index=True,
        width="stretch",
        height=400,
    )


def _render_summary(summary: dict) -> None:
    desc = summary.get("signal_description", "Neutral")
    st.markdown("### Signal Interpretation")

    if summary.get("buy_signal_active"):
        st.success(
            f"**{desc}** — A completed bullish setup followed by countdown "
            "progression suggests upside exhaustion may be nearing completion. "
            "Monitor for trend reversal signals."
        )
    elif summary.get("sell_signal_active"):
        st.error(
            f"**{desc}** — A completed bearish setup followed by countdown "
            "progression suggests downside exhaustion may be nearing completion. "
            "Monitor for trend reversal signals."
        )
    elif summary.get("setup_complete_bullish"):
        st.info(
            f"**Bullish Setup at 9** — The TD Sequential has completed a bullish setup. "
            "A countdown phase would confirm the pattern. Progression past 13 indicates "
            "trend exhaustion."
        )
    elif summary.get("setup_complete_bearish"):
        st.info(
            f"**Bearish Setup at -9** — The TD Sequential has completed a bearish setup. "
            "A countdown phase would confirm the pattern. Progression past -13 indicates "
            "trend exhaustion."
        )
    else:
        st.markdown(f"**Status:** {desc} — No completed setup or signal.")


def render_demark_tab() -> None:
    """Render the DeMark TD Sequential dashboard tab."""
    st.title("DeMark TD Sequential")
    st.markdown(
        "*TD Setup (9-bar perfection) and Countdown (13-bar exhaustion) "
        "on FX daily OHLC data*"
    )

    pair = st.selectbox("Select FX Pair", _PAIRS, index=0)
    st.button("Refresh Data", type="primary", key="demark_refresh")

    with st.spinner(f"Loading data for {pair}..."):
        df = _fetch_data(pair)

    if df.empty:
        st.warning(f"No OHLC data available for **{pair}** in `daily_prices`.")
        return

    st.success(
        f"Loaded {len(df):,} rows for {pair} "
        f"({df['trade_date'].min().date()} → {df['trade_date'].max().date()})"
    )

    result = _run_demark_analysis(df)
    if result is None:
        st.warning("Insufficient data — need at least 10 bars for DeMark analysis.")
        return

    setup, countdown, buy, sell, summary = result

    _render_kpi_cards(summary)
    st.markdown("---")
    _render_price_chart(df, setup, countdown, buy, sell)
    st.markdown("---")

    col1, col2 = st.columns([3, 2])
    with col1:
        _render_signal_table(df, setup, countdown, buy, sell)
    with col2:
        _render_summary(summary)
