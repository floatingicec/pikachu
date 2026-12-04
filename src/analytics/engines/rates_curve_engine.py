import datetime as _dt
import logging
from typing import Dict, Optional, Tuple

import pandas as pd
import plotly.graph_objects as go

import src.pricing.rates.live_curve_loader as lcl

logger = logging.getLogger(__name__)


class RatesCurveEngine:
    """
    Shared Interest Rate Curve Engine for fetching canonical front-to-back rate
    pillars, building QuantLib yield curves, and generating presentation charts.
    """

    def __init__(self):
        try:
            import QuantLib as ql  # noqa: F401
            from src.pricing.ir_curves import IRCurve, Currency, MarketData, create_sample_market_data

            self.ql_available = True
            self.IRCurve = IRCurve
            self.Currency = Currency
            self.MarketData = MarketData
            self.create_sample_market_data = create_sample_market_data
            self.ccy_map = {
                "USD": Currency.USD,
                "HKD": Currency.HKD,
                "CNH": Currency.CNH,
                "EUR": Currency.EUR,
                "SGD": Currency.SGD,
                "KRW": Currency.KRW,
                "JPY": Currency.JPY,
                "GBP": Currency.GBP,
            }
            self.interp_map = {
                "Log-Linear (recommended)": "log_linear",
                "Linear": "linear",
                "Cubic": "cubic",
            }
        except ImportError:
            self.ql_available = False
            logger.warning("[RatesCurveEngine] QuantLib not available.")

    def fetch_rates(
        self,
        ccy: str,
        *,
        include_live_bbg: bool = True,
        allow_static_fallback: bool = True,
        max_tenor_years: Optional[float] = None,
        force_refresh: bool = False,
    ) -> Tuple[Dict[str, float], str]:
        """Fetch canonical rate pillars `{tenor: rate_pct}` and resolution source."""
        return lcl.fetch_currency_rate_pillars(
            ccy,
            include_live_bbg=include_live_bbg,
            allow_static_fallback=allow_static_fallback,
            max_tenor_years=max_tenor_years,
            force_refresh=force_refresh,
        )

    def get_yield_curve(
        self,
        ccy: str,
        *,
        rates_dict: Optional[Dict[str, float]] = None,
        val_date: Optional[_dt.date] = None,
        max_tenor_years: Optional[float] = None,
    ):
        """
        Fetch (if omitted) canonical rate pillars and build a QuantLib OIS curve.

        Returns `(curve, handle, rates_dict, source)`.
        """
        from src.pricing.ql_rates import ql_rates

        if rates_dict is None:
            rates_dict, source = self.fetch_rates(
                ccy,
                include_live_bbg=True,
                allow_static_fallback=True,
                max_tenor_years=max_tenor_years,
            )
        else:
            source = "provided"
        if not rates_dict:
            raise ValueError(f"No rate pillars available for {ccy}")
        curve, handle = ql_rates.create_ois_curve(
            rates_dict,
            val_date=val_date,
            benchmark=lcl.get_benchmark_name(ccy),
        )
        return curve, handle, rates_dict, source

    def build_manual_curve(self, sel_ccy: str, interp_label: str, manual_rows: list) -> dict:
        if not self.ql_available:
            return {'success': False, 'msg': 'QuantLib not installed.'}

        try:
            currency = self.ccy_map[sel_ccy]
            interp = self.interp_map[interp_label]

            md = self.MarketData(
                currency=currency,
                valuation_date=_dt.date.today(),
                source=1,  # DataSource.SAMPLE = 1
            )
            for row in manual_rows:
                tenor = str(row.get("tenor", "")).strip()
                rate = float(row.get("rate_pct", 0)) / 100.0
                inst = str(row.get("instrument", "Deposit"))
                if not tenor:
                    continue
                if inst == "Deposit":
                    md.add_deposit(tenor, rate)
                else:
                    md.add_swap(tenor, rate)

            curve = self.IRCurve(currency, md)
            curve.build_curve(interp)

            _output_tenors = [
                "ON", "1M", "3M", "6M", "9M", "1Y", "18M",
                "2Y", "3Y", "5Y", "7Y", "10Y", "15Y", "20Y", "30Y",
            ]

            df_out = curve.get_curve_dataframe(_output_tenors)
            display_df = df_out[["Tenor", "ZeroRatePct", "DiscountFactor", "ForwardRatePct"]].copy()
            display_df.columns = ["Tenor", "Zero Rate (%)", "Discount Factor", "Forward Rate (%)"]
            display_df["Zero Rate (%)"] = display_df["Zero Rate (%)"].round(4)
            display_df["Discount Factor"] = display_df["Discount Factor"].round(6)
            display_df["Forward Rate (%)"] = display_df["Forward Rate (%)"].round(4)

            fig_z = go.Figure(go.Scatter(
                x=display_df["Tenor"], y=display_df["Zero Rate (%)"],
                mode="lines+markers", name="Zero Rate",
                line=dict(color="#00d2ff", width=3, shape="spline"),
                marker=dict(size=9, symbol="diamond"),
            ))
            fig_z.update_layout(
                template="plotly_white", height=380,
                title=f"{sel_ccy} Zero Rate Curve ({interp_label})",
                paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                xaxis_title="Tenor", yaxis_title="Zero Rate (%)",
            )

            fig_d = go.Figure(go.Scatter(
                x=display_df["Tenor"], y=display_df["Discount Factor"],
                mode="lines+markers", name="Discount Factor",
                line=dict(color="#f7971e", width=3, shape="spline"),
                marker=dict(size=9, symbol="circle"),
            ))
            fig_d.update_layout(
                template="plotly_white", height=340,
                title=f"{sel_ccy} Discount Factor Curve",
                paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                xaxis_title="Tenor", yaxis_title="Discount Factor",
            )

            return {
                'success': True,
                'df': display_df,
                'fig_z': fig_z,
                'fig_d': fig_d,
            }
        except Exception as e:
            return {'success': False, 'msg': str(e)}

    def build_auto_curve(self, sel_ccy: str, interp_label: str, data_mode: str) -> dict:
        fallback_msg = None
        data_source = "sample"
        if not self.ql_available:
            return {'success': False, 'msg': 'QuantLib not installed.', 'fallback_msg': fallback_msg}

        try:
            currency = self.ccy_map[sel_ccy]
            interp = self.interp_map[interp_label]

            if data_mode == "Bloomberg Live":
                curve_dict, resolved_source = lcl.fetch_currency_rate_pillars(
                    sel_ccy,
                    include_live_bbg=True,
                    allow_static_fallback=False,
                )
                if curve_dict:
                    md = self.MarketData(
                        currency=currency,
                        valuation_date=_dt.date.today(),
                        source=1,
                    )
                    short_tenors = {"ON", "TN", "1W", "2W", "3W", "1M", "2M", "3M", "6M", "9M"}
                    for k, v in curve_dict.items():
                        r = float(v) / 100.0
                        if k.endswith("Y"):
                            md.add_swap(k, r)
                        elif k in short_tenors:
                            md.add_deposit(k, r)
                        elif k == "12M" and "1Y" not in curve_dict:
                            md.add_deposit(k, r)
                    fallback_msg = None
                    data_source = resolved_source
                else:
                    md = self.create_sample_market_data(currency)
                    fallback_msg = (
                        f"Bloomberg curve for {sel_ccy} returned no live or DB data — "
                        f"using sample data for {sel_ccy}"
                    )
                    data_source = "sample_fallback"
            else:
                md = self.create_sample_market_data(currency)
                fallback_msg = None

            curve = self.IRCurve(currency, md)
            curve.build_curve(interp)

            tenors = ["1M", "3M", "6M", "12M", "2Y", "3Y", "5Y", "7Y", "10Y"]
            rows = []
            today = _dt.date.today()
            years_map = {
                "1M": 1 / 12, "3M": 0.25, "6M": 0.5, "12M": 1,
                "2Y": 2, "3Y": 3, "5Y": 5, "7Y": 7, "10Y": 10,
            }
            for t in tenors:
                try:
                    y = years_map[t]
                    df_t = _dt.date.fromordinal(today.toordinal() + int(y * 365))
                    zero = curve.get_zero_rate(df_t) * 100
                    disc = curve.get_discount_factor(df_t)
                    rows.append({
                        "Tenor": t,
                        "Zero Rate (%)": round(zero, 4),
                        "Discount Factor": round(disc, 6),
                    })
                except Exception:
                    pass

            df_curve = pd.DataFrame(rows)

            fig_c = go.Figure(go.Scatter(
                x=df_curve["Tenor"], y=df_curve["Zero Rate (%)"],
                mode="lines+markers", name="Zero Rate",
                line=dict(color="#00d2ff", width=3, shape="spline"),
                marker=dict(size=10, symbol="diamond"),
            ))
            fig_c.update_layout(
                template="plotly_white", height=400, title=f"{sel_ccy} Zero Curve",
                paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                xaxis_title="Tenor", yaxis_title="Zero Rate (%)",
            )

            fwd_pairs = [("1M", "3M"), ("3M", "6M"), ("6M", "12M"), ("1Y", "2Y"), ("2Y", "5Y"), ("5Y", "10Y")]
            fwd_rows = []
            for s, e in fwd_pairs:
                try:
                    fwd = curve.get_forward_rate_tenor(s, e) * 100
                    fwd_rows.append({"Period": f"{s}x{e}", "Forward Rate (%)": round(fwd, 4)})
                except Exception:
                    pass

            df_fwd = pd.DataFrame(fwd_rows)

            return {
                'success': True,
                'df_curve': df_curve,
                'df_fwd': df_fwd,
                'fig_c': fig_c,
                'fallback_msg': fallback_msg,
                'data_source': data_source,
            }
        except Exception as e:
            return {'success': False, 'msg': str(e), 'fallback_msg': fallback_msg}
