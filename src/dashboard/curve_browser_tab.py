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

from src.dashboard.curve_cache_manager import (
    REGISTRY_PATH,
    check_curve_status,
    fetch_and_store_curve,
    load_registry,
)



def _load_curve_keys() -> list[str]:
    """Load available curve keys from curve_objects."""
    from src.core.dao import get_dashboard_dao
    with get_dashboard_dao()._engine().connect() as conn:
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
    from src.core.dao import get_dashboard_dao
    with get_dashboard_dao()._engine().connect() as conn:
        rows = conn.execute(text("""
            SELECT DISTINCT as_of_date
            FROM curve_objects
            WHERE curve_key = :ck
            ORDER BY as_of_date DESC
        """), {'ck': curve_key}).fetchall()
    return [r[0] for r in rows]


def _load_curve_snapshot(curve_key: str, as_of_date: date) -> dict:
    """Load the curve snapshot for a given key and date."""
    from src.core.dao import get_dashboard_dao
    with get_dashboard_dao()._engine().connect() as conn:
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


import re

def _tenor_sort_key(tenor: str) -> tuple:
    """Sort tenor labels in chronological order."""
    tenor = tenor.strip().upper()
    
    # Handle overnight / special short-term rates
    if tenor in ['O/N', 'ON', 'O/NIGHT']: return (0, 1)
    if tenor in ['T/N', 'TN']: return (0, 2)
    if tenor in ['S/N', 'SN']: return (0, 3)
    if tenor in ['1W', 'SW']: return (2, 1)
    
    match = re.match(r'^(\d+)\s*([A-Z]+)$', tenor)
    if match:
        val = int(match.group(1))
        unit = match.group(2)
        
        if unit in ('D', 'DY', 'DAY', 'DAYS'):
            return (1, val)
        elif unit in ('W', 'WK', 'WEEK', 'WEEKS'):
            return (2, val)
        elif unit in ('M', 'MO', 'MONTH', 'MONTHS'):
            return (3, val)
        elif unit in ('Y', 'YR', 'YEAR', 'YEARS'):
            return (4, val)
            
    return (5, 0)


def _tenor_to_years(tenor: str) -> float:
    """Convert tenor label to numerical years for proportional X-axis plotting."""
    tenor = tenor.strip().upper()
    if tenor in ['O/N', 'ON', 'O/NIGHT']: return 1/365.0
    if tenor in ['T/N', 'TN']: return 2/365.0
    if tenor in ['S/N', 'SN']: return 3/365.0
    if tenor in ['1W', 'SW']: return 7/365.0

    match = re.match(r'^(\d+)\s*([A-Z]+)$', tenor)
    if match:
        val = float(match.group(1))
        unit = match.group(2)
        if unit in ('D', 'DY', 'DAY', 'DAYS'): return val / 365.0
        if unit in ('W', 'WK', 'WEEK', 'WEEKS'): return val * 7 / 365.0
        if unit in ('M', 'MO', 'MONTH', 'MONTHS'): return val / 12.0
        if unit in ('Y', 'YR', 'YEAR', 'YEARS'): return val
    return 0.0


def _filter_curve_records(records: list[dict], selected_region: str, selected_currency: str, selected_types: list[str], search_text: str, live_only: bool) -> list[dict]:
    res = records
    if selected_region != "All":
        res = [r for r in res if r.get("region") == selected_region]
    if selected_currency != "All":
        res = [r for r in res if r.get("currency") == selected_currency]
    if selected_types:
        res = [r for r in res if r.get("curve_type") in selected_types]
    if search_text:
        s = search_text.lower()
        res = [r for r in res if s in r.get("label", "").lower() or s in r.get("bbg_ticker", "").lower() or s in r.get("curve_key", "").lower()]
    if live_only:
        res = [r for r in res if r.get("bbg_ticker")]
    return res


def _curve_detail_text(record: dict) -> str:
    parts = []
    if record.get("bbg_ticker"):
        parts.append(f"[{record['bbg_ticker']}]")
    parts.append(f"{record.get('snapshots', 0)} snapshots")
    if record.get("preload"):
        parts.append("✨ auto-refresh")
    return " · ".join(parts)


def _curve_select_label(record: dict) -> str:
    return f"{record.get('curve_key', '')} ({record.get('currency', '')} {record.get('curve_type', '')})"


def _curve_records(keys: list[tuple]) -> list[dict]:
    registry = load_registry().get("curves", {})
    records = []
    for row in keys:
        ck, ccy, ctype, bbg, snaps = row
        entry = registry.get(ck, {})
        records.append({
            "curve_key": ck,
            "currency": ccy,
            "curve_type": ctype,
            "bbg_ticker": bbg,
            "snapshots": snaps,
            "region": entry.get("region", "Other"),
            "name": entry.get("name", ck),
            "preload": entry.get("preload", False),
            "refresh_priority": entry.get("refresh_priority", 999),
        })
    return records


def _render_meta_strip(meta: dict, selected_date_str: str) -> None:
    col_a, col_b, col_c, col_d = st.columns(4)
    col_a.metric("Source", meta.get('source', '-'))
    col_b.metric("Currency", meta.get('currency', '-'))
    col_c.metric("Curve Type", meta.get('curve_type', '-'))
    col_d.metric("BBG Ticker", meta.get('bbg_ticker', '-') or 'N/A')


def _tenor_rates_display_frame(tenors: dict, tenor_tickers: dict | None = None) -> pd.DataFrame:
    sorted_tenors = sorted(tenors.keys(), key=_tenor_sort_key)
    data = {
        'Tenor': sorted_tenors,
        'Rate': [tenors[t] for t in sorted_tenors],
    }
    if tenor_tickers is not None:
        data['Ticker'] = [tenor_tickers.get(t, "") for t in sorted_tenors]
        
    df = pd.DataFrame(data)
    if 'Ticker' in df.columns:
        df = df[['Tenor', 'Ticker', 'Rate']]
    return df


def _render_curve_browser_styles() -> None:
    st.markdown('''
        <style>
        .curve-browser-kicker { font-size: 0.9em; font-weight: 600; color: #888; text-transform: uppercase; margin-top: 1rem; margin-bottom: 0.5rem; }
        </style>
    ''', unsafe_allow_html=True)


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

    numeric_x = [_tenor_to_years(t) for t in sorted_tenors]

    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=numeric_x,
        y=[tenors[t] for t in sorted_tenors],
        mode='lines+markers',
        name=f'{selected_key} @ {selected_date_str}',
        line=dict(width=3),
        marker=dict(size=10),
        customdata=sorted_tenors,
        hovertemplate="<b>%{customdata}</b><br>Rate: %{y:.4f}<extra></extra>"
    ))
    fig.update_layout(
        title=f'{selected_key} — {selected_date_str}',
        xaxis_title='Tenor (Years to Maturity)',
        yaxis_title='Rate / Discount Factor',
        height=450,
        hovermode='closest',
        xaxis=dict(
            tickvals=numeric_x,
            ticktext=sorted_tenors,
            tickangle=-45
        )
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
            other_numeric_x = [_tenor_to_years(t) for t in other_sorted]

            # Combined plot
            fig2 = go.Figure()
            fig2.add_trace(go.Scatter(
                x=numeric_x, y=[tenors[t] for t in sorted_tenors],
                mode='lines+markers', name=selected_date_str,
                line=dict(width=3),
                customdata=sorted_tenors,
                hovertemplate="<b>%{customdata}</b><br>Rate: %{y:.4f}<extra>%{name}</extra>"
            ))
            fig2.add_trace(go.Scatter(
                x=other_numeric_x, y=[other_tenors[t] for t in other_sorted],
                mode='lines+markers', name=other_date_str,
                line=dict(width=3, dash='dash'),
                customdata=other_sorted,
                hovertemplate="<b>%{customdata}</b><br>Rate: %{y:.4f}<extra>%{name}</extra>"
            ))
            
            # Combine tickvals for the dual axis
            combined_x_dict = dict(zip(numeric_x, sorted_tenors))
            combined_x_dict.update(dict(zip(other_numeric_x, other_sorted)))
            combined_x_vals = sorted(list(combined_x_dict.keys()))
            combined_x_labels = [combined_x_dict[x] for x in combined_x_vals]

            fig2.update_layout(
                title=f'{selected_key} — {selected_date_str} vs {other_date_str}',
                xaxis_title='Tenor (Years to Maturity)', yaxis_title='Rate / Discount Factor',
                height=450, hovermode='closest',
                xaxis=dict(
                    tickvals=combined_x_vals,
                    ticktext=combined_x_labels,
                    tickangle=-45
                )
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
