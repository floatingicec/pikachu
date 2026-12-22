# -*- coding: utf-8 -*-
"""Layer 1 MarketEnvironment: Immutable Canonical Market Snapshot & Shock Engine.

Loads curves, FX spots, FX volatility smiles, correlations, and commodity futures
strips ONCE from Unified DAO so every Layer 2 engine (Rates, FX, Commodities, Vol)
prices off the exact same market state — and supports zero-DB-overhead `.bump(...)`
shocks for cross-asset scenarios, Entropy Pooling, and finite-difference Greeks.

Strictly Zero-Mock: missing instruments/curves are omitted rather than fabricated.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import datetime as dt
import json
import logging
import math
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
from sqlalchemy import text

from src.data import dao
from src.data.access.types import AccessPolicy
from src.pricing.common.calendars import split_fx_pair

logger = logging.getLogger(__name__)

# Canonical currency -> preferred curve_key lookup order in curve_objects
CCY_CURVE_PRIORITY: Dict[str, Tuple[str, ...]] = {
    "USD": ("USD_SOFR_OIS", "USD-OIS", "USD-IRS"),
    "SGD": ("SGD-OIS", "SGD-OFFSHORE"),
    "EUR": ("EUR-OIS", "EUR-IRS"),
    "JPY": ("JPY-OIS", "JPY-IRS"),
    "GBP": ("GBP-OIS", "GBP-IRS"),
    "AUD": ("AUD-OIS", "AUD-IRS"),
    "CHF": ("CHF-OIS", "CHF-IRS"),
    "CAD": ("CAD-OIS", "CAD-IRS"),
    "NZD": ("NZD-OIS", "NZD-IRS"),
    "CNH": ("CNH-OFFSHORE", "CNY-IRS"),
    "CNY": ("CNY-IRS", "CNH-OFFSHORE"),
    "HKD": ("HKD-IRS", "HKD-OIS"),
    "KRW": ("KRW-IRS",),
    "TWD": ("TWD-IRS",),
    "MYR": ("MYR-IRS", "MYR-OFFSHORE"),
    "THB": ("THB-IRS",),
    "INR": ("INR-OIS", "INR-IRS"),
}

TENOR_TO_YEARS: Dict[str, float] = {
    "ON": 1.0 / 365.0,
    "TN": 2.0 / 365.0,
    "1W": 7.0 / 365.0,
    "2W": 14.0 / 365.0,
    "1M": 1.0 / 12.0,
    "2M": 2.0 / 12.0,
    "3M": 0.25,
    "6M": 0.50,
    "9M": 0.75,
    "12M": 1.0,
    "1Y": 1.0,
    "18M": 1.5,
    "2Y": 2.0,
    "3Y": 3.0,
    "4Y": 4.0,
    "5Y": 5.0,
    "7Y": 7.0,
    "10Y": 10.0,
    "15Y": 15.0,
    "20Y": 20.0,
    "30Y": 30.0,
}

_TENOR_MONTHS_TO_CODE: Dict[int, str] = {
    1: "1M",
    2: "2M",
    3: "3M",
    6: "6M",
    9: "9M",
    12: "1Y",
}


def _parse_tenor_years(tenor: str) -> Optional[float]:
    t = str(tenor or "").strip().upper()
    if t in TENOR_TO_YEARS:
        return TENOR_TO_YEARS[t]
    try:
        if t.endswith("Y"):
            return float(t[:-1])
        if t.endswith("M"):
            return float(t[:-1]) / 12.0
        if t.endswith("W"):
            return float(t[:-1]) * 7.0 / 365.0
        if t.endswith("D"):
            return float(t[:-1]) / 365.0
    except ValueError:
        return None
    return None


def _norm_pair(pair: str) -> str:
    b, q = split_fx_pair(pair)
    return f"{b}{q}"


@dataclass(frozen=True)
class MarketEnvironment:
    """Immutable point-in-time snapshot of cross-asset market data.

    Units:
      - ``curves``: ``{curve_key: {tenor_str: rate_in_percent}}`` (e.g., ``4.25`` for 4.25%)
      - ``fx_spots``: ``{pair6: spot_rate}`` (e.g., ``{"EURUSD": 1.0850, "USDJPY": 153.50}``)
      - ``fx_smiles``: ``{(pair6, tenor_months): {"atm": dec, "rr25": dec, "bf25": dec, "rr10": dec, "bf10": dec}}``
      - ``fx_correlations``: ``{(pair1, pair2): rho}``
      - ``commodity_curves``: ``{prefix: [(contract_idx, price), ...]}`` (e.g., ``"GC"``, ``"CL"``)
      - ``commodity_vols``: ``{prefix: annualized_decimal_vol}``
    """

    as_of_date: dt.date
    curves: Dict[str, Dict[str, float]] = field(default_factory=dict)
    fx_spots: Dict[str, float] = field(default_factory=dict)
    fx_smiles: Dict[Tuple[str, int], Dict[str, float]] = field(default_factory=dict)
    fx_correlations: Dict[Tuple[str, str], float] = field(default_factory=dict)
    commodity_curves: Dict[str, List[Tuple[int, float]]] = field(default_factory=dict)
    commodity_vols: Dict[str, float] = field(default_factory=dict)
    metadata: Dict[str, Any] = field(default_factory=dict)

    # ------------------------------------------------------------------
    # Accessors
    # ------------------------------------------------------------------

    def resolve_curve_key(self, ccy_or_key: str) -> Optional[str]:
        """Resolve either an explicit curve_key ('USD_SOFR_OIS') or currency ('USD')."""
        key = str(ccy_or_key or "").strip().upper()
        if key in self.curves and self.curves[key]:
            return key
        for cand in CCY_CURVE_PRIORITY.get(key, ()):
            if cand in self.curves and self.curves[cand]:
                return cand
        return None

    def get_rate(self, ccy_or_key: str, tenor_years: float) -> Optional[float]:
        """Interpolate continuously/par rate in **decimal** (e.g. 0.0425) from canonical curve."""
        ckey = self.resolve_curve_key(ccy_or_key)
        if ckey is None:
            return None
        pts: List[Tuple[float, float]] = []
        for t_str, val in self.curves[ckey].items():
            ty = _parse_tenor_years(t_str)
            if ty is not None and val is not None and math.isfinite(float(val)):
                pts.append((ty, float(val)))
        if not pts:
            return None
        pts.sort(key=lambda x: x[0])
        xs = np.array([p[0] for p in pts], dtype=float)
        ys = np.array([p[1] for p in pts], dtype=float)
        rate_pct = float(np.interp(float(tenor_years), xs, ys))
        return rate_pct / 100.0

    def get_fx_spot(self, pair: str) -> Optional[float]:
        """Lookup FX spot for ``pair`` (supports direct, inverted, and USD-cross triangulation)."""
        base, quote = split_fx_pair(pair)
        if base == quote:
            return 1.0
        p6 = f"{base}{quote}"
        if p6 in self.fx_spots and math.isfinite(self.fx_spots[p6]) and self.fx_spots[p6] > 0:
            return float(self.fx_spots[p6])
        inv = f"{quote}{base}"
        if inv in self.fx_spots and math.isfinite(self.fx_spots[inv]) and self.fx_spots[inv] > 0:
            return 1.0 / float(self.fx_spots[inv])
        # Triangulate via USD
        if base != "USD" and quote != "USD":
            b_usd = self.get_fx_rate_to_usd(base)
            q_usd = self.get_fx_rate_to_usd(quote)
            if b_usd is not None and q_usd is not None and q_usd > 0:
                return float(b_usd / q_usd)
        return None

    def get_fx_rate_to_usd(self, ccy: str) -> Optional[float]:
        """Return USD per 1 unit of ``ccy`` (e.g. USD->1.0, EUR->1.08, JPY->1/153)."""
        c = str(ccy or "USD").strip().upper()[:3]
        if c == "USD":
            return 1.0
        direct = f"{c}USD"
        if direct in self.fx_spots and math.isfinite(self.fx_spots[direct]) and self.fx_spots[direct] > 0:
            return float(self.fx_spots[direct])
        inv = f"USD{c}"
        if inv in self.fx_spots and math.isfinite(self.fx_spots[inv]) and self.fx_spots[inv] > 0:
            return 1.0 / float(self.fx_spots[inv])
        return None

    def get_fx_smile(self, pair: str, tenor_months: int) -> Optional[Dict[str, float]]:
        p6 = _norm_pair(pair)
        exact = self.fx_smiles.get((p6, int(tenor_months)))
        if exact is not None:
            return dict(exact)
        # Fallback to nearest available tenor for this pair if present
        avail = sorted((m, d) for (p, m), d in self.fx_smiles.items() if p == p6)
        if not avail:
            return None
        nearest = min(avail, key=lambda x: abs(x[0] - int(tenor_months)))
        return dict(nearest[1])

    def get_fx_correlation(self, pair1: str, pair2: str) -> Optional[float]:
        p1, p2 = _norm_pair(pair1), _norm_pair(pair2)
        if p1 == p2:
            return 1.0
        if (p1, p2) in self.fx_correlations:
            return float(self.fx_correlations[(p1, p2)])
        if (p2, p1) in self.fx_correlations:
            return float(self.fx_correlations[(p2, p1)])
        return None

    def get_commodity_price(self, symbol: str, contract_index: int = 0) -> Optional[float]:
        sym = str(symbol or "").strip().upper()
        strip = self.commodity_curves.get(sym)
        if not strip:
            return None
        for idx, px in strip:
            if idx == int(contract_index) and math.isfinite(px) and px > 0:
                return float(px)
        if 0 <= int(contract_index) < len(strip):
            px = strip[int(contract_index)][1]
            return float(px) if (math.isfinite(px) and px > 0) else None
        return None

    def get_commodity_vol(self, symbol: str) -> Optional[float]:
        sym = str(symbol or "").strip().upper()
        v = self.commodity_vols.get(sym)
        if v is not None and math.isfinite(float(v)) and float(v) > 0:
            return float(v)
        return None

    # ------------------------------------------------------------------
    # Pure In-Memory Scenario / Greek Bumping (Zero DB Calls)
    # ------------------------------------------------------------------

    def bump(
        self,
        *,
        rates_bp: Optional[Mapping[str, float]] = None,
        fx_pct: Optional[Mapping[str, float]] = None,
        vol_pts: Optional[Mapping[str, float]] = None,
        corr_shift: float = 0.0,
        commodity_pct: Optional[Mapping[str, float]] = None,
        commodity_vol_pts: Optional[Mapping[str, float]] = None,
        dt_days: int = 0,
    ) -> "MarketEnvironment":
        """Return a new shocked ``MarketEnvironment`` without mutating self.

        Parameters
        ----------
        rates_bp : mapping of ``curve_key_or_ccy_or_"ALL" -> parallel shift in bps``
            e.g. ``{"USD": +50.0}`` shifts USD curve(s) up by +0.50% (+50 bps).
        fx_pct : mapping of ``pair6_or_"ALL" -> relative shift (decimal)``
            e.g. ``{"USDJPY": +0.02}`` shocks USDJPY spot by +2%.
        vol_pts : mapping of ``pair6_or_"ALL" -> ATM vol shift in vol points (%)``
            e.g. ``{"USDJPY": +1.5}`` shifts ATM vol by +0.015 (+1.5 vol pts).
        corr_shift : float
            Additive shift to stored FX correlations, clipped to ``[-0.99, +0.99]``.
        commodity_pct : mapping of ``symbol_or_"ALL" -> relative price shift (decimal)``
        commodity_vol_pts : mapping of ``symbol_or_"ALL" -> vol shift in vol points (%)``
        dt_days : int
            Calendar days to roll ``as_of_date`` forward (for Theta attribution).
        """
        new_date = self.as_of_date + dt.timedelta(days=int(dt_days))

        # 1. Curves
        r_map = {str(k).strip().upper(): float(v) for k, v in (rates_bp or {}).items()}
        r_all = r_map.get("ALL", 0.0)
        new_curves: Dict[str, Dict[str, float]] = {}
        for ckey, tenors in self.curves.items():
            ccy_prefix = ckey.split("-")[0].split("_")[0].upper()
            shift_bp = r_all + r_map.get(ckey.upper(), 0.0) + (
                r_map.get(ccy_prefix, 0.0) if ccy_prefix != ckey.upper() else 0.0
            )
            shift_pct = shift_bp / 100.0
            new_curves[ckey] = {t: float(v) + shift_pct for t, v in tenors.items()}

        # 2. FX Spots
        f_map = {
            ("ALL" if str(k).strip().upper() == "ALL" else _norm_pair(k)): float(v)
            for k, v in (fx_pct or {}).items()
        }
        f_all = f_map.get("ALL", 0.0)
        new_spots: Dict[str, float] = {}
        for p6, sp in self.fx_spots.items():
            rel = f_all + f_map.get(p6, 0.0)
            new_spots[p6] = max(float(sp) * (1.0 + rel), 1e-8)

        # 3. FX Vol Smiles (parallel shift to ATM vol in decimal; vol_pts=1.0 -> +0.01)
        v_map = {
            ("ALL" if str(k).strip().upper() == "ALL" else _norm_pair(k)): float(v)
            for k, v in (vol_pts or {}).items()
        }
        v_all = v_map.get("ALL", 0.0)
        new_smiles: Dict[Tuple[str, int], Dict[str, float]] = {}
        for (p6, m), sm in self.fx_smiles.items():
            dv = (v_all + v_map.get(p6, 0.0)) / 100.0
            ns = dict(sm)
            if "atm" in ns and ns["atm"] is not None:
                ns["atm"] = max(float(ns["atm"]) + dv, 1e-4)
            new_smiles[(p6, m)] = ns

        # 4. Correlations
        new_corrs = {
            k: float(np.clip(float(v) + float(corr_shift), -0.99, 0.99))
            for k, v in self.fx_correlations.items()
        }

        # 5. Commodities
        c_map = {str(k).strip().upper(): float(v) for k, v in (commodity_pct or {}).items()}
        c_all = c_map.get("ALL", 0.0)
        new_comm_curves: Dict[str, List[Tuple[int, float]]] = {}
        for sym, strip in self.commodity_curves.items():
            rel = c_all + c_map.get(sym.upper(), 0.0)
            new_comm_curves[sym] = [(idx, max(float(px) * (1.0 + rel), 1e-8)) for idx, px in strip]

        cv_map = {str(k).strip().upper(): float(v) for k, v in (commodity_vol_pts or {}).items()}
        cv_all = cv_map.get("ALL", 0.0)
        new_comm_vols: Dict[str, float] = {}
        for sym, v in self.commodity_vols.items():
            dv = (cv_all + cv_map.get(sym.upper(), 0.0)) / 100.0
            new_comm_vols[sym] = max(float(v) + dv, 1e-4)

        return MarketEnvironment(
            as_of_date=new_date,
            curves=new_curves,
            fx_spots=new_spots,
            fx_smiles=new_smiles,
            fx_correlations=new_corrs,
            commodity_curves=new_comm_curves,
            commodity_vols=new_comm_vols,
            metadata={**self.metadata, "bumped": True},
        )

    # ------------------------------------------------------------------
    # Canonical Unified DAO Loader (Single Snapshot Query)
    # ------------------------------------------------------------------

    @classmethod
    def from_dao(
        cls,
        as_of_date: Optional[dt.date] = None,
        *,
        pairs: Sequence[str] = ("EURUSD", "USDJPY", "USDCNH", "USDSGD", "GBPUSD", "AUDUSD"),
        tenor_months: Sequence[int] = (1, 3, 6, 12),
        curve_keys: Sequence[str] = (
            "USD_SOFR_OIS",
            "USD-OIS",
            "SGD-OIS",
            "SGD-OFFSHORE",
            "EUR-OIS",
            "JPY-OIS",
            "GBP-OIS",
            "AUD-OIS",
            "CNH-OFFSHORE",
        ),
        commodities: Sequence[str] = ("GC", "CL", "HG", "SI"),
        data_access=None,
        allow_ingest: bool = True,
    ) -> "MarketEnvironment":
        """Build an immutable ``MarketEnvironment`` from canonical Unified DAO tables."""
        end_dt = as_of_date or dt.date.today()
        if isinstance(end_dt, dt.datetime):
            end_dt = end_dt.date()
        da = data_access or dao

        # 1. Load latest canonical curves <= as_of_date from curve_objects
        curves: Dict[str, Dict[str, float]] = {}
        curve_dates: Dict[str, str] = {}
        try:
            with da.canonical_connection() as conn:
                for ck in curve_keys:
                    row = conn.execute(
                        text(
                            "SELECT as_of_date, tenor_rates FROM curve_objects "
                            "WHERE curve_key = :ck AND as_of_date <= :d "
                            "ORDER BY as_of_date DESC LIMIT 1"
                        ),
                        {"ck": ck, "d": end_dt},
                    ).fetchone()
                    if row and row[1]:
                        raw = json.loads(row[1]) if isinstance(row[1], str) else row[1]
                        parsed = {
                            str(k).strip().upper(): float(v)
                            for k, v in raw.items()
                            if v is not None and math.isfinite(float(v))
                        }
                        if parsed:
                            curves[ck] = parsed
                            curve_dates[ck] = str(row[0])
        except Exception as exc:
            logger.debug("MarketEnvironment curve_objects load degraded: %s", exc)

        # 2. Load FX spots, FX smile pillars, and Commodity front curves in ONE DAO batch
        norm_pairs = [_norm_pair(p) for p in pairs]
        symbols: List[str] = []
        for p6 in norm_pairs:
            symbols.append(f"{p6} Curncy")
            for m in tenor_months:
                tc = _TENOR_MONTHS_TO_CODE.get(int(m))
                if tc:
                    symbols.extend([
                        f"{p6}V{tc} Curncy",
                        f"{p6}25R{tc} Curncy",
                        f"{p6}25B{tc} Curncy",
                        f"{p6}10R{tc} Curncy",
                        f"{p6}10B{tc} Curncy",
                    ])
        for comm in commodities:
            c_up = str(comm).strip().upper()
            for idx in range(1, 5):
                symbols.append(f"{c_up}{idx} Comdty")

        latest_px: Dict[str, float] = {}
        hist_series: Dict[str, pd.Series] = {}
        try:
            from src.data.access.live_helpers import load_live_history
            start_dt = end_dt - dt.timedelta(days=120)
            res = load_live_history(
                da,
                symbols=tuple(dict.fromkeys(symbols)),
                start=start_dt,
                end=end_dt,
                fields=("close_price",),
                as_of=end_dt if (as_of_date is not None and end_dt < dt.date.today()) else None,
                allow_ingest=bool(allow_ingest),
            )
            frame = res.data if getattr(res, "data", None) is not None else res.require_usable()
            if isinstance(frame, pd.DataFrame) and not frame.empty:
                if {"symbol", "close_price"}.issubset(frame.columns):
                    work = (
                        frame.dropna(subset=["close_price"]).sort_values("trade_date")
                        if "trade_date" in frame.columns
                        else frame.dropna(subset=["close_price"])
                    )
                    for sym, grp in work.groupby("symbol"):
                        s = pd.to_numeric(grp["close_price"], errors="coerce").dropna()
                        if not s.empty:
                            latest_px[str(sym)] = float(s.iloc[-1])
                            if "trade_date" in grp.columns:
                                ts = (
                                    pd.Series(s.values, index=pd.to_datetime(grp.loc[s.index, "trade_date"]))
                                    .groupby(level=0)
                                    .last()
                                    .sort_index()
                                )
                                hist_series[str(sym)] = ts
                else:
                    # Wide DataFrame indexed by datetime with one column per symbol
                    work = frame.sort_index()
                    for col in work.columns:
                        s = pd.to_numeric(work[col], errors="coerce").dropna()
                        if not s.empty:
                            latest_px[str(col)] = float(s.iloc[-1])
                            hist_series[str(col)] = s
        except Exception as exc:
            logger.debug("MarketEnvironment market.history load degraded: %s", exc)

        # Populate FX spots & smiles
        fx_spots: Dict[str, float] = {}
        fx_smiles: Dict[Tuple[str, int], Dict[str, float]] = {}
        for p6 in norm_pairs:
            sp = latest_px.get(f"{p6} Curncy")
            if sp is not None and math.isfinite(sp) and sp > 0:
                fx_spots[p6] = float(sp)
            for m in tenor_months:
                tc = _TENOR_MONTHS_TO_CODE.get(int(m))
                if not tc:
                    continue
                atm = latest_px.get(f"{p6}V{tc} Curncy")
                if atm is not None and math.isfinite(atm) and atm > 0:
                    sm: Dict[str, float] = {"atm": float(atm) / 100.0}
                    for key, tkr in (
                        ("rr25", f"{p6}25R{tc} Curncy"),
                        ("bf25", f"{p6}25B{tc} Curncy"),
                        ("rr10", f"{p6}10R{tc} Curncy"),
                        ("bf10", f"{p6}10B{tc} Curncy"),
                    ):
                        val = latest_px.get(tkr)
                        if val is not None and math.isfinite(val):
                            sm[key] = float(val) / 100.0
                    fx_smiles[(p6, int(m))] = sm

        # Populate pairwise empirical 3M FX correlations (for Dual Digitals)
        fx_correlations: Dict[Tuple[str, str], float] = {}
        for i, p1 in enumerate(norm_pairs):
            s1 = hist_series.get(f"{p1} Curncy")
            if s1 is None or len(s1) < 20:
                continue
            r1 = np.log(s1 / s1.shift(1)).dropna()
            for p2 in norm_pairs[i + 1 :]:
                s2 = hist_series.get(f"{p2} Curncy")
                if s2 is None or len(s2) < 20:
                    continue
                r2 = np.log(s2 / s2.shift(1)).dropna()
                joined = pd.concat([r1.rename("a"), r2.rename("b")], axis=1).dropna().tail(63)
                if len(joined) >= 15:
                    rho = float(joined["a"].corr(joined["b"]))
                    if math.isfinite(rho):
                        fx_correlations[(p1, p2)] = float(np.clip(rho, -0.99, 0.99))

        # Populate commodity strips & realized 60d annualized vol
        commodity_curves: Dict[str, List[Tuple[int, float]]] = {}
        commodity_vols: Dict[str, float] = {}
        for comm in commodities:
            c_up = str(comm).strip().upper()
            strip: List[Tuple[int, float]] = []
            for idx in range(4):
                px = latest_px.get(f"{c_up}{idx + 1} Comdty")
                if px is not None and math.isfinite(px) and px > 0:
                    strip.append((idx, float(px)))
            if strip:
                commodity_curves[c_up] = strip
            s_front = hist_series.get(f"{c_up}1 Comdty")
            if s_front is not None and len(s_front) >= 20:
                rets = np.log(s_front / s_front.shift(1)).dropna().tail(63)
                if len(rets) >= 15:
                    rv = float(rets.std(ddof=1) * math.sqrt(252.0))
                    if math.isfinite(rv) and rv > 0:
                        commodity_vols[c_up] = rv

        return cls(
            as_of_date=end_dt,
            curves=curves,
            fx_spots=fx_spots,
            fx_smiles=fx_smiles,
            fx_correlations=fx_correlations,
            commodity_curves=commodity_curves,
            commodity_vols=commodity_vols,
            metadata={"source": "unified_dao", "curve_dates": curve_dates},
        )
