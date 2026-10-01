import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from datetime import datetime
import logging

from src.strategies.fwdscanner import ForwardScanner

logger = logging.getLogger(__name__)

class FXPointsEngine:
    """
    Engine to handle FX forward points, roll analysis, and funding monitor computations.
    Provides ready-to-render DataFrames and Plotly Figures for the Streamlit frontend.
    """
    
    def get_forward_scanner_analysis(
        self,
        pair: str,
        shock_spot_pct: float = 0.0,
        shock_rate_bps: int = 0,
        imply_leg: str = "quote",
        turn_types: list | None = None,
    ) -> dict:
        """
        Runs the FX Forward Scanner and returns styled DataFrame and figures.
        """
        scanner = ForwardScanner(ccy_pair=pair, imply_leg=imply_leg, turn_types=turn_types)
        df_fwd = scanner.run_analysis()

        if df_fwd.empty:
            return {'success': False, 'msg': 'No data returned from ForwardScanner.'}

        impl_col = (
            f'{scanner.quote_ccy} Implied Yield (%)'
            if scanner.imply_leg == "quote"
            else f'{scanner.quote_ccy} Implied Yield (base leg) (%)'
        )
        base_col = f'{scanner.base_rate_name} Yield (%)'
        quote_col = f'{scanner.quote_rate_name} (%)'

        # Apply scenario shocks
        if shock_spot_pct != 0 or shock_rate_bps != 0:
            df_fwd = df_fwd.copy()
            shock_factor = 1 + shock_spot_pct / 100.0
            df_fwd['Carry Spread'] = df_fwd['Carry Spread'] * shock_factor + shock_rate_bps / 100.0
            df_fwd[base_col] = df_fwd[base_col] + shock_rate_bps / 100.0
            df_fwd[impl_col] = df_fwd[base_col] + df_fwd['Carry Spread']

        # Mark SN/TN/ON rows with *
        df_fwd = df_fwd.copy()
        df_fwd.index = [f"{t}*" if t in ("SN", "TN", "ON") else t for t in df_fwd.index]

        # Determine best carry
        best_carry = df_fwd["Carry Spread"].idxmax()
        best_carry_val = df_fwd.loc[best_carry, 'Carry Spread']

        # Select display columns
        display_cols = ["Days", "Points", impl_col, base_col, "Carry Spread",
                        "Z-Score (1Y)", "Carry-to-Risk", "Roll-Down P&L", "Composite Signal", "Signal Label",
                        "Forward Momentum 1M"]
        if quote_col in df_fwd.columns and df_fwd[quote_col].notna().any():
            display_cols.extend([quote_col, "Basis (%)", "Basis Z-Score"])

        available_cols = [c for c in display_cols if c in df_fwd.columns]

        # Style dataframe safely
        styled_df = df_fwd[available_cols].style
        grad_cols = ["Carry Spread", "Z-Score (1Y)", "Composite Signal"]
        for gc in grad_cols:
            if gc in df_fwd.columns:
                styled_df = styled_df.background_gradient(cmap="RdYlGn", subset=[gc])
        if "Basis Z-Score" in df_fwd.columns and df_fwd["Basis Z-Score"].notna().any():
            styled_df = styled_df.background_gradient(cmap="RdYlGn", subset=["Basis Z-Score"])

        # Composite Signal Chart
        fig_comp = None
        if 'Composite Signal' in df_fwd.columns:
            sig_colors = ["#00c853" if v >= 3 else "#ff1744" if v <= -3 else "#ffa000" if abs(v) >= 1 else "#78909c"
                          for v in df_fwd['Composite Signal']]
            fig_comp = go.Figure(data=[go.Bar(x=df_fwd.index, y=df_fwd['Composite Signal'], marker_color=sig_colors)])
            fig_comp.update_layout(
                title=f"{pair} Forward Curve Attractiveness (Composite Z-Score)",
                yaxis_title="Composite Score", height=250,
                template="plotly_white", paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)"
            )
            fig_comp.add_hline(y=3, line_dash="dash", line_color="green", annotation_text="Strong Long")
            fig_comp.add_hline(y=-3, line_dash="dash", line_color="red", annotation_text="Strong Short")

        # Yield Chart
        fig_yld = make_subplots(specs=[[{"secondary_y": True}]])
        fig_yld.add_trace(go.Scatter(x=df_fwd.index, y=df_fwd[impl_col], mode="lines+markers", name=f"{scanner.quote_ccy} Implied Yield", line=dict(color="#00d2ff", width=3)), secondary_y=False)
        fig_yld.add_trace(go.Scatter(x=df_fwd.index, y=df_fwd[base_col], mode="lines+markers", name=scanner.base_rate_name, line=dict(color="#ff9f1c", width=2, dash="dash")), secondary_y=False)

        if quote_col in df_fwd.columns and df_fwd[quote_col].notna().any():
            fig_yld.add_trace(go.Scatter(x=df_fwd.index, y=df_fwd[quote_col], mode="lines+markers", name=scanner.quote_rate_name, line=dict(color="#00c853", width=2, dash="dash")), secondary_y=False)

        fig_yld.add_trace(go.Bar(x=df_fwd.index, y=df_fwd["Carry Spread"], name="Carry Spread", marker_color="rgba(255, 159, 28, 0.3)"), secondary_y=True)

        fig_yld.update_layout(
            title=f"Yield Comparison: {scanner.quote_ccy} Implied vs {scanner.base_rate_name}",
            height=400, template="plotly_white", paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1)
        )
        fig_yld.update_yaxes(title_text="Yield (%)", secondary_y=False)
        fig_yld.update_yaxes(title_text="Carry Spread (%)", secondary_y=True, showgrid=False)

        return {
            'success': True,
            'spot': scanner.spot,
            'base_info': f"{scanner.base_ccy} ({scanner.base_rate_name})",
            'quote_info': f"{scanner.quote_ccy} ({scanner.quote_rate_name})",
            'best_carry': (best_carry, best_carry_val),
            'df_styled': styled_df,
            'curve_signal': scanner.curve_signal,
            'curve_slope': getattr(scanner, 'curve_slope', 0),
            'slope_zscore': getattr(scanner, 'slope_zscore', 0),
            'fig_comp': fig_comp,
            'fig_yld': fig_yld,
            'turn_banner': scanner._build_turn_banner(),
            'sn_caption': "âš ï¸ SN/TN/ON rates are annualized â€” multiply by days/360 for period rate",
        }

    def get_funding_monitor(self, pair: str, roll_tenor: str, lookback_days: int) -> dict:
        """
        Runs the Funding Monitor and returns a styled DataFrame, Figure, and insights.
        """
        scanner = ForwardScanner(ccy_pair=pair)
        
        all_tenors = ["1W", "2W", "1M", "3M", "6M", "12M"]
        rows = []
        for tenor in all_tenors:
            df_t = scanner.compute_roll_monitor(roll_tenor=roll_tenor, target_tenor=tenor, lookback_days=lookback_days)
            if df_t is not None and not df_t.empty:
                df_c = df_t[df_t['Maturity Date'] <= datetime.now()]
                if not df_c.empty:
                    last = df_c.iloc[-1]
                    rows.append({
                        'Tenor': tenor,
                        'Days': int(last['Days']),
                        'N Roll Obs': int(last['N Roll Obs']),
                        'Quoted Pts': last['Quoted Pts'],
                        'Realized Pts': last['Realized Pts'],
                        'Diff (bps)': last['Diff (bps)'],
                        'Roll Adv (pts)': last['Roll Adv (pts)'],
                    })
                    
        if not rows:
            return {'success': False, 'msg': 'No completed periods found. Try a longer lookback.'}
            
        df_fm = pd.DataFrame(rows).set_index('Tenor')
        styled = df_fm.style
        if 'Diff (bps)' in df_fm.columns:
            styled = styled.background_gradient(cmap="RdYlGn", subset=['Diff (bps)'])
            
        fig_fm = go.Figure()
        fig_fm.add_trace(go.Bar(
            x=df_fm.index, 
            y=df_fm['Diff (bps)'],
            marker_color=["#00c853" if v > 0 else "#ff1744" for v in df_fm['Diff (bps)']]
        ))
        fig_fm.update_layout(
            title=f"{pair} Funding Monitor â€” Diff(bps) by Tenor (roll={roll_tenor})",
            yaxis_title="Diff (bps)", height=350,
            template="plotly_white",
            paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        )
        fig_fm.add_hline(y=0, line_dash="dot", line_color="grey")
        
        # Insights
        total_pos = (df_fm['Diff (bps)'] > 0).sum()
        total_neg = (df_fm['Diff (bps)'] < 0).sum()
        if total_pos > total_neg:
            insight = f"Rolling {roll_tenor} is cheaper than locking in for {total_pos}/{len(df_fm)} tenors"
        else:
            insight = f"Locking in forward is cheaper than rolling {roll_tenor} for {total_neg}/{len(df_fm)} tenors"
            
        return {
            'success': True,
            'spot': scanner.spot,
            'quote_ccy': scanner.quote_ccy,
            'df_styled': styled,
            'fig': fig_fm,
            'insight': insight
        }

