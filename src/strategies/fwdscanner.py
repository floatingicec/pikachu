from __future__ import annotations

import datetime as dt
import logging
from typing import Tuple

import matplotlib.pyplot as plt
import pandas as pd
import QuantLib as ql

import src.core.api_bloomberg as bw
from src.pricing.ql_rates import ql_rates
from src.strategies.turn_detector import detect_turn, next_turn

# ── Per-currency benchmark definitions ──────────────────────────────────────

# FX forward ticker prefix: the currency used in Bloomberg forward tickers
# e.g. USDCNH → CNH1M Curncy, EURUSD → EUR1M Curncy, GBPUSD → GBP1M Curncy
FWD_TICKER_PREFIX = {
    "USDCNH": "CNH", "USDCNY": "CNH", "EURUSD": "EUR", "GBPUSD": "GBP", "USDJPY": "JPY",
    "AUDUSD": "AUD", "NZDUSD": "NZD", "USDSGD": "SGD", "USDKRW": "KRW",
    "USDHKD": "HKD", "USDCAD": "CAD", "USDCHF": "CHF", "USDEUR": "EUR",
    "EURGBP": "EUR", "EURJPY": "EUR", "EURCHF": "EUR", "EURCNH": "EUR",
    "GBPJPY": "GBP", "GBPCHF": "GBP",
}

# Reference rate curve info per currency
CURVE_INFO = {
    "USD": {"bbg_curve": "YCSW0490 Index", "fallback": {"1M": "USOSFR1 Index", "3M": "USOSFR3 Index", "6M": "USOSFR6 Index", "2Y": "USOSFR2 Index"}, "name": "SOFR"},
    "EUR": {"bbg_curve": "YCSW0010 Index", "fallback": {"1M": "EUREST1M Index", "3M": "EUREST3 Index", "6M": "EUREST6M Index"}, "name": "ESTR"},
    "GBP": {"bbg_curve": "YCSW0020 Index", "fallback": {"1M": "SONIOFR1 Index", "3M": "SONIOFR3 Index"}, "name": "SONIA"},
    "JPY": {"bbg_curve": "YCSW0030 Index", "fallback": {"1M": "TONA1M Index", "3M": "TONA3M Index"}, "name": "TONA"},
    "HKD": {"bbg_curve": None, "fallback": {"3M": "HIBOR3M Index"}, "name": "HIBOR"},
    "SGD": {"bbg_curve": None, "fallback": {"3M": "SORACURN Index"}, "name": "SORA"},
    "CNH": {"bbg_curve": None, "fallback": {"3M": "CNH3MDF Index"}, "name": "CNH Fwd Rate"},
    "KRW": {"bbg_curve": None, "fallback": {"3M": "KRW3M Index"}, "name": "KRW CD"},
}

LOCAL_RATE_NAMES = {k: v["name"] for k, v in CURVE_INFO.items()}

def get_base_rate_name(ccy: str) -> str:
    return CURVE_INFO.get(ccy, {}).get("name", f"{ccy} OIS")

def get_quote_rate_name(ccy: str) -> str:
    return CURVE_INFO.get(ccy, {}).get("name", f"{ccy} Rate")

def get_quote_tickers(ccy: str) -> str:
    info = CURVE_INFO.get(ccy, {})
    fb = info.get("fallback", {})
    return fb.get("3M")

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)


def _parse_pair(pair: str) -> Tuple[str, str]:
    """Parse an FX pair into (base_ccy, quote_ccy). E.g. USDCNH → (USD, CNH)."""
    pair = pair.upper().strip()
    # Common 3-letter currency codes
    ccy_codes = ["USD", "EUR", "GBP", "JPY", "CNH", "HKD", "SGD", "KRW", "AUD", "NZD", "CAD", "CHF", "NOK", "SEK", "MXN", "ZAR", "TRY", "INR", "BRL", "TWD", "THB", "IDR", "MYR", "PHP", "VND", "CZK", "PLN", "HUF", "ILS", "CLP", "COP", "PEN"]
    for c in ccy_codes:
        if pair.startswith(c):
            rest = pair[len(c):]
            if rest in ccy_codes:
                return c, rest
    # Fallback: first 3 chars = base
    return pair[:3], pair[3:]


def fetch_curve_for_ccy(ccy: str):
    """Fetch the OIS curve for a given currency. Returns dict of tenor→rate."""
    info = CURVE_INFO.get(ccy)
    if not info:
        logger.warning(f"No curve info for {ccy}")
        return None

    # Try Bloomberg curve ticker first
    if info["bbg_curve"]:
        try:
            result = ql_rates.fetch_curve(info["bbg_curve"])
            if result:
                return result
        except Exception as e:
            logger.warning(f"Bloomberg curve fetch failed for {ccy} ({info['bbg_curve']}): {e}")

    # Fallback to manual tickers
    fb = info["fallback"]
    try:
        tickers = list(fb.values())
        res = bw.bdp(tickers, "PX_LAST")
        result = {}
        for k, v in fb.items():
            try:
                result[k] = float(res.loc[v, "value"])
            except Exception:
                result[k] = float(res.iloc[0, 0])
        if result:
            return result
    except Exception as e:
        logger.warning(f"Manual fallback fetch failed for {ccy}: {e}")

    return None


_run_analysis_cache = {}


class ForwardScanner:
    """
    FX Forward Scanner — analyzes forward points vs interest rate curves.

    For a pair like USDCNH:
      - base_ccy = USD → base curve = SOFR OIS
      - quote_ccy = CNH → quote rate = HIBOR 3M
      - Forward tickers = CNH1M Curncy, CNH3M Curncy, ...
      - Implied CNH yield = SOFR zero rate + forward premium
    """
    def __init__(
        self,
        ccy_pair: str = "USDCNH",
        imply_leg: str = "quote",
        turn_types: list[str] | None = None,
    ):
        if imply_leg not in ("quote", "base"):
            raise ValueError(
                f"imply_leg must be 'quote' or 'base', got {imply_leg!r}"
            )
        self.pair = ccy_pair.upper().strip()
        self.base_ccy, self.quote_ccy = _parse_pair(self.pair)
        self.imply_leg = imply_leg
        self.turn_types = turn_types
        self.terms = ["SN","1W","2W","3W","1M","2M","3M","4M","5M","6M","7M","8M","9M","10M","11M","12M","18M","2Y"]
        self.spot_ticker = f"{self.pair} Curncy"

        self.fwd_prefix = FWD_TICKER_PREFIX.get(self.pair, self.quote_ccy)
        self.base_rate_name = get_base_rate_name(self.base_ccy)
        self.quote_rate_name = get_quote_rate_name(self.quote_ccy)
        self._jpy_pair = self.base_ccy == "JPY" or self.quote_ccy == "JPY"
        self._settle_cache = {}  # persists across compute_roll_monitor calls
        self._bdh_cache = {}     # cached BDH: {(ticker, field, start, end): DataFrame}

    def _scale(self):
        """Return the divisor for forward points: 100 for JPY pairs, 10000 otherwise."""
        return 100.0 if self._jpy_pair else 10000.0

    def _implied_yield_col(self) -> str:
        """Return the DataFrame column name for the implied yield."""
        if self.imply_leg == "quote":
            return f'{self.quote_ccy} Implied Yield (%)'
        return f'{self.quote_ccy} Implied Yield (base leg) (%)'

    def _build_turn_banner(self) -> str:
        """Return a one-line banner showing the next upcoming turn, or '' if none."""
        nd, ttype = next_turn(
            dt.date.today(), pair=self.pair, types=self.turn_types
        )
        if not ttype:
            return ""
        delta = (nd - dt.date.today()).days
        day_word = "day" if delta == 1 else "days"
        return f"Next turn: {ttype} in {delta} {day_word} ({nd})"

    def get_turn_flags(self, hist_index: pd.DatetimeIndex) -> pd.Series:
        """Return a Series mapping each historical date to its turn type ('' if none)."""
        return pd.Series(
            [detect_turn(d.date(), pair=self.pair, types=self.turn_types) for d in hist_index],
            index=hist_index,
            name="Turn Type",
        )

    def _fetch_data(self):
        """Fetches current and historical data."""
        fwd_tickers_all = [f"{self.fwd_prefix}{t} Curncy" for t in self.terms]
        fields = ["PX_LAST", "DS132"]

        logger.info(f"Fetching current data for {self.pair} ({self.base_ccy}/{self.quote_ccy})...")
        spot_df = bw.bdp(self.spot_ticker, "PX_LAST")
        self.spot = float(spot_df.iloc[0, 0])

        # Filter to only valid tickers to prevent the entire batch call from failing
        fwd_tickers = []
        try:
            bql_res = bw.bql(f"get(PX_LAST) for({fwd_tickers_all})")
            if bql_res is not None and not bql_res.empty:
                # Check for validity based on the secondary_value for 'DATE' being present
                is_date = (bql_res["secondary_name"] == "DATE")
                has_date_val = bql_res["secondary_value"].notna() & (bql_res["secondary_value"] != "None") & (bql_res["secondary_value"] != "")
                valid_securities = bql_res[is_date & has_date_val]["security"].unique()
                fwd_tickers = [tkr for tkr in fwd_tickers_all if tkr in valid_securities]
        except Exception as e:
            logger.warning(f"BQL validation failed, falling back to connection-reset checks: {e}")

        # If BQL failed or returned nothing, fall back to testing via pdblp con.ref
        if not fwd_tickers:
            try:
                con = bw.get_connection()
                # Try batch ref first for speed
                con.ref(fwd_tickers_all, ["PX_LAST"])
                fwd_tickers = fwd_tickers_all
            except Exception:
                # If batch failed, we must reset the connection to clear the queue
                bw.reset_bloomberg()
                # Now check one-by-one, resetting the connection on any failure
                for tkr in fwd_tickers_all:
                    try:
                        con = bw.get_connection()
                        con.ref([tkr], ["PX_LAST"])
                        fwd_tickers.append(tkr)
                    except Exception:
                        bw.reset_bloomberg()

        if not fwd_tickers:
            raise ValueError(f"No valid forward tickers found for prefix {self.fwd_prefix}")

        curr_fwd = bw.bdp(fwd_tickers, fields)

        # Base currency curve
        logger.info(f"Fetching {self.base_rate_name} curve for base currency {self.base_ccy}...")
        base_dict = fetch_curve_for_ccy(self.base_ccy)
        if not base_dict:
            raise ValueError(f"No {self.base_rate_name} benchmark data for {self.base_ccy}. Cannot build curve.")

        # Quote currency rate
        logger.info(f"Fetching {self.quote_rate_name} rate for quote currency {self.quote_ccy}...")
        quote_ticker = get_quote_tickers(self.quote_ccy)
        quote_dict = None
        if quote_ticker:
            try:
                q_res = bw.bdp(quote_ticker, "PX_LAST")
                quote_dict = {"3M": float(q_res.loc[quote_ticker, "value"])}
                logger.info(f"Fetched {self.quote_rate_name} for {self.quote_ccy}: {quote_dict}")
            except Exception as e:
                logger.warning(f"Could not fetch {self.quote_rate_name} for {self.quote_ccy}: {e}")

        # Historical data (1Y)
        logger.info("Fetching historical data (1Y) for Z-Score calculation...")
        end_date = dt.datetime.now().strftime("%Y%m%d")
        start_date = (dt.datetime.now() - dt.timedelta(days=365)).strftime("%Y%m%d")

        hist_pts = bw.bdh(fwd_tickers, "PX_LAST", start_date, end_date)
        hist_spot = bw.bdh(self.spot_ticker, "PX_LAST", start_date, end_date)

        hist_quote = None
        if quote_ticker:
            try:
                hist_quote = bw.bdh(quote_ticker, "PX_LAST", start_date, end_date)
            except Exception as e:
                logger.warning(f"Could not fetch historical {self.quote_rate_name}: {e}")

        return curr_fwd, hist_pts, hist_spot, base_dict, quote_dict, hist_quote

    def run_analysis(self):
        # 1-hour cache key to prevent repetitive Bloomberg fetches during session interaction
        import datetime as dt_mod
        cache_key = (self.pair, dt_mod.date.today(), dt_mod.datetime.now().hour)
        if cache_key in _run_analysis_cache:
            logger.info(f"Returning cached run_analysis for {self.pair}")
            cached_res = _run_analysis_cache[cache_key]
            self.df_res = cached_res['df_res']
            self.spot = cached_res['spot']
            self.curve_slope = cached_res['curve_slope']
            self.slope_zscore = cached_res['slope_zscore']
            self.curve_signal = cached_res['curve_signal']
            return self.df_res

        curr_fwd, hist_pts, hist_spot, base_dict, quote_dict, hist_quote = self._fetch_data()

        logger.info(f"Building {self.base_rate_name} OIS Curve via QuantLib...")
        base_curve, base_handle = ql_rates.create_ois_curve(base_dict, benchmark=self.base_rate_name)

        # Quote curve (may be None if data unavailable)
        quote_curve = None
        if quote_dict:
            try:
                logger.info(f"Building {self.quote_rate_name} curve for {self.quote_ccy}...")
                quote_curve, _ = ql_rates.create_ois_curve(quote_dict, benchmark=self.quote_rate_name)
            except Exception as e:
                logger.warning(f"Could not build {self.quote_rate_name} curve: {e}")

        results = []
        for i, t in enumerate(self.terms):
            ticker = f"{self.fwd_prefix}{t} Curncy"
            if ticker not in curr_fwd.index:
                continue

            pts = float(curr_fwd.loc[ticker, "PX_LAST"])
            days = float(curr_fwd.loc[ticker, "DS132"])
            if days == 0:
                continue

            # Forward premium: annualized interest rate differential (quote − base)
            fwd_prem = (pts / self._scale() / self.spot) * (360.0 / days) * 100.0

            # Historical premium for Z-score
            if (hasattr(hist_pts, 'columns') and ticker in hist_pts.columns and 
                    hasattr(hist_spot, 'columns') and self.spot_ticker in hist_spot.columns):
                h_pts = hist_pts[ticker]
                h_spot = hist_spot[self.spot_ticker]
                h_prem = (h_pts / self._scale() / h_spot) * (360.0 / days) * 100.0

                mean_prem = h_prem.mean()
                std_prem = h_prem.std()
                z_score = (fwd_prem - mean_prem) / std_prem if (std_prem != 0 and not pd.isna(std_prem)) else 0

                # Momentum
                mom_1m = 0.0
                mom_3m = 0.0
                if len(h_prem) >= 21:
                    pct_chg = h_prem.pct_change(21).dropna()
                    mom_1m = pct_chg.iloc[-1] if not pct_chg.empty else 0.0
                if len(h_prem) >= 63:
                    pct_chg = h_prem.pct_change(63).dropna()
                    mom_3m = pct_chg.iloc[-1] if not pct_chg.empty else 0.0
            else:
                mean_prem = fwd_prem
                std_prem = 0.0
                z_score = 0.0
                mom_1m = 0.0
                mom_3m = 0.0

            T = days / 365.0
            # Base currency zero rate (SOFR/ESTR/etc.)
            base_zero = base_curve.zeroRate(T, ql.Continuous, ql.Annual).rate() * 100.0
            # Implied currency yield depends on which leg we're implying
            if self.imply_leg == "quote":
                imp_yld = base_zero + fwd_prem
            else:  # "base"
                if quote_curve is not None:
                    quote_zero = quote_curve.zeroRate(
                        T, ql.Continuous, ql.Annual
                    ).rate() * 100.0
                elif quote_dict is not None and "3M" in quote_dict:
                    quote_zero = float(quote_dict["3M"])
                else:
                    raise ValueError(
                        "imply_leg='base' requires a quote curve or quote_dict 3M rate"
                    )
                imp_yld = quote_zero - fwd_prem
            carry_spread = fwd_prem

            # Quote currency rate & basis
            quote_yield = None
            basis = None
            basis_zscore = None
            quote_data_ok = False

            if quote_curve is not None:
                try:
                    quote_yield = quote_curve.zeroRate(T, ql.Continuous, ql.Annual).rate() * 100.0
                    quote_data_ok = True
                except Exception:
                    if quote_dict:
                        quote_yield = quote_dict.get("3M", None)
                        if quote_yield is not None:
                            quote_data_ok = True
                if quote_data_ok:
                    basis = imp_yld - quote_yield

                if quote_data_ok and hist_quote is not None and not hist_quote.empty and len(hist_quote) > 20:
                    hist_quote_vals = hist_quote.iloc[:, 0]
                    hist_quote_const = hist_quote_vals.mean()

                    if not hist_pts.empty and not hist_spot.empty:
                        hist_yld_series = (hist_pts.iloc[:, 0] / self._scale() / hist_spot.iloc[:, 0]) * (360.0 / days) * 100.0
                        hist_basis = hist_yld_series - hist_quote_const
                        mean_basis = hist_basis.mean()
                        std_basis = hist_basis.std()
                        basis_zscore = (basis - mean_basis) / std_basis if std_basis != 0 else 0.0

            impl_col_name = self._implied_yield_col()
            results.append({
                'Tenor': t,
                'Days': days,
                'Points': pts,
                impl_col_name: imp_yld,
                f'{self.base_rate_name} Yield (%)': base_zero,
                'Carry Spread': carry_spread,
                'Z-Score (1Y)': z_score,
                'Historical Mean': mean_prem,
                f'{self.quote_rate_name} (%)': quote_yield if quote_data_ok else None,
                'Basis (%)': basis if quote_data_ok else None,
                'Basis Z-Score': basis_zscore if quote_data_ok else None,
                'Forward Momentum 1M': round(mom_1m, 4),
                'Forward Momentum 3M': round(mom_3m, 4),
            })

        self.df_res = pd.DataFrame(results).set_index('Tenor')
        df = self.df_res

        # ── Derived metrics ─────────────────────────────────────────
        if std_prem > 0:
            for t in self.terms:
                if t not in df.index:
                    continue
                ticker = f"{self.fwd_prefix}{t} Curncy"
                if ticker not in hist_pts.columns:
                    continue
                t_days = df.loc[t, 'Days']
                hs = (hist_pts[ticker] / self._scale() / hist_spot[self.spot_ticker]) * (360.0 / t_days) * 100.0
                h_vol = hs.std() * 252 ** 0.5
                df.loc[t, 'Carry-to-Risk'] = (df.loc[t, 'Carry Spread'] / h_vol * 100) if h_vol > 0 else 0

        df['Roll-Down P&L'] = 0.0
        sorted_tenors = [tt for tt in self.terms if tt in df.index]
        for i, t in enumerate(sorted_tenors):
            carry_1m = 0.0
            if '1M' in df.index:
                carry_1m = df.loc['1M', 'Carry Spread'] / 12
            roll = 0.0
            if i > 0:
                prev_t = sorted_tenors[i - 1]
                roll = (df.loc[t, 'Carry Spread'] - df.loc[prev_t, 'Carry Spread']) / 12
            df.loc[t, 'Roll-Down P&L'] = (carry_1m + roll) * 100

        # ── Composite Signal ────────────────────────────────────────
        scores = []
        for t in df.index:
            score = 0.0
            z = df.loc[t, 'Z-Score (1Y)']
            if z < -1.5:
                score += min(3.0, abs(z) * 1.5)
            elif z > 1.5:
                score -= min(3.0, z * 1.5)
            else:
                score -= z * 0.3

            bz = df.loc[t, 'Basis Z-Score']
            if pd.isna(bz) or bz is None:
                pass
            elif bz < -1.5:
                score += min(2.0, abs(bz))
            elif bz > 1.5:
                score -= min(2.0, bz)
            else:
                score -= bz * 0.2

            cr = df.loc[t, 'Carry-to-Risk'] if 'Carry-to-Risk' in df.columns else 0
            score += max(-3.0, min(3.0, cr * 0.5))

            rd = df.loc[t, 'Roll-Down P&L'] if 'Roll-Down P&L' in df.columns else 0
            score += max(-1.0, min(1.0, abs(rd) * 0.05)) if rd > 0 else max(-1.0, min(1.0, abs(rd) * 0.05)) * -1

            mom1 = df.loc[t, 'Forward Momentum 1M']
            if mom1 < -0.05 and z < -1.0:
                score += 1.0
            elif mom1 > 0.05 and z > 1.0:
                score -= 1.0

            score = max(-10, min(10, round(score, 1)))
            scores.append(score)

        df['Composite Signal'] = scores
        df['Signal Label'] = df['Composite Signal'].apply(
            lambda x: 'BUY' if x >= 3 else 'SELL' if x <= -3 else 'WATCH' if abs(x) >= 1 else 'NEUTRAL'
        )

        # ── Curve Trade Signals ─────────────────────────────────────
        self.curve_slope = None
        self.slope_zscore = None
        self.curve_signal = None
        if '1M' in df.index and '12M' in df.index:
            impl_col = self._implied_yield_col()
            self.curve_slope = df.loc['12M', impl_col] - df.loc['1M', impl_col]
            slope_series = None
            if hist_pts is not None and not hist_pts.empty:
                try:
                    tk1m = f"{self.fwd_prefix}1M Curncy"
                    tk12m = f"{self.fwd_prefix}12M Curncy"
                    if tk1m in hist_pts.columns and tk12m in hist_pts.columns:
                        h1m = (hist_pts[tk1m] / self._scale() / hist_spot[self.spot_ticker]) * (360.0 / 30) * 100.0
                        h12m = (hist_pts[tk12m] / self._scale() / hist_spot[self.spot_ticker]) * (360.0 / 365) * 100.0
                        slope_series = h12m - h1m
                except Exception:
                    pass
            if slope_series is not None and len(slope_series.dropna()) > 20:
                self.slope_zscore = (self.curve_slope - slope_series.mean()) / slope_series.std()
                if self.slope_zscore < -1.5:
                    self.curve_signal = 'FLATTENER'
                elif self.slope_zscore > 1.5:
                    self.curve_signal = 'STEEPENER'
                else:
                    self.curve_signal = 'NEUTRAL'
            self.curve_slope = round(self.curve_slope, 3)
            if self.slope_zscore is not None:
                self.slope_zscore = round(self.slope_zscore, 2)

        # Cache the results
        _run_analysis_cache[cache_key] = {
            'df_res': self.df_res,
            'spot': self.spot,
            'curve_slope': self.curve_slope,
            'slope_zscore': self.slope_zscore,
            'curve_signal': self.curve_signal
        }
        return self.df_res

    def generate_report(self):
        df = self.df_res
        impl_col = self._implied_yield_col()
        base_col = f'{self.base_rate_name} Yield (%)'
        quote_col = f'{self.quote_rate_name} (%)'

        logger.info("\n" + "="*80)
        logger.info(f"FORWARD SCANNER REPORT: {self.pair} @ {self.spot:.4f}")
        logger.info(f"  Base: {self.base_ccy} ({self.base_rate_name})  Quote: {self.quote_ccy} ({self.quote_rate_name})")
        logger.info("="*80)

        logger.info("\n--- Summary Table ---")
        cols_to_show = ['Days', 'Points', impl_col, base_col, 'Carry Spread',
                        'Z-Score (1Y)', quote_col, 'Basis (%)', 'Basis Z-Score',
                        'Carry-to-Risk', 'Roll-Down P&L', 'Composite Signal', 'Signal Label']
        available_cols = [c for c in cols_to_show if c in df.columns]
        logger.info(df[available_cols].to_string())

        logger.info("\n--- Trade Opportunities ---")
        top_carry = df.sort_values('Carry Spread', ascending=False).head(2)
        logger.info(f"  * TOP CARRY: {top_carry.index.tolist()} (Spread: {top_carry['Carry Spread'].max():.2f}%)")
        cheap = df[df['Z-Score (1Y)'] < -1.5]
        rich = df[df['Z-Score (1Y)'] > 1.5]
        if not cheap.empty:
            logger.info(f"  * CHEAP (Z < -1.5): {cheap.index.tolist()}")
        if not rich.empty:
            logger.info(f"  * RICH (Z > 1.5): {rich.index.tolist()}")
        if '1M' in df.index and '12M' in df.index:
            slope = df.loc['12M', impl_col] - df.loc['1M', impl_col]
            logger.info(f"  * CURVE SLOPE (12M-1M): {slope:.2f}%")
            if self.curve_signal:
                logger.info(f"  * CURVE TRADE: {self.curve_signal} (Z={self.slope_zscore})")

        logger.info("\n--- Composite Signal ---")
        buys = df[df['Composite Signal'] >= 3]
        sells = df[df['Composite Signal'] <= -3]
        watches = df[(df['Composite Signal'] >= 1) & (df['Composite Signal'] < 3)]
        if not buys.empty:
            logger.info(f"  * BUY: {buys.index.tolist()}")
        if not watches.empty:
            logger.info(f"  * WATCH: {watches.index.tolist()}")
        if not sells.empty:
            logger.info(f"  * SELL: {sells.index.tolist()}")

        if 'Basis Z-Score' in df.columns:
            bc = df[df['Basis Z-Score'] < -1.5]
            br = df[df['Basis Z-Score'] > 1.5]
            if not bc.empty or not br.empty:
                logger.info("\n--- Basis Opportunities ---")
                if not bc.empty:
                    logger.info(f"  * CHEAP vs {self.quote_rate_name}: {bc.index.tolist()}")
                if not br.empty:
                    logger.info(f"  * RICH vs {self.quote_rate_name}: {br.index.tolist()}")

    def plot_curve(self, output_path='png/fwd_scanner_chart.png'):
        df = self.df_res
        impl_col = self._implied_yield_col()
        base_col = f'{self.base_rate_name} Yield (%)'
        quote_col = f'{self.quote_rate_name} (%)'

        fig, axes = plt.subplots(1, 3, figsize=(21, 6))
        axes[0].plot(df['Days'], df[impl_col], 'o-', linewidth=2, label=f'{self.quote_ccy} Implied Yield')
        axes[0].plot(df['Days'], df[base_col], 's--', alpha=0.7, label=f'{self.base_rate_name}')
        if quote_col in df.columns and df[quote_col].notna().any():
            axes[0].plot(df['Days'], df[quote_col], '^--', alpha=0.7, label=f'{self.quote_rate_name}')
        axes[0].axhline(df['Historical Mean'].mean(), color='gray', linestyle=':', label='1Y Avg Fwd Prem')
        axes[0].set_xlabel('Days to Maturity')
        axes[0].set_ylabel('Yield (%)')
        axes[0].set_title(f'{self.pair} Implied vs Benchmark Yield')
        axes[0].legend()
        axes[0].grid(True, alpha=0.3)

        tenors = [str(x) for x in df.index]
        colors = ['red' if abs(z) > 1.5 else 'skyblue' for z in df['Z-Score (1Y)']]
        axes[1].bar(tenors, df['Z-Score (1Y)'], color=colors)
        axes[1].axhline(0, color='black', linewidth=1)
        axes[1].axhline(2, color='red', linestyle=':', label='+2 SD')
        axes[1].axhline(-2, color='red', linestyle=':', label='-2 SD')
        axes[1].set_ylabel('Z-Score')
        axes[1].set_title('Implied Yield Z-Score (1Y)')
        axes[1].tick_params(axis='x', rotation=45)

        if 'Basis Z-Score' in df.columns and df['Basis Z-Score'].notna().any():
            bc = ['red' if z < -1.5 else 'green' if z > 1.5 else 'skyblue' for z in df['Basis Z-Score']]
            axes[2].bar(tenors, df['Basis Z-Score'], color=bc)
            axes[2].axhline(0, color='black', linewidth=1)
            axes[2].axhline(2, color='green', linestyle=':', label='Rich (>1.5)')
            axes[2].axhline(-2, color='red', linestyle=':', label='Cheap (<-1.5)')
            axes[2].set_ylabel('Z-Score')
            axes[2].set_title(f'Basis Z-Score vs {self.quote_rate_name}')
            axes[2].tick_params(axis='x', rotation=45)
            axes[2].legend()

        plt.tight_layout()
        try:
            plt.savefig(output_path)
        except Exception as e:
            logger.error(f"Failed to save chart: {e}")
        plt.close()

    # ── Roll Monitor ─────────────────────────────────────────────────────────
    def compute_roll_monitor(self, roll_tenor: str = "TN",
                             target_tenor: str = "1W",
                             lookback_days: int = 365) -> pd.DataFrame:
        """
        Compare quoted forward points vs realized by rolling short-dated tenors.

        Determines the EXACT forward period for each observation using Bloomberg:
          - Spot settlement:  USDCNH Curncy  SETTLE_DT  (T+2 adjusted for holidays)
          - Forward maturity: CNH1W Curncy   SETTLE_DT  (spot + 1W adjusted)
        Then sums the roll_tenor quotes whose TOM settlement falls within that
        period, deduplicating by TOM date (earliest TN wins).
        """
        target_ticker = f"{self.fwd_prefix}{target_tenor} Curncy"
        roll_ticker = f"{self.fwd_prefix}{roll_tenor} Curncy"

        logger.info(f"Roll Monitor: {self.pair} target={target_tenor} roll={roll_tenor}")

        spot_df = bw.bdp(self.spot_ticker, "PX_LAST")
        self.spot = float(spot_df.iloc[0, 0])

        end_date = dt.datetime.now()
        start_date = end_date - dt.timedelta(days=lookback_days + 90)

        # Fetch historical forward & roll prices
        end_str = end_date.strftime("%Y%m%d")
        start_str = start_date.strftime("%Y%m%d")

        # Cached BDH fetches
        def _cached_bdh(ticker, field):
            key = (ticker, field, start_str, end_str)
            if key not in self._bdh_cache:
                self._bdh_cache[key] = bw.bdh(ticker, field, start_str, end_str)
            return self._bdh_cache[key]

        hist_target = _cached_bdh(target_ticker, "PX_LAST")
        hist_roll   = _cached_bdh(roll_ticker, "PX_LAST")

        if hist_target is None or hist_target.empty:
            logger.warning(f"No historical data for {target_ticker}")
            return pd.DataFrame()
        if hist_roll is None or hist_roll.empty:
            logger.warning(f"No historical data for {roll_ticker}")
            return pd.DataFrame()

        target_col = hist_target.columns[0]
        roll_col  = hist_roll.columns[0]
        target_data = hist_target[target_col].dropna().sort_index()
        roll_data   = hist_roll[roll_col].dropna().sort_index()

        # ── Fetch settlement dates ───────────────────────────────────
        # For each ENTRY date, get spot settlement + forward maturity
        # For each TN quote date, get TOM settlement
        tom_ticker = f"{self.pair}TOM Curncy"
        tn_settle_ticker = f"{self.pair}{roll_tenor} Curncy"

        import json
        import os
        cache_dir = os.path.join(os.path.expanduser("~"), ".gemini", "antigravity")
        cache_path = os.path.join(cache_dir, "settle_cache.json")
        
        disk_cache = {}
        if os.path.exists(cache_path):
            try:
                with open(cache_path, 'r') as f:
                    disk_cache = json.load(f)
            except Exception:
                pass

        cache_changed = False

        def get_settle_dt(ticker, reference_date):
            nonlocal cache_changed
            cache_key = f"{ticker}:{reference_date}"
            if cache_key in disk_cache:
                val = disk_cache[cache_key]
                return val if val != "" else None
            try:
                res = bw.bdp(ticker, "SETTLE_DT", overrides=[("REFERENCE_DATE", reference_date)])
                val = str(res.iloc[0, 0])
                if val and val != "nan" and val != "None":
                    disk_cache[cache_key] = val
                    cache_changed = True
                    return val
            except Exception as e:
                logger.warning(f"Fetch failed for {ticker} override {reference_date}: {e}")
            disk_cache[cache_key] = ""
            cache_changed = True
            return None

        # Forward period cache: entry_date → (spot_date, maturity_date, actual_days)
        fwd_period_cache = {}
        logger.info(f"Fetching forward settlement dates for {len(target_data)} entries...")
        for entry_date in target_data.index:
            ds = entry_date.strftime("%Y%m%d")
            spot_settle = get_settle_dt(self.spot_ticker, ds)
            fwd_mat = get_settle_dt(target_ticker, ds)
            if spot_settle and fwd_mat:
                fwd_period_cache[ds] = (pd.Timestamp(spot_settle), pd.Timestamp(fwd_mat))

        # TN settlement cache: quote_date → TOM date
        logger.info(f"Fetching TN settlement dates for {len(roll_data)} roll dates...")
        for qdate in roll_data.index:
            ds = qdate.strftime("%Y%m%d")
            if ds not in self._settle_cache:
                tom_s = get_settle_dt(tom_ticker, ds)
                tn_s = get_settle_dt(tn_settle_ticker, ds)
                if tom_s and tn_s:
                    self._settle_cache[ds] = (pd.Timestamp(tom_s), pd.Timestamp(tn_s))

        # Save cache if updated
        if cache_changed:
            try:
                os.makedirs(os.path.dirname(cache_path), exist_ok=True)
                with open(cache_path, 'w') as f:
                    json.dump(disk_cache, f)
                logger.info(f"Saved {len(disk_cache)} keys to settlement cache: {cache_path}")
            except Exception as e:
                logger.warning(f"Failed to save settlement cache: {e}")

        # ── Build results ────────────────────────────────────────────
        results = []
        for entry_date in target_data.index:
            key = entry_date.strftime("%Y%m%d")
            if key not in fwd_period_cache:
                continue
            spot_date, period_end = fwd_period_cache[key]
            actual_days = (period_end - spot_date).days
            if actual_days <= 0:
                continue

            pts = float(target_data.loc[entry_date])

            # Sum TN quotes with unique TOM dates within the forward period
            realized_pts = 0.0
            n_rolls = 0
            seen_toms = set()
            for qdate in roll_data.index:
                ds = qdate.strftime("%Y%m%d")
                if ds not in self._settle_cache:
                    continue
                tom_d, tn_d = self._settle_cache[ds]
                tom_key = tom_d.date()
                if spot_date <= tom_d < period_end and tom_key not in seen_toms:
                    realized_pts += float(roll_data.loc[qdate])
                    n_rolls += 1
                    seen_toms.add(tom_key)

            if n_rolls == 0:
                continue

            quoted_prem = (pts / self._scale() / self.spot) * (360.0 / actual_days) * 100.0
            realized_prem = (realized_pts / self._scale() / self.spot) * (360.0 / actual_days) * 100.0
            diff_bps = (realized_prem - quoted_prem) * 100
            roll_adv = pts - realized_pts

            results.append({
                'Entry Date': entry_date,
                'Spot Date': spot_date,
                'Maturity Date': period_end,
                'Days': actual_days,
                'N Roll Obs': n_rolls,
                'Quoted Pts': round(pts, 4),
                'Quoted Prem (%)': round(quoted_prem, 4),
                'Realized Pts': round(realized_pts, 4),
                'Realized Prem (%)': round(realized_prem, 4),
                'Diff (bps)': round(diff_bps, 2),
                'Roll Adv (pts)': round(roll_adv, 4),
            })

        if not results:
            return pd.DataFrame()

        df = pd.DataFrame(results).set_index('Entry Date').sort_index()
        return df


# ── Cross-Pair Scanner ─────────────────────────────────────────────────────

def run_cross_pair_scan(pairs: list) -> pd.DataFrame:
    """
    Run the ForwardScanner across multiple FX pairs and return a unified
    summary table with the best opportunities per pair.
    """
    rows = []
    for pair in pairs:
        try:
            scanner = ForwardScanner(ccy_pair=pair)
            df = scanner.run_analysis()
            if df is None or df.empty:
                continue

            top_carry = df.sort_values('Carry Spread', ascending=False)
            best_carry_tenor = top_carry.index[0] if not top_carry.empty else ''
            best_carry_val = top_carry.iloc[0]['Carry Spread'] if not top_carry.empty else 0

            cheap = df[df['Z-Score (1Y)'] < -1.5]
            rich = df[df['Z-Score (1Y)'] > 1.5]
            buys = df[df['Composite Signal'] >= 3] if 'Composite Signal' in df.columns else pd.DataFrame()
            sells = df[df['Composite Signal'] <= -3] if 'Composite Signal' in df.columns else pd.DataFrame()

            best_carry_risk = df.sort_values('Carry-to-Risk', ascending=False) if 'Carry-to-Risk' in df.columns else pd.DataFrame()
            best_cr_tenor = best_carry_risk.index[0] if not best_carry_risk.empty else ''
            best_cr_val = best_carry_risk.iloc[0]['Carry-to-Risk'] if not best_carry_risk.empty else 0

            rows.append({
                'Pair': pair,
                'Quote': scanner.quote_ccy,
                'Base Curve': scanner.base_rate_name,
                'Spot': scanner.spot,
                'Best Carry Tenor': best_carry_tenor,
                'Best Carry (%)': round(best_carry_val, 3),
                'Best Carry-to-Risk Tenor': best_cr_tenor,
                'Best Carry-to-Risk': round(best_cr_val, 3),
                'Cheap Tenors': ', '.join(cheap.index.tolist()) if not cheap.empty else '',
                'Rich Tenors': ', '.join(rich.index.tolist()) if not rich.empty else '',
                'BUY Signals': ', '.join(buys.index.tolist()) if not buys.empty else '',
                'SELL Signals': ', '.join(sells.index.tolist()) if not sells.empty else '',
                'Curve Slope (12M-1M)': scanner.curve_slope if scanner.curve_slope is not None else '',
                'Curve Signal': scanner.curve_signal if scanner.curve_signal else '',
            })
        except Exception as e:
            logger.warning(f"Cross-pair scan failed for {pair}: {e}")
            rows.append({'Pair': pair, 'Spot': None, 'Error': str(e)[:60]})

    return pd.DataFrame(rows)


if __name__ == "__main__":
    try:
        scanner = ForwardScanner()
        scanner.run_analysis()
        scanner.generate_report()
        # scanner.plot_curve() (not implemented)
        print("\nDEBUG: Execution Complete.")
    except Exception as e:
        logger.error(f"Execution failed: {e}")
