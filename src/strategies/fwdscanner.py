from __future__ import annotations

import datetime as dt
import logging
from typing import Tuple

import matplotlib.pyplot as plt
import pandas as pd
import QuantLib as ql

from src.data import dao
from src.pricing.ql_rates import ql_rates
from src.pricing.rates.live_curve_loader import (
    CURVE_METADATA as _LCL_CURVE_METADATA,
    RATE_TICKER_MAP as _LCL_RATE_TICKER_MAP,
    TENOR_TO_YEARS as _LCL_TENOR_TO_YEARS,
    get_benchmark_name as _lcl_get_benchmark_name,
    get_primary_ticker as _lcl_get_primary_ticker,
)
from src.strategies.turn_detector import detect_turn, next_turn

# ── Per-currency benchmark definitions ──────────────────────────────────────

# FX forward ticker prefix: the currency used in Bloomberg forward tickers
# e.g. USDCNH → CNH1M Curncy, EURUSD → EUR1M Curncy, GBPUSD → GBP1M Curncy
FWD_TICKER_PREFIX = {
    "USDCNH": "CNH", "USDCNY": "CCN", "EURUSD": "EUR", "GBPUSD": "GBP", "USDJPY": "JPY",
    "AUDUSD": "AUD", "NZDUSD": "NZD", "USDSGD": "SGD", "USDKRW": "KWN",
    "USDHKD": "HKD", "USDCAD": "CAD", "USDCHF": "CHF", "USDEUR": "EUR",
    "EURGBP": "EUR", "EURJPY": "EUR", "EURCHF": "EUR", "EURCNH": "EUR",
    "GBPJPY": "GBP", "GBPCHF": "GBP",
    "USDINR": "IRN", "USDTWD": "NTN", "USDIDR": "IHN",
    "USDMYR": "MRN", "USDPHP": "PPN", "USDTHB": "THB",
}

NDF_TICKERS = {
    "USDCNH": {"prefix": "CNH", "1M": "CNH1M Curncy", "3M": "CNH3M Curncy", "6M": "CNH6M Curncy", "12M": "CNH12M Curncy"},
    "USDCNY": {"prefix": "CCN+", "1M": "CCN+1M Curncy", "3M": "CCN+3M Curncy", "6M": "CCN+6M Curncy", "12M": "CCN+12M Curncy"},
    "USDKRW": {"prefix": "KWN+", "1M": "KWN+1M Curncy", "3M": "KWN+3M Curncy", "6M": "KWN+6M Curncy", "12M": "KWN+12M Curncy"},
    "USDTWD": {"prefix": "NTN+", "1M": "NTN+1M Curncy", "3M": "NTN+3M Curncy", "6M": "NTN+6M Curncy", "12M": "NTN+12M Curncy"},
    "USDINR": {"prefix": "IRN+", "1M": "IRN+1M Curncy", "3M": "IRN+3M Curncy", "6M": "IRN+6M Curncy", "12M": "IRN+12M Curncy"},
    "USDIDR": {"prefix": "IHN+", "1M": "IHN+1M Curncy", "3M": "IHN+3M Curncy", "6M": "IHN+6M Curncy", "12M": "IHN+12M Curncy"},
    "USDMYR": {"prefix": "MRN+", "1M": "MRN+1M Curncy", "3M": "MRN+3M Curncy", "6M": "MRN+6M Curncy", "12M": "MRN+12M Curncy"},
    "USDPHP": {"prefix": "PPN+", "1M": "PPN+1M Curncy", "3M": "PPN+3M Curncy", "6M": "PPN+6M Curncy", "12M": "PPN+12M Curncy"},
    "USDSGD": {"prefix": "SGD", "1M": "SGD1M Curncy", "3M": "SGD3M Curncy", "6M": "SGD6M Curncy", "12M": "SGD12M Curncy"},
    "USDTHB": {"prefix": "THB", "1M": "THB1M Curncy", "3M": "THB3M Curncy", "6M": "THB6M Curncy", "12M": "THB12M Curncy"},
}

# Reference rate curve metadata derived from canonical live_curve_loader
CURVE_INFO = {
    ccy: {
        "bbg_curve": None,
        "fallback": {
            tenor: syms[0]
            for tenor, syms in _LCL_RATE_TICKER_MAP.get(ccy, {}).items()
            if syms and _LCL_TENOR_TO_YEARS.get(tenor, 1.0) <= 5.0
        },
        "name": _LCL_CURVE_METADATA[ccy]["name"],
    }
    for ccy in _LCL_CURVE_METADATA
}

LOCAL_RATE_NAMES = {k: v["name"] for k, v in CURVE_INFO.items()}


def get_base_rate_name(ccy: str) -> str:
    return _lcl_get_benchmark_name(ccy)


def get_quote_rate_name(ccy: str) -> str:
    c = str(ccy or "").upper().strip()
    if c in _LCL_CURVE_METADATA:
        return str(_LCL_CURVE_METADATA[c]["name"])
    return f"{c} Rate"


def get_quote_tickers(ccy: str):
    return _lcl_get_primary_ticker(ccy, "3M")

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
    """Fetch canonical base/benchmark rate curve via the project's shared RatesCurveEngine."""
    from src.analytics.engines.rates_curve_engine import RatesCurveEngine

    pillars, source = RatesCurveEngine().fetch_rates(
        ccy,
        include_live_bbg=True,
        allow_static_fallback=True,
        max_tenor_years=5.0,
    )
    if not pillars:
        logger.warning(f"No curve info for {ccy}")
        return None
    logger.debug(f"Fetched {ccy} rate curve via RatesCurveEngine ({source}): {pillars}")
    return pillars


_run_analysis_cache = {}


_TENOR_FALLBACK_DAYS = {
    "ON": 1, "TN": 2, "SN": 1, "1W": 7, "2W": 14, "3W": 21,
    "1M": 30, "2M": 60, "3M": 90, "4M": 120, "5M": 150, "6M": 180,
    "7M": 210, "8M": 240, "9M": 270, "10M": 300, "11M": 330,
    "12M": 365, "1Y": 365, "18M": 548, "2Y": 730,
}


def _resolve_pillar_days(pair: str, terms: list[str], ref_date: dt.date) -> dict[str, int]:
    """Compute actual forward-settlement day offsets from Spot for standard tenors."""
    from src.strategies.turn_detector import get_standard_pillar_dates

    try:
        dt_map = get_standard_pillar_dates(ref_date, pair, tenors=["Spot"] + list(terms))
    except Exception:
        dt_map = {}
    spot_dt = dt_map.get("Spot")
    out: dict[str, int] = {}
    for t in terms:
        target_dt = dt_map.get(t)
        if spot_dt is not None and target_dt is not None and target_dt > spot_dt:
            out[t] = int((target_dt - spot_dt).days)
        else:
            out[t] = int(_TENOR_FALLBACK_DAYS.get(t, 30))
    return out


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
        self.spot = None
        self.as_of_date: dt.date | None = None
        self.data_source = "uninitialized"
        self._last_roll_date = None

    def _scale(self) -> float:
        """Return the standard market convention divisor (10 ** FWD_SCALE) for forward points."""
        from src.pricing.fx_forward_pricer import FXForwardPricer
        return FXForwardPricer.pip_scale(self.pair)

    @property
    def pip_scale(self) -> float:
        """Market forward point divisor (e.g. 1.0 for KRW/TWD/IDR, 100 for JPY/THB/INR, 10000 for G10)."""
        return self._scale()

    @property
    def pip_value(self) -> float:
        """Price value of one market point / pip."""
        return 1.0 / self._scale()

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

    def _load_canonical_forward_snapshot(self):
        """Fallback reader for institutional fx_forwards snapshots when daily_prices is sparse."""
        try:
            from sqlalchemy import text

            with dao.canonical_connection() as conn:
                rows = conn.execute(
                    text("SELECT quote_date, tenor, fwd_points, outright FROM fx_forwards WHERE pair = :pair ORDER BY quote_date ASC"),
                    {"pair": self.pair},
                ).fetchall()
            if not rows:
                return None
            df_fx = pd.DataFrame(rows, columns=["quote_date", "tenor", "fwd_points", "outright"])
            df_fx["fwd_points"] = pd.to_numeric(df_fx["fwd_points"], errors="coerce")
            df_fx["outright"] = pd.to_numeric(df_fx["outright"], errors="coerce")
            df_fx = df_fx.dropna(subset=["fwd_points", "outright"])
            if df_fx.empty:
                return None
            df_fx["spot_implied"] = df_fx["outright"] - df_fx["fwd_points"]
            df_fx["pips"] = df_fx["fwd_points"] * self._scale()
            df_fx["ticker"] = df_fx["tenor"].map(lambda t: f"{self.fwd_prefix}{t} Curncy")
            df_fx["quote_date"] = pd.to_datetime(df_fx["quote_date"])
            snap_df = df_fx[df_fx["quote_date"] == df_fx["quote_date"].max()]
            if not self.spot or self.spot == 1.0:
                self.spot = float(snap_df["spot_implied"].median())
            snap_date = df_fx["quote_date"].max().date()
            day_map = _resolve_pillar_days(self.pair, self.terms, snap_date)
            curr_fwd = pd.DataFrame([
                {"ticker": f"{self.fwd_prefix}{r['tenor']} Curncy", "PX_LAST": float(r["pips"]), "DS132": day_map.get(str(r["tenor"]), _TENOR_FALLBACK_DAYS.get(str(r["tenor"]), 30))}
                for _, r in snap_df.iterrows()
            ]).drop_duplicates("ticker").set_index("ticker")
            hist_pts = df_fx.pivot_table(index="quote_date", columns="ticker", values="pips", aggfunc="last").sort_index()
            hist_spot = df_fx.groupby("quote_date")["spot_implied"].median().sort_index().to_frame(name=self.spot_ticker)
            base_dict = fetch_curve_for_ccy(self.base_ccy)
            quote_dict = fetch_curve_for_ccy(self.quote_ccy)
            if base_dict:
                self.as_of_date = snap_date
                self.data_source = "canonical_fx_forwards"
                return curr_fwd, hist_pts, hist_spot, base_dict, quote_dict, None
        except Exception as exc:
            logger.debug("Canonical fx_forwards snapshot load failed for %s: %s", self.pair, exc)
        return None

    def _resolve_forward_symbols(self) -> list[str]:
        ndf_prefix = str(NDF_TICKERS.get(self.pair, {}).get("prefix", ""))
        use_plus = ndf_prefix.endswith("+")
        if use_plus:
            return [f"{self.fwd_prefix}+{t} Curncy" for t in self.terms]
        return [f"{self.fwd_prefix}{t} Curncy" for t in self.terms]

    def _build_curr_fwd_frame(self, df: pd.DataFrame, ref_date: dt.date) -> pd.DataFrame:
        day_map = _resolve_pillar_days(self.pair, self.terms, ref_date)
        rows = []
        for t in self.terms:
            for cand in (f"{self.fwd_prefix}{t} Curncy", f"{self.fwd_prefix}+{t} Curncy"):
                if cand in df.columns:
                    col = pd.to_numeric(df[cand], errors="coerce").dropna()
                    if not col.empty:
                        rows.append({"ticker": f"{self.fwd_prefix}{t} Curncy", "PX_LAST": float(col.iloc[-1]), "DS132": day_map.get(t, 30)})
                        break
        return pd.DataFrame(rows).set_index("ticker") if rows else pd.DataFrame()

    def _fetch_data(self, allow_ingest: bool = True, force_refresh: bool = False):
        """Fetch Spot, forward curve pillars, and 1Y history via UnifiedDAO (DB-first -> BBG delta ingest)."""
        fwd_syms = self._resolve_forward_symbols()
        quote_ticker = get_quote_tickers(self.quote_ccy)
        all_syms = list(dict.fromkeys([self.spot_ticker] + fwd_syms + ([quote_ticker] if quote_ticker else [])))
        end_dt = dt.date.today()
        start_dt = end_dt - dt.timedelta(days=365)
        res = dao.market.ensure_history(
            tuple(all_syms), start=start_dt, end=end_dt, fields=("close_price",),
            allow_ingest=allow_ingest, force_refresh=force_refresh, fresh_as_of=end_dt,
        )
        df = res.data if getattr(res, "data", None) is not None else pd.DataFrame()
        if not df.empty and self.spot_ticker in df.columns:
            spot_s = pd.to_numeric(df[self.spot_ticker], errors="coerce").dropna()
            if not spot_s.empty:
                self.spot = float(spot_s.iloc[-1])
        if not df.empty and self.spot and self.spot > 0:
            avail_fwd_cols = [c for c in fwd_syms if c in df.columns]
            fwd_only = df[avail_fwd_cols].dropna(how="all") if avail_fwd_cols else pd.DataFrame()
            last_dt = (
                pd.Timestamp(fwd_only.index.max()).date()
                if not fwd_only.empty
                else pd.Timestamp(df.index.max()).date()
            )
            curr_fwd = self._build_curr_fwd_frame(df, last_dt)
            if not curr_fwd.empty:
                canon_rename = {f"{self.fwd_prefix}+{t} Curncy": f"{self.fwd_prefix}{t} Curncy" for t in self.terms}
                hist_cols = [c for c in fwd_syms if c in df.columns]
                hist_pts = df[hist_cols].rename(columns=canon_rename)
                hist_pts = hist_pts.loc[:, ~hist_pts.columns.duplicated()]
                hist_spot = df[[self.spot_ticker]].dropna()
                hist_quote = df[[quote_ticker]].dropna() if quote_ticker and quote_ticker in df.columns else None
                base_dict = fetch_curve_for_ccy(self.base_ccy)
                quote_dict = fetch_curve_for_ccy(self.quote_ccy)
                if base_dict:
                    self.as_of_date = last_dt
                    self.dao_source = str(res.source or "canonical_db")
                    self.data_source = "bloomberg" if "bloomberg" in self.dao_source.lower() else "canonical_daily_prices"
                    return curr_fwd, hist_pts, hist_spot, base_dict, quote_dict, hist_quote
        canonical_res = self._load_canonical_forward_snapshot()
        if canonical_res is not None:
            return canonical_res
        raise ValueError(f"No DAO market data available for {self.pair} ({self.base_ccy}/{self.quote_ccy})")

    def run_analysis(self):
        # 1-hour cache key to prevent repetitive Bloomberg fetches during session interaction
        import datetime as dt_mod
        cache_key = (self.pair, self.imply_leg, dt_mod.date.today(), dt_mod.datetime.now().hour)
        if cache_key in _run_analysis_cache:
            logger.info(f"Returning cached run_analysis for {self.pair}")
            cached_res = _run_analysis_cache[cache_key]
            self.df_res = cached_res['df_res']
            self.spot = cached_res['spot']
            self.as_of_date = cached_res.get('as_of_date')
            self.curve_slope = cached_res['curve_slope']
            self.slope_zscore = cached_res['slope_zscore']
            self.curve_signal = cached_res['curve_signal']
            self.data_source = cached_res.get('data_source', 'cached')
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
            'as_of_date': getattr(self, 'as_of_date', None),
            'curve_slope': self.curve_slope,
            'slope_zscore': self.slope_zscore,
            'curve_signal': self.curve_signal,
            'data_source': getattr(self, 'data_source', 'unknown'),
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
        import re
        from pandas.tseries.offsets import BDay

        target_ticker = f"{self.fwd_prefix}{target_tenor} Curncy"
        roll_ticker = f"{self.fwd_prefix}{roll_tenor} Curncy"

        logger.info(f"Roll Monitor: {self.pair} target={target_tenor} roll={roll_tenor}")

        end_dt = dt.date.today()
        start_dt = end_dt - dt.timedelta(days=lookback_days + 90)
        end_str = end_dt.strftime("%Y%m%d")
        start_str = start_dt.strftime("%Y%m%d")
        cand_target = [target_ticker, f"{self.fwd_prefix}+{target_tenor} Curncy"] if "+" not in target_ticker else [target_ticker]
        cand_roll = [roll_ticker, f"{self.fwd_prefix}+{roll_tenor} Curncy"] if "+" not in roll_ticker else [roll_ticker]
        all_roll_syms = tuple(dict.fromkeys([self.spot_ticker] + cand_target + cand_roll))
        res_roll = dao.market.ensure_history(all_roll_syms, start=start_dt, end=end_dt, fields=("close_price",), allow_ingest=True)
        df_hist = res_roll.data if getattr(res_roll, "data", None) is not None else pd.DataFrame()
        if getattr(self, "_cached_spot", None) is not None:
            self.spot = self._cached_spot
        elif not df_hist.empty and self.spot_ticker in df_hist.columns and not df_hist[self.spot_ticker].dropna().empty:
            self.spot = float(pd.to_numeric(df_hist[self.spot_ticker], errors="coerce").dropna().iloc[-1])
            self._cached_spot = self.spot
        else:
            self.spot = 1.0

        def _pick_series(cands: list[str]) -> pd.DataFrame:
            for c in cands:
                if (c, start_str, end_str) in self._bdh_cache:
                    cached = self._bdh_cache[(c, start_str, end_str)]
                    if cached is not None and not cached.empty:
                        return cached
                if not df_hist.empty and c in df_hist.columns and not df_hist[c].dropna().empty:
                    out = df_hist[[c]].dropna()
                    self._bdh_cache[(c, start_str, end_str)] = out
                    return out
            return pd.DataFrame()

        hist_target = _pick_series(cand_target)
        hist_roll = _pick_series(cand_roll)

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

        target_df = target_data.to_frame(name='quoted_pts')
        target_df.index = pd.to_datetime(target_df.index)
        
        target_df['spot_date'] = pd.to_datetime((target_df.index + BDay(2)).date)
        
        def add_tenor(d, tenor):
            match = re.match(r'(\d+)([WMY])', tenor)
            if match:
                val, unit = int(match.group(1)), match.group(2)
                if unit == 'W':
                    new_d = d + pd.Timedelta(days=val*7)
                elif unit == 'M':
                    new_d = d + pd.DateOffset(months=val)
                elif unit == 'Y':
                    new_d = d + pd.DateOffset(years=val)
                # roll to next business day if it lands on weekend
                if new_d.weekday() >= 5:
                    new_d = new_d + BDay(1)
                return new_d
            return d + BDay(1)

        target_df['period_end'] = pd.to_datetime(target_df['spot_date'].apply(lambda d: add_tenor(d, target_tenor)).dt.date)
        target_df['actual_days'] = (target_df['period_end'] - target_df['spot_date']).dt.days
        target_df = target_df[target_df['actual_days'] > 0]

        roll_df = roll_data.to_frame(name='roll_pts')
        roll_df.index = pd.to_datetime(roll_df.index)
        roll_df['tom_date'] = pd.to_datetime((roll_df.index + BDay(1)).date)
        
        roll_df = roll_df.sort_index().drop_duplicates(subset=['tom_date'], keep='first')
        roll_df = roll_df.sort_values('tom_date')
        
        roll_df['cum_pts'] = roll_df['roll_pts'].cumsum()
        roll_df['cum_rolls'] = 1
        roll_df['cum_rolls'] = roll_df['cum_rolls'].cumsum()

        spot_match = pd.merge_asof(
            target_df[['spot_date']].sort_values('spot_date'), 
            roll_df[['tom_date', 'cum_pts', 'cum_rolls']], 
            left_on='spot_date', right_on='tom_date', 
            direction='backward',
            allow_exact_matches=False
        ).fillna(0)

        end_match = pd.merge_asof(
            target_df[['period_end']].sort_values('period_end'), 
            roll_df[['tom_date', 'cum_pts', 'cum_rolls']], 
            left_on='period_end', right_on='tom_date', 
            direction='backward',
            allow_exact_matches=False
        ).fillna(0)

        target_df = target_df.reset_index()
        first_col = target_df.columns[0]
        target_df = target_df.rename(columns={first_col: "Entry Date"})
        
        spot_match = spot_match.rename(columns={'cum_pts': 'start_pts', 'cum_rolls': 'start_rolls'}).drop_duplicates('spot_date')
        end_match = end_match.rename(columns={'cum_pts': 'end_pts', 'cum_rolls': 'end_rolls'}).drop_duplicates('period_end')

        target_df = target_df.merge(spot_match[['spot_date', 'start_pts', 'start_rolls']], on='spot_date', how='left')
        target_df = target_df.merge(end_match[['period_end', 'end_pts', 'end_rolls']], on='period_end', how='left')

        target_df['realized_pts'] = target_df['end_pts'] - target_df['start_pts']
        target_df['N Roll Obs'] = target_df['end_rolls'] - target_df['start_rolls']
        
        target_df = target_df[target_df['N Roll Obs'] > 0].copy()

        max_roll_tom_date = roll_df['tom_date'].max()
        self._last_roll_date = max_roll_tom_date.date() if pd.notna(max_roll_tom_date) else None
        expected_rolls = (target_df['actual_days'] * (5.0 / 7.0)).clip(lower=1.0)
        roll_coverage = target_df['N Roll Obs'] / expected_rolls
        target_df['Roll Coverage (%)'] = (roll_coverage * 100.0).clip(upper=150.0).round(1)
        target_df['Is Complete'] = (target_df['period_end'] <= max_roll_tom_date) & (roll_coverage >= 0.65)

        target_df['Quoted Pts'] = target_df['quoted_pts']
        target_df['Realized Pts'] = target_df['realized_pts']
        
        target_df['Quoted Prem (%)'] = (target_df['Quoted Pts'] / self._scale() / self.spot) * (360.0 / target_df['actual_days']) * 100.0
        target_df['Realized Prem (%)'] = (target_df['Realized Pts'] / self._scale() / self.spot) * (360.0 / target_df['actual_days']) * 100.0
        target_df['Diff (bps)'] = (target_df['Realized Prem (%)'] - target_df['Quoted Prem (%)']) * 100
        target_df['Roll Adv (pts)'] = target_df['Quoted Pts'] - target_df['Realized Pts']

        results = target_df[[
            'Entry Date', 'spot_date', 'period_end', 'actual_days', 'N Roll Obs',
            'Roll Coverage (%)', 'Is Complete',
            'Quoted Pts', 'Quoted Prem (%)', 'Realized Pts', 'Realized Prem (%)',
            'Diff (bps)', 'Roll Adv (pts)'
        ]].copy()
        
        results.rename(columns={
            'spot_date': 'Spot Date',
            'period_end': 'Maturity Date',
            'actual_days': 'Days'
        }, inplace=True)

        for col in ['Quoted Pts', 'Quoted Prem (%)', 'Realized Pts', 'Realized Prem (%)', 'Roll Adv (pts)']:
            results[col] = results[col].round(4)
        results['Diff (bps)'] = results['Diff (bps)'].round(2)

        if results.empty:
            return pd.DataFrame()

        df = results.set_index('Entry Date').sort_index()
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

