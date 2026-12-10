"""Correlation helpers for the FX Volatility tab.

`compute_corr_matrix` is the single math function — it takes any dict of
named series and returns the standard (df_long, df_pivot) result.

Mode-specific data shaping (RV / IV / FwdVol / Cross-Universe) is done by
the four thin `_xxx_series` builders below.
"""
from __future__ import annotations

import logging
from typing import Optional

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


def compute_corr_matrix(
    series_dict: dict[str, pd.Series],
    lookback: int = 252,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Generic correlation matrix from a dict of named series.

    Correlates % changes of the series, not levels, to avoid contamination
    from co-movement within the same regime.

    Returns:
        df_long: columns [Pair 1, Pair 2, Hist Corr, Corr 30d, Corr 60d,
                  Corr 90d, 90d Z-score]
        df_pivot: N×N matrix indexed by series name
    """
    if len(series_dict) < 2:
        raise ValueError("Need at least 2 series for correlation.")

    # Align all series on the date index (inner join) and respect lookback window
    df = pd.concat(series_dict.values(), axis=1, join="inner").sort_index()
    df.columns = list(series_dict.keys())
    if lookback is not None and lookback > 0:
        df = df.tail(int(lookback) + 1)

    # Correlate log returns (or % changes if non-positive values exist), never levels
    clean_df = df.apply(pd.to_numeric, errors="coerce").dropna()
    if (clean_df > 0).all().all():
        returns = np.log(clean_df / clean_df.shift(1)).dropna()
    else:
        returns = clean_df.pct_change().dropna()

    # Hist correlation — full period
    hist_corr = returns.corr()

    def trailing_corr(p1: str, p2: str, window: int) -> float:
        sample = returns[[p1, p2]].dropna()
        if len(sample) < 2:
            return np.nan
        effective_window = min(window, len(sample))
        return float(sample.tail(effective_window).corr().loc[p1, p2])

    def trailing_corr_zscore(p1: str, p2: str) -> float:
        sample = returns[[p1, p2]].dropna()
        if len(sample) < 4:
            return 0.0
        effective_window = min(90, len(sample))
        rolling_corr = sample[p1].rolling(effective_window, min_periods=2).corr(sample[p2]).dropna()
        if len(rolling_corr) < 2:
            return 0.0
        baseline = rolling_corr.tail(min(252, len(rolling_corr)))
        std = baseline.std()
        if pd.isna(std) or std == 0:
            return 0.0
        return float((rolling_corr.iloc[-1] - baseline.mean()) / std)

    # Build long-form DataFrame
    pairs = list(series_dict.keys())
    rows = []
    for i, p1 in enumerate(pairs):
        for p2 in pairs[i + 1:]:
            rows.append({
                "Pair 1": p1,
                "Pair 2": p2,
                "Hist Corr": round(hist_corr.loc[p1, p2], 4),
                "Corr 30d": round(trailing_corr(p1, p2, 30), 4),
                "Corr 60d": round(trailing_corr(p1, p2, 60), 4),
                "Corr 90d": round(trailing_corr(p1, p2, 90), 4),
                "90d Z-score": round(trailing_corr_zscore(p1, p2), 4),
            })
    df_long = pd.DataFrame(rows)

    return df_long, hist_corr


# ── Series builders (one per mode) ───────────────────────────────────────────
# These functions contain zero math — they just shape data into a
# dict[str, pd.Series] and hand off to compute_corr_matrix.


def _rv_series(pairs: list[str], lookback: int) -> dict[str, pd.Series]:
    """1-month realized vol series per pair."""
    from src.risk.vol_analyzer import get_vol_analyzer
    rv = get_vol_analyzer().fetch_realized_vol(pairs, [1], lookback)
    return {p: rv[1][p] for p in pairs if p in rv[1].columns}


def _iv_series(pairs: list[str], tenor: int, lookback: int) -> dict[str, pd.Series]:
    """Implied vol series per pair at the chosen tenor."""
    from src.risk.vol_analyzer import get_vol_analyzer
    iv = get_vol_analyzer().fetch_implied_vol(pairs, [tenor], lookback)
    return {p: iv[tenor][p] for p in pairs if p in iv[tenor].columns}


def _spot_series(pairs: list[str], lookback: int) -> dict[str, pd.Series]:
    """Spot price series per pair."""
    from src.risk.vol_analyzer import get_vol_analyzer
    spot = get_vol_analyzer().fetch_spot(pairs, lookback)
    return {p: spot[p] for p in pairs if p in spot.columns}


def _fwdvol_series(
    pairs: list[str], tenors: list[int], lookback: int
) -> dict[str, pd.Series]:
    """One series per (pair, tenor) tuple. Term structure co-movement preserved."""
    # Lazy import — the curve_structure function lives in the analyzer, not the tab.
    from src.risk.vol_analyzer import get_vol_analyzer
    cv = get_vol_analyzer().compute_curve_structure(pairs, tenors, lookback=lookback)
    return {
        f"{p}_{t}M": cv.loc[(cv["pair"] == p) & (cv["tenor"] == t), "implied_vol"]
        for p in pairs for t in tenors
    }


def _cross_uni_series(
    pairs_a: list[str], pairs_b: list[str], lookback: int
) -> dict[str, pd.Series]:
    """One big series_dict spanning both universe pair lists (uses RV)."""
    s = _rv_series(pairs_a, lookback)
    s.update(_rv_series(pairs_b, lookback))
    return s


def _split_pair(pair: str) -> tuple[str, str]:
    clean = pair.replace(" Curncy", "").strip().upper()
    if len(clean) != 6:
        raise ValueError(f"Invalid FX pair {pair!r}")
    return clean[:3], clean[3:]


def _find_cross_pair(pair_1: str, pair_2: str, all_pairs: list[str]) -> tuple[str | None, bool]:
    """Locate the triangular cross pair and return ``(cross_pair, is_product)``.

    ``is_product`` is ``True`` when the cross rate is the product of the two legs
    (``quote_1 == base_2`` or ``base_1 == quote_2``, e.g., EURUSD * USDJPY = EURJPY),
    where ``Var(cross) = Var(p1) + Var(p2) + 2*rho*v1*v2``.
    ``is_product`` is ``False`` when the cross rate is the ratio of the two legs
    (``base_1 == base_2`` or ``quote_1 == quote_2``, e.g., USDJPY / USDCHF = CHFJPY),
    where ``Var(cross) = Var(p1) + Var(p2) - 2*rho*v1*v2``.
    Inverting the cross pair string (EURJPY vs JPYEUR) does NOT change ``Var(cross)``.
    """
    base_1, quote_1 = _split_pair(pair_1)
    base_2, quote_2 = _split_pair(pair_2)
    available = {p.replace(" Curncy", "").strip().upper() for p in all_pairs}

    candidates: list[tuple[str, bool]] = []
    if quote_1 == base_2:
        candidates.append((base_1 + quote_2, True))
        candidates.append((quote_2 + base_1, True))
    if base_1 == quote_2:
        candidates.append((base_2 + quote_1, True))
        candidates.append((quote_1 + base_2, True))
    if base_1 == base_2:
        candidates.append((quote_1 + quote_2, False))
        candidates.append((quote_2 + quote_1, False))
    if quote_1 == quote_2:
        candidates.append((base_1 + base_2, False))
        candidates.append((base_2 + base_1, False))

    for candidate, is_product in candidates:
        if candidate in available:
            return candidate, is_product
    return None, False


def _last_valid(series: pd.Series) -> float:
    clean = pd.to_numeric(series, errors="coerce").dropna()
    return float(clean.iloc[-1]) if not clean.empty else np.nan


def compute_implied_correlation(
    pairs: list[str],
    base_ccy: str = "USD",
    tenor: int = 3,
    lookback: int = 252,
    all_pairs: list[str] | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Estimate FX implied correlation from ATM vols using cross-pair triangulation."""
    selected = [p.replace(" Curncy", "").strip().upper() for p in pairs if p]
    universe = [p.replace(" Curncy", "").strip().upper() for p in (all_pairs or selected)]

    cross_pairs: list[str] = []
    pair_specs: list[tuple[str, str, str, bool]] = []
    for i, p1 in enumerate(selected):
        for p2 in selected[i + 1:]:
            cross, inverted = _find_cross_pair(p1, p2, universe)
            if cross:
                pair_specs.append((p1, p2, cross, inverted))
                cross_pairs.append(cross)

    needed_pairs = sorted(set(selected + cross_pairs))
    if not pair_specs or len(needed_pairs) < 3:
        empty = pd.DataFrame()
        return empty, empty, empty, empty

    from src.risk.vol_analyzer import get_vol_analyzer
    vol_analyzer = get_vol_analyzer()

    iv_by_tenor = vol_analyzer.fetch_implied_vol(needed_pairs, [tenor], lookback)
    spot_df = vol_analyzer.fetch_spot(selected, lookback)
    iv_df = iv_by_tenor.get(tenor, pd.DataFrame())
    if iv_df.empty:
        empty = pd.DataFrame()
        return empty, empty, empty, empty

    implied = pd.DataFrame(np.nan, index=selected, columns=selected, dtype=float)
    spread = pd.DataFrame(np.nan, index=selected, columns=selected, dtype=float)
    for pair in selected:
        implied.loc[pair, pair] = 1.0
        spread.loc[pair, pair] = 0.0

    hist_corr = pd.DataFrame(np.nan, index=selected, columns=selected, dtype=float)
    if spot_df is not None and not spot_df.empty:
        spot_series = {p: spot_df[p] for p in selected if p in spot_df.columns}
        if len(spot_series) >= 2:
            _, hist_corr = compute_corr_matrix(spot_series, lookback)

    rows = []
    for p1, p2, cross, is_product in pair_specs:
        if p1 not in iv_df.columns or p2 not in iv_df.columns or cross not in iv_df.columns:
            continue
        vol_1 = _last_valid(iv_df[p1])
        vol_2 = _last_valid(iv_df[p2])
        vol_cross = _last_valid(iv_df[cross])
        if not np.isfinite(vol_1) or not np.isfinite(vol_2) or not np.isfinite(vol_cross) or vol_1 == 0 or vol_2 == 0:
            continue

        if is_product:
            # cross = p1 * p2  =>  sigma_c^2 = sigma_1^2 + sigma_2^2 + 2 * rho * sigma_1 * sigma_2
            rho = (vol_cross ** 2 - vol_1 ** 2 - vol_2 ** 2) / (2.0 * vol_1 * vol_2)
        else:
            # cross = p1 / p2  =>  sigma_c^2 = sigma_1^2 + sigma_2^2 - 2 * rho * sigma_1 * sigma_2
            rho = (vol_1 ** 2 + vol_2 ** 2 - vol_cross ** 2) / (2.0 * vol_1 * vol_2)
        rho = round(float(np.clip(rho, -1.0, 1.0)), 4)
        realized = np.nan
        if p1 in hist_corr.index and p2 in hist_corr.columns:
            realized = float(hist_corr.loc[p1, p2])
        corr_spread = rho - realized if np.isfinite(realized) else np.nan

        implied.loc[p1, p2] = implied.loc[p2, p1] = rho
        spread.loc[p1, p2] = spread.loc[p2, p1] = corr_spread
        rows.append(
            {
                "Pair 1": p1,
                "Pair 2": p2,
                "Cross Pair": cross,
                "Implied Corr": rho,
                "Realized Corr": round(realized, 4) if np.isfinite(realized) else np.nan,
                "Spread (Im-Re)": round(corr_spread, 4) if np.isfinite(corr_spread) else np.nan,
            }
        )

    df_long = pd.DataFrame(rows)
    return df_long, implied.dropna(how="all").dropna(axis=1, how="all"), spread.dropna(how="all").dropna(axis=1, how="all"), hist_corr
