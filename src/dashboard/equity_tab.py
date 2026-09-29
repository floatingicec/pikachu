import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import datetime as _dt
import sys
from pathlib import Path

# Add project root to path
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.append(str(PROJECT_ROOT))

# Import new modules
from src.dashboard.engines.equity_engine import EquityEngine
from src.strategies.equity_decomposition import get_equity_decomposition
from src.risk.equity_vol_surface import get_equity_vol_surface
from src.data.etf_flows import get_etf_flows_monitor
from src.strategies.em_equity_screen import get_em_equity_screen
from src.data import dao
from src.core.dao.registry import TickerRegistry

engine = EquityEngine()
registry = TickerRegistry()

def load_equity_definitions() -> dict:
    """Load equity definitions via DAO, safely unpacking DataResult wrapper."""
    try:
        res = dao.datasets.load("equity_definitions")
        if hasattr(res, "data") and isinstance(res.data, dict):
            return res.data
        if isinstance(res, dict):
            return res
        return {"waterfall": ["SPY", "QQQ", "IWM"], "treemap": ["AAPL", "MSFT", "GOV"]}
    except Exception:
        return {"waterfall": ["SPY", "QQQ", "IWM"], "treemap": ["AAPL", "MSFT", "GOV"]}

_equity_defs = load_equity_definitions()
_default_equity_waterfall = _equity_defs.get("waterfall", []) if isinstance(_equity_defs, dict) else ["SPY", "QQQ", "IWM"]
_default_equity_treemap = _equity_defs.get("treemap", []) if isinstance(_equity_defs, dict) else ["AAPL", "MSFT", "GOV"]

# ---------------------------------------------------------------------------
# Live-data helpers for China A-share / EDB / AkShare / Qlib tabs
# ---------------------------------------------------------------------------

def _wind_edb_indicator(ticker: str, start_date, end_date) -> pd.DataFrame:
    """Wrapper for EquityEngine EDB fetch"""
    return engine.fetch_edb_indicator(ticker, start_date, end_date)


def _akshare_call(method_name: str, **kwargs):
    """Wrapper for EquityEngine AKShare call"""
    return engine.execute_akshare(method_name, **kwargs)


def _akshare_available() -> bool:
    """Wrapper for EquityEngine akshare availability"""
    return engine.is_akshare_available()


def _safe_strip(df: pd.DataFrame) -> pd.DataFrame:
    """Strip whitespace from string columns to make symbol matching robust."""
    if df is None or df.empty:
        return df
    for col in df.select_dtypes(include="object").columns:
        try:
            df[col] = df[col].astype(str).str.strip()
        except Exception:
            pass
    return df


# ---------------------------------------------------------------------------
# Tab renderers
# ---------------------------------------------------------------------------

def render_china_edb_tab():
    st.markdown("#### 🇨🇳 China Liquidity & Wind EDB Analytics")
    st.caption("Overlay high-frequency macroeconomic and credit data from Wind EDB onto equity performance.")

    edb_tabs = st.radio(
        "Analytics View",
        ["Stock Connect Flows", "Credit Impulse & Macro", "High-Frequency Industry", "A-H Premium"],
        horizontal=True,
    )

    end_d = _dt.datetime.now()
    start_d = end_d - _dt.timedelta(days=365)

    if edb_tabs == "Stock Connect Flows":
        col1, col2 = st.columns(2)
        with col1:
            st.markdown("**Northbound Flows (Foreign to A-Shares)**")
            st.caption("Cumulative Northbound flow (SHSCNC.WI) vs CSI 300 — both pulled from Wind EDB.")
            sh_df = _wind_edb_indicator("SHSCNC.WI", start_d, end_d)
            csi_ticker = registry.get_canonical('CSI 300')
            csi_df = dao.market.history(symbols=(csi_ticker,), start=start_d, end=end_d).require_usable()
            if sh_df.empty and (csi_df is None or csi_df.empty):
                st.error(f"Wind EDB and SQL cache returned no data for SHSCNC.WI / {csi_ticker}.")
            else:
                fig = make_subplots(specs=[[{"secondary_y": True}]])
                if not sh_df.empty:
                    cum = sh_df["value"].cumsum()
                    fig.add_trace(go.Scatter(x=cum.index, y=cum.values, name="Northbound Flow (cum)"),
                                  secondary_y=False)
                if csi_df is not None and not csi_df.empty and csi_ticker in csi_df.columns:
                    fig.add_trace(go.Scatter(x=csi_df.index, y=csi_df[csi_ticker], name="CSI 300"),
                                  secondary_y=True)
                fig.update_layout(template="plotly_white", height=380,
                                  title_text="Northbound Cumulative Flow vs CSI 300")
                fig.update_yaxes(title_text="Cumulative Flow (CNY bn)", secondary_y=False)
                fig.update_yaxes(title_text="CSI 300 Level", secondary_y=True)
                st.plotly_chart(fig, use_container_width=True)

        with col2:
            st.markdown("**Southbound Flows (Mainland to HK)**")
            st.caption("Cumulative Southbound flow (HKSCSH.WI) vs Hang Seng Tech Index.")
            shk_df = _wind_edb_indicator("HKSCSH.WI", start_d, end_d)
            hstech_ticker = 'HSTECH Index' # registry.get_canonical('HSTECH')
            hstech_df = dao.market.history(symbols=(hstech_ticker,), start=start_d, end=end_d).require_usable()
            if shk_df.empty and (hstech_df is None or hstech_df.empty):
                st.error(f"Wind EDB / SQL cache returned no data for HKSCSH.WI / {hstech_ticker}.")
            else:
                fig = make_subplots(specs=[[{"secondary_y": True}]])
                if not shk_df.empty:
                    cum = shk_df["value"].cumsum()
                    fig.add_trace(go.Scatter(x=cum.index, y=cum.values, name="Southbound Flow (cum)"),
                                  secondary_y=False)
                if hstech_df is not None and not hstech_df.empty and hstech_ticker in hstech_df.columns:
                    fig.add_trace(go.Scatter(x=hstech_df.index, y=hstech_df[hstech_ticker],
                                             name="Hang Seng Tech"), secondary_y=True)
                fig.update_layout(template="plotly_white", height=380,
                                  title_text="Southbound Cumulative Flow vs HSTECH")
                fig.update_yaxes(title_text="Cumulative Flow (HKD bn)", secondary_y=False)
                fig.update_yaxes(title_text="HSTECH Level", secondary_y=True)
                st.plotly_chart(fig, use_container_width=True)

    elif edb_tabs == "Credit Impulse & Macro":
        st.markdown("**China Credit Impulse vs CSI 300**")
        st.caption("M2 YoY (M0001385) and TSF YoY (M0017126) overlaid with CSI 300 (rebased).")

        m2_df = _wind_edb_indicator("M0001385", start_d, end_d)
        tsf_df = _wind_edb_indicator("M0017126", start_d, end_d)
        csi_ticker = registry.get_canonical('CSI 300')
        csi_df = dao.market.history(symbols=(csi_ticker,), start=start_d, end=end_d).require_usable()

        if m2_df.empty and tsf_df.empty and (csi_df is None or csi_df.empty):
            st.error(f"Could not fetch M2 / TSF / {csi_ticker} from Wind EDB or the local cache.")
            return

        fig = make_subplots(specs=[[{"secondary_y": True}]])
        if not m2_df.empty:
            fig.add_trace(go.Scatter(x=m2_df.index, y=m2_df["value"], name="M2 YoY %",
                                     line=dict(color="steelblue")), secondary_y=False)
        if not tsf_df.empty:
            fig.add_trace(go.Scatter(x=tsf_df.index, y=tsf_df["value"], name="TSF YoY %",
                                     line=dict(color="darkorange", dash="dot")), secondary_y=False)
        if csi_df is not None and not csi_df.empty and csi_ticker in csi_df.columns:
            rebased = csi_df[csi_ticker] / csi_df[csi_ticker].iloc[0] * 100
            fig.add_trace(go.Scatter(x=rebased.index, y=rebased.values, name="CSI 300 (rebased=100)",
                                     line=dict(color="firebrick", width=2)), secondary_y=True)
        fig.update_layout(template="plotly_white", height=420,
                          title_text="China Credit Impulse (M2 / TSF YoY) vs CSI 300")
        fig.update_yaxes(title_text="YoY %", secondary_y=False)
        fig.update_yaxes(title_text="CSI 300 (rebased)", secondary_y=True)
        st.plotly_chart(fig, use_container_width=True)

    elif edb_tabs == "High-Frequency Industry":
        st.markdown("**Real Estate: 30-City Daily Sales vs Developer Equities**")
        st.caption("30-City daily property sales (S2707371) vs HSMPI (Hang Seng Mainland Properties).")

        sales_df = _wind_edb_indicator("S2707371", start_d, end_d)
        hsmpi_ticker = 'HSMPI Index'
        hsmpi_df = dao.market.history(symbols=(hsmpi_ticker,), start=start_d, end=end_d).require_usable()

        if sales_df.empty and (hsmpi_df is None or hsmpi_df.empty):
            st.error(f"Wind EDB and SQL cache returned no data for S2707371 / {hsmpi_ticker}.")
            return

        fig = make_subplots(specs=[[{"secondary_y": True}]])
        if not sales_df.empty:
            fig.add_trace(go.Bar(x=sales_df.index, y=sales_df["value"], name="30-City Sales (k sqm)",
                                 marker_color="seagreen"), secondary_y=False)
        if hsmpi_df is not None and not hsmpi_df.empty and hsmpi_ticker in hsmpi_df.columns:
            fig.add_trace(go.Scatter(x=hsmpi_df.index, y=hsmpi_df[hsmpi_ticker],
                                     name="HSMPI Level", line=dict(color="indianred")),
                          secondary_y=True)
        fig.update_layout(template="plotly_white", height=420,
                          title_text="30-City Property Sales vs HSMPI")
        fig.update_yaxes(title_text="Sales (k sqm)", secondary_y=False)
        fig.update_yaxes(title_text="HSMPI Level", secondary_y=True)
        st.plotly_chart(fig, use_container_width=True)

    elif edb_tabs == "A-H Premium":
        st.markdown("**Hang Seng China AH Premium Index (HSCAHPI)**")
        st.caption("HSCAHPI tracks the relative premium of mainland A-shares over HK H-shares. "
                   "Z-score bands flag extreme mean-reversion setups.")

        ah_ticker = 'HSCAHPI Index'
        ah_df = dao.market.history(symbols=(ah_ticker,), start=start_d, end=end_d).require_usable()
        if ah_df is None or ah_df.empty or ah_ticker not in ah_df.columns:
            st.error(f"No data for {ah_ticker} — verify the ticker is in the SQL cache.")
            return

        series = ah_df[ah_ticker].dropna()
        z = (series - series.rolling(252).mean()) / series.rolling(252).std()

        fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.05,
                            subplot_titles=("HSCAHPI Index", "Z-Score (1Y)"))
        fig.add_trace(go.Scatter(x=series.index, y=series.values, name="HSCAHPI",
                                 line=dict(color="navy")), row=1, col=1)
        fig.add_trace(go.Scatter(x=z.index, y=z.values, name="Z-Score", line=dict(color="orange")),
                      row=2, col=1)
        fig.add_hline(y=2, line_dash="dash", line_color="red", row=2, col=1)
        fig.add_hline(y=-2, line_dash="dash", line_color="green", row=2, col=1)
        fig.update_layout(template="plotly_white", height=520, showlegend=False)
        st.plotly_chart(fig, use_container_width=True)


def render_akshare_tab():
    st.markdown("#### 🐉 A-Share Microstructure (Powered by AkShare)")
    st.caption("[GitHub: akfamily/akshare](https://github.com/akfamily/akshare) — A-Share alt data & sentiment.")

    if not _akshare_available():
        st.error("AkShare is not installed. Run `pip install akshare` to enable this tab.")
        return

    ak_view = st.selectbox(
        "Microstructure View",
        ["Market Temperature (Limit-Up/Down)", "Dragon-Tiger List (Longhu Bang)", "Margin Trading Balance"],
    )

    if ak_view == "Market Temperature (Limit-Up/Down)":
        st.markdown("**Daily Market Temperature**")
        st.caption("Limit-up / limit-down counts are pulled live from AkShare "
                   "(`stock_zt_pool_em`, `stock_zt_pool_dtgc_em`).")

        zt_df = _akshare_call("stock_zt_pool_em")
        zt_count = len(zt_df) if zt_df is not None else 0

        zb_em = _akshare_call("stock_zt_pool_dtgc_em")
        zb_sse = _akshare_call("stock_zt_pool_zbgc_em")
        zb_count = sum(len(x) for x in (zb_em, zb_sse) if x is not None)

        lianban_em = _akshare_call("stock_zt_pool_liangbang_em")
        lianban_count = len(lianban_em) if lianban_em is not None else 0

        if zt_df is None and zb_em is None and lianban_em is None:
            st.error("Could not fetch limit-up / limit-down pools from AkShare.")
            return

        c1, c2, c3 = st.columns(3)
        c1.metric("Limit-Up Count", zt_count, "")
        c2.metric("Limit-Down Count", zb_count, "")
        c3.metric("Continuous Limit-Up (连板)", lianban_count, "")

        if zt_df is not None and not zt_df.empty:
            st.markdown("##### Latest Limit-Up Pool")
            display = _safe_strip(zt_df.copy())
            cols = [c for c in ["代码", "名称", "最新价", "涨跌幅", "换手率", "成交额"] if c in display.columns]
            st.dataframe(display[cols].head(20) if cols else display.head(20), use_container_width=True)

    elif ak_view == "Dragon-Tiger List (Longhu Bang)":
        st.markdown("**Dragon-Tiger List (Institutional vs Retail)**")
        st.caption("Today's exchange disclosures on the day's biggest limit-up / limit-down "
                   "names and which brokerages drove them.")
        today_str = _dt.datetime.now().strftime("%Y%m%d")
        lhb_df = _akshare_call("stock_lhb_detail_em", start_date=today_str, end_date=today_str)
        if lhb_df is None or lhb_df.empty:
            lhb_df = _akshare_call("stock_lhb_detail_em")
        if lhb_df is None or lhb_df.empty:
            st.error("No Longhu Bang data returned from AkShare for today.")
            return
        display = _safe_strip(lhb_df.copy())
        st.dataframe(display.head(50), use_container_width=True)

    elif ak_view == "Margin Trading Balance":
        st.markdown("**Margin Financing & Securities Lending (融资融券)**")
        st.caption("SSE + SZSE margin balance (ak.stock_margin_underlying_info_szse + sh). "
                   "Peaks typically mark A-share tops.")
        
        rzz = _akshare_call("stock_margin_underlying_info_szse")
        rzj = _akshare_call("stock_margin_sse")

        if rzz is None and rzj is None:
            st.error("Could not fetch margin balance from AkShare (stock_margin_*).")
            return

        for name, df in (("SZSE Margin", rzz), ("SSE Margin", rzj)):
            if df is not None and not df.empty and "日期" in df.columns:
                series = pd.to_numeric(df["融资余额"], errors="coerce")
                series.index = pd.to_datetime(df["日期"])
                series = series.dropna().sort_index()
                if not series.empty:
                    st.markdown(f"**{name} — 融资余额 (CNY)**")
                    st.line_chart(series)


def render_qlib_tab():
    st.markdown("#### 🤖 AI Alpha Forecast (Powered by Microsoft Qlib)")
    st.caption("[GitHub: microsoft/qlib](https://github.com/microsoft/qlib) — AI-oriented quant platform for A-Shares.")

    from src.core.dependencies import QLIB_AVAILABLE
    if not QLIB_AVAILABLE:
        st.error("Qlib not installed. Run `pip install pyqlib` to enable this tab.")
        return
    import qlib  # noqa: F401

    st.write("Qlib is optimized for predicting the cross-section of CSI 300 / CSI 500 / CSI 1000. "
             "This tab reads a previously-saved prediction pickle (output of "
             "`src/models/kronos/finetune/qlib_test.py`) and plots the rolling Information Coefficient.")

    col1, col2 = st.columns([1, 2])
    with col1:
        st.markdown("**Active AI Models**")
        st.selectbox("Alpha Model", ["LightGBM (Alpha158)", "ALSTM", "Transformer", "Kronos-A (Custom)"])
        st.selectbox("Universe", ["CSI 300", "CSI 500", "CSI 1000"])
        qlib_path = PROJECT_ROOT / "outputs" / "qlib_pred.pkl"
        st.text_input("Prediction pickle path",
                      value=str(qlib_path),
                      key="qlib_pred_path")

    with col2:
        st.markdown("**Model Performance (Information Coefficient)**")
        path_str = st.session_state.get("qlib_pred_path", "").strip()
        if not path_str:
            st.info("Provide a prediction pickle path to view the rolling IC.")
        else:
            path = Path(path_str)
            try:
                import pickle
                with open(path, "rb") as f:
                    pred_obj = pickle.load(f)
                if isinstance(pred_obj, pd.DataFrame) and "score" in pred_obj.columns and "label" in pred_obj.columns:
                    df = pred_obj.copy()
                    df.index = pd.to_datetime(df.index)
                    daily_ic = df.groupby(df.index).apply(
                        lambda x: x["score"].rank().corr(x["label"].rank())
                        if x["label"].nunique() > 1 else float("nan")
                    )
                    daily_ic = daily_ic.dropna()
                    if daily_ic.empty:
                        st.error("Prediction pickle has no usable daily IC data.")
                    else:
                        cum_ic = daily_ic.cumsum()
                        fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.05,
                                            subplot_titles=("Daily Rank IC", "Cumulative IC"))
                        fig.add_trace(go.Bar(x=daily_ic.index, y=daily_ic.values, name="Daily IC"),
                                      row=1, col=1)
                        fig.add_trace(go.Scatter(x=cum_ic.index, y=cum_ic.values,
                                                 name="Cumulative IC", line=dict(color="orange")),
                                      row=2, col=1)
                        fig.update_layout(template="plotly_white", height=460, showlegend=False)
                        st.plotly_chart(fig, use_container_width=True)
                        st.metric("IC Mean", f"{daily_ic.mean():.4f}")
                        st.metric("ICIR (IC mean / IC std)", f"{daily_ic.mean() / daily_ic.std():.2f}" if daily_ic.std() else "n/a")
                else:
                    st.error("Pickle is not a Qlib prediction DataFrame (needs 'score' and 'label' columns).")
            except FileNotFoundError:
                st.error(f"Prediction file not found: {path}. Run qlib_test.py first.")
            except Exception as exc:
                st.error(f"Failed to load Qlib predictions: {exc}")


def render_decomposition_tab():
    st.markdown("#### 📊 Sector & Factor Decomposition")
    col1, col2 = st.columns([1, 1])

    with col1:
        st.markdown("**Sector Weights & Contribution**")
        index_ticker = st.selectbox("Index", ["SPX Index", "NDX Index", "SXXP Index"], key="decomp_index")

        decomp = get_equity_decomposition()
        df_sector = decomp.get_sector_decomposition(index_ticker)

        if df_sector is None or df_sector.empty:
            st.error("No sector decomposition data returned.")
        else:
            st.dataframe(df_sector.style.format({
                "Weight": "{:.2f}%",
                "1M_Return": "{:.2f}%",
                "YTD_Return": "{:.2f}%",
                "Contribution_YTD": "{:.2f}%"
            }), use_container_width=True)

            fig = go.Figure(data=[go.Pie(labels=df_sector['Sector'], values=df_sector['Weight'], hole=.3)])
            fig.update_layout(title="Sector Weights", margin=dict(t=30, b=0, l=0, r=0))
            st.plotly_chart(fig, use_container_width=True)

    with col2:
        st.markdown("**Factor Exposures**")
        port_ticker = st.selectbox("Portfolio/Index", ["SPY US Equity", "QQQ US Equity"], key="decomp_port")
        df_factor = decomp.get_factor_exposures(port_ticker)

        if df_factor is None or df_factor.empty:
            st.error("No factor exposure data returned.")
        else:
            st.dataframe(df_factor.style.format({
                "Exposure (Z-Score)": "{:.2f}",
                "1M_Performance": "{:.2f}%",
                "YTD_Performance": "{:.2f}%"
            }), use_container_width=True)

            fig2 = go.Figure(data=[
                go.Bar(name='Exposure (Z-Score)', x=df_factor['Factor'], y=df_factor['Exposure (Z-Score)'])
            ])
            fig2.update_layout(title="Factor Exposures (Z-Score)", margin=dict(t=30, b=0, l=0, r=0))
            st.plotly_chart(fig2, use_container_width=True)


def render_vol_surface_tab():
    st.markdown("#### 📉 Volatility Surface & VRP")

    ticker = st.selectbox("Underlying", ["SPX Index", "NDX Index", "RTY Index", "SX5E Index"], key="vol_ticker")
    vol_surf = get_equity_vol_surface()

    col1, col2 = st.columns([1, 1])

    with col1:
        st.markdown("**Volatility Surface**")
        df_surf = vol_surf.get_vol_surface(ticker)
        if df_surf is None or df_surf.empty:
            st.error("No vol surface data returned.")
        else:
            st.dataframe(df_surf.style.format("{:.1f}"), use_container_width=True)
            fig = go.Figure(data=[go.Surface(z=df_surf.values, x=df_surf.columns, y=df_surf.index)])
            fig.update_layout(title="Implied Volatility Surface", scene=dict(
                xaxis_title='Moneyness',
                yaxis_title='Tenor',
                zaxis_title='Implied Vol'
            ), margin=dict(l=0, r=0, b=0, t=30))
            st.plotly_chart(fig, use_container_width=True)

    with col2:
        st.markdown("**Skew Term Structure**")
        df_skew = vol_surf.get_skew_term_structure(ticker)
        if df_skew is None or df_skew.empty:
            st.error("No skew term structure data returned.")
        else:
            fig2 = go.Figure(data=[go.Scatter(x=df_skew['Tenor'], y=df_skew['Skew (25d P-C)'], mode='lines+markers')])
            fig2.update_layout(title="25d Put-Call Skew", margin=dict(l=0, r=0, b=0, t=30))
            st.plotly_chart(fig2, use_container_width=True)

        st.markdown("**Variance Risk Premium (VRP)**")
        df_vrp = vol_surf.get_vrp(ticker)
        if df_vrp is None or df_vrp.empty:
            st.error("No VRP data returned.")
        else:
            fig3 = go.Figure()
            fig3.add_trace(go.Scatter(x=df_vrp.index, y=df_vrp['Implied Vol (1M)'], name='Implied Vol'))
            fig3.add_trace(go.Scatter(x=df_vrp.index, y=df_vrp['Realized Vol (1M)'], name='Realized Vol'))
            fig3.add_trace(go.Bar(x=df_vrp.index, y=df_vrp['VRP'], name='VRP (RHS)', yaxis='y2', opacity=0.3))
            fig3.update_layout(title="Implied vs Realized Volatility",
                               yaxis2=dict(title='VRP', overlaying='y', side='right'),
                               margin=dict(l=0, r=0, b=0, t=30))
            st.plotly_chart(fig3, use_container_width=True)


def render_etf_flows_tab():
    st.markdown("#### 💸 ETF Flows Monitor")

    cat = st.selectbox("Category", ["Broad Market", "Sectors", "Fixed Income", "Emerging Markets"], key="flow_cat")
    flows_monitor = get_etf_flows_monitor()

    col1, col2 = st.columns([1, 1])

    with col1:
        st.markdown(f"**{cat} Flows**")
        df_flows = flows_monitor.get_etf_flows(cat)
        if df_flows is None or df_flows.empty:
            st.error("No ETF flow data returned.")
        else:
            st.dataframe(df_flows.style.format({
                "1D Flow ($M)": "{:,.0f}",
                "1W Flow ($M)": "{:,.0f}",
                "1M Flow ($M)": "{:,.0f}",
                "YTD Flow ($M)": "{:,.0f}",
                "AUM ($B)": "{:,.1f}"
            }), use_container_width=True)

            fig = go.Figure(data=[
                go.Bar(x=df_flows['Ticker'], y=df_flows['1W Flow ($M)'])
            ])
            fig.update_layout(title="1W Flow ($M)", margin=dict(l=0, r=0, b=0, t=30))
            st.plotly_chart(fig, use_container_width=True)

    with col2:
        st.markdown("**Historical Flow Trajectory**")
        if df_flows is not None and not df_flows.empty:
            ticker = st.selectbox("Select Ticker for History", df_flows['Ticker'].tolist(), key="flow_hist_ticker")
            df_hist = flows_monitor.get_flow_history(ticker)
            if df_hist is None or df_hist.empty:
                st.error("No historical flow data returned.")
            else:
                fig2 = go.Figure()
                fig2.add_trace(go.Bar(x=df_hist.index, y=df_hist['Daily Flow ($M)'], name='Daily Flow'))
                fig2.add_trace(go.Scatter(x=df_hist.index, y=df_hist['Cumulative Flow ($M)'],
                                          name='Cumulative', yaxis='y2'))
                fig2.update_layout(title=f"{ticker} Flows",
                                   yaxis2=dict(title='Cumulative', overlaying='y', side='right'),
                                   margin=dict(l=0, r=0, b=0, t=30))
                st.plotly_chart(fig2, use_container_width=True)


def render_em_screen_tab():
    st.markdown("#### 🌍 Emerging Markets Equity Screen")

    em_screen = get_em_equity_screen()
    df_em = em_screen.run_screen()

    if df_em is None or df_em.empty:
        st.error("No EM equity screen data returned.")
        return

    st.dataframe(df_em.style.format({
        "1M Return (%)": "{:.2f}%",
        "YTD Return (%)": "{:.2f}%",
        "P/E Ratio": "{:.1f}x",
        "P/B Ratio": "{:.2f}x",
        "Dividend Yield (%)": "{:.2f}%",
        "RSI (14D)": "{:.1f}",
        "Macro Score (1-10)": "{:.1f}",
        "Composite Rank": "{:.1f}"
    }).background_gradient(subset=['Composite Rank'], cmap='Greens'), use_container_width=True)

    st.markdown("**Valuation vs Momentum**")
    fig = go.Figure(data=go.Scatter(
        x=df_em['P/E Ratio'],
        y=df_em['YTD Return (%)'],
        mode='markers+text',
        text=df_em['Country / ETF'].apply(lambda x: x.split(' ')[0]),
        textposition="top center",
        marker=dict(
            size=df_em['Macro Score (1-10)'] * 3,
            color=df_em['1M Return (%)'],
            colorscale='RdYlGn',
            showscale=True
        )
    ))
    fig.update_layout(title="Valuation (P/E) vs YTD Return (Size=Macro Score, Color=1M Return)",
                      xaxis_title="P/E Ratio", yaxis_title="YTD Return (%)",
                      margin=dict(l=0, r=0, b=0, t=30))
    st.plotly_chart(fig, use_container_width=True)


def render_equity_tab():
    """Render the Equities tab containing multiple sub-tabs."""
    st.markdown("### 📈 Equities Monitor")
    st.markdown("*Decomposition, Volatility, Flows & EM Screening*")
    st.markdown("---")

    sub_tabs = st.tabs([
        "📊 Decomposition",
        "📉 Vol Surface & VRP",
        "💸 ETF Flows",
        "🌍 EM Screen",
        "🇨🇳 Wind EDB Analytics",
        "🐉 AkShare Microstructure",
        "🤖 Qlib AI Alpha"
    ])

    with sub_tabs[0]:
        render_decomposition_tab()
    with sub_tabs[1]:
        render_vol_surface_tab()
    with sub_tabs[2]:
        render_etf_flows_tab()
    with sub_tabs[3]:
        render_em_screen_tab()
    with sub_tabs[4]:
        render_china_edb_tab()
    with sub_tabs[5]:
        render_akshare_tab()
    with sub_tabs[6]:
        render_qlib_tab()
