import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
import ast
import logging
from src.dashboard.engines.data_analysis_engine import DataAnalysisEngine

logger = logging.getLogger(__name__)

@st.fragment
def render_data_analysis_tab():
    """Render the Data Analysis tab in Streamlit."""
    st.title("📊 Data Analysis")
    st.markdown("Quantitative research workbench powered by analytical engines and DataHub DAO.")
    
    st.subheader("1. Load Data")
    data_source = st.radio("Data Source", ["Database (Fast)", "Sample Data", "Upload CSV"], key="da_source")
    
    df = None
    
    if data_source == "Database (Fast)":
        with st.expander("📂 Select from Database", expanded=True):
            try:
                from src.dashboard.utils import get_cached_tables, load_data_from_db
                tables_dict = get_cached_tables()
            except Exception:
                tables_dict = {}
                
            col_db1, col_db2 = st.columns(2)
            with col_db1:
                db_keys = list(tables_dict.keys()) if tables_dict else ["pikachu_v2"]
                selected_db = st.selectbox("Database", db_keys, key="da_db")
            with col_db2:
                tables = tables_dict.get(selected_db, [])
                selected_table = st.selectbox("Table", tables, key="da_table") if tables else None
                if not tables:
                    st.warning("No tables available in catalog.")
            
            if tables and selected_table:
                col_load1, col_load2 = st.columns(2)
                with col_load1:
                    limit = st.number_input("Rows to load", 100, 10000, 2000, key="da_limit")
                with col_load2:
                    if st.button("Load from Database", key="load_da_db"):
                        with st.spinner(f"Loading {selected_table}..."):
                            df = load_data_from_db(selected_db, selected_table, limit)
                        if not df.empty:
                            st.session_state.da_data = df
                            st.session_state.da_source_val = f"{selected_db}.{selected_table}"
                            st.success(f"Loaded {len(df)} rows from {selected_db}.{selected_table}")

                if st.session_state.get("da_data") is not None and st.session_state.get("da_source_val") == f"{selected_db}.{selected_table}":
                    st.info(f"✓ Using cached data: {len(st.session_state.da_data)} rows")
                    df = st.session_state.da_data
    
    elif data_source == "Sample Data":
        @st.cache_data
        def load_sample_data():
            engine = DataAnalysisEngine()
            return engine.generate_sample_data()
        df = load_sample_data()
    else:
        uploaded = st.file_uploader("Upload CSV", type="csv", key="da_upload")
        if uploaded:
            @st.cache_data
            def load_uploaded_csv(uploaded_file):
                df_up = pd.read_csv(uploaded_file)
                for dt_col in ['datetime', 'Date', 'date', 'Timestamp', 'time']:
                    if dt_col in df_up.columns:
                        df_up[dt_col] = pd.to_datetime(df_up[dt_col], errors='coerce')
                        df_up = df_up.dropna(subset=[dt_col]).sort_values(by=dt_col).set_index(dt_col)
                        break
                return df_up
            df = load_uploaded_csv(uploaded)
    
    if df is not None:
        st.dataframe(df, use_container_width=True, height=300)
        
        st.subheader("2. Select Analysis")
        analysis_type = st.selectbox(
            "Analysis Type",
            [
                "Risk Scoring (VAR)",
                "JPY Intervention Detector",
                "Bubble Detection",
                "Historical Event Analysis",
                "Momentum Analysis",
                "Stress Test"
            ]
        )
        
        engine = DataAnalysisEngine()
        
        if analysis_type == "Risk Scoring (VAR)":
            st.subheader("VAR Risk Scoring")
            col1, col2 = st.columns(2)
            with col1:
                periods = st.multiselect("Lookback Periods", [1, 5, 10, 20, 60], default=[5, 20])
            with col2:
                confidence = st.slider("Confidence Level", 0.90, 0.99, 0.95)
            
            if st.button("Calculate Risk Scores"):
                with st.spinner("Calculating Risk Scores..."):
                    try:
                        result = engine.run_risk_scoring(df, periods, confidence)
                        st.dataframe(result, use_container_width=True)
                        
                        fig = go.Figure()
                        if not result.empty:
                            for col in result.columns:
                                fig.add_trace(go.Bar(x=result.index, y=result[col], name=col))
                            fig.update_layout(
                                title="Risk Metrics (VAR & CVAR)", 
                                template="plotly_white", 
                                paper_bgcolor="rgba(0,0,0,0)", 
                                plot_bgcolor="rgba(0,0,0,0)",
                                margin=dict(l=20, r=20, t=40, b=20)
                            )
                            st.plotly_chart(fig, use_container_width=True)
                    except Exception as e:
                        st.error(f"Error calculating Risk Scores: {e}")

        elif analysis_type == "JPY Intervention Detector":
            st.subheader("JPY Intervention Detector")
            st.markdown("Identify market intervention signatures based on Volume Z-Scores and price drops.")
            col1, col2 = st.columns(2)
            with col1:
                vol_z = st.number_input("Volume Z-Score Threshold", 0.5, 10.0, 2.0, 0.1)
            with col2:
                px_pct = st.number_input("Price Change % Threshold", -10.0, 0.0, -1.5, 0.1)
                
            if st.button("Detect Interventions"):
                with st.spinner("Running intervention detector..."):
                    try:
                        res = engine.run_jpy_intervention_detector(df, vol_z, px_pct)
                        st.dataframe(res.tail(30), use_container_width=True)
                        
                        interventions = res[res['Is_Intervention'] == True]
                        fig = go.Figure()
                        fig.add_trace(go.Scatter(x=res.index, y=res['Price'], mode='lines', name='Price', line=dict(color='#1890ff')))
                        if not interventions.empty:
                            fig.add_trace(go.Scatter(
                                x=interventions.index,
                                y=interventions['Price'],
                                mode='markers',
                                name='Intervention Event',
                                marker=dict(color='red', size=10, symbol='triangle-down')
                            ))
                        fig.update_layout(
                            title=f"JPY Interventions ({len(interventions)} detected)",
                            template="plotly_white",
                            paper_bgcolor="rgba(0,0,0,0)",
                            plot_bgcolor="rgba(0,0,0,0)"
                        )
                        st.plotly_chart(fig, use_container_width=True)
                    except Exception as e:
                        st.error(f"Error detecting interventions: {e}")
        
        elif analysis_type == "Bubble Detection":
            st.subheader("Market Bubble Detection")
            if st.button("Run Bubble Detection"):
                with st.spinner("Running bubble detection..."):
                    try:
                        res = engine.run_bubble_detection(df)
                        st.dataframe(res.tail(30), use_container_width=True)
                        
                        fig = go.Figure()
                        fig.add_trace(go.Scatter(x=res.index, y=res['Bubble Score'], mode='lines', name='Bubble Score', line=dict(color='#faad14')))
                        fig.update_layout(
                            title="Market Bubble Score (0-100)",
                            template="plotly_white",
                            paper_bgcolor="rgba(0,0,0,0)",
                            plot_bgcolor="rgba(0,0,0,0)"
                        )
                        st.plotly_chart(fig, use_container_width=True)
                    except Exception as e:
                        st.error(f"Error running bubble detection: {e}")
        
        elif analysis_type == "Historical Event Analysis":
            st.subheader("Historical Event Analysis")
            event_dates = st.text_input("Event Dates (YYYY-MM-DD, comma separated)", "2023-06-01, 2023-09-01, 2023-12-01")
            period = st.text_input("Period (e.g., [-3,-1,0,1,3,5,10])", "[-3,-1,0,1,3,5,10]")
            mode = st.selectbox("Mode", ["A", "M", "C", "SD"])
            
            if st.button("Run Analysis"):
                try:
                    dates_list = [d.strip() for d in event_dates.split(',') if d.strip()]
                    result = engine.run_historical_event_analysis(df, dates_list, ast.literal_eval(period), mode)
                    st.dataframe(result, use_container_width=True)
                except Exception as e:
                    st.error(f"Error: {e}")
        
        elif analysis_type == "Momentum Analysis":
            st.subheader("Momentum Analysis")
            col1, col2, col3 = st.columns(3)
            with col1:
                lb = st.number_input("Lookback", 500, 5000, 2500)
            with col2:
                zlb = st.number_input("Z-Lookback", 50, 500, 252)
            with col3:
                avg = st.selectbox("Average Type", ["S", "E"])
            
            if st.button("Calculate Momentum"):
                try:
                    result_css = engine.run_momentum_analysis(df, lb, zlb, avg)
                    st.subheader("Momentum Signals & Scores")
                    st.dataframe(result_css.tail(20), use_container_width=True)
                    
                    if not result_css.empty:
                        fig = go.Figure()
                        for col in result_css.columns[:5]:
                            fig.add_trace(go.Scatter(x=result_css.index, y=result_css[col], name=str(col)))
                        fig.update_layout(
                            title="Momentum Signals",
                            template="plotly_white",
                            paper_bgcolor="rgba(0,0,0,0)",
                            plot_bgcolor="rgba(0,0,0,0)"
                        )
                        st.plotly_chart(fig, use_container_width=True)
                except Exception as e:
                    st.error(f"Error: {e}")
        
        elif analysis_type == "Stress Test":
            st.subheader("Stress Test")
            shocks = st.text_input("Shock Percentages (comma separated)", "-5, -10, -15, -20, -25")
            
            if st.button("Run Stress Test"):
                try:
                    shock_list = [float(s.strip()) for s in shocks.split(',') if s.strip()]
                    result = engine.run_stress_test(df, shock_list)
                    st.dataframe(result, use_container_width=True)
                    
                    fig = go.Figure()
                    fig.add_trace(go.Bar(
                        x=result['shock_pct'],
                        y=result['loss_amount'],
                        marker_color=['#ff4d4f' if x < 0 else '#52c41a' for x in result['shock_pct']]
                    ))
                    fig.update_layout(
                        title="Stress Test Results",
                        xaxis_title="Shock %",
                        yaxis_title="Loss Amount",
                        template="plotly_white",
                        paper_bgcolor="rgba(0,0,0,0)",
                        plot_bgcolor="rgba(0,0,0,0)"
                    )
                    st.plotly_chart(fig, use_container_width=True)
                except Exception as e:
                    st.error(f"Error: {e}")


