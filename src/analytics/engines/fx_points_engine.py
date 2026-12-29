import datetime as dt
from datetime import datetime
import logging
import math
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

        # Apply exact CIP scenario shocks (spot shocks scale forward-point carry inversely; rate shocks shift base yield)
        if shock_spot_pct != 0 or shock_rate_bps != 0:
            df_fwd = df_fwd.copy()
            spot_orig = float(getattr(scanner, "spot", 0.0) or 0.0)
            spot_factor = max(1.0 + shock_spot_pct / 100.0, 1e-6)
            rate_shift_pct = shock_rate_bps / 100.0
            df_fwd[base_col] = df_fwd[base_col] + rate_shift_pct
            if spot_orig > 0.0 and "Points" in df_fwd.columns and "Days" in df_fwd.columns:
                s_shocked = spot_orig * spot_factor
                f_shocked = s_shocked + df_fwd["Points"] / float(scanner.pip_scale)
                basis_days = 365.0 if str(scanner.quote_ccy).upper() in {"GBP", "HKD", "SGD", "KRW", "TWD", "INR", "AUD", "NZD", "ZAR", "CAD"} else 360.0
                tau = df_fwd["Days"].astype(float).clip(lower=1.0) / basis_days
                r_base_dec = df_fwd[base_col].astype(float) / 100.0
                df_fwd[impl_col] = (((f_shocked / s_shocked) * (1.0 + r_base_dec * tau) - 1.0) / tau) * 100.0
                df_fwd["Carry Spread"] = df_fwd[impl_col] - df_fwd[base_col]
            else:
                df_fwd["Carry Spread"] = df_fwd["Carry Spread"] / spot_factor - rate_shift_pct
                df_fwd[impl_col] = df_fwd[base_col] + df_fwd["Carry Spread"]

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
                if 'Is Complete' in df_t.columns:
                    df_c = df_t[df_t['Is Complete']]
                else:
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

    @staticmethod
    def _resolve_benchmark_rates(
        pair: str,
        base_rate: float | None = None,
        quote_rate: float | None = None,
        include_live_bbg: bool = True,
    ) -> tuple[float, float]:
        """Resolve annualized decimal deposit/OIS benchmark yields via RatesCurveEngine."""
        from src.analytics.engines.rates_curve_engine import RatesCurveEngine
        from src.strategies.fwdscanner import _parse_pair

        base_ccy, quote_ccy = _parse_pair(pair)
        engine = RatesCurveEngine()

        def _pick_rate(ccy: str, fallback: float) -> float:
            try:
                pillars, _ = engine.fetch_rates(
                    ccy, include_live_bbg=include_live_bbg, allow_static_fallback=True, max_tenor_years=1.0
                )
                for key in ("3M", "1M", "1W", "6M", "1Y"):
                    if key in pillars and pillars[key] is not None:
                        return float(pillars[key]) / 100.0
                if pillars:
                    return float(next(iter(pillars.values()))) / 100.0
            except Exception as exc:
                logger.debug("Rate lookup failed for %s: %s", ccy, exc)
            return fallback

        b_rate = float(base_rate) if base_rate is not None else _pick_rate(base_ccy, 0.045)
        q_rate = float(quote_rate) if quote_rate is not None else _pick_rate(quote_ccy, 0.030)
        return b_rate, q_rate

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
        if spot is None or base_rate is None or quote_rate is None:
            try:
                if spot is None:
                    scanner = ForwardScanner(ccy_pair=pair)
                    scanner.run_analysis()
                    if getattr(scanner, "spot", None):
                        spot = float(scanner.spot)
            except Exception as e:
                logger.warning(f"Could not load live spot for {pair}: {e}")
            base_rate, quote_rate = self._resolve_benchmark_rates(pair, base_rate, quote_rate)
            if spot is None or spot <= 0:
                from src.data.access.types import DataStatus
                return {
                    "success": False,
                    "status": DataStatus.UNAVAILABLE.value,
                    "msg": f"{DataStatus.UNAVAILABLE.value}: Live FX spot unavailable for {pair}.",
                }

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
        schedule_mode: str = "calendar",
        allow_ingest: bool = True,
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
        if (pillar_dates is None or pillar_points is None) and spot is None:
            try:
                scanner = ForwardScanner(ccy_pair=pair)
                scanner.run_analysis()
                if getattr(scanner, "spot", None):
                    spot = float(scanner.spot)
            except Exception as e:
                logger.warning(f"Could not resolve market spot for {pair}: {e}")
        if spot is None or spot <= 0:
            from src.data.access.types import DataStatus
            return {
                "success": False,
                "status": DataStatus.UNAVAILABLE.value,
                "msg": f"{DataStatus.UNAVAILABLE.value}: Live FX spot unavailable for {pair}.",
            }
        if base_rate is None or quote_rate is None:
            base_rate, quote_rate = self._resolve_benchmark_rates(pair, base_rate, quote_rate, include_live_bbg=allow_ingest)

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
            schedule_mode=schedule_mode,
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

    # ------------------------------------------------------------------
    # Turn Curve Analyzer & Asia-Close Realized-Points Verification
    # ------------------------------------------------------------------

    _DEFAULT_ASIA_PAIRS: tuple[str, ...] = (
        "USDJPY",
        "USDCNH",
        "USDCNY",
        "USDSGD",
        "USDHKD",
        "USDKRW",
        "USDTWD",
        "USDINR",
        "USDTHB",
        "USDIDR",
        "USDMYR",
        "USDPHP",
    )

    @staticmethod
    def _summarize_turn_bfix_provenance(
        clean_pair: str,
        analogs: list[dict[str, Any]] | None = None,
        *,
        raw_prov: dict[str, Any] | None = None,
        requested_cut: str | None = None,
        use_asia_tn_window: bool = False,
        window_agg: str = "median",
    ) -> dict[str, Any]:
        """Build a standardized UI/API BFIX reference-cut provenance summary."""
        from src.data.fx_bfix_windows import format_bfix_ref_cut_label

        src_dict: dict[str, Any] = dict(raw_prov or {})
        if not src_dict and analogs:
            sample = analogs[0]
            src_dict = {
                "bfix_hub": sample.get("bfix_hub"),
                "local_window": sample.get("local_window"),
                "bfix_cuts_loaded": tuple(sample.get("bfix_cuts_loaded") or ()),
                "active_cut_used": sample.get("bfix_cut_used"),
                "bfix_cut_used": sample.get("bfix_cut_used"),
                "timestamp_matched": sample.get("timestamp_matched", True),
                "window_dispersion_pts": sample.get("window_dispersion_pts"),
                "close_cut_source": sample.get("close_cut_source", "daily_close_proxy"),
                "window_agg": sample.get("window_agg", window_agg),
                "roll_ticker_used": sample.get("roll_ticker_used"),
                "warning": sample.get("bfix_warning"),
            }
        active_cut = src_dict.get("active_cut_used") or src_dict.get("bfix_cut_used")
        label = format_bfix_ref_cut_label(
            src_dict,
            requested_cut=requested_cut,
            use_asia_tn_window=use_asia_tn_window,
            window_agg=window_agg,
        )
        return {
            "bfix_provenance": src_dict,
            "ref_cut_label": label,
            "tn_source_ticker": src_dict.get("roll_ticker_used"),
            "bfix_cut_used": active_cut,
            "active_cut_used": active_cut,
            "timestamp_matched": bool(src_dict.get("timestamp_matched", False)) if src_dict else (not use_asia_tn_window and not requested_cut),
            "window_dispersion_pts": src_dict.get("window_dispersion_pts"),
            "close_cut_source": src_dict.get("close_cut_source", "daily_close_proxy"),
            "bfix_hub": src_dict.get("bfix_hub"),
            "local_window": src_dict.get("local_window"),
            "bfix_cuts_loaded": tuple(src_dict.get("bfix_cuts_loaded") or ()),
            "bfix_warning": src_dict.get("warning"),
            "requested_bfix_cut": requested_cut or ("ACTIVE_WINDOW" if use_asia_tn_window else "BGN"),
        }

    def get_turn_analysis(
        self,
        pair: str,
        spot: float | None = None,
        days_lookahead: int = 180,
        val_date: dt.date | str | None = None,
        broken_date: dt.date | str | None = None,
        schedule_mode: str = "calendar",
        turn_overrides: dict[str, Any] | list[dict[str, Any]] | None = None,
        overrides_path: str | None = None,
        turn_profile: str | None = None,
        pillar_dates: list[dt.date | str] | None = None,
        pillar_points: list[float] | None = None,
        base_rate: float | None = None,
        quote_rate: float | None = None,
        bfix_cut: str | None = None,
        use_asia_tn_window: bool = False,
        window_agg: str = "median",
        strict_bfix: bool = False,
        allow_ingest: bool = True,
    ) -> dict[str, Any]:
        """
        Resolve forward curve pillars, market-specific turns, historical turn analogs,
        daily turn-adjusted points ladder, and broken-date pricing for ``pair``.
        """
        from src.pricing.turn_predictor import TurnPredictor
        from src.strategies.turn_detector import _clean_pair_code, get_standard_pillar_dates

        clean_pair = _clean_pair_code(pair or "USDJPY")
        v_dt = FXForwardPricer._to_date(val_date) if val_date else dt.date.today()
        end_dt = v_dt + dt.timedelta(days=max(1, int(days_lookahead)))

        explicit_spot = float(spot) if (spot is not None and float(spot) > 0) else None
        resolved_spot: float | None = explicit_spot
        quote_as_of_dt: dt.date | None = None
        data_source = "explicit" if explicit_spot is not None else "fallback"
        res_pillar_dates: list[dt.date] | None = (
            [FXForwardPricer._to_date(d) for d in pillar_dates] if pillar_dates is not None else None
        )
        res_pillar_points: list[float] | None = (
            [float(p) for p in pillar_points] if pillar_points is not None else None
        )

        if resolved_spot is None:
            try:
                scanner = ForwardScanner(ccy_pair=clean_pair)
                if allow_ingest:
                    df_fwd = scanner.run_analysis()
                else:
                    try:
                        df_fwd = scanner.run_analysis(allow_ingest=False)
                    except TypeError:
                        df_fwd = scanner.run_analysis()
                if getattr(scanner, "spot", None):
                    resolved_spot = float(scanner.spot)
                raw_as_of = getattr(scanner, "as_of_date", None)
                if raw_as_of is not None:
                    quote_as_of_dt = FXForwardPricer._to_date(raw_as_of)
                data_source = getattr(scanner, "data_source", "unknown")
                if res_pillar_dates is None and df_fwd is not None and not df_fwd.empty:
                    use_quote_anchor = quote_as_of_dt is not None and (
                        val_date is None or 0 <= (v_dt - quote_as_of_dt).days <= 7
                    )
                    pillar_ref_dt = quote_as_of_dt if use_quote_anchor else v_dt
                    tenors = [str(idx).replace("*", "") for idx in df_fwd.index]
                    dt_map = get_standard_pillar_dates(pillar_ref_dt, clean_pair, tenors=["Spot"] + tenors)
                    by_date: dict[dt.date, float] = {}
                    for idx_raw, t_clean in zip(df_fwd.index, tenors):
                        if t_clean in dt_map and pd.notna(df_fwd.loc[idx_raw, "Points"]):
                            by_date[dt_map[t_clean]] = float(df_fwd.loc[idx_raw, "Points"])
                    if "Spot" in dt_map:
                        by_date[dt_map["Spot"]] = 0.0
                    if len(by_date) >= 2:
                        sorted_items = sorted(by_date.items(), key=lambda kv: kv[0])
                        res_pillar_dates = [k for k, _ in sorted_items]
                        res_pillar_points = [v for _, v in sorted_items]
            except Exception as exc:
                logger.warning("Could not load ForwardScanner pillars for %s: %s", clean_pair, exc)

        if resolved_spot is None or resolved_spot <= 0:
            from src.data.access.types import DataStatus
            return {
                "success": False,
                "status": DataStatus.UNAVAILABLE.value,
                "msg": f"{DataStatus.UNAVAILABLE.value}: Live FX spot unavailable for {clean_pair}.",
            }
        spot = resolved_spot
        pillar_dates = res_pillar_dates
        pillar_points = res_pillar_points

        from src.data.fx_bfix_windows import resolve_ui_bfix_cut

        eff_cut, eff_win_flag = resolve_ui_bfix_cut(clean_pair, bfix_cut)
        eff_win = bool(use_asia_tn_window or eff_win_flag)
        raw_cut_u = str(bfix_cut).strip().upper() if (bfix_cut is not None and str(bfix_cut).strip() != "") else None
        if raw_cut_u and raw_cut_u not in ("ACTIVE_WINDOW", "ASIA_TN_WINDOW", "ASIA_CLOSE", "BGN", "DAILY_CLOSE", "GENERIC") and eff_cut is None:
            eff_cut = raw_cut_u

        analog_ref_dt = (
            quote_as_of_dt
            if (quote_as_of_dt is not None and (val_date is None or 0 <= (v_dt - quote_as_of_dt).days <= 7))
            else v_dt
        )
        bfix_kwargs: dict[str, Any] = {}
        if eff_cut is not None or eff_win or strict_bfix or str(window_agg).lower() != "median" or not allow_ingest:
            bfix_kwargs = {
                "bfix_cut": eff_cut,
                "use_asia_tn_window": eff_win,
                "window_agg": window_agg,
                "strict_bfix": strict_bfix,
                "allow_ingest": allow_ingest,
            }
        analogs = TurnPredictor.measure_historical_turns(clean_pair, ref_date=analog_ref_dt, **bfix_kwargs)
        prov_summary = self._summarize_turn_bfix_provenance(
            clean_pair,
            analogs,
            requested_cut=eff_cut or (raw_cut_u if raw_cut_u == "ACTIVE_WINDOW" else None),
            use_asia_tn_window=eff_win,
            window_agg=window_agg,
        )
        resolved_turns = TurnPredictor.resolve_turns(
            pair=clean_pair,
            start_date=v_dt,
            end_date=end_dt,
            spot=spot,
            turn_overrides=turn_overrides,
            overrides_path=overrides_path,
            turn_profile=turn_profile,
            pillar_dates=pillar_dates,
            pillar_points=pillar_points,
            historical_turns=analogs,
            **bfix_kwargs,
        )

        df_turns = pd.DataFrame(
            [
                {
                    "Turn Date": str(t.get("turn_date", "")),
                    "Turn Start": str(t.get("turn_start", "")),
                    "Turn End": str(t.get("turn_end", "")),
                    "Signature": t.get("signature", ""),
                    "Turn Type": t.get("turn_type", ""),
                    "Driver": t.get("turn_driver", ""),
                    "Accrual Days": t.get("accrual_days", 1),
                    "Turn Days": t.get("turn_days", 1),
                    "Prior (bps)": t.get("prior_rate_bps", t.get("jump_rate_bps", 0.0)),
                    "Jump (bps)": t.get("jump_rate_bps", 0.0),
                    "Active Rate (bps)": t.get("jump_rate_bps", 0.0),
                    "Rich/Cheap (bps)": t.get("rich_cheap_bps"),
                    "Trade Signal": t.get("trade_signal", "NEUTRAL"),
                    "Conviction": t.get("trade_conviction", "NONE"),
                    "Edge (pips)": t.get("expected_edge_pips"),
                    "Jump (pips)": t.get("jump_points", 0.0),
                    "Source": t.get("source", ""),
                    "Obs": t.get("n_obs", 0),
                    "Note": t.get("note", ""),
                }
                for t in resolved_turns
            ]
        )

        turn_trade_ideas = sorted(
            [
                {
                    "pair": clean_pair,
                    "turn_start": str(t.get("turn_start", "")),
                    "turn_end": str(t.get("turn_end", "")),
                    "signature": str(t.get("signature", t.get("turn_type", ""))),
                    "turn_days": int(t.get("turn_days", 1)),
                    "trade_signal": str(t.get("trade_signal", "NEUTRAL")),
                    "trade_conviction": str(t.get("trade_conviction", "NONE")),
                    "trade_action": str(t.get("trade_action", "")),
                    "prior_rate_bps": t.get("prior_rate_bps"),
                    "market_implied_bps": t.get("market_implied_bps"),
                    "rich_cheap_bps": t.get("rich_cheap_bps"),
                    "expected_edge_bps": t.get("expected_edge_bps"),
                    "expected_edge_pips": t.get("expected_edge_pips"),
                    "source": str(t.get("source", "")),
                    "note": str(t.get("note", "")),
                }
                for t in resolved_turns
                if t.get("trade_conviction") in ("HIGH", "WATCH")
            ],
            key=lambda item: (
                0 if item["trade_conviction"] == "HIGH" else 1,
                -abs(float(item.get("rich_cheap_bps") or 0.0)),
            ),
        )
        high_conviction_turn_count = sum(1 for item in turn_trade_ideas if item["trade_conviction"] == "HIGH")

        df_analogs = pd.DataFrame(analogs)

        ladder_res = self.get_daily_points_ladder(
            pair=clean_pair,
            spot=spot,
            days_lookahead=int(days_lookahead),
            val_date=v_dt,
            pillar_dates=pillar_dates,
            pillar_points=pillar_points,
            base_rate=base_rate,
            quote_rate=quote_rate,
            turns=resolved_turns,
            schedule_mode=schedule_mode,
            allow_ingest=allow_ingest,
        )
        df_ladder = ladder_res.get("df_ladder", pd.DataFrame())
        fig_ladder = ladder_res.get("fig_ladder")

        # Broken-date comparison against resolved pillars
        target_broken = (
            FXForwardPricer._to_date(broken_date)
            if broken_date
            else (
                FXForwardPricer._to_date(resolved_turns[0]["turn_end"])
                if resolved_turns
                else v_dt + dt.timedelta(days=30)
            )
        )
        spanned_turns: list[dict[str, Any]] = []
        cum_turn_adj_pts = 0.0
        for t in resolved_turns:
            t_start = FXForwardPricer._to_date(t.get("turn_start") or t.get("turn_date"))
            t_end = FXForwardPricer._to_date(t.get("turn_end") or t.get("turn_date"))
            if t_end <= v_dt or t_start >= target_broken:
                continue
            spanned_turns.append(t)
            total_span = max(1, (t_end - t_start).days)
            overlap = max(0, (min(target_broken, t_end) - max(v_dt, t_start)).days)
            frac = min(1.0, overlap / total_span) if t_end > t_start else (1.0 if target_broken >= t_end else 0.0)
            jp = float(t.get("jump_points") or 0.0)
            if jp == 0.0 and t.get("jump_rate_bps"):
                basis = FXForwardPricer.currency_day_count_basis(clean_pair[-3:]) if hasattr(FXForwardPricer, "currency_day_count_basis") else 360.0
                scale = FXForwardPricer.pip_scale(clean_pair)
                acc_days = float(t.get("accrual_days") or t.get("turn_days") or total_span)
                jp = spot * (float(t["jump_rate_bps"]) / 10000.0) * (acc_days / basis) * scale
            cum_turn_adj_pts += jp * frac

        broken_res: dict[str, Any] = {}
        if pillar_dates and pillar_points and len(pillar_dates) >= 2:
            curve_pts = FXForwardPricer.turn_adjusted_forward_curve(
                grid_dates=[target_broken],
                pillar_dates=pillar_dates,
                pillar_points=pillar_points,
                spot=spot,
                pair=clean_pair,
                turns=resolved_turns,
            )
            if curve_pts:
                broken_res = dict(curve_pts[0])
                adj_val = float(broken_res.get("turn_adjustment", cum_turn_adj_pts))
                turns_applied = broken_res.get("turns_applied")
                spanned_cnt = len(turns_applied) if isinstance(turns_applied, list) else len(spanned_turns)
                broken_res["broken_date"] = str(broken_res.get("broken_date", target_broken))
                broken_res["turn_adjustment"] = adj_val
                broken_res["turn_adjustment_points"] = adj_val
                broken_res["turns_spanned"] = max(spanned_cnt, len(spanned_turns)) if abs(adj_val) > 0 else spanned_cnt
                broken_res["mode"] = schedule_mode
        elif not df_ladder.empty:
            match_rows = df_ladder[df_ladder["date"] == target_broken]
            if match_rows.empty:
                match_rows = df_ladder.tail(1)
            row_b = match_rows.iloc[0]
            fwd_pts_b = float(row_b["forward_points"])
            broken_res = {
                "broken_date": str(row_b["date"]),
                "broken_points": fwd_pts_b,
                "broken_outright": float(row_b["outright"]),
                "naive_points": fwd_pts_b - cum_turn_adj_pts,
                "turn_adjustment": cum_turn_adj_pts,
                "turn_adjustment_points": cum_turn_adj_pts,
                "turns_spanned": len(spanned_turns),
                "turns_applied": spanned_turns,
                "mode": schedule_mode,
            }

        fig_turns = go.Figure()
        if not df_turns.empty:
            colors = [
                "#00c853" if float(v) >= 0 else "#ff1744"
                for v in df_turns["Jump (bps)"]
            ]
            fig_turns.add_trace(
                go.Bar(
                    x=[f"{r['Turn Start']} ({r['Signature']})" for _, r in df_turns.iterrows()],
                    y=df_turns["Jump (bps)"],
                    marker_color=colors,
                    text=[f"{float(v):+.1f} bps" for v in df_turns["Jump (bps)"]],
                    textposition="outside",
                )
            )
        fig_turns.update_layout(
            title=f"{clean_pair} Expected Calendar Turn Premiums (Annualized bps)",
            xaxis_title="Turn Window",
            yaxis_title="Turn Jump (bps)",
            height=340,
            template="plotly_white",
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
        )
        fig_turns.add_hline(y=0, line_dash="dot", line_color="grey")

        return {
            "success": True,
            "pair": clean_pair,
            "spot": spot,
            "val_date": str(v_dt),
            "quote_as_of_date": str(quote_as_of_dt or v_dt),
            "data_source": data_source,
            "schedule_mode": schedule_mode,
            "turn_count": len(df_turns),
            "analog_count": len(df_analogs),
            "high_conviction_turn_count": high_conviction_turn_count,
            "turn_trade_ideas": turn_trade_ideas,
            "df_turns": df_turns,
            "df_analogs": df_analogs,
            "df_ladder": df_ladder,
            "fig_ladder": fig_ladder,
            "fig_turns": fig_turns,
            "broken_res": broken_res,
            **prov_summary,
        }

    @staticmethod
    def _compute_realized_roll_windows(
        pair: str,
        target_series: pd.Series,
        roll_series: pd.Series,
        spot_val: float,
        target_tenor: str,
    ) -> tuple[pd.DataFrame, dt.date | None]:
        """Compare quoted target-tenor points vs full-window compounded roll-tenor points."""
        import re as _re
        from pandas.tseries.offsets import BDay

        s_tgt = pd.to_numeric(target_series, errors="coerce").dropna().sort_index()
        s_roll = pd.to_numeric(roll_series, errors="coerce").dropna().sort_index()
        if s_tgt.empty or s_roll.empty:
            return pd.DataFrame(), None

        tgt_df = s_tgt.to_frame(name="quoted_pts")
        tgt_df.index = pd.to_datetime(tgt_df.index)
        tgt_df["spot_date"] = pd.to_datetime((tgt_df.index + BDay(2)).date)

        match = _re.match(r"(\d+)([WMY])", str(target_tenor).upper().strip())

        def _add_t(d: pd.Timestamp) -> pd.Timestamp:
            if not match:
                return d + BDay(1)
            val, unit = int(match.group(1)), match.group(2)
            if unit == "W":
                nd = d + pd.Timedelta(days=val * 7)
            elif unit == "M":
                nd = d + pd.DateOffset(months=val)
            else:
                nd = d + pd.DateOffset(years=val)
            if nd.weekday() >= 5:
                nd = nd + BDay(1)
            return nd

        tgt_df["period_end"] = pd.to_datetime(tgt_df["spot_date"].apply(_add_t).dt.date)
        tgt_df["actual_days"] = (tgt_df["period_end"] - tgt_df["spot_date"]).dt.days
        tgt_df = tgt_df[tgt_df["actual_days"] > 0]

        roll_df = s_roll.to_frame(name="roll_pts")
        roll_df.index = pd.to_datetime(roll_df.index)
        roll_df["tom_date"] = pd.to_datetime((roll_df.index + BDay(1)).date)
        roll_df = roll_df.sort_index().drop_duplicates(subset=["tom_date"], keep="first").sort_values("tom_date")
        roll_df["cum_pts"] = roll_df["roll_pts"].cumsum()
        roll_df["cum_rolls"] = 1
        roll_df["cum_rolls"] = roll_df["cum_rolls"].cumsum()

        spot_match = pd.merge_asof(
            tgt_df[["spot_date"]].sort_values("spot_date"),
            roll_df[["tom_date", "cum_pts", "cum_rolls"]],
            left_on="spot_date",
            right_on="tom_date",
            direction="backward",
            allow_exact_matches=False,
        ).fillna(0)
        end_match = pd.merge_asof(
            tgt_df[["period_end"]].sort_values("period_end"),
            roll_df[["tom_date", "cum_pts", "cum_rolls"]],
            left_on="period_end",
            right_on="tom_date",
            direction="backward",
            allow_exact_matches=False,
        ).fillna(0)

        tgt_df = tgt_df.reset_index()
        tgt_df = tgt_df.rename(columns={tgt_df.columns[0]: "Entry Date"})
        spot_match = spot_match.rename(columns={"cum_pts": "start_pts", "cum_rolls": "start_rolls"}).drop_duplicates("spot_date")
        end_match = end_match.rename(columns={"cum_pts": "end_pts", "cum_rolls": "end_rolls"}).drop_duplicates("period_end")

        tgt_df = tgt_df.merge(spot_match[["spot_date", "start_pts", "start_rolls"]], on="spot_date", how="left")
        tgt_df = tgt_df.merge(end_match[["period_end", "end_pts", "end_rolls"]], on="period_end", how="left")

        tgt_df["Realized Pts"] = tgt_df["end_pts"] - tgt_df["start_pts"]
        tgt_df["N Roll Obs"] = tgt_df["end_rolls"] - tgt_df["start_rolls"]
        tgt_df = tgt_df[tgt_df["N Roll Obs"] > 0].copy()
        if tgt_df.empty:
            return pd.DataFrame(), None

        scale = FXForwardPricer.pip_scale(pair)
        max_tom = roll_df["tom_date"].max()
        expected_rolls = (tgt_df["actual_days"] * (5.0 / 7.0)).clip(lower=1.0)
        coverage = tgt_df["N Roll Obs"] / expected_rolls
        tgt_df["Roll Coverage (%)"] = (coverage * 100.0).clip(upper=150.0).round(1)
        tgt_df["Is Complete"] = (tgt_df["period_end"] <= max_tom) & (coverage >= 0.65)
        tgt_df["Quoted Pts"] = tgt_df["quoted_pts"]
        tgt_df["Quoted Prem (%)"] = (tgt_df["Quoted Pts"] / scale / spot_val) * (360.0 / tgt_df["actual_days"]) * 100.0
        tgt_df["Realized Prem (%)"] = (tgt_df["Realized Pts"] / scale / spot_val) * (360.0 / tgt_df["actual_days"]) * 100.0
        tgt_df["Diff (bps)"] = (tgt_df["Realized Prem (%)"] - tgt_df["Quoted Prem (%)"]).round(4) * 100.0
        tgt_df["Roll Adv (pts)"] = (tgt_df["Quoted Pts"] - tgt_df["Realized Pts"]).round(4)

        out = tgt_df[[
            "Entry Date", "spot_date", "period_end", "actual_days", "N Roll Obs",
            "Roll Coverage (%)", "Is Complete", "Quoted Pts", "Quoted Prem (%)",
            "Realized Pts", "Realized Prem (%)", "Diff (bps)", "Roll Adv (pts)",
        ]].rename(columns={"spot_date": "Spot Date", "period_end": "Maturity Date", "actual_days": "Days"})
        return out.set_index("Entry Date").sort_index(), max_tom.date()

    @staticmethod
    def _supplement_pillar_df_from_fx_forwards(
        conn: Any,
        clean_pair: str,
        start_dt: dt.date,
        end_dt: dt.date,
        scale: float,
        spot_s: pd.Series,
        pillar_wide: pd.DataFrame,
        *,
        data_access: Any = None,
    ) -> tuple[pd.Series, pd.DataFrame]:
        df_fx = pd.DataFrame()
        if data_access is not None and hasattr(data_access, "datasets"):
            try:
                res = data_access.datasets.load(
                    "fx_forwards.history",
                    filters={"pair": clean_pair, "start_date": start_dt},
                    max_age_hours=8760.0,
                )
                raw = getattr(res, "data", None)
                if raw is not None and not raw.empty:
                    df_fx = raw.copy()
                    df_fx["quote_date"] = pd.to_datetime(df_fx["quote_date"])
                    df_fx = df_fx[df_fx["quote_date"].dt.date <= end_dt]
                if df_fx.empty:
                    res_all = data_access.datasets.load(
                        "fx_forwards.history",
                        filters={"pair": clean_pair, "start_date": dt.date(2000, 1, 1)},
                        max_age_hours=8760.0,
                    )
                    raw_all = getattr(res_all, "data", None)
                    if raw_all is not None and not raw_all.empty:
                        df_fx = raw_all.tail(2000).copy()
            except Exception:
                df_fx = pd.DataFrame()
        if df_fx.empty and conn is not None:
            from sqlalchemy import text

            fx_rows = conn.execute(
                text(
                    "SELECT quote_date, tenor, fwd_points, outright FROM fx_forwards "
                    "WHERE pair = :pair AND quote_date BETWEEN :start_dt AND :end_dt ORDER BY quote_date ASC"
                ),
                {"pair": clean_pair, "start_dt": start_dt, "end_dt": end_dt},
            ).fetchall()
            if not fx_rows:
                fx_rows = conn.execute(
                    text("SELECT quote_date, tenor, fwd_points, outright FROM fx_forwards WHERE pair = :pair ORDER BY quote_date DESC LIMIT 2000"),
                    {"pair": clean_pair},
                ).fetchall()
            if fx_rows:
                df_fx = pd.DataFrame(fx_rows, columns=["quote_date", "tenor", "fwd_points", "outright"])
        if df_fx.empty:
            return spot_s, pillar_wide
        df_fx = df_fx[["quote_date", "tenor", "fwd_points", "outright"]].copy()
        df_fx["fwd_points"] = pd.to_numeric(df_fx["fwd_points"], errors="coerce")
        df_fx["outright"] = pd.to_numeric(df_fx["outright"], errors="coerce")
        df_fx = df_fx.dropna(subset=["fwd_points", "outright"])
        if df_fx.empty:
            return spot_s, pillar_wide
        df_fx["quote_date"] = pd.to_datetime(df_fx["quote_date"])
        df_fx["pips"] = df_fx["fwd_points"] * scale
        df_fx["spot_implied"] = df_fx["outright"] - df_fx["fwd_points"]
        fx_wide = df_fx.pivot_table(index="quote_date", columns="tenor", values="pips", aggfunc="last").sort_index()
        if spot_s.empty:
            spot_s = df_fx.groupby("quote_date")["spot_implied"].median().sort_index()
        for t in fx_wide.columns:
            if t not in pillar_wide.columns or len(fx_wide[t].dropna()) > len(pillar_wide[t].dropna()):
                pillar_wide[t] = fx_wide[t]
        return spot_s, pillar_wide.sort_index()

    @staticmethod
    def _extract_series_from_wide(
        wide_dp: pd.DataFrame, spot_sym: str, roll_syms: list[str],
        tenors: tuple[str, ...], pillar_syms: dict[str, list[str]],
    ) -> tuple[pd.Series, pd.Series, pd.DataFrame]:
        spot_s, tn_s, pillar_wide = pd.Series(dtype=float), pd.Series(dtype=float), pd.DataFrame()
        if wide_dp.empty:
            return spot_s, tn_s, pillar_wide
        wide_dp = wide_dp.copy()
        wide_dp.index = pd.to_datetime(wide_dp.index)
        wide_dp = wide_dp.sort_index()
        if spot_sym in wide_dp.columns:
            spot_s = pd.to_numeric(wide_dp[spot_sym], errors="coerce").dropna()
        tn_s = next((pd.to_numeric(wide_dp[r], errors="coerce").dropna() for r in roll_syms if r in wide_dp.columns and not wide_dp[r].dropna().empty), tn_s)
        p_cols: dict[str, pd.Series] = {}
        for t in tenors:
            for c in pillar_syms[t]:
                if c in wide_dp.columns:
                    cand = pd.to_numeric(wide_dp[c], errors="coerce").dropna()
                    if not cand.empty:
                        p_cols[t] = cand
                        break
        if p_cols:
            pillar_wide = pd.DataFrame(p_cols).sort_index()
        return spot_s, tn_s, pillar_wide

    @staticmethod
    def _extract_bfix_cut_maps(
        wide_bfix: pd.DataFrame,
        bfix_cuts_req: tuple[str, ...],
        spot_tkrs: dict[str, str],
        roll_tkrs: dict[str, list[str]],
        pillar_tkrs: dict[str, dict[str, list[str]]],
    ) -> tuple[dict[str, pd.Series], dict[str, pd.Series], dict[str, dict[str, pd.Series]]]:
        """Extract numeric non-empty per-cut series maps from a wide canonical DataFrame."""
        spot_by_cut: dict[str, pd.Series] = {}
        roll_by_cut: dict[str, pd.Series] = {}
        pillar_by_tenor_cut: dict[str, dict[str, pd.Series]] = {t: {} for t in pillar_tkrs}
        if wide_bfix is None or wide_bfix.empty:
            return spot_by_cut, roll_by_cut, pillar_by_tenor_cut

        df = wide_bfix.copy()
        df.index = pd.to_datetime(df.index)
        df = df.sort_index()
        cols = set(df.columns)

        for c in bfix_cuts_req:
            s_sym = spot_tkrs.get(c)
            if s_sym and s_sym in cols:
                s = pd.to_numeric(df[s_sym], errors="coerce").dropna()
                if not s.empty:
                    spot_by_cut[c] = s
            for r_sym in roll_tkrs.get(c, ()):
                if r_sym in cols:
                    s = pd.to_numeric(df[r_sym], errors="coerce").dropna()
                    if not s.empty:
                        roll_by_cut[c] = s
                        break
            for t, t_map in pillar_tkrs.items():
                for p_sym in t_map.get(c, ()):
                    if p_sym in cols:
                        s = pd.to_numeric(df[p_sym], errors="coerce").dropna()
                        if not s.empty:
                            pillar_by_tenor_cut[t][c] = s
                            break
        return spot_by_cut, roll_by_cut, pillar_by_tenor_cut

    @staticmethod
    def _median_dispersion(disp: pd.Series | None) -> float | None:
        if disp is None or disp.empty:
            return None
        clean = pd.to_numeric(disp, errors="coerce").dropna()
        if clean.empty:
            return None
        val = float(clean.median())
        return round(val, 4) if math.isfinite(val) else None

    def _load_generic_pillar_history(
        self,
        dao_obj: Any,
        clean_pair: str,
        prefix: str,
        start_dt: dt.date,
        end_dt: dt.date,
        scale: float,
        roll_u: str,
        tenors: tuple[str, ...],
        *,
        is_ndf: bool,
        allow_ingest: bool,
    ) -> tuple[pd.Series, pd.Series, pd.DataFrame]:
        """Load generic daily close (BGN) spot, roll, and swap-point pillars (excluding NDF '+' outrights)."""
        if is_ndf:
            pillar_syms = {t: [f"{prefix}{t} Curncy"] for t in tenors}
            roll_syms = [f"{prefix}{roll_u} Curncy"] if roll_u else []
        else:
            pillar_syms = {t: [f"{prefix}{t} Curncy", f"{prefix}+{t} Curncy"] for t in tenors}
            roll_syms = [f"{prefix}{roll_u} Curncy", f"{prefix}+{roll_u} Curncy"] if roll_u else []
        spot_sym = f"{clean_pair} Curncy"
        all_syms = sorted({spot_sym, *roll_syms, *(sym for cands in pillar_syms.values() for sym in cands)})
        res = dao_obj.market.ensure_history(
            tuple(all_syms),
            start=start_dt,
            end=end_dt,
            fields=("close_price",),
            allow_ingest=allow_ingest,
            fresh_as_of=end_dt,
        )
        wide_dp = res.data if getattr(res, "data", None) is not None else pd.DataFrame()
        spot_s, tn_s, pillar_wide = self._extract_series_from_wide(wide_dp, spot_sym, roll_syms, tenors, pillar_syms)
        if not {"1W", "1M", "3M"}.issubset(pillar_wide.columns):
            spot_s, pillar_wide = self._supplement_pillar_df_from_fx_forwards(
                None, clean_pair, start_dt, end_dt, scale, spot_s, pillar_wide, data_access=dao_obj
            )
        return spot_s, tn_s, pillar_wide

    def _load_pair_pillar_history(
        self,
        pair: str,
        lookback_days: int = 365,
        roll_tenor: str | None = "TN",
        close_cut: str = "ASIA_CLOSE",
        window_agg: str = "median",
        strict_bfix: bool = False,
        allow_ingest: bool = False,
    ) -> dict[str, Any]:
        """Load historical spot, multi-tenor forward pillars, and optional short-tenor rolls via UnifiedDAO.

        Supports per-hub Bloomberg BFIX active Asia T/N rolling windows (09:00-12:00 local)
        with strict timestamp matching across spot, roll, and forward swap-point pillars.
        """
        from src.data import dao
        from src.data.access.types import DataStatus
        from src.data.fx_bfix_windows import (
            BFIX_FORWARD_TENORS,
            aggregate_bfix_window_series,
            build_bfix_fwd_tickers,
            build_bfix_spot_ticker,
            get_bfix_hub_window,
            is_explicit_bfix_cut,
            resolve_bfix_cuts,
        )
        from src.strategies.fwdscanner import FWD_TICKER_PREFIX
        from src.strategies.turn_detector import _clean_pair_code

        clean_pair = _clean_pair_code(pair)
        cut_mode = str(close_cut if close_cut is not None else "ASIA_CLOSE").strip().upper() or "ASIA_CLOSE"
        roll_u = str(roll_tenor or "").strip().upper()
        agg_mode = str(window_agg or "median").strip().lower()
        if agg_mode not in ("median", "mean", "primary"):
            raise ValueError(f"Unsupported window_agg={window_agg!r}. Expected 'median', 'mean', or 'primary'.")

        try:
            hub = get_bfix_hub_window(clean_pair)
        except KeyError:
            hub = None

        is_generic_mode = cut_mode in ("BGN", "DAILY_CLOSE", "GENERIC")
        if is_generic_mode:
            bfix_cuts_req: tuple[str, ...] = ()
        elif hub is not None:
            bfix_cuts_req = resolve_bfix_cuts(clean_pair, cut_mode)
        elif is_explicit_bfix_cut(cut_mode):
            bfix_cuts_req = (cut_mode,)
        elif cut_mode in ("ASIA_TN_WINDOW", "ASIA_CLOSE"):
            bfix_cuts_req = ()
        else:
            raise ValueError(
                f"Unsupported close_cut={close_cut!r}. Expected 'ASIA_TN_WINDOW', 'ASIA_CLOSE', "
                "'BGN', or a valid Bloomberg BFIX code such as 'T090', 'T100', 'T123'."
            )

        prefix = (
            hub.fwd_prefix
            if hub is not None
            else FWD_TICKER_PREFIX.get(clean_pair, clean_pair[3:6] if len(clean_pair) >= 6 else clean_pair)
        )
        is_ndf = bool(hub.is_ndf) if hub is not None else False
        end_dt = dt.date.today()
        start_dt = end_dt - dt.timedelta(days=max(90, int(lookback_days) + 90))
        scale = FXForwardPricer.pip_scale(clean_pair)
        tenors = BFIX_FORWARD_TENORS

        bundle: dict[str, Any] = {
            "close_cut_source": "daily_close_proxy",
            "asia_close_warning": None,
            "data_status": DataStatus.VALID.value,
            "roll_data_status": DataStatus.VALID.value if roll_u else DataStatus.UNAVAILABLE.value,
            "strict_ok": True,
            "bfix_hub": hub.hub_name if hub is not None else None,
            "local_window": hub.local_window if hub is not None else None,
            "bfix_cuts_requested": tuple(bfix_cuts_req),
            "bfix_cuts_loaded": (),
            "active_cut_used": None,
            "timestamp_matched": False,
            "window_agg": agg_mode,
            "window_dispersion_pts": None,
            "tn_dispersion_pts": None,
            "pillar_dispersion_by_tenor": {},
            "roll_is_onshore_basis": bool(hub.roll_is_onshore_basis) if hub is not None else False,
            "spot_series": pd.Series(dtype=float),
            "tn_series": pd.Series(dtype=float),
            "pillar_df": pd.DataFrame(),
        }

        def _fail_closed(msg: str) -> dict[str, Any]:
            bundle["close_cut_source"] = "unavailable"
            bundle["asia_close_warning"] = msg
            bundle["data_status"] = DataStatus.UNAVAILABLE.value
            bundle["roll_data_status"] = DataStatus.UNAVAILABLE.value
            bundle["strict_ok"] = False
            bundle["timestamp_matched"] = False
            bundle["active_cut_used"] = None
            bundle["spot_series"] = pd.Series(dtype=float)
            bundle["tn_series"] = pd.Series(dtype=float)
            bundle["pillar_df"] = pd.DataFrame()
            return bundle

        # Explicit generic daily-close mode (BGN) or unregistered pair outside BFIX window
        if is_generic_mode or (hub is None and not bfix_cuts_req):
            if strict_bfix and not is_generic_mode:
                return _fail_closed(
                    f"DataStatus.UNAVAILABLE: Pair {clean_pair} has no registered Asia BFIX hub window."
                )
            try:
                spot_s, tn_s, pillar_wide = self._load_generic_pillar_history(
                    dao, clean_pair, prefix, start_dt, end_dt, scale, roll_u, tenors,
                    is_ndf=is_ndf, allow_ingest=allow_ingest,
                )
                bundle["spot_series"] = spot_s
                bundle["tn_series"] = tn_s
                bundle["pillar_df"] = pillar_wide
                bundle["roll_data_status"] = (
                    DataStatus.VALID.value if (roll_u and not tn_s.empty) else DataStatus.UNAVAILABLE.value
                )
                if spot_s.empty and pillar_wide.empty:
                    bundle["data_status"] = DataStatus.UNAVAILABLE.value
            except Exception as exc:
                logger.warning("Failed loading generic pillar history for %s: %s", clean_pair, exc)
                bundle["data_status"] = DataStatus.UNAVAILABLE.value
            bundle["close_cut_source"] = "daily_close_proxy"
            bundle["timestamp_matched"] = False
            bundle["asia_close_warning"] = (
                "Generic daily close proxy (BGN) loaded without explicit Bloomberg BFIX session cut matching."
            )
            return bundle

        if hub is None:
            if strict_bfix:
                return _fail_closed(
                    f"DataStatus.UNAVAILABLE: Pair {clean_pair} has no registered Asia BFIX hub window for cut {cut_mode}."
                )
            try:
                spot_s, tn_s, pillar_wide = self._load_generic_pillar_history(
                    dao, clean_pair, prefix, start_dt, end_dt, scale, roll_u, tenors,
                    is_ndf=is_ndf, allow_ingest=allow_ingest,
                )
                bundle["spot_series"] = spot_s
                bundle["tn_series"] = tn_s
                bundle["pillar_df"] = pillar_wide
                bundle["data_status"] = DataStatus.DEGRADED.value if not spot_s.empty else DataStatus.UNAVAILABLE.value
            except Exception as exc:
                logger.warning("Failed loading fallback pillar history for %s: %s", clean_pair, exc)
                bundle["data_status"] = DataStatus.UNAVAILABLE.value
            bundle["close_cut_source"] = "daily_close_proxy"
            bundle["timestamp_matched"] = False
            bundle["asia_close_warning"] = (
                f"Pair {clean_pair} is outside the registered Asia BFIX hub universe; fell back to generic daily close proxy."
            )
            return bundle

        # ── Bloomberg BFIX Active Asia Window / Explicit Cut Mode ─────────
        if is_explicit_bfix_cut(cut_mode):
            bfix_source_label = "explicit_bfix_cut"
        elif cut_mode == "ASIA_TN_WINDOW":
            bfix_source_label = "explicit_bfix_window"
        else:
            # Backward compatibility for default close_cut="ASIA_CLOSE"
            bfix_source_label = "explicit_asia_close"

        roll_published = bool(roll_u) and (roll_u in hub.available_roll_tenors)
        spot_tkrs = {c: build_bfix_spot_ticker(clean_pair, c) for c in bfix_cuts_req}
        roll_tkrs = (
            {c: build_bfix_fwd_tickers(clean_pair, roll_u, c, include_outright=False) for c in bfix_cuts_req}
            if roll_published
            else {}
        )
        pillar_tkrs = {
            t: {c: build_bfix_fwd_tickers(clean_pair, t, c, include_outright=False) for c in bfix_cuts_req}
            for t in tenors
        }
        bfix_syms = sorted({
            *spot_tkrs.values(),
            *(sym for cands in roll_tkrs.values() for sym in cands),
            *(sym for t_map in pillar_tkrs.values() for cands in t_map.values() for sym in cands),
        })

        wide_bfix = pd.DataFrame()
        try:
            if bfix_syms:
                res_bfix = dao.market.ensure_history(
                    tuple(bfix_syms),
                    start=start_dt,
                    end=end_dt,
                    fields=("close_price",),
                    allow_ingest=allow_ingest,
                    fresh_as_of=end_dt,
                )
                wide_bfix = res_bfix.data if getattr(res_bfix, "data", None) is not None else pd.DataFrame()
        except Exception as exc:
            logger.warning("Failed loading canonical BFIX history for %s (%s): %s", clean_pair, cut_mode, exc)
            if strict_bfix:
                return _fail_closed(f"DataStatus.UNAVAILABLE: BFIX query failed for {clean_pair} ({cut_mode}): {exc}")

        spot_by_cut, roll_by_cut, pillar_by_tenor_cut = self._extract_bfix_cut_maps(
            wide_bfix, bfix_cuts_req, spot_tkrs, roll_tkrs, pillar_tkrs
        )
        present_pillars = [t for t in tenors if pillar_by_tenor_cut.get(t)]
        spot_cuts = set(spot_by_cut)
        roll_cuts = set(roll_by_cut)
        all_bfix_cuts_seen = tuple(
            c for c in bfix_cuts_req
            if c in spot_cuts or c in roll_cuts or any(c in pillar_by_tenor_cut[t] for t in present_pillars)
        )
        warnings_list: list[str] = []

        # Strict check when Bloomberg does not publish requested roll_tenor for this NDF pair
        if roll_u and not roll_published:
            bundle["roll_data_status"] = DataStatus.UNAVAILABLE.value
            msg_unpub = (
                f"Bloomberg publishes no BFIX {roll_u} series for {clean_pair} ({hub.hub_name}); "
                f"roll/turn metrics report UNAVAILABLE."
            )
            if strict_bfix:
                bundle["bfix_cuts_loaded"] = all_bfix_cuts_seen
                return _fail_closed(f"DataStatus.UNAVAILABLE: {msg_unpub}")
            warnings_list.append(msg_unpub)

        # Case 1: Zero BFIX rows loaded for any leg
        if not all_bfix_cuts_seen:
            if strict_bfix:
                return _fail_closed(
                    f"DataStatus.UNAVAILABLE: No canonical BFIX rows found for {clean_pair} across cuts {list(bfix_cuts_req)}."
                )
            try:
                spot_s, tn_s, pillar_wide = self._load_generic_pillar_history(
                    dao, clean_pair, prefix, start_dt, end_dt, scale, roll_u, tenors,
                    is_ndf=is_ndf, allow_ingest=allow_ingest,
                )
                bundle["spot_series"] = spot_s
                bundle["tn_series"] = tn_s
                bundle["pillar_df"] = pillar_wide
                bundle["roll_data_status"] = (
                    DataStatus.VALID.value if (roll_u and not tn_s.empty) else DataStatus.UNAVAILABLE.value
                )
                bundle["data_status"] = (
                    DataStatus.DEGRADED.value if (not spot_s.empty or not pillar_wide.empty) else DataStatus.UNAVAILABLE.value
                )
            except Exception as exc:
                logger.warning("Failed loading generic fallback history for %s: %s", clean_pair, exc)
                bundle["data_status"] = DataStatus.UNAVAILABLE.value
            bundle["close_cut_source"] = "daily_close_proxy"
            bundle["timestamp_matched"] = False
            warnings_list.append(
                f"No canonical BFIX data found for {clean_pair} ({list(bfix_cuts_req)}); "
                "metrics reflect generic daily close proxy (BGN)."
            )
            bundle["asia_close_warning"] = " ".join(warnings_list)
            return bundle

        # Compute exact common BFIX cuts across required legs (with date overlap guard)
        def _cut_has_overlap(c: str, legs: list[pd.Series]) -> bool:
            if len(legs) < 2:
                return True
            idx = legs[0].index
            for s in legs[1:]:
                idx = idx.intersection(s.index)
                if idx.empty:
                    return False
            return True

        need_roll_match = roll_published
        core_present = [t for t in ("1W", "1M", "3M") if t in present_pillars]
        matched_all: list[str] = []
        matched_core: list[str] = []
        if spot_by_cut and present_pillars and (bool(roll_by_cut) or not need_roll_match):
            for c in bfix_cuts_req:
                if c not in spot_cuts:
                    continue
                if need_roll_match and c not in roll_cuts:
                    continue
                base_legs = [spot_by_cut[c]] + ([roll_by_cut[c]] if need_roll_match else [])
                if all(c in pillar_by_tenor_cut[t] for t in present_pillars):
                    if _cut_has_overlap(c, base_legs + [pillar_by_tenor_cut[t][c] for t in (core_present or present_pillars[:1])]):
                        matched_all.append(c)
                if core_present and all(c in pillar_by_tenor_cut[t] for t in core_present):
                    if _cut_has_overlap(c, base_legs + [pillar_by_tenor_cut[t][c] for t in core_present]):
                        matched_core.append(c)
                elif not core_present and any(c in pillar_by_tenor_cut[t] for t in present_pillars):
                    first_t = next(t for t in present_pillars if c in pillar_by_tenor_cut[t])
                    if _cut_has_overlap(c, base_legs + [pillar_by_tenor_cut[first_t][c]]):
                        matched_core.append(c)

        matched_cuts = tuple(matched_all if matched_all else matched_core)
        primary_cut = hub.primary_cut if hub.primary_cut in matched_cuts else (matched_cuts[0] if matched_cuts else hub.primary_cut)

        # Case 2: Strict exact-cut match across all loaded BFIX legs!
        if matched_cuts and (not strict_bfix or (bool(matched_all) or len(core_present) >= 1)):
            spot_s, _, active_cut = aggregate_bfix_window_series(
                {c: spot_by_cut[c] for c in matched_cuts}, window_agg=agg_mode, primary_cut=primary_cut
            )
            tn_s = pd.Series(dtype=float)
            tn_disp_val: float | None = None
            if need_roll_match and roll_by_cut:
                tn_s, tn_disp, _ = aggregate_bfix_window_series(
                    {c: roll_by_cut[c] for c in matched_cuts}, window_agg=agg_mode, primary_cut=primary_cut
                )
                tn_disp_val = self._median_dispersion(tn_disp)
                bundle["roll_data_status"] = DataStatus.VALID.value

            p_cols: dict[str, pd.Series] = {}
            p_disp_map: dict[str, float] = {}
            partial_pillars: list[str] = []
            for t in present_pillars:
                t_matched = {c: pillar_by_tenor_cut[t][c] for c in matched_cuts if c in pillar_by_tenor_cut[t]}
                if not t_matched:
                    continue
                if len(t_matched) < len(matched_cuts):
                    partial_pillars.append(t)
                    if strict_bfix:
                        continue
                ps, p_disp, _ = aggregate_bfix_window_series(
                    t_matched, window_agg=agg_mode, primary_cut=primary_cut
                )
                p_cols[t] = ps
                dv = self._median_dispersion(p_disp)
                if dv is not None:
                    p_disp_map[t] = dv

            pillar_wide = pd.DataFrame(p_cols).sort_index() if p_cols else pd.DataFrame()
            ts_matched = len(partial_pillars) == 0
            if partial_pillars:
                warnings_list.append(
                    f"Partial BFIX cut coverage on {clean_pair} pillar(s) {', '.join(partial_pillars)} "
                    f"relative to matched cuts {list(matched_cuts)}."
                )
            if hub.roll_is_onshore_basis and not tn_s.empty:
                warnings_list.append(
                    f"{clean_pair} BFIX {roll_u} uses onshore {hub.roll_prefix}{roll_u} fixings paired with "
                    f"offshore NDF {hub.fwd_prefix} forward points at matching timestamps {list(matched_cuts)} "
                    "(onshore-offshore basis applies)."
                )
            missing_req_cuts = [c for c in bfix_cuts_req if c not in matched_cuts]
            if missing_req_cuts and len(matched_cuts) < len(bfix_cuts_req):
                warnings_list.append(
                    f"Dropped unmatched/missing BFIX cut(s) {missing_req_cuts} for {clean_pair} to preserve "
                    f"strict timestamp matching across {list(matched_cuts)}."
                )

            default_p_disp = p_disp_map.get("1M") if "1M" in p_disp_map else (next(iter(p_disp_map.values()), None))
            bundle["spot_series"] = spot_s
            bundle["tn_series"] = tn_s
            bundle["pillar_df"] = pillar_wide
            bundle["bfix_cuts_loaded"] = matched_cuts
            bundle["active_cut_used"] = active_cut
            bundle["timestamp_matched"] = ts_matched
            bundle["close_cut_source"] = bfix_source_label
            bundle["tn_dispersion_pts"] = tn_disp_val
            bundle["pillar_dispersion_by_tenor"] = p_disp_map
            bundle["window_dispersion_pts"] = tn_disp_val if tn_disp_val is not None else default_p_disp
            if roll_u and not roll_published:
                bundle["data_status"] = DataStatus.DEGRADED.value
            elif not ts_matched:
                bundle["data_status"] = DataStatus.DEGRADED.value
            else:
                bundle["data_status"] = DataStatus.VALID.value
            bundle["asia_close_warning"] = " ".join(warnings_list) if warnings_list else None
            return bundle

        # Case 3: Missing BFIX leg or mismatched cuts across spot / roll / pillars
        missing_legs: list[str] = []
        if not spot_by_cut:
            missing_legs.append("spot")
        if need_roll_match and not roll_by_cut:
            missing_legs.append(f"roll({roll_u})")
        if not present_pillars:
            missing_legs.append("forward_pillars")
        mismatch_detail = (
            f"BFIX timestamp mismatch for {clean_pair} ({cut_mode}): "
            f"spot_cuts={sorted(spot_cuts)}, roll_cuts={sorted(roll_cuts)}, "
            f"pillar_cuts={ {t: sorted(pillar_by_tenor_cut[t]) for t in present_pillars[:4]} }"
            + (f", missing={missing_legs}" if missing_legs else "")
            + "."
        )
        if strict_bfix:
            bundle["bfix_cuts_loaded"] = all_bfix_cuts_seen
            return _fail_closed(f"DataStatus.UNAVAILABLE: {mismatch_detail}")

        # Non-strict degraded blending: keep available BFIX legs, supplement missing legs from generic BGN,
        # and ALWAYS set timestamp_matched=False + explicit warning.
        warnings_list.append(mismatch_detail)
        spot_s = pd.Series(dtype=float)
        tn_s = pd.Series(dtype=float)
        tn_disp_val = None
        p_cols = {}
        p_disp_map = {}

        if spot_by_cut:
            spot_s, _, _ = aggregate_bfix_window_series(spot_by_cut, window_agg=agg_mode, primary_cut=hub.primary_cut)
        if roll_by_cut:
            tn_s, tn_disp, _ = aggregate_bfix_window_series(roll_by_cut, window_agg=agg_mode, primary_cut=hub.primary_cut)
            tn_disp_val = self._median_dispersion(tn_disp)
            bundle["roll_data_status"] = DataStatus.VALID.value
        for t in present_pillars:
            ps, p_disp, _ = aggregate_bfix_window_series(
                pillar_by_tenor_cut[t], window_agg=agg_mode, primary_cut=hub.primary_cut
            )
            p_cols[t] = ps
            dv = self._median_dispersion(p_disp)
            if dv is not None:
                p_disp_map[t] = dv
        pillar_wide = pd.DataFrame(p_cols).sort_index() if p_cols else pd.DataFrame()

        fallback_legs: list[str] = []
        if spot_s.empty or (need_roll_match and tn_s.empty) or not {"1W", "1M", "3M"}.issubset(pillar_wide.columns):
            try:
                g_spot, g_tn, g_pillars = self._load_generic_pillar_history(
                    dao, clean_pair, prefix, start_dt, end_dt, scale,
                    roll_u if need_roll_match else "", tenors,
                    is_ndf=is_ndf, allow_ingest=allow_ingest,
                )
                if spot_s.empty and not g_spot.empty:
                    spot_s = g_spot
                    fallback_legs.append("spot")
                if need_roll_match and tn_s.empty and not g_tn.empty:
                    tn_s = g_tn
                    fallback_legs.append(f"roll({roll_u})")
                    bundle["roll_data_status"] = DataStatus.DEGRADED.value
                for t in g_pillars.columns:
                    if t not in pillar_wide.columns:
                        pillar_wide[t] = g_pillars[t]
                        fallback_legs.append(f"pillar({t})")
                if not pillar_wide.empty:
                    pillar_wide = pillar_wide.sort_index()
            except Exception as exc:
                logger.warning("Generic supplement failed for %s: %s", clean_pair, exc)

        if fallback_legs:
            warnings_list.append(
                f"Supplemented missing BFIX leg(s) [{', '.join(fallback_legs)}] from generic daily close proxy (BGN); "
                "timestamps are NOT matched (timestamp_matched=False)."
            )
        if need_roll_match and tn_s.empty:
            bundle["roll_data_status"] = DataStatus.UNAVAILABLE.value

        default_p_disp = p_disp_map.get("1M") if "1M" in p_disp_map else (next(iter(p_disp_map.values()), None))
        bundle["spot_series"] = spot_s
        bundle["tn_series"] = tn_s
        bundle["pillar_df"] = pillar_wide
        bundle["bfix_cuts_loaded"] = all_bfix_cuts_seen
        bundle["active_cut_used"] = None
        bundle["timestamp_matched"] = False
        bundle["close_cut_source"] = bfix_source_label if all_bfix_cuts_seen else "daily_close_proxy"
        bundle["tn_dispersion_pts"] = tn_disp_val
        bundle["pillar_dispersion_by_tenor"] = p_disp_map
        bundle["window_dispersion_pts"] = tn_disp_val if tn_disp_val is not None else default_p_disp
        bundle["data_status"] = (
            DataStatus.DEGRADED.value if (not spot_s.empty or not pillar_wide.empty) else DataStatus.UNAVAILABLE.value
        )
        bundle["asia_close_warning"] = " ".join(warnings_list)
        return bundle

    def evaluate_asia_close_realized_points(
        self,
        pair: str,
        lookback_days: int = 365,
        target_tenor: str = "1M",
        roll_tenor: str | None = "TN",
        close_cut: str = "ASIA_CLOSE",
        asia_close_tn_series: pd.Series | None = None,
        asia_close_pillar_df: pd.DataFrame | None = None,
        spot_series: pd.Series | None = None,
        turn_profile: str | None = None,
        window_agg: str = "median",
        strict_bfix: bool = False,
    ) -> dict[str, Any]:
        """
        Evaluate turn-adjusted FX forward curves against realized points for Asian currencies:
          1. Out-of-sample turn-jump prediction accuracy vs. realized TN/ON/SN excess turn points.
          2. Full-window realized rolled short-tenor points vs. quoted outright tenor points.
          3. Leave-one-tenor-out mid-tenor curve interpolation error (turn-adjusted vs naive linear).
        """
        from src.data.access.types import DataStatus
        from src.pricing.turn_predictor import TurnPredictor
        from src.strategies.turn_detector import (
            _clean_pair_code,
            get_standard_pillar_dates,
            get_turns_in_interval,
        )

        clean_pair = _clean_pair_code(pair)
        has_all_explicit = (
            spot_series is not None
            and asia_close_tn_series is not None
            and asia_close_pillar_df is not None
        )
        has_explicit_caller = asia_close_tn_series is not None or asia_close_pillar_df is not None

        if has_all_explicit:
            db_bundle: dict[str, Any] = {
                "close_cut_source": "explicit_asia_close",
                "asia_close_warning": None,
                "data_status": DataStatus.VALID.value,
                "roll_data_status": DataStatus.VALID.value,
                "strict_ok": True,
                "bfix_hub": None,
                "local_window": None,
                "bfix_cuts_requested": (),
                "bfix_cuts_loaded": (),
                "active_cut_used": None,
                "timestamp_matched": True,
                "window_agg": str(window_agg or "median").strip().lower(),
                "window_dispersion_pts": None,
                "tn_dispersion_pts": None,
                "pillar_dispersion_by_tenor": {},
                "roll_is_onshore_basis": False,
                "spot_series": spot_series,
                "tn_series": asia_close_tn_series,
                "pillar_df": asia_close_pillar_df,
            }
        else:
            db_bundle = self._load_pair_pillar_history(
                clean_pair,
                lookback_days=lookback_days,
                roll_tenor=roll_tenor,
                close_cut=close_cut,
                window_agg=window_agg,
                strict_bfix=strict_bfix and not has_explicit_caller,
            )

        close_cut_source = "explicit_asia_close" if has_explicit_caller else db_bundle["close_cut_source"]
        asia_close_warning = None if has_explicit_caller else db_bundle["asia_close_warning"]
        timestamp_matched = True if has_explicit_caller else bool(db_bundle["timestamp_matched"])
        data_status = DataStatus.VALID.value if has_explicit_caller else str(db_bundle["data_status"])
        roll_data_status = DataStatus.VALID.value if (asia_close_tn_series is not None and not asia_close_tn_series.dropna().empty) else str(db_bundle["roll_data_status"])

        pillar_disp_map: dict[str, float] = dict(db_bundle.get("pillar_dispersion_by_tenor") or {})
        tn_disp_pts = None if has_explicit_caller else db_bundle.get("tn_dispersion_pts")
        target_disp_pts = (
            None
            if has_explicit_caller
            else pillar_disp_map.get(str(target_tenor).upper(), db_bundle.get("window_dispersion_pts"))
        )
        window_dispersion_pts = (
            None
            if has_explicit_caller
            else (tn_disp_pts if tn_disp_pts is not None else target_disp_pts)
        )

        def _unavailable_result(reason: str) -> dict[str, Any]:
            return {
                "success": False,
                "msg": reason,
                "data_status": DataStatus.UNAVAILABLE.value,
                "roll_data_status": DataStatus.UNAVAILABLE.value,
                "pair": clean_pair,
                "close_cut": close_cut,
                "close_cut_source": "unavailable",
                "asia_close_warning": reason,
                "bfix_hub": db_bundle.get("bfix_hub"),
                "local_window": db_bundle.get("local_window"),
                "bfix_cuts_requested": tuple(db_bundle.get("bfix_cuts_requested") or ()),
                "bfix_cuts_loaded": tuple(db_bundle.get("bfix_cuts_loaded") or ()),
                "active_cut_used": None,
                "timestamp_matched": False,
                "window_agg": db_bundle.get("window_agg", window_agg),
                "window_dispersion_pts": None,
                "tn_dispersion_pts": None,
                "target_dispersion_pts": None,
                "roll_is_onshore_basis": bool(db_bundle.get("roll_is_onshore_basis", False)),
                "spot": None,
                "pip_scale": FXForwardPricer.pip_scale(clean_pair),
                "turn_eval_df": pd.DataFrame(),
                "turn_mae_pts": None,
                "turn_mae_bps": None,
                "turn_hit_rate": None,
                "n_turn_analogs_evaluated": 0,
                "roll_eval_df": pd.DataFrame(),
                "roll_summary": {
                    "n_complete_windows": 0,
                    "last_roll_date": None,
                    "mae_pts": None,
                    "mean_diff_bps": None,
                    "mean_roll_adv_pts": None,
                    "turn_window_mae_pts": None,
                    "non_turn_window_mae_pts": None,
                },
                "curve_eval_df": pd.DataFrame(),
                "curve_summary": {
                    "bracket": None,
                    "n_obs": 0,
                    "n_turn_windows": 0,
                    "turn_adj_mae_pts": None,
                    "naive_mae_pts": None,
                    "turn_window_turn_adj_mae_pts": None,
                    "turn_window_naive_mae_pts": None,
                    "improvement_pts": None,
                },
            }

        if strict_bfix and not has_explicit_caller and not db_bundle.get("strict_ok", True):
            return _unavailable_result(
                asia_close_warning
                or f"DataStatus.UNAVAILABLE: Strict BFIX matching failed for {clean_pair} ({close_cut})."
            )

        spot_s = spot_series if spot_series is not None else db_bundle["spot_series"]
        tn_s = asia_close_tn_series if asia_close_tn_series is not None else db_bundle["tn_series"]
        pillar_df = asia_close_pillar_df if asia_close_pillar_df is not None else db_bundle["pillar_df"]

        spot_clean = (
            pd.to_numeric(spot_s, errors="coerce").dropna()
            if spot_s is not None
            else pd.Series(dtype=float)
        )
        spot_clean = spot_clean[spot_clean.map(math.isfinite) & (spot_clean > 0.0)]
        if spot_clean.empty:
            return _unavailable_result(
                f"DataStatus.UNAVAILABLE: No valid positive spot price series for {clean_pair} "
                f"(close_cut={close_cut}); fail-closed instead of substituting 1.0."
            )
        latest_spot = float(spot_clean.iloc[-1])

        # ── Metric 1: Out-of-sample Turn-Jump Attribution ───────────────
        turn_eval_rows: list[dict[str, Any]] = []
        turn_mae_pts = None
        turn_mae_bps = None
        turn_hit_rate = None

        if tn_s is not None and not tn_s.dropna().empty:
            ref_end = pd.to_datetime(tn_s.index).max().date() + dt.timedelta(days=5)
            all_analogs = TurnPredictor.measure_historical_turns(
                pair=clean_pair,
                hist_tn=tn_s,
                hist_spot=spot_s,
                lookback_years=max(2, int(lookback_days / 365) + 1),
                ref_date=ref_end,
            )
            all_analogs_sorted = sorted(all_analogs, key=lambda x: x["turn_start"])
            for idx_a, analog in enumerate(all_analogs_sorted):
                prior_analogs = [
                    a for a in all_analogs_sorted[:idx_a]
                    if a["turn_start"] < analog["turn_start"]
                ]
                pred = TurnPredictor.predict_turn(
                    pair=clean_pair,
                    turn=analog,
                    spot=float(analog.get("spot") or latest_spot),
                    historical_turns=prior_analogs,
                    ref_date=analog["turn_start"],
                )
                pred_pts = float(pred["jump_points"])
                real_pts = float(analog["jump_points"])
                pred_bps = float(pred["jump_rate_bps"])
                real_bps = float(analog["jump_rate_bps"])
                same_dir = (pred_bps == 0 and real_bps == 0) or (pred_bps * real_bps > 0)
                turn_eval_rows.append({
                    "turn_date": analog["turn_date"],
                    "turn_start": analog["turn_start"],
                    "turn_type": analog["turn_type"],
                    "signature": analog["signature"],
                    "pred_source": pred["source"],
                    "prior_obs": pred["n_obs"],
                    "predicted_pts": round(pred_pts, 4),
                    "realized_pts": round(real_pts, 4),
                    "error_pts": round(pred_pts - real_pts, 4),
                    "abs_error_pts": round(abs(pred_pts - real_pts), 4),
                    "predicted_bps": round(pred_bps, 2),
                    "realized_bps": round(real_bps, 2),
                    "error_bps": round(pred_bps - real_bps, 2),
                    "abs_error_bps": round(abs(pred_bps - real_bps), 2),
                    "direction_hit": bool(same_dir),
                })
            if turn_eval_rows:
                df_te = pd.DataFrame(turn_eval_rows)
                turn_mae_pts = round(float(df_te["abs_error_pts"].mean()), 4)
                turn_mae_bps = round(float(df_te["abs_error_bps"].mean()), 2)
                turn_hit_rate = round(float(df_te["direction_hit"].mean() * 100.0), 1)
        turn_eval_df = pd.DataFrame(turn_eval_rows)

        # ── Metric 2: Realized Roll Windows vs Quoted Outright ──────────
        roll_df = pd.DataFrame()
        last_roll_date = None
        if tn_s is not None and not tn_s.dropna().empty and not pillar_df.empty and target_tenor in pillar_df.columns:
            roll_df, last_roll_date = self._compute_realized_roll_windows(
                pair=clean_pair,
                target_series=pillar_df[target_tenor],
                roll_series=tn_s,
                spot_val=latest_spot,
                target_tenor=target_tenor,
            )
            if not roll_df.empty:
                roll_df = roll_df[roll_df["Is Complete"]].copy()
                if not roll_df.empty:
                    roll_df["straddles_turn"] = [
                        bool(get_turns_in_interval(pd.Timestamp(sd).date(), pd.Timestamp(md).date(), pair=clean_pair, turn_profile=turn_profile))
                        for sd, md in zip(roll_df["Spot Date"], roll_df["Maturity Date"])
                    ]

        roll_summary: dict[str, Any] = {
            "n_complete_windows": int(len(roll_df)),
            "last_roll_date": str(last_roll_date) if last_roll_date else None,
            "mae_pts": None,
            "mean_diff_bps": None,
            "mean_roll_adv_pts": None,
            "turn_window_mae_pts": None,
            "non_turn_window_mae_pts": None,
        }
        if not roll_df.empty:
            roll_summary["mae_pts"] = round(float((roll_df["Quoted Pts"] - roll_df["Realized Pts"]).abs().mean()), 4)
            roll_summary["mean_diff_bps"] = round(float(roll_df["Diff (bps)"].mean()), 2)
            roll_summary["mean_roll_adv_pts"] = round(float(roll_df["Roll Adv (pts)"].mean()), 4)
            turn_sub = roll_df[roll_df["straddles_turn"]]
            nonturn_sub = roll_df[~roll_df["straddles_turn"]]
            if not turn_sub.empty:
                roll_summary["turn_window_mae_pts"] = round(
                    float((turn_sub["Quoted Pts"] - turn_sub["Realized Pts"]).abs().mean()), 4
                )
            if not nonturn_sub.empty:
                roll_summary["non_turn_window_mae_pts"] = round(
                    float((nonturn_sub["Quoted Pts"] - nonturn_sub["Realized Pts"]).abs().mean()), 4
                )

        # ── Metric 3: Leave-One-Tenor-Out Curve Evaluation ──────────────
        curve_rows: list[dict[str, Any]] = []
        triple = None
        for cand_triple in (("1W", "1M", "3M"), ("1M", "2M", "3M"), ("1M", "3M", "6M"), ("3M", "6M", "12M")):
            if all(t in pillar_df.columns for t in cand_triple):
                sub = pillar_df[list(cand_triple)].dropna()
                if not sub.empty:
                    triple = cand_triple
                    break

        if triple is not None:
            t_near, t_mid, t_far = triple
            sub_df = pillar_df[[t_near, t_mid, t_far]].dropna().sort_index()
            if len(sub_df) > 260:
                sub_df = sub_df.tail(260)

            prior_analog_pool: list[dict[str, Any]] = []
            if tn_s is not None and not tn_s.dropna().empty:
                prior_analog_pool = sorted(
                    TurnPredictor.measure_historical_turns(
                        pair=clean_pair,
                        hist_tn=tn_s,
                        hist_spot=spot_s,
                        lookback_years=max(2, int(lookback_days / 365) + 1),
                    ),
                    key=lambda x: x["turn_start"],
                )

            for ts, row in sub_df.iterrows():
                t_dt = pd.Timestamp(ts).date()
                p_dates = get_standard_pillar_dates(t_dt, clean_pair, tenors=[t_near, t_mid, t_far])
                d_near, d_mid, d_far = p_dates[t_near], p_dates[t_mid], p_dates[t_far]
                if not (d_near < d_mid < d_far):
                    continue

                obs_spot = latest_spot
                if spot_s is not None and not spot_s.empty:
                    if ts in spot_s.index and pd.notna(spot_s.loc[ts]):
                        obs_spot = float(spot_s.loc[ts])
                    else:
                        prior_s = spot_s.loc[:ts].dropna()
                        if not prior_s.empty:
                            obs_spot = float(prior_s.iloc[-1])

                strictly_prior = [a for a in prior_analog_pool if a["turn_start"] < t_dt]
                raw_turns_in = get_turns_in_interval(
                    d_near, d_far, pair=clean_pair, turn_profile=turn_profile
                )
                turns_in = [
                    TurnPredictor.predict_turn(
                        pair=clean_pair,
                        turn=tr,
                        spot=obs_spot,
                        historical_turns=strictly_prior,
                        ref_date=t_dt,
                    )
                    for tr in raw_turns_in
                ]

                interp = FXForwardPricer.interpolate_broken_date_points(
                    broken_date=d_mid,
                    near_pillar_date=d_near,
                    far_pillar_date=d_far,
                    near_points=float(row[t_near]),
                    far_points=float(row[t_far]),
                    spot=obs_spot,
                    pair=clean_pair,
                    turns=turns_in,
                )
                actual_mid = float(row[t_mid])
                turn_pred = float(interp["broken_points"])
                naive_pred = float(interp["naive_points"])
                curve_rows.append({
                    "trade_date": t_dt,
                    "bracket": f"{t_near}/{t_mid}/{t_far}",
                    "actual_mid_pts": round(actual_mid, 4),
                    "turn_adj_pts": round(turn_pred, 4),
                    "naive_pts": round(naive_pred, 4),
                    "turn_abs_err": round(abs(turn_pred - actual_mid), 4),
                    "naive_abs_err": round(abs(naive_pred - actual_mid), 4),
                    "turns_straddling": len(interp.get("turns_straddling", [])),
                })

        curve_eval_df = pd.DataFrame(curve_rows)
        curve_summary: dict[str, Any] = {
            "bracket": f"{triple[0]}/{triple[1]}/{triple[2]}" if triple else None,
            "n_obs": int(len(curve_eval_df)),
            "n_turn_windows": int((curve_eval_df["turns_straddling"] > 0).sum()) if not curve_eval_df.empty else 0,
            "turn_adj_mae_pts": None,
            "naive_mae_pts": None,
            "turn_window_turn_adj_mae_pts": None,
            "turn_window_naive_mae_pts": None,
            "improvement_pts": None,
        }
        if not curve_eval_df.empty:
            t_mae = float(curve_eval_df["turn_abs_err"].mean())
            n_mae = float(curve_eval_df["naive_abs_err"].mean())
            curve_summary["turn_adj_mae_pts"] = round(t_mae, 4)
            curve_summary["naive_mae_pts"] = round(n_mae, 4)
            curve_summary["improvement_pts"] = round(n_mae - t_mae, 4)
            t_only = curve_eval_df[curve_eval_df["turns_straddling"] > 0]
            if not t_only.empty:
                curve_summary["turn_window_turn_adj_mae_pts"] = round(float(t_only["turn_abs_err"].mean()), 4)
                curve_summary["turn_window_naive_mae_pts"] = round(float(t_only["naive_abs_err"].mean()), 4)

        return {
            "success": True,
            "data_status": data_status,
            "roll_data_status": roll_data_status,
            "pair": clean_pair,
            "close_cut": close_cut,
            "close_cut_source": close_cut_source,
            "asia_close_warning": asia_close_warning,
            "bfix_hub": db_bundle.get("bfix_hub"),
            "local_window": db_bundle.get("local_window"),
            "bfix_cuts_requested": tuple(db_bundle.get("bfix_cuts_requested") or ()),
            "bfix_cuts_loaded": tuple(db_bundle.get("bfix_cuts_loaded") or ()),
            "active_cut_used": db_bundle.get("active_cut_used"),
            "timestamp_matched": timestamp_matched,
            "window_agg": db_bundle.get("window_agg", window_agg),
            "window_dispersion_pts": window_dispersion_pts,
            "tn_dispersion_pts": tn_disp_pts,
            "target_dispersion_pts": target_disp_pts,
            "roll_is_onshore_basis": bool(db_bundle.get("roll_is_onshore_basis", False)),
            "spot": latest_spot,
            "pip_scale": FXForwardPricer.pip_scale(clean_pair),
            "turn_eval_df": turn_eval_df,
            "turn_mae_pts": turn_mae_pts,
            "turn_mae_bps": turn_mae_bps,
            "turn_hit_rate": turn_hit_rate,
            "n_turn_analogs_evaluated": len(turn_eval_df),
            "roll_eval_df": roll_df,
            "roll_summary": roll_summary,
            "curve_eval_df": curve_eval_df,
            "curve_summary": curve_summary,
        }

    def evaluate_asia_close_panel(
        self,
        pairs: list[str] | tuple[str, ...] | None = None,
        lookback_days: int = 365,
        target_tenor: str = "1M",
        roll_tenor: str | None = "TN",
        turn_profile: str | None = None,
        close_cut: str = "ASIA_CLOSE",
        window_agg: str = "median",
        strict_bfix: bool = False,
    ) -> pd.DataFrame:
        """Run Asia-close or active BFIX T/N rolling-window evaluation across Asian FX pairs."""
        from src.data.fx_bfix_windows import ASIA_BFIX_UNIVERSE, is_explicit_bfix_cut

        cut_u = str(close_cut if close_cut is not None else "ASIA_CLOSE").strip().upper()
        if pairs is not None:
            target_pairs = list(pairs)
        elif cut_u == "ASIA_TN_WINDOW" or is_explicit_bfix_cut(cut_u):
            target_pairs = list(ASIA_BFIX_UNIVERSE)
        else:
            target_pairs = list(self._DEFAULT_ASIA_PAIRS)

        summary_rows: list[dict[str, Any]] = []
        for pair in target_pairs:
            res = self.evaluate_asia_close_realized_points(
                pair=pair,
                lookback_days=lookback_days,
                target_tenor=target_tenor,
                roll_tenor=roll_tenor,
                close_cut=close_cut,
                turn_profile=turn_profile,
                window_agg=window_agg,
                strict_bfix=strict_bfix,
            )
            cs = res.get("curve_summary", {})
            rs = res.get("roll_summary", {})
            spot_val = res.get("spot")
            summary_rows.append({
                "Pair": res["pair"],
                "Hub": res.get("bfix_hub"),
                "Local Window": res.get("local_window"),
                "Spot": round(float(spot_val), 4) if spot_val is not None else None,
                "Pip Scale": res["pip_scale"],
                "Cut Source": res["close_cut_source"],
                "Active Cut": res.get("active_cut_used"),
                "Cuts Loaded": len(res.get("bfix_cuts_loaded") or ()),
                "Timestamp Matched": bool(res.get("timestamp_matched", False)),
                "Window Disp (pts)": res.get("window_dispersion_pts"),
                "Data Status": res.get("data_status"),
                "Turn Analogs": res["n_turn_analogs_evaluated"],
                "Turn MAE (pts)": res["turn_mae_pts"],
                "Turn MAE (bps)": res["turn_mae_bps"],
                "Turn Hit (%)": res["turn_hit_rate"],
                "Roll Windows": rs.get("n_complete_windows", 0),
                "Roll Mean Diff (bps)": rs.get("mean_diff_bps"),
                "Curve Bracket": cs.get("bracket"),
                "Curve Obs": cs.get("n_obs", 0),
                "Turn-Window Obs": cs.get("n_turn_windows", 0),
                "Turn-Adj MAE (pts)": cs.get("turn_adj_mae_pts"),
                "Naive MAE (pts)": cs.get("naive_mae_pts"),
                "TurnWin Turn MAE": cs.get("turn_window_turn_adj_mae_pts"),
                "TurnWin Naive MAE": cs.get("turn_window_naive_mae_pts"),
                "Improvement (pts)": cs.get("improvement_pts"),
            })
        return pd.DataFrame(summary_rows)

    def get_turn_validity_and_evolution(
        self,
        pair: str,
        signature: str | None = None,
        turn_date: dt.date | str | None = None,
        lookback_years: int = 5,
        turn_profile: str | None = "core",
        bfix_cut: str | None = None,
        use_asia_tn_window: bool = False,
        window_agg: str = "median",
        strict_bfix: bool = False,
        strip_minor_turns: bool = False,
    ) -> dict[str, Any]:
        """
        Compute historical special-vs-neighboring-date turn validity statistics and
        1M -> 1W -> daily -> S/N -> T/N -> O/N countdown evolution with Plotly charts.
        """
        from src.data.fx_bfix_windows import resolve_ui_bfix_cut
        from src.pricing.turn_predictor import TurnPredictor

        eff_cut, eff_win_flag = resolve_ui_bfix_cut(pair, bfix_cut)
        eff_win = bool(use_asia_tn_window or eff_win_flag)
        bfix_kw: dict[str, Any] = {}
        if eff_cut is not None or eff_win or strict_bfix or str(window_agg).lower() != "median":
            bfix_kw = {
                "bfix_cut": eff_cut,
                "use_asia_tn_window": eff_win,
                "window_agg": window_agg,
                "strict_bfix": strict_bfix,
            }

        val_res = TurnPredictor.validate_historical_turns(
            pair=pair,
            lookback_years=lookback_years,
            turn_profile=turn_profile,
            **bfix_kw,
        )
        evo_res = TurnPredictor.track_turn_evolution(
            pair=pair,
            signature=signature,
            turn_date=turn_date,
            lookback_years=lookback_years,
            turn_profile=turn_profile,
            strip_minor_turns=strip_minor_turns,
            **bfix_kw,
        )
        disc_res = TurnPredictor.discover_empirical_turns(
            pair=pair,
            lookback_years=lookback_years,
            **bfix_kw,
        )
        prov_summary = self._summarize_turn_bfix_provenance(
            val_res["pair"],
            raw_prov=val_res.get("bfix_provenance") or evo_res.get("bfix_provenance") or disc_res.get("bfix_provenance"),
            requested_cut=eff_cut,
            use_asia_tn_window=eff_win,
            window_agg=window_agg,
        )

        clean_pair = val_res["pair"]
        tn_val_df = val_res["tn_validity_df"]
        tenor_val_df = val_res["tenor_validity_df"]
        daily_evo_df = evo_res["daily_evolution_df"]
        checkpoints_df = evo_res["checkpoints_df"]
        sig_evo_df = evo_res["signature_evolution_df"]

        # Figure 1: Empirical Turn Validity by Signature
        fig_validity = go.Figure()
        plot_df = tn_val_df if not tn_val_df.empty else tenor_val_df
        if not plot_df.empty:
            status_color = {
                "VALID_SIGNIFICANT": "#00c853",
                "DIRECTIONAL": "#ffa000",
                "WEAK_OR_NOISE": "#78909c",
            }
            colors = [status_color.get(str(s), "#78909c") for s in plot_df["validity_status"]]
            x_labels = (
                [f"{r['signature']} (N={r['n_obs']})" for _, r in plot_df.iterrows()]
                if "horizon" not in plot_df.columns
                else [f"{r['horizon']}:{r['signature']} (N={r['n_obs']})" for _, r in plot_df.iterrows()]
            )
            fig_validity.add_trace(
                go.Bar(
                    x=x_labels,
                    y=plot_df["median_bps"],
                    marker_color=colors,
                    text=[
                        f"{float(r['median_bps']):+.1f}bps (t={float(r['t_stat']):+.1f}, z={float(r['median_event_z']):+.1f})"
                        for _, r in plot_df.iterrows()
                    ],
                    textposition="outside",
                )
            )
        fig_validity.update_layout(
            title=f"{clean_pair} Empirical Turn Validity (Special Date vs. Neighboring Baseline)",
            xaxis_title="Turn Signature",
            yaxis_title="Median Excess Jump (bps)",
            height=360,
            template="plotly_white",
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
        )
        fig_validity.add_hline(y=0, line_dash="dot", line_color="grey")

        # Figure 2: Countdown Evolution (1M -> 1W -> Daily -> S/N -> Realized T/N) in pts (primary) & bps (secondary)
        fig_evolution = make_subplots(specs=[[{"secondary_y": True}]])
        if not sig_evo_df.empty:
            plot_sig = signature
            if not plot_sig:
                # Choose most informative structural signature in data
                for pref in ("Year-End", "CN-Golden-Week", "Lunar-New-Year", "JP-Fiscal-Half-Year", "Quarter-End-Q3"):
                    if pref in set(sig_evo_df["signature"]):
                        plot_sig = pref
                        break
                if not plot_sig:
                    plot_sig = str(sig_evo_df["signature"].iloc[0])

            sub_sig = sig_evo_df[sig_evo_df["signature"] == plot_sig].sort_values("bdays_to_turn")
            act_sub = sub_sig[sub_sig["median_active_bps"].notna()] if "median_active_bps" in sub_sig.columns else pd.DataFrame()
            m1_sub = sub_sig[sub_sig["median_1m_pts"].notna()] if "median_1m_pts" in sub_sig.columns else pd.DataFrame()
            w1_sub = sub_sig[sub_sig["median_1w_pts"].notna()] if "median_1w_pts" in sub_sig.columns else pd.DataFrame()
            sn_sub = sub_sig[sub_sig["median_sn_pts"].notna()] if "median_sn_pts" in sub_sig.columns else pd.DataFrame()
            tn_sub = sub_sig[sub_sig["median_tn_pts"].notna()] if "median_tn_pts" in sub_sig.columns else pd.DataFrame()

            if not m1_sub.empty:
                fig_evolution.add_trace(
                    go.Scatter(
                        x=m1_sub["bdays_to_turn"],
                        y=m1_sub["median_1m_pts"],
                        mode="lines+markers",
                        name="1M Implied Turn (pts)",
                        line=dict(color="#00d2ff", width=2.2),
                    ),
                    secondary_y=False,
                )
            if not w1_sub.empty:
                fig_evolution.add_trace(
                    go.Scatter(
                        x=w1_sub["bdays_to_turn"],
                        y=w1_sub["median_1w_pts"],
                        mode="lines+markers",
                        name="1W Implied Turn (pts)",
                        line=dict(color="#ffa000", width=2.5),
                    ),
                    secondary_y=False,
                )
            if not sn_sub.empty:
                fig_evolution.add_trace(
                    go.Scatter(
                        x=sn_sub["bdays_to_turn"],
                        y=sn_sub["median_sn_pts"],
                        mode="markers",
                        name="Realized S/N Turn (pts)",
                        marker=dict(color="#ab47bc", size=10, symbol="triangle-up"),
                    ),
                    secondary_y=False,
                )
            if not tn_sub.empty:
                fig_evolution.add_trace(
                    go.Scatter(
                        x=tn_sub["bdays_to_turn"],
                        y=tn_sub["median_tn_pts"],
                        mode="markers",
                        name="Realized T/N Turn (pts)",
                        marker=dict(color="#ff1744", size=11, symbol="diamond"),
                    ),
                    secondary_y=False,
                )
            if not act_sub.empty:
                fig_evolution.add_trace(
                    go.Scatter(
                        x=act_sub["bdays_to_turn"],
                        y=act_sub["median_active_bps"],
                        mode="lines",
                        name="Active Turn Rate (bps ann.)",
                        line=dict(color="#78909c", width=1.6, dash="dash"),
                    ),
                    secondary_y=True,
                )

            fig_evolution.update_layout(
                title=f"{clean_pair} {plot_sig} Pricing Evolution (1M → 1W → S/N → T/N)",
                xaxis_title="Business Days to T/N Crossing (0 = Cash Turn Date)",
                height=380,
                template="plotly_white",
                paper_bgcolor="rgba(0,0,0,0)",
                plot_bgcolor="rgba(0,0,0,0)",
                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
            )
            fig_evolution.update_yaxes(title_text="Turn Price (pips / pts)", secondary_y=False)
            fig_evolution.update_yaxes(title_text="Annualized Turn Rate (bps over accrual_days)", secondary_y=True, showgrid=False)
            fig_evolution.add_vline(x=0, line_dash="dash", line_color="#ff1744")
            fig_evolution.add_hline(y=0, line_dash="dot", line_color="grey")

        return {
            "success": True,
            "pair": clean_pair,
            "turn_profile": turn_profile,
            "n_events": evo_res["n_events"],
            "tn_validity_df": tn_val_df,
            "tenor_validity_df": tenor_val_df,
            "tn_events_df": val_res["tn_events_df"],
            "daily_evolution_df": daily_evo_df,
            "checkpoints_df": checkpoints_df,
            "signature_evolution_df": sig_evo_df,
            "eom_offset_df": disc_res["eom_offset_df"],
            "dom_seasonality_df": disc_res["dom_seasonality_df"],
            "discovered_turns_df": disc_res["discovered_turns_df"],
            "top_anomalies_df": disc_res["top_anomalies_df"],
            "fig_validity": fig_validity,
            "fig_evolution": fig_evolution,
            **prov_summary,
        }
