"""
FX Carry App — Streamlit UI

Interactive dashboard for:
- FX Carry Model: Macro-differential regression
- IR Curves: Interest rate curve viewer for HKD, USD, CNH, EUR, SGD
"""

import streamlit as st
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from datetime import datetime, date
from typing import List

from fx_carry_model import run_all_regressions, results_to_dataframe, ForecastResult
from ir_curves import (
    IRCurve, CurveSet, MarketData, DataSource, Currency,
    build_all_curves, get_interest_rate_differential,
    create_sample_market_data
)

# Page config
st.set_page_config(page_title="FX & Rates Dashboard", layout="wide")

# Sidebar navigation
st.sidebar.title("📊 Dashboard")
page = st.sidebar.radio(
    "Select Page",
    ["FX Carry Model", "IR Curves"],
    label_visibility="collapsed"
)


# =============================================================================
# FX Carry Model Page
# =============================================================================

def fx_carry_page():
    st.title("📈 FX Carry Model — Macro-Differential Regression")
    
    with st.sidebar:
        st.header("Settings")
        run_button = st.button("Run Model", type="primary")
        st.caption("Fetches 10Y monthly data from Bloomberg, runs OLS per pair.")
        
        st.markdown("---")
        st.markdown("**Variables (US-differential):**")
        st.markdown("- Swap rate (2Y)")
        st.markdown("- CPI expectation")
        st.markdown("- RGDP expectation")
        st.markdown("- M1 velocity")
        st.markdown("- M1 growth")
        st.markdown("- Private debt growth")
    
    # Session state
    if "results_df" not in st.session_state:
        st.session_state.results_df = None
        st.session_state.last_run = None
    
    if run_button:
        with st.spinner("Running regressions..."):
            results = run_all_regressions()
            if results:
                st.session_state.results_df = results_to_dataframe(results)
                st.session_state.last_run = datetime.now()
                st.success(f"Completed — {len(results)} pairs processed")
            else:
                st.error("No results returned")
    
    # Display results
    if st.session_state.results_df is not None:
        df = st.session_state.results_df
        
        # Top metrics
        top = df.iloc[0]
        col1, col2, col3, col4 = st.columns(4)
        col1.metric("Top Forecast", top["Pair"], f"{top['% Diff']:+.2%}")
        col2.metric("E[Move]", f"{top['% Diff']:+.2%}")
        col3.metric("R²", f"{top['R²']:.3f}")
        col4.metric("Level", f"{top['Level']:.1f}")
        
        st.markdown("---")
        
        # Main table with inline bar chart
        st.markdown("### Currency Forecasts (sorted by % Diff)")
        
        # Format columns for display
        display_df = df.copy()
        display_df["% Diff"] = display_df["% Diff"].apply(lambda x: f"{x:+.2%}")
        display_df["R²"] = display_df["R²"].apply(lambda x: f"{x:.3f}")
        display_df["Level"] = display_df["Level"].apply(lambda x: f"{x:.1f}")
        display_df["N"] = display_df["N"].apply(lambda x: f"{int(x)}")
        
        # Build Plotly figure with bars embedded in table
        fig = go.Figure()
        
        # Add bar trace for each row
        for idx, row in df.iterrows():
            pair = row["Pair"]
            pct_diff = row["% Diff"]
            
            # Color based on direction
            color = "green" if pct_diff > 0 else "red"
            
            fig.add_trace(go.Bar(
                x=[pct_diff],
                y=[pair],
                orientation="h",
                marker_color=color,
                showlegend=False,
                hovertemplate=f"{pair}: {pct_diff:+.2%}<extra></extra>",
            ))
        
        fig.update_layout(
            barmode="relative",
            height=600,
            xaxis_title="% Diff (Expected Move)",
            yaxis_title="",
            yaxis=dict(autorange="reversed"),
            margin=dict(l=100, r=50, t=30, b=30),
            xaxis=dict(
                tickformat="+.0%",
                zeroline=True,
                zerolinecolor="gray",
            ),
        )
        
        st.plotly_chart(fig, use_container_width=True)
        
        # Full table with R²
        st.markdown("### Detailed Results")
        
        table_cols = ["Pair", "Level", "% Diff", "R²", "N"]
        st.dataframe(
            display_df[table_cols],
            use_container_width=True,
            hide_index=True,
        )
        
        # Variable contribution breakdown
        st.markdown("### Variable Contributions (Top 10)")
        
        contrib_cols = ["Swap Contrib", "CPI Contrib", "RGDP Contrib", "M1 Vel Contrib", "M1 Growth Contrib", "Debt Contrib"]
        
        fig_contrib = go.Figure()
        
        top10 = df.head(10)
        for col in contrib_cols:
            fig_contrib.add_trace(go.Bar(
                name=col.replace(" Contrib", ""),
                x=top10["Pair"],
                y=top10[col],
            ))
        
        fig_contrib.update_layout(
            barmode="group",
            height=400,
            xaxis_title="Currency Pair",
            yaxis_title="Contribution",
            legend_title="Variable",
        )
        
        st.plotly_chart(fig_contrib, use_container_width=True)
        
        # Last run timestamp
        if st.session_state.last_run:
            st.caption(f"Last run: {st.session_state.last_run.strftime('%Y-%m-%d %H:%M:%S')}")
    
    else:
        st.info("Click 'Run Model' in the sidebar to fetch data and run regressions.")
        
        st.markdown("""
        ### How it works
        
        1. **Data**: Fetches 10Y monthly Bloomberg data for 25 USDXXX pairs
        2. **Features**: Computes US-differential for 6 macro variables per pair
        3. **Regression**: OLS of spot % change on (differentials + 1-3 month lags)
        4. **Forecast**: Aggregates latest differential contributions → expected % move
        
        The table shows which currencies are most over/under-valued based on 
        macro fundamentals (carry, growth, money supply, debt).
        """)


# =============================================================================
# IR Curves Page
# =============================================================================

def ir_curves_page():
    st.title("💹 Interest Rate Curves")
    
    # Sidebar controls
    with st.sidebar:
        st.header("Curve Settings")
        
        data_source = st.selectbox(
            "Data Source",
            ["Sample (Testing)", "Bloomberg API", "SQL Database", "CSV Files"],
            index=0
        )
        
        val_date = st.date_input("Valuation Date", value=date.today())
        
        interpolation = st.selectbox(
            "Interpolation",
            ["log_linear", "linear", "cubic"],
            index=0
        )
        
        build_button = st.button("Build Curves", type="primary")
        
        st.markdown("---")
        st.markdown("**Currencies:**")
        st.markdown("HKD, USD, CNH, EUR, SGD")
        
        st.markdown("---")
        st.markdown("**Curves:**")
        st.markdown("- Zero Rates")
        st.markdown("- Forward Rates")
        st.markdown("- Discount Factors")
    
    # Initialize session state
    if "curve_set" not in st.session_state:
        st.session_state.curve_set = None
    
    if "curve_df" not in st.session_state:
        st.session_state.curve_df = None
    
    # Build curves on button press
    if build_button:
        with st.spinner("Building curves..."):
            try:
                # Map selection to DataSource enum
                source_map = {
                    "Sample (Testing)": DataSource.SAMPLE,
                    "Bloomberg API": DataSource.BLOOMBERG_API,
                    "SQL Database": DataSource.SQL,
                    "CSV Files": DataSource.CSV,
                }
                source = source_map[data_source]
                
                # Build curves
                curves = build_all_curves(
                    source=source,
                    val_date=val_date,
                    sql_connection="mssql+pyodbc://..." if source == DataSource.SQL else None,
                    csv_path="./csv" if source == DataSource.CSV else None
                )
                
                st.session_state.curve_set = curves
                st.session_state.curve_df = curves.get_all_curves_dataframe()
                st.session_state.curve_last_run = datetime.now()
                
                st.success("Curves built successfully!")
            except Exception as e:
                st.error(f"Error building curves: {e}")
                st.session_state.curve_set = None
    
    # Display curves if available
    if st.session_state.curve_set is not None:
        curves = st.session_state.curve_set
        
        # Currency selection for individual curves
        st.markdown("### Zero Rate Curves")
        
        currencies = list(curves.curves.keys())
        selected_ccys = st.multiselect(
            "Select Currencies to Display",
            options=currencies,
            default=currencies,
            format_func=lambda x: x.value
        )
        
        # Build the zero rate comparison chart
        fig_zero = go.Figure()
        
        tenors_list = ["1M", "3M", "6M", "1Y", "2Y", "3Y", "5Y", "7Y", "10Y", "15Y", "20Y", "30Y"]
        
        color_map = {
            Currency.HKD: "#1f77b4",
            Currency.USD: "#ff7f0e",
            Currency.CNH: "#2ca02c",
            Currency.EUR: "#d62728",
            Currency.SGD: "#9467bd",
        }
        
        for ccy in selected_ccys:
            curve = curves.get_curve(ccy)
            if curve:
                zero_rates = []
                for tenor in tenors_list:
                    try:
                        rate = curve.get_zero_rate_tenor(tenor) * 100
                        zero_rates.append(rate)
                    except:
                        zero_rates.append(None)
                
                fig_zero.add_trace(go.Scatter(
                    x=tenors_list,
                    y=zero_rates,
                    mode="lines+markers",
                    name=ccy.value,
                    line=dict(color=color_map.get(ccy, None), width=2),
                    marker=dict(size=8),
                    hovertemplate=f"{ccy.value}: %{{y:.4f}}%<extra></extra>",
                ))
        
        fig_zero.update_layout(
            height=500,
            xaxis_title="Tenor",
            yaxis_title="Zero Rate (%)",
            legend_title="Currency",
            hovermode="x unified",
        )
        
        st.plotly_chart(fig_zero, use_container_width=True)
        
        # Forward Rates Chart
        st.markdown("### Forward Rates")
        
        fwd_matrix = curves.get_forward_rates_matrix(tenors_list)
        
        # Prepare forward data for selected currencies
        fig_fwd = go.Figure()
        
        for ccy in selected_ccys:
            row = fwd_matrix[fwd_matrix["Currency"] == ccy.value]
            if not row.empty:
                fwd_cols = [col for col in fwd_matrix.columns if col.startswith("Fwd_")]
                fwd_values = row[fwd_cols].values[0]
                tenor_labels = [col.replace("Fwd_", "") for col in fwd_cols]
                
                fig_fwd.add_trace(go.Scatter(
                    x=tenor_labels,
                    y=fwd_values,
                    mode="lines+markers",
                    name=ccy.value,
                    line=dict(color=color_map.get(ccy, None), width=2),
                    marker=dict(size=8),
                ))
        
        fig_fwd.update_layout(
            height=450,
            xaxis_title="Tenor",
            yaxis_title="Forward Rate (%)",
            legend_title="Currency",
            hovermode="x unified",
        )
        
        st.plotly_chart(fig_fwd, use_container_width=True)
        
        # Interest Rate Differential Table
        st.markdown("### Interest Rate Differentials (vs USD)")
        
        diff_data = []
        for ccy in currencies:
            if ccy != Currency.USD:
                try:
                    diff_1y = get_interest_rate_differential(curves, Currency.USD, ccy, "1Y") * 100
                    diff_5y = get_interest_rate_differential(curves, Currency.USD, ccy, "5Y") * 100
                    diff_10y = get_interest_rate_differential(curves, Currency.USD, ccy, "10Y") * 100
                    diff_data.append({
                        "Currency": ccy.value,
                        "1Y Diff (%)": f"{diff_1y:+.4f}",
                        "5Y Diff (%)": f"{diff_5y:+.4f}",
                        "10Y Diff (%)": f"{diff_10y:+.4f}",
                    })
                except Exception as e:
                    diff_data.append({
                        "Currency": ccy.value,
                        "1Y Diff (%)": "N/A",
                        "5Y Diff (%)": "N/A",
                        "10Y Diff (%)": "N/A",
                    })
        
        if diff_data:
            st.dataframe(
                pd.DataFrame(diff_data),
                use_container_width=True,
                hide_index=True
            )
        
        # Detailed Curve Data Table
        st.markdown("### Detailed Curve Data")
        
        if st.session_state.curve_df is not None:
            # Filter by selected currencies
            display_df = st.session_state.curve_df[
                st.session_state.curve_df["Currency"].isin([ccy.value for ccy in selected_ccys])
            ].copy()
            
            # Format for display
            display_df["ZeroRatePct"] = display_df["ZeroRatePct"].apply(lambda x: f"{x:.4f}")
            display_df["ForwardRatePct"] = display_df["ForwardRatePct"].apply(lambda x: f"{x:.4f}")
            display_df["DiscountFactor"] = display_df["DiscountFactor"].apply(lambda x: f"{x:.6f}")
            display_df["YearFrac"] = display_df["YearFrac"].apply(lambda x: f"{x:.3f}")
            
            st.dataframe(
                display_df[["Currency", "Tenor", "ZeroRatePct", "ForwardRatePct", "DiscountFactor", "YearFrac"]],
                use_container_width=True,
                hide_index=True
            )
        
        # Carry Trade Matrix (Heatmap)
        st.markdown("### Carry Trade Matrix (1Y IR Differential)")
        
        carry_matrix = []
        for ccy1 in currencies:
            row = {"Currency": ccy1.value}
            for ccy2 in currencies:
                if ccy1 != ccy2:
                    try:
                        diff = get_interest_rate_differential(curves, ccy1, ccy2, "1Y") * 100
                        row[ccy2.value] = round(diff, 4)
                    except:
                        row[ccy2.value] = None
                else:
                    row[ccy2.value] = 0.0
            carry_matrix.append(row)
        
        carry_df = pd.DataFrame(carry_matrix).set_index("Currency")
        
        fig_heatmap = go.Figure(data=go.Heatmap(
            z=carry_df.values,
            x=carry_df.columns,
            y=carry_df.index,
            colorscale="RdYlGn",
            center=dict(z=0),
            text=carry_df.values,
            texttemplate="%{text:.2f}%",
            textfont={"size": 10},
            hovertemplate="Long %{y} vs %{x}: %{text:.2f}%<extra></extra>",
        ))
        
        fig_heatmap.update_layout(
            height=400,
            xaxis_title="Funding Currency",
            yaxis_title="Investment Currency",
        )
        
        st.plotly_chart(fig_heatmap, use_container_width=True)
        
        # Last run timestamp
        if st.session_state.get("curve_last_run"):
            st.caption(f"Curves built: {st.session_state.curve_last_run.strftime('%Y-%m-%d %H:%M:%S')}")
    
    else:
        st.info("Click 'Build Curves' in the sidebar to generate interest rate curves.")
        
        st.markdown("""
        ### How it works
        
        1. **Data**: Fetches market data (deposits, swaps) for 5 currencies
        2. **Bootstrap**: Constructs yield curves using QuantLib piecewise bootstrapping
        3. **Output**: Zero rates, forward rates, discount factors, and carry matrices
        
        **Supported Currencies:** HKD, USD, CNH, EUR, SGD
        
        **Data Sources:**
        - Sample: Hypothetical rates for testing
        - Bloomberg API: Real-time market data
        - SQL Database: Pre-stored rates
        - CSV Files: Manual rate loading
        """)


# =============================================================================
# Main
# =============================================================================

if page == "FX Carry Model":
    fx_carry_page()
else:
    ir_curves_page()
