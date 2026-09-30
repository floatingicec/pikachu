import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import datetime

# Import our new modules
from src.pricing.futures_curve import FuturesCurvePricer
from src.pricing.commodity_spreads import CommoditySpreadPricer
from src.data.commodity_fundamentals import CommodityFundamentals
from src.pricing.precious_metals import PreciousMetalsPricer
from src.dashboard.utils import load_data_from_db

def render_commodity_tab():
    """Render the Commodity Monitor Tab."""
    from src.dashboard.widgets.regime_badge import render_regime_badge
    render_regime_badge()
    st.markdown("### 🛢️ Commodity Monitor")
    st.markdown("*Futures Curves, Spreads, Fundamentals & Precious Metals Models*")
    st.markdown("---")
    
    sub_tabs = st.tabs([
        "📈 Futures Curves",
        "⚖️ Spreads & RV",
        "📊 Fundamentals",
        "✨ Precious Metals",
        "🫧 Gold Bubble",
        "🧭 Dislocations"
    ])
    
    with sub_tabs[0]:
        render_futures_curve_tab()
    with sub_tabs[1]:
        render_spreads_tab()
    with sub_tabs[2]:
        render_fundamentals_tab()
    with sub_tabs[3]:
        render_precious_metals_tab()
    with sub_tabs[4]:
        render_gold_bubble_monitor_tab()
    with sub_tabs[5]:
        render_commodity_dislocation_tab()

def render_futures_curve_tab():
    st.markdown("#### 📈 Futures Curve Structure")
    
    col1, col2 = st.columns([1, 3])
    
    with col1:
        commodity = st.selectbox("Select Commodity", 
                                 ["WTI", "Brent", "Gold", "Silver", "Copper", "Natural Gas", "Corn", "Soybeans"],
                                 key="fc_commodity")
        
        pricer = FuturesCurvePricer()
        
        with st.spinner("Fetching curve data..."):
            try:
                table_name = "CL_curve" if commodity == "WTI" else f"{commodity.lower()}_curve"
                raw_df = load_data_from_db('pikachu_v2', table_name, limit=1)
                
                if raw_df.empty:
                    from src.dashboard.utils import get_table_data
                    raw_df = get_table_data('pikachu_v2', table_name, limit=1)
                    if raw_df.empty:
                        raise ValueError(f"No data found in {table_name}")
                
                # Melt the raw_df from wide format to long format
                latest_row = raw_df.drop(columns=['Date', 'Timestamp', 'id', 'index', 'datetime'], errors='ignore')
                curve_df = latest_row.melt(var_name='Contract', value_name='Price')
                curve_df['Price'] = curve_df['Price'].round(2)
                
                # Convert 'Month 1', 'Month 2' into rolling contract months (e.g., Jun 2026)
                current_date = datetime.datetime.now()
                def get_rolling_month(month_str):
                    try:
                        # Extract the number from 'Month X'
                        month_num = int(month_str.split(' ')[1])
                        # Calculate future date
                        future_date = current_date + pd.DateOffset(months=month_num - 1)
                        return future_date.strftime('%b %Y')
                    except:
                        return month_str
                        
                if curve_df['Contract'].str.startswith('Month ').any():
                    curve_df['Contract'] = curve_df['Contract'].apply(get_rolling_month)
            except Exception as e:
                st.warning(f"Error loading {commodity} curve from DB: {e}. Falling back to Bloomberg/Pricer curve.")
                curve_df = pricer.get_futures_curve(commodity)
                
            state = pricer.get_curve_state(curve_df)
            roll_yield = pricer.calculate_roll_yield(curve_df, months_out=3)
            
        st.metric("Curve Structure", state)
        st.metric("3M Ann. Roll Yield", f"{roll_yield*100:.2f}%", 
                  delta=f"{'Positive' if roll_yield > 0 else 'Negative'} Carry")
        
        st.markdown("**Contract Prices:**")
        st.dataframe(curve_df[['Contract', 'Price']], hide_index=True, width='stretch')
        
    with col2:
        fig = go.Figure()
        
        fig.add_trace(go.Scatter(
            x=curve_df['Contract'],
            y=curve_df['Price'],
            mode='lines+markers',
            name=f'{commodity} Curve',
            line=dict(width=3, color='#4361ee'),
            marker=dict(size=8, color='#00d4ff')
        ))
        
        fig.update_layout(
            title=f"{commodity} Futures Term Structure",
            xaxis_title="Contract Month",
            yaxis_title="Price",
            template="plotly_dark",
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0.05)",
            hovermode="x unified"
        )
        
        st.plotly_chart(fig, use_container_width=True)

def render_spreads_tab():
    st.markdown("#### ⚖️ Commodity Spreads & Relative Value")
    
    col1, col2 = st.columns([1, 3])
    
    with col1:
        spread_type = st.selectbox("Spread Type", 
                                   ['Crack', 'Crush', 'Spark', 'Au/Ag', 'Brent/WTI'],
                                   key="cs_type")
        lookback = st.slider("Lookback (Days)", 30, 500, 252, key="cs_lookback")
        
        pricer = CommoditySpreadPricer()
        
        with st.spinner("Loading spread data..."):
            try:
                # Handle spread type mappings
                spread_mapping = {
                    'Crack': 'crack',
                    'Crush': 'crush',
                    'Spark': 'spark',
                    'Au/Ag': 'au_ag',
                    'Brent/WTI': 'brent_wti'
                }
                mapped_spread = spread_mapping.get(spread_type, spread_type.lower().replace('/', '_'))
                table_name = f"spread_{mapped_spread}"
                
                raw_df = load_data_from_db('pikachu_v2', table_name, limit=lookback)
                
                if raw_df.empty:
                    spread_df = pricer.get_historical_spread(spread_type, days=lookback)
                else:
                    spread_df = raw_df.copy()
                    # Determine value column. Look for 'Spread_Value' or known alternatives
                    val_col = next((col for col in ['Spread_Value', 'Value', 'Price', 'Spread'] if col in spread_df.columns), None)
                    if not val_col and len(spread_df.columns) > 1:
                        # Fallback to the first numeric column if Date is index/present
                        numeric_cols = spread_df.select_dtypes(include=[np.number]).columns
                        if len(numeric_cols) > 0:
                            val_col = numeric_cols[0]
                            
                    if val_col and val_col != 'Spread_Value':
                        spread_df = spread_df.rename(columns={val_col: 'Spread_Value'})
                    elif 'Spread_Value' not in spread_df.columns and not spread_df.empty:
                         spread_df['Spread_Value'] = spread_df.iloc[:, 0]
                    
                    # Sort by Date assuming a date-like index or column
                    if 'Date' in spread_df.columns:
                        spread_df['Date'] = pd.to_datetime(spread_df['Date'])
                        spread_df = spread_df.set_index('Date').sort_index()
                    
                    spread_df['MA_20'] = spread_df['Spread_Value'].rolling(window=20).mean()
                    spread_df['MA_50'] = spread_df['Spread_Value'].rolling(window=50).mean()
                    mean_val = spread_df['Spread_Value'].mean()
                    std_val = spread_df['Spread_Value'].std()
                    spread_df['Z_Score'] = (spread_df['Spread_Value'] - mean_val) / std_val
            except Exception as e:
                st.error(f"Error loading {spread_type} spread from DB: {e}")
                spread_df = pricer.get_historical_spread(spread_type, days=lookback)
                
        current_spread = spread_df['Spread_Value'].iloc[-1]
        z_score = spread_df['Z_Score'].iloc[-1]
        
        st.metric(f"Current {spread_type} Spread", f"{current_spread:.2f}")
        st.metric("Z-Score (vs History)", f"{z_score:.2f}", 
                  delta="Rich" if z_score > 1.5 else "Cheap" if z_score < -1.5 else "Neutral",
                  delta_color="inverse")
                  
    with col2:
        fig = make_subplots(rows=2, cols=1, shared_xaxes=True, 
                            vertical_spacing=0.05, row_heights=[0.7, 0.3])
                            
        fig.add_trace(go.Scatter(x=spread_df.index, y=spread_df['Spread_Value'], 
                                 name=f"{spread_type} Spread", line=dict(color='#00d4ff')), row=1, col=1)
        fig.add_trace(go.Scatter(x=spread_df.index, y=spread_df['MA_50'], 
                                 name="50d MA", line=dict(color='orange', dash='dash')), row=1, col=1)
                                 
        fig.add_trace(go.Bar(x=spread_df.index, y=spread_df['Z_Score'], 
                             name="Z-Score", 
                             marker_color=['red' if z > 2 else 'green' if z < -2 else 'gray' for z in spread_df['Z_Score']]), 
                             row=2, col=1)
                             
        fig.update_layout(
            title=f"{spread_type} Spread History & Valuation",
            template="plotly_dark",
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0.05)",
            height=500
        )
        st.plotly_chart(fig, use_container_width=True)

def render_fundamentals_tab():
    st.markdown("#### 📊 Physical Fundamentals & Inventories")
    
    col1, col2 = st.columns([1, 1])
    fundamentals = CommodityFundamentals()
    
    with col1:
        st.markdown("**Inventory Trends**")
        inv_com = st.selectbox("Commodity", ["WTI", "Copper", "Natural Gas"], key="cf_inv_com")
        inv_src = {"WTI": "DOE", "Copper": "LME", "Natural Gas": "EIA"}[inv_com]
        
        with st.spinner("Loading inventory data..."):
            try:
                table_name = f"inventory_{inv_com.lower().replace(' ', '_')}_{inv_src.lower()}"
                weeks = 104
                raw_df = load_data_from_db('pikachu_v2', table_name, limit=weeks*7) # Assuming daily db for weekly data approx
                
                if raw_df.empty:
                    inv_df = fundamentals.get_inventory_data(inv_com, inv_src, weeks=104)
                else:
                    inv_df = raw_df.copy()
                    if 'Inventory' not in inv_df.columns and not inv_df.empty:
                        inv_df['Inventory'] = inv_df.iloc[:, 0]
                    inv_df['5Yr_Avg'] = inv_df['Inventory'].rolling(window=12, min_periods=1).mean()
            except Exception:
                inv_df = fundamentals.get_inventory_data(inv_com, inv_src, weeks=104)
        
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=inv_df.index, y=inv_df['Inventory'], fill='tozeroy', 
                                 name=f"Current ({inv_src})", line_color="#4361ee"))
        fig.add_trace(go.Scatter(x=inv_df.index, y=inv_df['5Yr_Avg'], 
                                 name="5-Year Avg", line=dict(color="orange", dash="dash")))
                                 
        fig.update_layout(title=f"{inv_com} {inv_src} Inventories", template="plotly_dark", 
                          paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", height=350)
        st.plotly_chart(fig, use_container_width=True)
        
    with col2:
        st.markdown("**Supply / Demand Balances**")
        bal_com = st.selectbox("Commodity", ["WTI", "Brent", "Copper", "Corn"], key="cf_bal_com")
        bal_year = st.selectbox("Forecast Year", [2023, 2024, 2025, 2026], index=1)
        
        with st.spinner("Loading balance data..."):
            try:
                # Try fetching balance from the database
                table_name = f"supply_demand_{bal_com.lower().replace(' ', '_')}"
                raw_df = load_data_from_db('pikachu_v2', table_name, limit=10)
                
                if not raw_df.empty and 'Year' in raw_df.columns:
                    # Filter for the specific year
                    year_data = raw_df[raw_df['Year'] == bal_year]
                    if not year_data.empty:
                        row = year_data.iloc[0]
                        balance = {
                            'Commodity': bal_com,
                            'Year': bal_year,
                            'Supply': row.get('Supply', 0),
                            'Demand': row.get('Demand', 0),
                            'Balance': row.get('Balance', row.get('Supply', 0) - row.get('Demand', 0)),
                            'Unit': row.get('Unit', 'Units'),
                            'Status': 'Deficit' if row.get('Balance', row.get('Supply', 0) - row.get('Demand', 0)) < 0 else 'Surplus'
                        }
                    else:
                        balance = fundamentals.get_supply_demand_balance(bal_com, bal_year)
                else:
                    balance = fundamentals.get_supply_demand_balance(bal_com, bal_year)
            except Exception:
                balance = fundamentals.get_supply_demand_balance(bal_com, bal_year)
        
        st.write("")
        st.write("")
        
        met_col1, met_col2, met_col3 = st.columns(3)
        met_col1.metric("Supply", f"{balance['Supply']} {balance['Unit']}")
        met_col2.metric("Demand", f"{balance['Demand']} {balance['Unit']}")
        met_col3.metric("Net Balance", f"{balance['Balance']} {balance['Unit']}",
                        delta=balance['Status'], delta_color="inverse" if balance['Balance'] > 0 else "normal")
                        
        # Simple donut chart
        fig2 = go.Figure(data=[go.Pie(labels=['Supply', 'Demand'], 
                                      values=[balance['Supply'], balance['Demand']], 
                                      hole=.4, marker_colors=['#00f5d4', '#ff6b6b'])])
        fig2.update_layout(title=f"{bal_com} Balance Breakdown ({bal_year})", 
                           template="plotly_dark", paper_bgcolor="rgba(0,0,0,0)", height=300)
        st.plotly_chart(fig2, use_container_width=True)

def render_precious_metals_tab():
    st.markdown("#### ? Precious Metals Macro Model")

    pricer = PreciousMetalsPricer()
    with st.spinner("Fetching macro model data..."):
        try:
            df = pricer.get_macro_drivers(days=500)
            if df is None or df.empty:
                raise ValueError("Macro drivers DataFrame is empty.")
        except Exception as e:
            st.error(f"Error loading Precious Metals Macro Model: {e}")
            return

    st.markdown("##### Gold Fair Value vs Real Rates & DXY")
    
    col1, col2, col3 = st.columns(3)
    curr_gold = df['Gold_Price'].iloc[-1]
    curr_fv = df['Gold_Fair_Value'].iloc[-1]
    z_score = df['Residual_Z_Score'].iloc[-1]
    
    col1.metric("Gold Spot Price", f"${curr_gold:.2f}")
    col2.metric("Macro Fair Value", f"${curr_fv:.2f}", delta=f"${curr_gold - curr_fv:.2f} (Residual)")
    col3.metric("Valuation Z-Score", f"{z_score:.2f}", 
                delta="Overvalued" if z_score > 1.5 else "Undervalued" if z_score < -1.5 else "Fairly Valued",
                delta_color="inverse")
                
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, 
                        vertical_spacing=0.05, row_heights=[0.7, 0.3])
                        
    fig.add_trace(go.Scatter(x=df.index, y=df['Gold_Price'], name="Gold Spot", line_color="#ffbe0b"), row=1, col=1)
    fig.add_trace(go.Scatter(x=df.index, y=df['Gold_Fair_Value'], name="Macro Fair Value", 
                             line=dict(color="#00d4ff", dash="dash")), row=1, col=1)
                             
    fig.add_trace(go.Bar(x=df.index, y=df['Residual_Z_Score'], name="Residual Z-Score",
                         marker_color=['red' if z > 1.5 else 'green' if z < -1.5 else 'gray' for z in df['Residual_Z_Score']]), 
                         row=2, col=1)
                         
    fig.update_layout(template="plotly_dark", paper_bgcolor="rgba(0,0,0,0)", 
                      plot_bgcolor="rgba(0,0,0,0.05)", height=500)
    st.plotly_chart(fig, use_container_width=True)


def render_gold_bubble_monitor_tab():
    st.markdown("#### 🫧 Gold LPPLS Bubble Monitor")
    st.caption("BNP-inspired Phase 1 proxy: rolling acceleration, trend extension, and volatility-adjusted bubble confidence.")

    from src.risk.gold_lppls_monitor import get_gold_bubble_monitor

    lookback = st.slider("History (days)", 252, 1500, 900, key="gold_bubble_days")
    window = st.slider("Bubble window", 63, 252, 126, key="gold_bubble_window")

    with st.spinner("Computing gold bubble confidence..."):
        df = get_gold_bubble_monitor(days=lookback, window=window)

    if df.empty:
        st.info("Gold bubble monitor needs XAU Curncy price history in daily_prices. No usable data was found.")
        return

    latest = df.iloc[-1]
    col1, col2, col3 = st.columns(3)
    col1.metric("Bubble Confidence", f"{latest['confidence']:.0%}")
    col2.metric("Regime", latest["regime"])
    col3.metric("Drawdown From Peak", f"{latest['drawdown_from_peak']:.1%}")

    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.05, row_heights=[0.65, 0.35])
    fig.add_trace(go.Scatter(x=df["date"], y=df["price"], name="Gold", line=dict(color="#ffbe0b")), row=1, col=1)
    fig.add_trace(go.Scatter(x=df["date"], y=df["confidence"], name="Confidence", line=dict(color="#00d4ff")), row=2, col=1)
    fig.add_hline(y=0.1, line_dash="dot", line_color="#78909c", row=2, col=1)
    fig.add_hline(y=0.7, line_dash="dot", line_color="#ff1744", row=2, col=1)
    fig.update_layout(template="plotly_dark", paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0.05)", height=520)
    fig.update_yaxes(title_text="Price", row=1, col=1)
    fig.update_yaxes(title_text="Confidence", tickformat=".0%", row=2, col=1)
    st.plotly_chart(fig, use_container_width=True)


def render_commodity_dislocation_tab():
    st.markdown("#### 🧭 Commodity Dislocation Monitor")
    st.caption("Latest relative-value z-scores across available gold, silver, copper, WTI, and Brent inputs.")

    from src.risk.commodity_dislocation_monitor import get_commodity_dislocations

    lookback = st.slider("Z-score lookback", 63, 500, 252, key="commodity_dislocation_lookback")
    with st.spinner("Computing commodity dislocations..."):
        df = get_commodity_dislocations(lookback=lookback)

    if df.empty:
        st.info("Commodity dislocation monitor needs at least two covered commodity histories in daily_prices. No usable data was found.")
        return

    st.dataframe(df, use_container_width=True, hide_index=True)
    colors = ["#ff1744" if z > 1.5 else "#00c853" if z < -1.5 else "#78909c" for z in df["z_score"]]
    fig = go.Figure()
    fig.add_trace(go.Bar(x=df["metric"], y=df["z_score"], marker_color=colors, text=df["z_score"].round(2), textposition="outside"))
    fig.add_hline(y=1.5, line_dash="dot", line_color="#ff1744")
    fig.add_hline(y=-1.5, line_dash="dot", line_color="#00c853")
    fig.update_layout(title="Commodity Relative-Value Z-Scores", template="plotly_dark", height=380, yaxis_title="Z-Score")
    st.plotly_chart(fig, use_container_width=True)


