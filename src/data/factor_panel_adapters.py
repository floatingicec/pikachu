"""Multi-asset Unified DAO factor & return panel adapters for Pillar 1 Factor Basket Lab.

Constructs aligned, leak-free ``AssetFactorPanel`` objects across 5 asset
classes (``FX``, ``Rates``, ``Equities``, ``Commodities``,
``Credit / Cross-Asset``) and custom symbol lists, reading strictly from
canonical MariaDB ``daily_prices`` via Unified DAO (zero network/BBG calls at
query time).

Strictly Zero-Mock: returns ``DataStatus.UNAVAILABLE`` with empty panels when
real DAO history is missing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
import logging
from typing import Any, Optional, Sequence

import numpy as np
import pandas as pd

from src.data import unified_dao
from src.data.access.types import AccessPolicy, DataStatus
from src.data.fx_tot_loader import (
    CTOT_UNIVERSE,
    EXTENDED_FX_SPOT_SWAP,
    _read_dao_readonly,
    _to_wide_numeric,
    load_relative_tot_panel,
    load_tot_panel,
)
from src.pricing.fx_forward_pricer import FXForwardPricer

logger = logging.getLogger(__name__)

ASSET_CLASS_OPTIONS: list[str] = [
    "FX",
    "Rates",
    "Equities",
    "Commodities",
    "Credit / Cross-Asset",
]

# Verified live MariaDB rates instruments (yield series with duration, plus Treasury ETFs)
_RATES_SPECS: dict[str, dict[str, Any]] = {
    "US 2Y": {"symbol": "USGG2YR Index", "ccy": "USD", "is_yield": True, "duration": 1.9},
    "US 5Y": {"symbol": "USGG5YR Index", "ccy": "USD", "is_yield": True, "duration": 4.5},
    "US 10Y": {"symbol": "USGG10YR Index", "ccy": "USD", "is_yield": True, "duration": 8.2},
    "US 30Y": {"symbol": "USGG30YR Index", "ccy": "USD", "is_yield": True, "duration": 16.5},
    "DE 10Y": {"symbol": "GDBR10 Index", "ccy": "EUR", "is_yield": True, "duration": 8.5},
    "UK 10Y": {"symbol": "GUKG10 Index", "ccy": "GBP", "is_yield": True, "duration": 8.2},
    "JP 10Y": {"symbol": "GJGB10 Index", "ccy": "JPY", "is_yield": True, "duration": 8.8},
    "AU 10Y": {"symbol": "GACGB10 Index", "ccy": "AUD", "is_yield": True, "duration": 8.2},
    "CA 10Y": {"symbol": "GCAN10YR Index", "ccy": "CAD", "is_yield": True, "duration": 8.2},
    "CN 10Y": {"symbol": "GCNY10YR Index", "ccy": "CNY", "is_yield": True, "duration": 8.5},
    "EU 10Y Swap": {"symbol": "EUSA10 Curncy", "ccy": "EUR", "is_yield": True, "duration": 8.5},
}

_EQUITY_SPECS: dict[str, dict[str, str]] = {
    "SPX": {"symbol": "SPX Index", "ccy": "USD", "yield_sym": "USGG10YR Index"},
    "NDX": {"symbol": "NDX Index", "ccy": "USD", "yield_sym": "USGG10YR Index"},
    "RTY": {"symbol": "RTY Index", "ccy": "USD", "yield_sym": "USGG10YR Index"},
    "SX5E": {"symbol": "SX5E Index", "ccy": "EUR", "yield_sym": "GDBR10 Index"},
    "DAX": {"symbol": "DAX Index", "ccy": "EUR", "yield_sym": "GDBR10 Index"},
    "CAC": {"symbol": "CAC Index", "ccy": "EUR", "yield_sym": "GDBR10 Index"},
    "UKX": {"symbol": "UKX Index", "ccy": "GBP", "yield_sym": "GUKG10 Index"},
    "NKY": {"symbol": "NKY Index", "ccy": "JPY", "yield_sym": "GJGB10 Index"},
    "KOSPI": {"symbol": "KOSPI Index", "ccy": "KRW", "yield_sym": "USGG10YR Index"},
    "HSI": {"symbol": "HSI Index", "ccy": "CNY", "yield_sym": "GCNY10YR Index"},
    "SHCOMP": {"symbol": "SHCOMP Index", "ccy": "CNY", "yield_sym": "GCNY10YR Index"},
    "AS51": {"symbol": "AS51 Index", "ccy": "AUD", "yield_sym": "GACGB10 Index"},
    "STI": {"symbol": "STI Index", "ccy": "SGD", "yield_sym": "USGG10YR Index"},
    "TWSE": {"symbol": "TWSE Index", "ccy": "TWD", "yield_sym": "USGG10YR Index"},
    "NIFTY": {"symbol": "NIFTY Index", "ccy": "INR", "yield_sym": "USGG10YR Index"},
}

_COMMODITY_SPECS: dict[str, dict[str, Any]] = {
    "WTI (CL1)": {"f1": "CL1 Comdty", "f2": "CL2 Comdty", "sector": "Energy"},
    "Brent (CO1)": {"f1": "CO1 Comdty", "f2": "CO2 Comdty", "sector": "Energy"},
    "NatGas (NG1)": {"f1": "NG1 Comdty", "f2": "NG2 Comdty", "sector": "Energy"},
    "Gold (GC1)": {"f1": "GC1 Comdty", "f2": None, "sector": "Precious Metals"},
    "Silver (SI1)": {"f1": "SI1 Comdty", "f2": "SI2 Comdty", "sector": "Precious Metals"},
    "Copper (HG1)": {"f1": "HG1 Comdty", "f2": "HG2 Comdty", "sector": "Base Metals"},
    "SoyOil (BO1)": {"f1": "BO1 Comdty", "f2": None, "sector": "Agriculture"},
    "Corn (C 1)": {"f1": "C 1 Comdty", "f2": None, "sector": "Agriculture"},
    "Cocoa (CC1)": {"f1": "CC1 Comdty", "f2": None, "sector": "Softs"},
    "Cotton (CT1)": {"f1": "CT1 Comdty", "f2": None, "sector": "Softs"},
}

_CREDIT_CROSS_ASSET_SPECS: dict[str, dict[str, str]] = {
    "HYG (US HY)": {"symbol": "HYG US Equity", "group": "Credit"},
    "LQD (US IG)": {"symbol": "LQD US Equity", "group": "Credit"},
    "AGG (US Agg)": {"symbol": "AGG US Equity", "group": "Credit"},
    "BND (Total Bond)": {"symbol": "BND US Equity", "group": "Rates ETF"},
    "TLT (20Y+ Tsy)": {"symbol": "TLT US Equity", "group": "Rates ETF"},
    "IEF (7-10Y Tsy)": {"symbol": "IEF US Equity", "group": "Rates ETF"},
    "SHY (1-3Y Tsy)": {"symbol": "SHY US Equity", "group": "Rates ETF"},
    "SPX": {"symbol": "SPX Index", "group": "Equities"},
    "Gold (GC1)": {"symbol": "GC1 Comdty", "group": "Commodities"},
    "WTI (CL1)": {"symbol": "CL1 Comdty", "group": "Commodities"},
    "Copper (HG1)": {"symbol": "HG1 Comdty", "group": "Commodities"},
    "EURUSD": {"symbol": "EURUSD Curncy", "group": "FX"},
    "USDJPY": {"symbol": "USDJPY Curncy", "group": "FX"},
}


@dataclass
class AssetFactorPanel:
    """Standardized cross-sectional asset return, volatility, and factor signal container."""

    asset_class: str
    assets: list[str]
    total_ret: pd.DataFrame
    price_ret: pd.DataFrame
    carry_ret: pd.DataFrame
    vol_21d: pd.DataFrame
    signals: dict[str, pd.DataFrame]
    metadata: dict[str, dict[str, Any]]
    as_of: str
    data_status: DataStatus
    warnings: list[str] = field(default_factory=list)


def _unavailable_panel(asset_class: str, warning: str) -> AssetFactorPanel:
    return AssetFactorPanel(
        asset_class=asset_class,
        assets=[],
        total_ret=pd.DataFrame(),
        price_ret=pd.DataFrame(),
        carry_ret=pd.DataFrame(),
        vol_21d=pd.DataFrame(),
        signals={},
        metadata={},
        as_of="",
        data_status=DataStatus.UNAVAILABLE,
        warnings=[warning],
    )


def _compounded_return(ret_df: pd.DataFrame, window: int, min_periods: int = 21) -> pd.DataFrame:
    safe_log = np.log1p(ret_df.clip(lower=-0.95, upper=5.0))
    return np.expm1(safe_log.rolling(window=window, min_periods=min_periods).sum())


def _sanitize_signal_frame(sig_df: pd.DataFrame, index: pd.Index, assets: list[str]) -> pd.DataFrame:
    if sig_df is None or sig_df.empty:
        return pd.DataFrame(np.nan, index=index, columns=assets, dtype=float)
    aligned = sig_df.reindex(index=index, columns=assets).apply(pd.to_numeric, errors="coerce")
    return aligned.replace([np.inf, -np.inf], np.nan)


def _finalize_panel(
    *,
    asset_class: str,
    assets: list[str],
    price_ret: pd.DataFrame,
    carry_ret: pd.DataFrame,
    signals: dict[str, pd.DataFrame],
    metadata: dict[str, dict[str, Any]],
    warnings: list[str],
) -> AssetFactorPanel:
    if not assets or price_ret.empty:
        return _unavailable_panel(asset_class, f"No canonical return history available for {asset_class}.")

    total_ret = (price_ret[assets] + carry_ret[assets]).replace([np.inf, -np.inf], np.nan)
    # Require >= 2 active assets on a date so cross-sectional ranking is meaningful
    valid_mask = total_ret.notna().sum(axis=1) >= min(2, len(assets))
    total_ret = total_ret.loc[valid_mask].copy()
    if len(total_ret) < 60:
        return _unavailable_panel(asset_class, f"Insufficient aligned history ({len(total_ret)} rows) for {asset_class}.")

    price_aligned = price_ret.reindex(index=total_ret.index, columns=assets).replace([np.inf, -np.inf], np.nan)
    carry_aligned = carry_ret.reindex(index=total_ret.index, columns=assets).replace([np.inf, -np.inf], np.nan)
    vol_21d = (
        total_ret.rolling(window=21, min_periods=10).std() * np.sqrt(252.0)
    ).replace([np.inf, -np.inf], np.nan)

    clean_signals: dict[str, pd.DataFrame] = {}
    for sig_name, sig_df in signals.items():
        clean = _sanitize_signal_frame(sig_df, total_ret.index, assets)
        if clean.notna().any().any():
            clean_signals[sig_name] = clean

    as_of = pd.Timestamp(total_ret.index.max()).strftime("%Y-%m-%d")
    status = DataStatus.VALID if len(assets) >= 4 else DataStatus.DEGRADED
    return AssetFactorPanel(
        asset_class=asset_class,
        assets=assets,
        total_ret=total_ret,
        price_ret=price_aligned,
        carry_ret=carry_aligned,
        vol_21d=vol_21d,
        signals=clean_signals,
        metadata=metadata,
        as_of=as_of,
        data_status=status,
        warnings=warnings,
    )


def _build_fx_panel(
    lookback_days: int,
    diff_horizon_days: int,
    access: Any,
) -> AssetFactorPanel:
    end_d = date.today()
    start_d = end_d - timedelta(days=lookback_days + 260)
    symbols = tuple(sorted({s for pair_syms in EXTENDED_FX_SPOT_SWAP.values() for s in pair_syms}))
    wide = _read_dao_readonly(access, symbols, start_d, end_d)
    if wide.empty:
        return _unavailable_panel("FX", "Canonical FX spot & swap history unavailable.")

    spot_cols: dict[str, pd.Series] = {}
    carry_bps_cols: dict[str, pd.Series] = {}
    price_ret_cols: dict[str, pd.Series] = {}
    carry_ret_cols: dict[str, pd.Series] = {}
    metadata: dict[str, dict[str, Any]] = {}
    warnings: list[str] = []

    for pair, (spot_sym, pts_sym) in EXTENDED_FX_SPOT_SWAP.items():
        if spot_sym not in wide.columns or pts_sym not in wide.columns:
            warnings.append(f"Skipped {pair}: missing {spot_sym} or {pts_sym}")
            continue
        spot_s = pd.to_numeric(wide[spot_sym], errors="coerce").dropna()
        pts_s = pd.to_numeric(wide[pts_sym], errors="coerce").dropna()
        if len(spot_s) < 250 or len(pts_s) < 100:
            warnings.append(f"Skipped {pair}: insufficient history (spot={len(spot_s)}, pts={len(pts_s)})")
            continue

        aligned = pd.DataFrame({"spot": spot_s}).join(pts_s.rename("pts"), how="left")
        aligned["pts"] = aligned["pts"].ffill(limit=10)
        aligned = aligned.dropna(subset=["spot", "pts"])
        aligned = aligned[aligned["spot"] > 0]
        if len(aligned) < 250:
            continue

        scale = float(FXForwardPricer.pip_scale(pair))
        # CIP carry in bps p.a.: long pair earns -(pts / scale) / S * (365/90) * 10000
        c_bps = -(aligned["pts"] / scale) / aligned["spot"] * (365.0 / 90.0) * 10000.0
        p_ret = aligned["spot"].pct_change(fill_method=None)
        c_ret = c_bps.shift(1) / 10000.0 / 252.0

        spot_cols[pair] = aligned["spot"]
        carry_bps_cols[pair] = c_bps
        price_ret_cols[pair] = p_ret
        carry_ret_cols[pair] = c_ret
        metadata[pair] = {
            "symbol": spot_sym,
            "swap_symbol": pts_sym,
            "pip_scale": scale,
            "latest_price": round(float(aligned["spot"].iloc[-1]), 5),
            "latest_carry_bps": round(float(c_bps.iloc[-1]), 2),
        }

    assets = list(spot_cols.keys())
    if not assets:
        return _unavailable_panel("FX", "No FX pairs with complete spot + 3M swap history.")

    price_df = pd.DataFrame(price_ret_cols).sort_index()
    carry_df = pd.DataFrame(carry_ret_cols).reindex_like(price_df).fillna(0.0)
    carry_bps_df = pd.DataFrame(carry_bps_cols).reindex(index=price_df.index, columns=assets).ffill(limit=3)
    tot_ret_tmp = price_df + carry_df

    # Enforce requested lookback window tail after warm-up indicators are computed
    tot_panel = load_relative_tot_panel(assets, start_d, end_d, data_access=access)
    tot_aligned = tot_panel.reindex(index=price_df.index, columns=assets).ffill(limit=5)
    tot_chg = tot_aligned - tot_aligned.shift(diff_horizon_days)
    rate_diff_chg = carry_bps_df - carry_bps_df.shift(diff_horizon_days)
    mom_3m = _compounded_return(tot_ret_tmp, 63, min_periods=21)

    cutoff_ts = pd.Timestamp(end_d - timedelta(days=lookback_days))
    keep_idx = price_df.index >= cutoff_ts
    price_df = price_df.loc[keep_idx]
    carry_df = carry_df.loc[keep_idx]

    signals = {
        "tot_level": tot_aligned.loc[keep_idx],
        "tot_chg": tot_chg.loc[keep_idx],
        "rate_diff_chg": rate_diff_chg.loc[keep_idx],
        "carry_level": carry_bps_df.loc[keep_idx],
        "momentum_3m": mom_3m.loc[keep_idx],
    }
    return _finalize_panel(
        asset_class="FX",
        assets=assets,
        price_ret=price_df,
        carry_ret=carry_df,
        signals=signals,
        metadata=metadata,
        warnings=warnings,
    )


def _build_rates_panel(
    lookback_days: int,
    diff_horizon_days: int,
    access: Any,
) -> AssetFactorPanel:
    end_d = date.today()
    start_d = end_d - timedelta(days=lookback_days + 260)
    symbols = tuple(spec["symbol"] for spec in _RATES_SPECS.values())
    wide = _read_dao_readonly(access, symbols, start_d, end_d)
    if wide.empty:
        return _unavailable_panel("Rates", "Canonical sovereign yield history unavailable.")

    price_ret_cols: dict[str, pd.Series] = {}
    carry_ret_cols: dict[str, pd.Series] = {}
    yield_cols: dict[str, pd.Series] = {}
    ccy_map: dict[str, str] = {}
    metadata: dict[str, dict[str, Any]] = {}
    warnings: list[str] = []

    for label, spec in _RATES_SPECS.items():
        sym = spec["symbol"]
        if sym not in wide.columns:
            warnings.append(f"Skipped {label}: {sym} missing")
            continue
        y_s = pd.to_numeric(wide[sym], errors="coerce").dropna()
        if len(y_s) < 200:
            warnings.append(f"Skipped {label}: insufficient history ({len(y_s)} rows)")
            continue
        dur = float(spec["duration"])
        # Approximate duration return: bond price rallies when yields fall, plus daily yield carry
        p_ret = (-(y_s.diff() / 100.0) * dur).clip(lower=-0.10, upper=0.10)
        c_ret = (y_s.shift(1) / 100.0) / 252.0

        price_ret_cols[label] = p_ret
        carry_ret_cols[label] = c_ret
        yield_cols[label] = y_s
        ccy_map[label] = spec["ccy"]
        metadata[label] = {
            "symbol": sym,
            "currency": spec["ccy"],
            "duration": dur,
            "latest_price": round(float(y_s.iloc[-1]), 3),
        }

    assets = list(price_ret_cols.keys())
    if not assets:
        return _unavailable_panel("Rates", "No sovereign rates met minimum history requirement.")

    price_df = pd.DataFrame(price_ret_cols).sort_index()
    carry_df = pd.DataFrame(carry_ret_cols).reindex_like(price_df).fillna(0.0)
    yield_df = pd.DataFrame(yield_cols).reindex(index=price_df.index, columns=assets).ffill(limit=3)
    tot_ret_tmp = price_df + carry_df

    tot_ccy_df = load_tot_panel(tuple(set(ccy_map.values())), start_d, end_d, data_access=access)
    tot_sig = pd.DataFrame(index=price_df.index, columns=assets, dtype=float)
    if not tot_ccy_df.empty:
        tot_reidx = tot_ccy_df.reindex(price_df.index).ffill(limit=5)
        for label in assets:
            ccy = ccy_map[label]
            if ccy in tot_reidx.columns:
                tot_sig[label] = tot_reidx[ccy]

    # Signal conventions: positive = long duration (falling yields / higher nominal yield carry / momentum)
    rate_diff_chg = -(yield_df - yield_df.shift(diff_horizon_days)) * 100.0
    carry_slope = yield_df
    mom_3m = _compounded_return(tot_ret_tmp, 63, min_periods=21)

    cutoff_ts = pd.Timestamp(end_d - timedelta(days=lookback_days))
    keep_idx = price_df.index >= cutoff_ts
    signals = {
        "rate_diff_chg": rate_diff_chg.loc[keep_idx],
        "carry_slope": carry_slope.loc[keep_idx],
        "tot_level": tot_sig.loc[keep_idx],
        "momentum_3m": mom_3m.loc[keep_idx],
    }
    return _finalize_panel(
        asset_class="Rates",
        assets=assets,
        price_ret=price_df.loc[keep_idx],
        carry_ret=carry_df.loc[keep_idx],
        signals=signals,
        metadata=metadata,
        warnings=warnings,
    )


def _build_equities_panel(
    lookback_days: int,
    diff_horizon_days: int,
    access: Any,
) -> AssetFactorPanel:
    end_d = date.today()
    start_d = end_d - timedelta(days=lookback_days + 280)
    idx_syms = tuple(spec["symbol"] for spec in _EQUITY_SPECS.values())
    yld_syms = tuple(sorted({spec["yield_sym"] for spec in _EQUITY_SPECS.values()}))
    wide = _read_dao_readonly(access, tuple(dict.fromkeys([*idx_syms, *yld_syms])), start_d, end_d)
    if wide.empty:
        return _unavailable_panel("Equities", "Canonical global equity index history unavailable.")

    px_cols: dict[str, pd.Series] = {}
    price_ret_cols: dict[str, pd.Series] = {}
    metadata: dict[str, dict[str, Any]] = {}
    warnings: list[str] = []

    for label, spec in _EQUITY_SPECS.items():
        sym = spec["symbol"]
        if sym not in wide.columns:
            warnings.append(f"Skipped {label}: {sym} missing")
            continue
        s = pd.to_numeric(wide[sym], errors="coerce").dropna()
        s = s[s > 0]
        if len(s) < 260:
            warnings.append(f"Skipped {label}: insufficient history ({len(s)} rows)")
            continue
        px_cols[label] = s
        price_ret_cols[label] = s.pct_change(fill_method=None)
        metadata[label] = {
            "symbol": sym,
            "currency": spec["ccy"],
            "latest_price": round(float(s.iloc[-1]), 2),
        }

    assets = list(px_cols.keys())
    if not assets:
        return _unavailable_panel("Equities", "No equity indices met minimum history requirement.")

    px_df = pd.DataFrame(px_cols).sort_index().ffill(limit=3)
    price_df = pd.DataFrame(price_ret_cols).sort_index()
    carry_df = pd.DataFrame(0.0, index=price_df.index, columns=assets)

    tot_ccy_df = load_tot_panel(tuple({_EQUITY_SPECS[a]["ccy"] for a in assets}), start_d, end_d, data_access=access)
    tot_sig = pd.DataFrame(index=price_df.index, columns=assets, dtype=float)
    if not tot_ccy_df.empty:
        tot_reidx = tot_ccy_df.reindex(price_df.index).ffill(limit=5)
        for a in assets:
            ccy = _EQUITY_SPECS[a]["ccy"]
            if ccy in tot_reidx.columns:
                tot_sig[a] = tot_reidx[ccy]

    rate_chg_sig = pd.DataFrame(index=price_df.index, columns=assets, dtype=float)
    for a in assets:
        y_sym = _EQUITY_SPECS[a]["yield_sym"]
        if y_sym in wide.columns:
            y_s = pd.to_numeric(wide[y_sym], errors="coerce").reindex(price_df.index).ffill(limit=3)
            # Falling local yields = easing financial conditions -> positive equity signal
            rate_chg_sig[a] = -(y_s - y_s.shift(diff_horizon_days)) * 100.0

    mom_3m = _compounded_return(price_df, 63, min_periods=21)
    mom_12m_1m = (px_df.shift(21) / px_df.shift(252) - 1.0).reindex(index=price_df.index, columns=assets)
    vol_21d = price_df.rolling(21, min_periods=10).std() * np.sqrt(252.0)
    low_vol = -vol_21d

    cutoff_ts = pd.Timestamp(end_d - timedelta(days=lookback_days))
    keep_idx = price_df.index >= cutoff_ts
    signals = {
        "tot_level": tot_sig.loc[keep_idx],
        "rate_diff_chg": rate_chg_sig.loc[keep_idx],
        "momentum_3m": mom_3m.loc[keep_idx],
        "momentum_12m_1m": mom_12m_1m.loc[keep_idx],
        "low_vol": low_vol.loc[keep_idx],
    }
    return _finalize_panel(
        asset_class="Equities",
        assets=assets,
        price_ret=price_df.loc[keep_idx],
        carry_ret=carry_df.loc[keep_idx],
        signals=signals,
        metadata=metadata,
        warnings=warnings,
    )


def _build_commodities_panel(
    lookback_days: int,
    diff_horizon_days: int,
    access: Any,
) -> AssetFactorPanel:
    end_d = date.today()
    start_d = end_d - timedelta(days=lookback_days + 280)
    syms = tuple(
        sorted({s for spec in _COMMODITY_SPECS.values() for s in (spec["f1"], spec["f2"]) if s})
    )
    wide = _read_dao_readonly(access, syms, start_d, end_d)
    if wide.empty:
        return _unavailable_panel("Commodities", "Canonical commodity futures history unavailable.")

    f1_cols: dict[str, pd.Series] = {}
    price_ret_cols: dict[str, pd.Series] = {}
    carry_ret_cols: dict[str, pd.Series] = {}
    roll_cols: dict[str, pd.Series] = {}
    metadata: dict[str, dict[str, Any]] = {}
    warnings: list[str] = []

    for label, spec in _COMMODITY_SPECS.items():
        f1_sym, f2_sym = spec["f1"], spec["f2"]
        if f1_sym not in wide.columns:
            warnings.append(f"Skipped {label}: {f1_sym} missing")
            continue
        f1 = pd.to_numeric(wide[f1_sym], errors="coerce").dropna()
        f1 = f1[f1 > 0]
        if len(f1) < 260:
            warnings.append(f"Skipped {label}: insufficient history ({len(f1)} rows)")
            continue

        p_ret = f1.pct_change(fill_method=None)
        if f2_sym and f2_sym in wide.columns:
            f2 = pd.to_numeric(wide[f2_sym], errors="coerce").reindex(f1.index).ffill(limit=3)
            valid_f2 = (f2 > 0) & f2.notna()
            # Annualized front-to-second roll yield proxy (positive = backwardation)
            roll_ann = ((f1 / f2.where(valid_f2)) - 1.0) * 12.0
            roll_ann = roll_ann.clip(lower=-0.50, upper=0.50).fillna(0.0)
        else:
            roll_ann = pd.Series(0.0, index=f1.index)

        f1_cols[label] = f1
        price_ret_cols[label] = p_ret
        carry_ret_cols[label] = roll_ann.shift(1) / 252.0
        roll_cols[label] = roll_ann * 100.0
        metadata[label] = {
            "symbol": f1_sym,
            "second_contract": f2_sym,
            "sector": spec["sector"],
            "latest_price": round(float(f1.iloc[-1]), 3),
        }

    assets = list(f1_cols.keys())
    if not assets:
        return _unavailable_panel("Commodities", "No commodities met minimum history requirement.")

    f1_df = pd.DataFrame(f1_cols).sort_index().ffill(limit=3)
    price_df = pd.DataFrame(price_ret_cols).sort_index()
    carry_df = pd.DataFrame(carry_ret_cols).reindex_like(price_df).fillna(0.0)
    roll_df = pd.DataFrame(roll_cols).reindex_like(price_df).fillna(0.0)
    tot_ret_tmp = price_df + carry_df

    vol_21d = (tot_ret_tmp.rolling(21, min_periods=10).std() * np.sqrt(252.0)).clip(lower=0.02)
    mom_3m = _compounded_return(tot_ret_tmp, 63, min_periods=21)
    mom_12m_1m = (f1_df.shift(21) / f1_df.shift(252) - 1.0).reindex(index=price_df.index, columns=assets)
    vol_adj_mom = mom_3m / vol_21d
    short_rev_21d = -_compounded_return(tot_ret_tmp, 21, min_periods=10)
    roll_chg = roll_df - roll_df.shift(diff_horizon_days)

    cutoff_ts = pd.Timestamp(end_d - timedelta(days=lookback_days))
    keep_idx = price_df.index >= cutoff_ts
    signals = {
        "momentum_3m": mom_3m.loc[keep_idx],
        "momentum_12m_1m": mom_12m_1m.loc[keep_idx],
        "vol_adj_mom": vol_adj_mom.loc[keep_idx],
        "short_term_rev_21d": short_rev_21d.loc[keep_idx],
        "carry_roll": roll_df.loc[keep_idx],
        "carry_roll_chg": roll_chg.loc[keep_idx],
    }
    return _finalize_panel(
        asset_class="Commodities",
        assets=assets,
        price_ret=price_df.loc[keep_idx],
        carry_ret=carry_df.loc[keep_idx],
        signals=signals,
        metadata=metadata,
        warnings=warnings,
    )


def _build_credit_cross_asset_panel(
    lookback_days: int,
    diff_horizon_days: int,
    access: Any,
    *,
    custom_symbols: Optional[Sequence[str]] = None,
    panel_name: str = "Credit / Cross-Asset",
) -> AssetFactorPanel:
    end_d = date.today()
    start_d = end_d - timedelta(days=lookback_days + 280)

    if custom_symbols:
        specs = {str(s).strip(): {"symbol": str(s).strip(), "group": "Custom"} for s in custom_symbols if str(s).strip()}
    else:
        specs = _CREDIT_CROSS_ASSET_SPECS

    syms = tuple(dict.fromkeys(spec["symbol"] for spec in specs.values()))
    wide = _read_dao_readonly(access, syms, start_d, end_d)
    if wide.empty:
        return _unavailable_panel(panel_name, f"Canonical history unavailable for {panel_name}.")

    px_cols: dict[str, pd.Series] = {}
    price_ret_cols: dict[str, pd.Series] = {}
    metadata: dict[str, dict[str, Any]] = {}
    warnings: list[str] = []

    for label, spec in specs.items():
        sym = spec["symbol"]
        if sym not in wide.columns:
            warnings.append(f"Skipped {label}: {sym} missing")
            continue
        s = pd.to_numeric(wide[sym], errors="coerce").dropna()
        s = s[s > 0]
        if len(s) < 200:
            warnings.append(f"Skipped {label}: insufficient history ({len(s)} rows)")
            continue
        px_cols[label] = s
        price_ret_cols[label] = s.pct_change(fill_method=None)
        metadata[label] = {
            "symbol": sym,
            "group": spec["group"],
            "latest_price": round(float(s.iloc[-1]), 3),
        }

    assets = list(px_cols.keys())
    if not assets:
        return _unavailable_panel(panel_name, f"No instruments met minimum history for {panel_name}.")

    px_df = pd.DataFrame(px_cols).sort_index().ffill(limit=3)
    price_df = pd.DataFrame(price_ret_cols).sort_index()
    carry_df = pd.DataFrame(0.0, index=price_df.index, columns=assets)

    vol_21d = (price_df.rolling(21, min_periods=10).std() * np.sqrt(252.0)).clip(lower=0.02)
    mom_3m = _compounded_return(price_df, 63, min_periods=21)
    mom_12m_1m = (px_df.shift(21) / px_df.shift(252) - 1.0).reindex(index=price_df.index, columns=assets)
    vol_adj_mom = mom_3m / vol_21d
    low_vol = -vol_21d

    # Macro ToT sensitivity: rolling 63d correlation to CTOTUSD changes
    tot_usd_df = load_tot_panel(("USD",), start_d, end_d, data_access=access)
    tot_macro_beta = pd.DataFrame(index=price_df.index, columns=assets, dtype=float)
    if not tot_usd_df.empty and "USD" in tot_usd_df.columns:
        tot_chg = tot_usd_df["USD"].reindex(price_df.index).ffill(limit=5).diff(5)
        for a in assets:
            tot_macro_beta[a] = price_df[a].rolling(63, min_periods=21).corr(tot_chg)

    cutoff_ts = pd.Timestamp(end_d - timedelta(days=lookback_days))
    keep_idx = price_df.index >= cutoff_ts
    signals = {
        "momentum_3m": mom_3m.loc[keep_idx],
        "momentum_12m_1m": mom_12m_1m.loc[keep_idx],
        "vol_adj_mom": vol_adj_mom.loc[keep_idx],
        "tot_macro_beta": tot_macro_beta.loc[keep_idx],
        "low_vol": low_vol.loc[keep_idx],
    }
    return _finalize_panel(
        asset_class=panel_name,
        assets=assets,
        price_ret=price_df.loc[keep_idx],
        carry_ret=carry_df.loc[keep_idx],
        signals=signals,
        metadata=metadata,
        warnings=warnings,
    )


def build_asset_factor_panel(
    asset_class: str = "FX",
    *,
    lookback_days: int = 1260,
    diff_horizon_days: int = 21,
    custom_symbols: Optional[Sequence[str]] = None,
    data_access: Any = None,
) -> AssetFactorPanel:
    """Build a canonical Unified DAO ``AssetFactorPanel`` for any supported asset class or custom list."""
    access = data_access or unified_dao
    if custom_symbols:
        return _build_credit_cross_asset_panel(
            lookback_days,
            diff_horizon_days,
            access,
            custom_symbols=custom_symbols,
            panel_name="Custom",
        )

    ac = str(asset_class or "FX").strip()
    ac_lower = ac.lower()
    if ac_lower == "fx":
        return _build_fx_panel(lookback_days, diff_horizon_days, access)
    if ac_lower == "rates":
        return _build_rates_panel(lookback_days, diff_horizon_days, access)
    if ac_lower == "equities":
        return _build_equities_panel(lookback_days, diff_horizon_days, access)
    if ac_lower == "commodities":
        return _build_commodities_panel(lookback_days, diff_horizon_days, access)
    if ac_lower in {"credit", "cross-asset", "credit / cross-asset"}:
        return _build_credit_cross_asset_panel(lookback_days, diff_horizon_days, access)

    raise ValueError(f"Unsupported asset_class: {asset_class!r}. Expected one of {ASSET_CLASS_OPTIONS}.")


__all__ = [
    "ASSET_CLASS_OPTIONS",
    "AssetFactorPanel",
    "build_asset_factor_panel",
]
