import datetime as dt
from datetime import datetime
import logging
from typing import Any, Literal

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from src.pricing.fx_forward_pricer import FXForwardPricer
from src.pricing.turn_predictor import TurnPredictor
from src.strategies.fwdscanner import ForwardScanner
from src.strategies.turn_detector import get_spot_date, get_standard_pillar_dates

logger = logging.getLogger(__name__)


def _resolve_market_context(pair: str, spot: float | None = None) -> tuple[float, float, float, pd.DataFrame]:
    """Fast-resolves spot, base_rate, quote_rate, and optional pillar DataFrame without blocking if offline."""
    base_rate = 0.05
    quote_rate = 0.03
    df_fwd = pd.DataFrame()

    try:
        from src.data import bloomberg_wrapper as bw
        if bw.is_terminal_available():
            scanner = ForwardScanner(ccy_pair=pair)
            df_fwd = scanner.run_analysis()
            if spot is None and getattr(scanner, "spot", None):
                spot = float(scanner.spot)
    except Exception as e:
        logger.debug(f"Live scanner unavailable for {pair}: {e}")

    if spot is None:
        try:
            from src.analytics.engines.quantlib_dash_engine import get_latest_spot
            s_val = get_latest_spot(pair)
            if s_val is not None and s_val > 0:
                spot = float(s_val)
        except Exception:
            pass

    if spot is None or spot <= 0:
        default_spots = {
            "EURUSD": 1.0850,
            "GBPUSD": 1.2750,
            "AUDUSD": 0.6580,
            "NZDUSD": 0.6020,
            "USDJPY": 152.50,
            "USDCNH": 7.2450,
            "USDHKD": 7.8050,
            "USDSGD": 1.3420,
            "USDKRW": 1380.0,
            "USDCAD": 1.3850,
            "USDCHF": 0.8820,
        }
        spot = default_spots.get(pair.upper().strip()[:6], 1.0)

    # Set realistic baseline yields by quote currency when live curve is absent
    clean = pair.upper().strip()[:6]
    quote_yields = {
        "JPY": (0.0475, 0.0025),
        "CHF": (0.0475, 0.0100),
        "CNH": (0.0475, 0.0240),
        "SGD": (0.0475, 0.0310),
        "HKD": (0.0475, 0.0420),
        "KRW": (0.0475, 0.0325),
        "CAD": (0.0475, 0.0375),
        "USD": (0.0325, 0.0475),
    }
    if len(clean) == 6 and clean[3:6] in quote_yields:
        base_rate, quote_rate = quote_yields[clean[3:6]]

    return float(spot), float(base_rate), float(quote_rate), df_fwd


class FXPointsEngine:
    """
    Engine to handle FX forward points, roll analysis, LSEG FWDS turn analysis, and funding monitor computations.
    Provides ready-to-render DataFrames and Plotly Figures for the platform.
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
            return {"success": False, "msg": "No data returned from ForwardScanner."}

        impl_col = (
            f"{scanner.quote_ccy} Implied Yield (%)"
            if scanner.imply_leg == "quote"
            else f"{scanner.quote_ccy} Implied Yield (base leg) (%)"
        )
        base_col = f"{scanner.base_rate_name} Yield (%)"
        quote_col = f"{scanner.quote_rate_name} (%)"

        # Apply scenario shocks
        if shock_spot_pct != 0 or shock_rate_bps != 0:
            df_fwd = df_fwd.copy()
            shock_factor = 1 + shock_spot_pct / 100.0
            df_fwd["Carry Spread"] = df_fwd["Carry Spread"] * shock_factor + shock_rate_bps / 100.0
            df_fwd[base_col] = df_fwd[base_col] + shock_rate_bps / 100.0
            df_fwd[impl_col] = df_fwd[base_col] + df_fwd["Carry Spread"]

        # Mark SN/TN/ON rows with *
        df_fwd = df_fwd.copy()
        df_fwd.index = [f"{t}*" if t in ("SN", "TN", "ON") else t for t in df_fwd.index]

        # Determine best carry
        best_carry = df_fwd["Carry Spread"].idxmax()
        best_carry_val = df_fwd.loc[best_carry, "Carry Spread"]

        # Select display columns
        display_cols = [
            "Days",
            "Points",
            impl_col,
            base_col,
            "Carry Spread",
            "Z-Score (1Y)",
            "Carry-to-Risk",
            "Roll-Down P&L",
            "Composite Signal",
            "Signal Label",
            "Forward Momentum 1M",
        ]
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
        if "Composite Signal" in df_fwd.columns:
            sig_colors = [
                "#00c853" if v >= 3 else "#ff1744" if v <= -3 else "#ffa000" if abs(v) >= 1 else "#78909c"
                for v in df_fwd["Composite Signal"]
            ]
            fig_comp = go.Figure(
                data=[go.Bar(x=df_fwd.index, y=df_fwd["Composite Signal"], marker_color=sig_colors)]
            )
            fig_comp.update_layout(
                title=f"{pair} Forward Curve Attractiveness (Composite Z-Score)",
                yaxis_title="Composite Score",
                height=250,
                template="plotly_white",
                paper_bgcolor="rgba(0,0,0,0)",
                plot_bgcolor="rgba(0,0,0,0)",
            )
            fig_comp.add_hline(y=3, line_dash="dash", line_color="green", annotation_text="Strong Long")
            fig_comp.add_hline(y=-3, line_dash="dash", line_color="red", annotation_text="Strong Short")

        # Yield Chart
        fig_yld = make_subplots(specs=[[{"secondary_y": True}]])
        fig_yld.add_trace(
            go.Scatter(
                x=df_fwd.index,
                y=df_fwd[impl_col],
                mode="lines+markers",
                name=f"{scanner.quote_ccy} Implied Yield",
                line=dict(color="#00d2ff", width=3),
            ),
            secondary_y=False,
        )
        fig_yld.add_trace(
            go.Scatter(
                x=df_fwd.index,
                y=df_fwd[base_col],
                mode="lines+markers",
                name=scanner.base_rate_name,
                line=dict(color="#ff9f1c", width=2, dash="dash"),
            ),
            secondary_y=False,
        )

        if quote_col in df_fwd.columns and df_fwd[quote_col].notna().any():
            fig_yld.add_trace(
                go.Scatter(
                    x=df_fwd.index,
                    y=df_fwd[quote_col],
                    mode="lines+markers",
                    name=scanner.quote_rate_name,
                    line=dict(color="#00c853", width=2, dash="dash"),
                ),
                secondary_y=False,
            )

        fig_yld.add_trace(
            go.Bar(
                x=df_fwd.index,
                y=df_fwd["Carry Spread"],
                name="Carry Spread",
                marker_color="rgba(255, 159, 28, 0.3)",
            ),
            secondary_y=True,
        )

        fig_yld.update_layout(
            title=f"Yield Comparison: {scanner.quote_ccy} Implied vs {scanner.base_rate_name}",
            height=400,
            template="plotly_white",
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        )
        fig_yld.update_yaxes(title_text="Yield (%)", secondary_y=False)
        fig_yld.update_yaxes(title_text="Carry Spread (%)", secondary_y=True, showgrid=False)

        return {
            "success": True,
            "spot": scanner.spot,
            "base_info": f"{scanner.base_ccy} ({scanner.base_rate_name})",
            "quote_info": f"{scanner.quote_ccy} ({scanner.quote_rate_name})",
            "best_carry": (best_carry, best_carry_val),
            "df_styled": styled_df,
            "curve_signal": scanner.curve_signal,
            "curve_slope": getattr(scanner, "curve_slope", 0),
            "slope_zscore": getattr(scanner, "slope_zscore", 0),
            "fig_comp": fig_comp,
            "fig_yld": fig_yld,
            "turn_banner": scanner._build_turn_banner(),
            "sn_caption": "SN/TN/ON rates are annualized - multiply by days/360 for period rate",
        }

    def get_funding_monitor(self, pair: str, roll_tenor: str, lookback_days: int) -> dict:
        """
        Runs the Funding Monitor and returns a styled DataFrame, Figure, and insights.
        """
        scanner = ForwardScanner(ccy_pair=pair)

        all_tenors = ["1W", "2W", "1M", "3M", "6M", "12M"]
        rows = []
        for tenor in all_tenors:
            df_t = scanner.compute_roll_monitor(
                roll_tenor=roll_tenor, target_tenor=tenor, lookback_days=lookback_days
            )
            if df_t is not None and not df_t.empty:
                df_c = df_t[df_t["Maturity Date"] <= datetime.now()]
                if not df_c.empty:
                    last = df_c.iloc[-1]
                    rows.append(
                        {
                            "Tenor": tenor,
                            "Days": int(last["Days"]),
                            "N Roll Obs": int(last["N Roll Obs"]),
                            "Quoted Pts": last["Quoted Pts"],
                            "Realized Pts": last["Realized Pts"],
                            "Diff (bps)": last["Diff (bps)"],
                            "Roll Adv (pts)": last["Roll Adv (pts)"],
                        }
                    )

        if not rows:
            return {"success": False, "msg": "No completed periods found. Try a longer lookback."}

        df_fm = pd.DataFrame(rows).set_index("Tenor")
        styled = df_fm.style
        if "Diff (bps)" in df_fm.columns:
            styled = styled.background_gradient(cmap="RdYlGn", subset=["Diff (bps)"])

        fig_fm = go.Figure()
        fig_fm.add_trace(
            go.Bar(
                x=df_fm.index,
                y=df_fm["Diff (bps)"],
                marker_color=["#00c853" if v > 0 else "#ff1744" for v in df_fm["Diff (bps)"]],
            )
        )
        fig_fm.update_layout(
            title=f"{pair} Funding Monitor - Diff(bps) by Tenor (roll={roll_tenor})",
            yaxis_title="Diff (bps)",
            height=350,
            template="plotly_white",
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
        )
        fig_fm.add_hline(y=0, line_dash="dot", line_color="grey")

        total_pos = (df_fm["Diff (bps)"] > 0).sum()
        total_neg = (df_fm["Diff (bps)"] < 0).sum()
        if total_pos > total_neg:
            insight = f"Rolling {roll_tenor} is cheaper than locking in for {total_pos}/{len(df_fm)} tenors"
        else:
            insight = f"Locking in forward is cheaper than rolling {roll_tenor} for {total_neg}/{len(df_fm)} tenors"

        return {
            "success": True,
            "spot": scanner.spot,
            "quote_ccy": scanner.quote_ccy,
            "df_styled": styled,
            "fig": fig_fm,
            "insight": insight,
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
        turn_overrides: dict[str, Any] | list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """
        Prices an odd/broken date forward using canonical LSEG Adfin FWDS piecewise turn-adjusted interpolation.
        """
        if spot is None or near_points is None or far_points is None or near_date is None or far_date is None:
            spot_res, _, _, df_fwd = _resolve_market_context(pair, spot=spot)
            if spot is None:
                spot = spot_res
            if near_tenor and far_tenor and not df_fwd.empty:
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
            turn_overrides=turn_overrides,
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
        turns: list[dict[str, Any]] | None = None,
        turn_overrides: dict[str, Any] | list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """
        Constructs the front-end OIS and forward points curve accounting for central bank
        rate decisions and LSEG turn adjustments.
        """
        if spot is None or base_rate is None or quote_rate is None:
            s_val, b_val, q_val, _ = _resolve_market_context(pair, spot=spot)
            spot = spot if spot is not None else s_val
            base_rate = base_rate if base_rate is not None else b_val
            quote_rate = quote_rate if quote_rate is not None else q_val

        curve_data = FXForwardPricer.front_end_ois_forward_curve(
            spot=spot,
            pair=pair,
            days_lookahead=days_lookahead,
            base_rate=base_rate,
            quote_rate=quote_rate,
            meetings=meetings,
            turns=turns,
            turn_overrides=turn_overrides,
        )

        df_curve = pd.DataFrame(curve_data)

        fig_steps = go.Figure()
        fig_steps.add_trace(
            go.Scatter(
                x=df_curve["date"],
                y=df_curve["daily_slope"],
                mode="lines",
                name="Daily Forward Slope (pts/day)",
                line=dict(color="#00d2ff", width=2.5, shape="hv"),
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
        turn_overrides: dict[str, Any] | list[dict[str, Any]] | None = None,
        schedule_mode: Literal["calendar", "value_dates"] = "calendar",
    ) -> dict[str, Any]:
        """
        Generates a day-by-day FX forward points ladder with explicit flags and visual indicators
        for calendar turns (Year-End, Quarter-End, IMM, Holidays) and central bank meeting policy rate steps.
        """
        if (pillar_dates is None or pillar_points is None) and (
            spot is None or base_rate is None or quote_rate is None
        ):
            s_val, b_val, q_val, _ = _resolve_market_context(pair, spot=spot)
            spot = spot if spot is not None else s_val
            base_rate = base_rate if base_rate is not None else b_val
            quote_rate = quote_rate if quote_rate is not None else q_val
        elif spot is None:
            spot, _, _, _ = _resolve_market_context(pair, spot=spot)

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
            turn_overrides=turn_overrides,
            schedule_mode=schedule_mode,
        )

        df_ladder = pd.DataFrame(ladder_records)

        styled_df = df_ladder.style
        if "daily_slope" in df_ladder.columns:
            styled_df = styled_df.background_gradient(cmap="Blues", subset=["daily_slope"])
        if "implied_carry_pct" in df_ladder.columns:
            styled_df = styled_df.background_gradient(cmap="RdYlGn", subset=["implied_carry_pct"])

        format_dict = {
            "forward_points": "{:.4f}",
            "naive_points": "{:.4f}",
            "turn_adjustment": "{:.4f}",
            "outright": "{:.5f}" if spot < 50 else "{:.3f}",
            "daily_slope": "{:.4f}",
            "pts_per_day": "{:.4f}",
            "smooth_pts_per_day": "{:.4f}",
            "turn_pts_per_day": "{:.4f}",
            "implied_carry_pct": "{:.2f}%",
        }
        styled_df = styled_df.format({k: v for k, v in format_dict.items() if k in df_ladder.columns})

        fig_ladder = make_subplots(specs=[[{"secondary_y": True}]])
        fig_ladder.add_trace(
            go.Scatter(
                x=df_ladder["date"],
                y=df_ladder["forward_points"],
                mode="lines+markers",
                name=f"{pair} Turn-Adjusted Points (pips)",
                line=dict(color="#00d2ff", width=2.5),
                marker=dict(size=4),
            ),
            secondary_y=False,
        )
        if "naive_points" in df_ladder.columns:
            fig_ladder.add_trace(
                go.Scatter(
                    x=df_ladder["date"],
                    y=df_ladder["naive_points"],
                    mode="lines",
                    name="Smooth Linear Points (ex-turn)",
                    line=dict(color="#78909c", width=1.8, dash="dash"),
                ),
                secondary_y=False,
            )
        fig_ladder.add_trace(
            go.Bar(
                x=df_ladder["date"],
                y=df_ladder["pts_per_day"] if "pts_per_day" in df_ladder.columns else df_ladder["daily_slope"],
                name="Daily Carry (pts/day)",
                marker_color="rgba(255, 159, 28, 0.45)",
            ),
            secondary_y=True,
        )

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
            if not t_row["is_meeting"]:
                d_str = str(t_row["date"])
                fig_ladder.add_shape(
                    type="line",
                    x0=d_str,
                    x1=d_str,
                    y0=0,
                    y1=1,
                    yref="paper",
                    line=dict(dash="dot", color="#9c27b0", width=1.2),
                )

        fig_ladder.update_layout(
            title=dict(text=f"{pair} Day-by-Day FX Points Ladder ({schedule_mode} mode)", y=0.97, x=0.01, xanchor="left"),
            xaxis_title="Settlement Date",
            height=430,
            margin=dict(t=85, b=55, l=55, r=55),
            template="plotly_white",
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0.0, font=dict(size=10)),
        )
        fig_ladder.update_yaxes(title_text="Forward Points (pips)", secondary_y=False)
        fig_ladder.update_yaxes(title_text="Daily Carry (pts/day)", secondary_y=True, showgrid=False)

        return {
            "success": True,
            "pair": pair,
            "spot": spot,
            "df_ladder": df_ladder,
            "df_styled": styled_df,
            "fig_ladder": fig_ladder,
            "turns_count": int(df_ladder["is_turn"].sum()),
            "meetings_count": int(df_ladder["is_meeting"].sum()),
            "events_flagged": int((df_ladder["is_turn"] | df_ladder["is_meeting"]).sum()),
        }

    def get_turn_analysis(
        self,
        pair: str,
        spot: float | None = None,
        days_lookahead: int = 180,
        val_date: dt.date | str | None = None,
        broken_date: dt.date | str | None = None,
        schedule_mode: Literal["calendar", "value_dates"] = "calendar",
        turn_overrides: dict[str, Any] | list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """
        Comprehensive LSEG Workspace FWDS Turn & Broken-Date Analysis:
        - Resolves all market-specific turns in [val_date, val_date + days_lookahead] with historical analogs and overrides.
        - Builds the daily points ladder (smooth vs turn-adjusted).
        - Computes broken-date interpolation for `broken_date` (or defaults to the first upcoming turn's post-turn date).
        - Produces interactive charts for the daily ladder and turn jump rate vs historical range.
        """
        t0 = FXForwardPricer._to_date(val_date) if val_date is not None else dt.date.today()
        t_end = t0 + dt.timedelta(days=int(days_lookahead))
        spot_val, base_rate, quote_rate, _ = _resolve_market_context(pair, spot=spot)

        resolved_turns = TurnPredictor.resolve_turns(
            pair=pair,
            start_date=t0,
            end_date=t_end,
            spot=spot_val,
            turn_overrides=turn_overrides,
        )

        # Build Upcoming Turns DataFrame
        turn_rows = []
        analogs_rows = []
        for tr in resolved_turns:
            turn_rows.append(
                {
                    "Turn Start": str(tr.get("turn_start", tr.get("turn_date"))),
                    "Turn End": str(tr.get("turn_end", tr.get("turn_date"))),
                    "Signature": tr.get("signature", tr.get("turn_type")),
                    "Turn Type": tr.get("turn_type", ""),
                    "Accrual Nights": int(tr.get("accrual_days", tr.get("turn_days", 1))),
                    "Turn Days": int(tr.get("turn_days", 1)),
                    "Pred Rate (bps)": float(tr.get("predicted_rate_bps", tr.get("jump_rate_bps", 0.0))),
                    "Band [Min, Max]": f"[{tr.get('min_bps', 0.0):.1f}, {tr.get('max_bps', 0.0):.1f}]",
                    "Active Rate (bps)": float(tr.get("jump_rate_bps", 0.0)),
                    "Jump (pts)": float(tr.get("jump_points", 0.0)),
                    "Source": tr.get("source", "model_default"),
                    "Note": tr.get("note", ""),
                }
            )
            for an in tr.get("historical_analogs", []):
                analogs_rows.append(
                    {
                        "Signature": an.get("signature", ""),
                        "Trade Date": str(an.get("trade_date", "")),
                        "Turn Start": str(an.get("turn_start", "")),
                        "Turn End": str(an.get("turn_end", "")),
                        "TN Points": float(an.get("raw_tn_points", 0.0)),
                        "Baseline (pts/d)": float(an.get("baseline_daily_pts", 0.0)),
                        "Jump (pts)": float(an.get("jump_points", 0.0)),
                        "Jump Rate (bps)": float(an.get("jump_rate_bps", 0.0)),
                    }
                )

        df_turns = pd.DataFrame(turn_rows)
        df_analogs = pd.DataFrame(analogs_rows).drop_duplicates() if analogs_rows else pd.DataFrame()

        # Build synthetic or live standard pillar dates/points across lookahead window
        std_pillars = get_standard_pillar_dates(t0, pair=pair)
        spot_dt = std_pillars.get("Spot", get_spot_date(t0, pair=pair))
        pillar_dates: list[dt.date] = [spot_dt]
        pillar_points: list[float] = [0.0]

        for t_label in ["1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y"]:
            p_dt = std_pillars.get(t_label)
            if p_dt and p_dt > pillar_dates[-1]:
                days_from_spot = (p_dt - spot_dt).days
                basis = FXForwardPricer.basis_divisor(pair)
                outright_th = FXForwardPricer.cip_theoretical_forward(
                    spot=spot_val,
                    r_base=base_rate,
                    r_quote=quote_rate,
                    tenor_years=float(days_from_spot) / float(basis),
                )
                smooth_pts = FXForwardPricer.outright_to_points(
                    spot=spot_val,
                    outright=outright_th,
                    pair=pair,
                )
                # Add cumulative turn jumps up to p_dt so pillar quotes reflect turn reality
                turn_sum = sum(
                    float(tr["jump_points"])
                    for tr in resolved_turns
                    if FXForwardPricer._to_date(tr["turn_start"]) >= spot_dt
                    and FXForwardPricer._to_date(tr["turn_end"]) <= p_dt
                )
                pillar_dates.append(p_dt)
                pillar_points.append(round(smooth_pts + turn_sum, 4))

        ladder_res = self.get_daily_points_ladder(
            pair=pair,
            spot=spot_val,
            days_lookahead=days_lookahead,
            val_date=spot_dt,
            pillar_dates=pillar_dates,
            pillar_points=pillar_points,
            turns=resolved_turns,
            schedule_mode=schedule_mode,
        )

        # Broken-date calculator around user broken_date or first major turn end
        if broken_date is not None:
            b_dt = FXForwardPricer._to_date(broken_date)
        elif resolved_turns:
            b_dt = FXForwardPricer._to_date(resolved_turns[0]["turn_end"])
        else:
            b_dt = spot_dt + dt.timedelta(days=20)

        # Bracket b_dt within pillar_dates
        near_idx = 0
        for idx in range(len(pillar_dates) - 1):
            if pillar_dates[idx] <= b_dt <= pillar_dates[idx + 1]:
                near_idx = idx
                break
            elif b_dt > pillar_dates[idx + 1]:
                near_idx = idx
        far_idx = min(near_idx + 1, len(pillar_dates) - 1)

        broken_res = FXForwardPricer.interpolate_broken_date_points(
            broken_date=b_dt,
            near_pillar_date=pillar_dates[near_idx],
            far_pillar_date=pillar_dates[far_idx],
            near_points=pillar_points[near_idx],
            far_points=pillar_points[far_idx],
            spot=spot_val,
            pair=pair,
            turns=resolved_turns,
        )
        broken_res["broken_date"] = str(b_dt)
        broken_res["near_pillar_date"] = str(pillar_dates[near_idx])
        broken_res["far_pillar_date"] = str(pillar_dates[far_idx])
        broken_res["near_points"] = pillar_points[near_idx]
        broken_res["far_points"] = pillar_points[far_idx]
        broken_res["forward_points"] = broken_res.get("broken_points", 0.0)
        broken_res["outright_forward"] = broken_res.get("broken_outright", spot_val)
        broken_res["naive_linear_points"] = broken_res.get("naive_points", 0.0)
        broken_res["turn_adjustment_points"] = broken_res.get("turn_adjustment", 0.0)
        broken_res["smooth_daily_slope"] = broken_res.get("smooth_slope_daily", 0.0)
        broken_res["turns_spanned"] = len(broken_res.get("turns_straddling", []))

        # Plot Turn Jump Rates vs Historical Range
        fig_turns = go.Figure()
        if resolved_turns:
            labels = [f"{tr['signature']} ({tr['turn_start']})" for tr in resolved_turns]
            active_bps = [float(tr["jump_rate_bps"]) for tr in resolved_turns]
            pred_bps = [float(tr.get("predicted_rate_bps", tr["jump_rate_bps"])) for tr in resolved_turns]
            err_plus = [max(0.0, float(tr.get("max_bps", b)) - b) for tr, b in zip(resolved_turns, pred_bps)]
            err_minus = [max(0.0, b - float(tr.get("min_bps", b))) for tr, b in zip(resolved_turns, pred_bps)]

            fig_turns.add_trace(
                go.Bar(
                    x=labels,
                    y=active_bps,
                    name="Active Turn Rate (bps)",
                    marker_color=["#00c853" if v >= 0 else "#ff1744" for v in active_bps],
                )
            )
            fig_turns.add_trace(
                go.Scatter(
                    x=labels,
                    y=pred_bps,
                    mode="markers",
                    name="Predicted Rate & Band (bps)",
                    marker=dict(color="#00d2ff", size=10, symbol="diamond"),
                    error_y=dict(
                        type="data",
                        symmetric=False,
                        array=err_plus,
                        arrayminus=err_minus,
                        visible=True,
                        color="#00d2ff",
                    ),
                )
            )
        fig_turns.update_layout(
            title=dict(text=f"{pair} Upcoming Turn Jump Rates (bps) & Band", y=0.97, x=0.01, xanchor="left"),
            yaxis_title="Annualized Jump Rate (bps)",
            height=430,
            margin=dict(t=85, b=95, l=55, r=25),
            template="plotly_white",
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0.0, font=dict(size=10)),
        )

        return {
            "success": True,
            "pair": pair,
            "spot": spot_val,
            "val_date": str(spot_dt),
            "df_turns": df_turns,
            "df_analogs": df_analogs,
            "df_ladder": ladder_res["df_ladder"],
            "fig_ladder": ladder_res["fig_ladder"],
            "fig_turns": fig_turns,
            "broken_res": broken_res,
            "turns_resolved": resolved_turns,
        }
