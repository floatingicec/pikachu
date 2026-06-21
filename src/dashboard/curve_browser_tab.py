"""
Curve Browser Tab — DATA HUB

Displays curve_objects from the database: select a curve, pick a date,
and view the full tenor→rate snapshot as a table and plot.
"""
import json
from datetime import date, datetime

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from sqlalchemy import create_engine, text

from src.core.cfg_base import sql_string
from src.dashboard.curve_cache_manager import (
    REGISTRY_PATH,
    check_curve_status,
    fetch_and_store_curve,
    load_registry,
)

ENGINE = create_engine(f"{sql_string}pikachu_v2", echo=False)


def _load_curve_keys() -> list[str]:
    """Load available curve keys from curve_objects."""
    with ENGINE.connect() as conn:
        rows = conn.execute(text("""
            SELECT DISTINCT curve_key, currency, curve_type, bbg_ticker,
                   COUNT(DISTINCT as_of_date) as snapshots
            FROM curve_objects
            GROUP BY curve_key, currency, curve_type, bbg_ticker
            ORDER BY currency, curve_type
        """)).fetchall()
    return rows


def _load_curve_dates(curve_key: str) -> list[date]:
    """Load available dates for a given curve key."""
    with ENGINE.connect() as conn:
        rows = conn.execute(text("""
            SELECT DISTINCT as_of_date
            FROM curve_objects
            WHERE curve_key = :ck
            ORDER BY as_of_date DESC
        """), {'ck': curve_key}).fetchall()
    return [r[0] for r in rows]


def _load_curve_snapshot(curve_key: str, as_of_date: date) -> dict:
    """Load the curve snapshot for a given key and date."""
    with ENGINE.connect() as conn:
        row = conn.execute(text("""
            SELECT curve_id, curve_key, currency, curve_type, as_of_date,
                   source, bbg_ticker, tenor_rates
            FROM curve_objects
            WHERE curve_key = :ck AND as_of_date = :ad
            LIMIT 1
        """), {'ck': curve_key, 'ad': as_of_date}).fetchone()
    if row:
        return {
            'curve_id': row[0],
            'curve_key': row[1],
            'currency': row[2],
            'curve_type': row[3],
            'as_of_date': row[4],
            'source': row[5],
            'bbg_ticker': row[6],
            'tenor_rates': json.loads(row[7]) if isinstance(row[7], str) else row[7],
        }
    return {}


def _tenor_sort_key(tenor: str) -> tuple:
    """Sort tenor labels in chronological order."""
    tenor = tenor.strip().upper()
    if tenor.endswith('DY'):
        return (1, int(tenor.replace('DY', '').strip()))
    elif tenor.endswith('WK'):
        return (2, int(tenor.replace('WK', '').strip()))
    elif tenor.endswith('MO'):
        return (3, int(tenor.replace('MO', '').strip()))
    elif tenor.endswith('YR'):
        return (4, int(tenor.replace('YR', '').strip()))
    elif tenor == '1W':
        return (2, 1)
    elif tenor == '2W':
        return (2, 2)
    elif tenor == '3W':
        return (2, 3)
    elif tenor == '1M':
        return (3, 1)
    elif tenor == '2M':
        return (3, 2)
    elif tenor == '3M':
        return (3, 3)
    elif tenor == '6M':
        return (3, 6)
    elif tenor == '9M':
        return (3, 9)
    elif tenor == '1Y':
        return (4, 1)
    elif tenor == '2Y':
        return (4, 2)
    elif tenor == '3Y':
        return (4, 3)
    elif tenor == '4Y':
        return (4, 4)
    elif tenor == '5Y':
        return (4, 5)
    elif tenor == '6Y':
        return (4, 6)
    elif tenor == '7Y':
        return (4, 7)
    elif tenor == '8Y':
        return (4, 8)
    elif tenor == '9Y':
        return (4, 9)
    elif tenor == '10Y':
        return (4, 10)
    elif tenor == '12Y':
        return (4, 12)
    elif tenor == '15Y':
        return (4, 15)
    elif tenor == '20Y':
        return (4, 20)
    elif tenor == '30Y':
        return (4, 30)
    return (5, 0)


def render_curve_browser_tab() -> None:
    """Render the Curve Browser tab in DATA HUB."""
    st.markdown('<p class="pika-section">Curve Browser</p>', unsafe_allow_html=True)
    st.markdown("*Browse interest rate curve snapshots from Pricer V5 data and Bloomberg YCSW tickers*")

    # Load curve keys
    curves = _load_curve_keys()

    if not curves:
        st.warning("No curve data found. Run `scripts/populate_curve_objects.py` first.")
        return

    # Build display names
    curve_options = {}
    for ck, ccy, ctype, bbg, n in curves:
        label = f"{ck} ({ccy} {ctype})"
        if bbg:
            label += f" [{bbg}]"
        label += f" — {n} snapshots"
        curve_options[ck] = label

    # Selector row
    col1, col2 = st.columns([2, 1])

    with col1:
        selected_key = st.selectbox(
            "Select Curve",
            options=list(curve_options.keys()),
            format_func=lambda k: curve_options.get(k, k),
            key="curve_browser_key",
        )

    # Load dates
    dates = _load_curve_dates(selected_key) if selected_key else []

    # ── Lazy-fetch: offer to fetch today's data if missing ────────────────
    if selected_key:
        registry = load_registry()
        entry = registry.get("curves", {}).get(selected_key)
        if entry:
            bbg_ticker = entry.get("bbg_ticker")
            if bbg_ticker:
                try:
                    status = check_curve_status(selected_key)
                    if not status.get("has_today"):
                        today_str = date.today().isoformat()
                        st.warning(f"⚠️ No snapshot for today's date ({today_str}).")
                        if st.button(
                            "📥 Fetch Today's Data from Bloomberg",
                            key=f"fetch_{selected_key}",
                        ):
                            ok = fetch_and_store_curve(
                                curve_key=selected_key,
                                bbg_ticker=bbg_ticker,
                                curve_id=entry.get("curve_id"),
                                currency=entry.get("currency", ""),
                                curve_type=entry.get("type", ""),
                                entry=entry,
                            )
                            if ok:
                                st.success("Today's curve data fetched successfully!")
                                st.rerun()
                            else:
                                st.error(
                                    "Failed to fetch curve data from Bloomberg. "
                                    "Bloomberg may be unavailable."
                                )
                except Exception:
                    st.info("Could not check curve status at this time.")
            else:
                st.info("No Bloomberg ticker configured for this curve — cannot fetch live data.")
    # ── End lazy-fetch ────────────────────────────────────────────────────

    if not dates:
        st.info("No snapshots available for this curve yet.")
        return

    with col2:
        date_options = {d.isoformat(): d for d in dates}
        # Default to latest date
        default_date_idx = 0
        selected_date_str = st.selectbox(
            "As of Date",
            options=list(date_options.keys()),
            index=default_date_idx,
            key="curve_browser_date",
        )
    selected_date = date_options[selected_date_str]

    # Load snapshot
    snapshot = _load_curve_snapshot(selected_key, selected_date)
    if not snapshot:
        st.warning("No data for this combination.")
        return

    # --- Metadata display ---
    meta = snapshot
    tenors = meta.get('tenor_rates', {})

    col_a, col_b, col_c, col_d = st.columns(4)
    col_a.metric("Source", meta.get('source', '-'))
    col_b.metric("Currency", meta.get('currency', '-'))
    col_c.metric("Curve Type", meta.get('curve_type', '-'))
    col_d.metric("BBG Ticker", meta.get('bbg_ticker', '-') or 'N/A')

    if not tenors:
        st.info("Empty tenor_rates for this snapshot.")
        return

    # Sort tenors
    sorted_tenors = sorted(tenors.keys(), key=_tenor_sort_key)

    # --- Table ---
    st.markdown("### Tenor Rates")
    df = pd.DataFrame({
        'Tenor': sorted_tenors,
        'Rate': [tenors[t] for t in sorted_tenors],
    })
    st.dataframe(df, width='stretch', hide_index=True)

    # --- Plot ---
    st.markdown("### Curve Shape")

    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=sorted_tenors,
        y=[tenors[t] for t in sorted_tenors],
        mode='lines+markers',
        name=f'{selected_key} @ {selected_date_str}',
        line=dict(width=3),
        marker=dict(size=10),
    ))
    fig.update_layout(
        title=f'{selected_key} — {selected_date_str}',
        xaxis_title='Tenor',
        yaxis_title='Rate / Discount Factor',
        height=450,
        hovermode='x unified',
    )
    st.plotly_chart(fig, width='stretch')

    # --- Historical comparison ---
    st.markdown("### Historical Tenor Comparison")
    with st.expander("Compare across dates", expanded=False):
        other_date_str = st.selectbox(
            "Compare with date",
            options=list(date_options.keys()),
            index=min(len(dates) - 1, 5),  # ~5th most recent
            key="curve_browser_compare_date",
        )
        other_date = date_options[other_date_str]
        other_snap = _load_curve_snapshot(selected_key, other_date)
        if other_snap and other_snap.get('tenor_rates'):
            other_tenors = other_snap['tenor_rates']
            other_sorted = sorted(other_tenors.keys(), key=_tenor_sort_key)

            # Combined plot
            fig2 = go.Figure()
            fig2.add_trace(go.Scatter(
                x=sorted_tenors, y=[tenors[t] for t in sorted_tenors],
                mode='lines+markers', name=selected_date_str,
                line=dict(width=3),
            ))
            fig2.add_trace(go.Scatter(
                x=other_sorted, y=[other_tenors[t] for t in other_sorted],
                mode='lines+markers', name=other_date_str,
                line=dict(width=3, dash='dash'),
            ))
            fig2.update_layout(
                title=f'{selected_key} — {selected_date_str} vs {other_date_str}',
                xaxis_title='Tenor', yaxis_title='Rate / Discount Factor',
                height=450, hovermode='x unified',
            )
            st.plotly_chart(fig2, width='stretch')

            # Diff table
            common_tenors = [t for t in sorted_tenors if t in other_tenors]
            if common_tenors:
                df_diff = pd.DataFrame({
                    'Tenor': common_tenors,
                    selected_date_str: [tenors[t] for t in common_tenors],
                    other_date_str: [other_tenors[t] for t in common_tenors],
                    'Change': [round(tenors[t] - other_tenors[t], 6) for t in common_tenors],
                })
                st.dataframe(df_diff, width='stretch', hide_index=True)
        else:
            st.info("Could not load comparison snapshot.")
