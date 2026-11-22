import datetime as dt
from datetime import datetime
import logging
from typing import Any

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from src.pricing.fx_forward_pricer import FXForwardPricer
from src.strategies.fwdscanner import ForwardScanner

logger = logging.getLogger(__name__)

class FXPointsEngine:
    """
    Engine to handle FX forward points, roll analysis, and funding monitor computations.
    Provides ready-to-render DataFrames and Plotly Figures for the platform.
    """

    @classmethod
    def pip_scale(cls, pair: str) -> float:
        """Return the standard market convention divisor (10 ** FWD_SCALE) for forward points."""
        return FXForwardPricer.pip_scale(pair)

    @classmethod
    def pip_value(cls, pair: str) -> float:
        """Return the price value of 1 forward point (pip) = 1.0 / pip_scale(pair)."""
        return FXForwardPricer.pip_value(pair)
    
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
            'pip_scale': scanner.pip_scale,
            'pip_value': scanner.pip_value,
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
            'pip_scale': scanner.pip_scale,
            'pip_value': scanner.pip_value,
            'df_styled': styled,
            'fig': fig_fm,
            'insight': insight
        }

    def price_broken_date(
        self,
        pair: str,
        broken_date: str | dt.date,
        near_tenor: str | None = None,
        far_tenor: str | None = None,
        near_date: str | dt.date | None = None,
        far_date: str | dt.date | None = None,
        near_points: float | None = None,
        far_points: float | None = None,
        spot: float | None = None,
        turns: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """
        Prices an odd/broken date forward using canonical LSEG Adfin FWDS piecewise turn-adjusted interpolation.

        Parameters:
        - pair: FX currency pair (e.g. 'EURUSD', 'USDJPY')
        - broken_date: Settlement / maturity date of the broken forward contract
        - near_tenor / far_tenor: Optional standard tenor names (e.g. '1M', '2M')
        - near_date / far_date: Pillar maturity dates
        - near_points / far_points: Pillar forward points in pips
        - spot: Current spot FX rate
        - turns: Explicit list of turn dictionaries (or auto-detected via turn_detector if None)
        """
        if spot is None or near_points is None or far_points is None or near_date is None or far_date is None:
            try:
                scanner = ForwardScanner(ccy_pair=pair)
                df_fwd = scanner.run_analysis()
                if spot is None and getattr(scanner, "spot", None):
                    spot = float(scanner.spot)
                if near_tenor and far_tenor and df_fwd is not None and not df_fwd.empty:
                    clean_near = near_tenor.replace("*", "")
                    clean_far = far_tenor.replace("*", "")
                    matching_near = [idx for idx in df_fwd.index if idx.replace("*", "") == clean_near]
                    matching_far = [idx for idx in df_fwd.index if idx.replace("*", "") == clean_far]
                    if matching_near and matching_far:
                        idx_n = matching_near[0]
                        idx_f = matching_far[0]
                        if near_points is None:
                            near_points = float(df_fwd.loc[idx_n, "Points"])
                        if far_points is None:
                            far_points = float(df_fwd.loc[idx_f, "Points"])
                        today = dt.date.today()
                        if near_date is None:
                            near_date = today + dt.timedelta(days=int(df_fwd.loc[idx_n, "Days"]))
                        if far_date is None:
                            far_date = today + dt.timedelta(days=int(df_fwd.loc[idx_f, "Days"]))
            except Exception as e:
                logger.warning(f"Could not resolve market pillars from ForwardScanner for {pair}: {e}")

        if spot is None or near_points is None or far_points is None or near_date is None or far_date is None:
            return {
                "success": False,
                "msg": "Missing pillar parameters (spot, near/far dates and points required).",
            }

        res = FXForwardPricer.interpolate_broken_date_points(
            broken_date=broken_date,
            near_pillar_date=near_date,
            far_pillar_date=far_date,
            near_points=near_points,
            far_points=far_points,
            spot=spot,
            pair=pair,
            turns=turns,
        )

        return {
            "success": True,
            "pair": pair,
            "spot": spot,
            "near_tenor": near_tenor,
            "far_tenor": far_tenor,
            "near_date": near_date,
            "far_date": far_date,
            "near_points": near_points,
            "far_points": far_points,
            **res,
        }

    def get_front_end_meeting_analysis(
        self,
        pair: str,
        spot: float | None = None,
        base_rate: float | None = None,
        quote_rate: float | None = None,
        meetings: list[dict[str, Any]] | None = None,
        days_lookahead: int = 90,
    ) -> dict[str, Any]:
        """
        Constructs the front-end OIS and forward points curve accounting for central bank
        rate decisions, producing a non-smooth curve with step jumps in forward slopes
        and 1W roll points around meeting dates.
        """
        # Auto-resolve spot and benchmark rates if not supplied
        if spot is None or base_rate is None or quote_rate is None:
            try:
                scanner = ForwardScanner(ccy_pair=pair)
                df_fwd = scanner.run_analysis()
                if spot is None and getattr(scanner, "spot", None):
                    spot = float(scanner.spot)
                # Fallback reasonable baseline yields if missing
                if base_rate is None:
                    base_rate = 0.05
                if quote_rate is None:
                    quote_rate = 0.03
            except Exception as e:
                logger.warning(f"Could not load live rates for {pair}: {e}")
                if spot is None:
                    spot = 1.0
                if base_rate is None:
                    base_rate = 0.05
                if quote_rate is None:
                    quote_rate = 0.03

        # Generate curve points
        curve_data = FXForwardPricer.front_end_ois_forward_curve(
            spot=spot,
            pair=pair,
            days_lookahead=days_lookahead,
            base_rate=base_rate,
            quote_rate=quote_rate,
            meetings=meetings,
        )

        df_curve = pd.DataFrame(curve_data)

        # Plot 1: Instantaneous forward slope (showing steps)
        fig_steps = go.Figure()
        fig_steps.add_trace(
            go.Scatter(
                x=df_curve["date"],
                y=df_curve["daily_slope"],
                mode="lines",
                name="Daily Forward Slope (pts/day)",
                line=dict(color="#00d2ff", width=2.5, shape="hv"),  # Step-wise line shape
            )
        )
        fig_steps.add_trace(
            go.Scatter(
                x=df_curve["date"],
                y=df_curve["fwd_1w_points"],
                mode="lines",
                name="1W Forward Points (pips)",
                line=dict(color="#ffa000", width=2, dash="dot"),
            )
        )

        # Add vertical lines for meeting dates
        meeting_rows = df_curve[df_curve["is_meeting"]]
        for _, m_row in meeting_rows.iterrows():
            d_str = str(m_row["date"])
            fig_steps.add_shape(
                type="line",
                x0=d_str,
                x1=d_str,
                y0=0,
                y1=1,
                yref="paper",
                line=dict(dash="dash", color="#ff1744", width=1.5),
            )
            fig_steps.add_annotation(
                x=d_str,
                y=1,
                yref="paper",
                text=str(m_row["meeting_event"])[:22],
                showarrow=False,
                xanchor="left",
                font=dict(color="#ff1744", size=10),
            )

        fig_steps.update_layout(
            title=f"{pair} Front-End Carry Steps Around Central Bank Meetings",
            xaxis_title="Settlement Date",
            yaxis_title="Points",
            height=350,
            template="plotly_white",
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        )

        # Plot 2: Cumulative forward points: Stepped vs Naive Smooth
        if not df_curve.empty:
            start_pts = float(df_curve["forward_points"].iloc[0])
            end_pts = float(df_curve["forward_points"].iloc[-1])
            total_n = len(df_curve)
            naive_points = [start_pts + (end_pts - start_pts) * (i / max(1, total_n - 1)) for i in range(total_n)]
        else:
            naive_points = []

        fig_cumulative = go.Figure()
        fig_cumulative.add_trace(
            go.Scatter(
                x=df_curve["date"],
                y=df_curve["forward_points"],
                mode="lines+markers",
                name="Meeting-Aware Forward Points",
                line=dict(color="#00c853", width=3),
                marker=dict(size=4),
            )
        )
        fig_cumulative.add_trace(
            go.Scatter(
                x=df_curve["date"],
                y=naive_points,
                mode="lines",
                name="Naive Linear (Smooth)",
                line=dict(color="#78909c", width=2, dash="dash"),
            )
        )

        for _, m_row in meeting_rows.iterrows():
            d_str = str(m_row["date"])
            fig_cumulative.add_shape(
                type="line",
                x0=d_str,
                x1=d_str,
                y0=0,
                y1=1,
                yref="paper",
                line=dict(dash="dash", color="#ff1744", width=1.5),
            )
            fig_cumulative.add_annotation(
                x=d_str,
                y=1,
                yref="paper",
                text="CB Meeting",
                showarrow=False,
                xanchor="left",
                font=dict(color="#ff1744", size=10),
            )

        fig_cumulative.update_layout(
            title=f"{pair} Cumulative Forward Points: Meeting-Stepped vs Naive Linear",
            xaxis_title="Settlement Date",
            yaxis_title="Points (pips)",
            height=350,
            template="plotly_white",
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        )

        return {
            "success": True,
            "pair": pair,
            "spot": spot,
            "pip_scale": FXForwardPricer.pip_scale(pair),
            "pip_value": FXForwardPricer.pip_value(pair),
            "df_curve": df_curve,
            "fig_steps": fig_steps,
            "fig_cumulative": fig_cumulative,
            "n_meetings": len(meeting_rows),
            "meetings_found": meeting_rows[["date", "meeting_event"]].to_dict("records"),
        }

    def get_daily_points_ladder(
        self,
        pair: str,
        spot: float | None = None,
        days_lookahead: int = 60,
        val_date: dt.date | str | None = None,
        pillar_dates: list[dt.date | str] | None = None,
        pillar_points: list[float] | None = None,
        base_rate: float | None = None,
        quote_rate: float | None = None,
        meetings: list[dict[str, Any]] | None = None,
        turns: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """
        Generates a day-by-day FX forward points ladder with explicit flags and visual indicators
        for calendar turns (Year-End, Quarter-End, IMM, Holidays) and central bank meeting policy rate steps.

        Returns:
            dict containing:
            - df_ladder: Raw DataFrame with day-by-day points, outrights, slopes, and flags
            - df_styled: Formatted HTML/Styler DataFrame with color badges
            - fig_ladder: Interactive Plotly chart showing the points ladder with event annotations
            - turns_count: Number of calendar turn days flagged
            - meetings_count: Number of central bank meeting step days flagged
        """
        # Auto-resolve spot and benchmark rates if not supplied
        if (pillar_dates is None or pillar_points is None) and (spot is None or base_rate is None or quote_rate is None):
            try:
                scanner = ForwardScanner(ccy_pair=pair)
                df_fwd = scanner.run_analysis()
                if spot is None and getattr(scanner, "spot", None):
                    spot = float(scanner.spot)
                if base_rate is None:
                    base_rate = 0.05
                if quote_rate is None:
                    quote_rate = 0.03
            except Exception as e:
                logger.warning(f"Could not resolve market spot for {pair}: {e}")
                if spot is None:
                    spot = 1.0
                if base_rate is None:
                    base_rate = 0.05
                if quote_rate is None:
                    quote_rate = 0.03

        # Call canonical ladder pricer
        ladder_records = FXForwardPricer.build_daily_points_ladder(
            spot=spot,
            pair=pair,
            val_date=val_date,
            days_lookahead=days_lookahead,
            pillar_dates=pillar_dates,
            pillar_points=pillar_points,
            base_rate=base_rate,
            quote_rate=quote_rate,
            meetings=meetings,
            turns=turns,
        )

        df_ladder = pd.DataFrame(ladder_records)

        # Style DataFrame for Dash rendering
        styled_df = df_ladder.style
        if "daily_slope" in df_ladder.columns:
            styled_df = styled_df.background_gradient(cmap="Blues", subset=["daily_slope"])
        if "implied_carry_pct" in df_ladder.columns:
            styled_df = styled_df.background_gradient(cmap="RdYlGn", subset=["implied_carry_pct"])

        # Format numeric display
        format_dict = {
            "forward_points": "{:.4f}",
            "outright": "{:.5f}" if spot < 50 else "{:.3f}",
            "daily_slope": "{:.4f}",
            "implied_carry_pct": "{:.2f}%",
        }
        styled_df = styled_df.format({k: v for k, v in format_dict.items() if k in df_ladder.columns})

        # Plotly ladder figure
        fig_ladder = make_subplots(specs=[[{"secondary_y": True}]])
        fig_ladder.add_trace(
            go.Scatter(
                x=df_ladder["date"],
                y=df_ladder["forward_points"],
                mode="lines+markers",
                name=f"{pair} Forward Points (pips)",
                line=dict(color="#00d2ff", width=2.5),
                marker=dict(size=4),
            ),
            secondary_y=False,
        )
        fig_ladder.add_trace(
            go.Bar(
                x=df_ladder["date"],
                y=df_ladder["daily_slope"],
                name="Daily Slope (pts/day)",
                marker_color="rgba(255, 159, 28, 0.4)",
            ),
            secondary_y=True,
        )

        # Highlight meeting dates and turns
        meeting_days = df_ladder[df_ladder["is_meeting"]]
        turn_days = df_ladder[df_ladder["is_turn"]]

        for _, m_row in meeting_days.iterrows():
            d_str = str(m_row["date"])
            fig_ladder.add_shape(
                type="line",
                x0=d_str,
                x1=d_str,
                y0=0,
                y1=1,
                yref="paper",
                line=dict(dash="dash", color="#ff1744", width=1.5),
            )
            fig_ladder.add_annotation(
                x=d_str,
                y=1.02,
                yref="paper",
                text=f"[CB] {m_row['cb_meeting']}",
                showarrow=False,
                font=dict(color="#ff1744", size=9),
            )

        for _, t_row in turn_days.iterrows():
            # If not already marked by meeting
            if not t_row["is_meeting"]:
                d_str = str(t_row["date"])
                fig_ladder.add_shape(
                    type="line",
                    x0=d_str,
                    x1=d_str,
                    y0=0,
                    y1=1,
                    yref="paper",
                    line=dict(dash="dot", color="#9c27b0", width=1.0),
                )

        fig_ladder.update_layout(
            title=f"{pair} Day-by-Day FX Points Ladder & Event Flags",
            xaxis_title="Settlement Date",
            height=420,
            template="plotly_white",
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
            legend=dict(orientation="h", yanchor="bottom", y=1.05, xanchor="right", x=1),
        )
        fig_ladder.update_yaxes(title_text="Forward Points (pips)", secondary_y=False)
        fig_ladder.update_yaxes(title_text="Daily Carry Slope (pts/day)", secondary_y=True, showgrid=False)

        return {
            "success": True,
            "pair": pair,
            "spot": spot,
            "pip_scale": FXForwardPricer.pip_scale(pair),
            "pip_value": FXForwardPricer.pip_value(pair),
            "df_ladder": df_ladder,
            "df_styled": styled_df,
            "fig_ladder": fig_ladder,
            "turns_count": int(df_ladder["is_turn"].sum()),
            "meetings_count": int(df_ladder["is_meeting"].sum()),
            "events_flagged": int((df_ladder["is_turn"] | df_ladder["is_meeting"]).sum()),
        }
