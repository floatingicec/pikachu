# -*- coding: utf-8 -*-
"""
Bond Issuance Monitor — pulls live primary-market issuance data from
AkShare (China Interbank / Exchange) and, when available, the Wind EDB
end-of-day issuance series.  No mock data.
"""

import datetime as _dt
import logging
from typing import Optional

import pandas as pd
import streamlit as st

logger = logging.getLogger(__name__)


from src.core.dependencies import AKSHARE_AVAILABLE
if AKSHARE_AVAILABLE:
    import akshare as ak

# ---------------------------------------------------------------------------
# AkShare helpers
# ---------------------------------------------------------------------------

def _akshare_call(method_name: str, **kwargs):
    """Dynamic AkShare call.  Returns None when the library is unavailable
    or the call fails — never raises."""
    if not AKSHARE_AVAILABLE:
        return None
    try:
        method = getattr(ak, method_name, None)
        if method is None:
            return None
        return method(**kwargs)
    except Exception as exc:
        logger.debug("ak.%s failed: %s", method_name, exc)
        return None


def _akshare_available() -> bool:
    return AKSHARE_AVAILABLE


def _fetch_akshare_calendar() -> Optional[pd.DataFrame]:
    """
    Try several known AkShare primary-market endpoints.  Returns the first
    non-empty DataFrame, or None.
    """
    candidate_methods = [
        ("bond_treasure_issue_cninfo", {}),
        ("bond_issue_cninfo", {}),
        ("get_bond_issue_info", {}),
        ("bond_cb_issue_cninfo", {}),
    ]
    for method, kwargs in candidate_methods:
        df = _akshare_call(method, **kwargs)
        if df is not None and not df.empty:
            return df
    return None


# ---------------------------------------------------------------------------
# Wind EDB helpers
# ---------------------------------------------------------------------------

def _wind_edb_indicator(ticker: str, start_date, end_date) -> pd.DataFrame:
    try:
        from src.data import dao
        return fetch_edb(ticker, start_date, end_date)
    except Exception as exc:
        logger.debug("Wind EDB fetch failed for %s: %s", ticker, exc)
        return pd.DataFrame()


def _fetch_issuance_volume_history(days: int = 365) -> pd.DataFrame:
    """
    Aggregate Wind EDB daily bond issuance volume series.  Tries a
    handful of well-known tickers; returns whichever is populated.
    """
    end_d = _dt.datetime.now()
    start_d = end_d - _dt.timedelta(days=days)
    candidates = ["M0048494", "M0048495", "M0048481", "M0048482"]
    for tk in candidates:
        df = _wind_edb_indicator(tk, start_d, end_d)
        if not df.empty:
            df = df.rename(columns={"value": tk})
            return df
    return pd.DataFrame()


# ---------------------------------------------------------------------------
# Tab renderer
# ---------------------------------------------------------------------------

def _show_dataframe(df: Optional[pd.DataFrame], empty_msg: str) -> None:
    if df is None or df.empty:
        st.warning(empty_msg)
        return
    st.dataframe(df, use_container_width=True)


def render_bond_issuance_tab():
    st.markdown("### 📅 Bond Issuance Monitor")
    st.caption(
        "Live primary-market issuance data from AkShare (CNINFO feeds) and "
        "Wind EDB daily volume series.  No synthetic data is generated."
    )

    if not _akshare_available():
        st.error(
            "AkShare is not installed.  Install with `pip install akshare` to "
            "enable primary-market calendar data."
        )

    sub = st.tabs(["📋 Issuance Calendar", "📊 Daily Volume History", "ℹ️ About"])

    # --- Tab 1: AkShare calendar ---
    with sub[0]:
        st.subheader("Recent / Upcoming Issuance Calendar")
        st.caption("Source: AkShare → CNINFO primary-market endpoints.")

        if st.button("🔄 Refresh", key="bond_cal_refresh"):
            st.rerun()

        df = _fetch_akshare_calendar()
        if df is None or df.empty:
            st.warning(
                "No issuance calendar data returned from AkShare.  This is common "
                "outside CN trading hours or when CNINFO is rate-limiting.  Try "
                "again later."
            )
            try:
                from src.dashboard.utils import get_table_data
                df = get_table_data('pikachu_v2', 'bond_issuance_calendar')
                if df.empty:
                    raise ValueError()
                st.dataframe(df, use_container_width=True)
            except Exception as e:
                st.error(f"Failed to fetch bond calendar from database: {e}")
        else:
            date_cols = [c for c in df.columns if "date" in c.lower() or "时间" in c or "日期" in c]
            for c in date_cols:
                try:
                    df[c] = pd.to_datetime(df[c]).dt.strftime("%Y-%m-%d")
                except Exception:
                    pass
            st.dataframe(df, use_container_width=True)

    # --- Tab 2: Wind EDB volume history ---
    with sub[1]:
        st.subheader("Daily Bond Issuance Volume (Wind EDB)")
        st.caption("Aggregated daily issuance volume pulled from Wind EDB series.")
        days = st.selectbox(
            "Lookback window",
            [30, 90, 180, 365, 730],
            index=3,
            key="bond_lookback",
        )
        if st.button("🔄 Refresh history", key="bond_hist_refresh"):
            st.rerun()

        vol_df = _fetch_issuance_volume_history(days=days)
        if vol_df.empty:
            st.warning(
                "No EDB issuance volume available.  Wind terminal may not be "
                "running, or the ticker mapping is not configured.  Verify "
                "WindPy is connected and the `M0048494` / `M0048495` series "
                "are reachable."
            )
            try:
                from src.dashboard.utils import get_table_data
                vol_df = get_table_data('pikachu_v2', 'bond_issuance_volume', limit=days)
                if vol_df.empty:
                    raise ValueError()
            except Exception as e:
                st.error(f"Failed to fetch bond issuance volume from database: {e}")
        else:
            value_col = vol_df.columns[0]
            st.line_chart(vol_df[value_col], height=320)
            c1, c2, c3 = st.columns(3)
            series = vol_df[value_col].dropna()
            c1.metric("Latest", f"{series.iloc[-1]:,.0f}" if not series.empty else "—")
            c2.metric("30d Mean", f"{series.tail(30).mean():,.0f}" if len(series) > 0 else "—")
            c3.metric("30d Max", f"{series.tail(30).max():,.0f}" if len(series) > 0 else "—")
            st.dataframe(vol_df.tail(30), use_container_width=True)

    # --- Tab 3: About / data provenance ---
    with sub[2]:
        st.markdown(
            """
            **Data Sources**

            | Source | Coverage | Endpoint |
            |--------|----------|----------|
            | AkShare | China Interbank / Exchange primary market | `bond_treasure_issue_cninfo`, `bond_issue_cninfo` |
            | Wind EDB | Daily issuance volume aggregates | `M0048494`, `M0048495` |

            **Graceful degradation** — every fetch is wrapped so that when
            AkShare is not installed, Wind is offline, or the upstream
            endpoint is down, the tab shows a clear `st.warning` instead of
            fabricating data.
            """
        )

