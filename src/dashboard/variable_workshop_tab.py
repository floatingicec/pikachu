# -*- coding: utf-8 -*-
"""
Variable & Universe Workshop Tab for Pikachu Dashboard.
"""

import streamlit as st
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import datetime as _dt
import time as _time

from src.dashboard.utils import (
    get_cached_tables,
    _get_close_from_df,
    apply_plotly_theme
)
from src.dashboard.engines.variable_workshop_engine import VariableWorkshopEngine

engine = VariableWorkshopEngine()

def render_variable_workshop_tab():
    """3-Stage Variable Workshop: Universe Manager → Chart Explorer → Transform & Save."""
    # ── stage tabs ──
    stage_labels = ["📚 Universe Manager", "📈 Chart Explorer", "⚗️ Transform & Save"]
    s1, s2, s3 = st.tabs(stage_labels)

    # =========================================================
    # STAGE 1 — Universe Manager
    # =========================================================
    with s1:
        universes = engine.load_universes()
        custom_vars = engine.load_custom_vars()

        col_sel, col_edit = st.columns([1, 2])

        with col_sel:
            st.subheader("Universes")
            uni_names = list(universes.keys())
            selected_uni = st.selectbox("Select Universe", uni_names, key="uni_sel")

            st.markdown("**Create new universe**")
            new_name = st.text_input("Name", key="new_uni_name", placeholder="e.g. EM FX")
            if st.button("＋ Create", key="create_uni"):
                if new_name and new_name not in universes:
                    universes[new_name] = []
                    engine.save_universes(universes)
                    st.success(f"Created '{new_name}'")
                    st.rerun()

            if selected_uni and selected_uni != "Custom":
                if st.button("🗑️ Delete universe", key="del_uni"):
                    del universes[selected_uni]
                    engine.save_universes(universes)
                    st.rerun()

        with col_edit:
            if selected_uni:
                tickers = universes.get(selected_uni, [])

                st.subheader(f"Tickers in '{selected_uni}'")

                # Show current tickers with remove buttons
                if tickers:
                    for i, t in enumerate(tickers):
                        c1, c2 = st.columns([5, 1])
                        c1.text(t)
                        if c2.button("✕", key=f"rm_tk_{i}_{selected_uni}"):
                            universes[selected_uni].remove(t)
                            engine.save_universes(universes)
                            st.rerun()
                else:
                    st.caption("No tickers yet.")

                # Add ticker
                st.markdown("**Add ticker**")
                ac1, ac2 = st.columns([3, 1])
                with ac1:
                    new_tk = st.text_input("Bloomberg ticker", key="new_ticker_input", placeholder="e.g. USDJPY Curncy")
                with ac2:
                    st.markdown("<br>", unsafe_allow_html=True)
                    if st.button("Add", key="add_ticker_btn"):
                        if new_tk and new_tk not in universes[selected_uni]:
                            universes[selected_uni].append(new_tk.strip())
                            engine.save_universes(universes)
                            st.rerun()

                # Show last price snapshot
                if tickers:
                    st.markdown("---")
                    st.markdown("**Quick Snapshot (Last 5 Days)**")
                    
                    try:
                        from src.data import dao
                        start_d = _dt.datetime.now() - _dt.timedelta(days=7) # give 7 days for weekend buffer
                        end_d = _dt.datetime.now()
                        
                        # Use the new data_loader to pull all tickers in bulk from pikachu_v2
                        # Ensure use_sql_cache=True (default) but also allow fallback to API for speed
                        df_snap = dao.market.history(symbols=tuple(tickers), start=start_d.date(), end=end_d.date()).require_usable()
                        
                        if df_snap is not None and not df_snap.empty:
                            snap_rows = []
                            for t in tickers:
                                if t in df_snap.columns:
                                    s = df_snap[t].dropna()
                                    if len(s) > 0:
                                        last = s.iloc[-1]
                                        last_date = s.index[-1].strftime('%Y-%m-%d')
                                        chg = (s.iloc[-1] / s.iloc[-2] - 1) * 100 if len(s) > 1 else 0
                                        # To tell the user where it came from (Cache vs Live BBG)
                                        # Since get_history merges both, we'll label it DataHub
                                        snap_rows.append({"Ticker": t, "Last": round(last, 4), "1d Chg %": round(chg, 3), "Date": last_date, "Source": "DataHub"})
                                    else:
                                        snap_rows.append({"Ticker": t, "Last": "—", "1d Chg %": "—", "Date": "—", "Source": "No Data"})
                                else:
                                    snap_rows.append({"Ticker": t, "Last": "—", "1d Chg %": "—", "Date": "—", "Source": "No Data"})
                                    
                            st.dataframe(pd.DataFrame(snap_rows), use_container_width=True, hide_index=True)
                        else:
                            st.info("No recent data found in cache for this universe.")
                    except Exception as e:
                        st.error(f"Failed to load snapshot: {e}")

        # ── Diagnostics expander ─────────────────────────────────
        with st.expander("🧪 Run Diagnostics", expanded=False):
            results = []

            # 1. DB connectivity
            t0 = _time.time()
            try:
                tdict = get_cached_tables()
                elapsed = _time.time() - t0
                dbs_found = list(tdict.keys())
                results.append({"Test": "DB Connectivity", "Status": "PASS",
                                "Detail": f"{len(dbs_found)} DB(s) found ({', '.join(dbs_found)})",
                                "Time (ms)": round(elapsed * 1000, 1)})
            except Exception as ex:
                results.append({"Test": "DB Connectivity", "Status": "FAIL",
                                "Detail": str(ex)[:80], "Time (ms)": 0})

            # 2. Real data pull (SPX Index, ~2y lookback). Used as a sample
            #    DataFrame for transform diagnostics.  No np.random involved.
            sample_df = pd.DataFrame()
            t0 = _time.time()
            try:
                from src.data import dao
                end_d = _dt.datetime.now()
                start_d = end_d - _dt.timedelta(days=730)
                history = dao.market.history(symbols=("SPX Index",), start=start_d.date(), end=end_d.date()).require_usable()
                if history is not None and not history.empty:
                    series = history["SPX Index"].dropna()
                    sample_df = pd.DataFrame({"close_price": series})
                    sample_df.index.name = "datetime"
                elapsed = _time.time() - t0
                if sample_df.empty:
                    raise RuntimeError("Empty data frame returned from data_loader")
                results.append({
                    "Test": "Real Data Pull (SPX Index, 2Y)",
                    "Status": "PASS",
                    "Detail": f"{sample_df.shape[0]} rows from data_loader",
                    "Time (ms)": round(elapsed * 1000, 1),
                })
            except Exception as ex:
                results.append({
                    "Test": "Real Data Pull (SPX Index, 2Y)",
                    "Status": "FAIL",
                    "Detail": str(ex)[:80],
                    "Time (ms)  ": 0,
                })

            # 3. Z-Score
            t0 = _time.time()
            try:
                close_series = sample_df["close_price"]
                zscore_res = engine.apply_transform(close_series, "Z-Score", {"period": 30})
                elapsed = _time.time() - t0
                valid_pct = round(zscore_res.notna().mean() * 100, 1)
                results.append({"Test": "Transform: Z-Score", "Status": "PASS",
                                "Detail": f"{valid_pct}% valid values", "Time (ms)": round(elapsed * 1000, 1)})
            except Exception as ex:
                results.append({"Test": "Transform: Z-Score", "Status": "FAIL",
                                "Detail": str(ex)[:80], "Time (ms)": 0})

            # 4. RSI
            t0 = _time.time()
            try:
                rsi_res = engine.apply_transform(close_series, "RSI", {"period": 14})
                elapsed = _time.time() - t0
                valid_pct = round(rsi_res.notna().mean() * 100, 1)
                results.append({"Test": "Transform: RSI", "Status": "PASS",
                                "Detail": f"{valid_pct}% valid values", "Time (ms)": round(elapsed * 1000, 1)})
            except Exception as ex:
                results.append({"Test": "Transform: RSI", "Status": "FAIL",
                                "Detail": str(ex)[:80], "Time (ms)": 0})

            # 5. Momentum
            t0 = _time.time()
            try:
                mom_res = engine.apply_transform(close_series, "Momentum", {"short": 10, "long": 30})
                elapsed = _time.time() - t0
                valid_pct = round(mom_res.notna().mean() * 100, 1)
                results.append({"Test": "Transform: Momentum", "Status": "PASS",
                                "Detail": f"{valid_pct}% valid values", "Time (ms)": round(elapsed * 1000, 1)})
            except Exception as ex:
                results.append({"Test": "Transform: Momentum", "Status": "FAIL",
                                "Detail": str(ex)[:80], "Time (ms)": 0})

            # 6. Drawdown
            t0 = _time.time()
            try:
                dd_res = engine.apply_transform(close_series, "Drawdown", {"period": 30})
                elapsed = _time.time() - t0
                valid_pct = round(dd_res.notna().mean() * 100, 1)
                results.append({"Test": "Transform: Drawdown", "Status": "PASS",
                                "Detail": f"{valid_pct}% valid values", "Time (ms)": round(elapsed * 1000, 1)})
            except Exception as ex:
                results.append({"Test": "Transform: Drawdown", "Status": "FAIL",
                                "Detail": str(ex)[:80], "Time (ms)": 0})

            # 7. Helper
            t0 = _time.time()
            try:
                close_out = _get_close_from_df(sample_df)
                elapsed = _time.time() - t0
                results.append({"Test": "_get_close_from_df", "Status": "PASS",
                                "Detail": f"returned {close_out.name}", "Time (ms)": round(elapsed * 1000, 1)})
            except Exception as ex:
                results.append({"Test": "_get_close_from_df", "Status": "FAIL",
                                "Detail": str(ex)[:80], "Time (ms)": 0})

            # Summary metrics
            n_pass = sum(1 for r in results if r["Status"] == "PASS")
            n_fail = sum(1 for r in results if r["Status"] == "FAIL")
            total_ms = sum(r["Time (ms)"] for r in results)

            sm_col1, sm_col2, sm_col3, sm_col4 = st.columns(4)
            sm_col1.metric("Total Tests", len(results))
            sm_col2.metric("Passed", n_pass)
            sm_col3.metric("Failed", n_fail)
            sm_col4.metric("Total Time", f"{total_ms:.0f} ms")

            # Results table with colored badges
            def badge_html(status):
                if status == "PASS":
                    return '<span class="badge badge-pass">PASS</span>'
                if status == "FAIL":
                    return '<span class="badge badge-fail">FAIL</span>'
                return f'<span class="badge badge-warn">{status}</span>'

            rows_html = ""
            for r in results:
                rows_html += (
                    f"<tr>"
                    f"<td style='color:#c9d1d9'>{r['Test']}</td>"
                    f"<td style='text-align:center'>{badge_html(r['Status'])}</td>"
                    f"<td style='color:#8b949e;font-size:0.82rem'>{r['Detail']}</td>"
                    f"<td style='color:#58a6ff;text-align:right'>{r['Time (ms)']}</td>"
                    f"</tr>"
                )

            st.markdown(
                f"""
                <table style='width:100%;border-collapse:collapse;font-size:0.875rem'>
                    <thead>
                        <tr style='border-bottom:1px solid #30363d'>
                            <th style='color:#8b949e;text-align:left;padding:4px 8px'>Test</th>
                            <th style='color:#8b949e;text-align:center;padding:4px 8px'>Status</th>
                            <th style='color:#8b949e;text-align:left;padding:4px 8px'>Detail</th>
                            <th style='color:#8b949e;text-align:right;padding:4px 8px'>Time</th>
                        </tr>
                    </thead>
                    <tbody>{rows_html}</tbody>
                </table>
                """,
                unsafe_allow_html=True,
            )

    # =========================================================
    # STAGE 2 — Chart Explorer
    # =========================================================
    with s2:
        universes = engine.load_universes()
        custom_vars = engine.load_custom_vars()

        st.subheader("Chart Explorer")
        cc1, cc2, cc3, cc4 = st.columns([2, 1, 1, 1])
        with cc1:
            chart_uni = st.selectbox("Universe", list(universes.keys()), key="chart_uni")
        with cc2:
            lookback_map = {"1M": 30, "3M": 90, "1Y": 365, "3Y": 1095, "Max": 7300}
            lb_label = st.selectbox("Lookback", list(lookback_map.keys()), index=2, key="chart_lb")
            lb_days = lookback_map[lb_label]
        with cc3:
            normalize = st.checkbox("Normalize to 100", key="chart_norm")
        with cc4:
            log_scale = st.checkbox("Log Scale", key="chart_log")

        all_tickers = universes.get(chart_uni, []) + [f"[custom] {k}" for k in custom_vars.keys()]
        selected_tickers = st.multiselect("Select tickers to chart", all_tickers, default=all_tickers[:3] if all_tickers else [], key="chart_tickers")

        if selected_tickers and st.button("📈 Load & Plot", key="chart_plot_btn", type="primary"):
            fig = go.Figure()
            start_dt = _dt.datetime.now() - _dt.timedelta(days=lb_days)

            for tk in selected_tickers:
                try:
                    if tk.startswith("[custom] "):
                        var_name = tk.replace("[custom] ", "")
                        meta = custom_vars.get(var_name, {})
                        if "values" in meta:
                            series = pd.Series(meta["values"])
                            series.index = pd.to_datetime(series.index)
                        else:
                            continue
                    else:
                        from src.data import dao
                        df_tk = sdl.load_sql(tk, start_dt, _dt.datetime.now(), 'D')
                        if df_tk is None or df_tk.empty:
                            st.warning(f"No data for {tk}")
                            continue
                        series = _get_close_from_df(df_tk)

                    series = series.dropna().iloc[-lb_days:]
                    if not series.empty:
                        if normalize:
                            series = series / series.iloc[0] * 100
                    fig.add_trace(go.Scatter(x=series.index, y=series.values, mode='lines', name=tk, line=dict(width=2)))
                except Exception as e:
                    st.warning(f"{tk}: {e}")

            apply_plotly_theme(fig)
            fig.update_layout(
                height=520,
                hovermode="x unified",
                yaxis_type="log" if log_scale else "linear",
                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1)
            )
            st.plotly_chart(fig, use_container_width=True)

    # =========================================================
    # STAGE 3 — Transform & Save Custom Variable
    # =========================================================
    with s3:
        universes = engine.load_universes()
        custom_vars = engine.load_custom_vars()

        st.subheader("Transform & Save")
        all_tickers_flat = [t for tl in universes.values() for t in tl if not t.startswith("[")]

        tc1, tc2 = st.columns([2, 1])
        with tc1:
            base_ticker = st.selectbox("Base ticker", sorted(set(all_tickers_flat)), key="tx_ticker")
        with tc2:
            transform = st.selectbox("Transformation", engine.TRANSFORM_OPTIONS, key="tx_type")

        # Per-transform params
        params = {}
        p_col1, p_col2 = st.columns(2)
        with p_col1:
            params["period"] = st.number_input("Window / Period", 5, 500, 30, key="tx_period")
        with p_col2:
            if transform in ["Momentum", "MA Crossover Signal"]:
                params["short"] = st.number_input("Short period", 5, 100, 10, key="tx_short")
                params["long"] = st.number_input("Long period", 10, 200, 30, key="tx_long")
            elif transform == "Forward Returns":
                params["fwd"] = st.number_input("Forward days", 1, 60, 5, key="tx_fwd")
            elif transform == "Winsorize":
                params["lower"] = st.slider("Lower clip %", 0.0, 0.1, 0.01, key="tx_wlo")
                params["upper"] = st.slider("Upper clip %", 0.9, 1.0, 0.99, key="tx_whi")

        if "tx_preview_series" not in st.session_state:
            st.session_state.tx_preview_series = None
            st.session_state.tx_preview_name = None

        if st.button("▶ Preview Transformation", key="tx_preview_btn"):
            try:
                from src.data import dao
                df_base = sdl.load_sql(base_ticker, _dt.datetime.now() - _dt.timedelta(days=1460), _dt.datetime.now(), 'D')
                if df_base is None or df_base.empty:
                    st.error("Could not load base ticker from SQL.")
                else:
                    raw_series = _get_close_from_df(df_base).dropna()
                    result_series = engine.apply_transform(raw_series, transform, params)

                    st.session_state.tx_preview_series = result_series
                    st.session_state.tx_preview_name = f"{base_ticker.split()[0]}_{transform.replace(' ', '_')}"

                    # Dual chart: raw + transformed
                    fig2 = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.05,
                                         subplot_titles=[f"Raw: {base_ticker}", f"Transformed: {transform}"])
                    fig2.add_trace(go.Scatter(x=raw_series.index, y=raw_series.values, mode='lines',
                                              name="Raw", line=dict(color='#00d2ff', width=2)), row=1, col=1)
                    fig2.add_trace(go.Scatter(x=result_series.index, y=result_series.values, mode='lines',
                                              name=transform, line=dict(color='#ff9f1c', width=2)), row=2, col=1)
                    apply_plotly_theme(fig2)
                    fig2.update_layout(height=560, showlegend=False)
                    st.plotly_chart(fig2, use_container_width=True)
            except Exception as e:
                st.error(f"Preview error: {e}")

        # Save section
        if st.session_state.tx_preview_series is not None:
            st.markdown("---")
            st.markdown("### 💾 Save Custom Variable")
            sv1, sv2 = st.columns([3, 1])
            with sv1:
                save_name = st.text_input("Variable name", value=st.session_state.tx_preview_name, key="tx_save_name")
            with sv2:
                target_uni = st.selectbox("Add to universe", ["(none)"] + list(universes.keys()), key="tx_target_uni")

            if st.button("Save Variable", key="tx_save_btn", type="primary"):
                series = st.session_state.tx_preview_series
                meta = {
                    "source_ticker": base_ticker,
                    "transform": transform,
                    "params": params,
                    "created": pd.Timestamp.now().isoformat(),
                    "values": {str(k.date()): v for k, v in series.dropna().items()}
                }
                engine.save_custom_var(save_name, meta)

                if target_uni != "(none)":
                    tag = f"[custom] {save_name}"
                    if tag not in universes[target_uni]:
                        universes[target_uni].append(tag)
                        engine.save_universes(universes)

                st.success(f"✅ Saved '{save_name}' — available in Chart Explorer and Scenario Planner.")
                st.rerun()

        # Show existing custom variables
        if custom_vars:
            st.markdown("---")
            st.markdown("### Saved Custom Variables")
            rows = []
            for name, meta in custom_vars.items():
                rows.append({
                    "Name": name,
                    "Source": meta.get("source_ticker", ""),
                    "Transform": meta.get("transform", ""),
                    "Created": meta.get("created", "")[:10]
                })
            cdf = pd.DataFrame(rows)
            st.dataframe(cdf, use_container_width=True, hide_index=True)


