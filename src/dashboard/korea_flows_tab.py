# -*- coding: utf-8 -*-
"""
Korea Market Flows — Stock & Flow Dashboard

Comprehensive view of Korea capital market flows:
  1. Market Snapshot (KOSPI, KRW, KTB)
  2. Foreign Flows + Derivatives (KRX)
  3. Domestic Retail Positioning (KOFIA)
  4. Outbound Korea -> Overseas (SEIBRO)
  5. ETF / Swap Hedging Channel (Bloomberg/Wind)
  6. Macro Context (BOK ECOS)
"""
from __future__ import annotations

import logging
from datetime import date, timedelta
import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
import plotly.express as px

logger = logging.getLogger(__name__)


def _fetch_market_snapshot():
    """Read snapshot values from the governed DAO; return no values on failure."""
    from src.data import dao

    end_dt = date.today()
    start_dt = end_dt - timedelta(days=90)
    series = (
        ("KOSPI Index", "KOSPI"),
        ("USDKRW Curncy", "USDKRW"),
        ("GVSK10YR Index", "KTB 10Y"),
        ("KOSDAQ Index", "KOSDAQ"),
        ("KWN+1M Curncy", "KRW NDF 1M"),
    )
    snapshot = {}
    for symbol, label in series:
        try:
            result = dao.market.history(
                symbols=(symbol,),
                start=start_dt,
                end=end_dt,
                fields=("close_price",),
                            )
            if hasattr(result, "require_usable"):
                frame = result.require_usable()
            else:
                frame = result.data
            if not isinstance(frame, pd.DataFrame) or frame.empty:
                continue
            if isinstance(frame.columns, pd.MultiIndex):
                values = frame.get((symbol, "close_price"), frame.get((symbol, "OHLC"), pd.Series(dtype=float)))
            else:
                values = frame.get("close_price", frame.get("OHLC", pd.Series(dtype=float)))
            values = pd.to_numeric(values, errors="coerce").dropna()
            if values.empty:
                continue
            latest = float(values.iloc[-1])
            delta = float(latest - values.iloc[-2]) if len(values) > 1 else None
            snapshot[label] = (latest, delta)
        except Exception as exc:
            logger.info("Market snapshot unavailable for %s: %s", symbol, exc)
    return snapshot

def _freshness_badge(status: str) -> str:
    """Return an emoji and text based on data vintage."""
    badges = {
        "live": "Live",
        "same-day": "Same-day",
        "t-1": "T-1",
        "monthly": "Monthly",
    }
    return badges.get(status.lower(), "Unknown")

@st.cache_data(ttl=300)
def _fetch_krx_data():
    try:
        from src.data.korea_flows.krx_fetcher import fetch_investor_flows
        end_dt = date.today()
        start_dt = end_dt - timedelta(days=30)
        return fetch_investor_flows(start_dt.strftime('%Y-%m-%d'), end_dt.strftime('%Y-%m-%d'))
    except Exception as e:
        logger.warning(f"KRX fetcher failed: {e}")
        return None

@st.cache_data(ttl=300)
def _fetch_kofia_data():
    try:
        from src.data.korea_flows.kofia_fetcher import fetch_margin_balance_freesis
        end_dt = date.today()
        start_dt = end_dt - timedelta(days=60)
        return fetch_margin_balance_freesis(start_dt.strftime('%Y-%m-%d'), end_dt.strftime('%Y-%m-%d'))
    except Exception as e:
        logger.warning(f"KOFIA fetcher failed: {e}")
        return None

@st.cache_data(ttl=300)
def _fetch_seibro_data():
    try:
        from src.data.korea_flows.seibro_fetcher import fetch_outbound_flows
        return fetch_outbound_flows()
    except Exception as e:
        logger.warning(f"SEIBRO fetcher failed: {e}")
        return None

@st.cache_data(ttl=300)
def _fetch_etf_swap_data():
    try:
        from src.data.korea_flows.etf_swap_fetcher import fetch_etf_aum
        return fetch_etf_aum(date.today().strftime('%Y%m%d'))
    except Exception as e:
        logger.warning(f"ETF swap fetcher failed: {e}")
        return None

@st.cache_data(ttl=300)
def _fetch_bok_data():
    try:
        from src.data.korea_flows.bok_fetcher import fetch_bop_portfolio
        end_dt = date.today()
        start_dt = end_dt - timedelta(days=90)
        return fetch_bop_portfolio(start_dt.strftime('%Y-%m-%d'), end_dt.strftime('%Y-%m-%d'))
    except Exception as e:
        logger.warning(f"BOK fetcher failed: {e}")
        return None

def render_korea_flows_tab():
    st.header("Korea Market Flows")
    
    st.sidebar.markdown("---")
    st.sidebar.subheader("Controls")
    if st.sidebar.button('Refresh Korea Flows'):
        st.cache_data.clear()
        
    date_range = st.sidebar.date_input("Historical Lookback", [])
    
    # Section 1 -- Market Snapshot
    with st.expander(f"1. Market Snapshot | {_freshness_badge('live')}"):
        snapshot = _fetch_market_snapshot()
        if not snapshot:
            st.warning("Market snapshot unavailable: no governed market data was returned.")
        else:
            cols = st.columns(5)
            for column, label in zip(cols, ("KOSPI", "USDKRW", "KTB 10Y", "KOSDAQ", "KRW NDF 1M")):
                values = snapshot.get(label)
                if values is None:
                    column.metric(label=label, value="N/A")
                else:
                    latest, delta = values
                    column.metric(
                        label=label,
                        value=f"{latest:,.2f}",
                        delta="N/A" if delta is None else f"{delta:+,.2f}",
                    )
            
    # Section 2 -- Foreign Flows (Inbound) + Derivatives
    with st.expander(f"2. Foreign Flows (Inbound) + Derivatives | {_freshness_badge('same-day')}", expanded=True):
        tab1, tab2 = st.tabs(['Cash Equity & Bond', 'Derivatives & Short Selling'])
        krx_data = _fetch_krx_data()
        
        with tab1:
            if krx_data is None:
                st.info("No cash equity data loaded. Click Refresh or configure API keys.")
            else:
                st.success("Cash data loaded.")
                
        with tab2:
            if krx_data is None:
                st.info("No derivatives data loaded. Click Refresh or configure API keys.")
            else:
                st.success("Derivatives data loaded.")

    # Section 3 -- Domestic Retail Positioning
    with st.expander(f"3. Domestic Retail Positioning | {_freshness_badge('t-1')}"):
        kofia_data = _fetch_kofia_data()
        if kofia_data is None:
            st.info("No retail positioning data loaded. Click Refresh or configure API keys.")
        else:
            st.success("KOFIA data loaded.")
            
    # Section 4 -- Outbound (Korea to Overseas)
    with st.expander(f"4. Outbound (Korea to Overseas) | {_freshness_badge('t-1')}"):
        seibro_data = _fetch_seibro_data()
        if seibro_data is None or (isinstance(seibro_data, pd.DataFrame) and seibro_data.empty):
            st.info("No outbound data loaded. Click Refresh or configure API keys.")
        else:
            st.success("SEIBRO data loaded.")
            from src.data.korea_flows.chart import prepare_seibro_flow_frame

            outbound = prepare_seibro_flow_frame(seibro_data)
            if outbound.empty:
                st.warning("SEIBRO returned rows but no signed buy/sell flow could be formed.")
            else:
                fig = go.Figure(
                    go.Bar(
                        x=outbound["trade_date"],
                        y=outbound["outbound_net_flow"],
                        marker_color=[
                            "green" if value > 0 else "red"
                            for value in outbound["outbound_net_flow"]
                        ],
                        name="Net outbound flow",
                        hovertemplate=(
                            "%{x|%Y-%m-%d}<br>"
                            "Net outbound flow: %{y:,.0f}"
                            "<extra></extra>"
                        ),
                    )
                )
                fig.update_layout(
                    title="SEIBRO Overseas Securities Settlement",
                    yaxis_title="Net outbound flow (buy - sell; API units)",
                )
                st.plotly_chart(fig, use_container_width=True)

    # Section 5 -- ETF / Swap Hedging Channel
    with st.expander(f"5. ETF / Swap Hedging Channel | {_freshness_badge('same-day')}"):
        etf_data = _fetch_etf_swap_data()
        if etf_data is None:
            st.info("No ETF hedging data loaded. Click Refresh or configure API keys.")
        else:
            st.success("ETF hedging data loaded.")

    # Section 6 -- Macro Context
    with st.expander(f"6. Macro Context | {_freshness_badge('monthly')}"):
        bok_data = _fetch_bok_data()
        if bok_data is None:
            st.info("No macro context data loaded. Click Refresh or configure API keys.")
        else:
            st.success("BOK data loaded.")

    # Section 7 -- NPS & Institutional Structural Flows
    with st.expander(f"7. NPS & Institutional Flows | {_freshness_badge('monthly')}"):
        from src.data.korea_flows.nps_fetcher import fetch_nps_flows
        from src.data.korea_flows.chart import prepare_nps_flow_frame
        
        nps_data = fetch_nps_flows()
        if nps_data is None or nps_data.empty:
            st.info("No NPS structural data loaded.")
        else:
            st.success("NPS structural data loaded.")
            nps_df = prepare_nps_flow_frame(nps_data)
            fig = go.Figure(
                go.Bar(
                    x=nps_df["trade_date"],
                    y=nps_df["flow_krw_bn"],
                    marker_color="purple",
                    name="NPS Structural Flow"
                )
            )
            fig.update_layout(title="NPS Portfolio Allocation Flows")
            st.plotly_chart(fig, use_container_width=True)

