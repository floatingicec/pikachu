import streamlit as st
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
from datetime import datetime

from src.dashboard.utils import apply_plotly_theme

def render_macro_scoring_tab():
    """🌎 9-Angle Macro Scoring Framework."""
    from src.strategies.macro_framework import COUNTRY_INFO, DEFAULT_WEIGHTS, ANGLE_INFO, ANGLE_DISPLAY_NAMES, MacroFramework
    from src.strategies.macro_runner import load_cached_scores

    st.markdown("### 🌎 9-Angle Macro Scoring Framework")
    st.markdown("*Comprehensive fundamental evaluation across 20 global economies (Asia + G7)*")
    st.markdown("---")

    def standardize_df_scores(df: pd.DataFrame) -> pd.DataFrame:
        if df.empty:
            return df
        rename_map = {}
        for col in df.columns:
            col_lower = col.lower()
            if col_lower == 'country_code':
                rename_map[col] = 'Country'
            elif col_lower == 'composite_score':
                rename_map[col] = 'Composite Score'
            elif col_lower in ('overall_sentiment', 'sentiment'):
                rename_map[col] = 'Sentiment'
            elif col_lower in ('report_date', 'date'):
                rename_map[col] = 'Date'
            for angle in ['CA', 'CPI', 'GROWTH', 'FCI', 'MON', 'GFS', 'TOT', 'KA', 'WGI']:
                if col_lower == f"{angle.lower()}_score":
                    rename_map[col] = angle
        return df.rename(columns=rename_map)

    # Load latest cached scores
    with st.spinner("Loading latest macro scores..."):
        try:
            df_scores = load_cached_scores()
            df_scores = standardize_df_scores(df_scores)
        except Exception as e:
            st.error(f"Failed to load cached scores: {e}")
            df_scores = pd.DataFrame()

    if df_scores.empty:
        st.warning("No pre-computed macro scores found. Run the macro data pipeline (`macro_runner.py`) first.")
        st.info("You can also run a live computation below, but it may take several minutes to fetch all Bloomberg data.")
        
        if st.button("🔄 Compute Live Scores (Warning: Slow)", type="primary"):
            with st.spinner("Fetching data and computing scores (this will take a while)..."):
                try:
                    mf = MacroFramework()
                    df_scores = mf.compute_all_scores()
                    df_scores = standardize_df_scores(df_scores)
                    st.success("Live computation complete!")
                except Exception as e:
                    st.error(f"Live computation failed: {e}")
                    return
        else:
            return

    # Tabs for different views
    macro_tabs = st.tabs(["🏆 Global Leaderboard", "🕸️ Country Radar", "⚖️ Framework Weights", "📊 Detailed Breakdown"])

    # ── Tab 1: Global Leaderboard ──
    with macro_tabs[0]:
        st.subheader("Global Macro Leaderboard")
        st.caption("Countries ranked by composite macro score (0-100, higher is stronger fundamentals)")
        
        # Filter regions
        regions = list(set([info["region"] for info in COUNTRY_INFO.values()]))
        selected_regions = st.multiselect("Filter Regions", regions, default=regions)
        
        if not selected_regions:
            st.warning("Please select at least one region.")
        else:
            # Filter and display
            disp_df = df_scores.copy()
            disp_df["Region"] = disp_df["Country"].apply(lambda x: COUNTRY_INFO.get(x, {}).get("region", "Unknown"))
            disp_df = disp_df[disp_df["Region"].isin(selected_regions)]
            disp_df = disp_df.sort_values("Composite Score", ascending=False).reset_index(drop=True)
            
            # Leaderboard Bar Chart
            fig = go.Figure()
            
            # Color by region
            color_map = {"Asia": "#4361ee", "G7": "#f72585"}
            colors = [color_map.get(r, "#00d2ff") for r in disp_df["Region"]]
            
            fig.add_trace(go.Bar(
                x=disp_df["Country"],
                y=disp_df["Composite Score"],
                marker_color=colors,
                text=disp_df["Composite Score"].round(1),
                textposition='auto',
            ))
            
            fig.update_layout(
                title="Composite Macro Score by Country",
                yaxis_title="Composite Score (0-100)",
                height=450,
                xaxis={'categoryorder':'total descending'}
            )
            apply_plotly_theme(fig)
            st.plotly_chart(fig, use_container_width=True)
            
            # Simple datatable
            st.markdown("**Leaderboard Data**")
            cols_to_show = ["Country", "Composite Score", "Sentiment"]
            st.dataframe(disp_df[cols_to_show], use_container_width=True, hide_index=True)

    # ── Tab 2: Country Radar ──
    with macro_tabs[1]:
        st.subheader("Country Radar Comparison")
        st.caption("Compare the 9 fundamental angles between two countries.")
        
        all_countries = df_scores["Country"].tolist()
        c1, c2 = st.columns(2)
        with c1:
            country_a = st.selectbox("Country A", all_countries, index=0)
        with c2:
            default_idx = 1 if len(all_countries) > 1 else 0
            country_b = st.selectbox("Country B", all_countries, index=default_idx)
            
        if country_a and country_b:
            data_a = df_scores[df_scores["Country"] == country_a].iloc[0]
            data_b = df_scores[df_scores["Country"] == country_b].iloc[0]
            
            angles = list(DEFAULT_WEIGHTS.keys())
            display_angles = [ANGLE_DISPLAY_NAMES.get(a, a) for a in angles]
            
            # Extract scores for the radar
            scores_a = [data_a.get(a, 0) for a in angles]
            scores_b = [data_b.get(a, 0) for a in angles]
            
            # Close the radar loop
            display_angles.append(display_angles[0])
            scores_a.append(scores_a[0])
            scores_b.append(scores_b[0])
            
            fig_radar = go.Figure()
            
            fig_radar.add_trace(go.Scatterpolar(
                r=scores_a,
                theta=display_angles,
                fill='toself',
                name=country_a,
                line_color='#00d2ff',
                fillcolor='rgba(0, 210, 255, 0.2)'
            ))
            
            fig_radar.add_trace(go.Scatterpolar(
                r=scores_b,
                theta=display_angles,
                fill='toself',
                name=country_b,
                line_color='#f72585',
                fillcolor='rgba(247, 37, 133, 0.2)'
            ))
            
            fig_radar.update_layout(
                polar=dict(
                    radialaxis=dict(
                        visible=True,
                        range=[0, 100],
                        gridcolor='rgba(255, 255, 255, 0.1)',
                        linecolor='rgba(255, 255, 255, 0.1)'
                    ),
                    angularaxis=dict(
                        gridcolor='rgba(255, 255, 255, 0.1)',
                        linecolor='rgba(255, 255, 255, 0.1)'
                    ),
                    bgcolor='rgba(0,0,0,0)'
                ),
                showlegend=True,
                height=550,
                paper_bgcolor='rgba(0,0,0,0)',
                plot_bgcolor='rgba(0,0,0,0)',
                font=dict(color='#e6edf3')
            )
            
            st.plotly_chart(fig_radar, use_container_width=True)

    # ── Tab 3: Framework Weights ──
    with macro_tabs[2]:
        st.subheader("Scoring Framework Configuration")
        st.caption("How the 9 angles are weighted into the final Composite Score.")
        
        w_df = pd.DataFrame([
            {"Angle": ANGLE_DISPLAY_NAMES.get(k, k), "Weight (%)": v * 100}
            for k, v in DEFAULT_WEIGHTS.items()
        ]).sort_values("Weight (%)", ascending=False)
        
        c1, c2 = st.columns([1, 1])
        with c1:
            st.dataframe(w_df, use_container_width=True, hide_index=True)
            
        with c2:
            fig_pie = px.pie(w_df, values='Weight (%)', names='Angle', hole=0.4, 
                            color_discrete_sequence=px.colors.qualitative.Prism)
            fig_pie.update_layout(
                paper_bgcolor='rgba(0,0,0,0)',
                plot_bgcolor='rgba(0,0,0,0)',
                font=dict(color='#e6edf3'),
                showlegend=False
            )
            fig_pie.update_traces(textposition='inside', textinfo='percent+label')
            st.plotly_chart(fig_pie, use_container_width=True)
            
        st.markdown("### Angle Definitions")
        for k, v in ANGLE_INFO.items():
            st.markdown(f"**{ANGLE_DISPLAY_NAMES.get(k, k)}:** {v}")

    # ── Tab 4: Detailed Breakdown ──
    with macro_tabs[3]:
        st.subheader("Detailed Angle Scores")
        st.caption("All individual angle scores (0-100) per country.")
        
        # Color coding for heatmap style
        def background_gradient(s):
            if s.name in ['Country', 'Date', 'Sentiment']:
                return ['' for _ in s]
            
            return [
                f'background-color: rgba(0, 255, 0, {v/100 * 0.4})' if type(v) in (int, float) and v >= 50 
                else f'background-color: rgba(255, 0, 0, {(100-v)/100 * 0.4})' if type(v) in (int, float) and v < 50
                else '' for v in s
            ]
            
        st.dataframe(df_scores.style.apply(background_gradient), use_container_width=True, hide_index=True)

