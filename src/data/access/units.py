"""Centralized unit conversion registry and pre-publish unit-shift gate for UnifiedDAO.

Solves cross-provider unit discrepancies (e.g., Wind China EDB reporting in ``亿元`` /
100 mio RMB vs Bloomberg reporting in RMB billions or RMB millions) via:

1. Exact dimension-checked unit conversion (``convert_value``, ``convert_frame``).
2. Centralized ``(provider, symbol, field) -> UnitConversionRule`` registry populated from
   verified catalogs plus declarative ``config/provider_units.json`` overrides.
3. Pre-publish order-of-magnitude / decimal unit-shift detection (``detect_unit_shift``,
   ``detect_frame_unit_shifts``) that is aware of China YTD Jan/Feb resets, signed balance
   flows, growth-rate percentages, and daily holiday volatility.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
import json
import logging
import math
import os
from pathlib import Path
import threading
from typing import Iterable, Mapping, Sequence

import pandas as pd

logger = logging.getLogger(__name__)

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_DEFAULT_CONFIG_PATH = _PROJECT_ROOT / "config" / "provider_units.json"

DEFAULT_PRICE_FIELDS: tuple[str, ...] = (
    "open_price",
    "high_price",
    "low_price",
    "close_price",
    "sett_price",
    "price",
    "value",
    "metric_value",
)

# Canonical unit -> (dimension, multiplier_to_base_unit)
_UNIT_DIMENSIONS: dict[str, tuple[str, float]] = {
    # RMB monetary (base = 1 RMB)
    "rmb": ("rmb", 1.0),
    "rmb_10k": ("rmb", 1e4),      # 万元
    "rmb_mn": ("rmb", 1e6),       # 百万元
    "rmb_100m": ("rmb", 1e8),     # 亿元 (standard China reporting unit)
    "rmb_bn": ("rmb", 1e9),       # 十亿元
    "rmb_tn": ("rmb", 1e12),      # 万亿元
    # USD monetary (base = 1 USD)
    "usd": ("usd", 1.0),
    "usd_k": ("usd", 1e3),
    "usd_mn": ("usd", 1e6),
    "usd_100m": ("usd", 1e8),
    "usd_bn": ("usd", 1e9),
    "usd_tn": ("usd", 1e12),
    # HKD monetary (base = 1 HKD)
    "hkd": ("hkd", 1.0),
    "hkd_mn": ("hkd", 1e6),
    "hkd_100m": ("hkd", 1e8),
    "hkd_bn": ("hkd", 1e9),
    # KRW monetary (base = 1 KRW)
    "krw": ("krw", 1.0),
    "krw_mn": ("krw", 1e6),
    "krw_100m": ("krw", 1e8),
    "krw_bn": ("krw", 1e9),
    "krw_tn": ("krw", 1e12),
    # GBP quote scaling (base = 1 GBP)
    "gbp": ("gbp", 1.0),
    "gbx": ("gbp", 0.01),         # pence sterling
    # Floor / land area (base = 1 sqm)
    "sqm": ("area_sqm", 1.0),
    "10k_sqm": ("area_sqm", 1e4),  # 万平方米
    "mn_sqm": ("area_sqm", 1e6),
    # Rates / percentages (base = decimal fraction)
    "decimal": ("rate", 1.0),
    "pct": ("rate", 0.01),
    "pct_yoy": ("rate", 0.01),
    "pct_mom": ("rate", 0.01),
    "bps": ("rate", 1e-4),
    # Discrete counts / share volumes (base = 1 unit/share)
    "units": ("count", 1.0),
    "shares": ("count", 1.0),
    "lots_100": ("count", 100.0),  # 手 (100 shares)
    "10k_units": ("count", 1e4),   # 万套 / 万股
}

_UNIT_ALIASES: dict[str, str] = {
    "cny": "rmb",
    "cny_10k": "rmb_10k",
    "cny_mn": "rmb_mn",
    "cny_100m": "rmb_100m",
    "cny_bn": "rmb_bn",
    "cny_tn": "rmb_tn",
    "100mio_rmb": "rmb_100m",
    "100m_rmb": "rmb_100m",
    "rmb_100mio": "rmb_100m",
    "亿元": "rmb_100m",
    "十亿元": "rmb_bn",
    "百万元": "rmb_mn",
    "万元": "rmb_10k",
    "万亿元": "rmb_tn",
    "万平方米": "10k_sqm",
    "平方米": "sqm",
    "%": "pct",
    "percent": "pct",
    "gbx_pence": "gbx",
    "pence": "gbx",
    "手": "lots_100",
    "套": "units",
}

_RATE_OR_SIGNED_UNITS = frozenset({"pct", "pct_yoy", "pct_mom", "bps", "decimal"})
_SHIFT_EXPONENTS: tuple[int, ...] = (-4, -3, -2, -1, 1, 2, 3, 4)


def canonicalize_unit_name(unit: str) -> str:
    """Normalize common English/Chinese unit aliases into canonical DAO unit identifiers."""
    if not isinstance(unit, str) or not unit.strip():
        raise ValueError("unit must be a non-empty string")
    raw = unit.strip()
    if raw in _UNIT_ALIASES:
        return _UNIT_ALIASES[raw]
    low = raw.lower()
    return _UNIT_ALIASES.get(low, low)


def conversion_factor(from_unit: str, to_unit: str) -> float:
    """Return exact multiplier ``m`` such that ``value_in_from * m == value_in_to``."""
    src = canonicalize_unit_name(from_unit)
    dst = canonicalize_unit_name(to_unit)
    if src == dst:
        return 1.0
    if src not in _UNIT_DIMENSIONS:
        raise ValueError(f"Unknown source unit: {from_unit!r}")
    if dst not in _UNIT_DIMENSIONS:
        raise ValueError(f"Unknown target unit: {to_unit!r}")
    src_dim, src_scale = _UNIT_DIMENSIONS[src]
    dst_dim, dst_scale = _UNIT_DIMENSIONS[dst]
    if src_dim != dst_dim:
        raise ValueError(
            f"Incompatible unit dimensions: {from_unit!r} ({src_dim}) -> {to_unit!r} ({dst_dim})"
        )
    return src_scale / dst_scale


def convert_value(value: float, from_unit: str, to_unit: str) -> float:
    """Convert a scalar numeric value between same-dimension canonical units."""
    factor = conversion_factor(from_unit, to_unit)
    return float(value) * factor


def convert_frame(
    frame: pd.DataFrame,
    target_unit: str,
    *,
    value_col: str = "metric_value",
    unit_col: str = "unit",
    strict: bool = False,
    round_decimals: int | None = 4,
) -> pd.DataFrame:
    """Convert compatible rows of a DAO DataFrame to ``target_unit`` without mutating input.

    Rows whose unit belongs to a different dimension (e.g., ``pct_yoy`` when converting
    monetary rows to ``rmb_bn``) are preserved untouched unless ``strict=True``.
    """
    dst = canonicalize_unit_name(target_unit)
    if dst not in _UNIT_DIMENSIONS:
        raise ValueError(f"Unknown target unit: {target_unit!r}")
    if frame is None or frame.empty:
        return frame.copy() if isinstance(frame, pd.DataFrame) else pd.DataFrame()
    if value_col not in frame.columns or unit_col not in frame.columns:
        raise KeyError(f"Frame must contain {value_col!r} and {unit_col!r} columns")

    dst_dim, _ = _UNIT_DIMENSIONS[dst]
    out = frame.copy(deep=True)
    numeric = pd.to_numeric(out[value_col], errors="coerce")
    unit_series = out[unit_col].astype(str)

    for raw_u in unit_series.dropna().unique():
        norm_u = canonicalize_unit_name(raw_u)
        dim_info = _UNIT_DIMENSIONS.get(norm_u)
        if dim_info is None:
            if strict:
                raise ValueError(f"Unknown row unit: {raw_u!r}")
            continue
        if dim_info[0] != dst_dim:
            if strict:
                raise ValueError(
                    f"Cannot convert row unit {raw_u!r} ({dim_info[0]}) to {dst!r} ({dst_dim})"
                )
            continue
        if norm_u == dst:
            continue
        factor = conversion_factor(norm_u, dst)
        mask = unit_series == raw_u
        scaled = numeric.loc[mask] * factor
        if round_decimals is not None:
            scaled = scaled.round(round_decimals)
        out.loc[mask, value_col] = scaled
        out.loc[mask, unit_col] = dst
    return out


def infer_raw_unit(canonical_unit: str, scale_factor: float) -> str:
    """Infer standard vendor raw unit name from ``(canonical_unit, scale_factor)``."""
    canon = canonicalize_unit_name(canonical_unit)
    if math.isclose(scale_factor, 1.0, rel_tol=1e-9):
        return canon
    info = _UNIT_DIMENSIONS.get(canon)
    if info is None:
        return f"{canon}_x{1.0 / scale_factor:g}"
    dim, canon_base = info
    target_raw_base = canon_base * float(scale_factor)
    for uname, (udim, ubase) in _UNIT_DIMENSIONS.items():
        if udim == dim and math.isclose(ubase, target_raw_base, rel_tol=1e-6):
            return uname
    return f"{canon}_x{scale_factor:g}"


@dataclass(frozen=True)
class UnitConversionRule:
    """Immutable rule scaling one vendor's symbol/field into the canonical DAO unit."""

    provider: str
    symbol: str
    raw_unit: str
    canonical_unit: str
    scale_factor: float
    fields: tuple[str, ...] = DEFAULT_PRICE_FIELDS
    notes: str = ""

    def __post_init__(self) -> None:
        prov = str(self.provider or "").strip().lower()
        sym = str(self.symbol or "").strip()
        if not prov:
            raise ValueError("provider must be non-empty")
        if not sym:
            raise ValueError("symbol must be non-empty")
        sf = float(self.scale_factor)
        if not math.isfinite(sf) or sf <= 0.0:
            raise ValueError(f"scale_factor must be positive and finite, got {self.scale_factor!r}")
        raw_u = canonicalize_unit_name(self.raw_unit)
        can_u = canonicalize_unit_name(self.canonical_unit)
        # Validate consistency when both units are known dimensions
        if raw_u in _UNIT_DIMENSIONS and can_u in _UNIT_DIMENSIONS:
            expected = conversion_factor(raw_u, can_u)
            if not math.isclose(sf, expected, rel_tol=1e-6):
                raise ValueError(
                    f"scale_factor={sf} contradicts {raw_u} -> {can_u} (expected {expected})"
                )
        flds = tuple(str(f).strip() for f in self.fields if str(f).strip())
        if not flds:
            raise ValueError("fields must contain at least one field name")
        object.__setattr__(self, "provider", prov)
        object.__setattr__(self, "symbol", sym)
        object.__setattr__(self, "raw_unit", raw_u)
        object.__setattr__(self, "canonical_unit", can_u)
        object.__setattr__(self, "scale_factor", sf)
        object.__setattr__(self, "fields", flds)


class UnitRegistry:
    """Thread-safe registry mapping ``(provider, symbol, field)`` to unit scaling rules."""

    def __init__(self, rules: Iterable[UnitConversionRule] = ()) -> None:
        self._lock = threading.RLock()
        self._rules: dict[tuple[str, str], UnitConversionRule] = {}
        for rule in rules:
            self.register(rule)

    def register(self, rule: UnitConversionRule) -> None:
        if not isinstance(rule, UnitConversionRule):
            raise TypeError("rule must be a UnitConversionRule")
        with self._lock:
            self._rules[(rule.provider, rule.symbol.upper())] = rule

    def resolve(
        self,
        provider: str,
        symbol: str,
        field: str = "close_price",
        *,
        vendor_symbol: str | None = None,
    ) -> UnitConversionRule | None:
        prov = str(provider or "").strip().lower()
        sym_u = str(symbol or "").strip().upper()
        vsym_u = str(vendor_symbol or "").strip().upper() if vendor_symbol else ""
        candidates = [(prov, sym_u)]
        if vsym_u and vsym_u != sym_u:
            candidates.append((prov, vsym_u))
        candidates.append(("*", sym_u))
        if vsym_u and vsym_u != sym_u:
            candidates.append(("*", vsym_u))
        with self._lock:
            for key in candidates:
                rule = self._rules.get(key)
                if rule is not None and (field in rule.fields or "*" in rule.fields):
                    return rule
        return None

    def list_rules(
        self,
        *,
        provider: str | None = None,
        non_identity_only: bool = False,
    ) -> tuple[UnitConversionRule, ...]:
        prov_f = provider.strip().lower() if provider else None
        with self._lock:
            items = list(self._rules.values())
        if prov_f is not None:
            items = [r for r in items if r.provider == prov_f]
        if non_identity_only:
            items = [r for r in items if not math.isclose(r.scale_factor, 1.0, rel_tol=1e-9)]
        return tuple(sorted(items, key=lambda r: (r.provider, r.symbol)))

    def load_json(self, path: str | Path) -> int:
        p = Path(path)
        if not p.is_file():
            return 0
        payload = json.loads(p.read_text(encoding="utf-8-sig"))
        entries = payload.get("rules") if isinstance(payload, dict) else None
        if not isinstance(entries, list):
            return 0
        count = 0
        for item in entries:
            if not isinstance(item, Mapping):
                continue
            raw_u = str(item["raw_unit"])
            can_u = str(item["canonical_unit"])
            sf = (
                float(item["scale_factor"])
                if "scale_factor" in item and item["scale_factor"] is not None
                else conversion_factor(raw_u, can_u)
            )
            flds = tuple(item.get("fields") or DEFAULT_PRICE_FIELDS)
            self.register(
                UnitConversionRule(
                    provider=str(item["provider"]),
                    symbol=str(item["symbol"]),
                    raw_unit=raw_u,
                    canonical_unit=can_u,
                    scale_factor=sf,
                    fields=flds,
                    notes=str(item.get("notes", "")),
                )
            )
            count += 1
        return count

    def normalize_frame(
        self,
        frame: pd.DataFrame,
        *,
        provider: str,
        symbol_col: str = "symbol",
        symbol_map: Mapping[str, str] | None = None,
        value_columns: Sequence[str] | None = None,
    ) -> tuple[pd.DataFrame, list[dict[str, object]]]:
        """Scale matching ``(provider, symbol, field)`` columns to canonical units.

        Returns ``(normalized_frame, audit_records)`` without mutating ``frame``.
        """
        if frame is None or frame.empty or symbol_col not in frame.columns or not provider:
            return frame, []
        candidate_cols = [
            c for c in (value_columns or DEFAULT_PRICE_FIELDS) if c in frame.columns
        ]
        if not candidate_cols:
            return frame, []

        # Fast-path scan before copying so unscaled market batches pay zero copy cost
        symbols_present = [str(s) for s in frame[symbol_col].dropna().unique()]
        pending: list[tuple[str, str, UnitConversionRule]] = []
        for sym in symbols_present:
            vsym = symbol_map.get(sym) if symbol_map else None
            for col in candidate_cols:
                rule = self.resolve(provider, sym, col, vendor_symbol=vsym)
                if rule is not None and not math.isclose(rule.scale_factor, 1.0, rel_tol=1e-9):
                    pending.append((sym, col, rule))

        if not pending:
            return frame, []

        out = frame.copy(deep=True)
        audit: list[dict[str, object]] = []
        sym_series = out[symbol_col].astype(str)
        for sym, col, rule in pending:
            mask = sym_series == sym
            nums = pd.to_numeric(out.loc[mask, col], errors="coerce")
            non_null = int(nums.notna().sum())
            if non_null == 0:
                continue
            out.loc[mask, col] = nums * rule.scale_factor
            audit.append(
                {
                    "provider": rule.provider,
                    "symbol": sym,
                    "field": col,
                    "raw_unit": rule.raw_unit,
                    "canonical_unit": rule.canonical_unit,
                    "scale_factor": rule.scale_factor,
                    "rows_scaled": non_null,
                }
            )
        return out, audit


def _populate_china_catalog_rules(registry: UnitRegistry) -> None:
    """Seed verified Wind/Bloomberg unit rules from the China macro catalogs (single source of truth)."""
    try:
        from .china_macro_ingest import (
            CHINA_FISCAL_CATALOG,
            CHINA_PROPERTY_CATALOG,
            CHINA_PROVINCIAL_FISCAL_CATALOG,
        )
    except Exception:
        return

    for spec in CHINA_PROPERTY_CATALOG:
        raw_u = infer_raw_unit(spec.unit, spec.scale_factor)
        for key_sym in (spec.indicator_code, spec.vendor_ticker):
            registry.register(
                UnitConversionRule(
                    provider=spec.source,
                    symbol=key_sym,
                    raw_unit=raw_u,
                    canonical_unit=spec.unit,
                    scale_factor=spec.scale_factor,
                    notes=spec.metric_name,
                )
            )

    for spec in CHINA_FISCAL_CATALOG:
        raw_u = infer_raw_unit(spec.unit, spec.scale_factor)
        for key_sym in (spec.indicator_code, spec.vendor_ticker):
            registry.register(
                UnitConversionRule(
                    provider=spec.source,
                    symbol=key_sym,
                    raw_unit=raw_u,
                    canonical_unit=spec.unit,
                    scale_factor=spec.scale_factor,
                    notes=spec.metric_name,
                )
            )

    for spec in CHINA_PROVINCIAL_FISCAL_CATALOG:
        raw_u = infer_raw_unit(spec.unit, spec.scale_factor)
        registry.register(
            UnitConversionRule(
                provider=spec.source,
                symbol=spec.vendor_ticker,
                raw_unit=raw_u,
                canonical_unit=spec.unit,
                scale_factor=spec.scale_factor,
                notes=spec.metric_name,
            )
        )


_DEFAULT_REGISTRY_LOCK = threading.Lock()
_DEFAULT_REGISTRY: UnitRegistry | None = None


def get_default_unit_registry(*, reload: bool = False) -> UnitRegistry:
    """Return the lazily initialized process-wide verified ``UnitRegistry``."""
    global _DEFAULT_REGISTRY
    with _DEFAULT_REGISTRY_LOCK:
        if _DEFAULT_REGISTRY is None or reload:
            reg = UnitRegistry()
            _populate_china_catalog_rules(reg)
            cfg_override = os.getenv("PIKACHU_PROVIDER_UNITS_PATH")
            cfg_path = Path(cfg_override) if cfg_override else _DEFAULT_CONFIG_PATH
            try:
                reg.load_json(cfg_path)
            except Exception as exc:
                logger.warning("Failed to load provider unit config %s: %s", cfg_path, exc)
            _DEFAULT_REGISTRY = reg
        return _DEFAULT_REGISTRY


# ---------------------------------------------------------------------------
# Pre-Publish Order-of-Magnitude / Unit-Shift Gate
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class UnitShiftFinding:
    """Detected potential vendor unit shift or cross-scale mismatch."""

    series_key: str
    field: str
    comparison_mode: str  # 'overlap' | 'boundary' | 'boundary_yoy_month'
    prior_date: date
    incoming_date: date
    prior_value: float
    incoming_value: float
    ratio: float
    suspected_factor: float
    message: str


def _to_date(value: object) -> date | None:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    if isinstance(value, pd.Timestamp):
        if pd.isna(value):
            return None
        return value.date()
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def _match_shift_factor(
    ratio: float,
    *,
    relative_tolerance: float = 0.18,
    extreme_threshold: float = 50.0,
) -> float | None:
    """Return the suspected power-of-10 factor (or rounded extreme ratio) if anomalous."""
    if not math.isfinite(ratio) or ratio <= 0.0:
        return None
    for exp in _SHIFT_EXPONENTS:
        factor = 10.0 ** exp
        if abs(ratio - factor) / factor <= relative_tolerance:
            return factor
    if ratio >= extreme_threshold or ratio <= (1.0 / extreme_threshold):
        return round(ratio, 4) if ratio >= 1.0 else round(ratio, 6)
    return None


def _median(values: Sequence[float]) -> float:
    ordered = sorted(values)
    n = len(ordered)
    mid = n // 2
    if n % 2 == 1:
        return ordered[mid]
    return 0.5 * (ordered[mid - 1] + ordered[mid])


def detect_unit_shift(
    prior_points: Sequence[tuple[date, float]],
    incoming_points: Sequence[tuple[date, float]],
    *,
    series_key: str,
    field: str = "metric_value",
    unit: str | None = None,
    period_type: str | None = None,
    frequency: str | None = None,
    relative_tolerance: float = 0.18,
    extreme_threshold: float = 50.0,
    min_abs_baseline: float = 1e-3,
    overlap_only: bool = False,
    min_overlap_points: int = 1,
) -> UnitShiftFinding | None:
    """Detect whether ``incoming_points`` suffered a decimal unit shift vs ``prior_points``.

    Guards against false positives on percentage/growth rates, sign-flipping balances,
    China YTD Jan/Feb resets, and single-day holiday drops on volatile daily feeds.
    """
    if unit:
        norm_u = canonicalize_unit_name(unit)
        if norm_u in _RATE_OR_SIGNED_UNITS:
            return None

    prior_map: dict[date, float] = {}
    for dt_raw, v_raw in prior_points:
        dt = _to_date(dt_raw)
        if dt is None:
            continue
        try:
            fv = float(v_raw)
        except (TypeError, ValueError):
            continue
        if math.isfinite(fv):
            prior_map[dt] = fv

    inc_map: dict[date, float] = {}
    for dt_raw, v_raw in incoming_points:
        dt = _to_date(dt_raw)
        if dt is None:
            continue
        try:
            fv = float(v_raw)
        except (TypeError, ValueError):
            continue
        if math.isfinite(fv):
            inc_map[dt] = fv

    if not prior_map or not inc_map:
        return None

    # 1. Overlap comparison (highest precision: exact same report/trade dates)
    overlap_dates = sorted(set(prior_map).intersection(inc_map))
    overlap_ratios: list[tuple[date, float, float, float]] = []
    for dt in overlap_dates:
        pv = prior_map[dt]
        iv = inc_map[dt]
        if abs(pv) < min_abs_baseline or abs(iv) < min_abs_baseline:
            continue
        if (pv > 0) != (iv > 0):
            continue
        overlap_ratios.append((dt, pv, iv, iv / pv))

    if len(overlap_ratios) >= max(1, int(min_overlap_points)):
        med_ratio = _median([r[3] for r in overlap_ratios])
        suspected = _match_shift_factor(
            med_ratio,
            relative_tolerance=relative_tolerance,
            extreme_threshold=extreme_threshold,
        )
        if suspected is not None:
            last_dt, last_pv, last_iv, _ = overlap_ratios[-1]
            return UnitShiftFinding(
                series_key=series_key,
                field=field,
                comparison_mode="overlap",
                prior_date=last_dt,
                incoming_date=last_dt,
                prior_value=last_pv,
                incoming_value=last_iv,
                ratio=round(med_ratio, 6),
                suspected_factor=suspected,
                message=(
                    f"UNIT_SHIFT_SUSPECTED for {series_key}.{field} (overlap n={len(overlap_ratios)}, "
                    f"latest {last_dt}): prior={last_pv:g} vs incoming={last_iv:g} "
                    f"(median ratio={med_ratio:.4g}x, suspected factor={suspected:g}x)."
                ),
            )
        return None

    if overlap_only:
        return None

    # Signed series (e.g., fiscal balance crossing zero) naturally produce large/small
    # boundary ratios across adjacent periods; only exact-date overlap is reliable.
    if any(v < 0.0 for v in prior_map.values()):
        return None

    # 2. Boundary comparison (disjoint append-only refresh)
    prior_dates = sorted(prior_map)
    inc_dates = sorted(inc_map)
    last_prior_dt = prior_dates[-1]
    first_inc_dt = inc_dates[0]
    if first_inc_dt <= last_prior_dt:
        return None

    # Handle China YTD reset in Jan-Mar (compare against same month of previous year)
    if (period_type or "").lower() == "ytd" and first_inc_dt.year > last_prior_dt.year and first_inc_dt.month <= 3:
        same_month_prior = [
            d for d in prior_dates
            if d.year == first_inc_dt.year - 1 and d.month == first_inc_dt.month
        ]
        if not same_month_prior:
            return None
        ref_dt = same_month_prior[-1]
        pv = prior_map[ref_dt]
        iv = inc_map[first_inc_dt]
        if abs(pv) < min_abs_baseline or abs(iv) < min_abs_baseline or (pv > 0) != (iv > 0):
            return None
        ratio = iv / pv
        suspected = _match_shift_factor(
            ratio,
            relative_tolerance=relative_tolerance,
            extreme_threshold=extreme_threshold,
        )
        if suspected is not None:
            return UnitShiftFinding(
                series_key=series_key,
                field=field,
                comparison_mode="boundary_yoy_month",
                prior_date=ref_dt,
                incoming_date=first_inc_dt,
                prior_value=pv,
                incoming_value=iv,
                ratio=round(ratio, 6),
                suspected_factor=suspected,
                message=(
                    f"UNIT_SHIFT_SUSPECTED for {series_key}.{field} (YTD same-month {ref_dt} -> {first_inc_dt}): "
                    f"prior={pv:g} vs incoming={iv:g} (ratio={ratio:.4g}x, suspected factor={suspected:g}x)."
                ),
            )
        return None

    max_gap = 400 if (frequency or "").lower() == "annual" else 120
    if (first_inc_dt - last_prior_dt).days > max_gap:
        return None

    # Use median over up to 5 boundary observations for daily feeds (resilient to 1-day holiday drops)
    if (frequency or "").lower() == "daily":
        p_tail = [prior_map[d] for d in prior_dates[-5:] if abs(prior_map[d]) >= min_abs_baseline]
        i_head = [inc_map[d] for d in inc_dates[:5] if abs(inc_map[d]) >= min_abs_baseline]
        if not p_tail or not i_head:
            return None
        pv = _median(p_tail)
        iv = _median(i_head)
    else:
        pv = prior_map[last_prior_dt]
        iv = inc_map[first_inc_dt]

    if abs(pv) < min_abs_baseline or abs(iv) < min_abs_baseline or (pv > 0) != (iv > 0):
        return None

    ratio = iv / pv
    suspected = _match_shift_factor(
        ratio,
        relative_tolerance=relative_tolerance,
        extreme_threshold=extreme_threshold,
    )
    if suspected is not None:
        return UnitShiftFinding(
            series_key=series_key,
            field=field,
            comparison_mode="boundary",
            prior_date=last_prior_dt,
            incoming_date=first_inc_dt,
            prior_value=pv,
            incoming_value=iv,
            ratio=round(ratio, 6),
            suspected_factor=suspected,
            message=(
                f"UNIT_SHIFT_SUSPECTED for {series_key}.{field} ({last_prior_dt} -> {first_inc_dt}): "
                f"prior={pv:g} vs incoming={iv:g} (ratio={ratio:.4g}x, suspected factor={suspected:g}x)."
            ),
        )
    return None


def detect_frame_unit_shifts(
    prior_frame: pd.DataFrame | None,
    incoming_frame: pd.DataFrame | None,
    *,
    symbol_col: str = "symbol",
    date_col: str = "trade_date",
    price_fields: Sequence[str] = ("close_price", "value", "price", "sett_price"),
    check_volume_overlap: bool = True,
    relative_tolerance: float = 0.18,
    extreme_threshold: float = 50.0,
) -> list[UnitShiftFinding]:
    """Compare a canonical prior DataFrame against an incoming normalized DataFrame."""
    if (
        prior_frame is None
        or incoming_frame is None
        or prior_frame.empty
        or incoming_frame.empty
        or symbol_col not in prior_frame.columns
        or symbol_col not in incoming_frame.columns
        or date_col not in prior_frame.columns
        or date_col not in incoming_frame.columns
    ):
        return []

    findings: list[UnitShiftFinding] = []
    common_syms = sorted(
        set(prior_frame[symbol_col].dropna().astype(str)).intersection(
            incoming_frame[symbol_col].dropna().astype(str)
        )
    )
    if not common_syms:
        return []

    active_price_cols = [
        c for c in price_fields if c in prior_frame.columns and c in incoming_frame.columns
    ]
    prior_sym_s = prior_frame[symbol_col].astype(str)
    inc_sym_s = incoming_frame[symbol_col].astype(str)

    for sym in common_syms:
        p_sub = prior_frame.loc[prior_sym_s == sym]
        i_sub = incoming_frame.loc[inc_sym_s == sym]
        for col in active_price_cols:
            p_vals = pd.to_numeric(p_sub[col], errors="coerce")
            i_vals = pd.to_numeric(i_sub[col], errors="coerce")
            p_pts = [
                (d, float(v))
                for d, v in zip(p_sub[date_col], p_vals)
                if pd.notna(v)
            ]
            i_pts = [
                (d, float(v))
                for d, v in zip(i_sub[date_col], i_vals)
                if pd.notna(v)
            ]
            if not p_pts or not i_pts:
                continue
            hit = detect_unit_shift(
                p_pts,
                i_pts,
                series_key=sym,
                field=col,
                frequency="daily",
                relative_tolerance=relative_tolerance,
                extreme_threshold=extreme_threshold,
            )
            if hit is not None:
                findings.append(hit)
                break  # One finding per symbol on price fields is sufficient

        if (
            check_volume_overlap
            and "volume" in prior_frame.columns
            and "volume" in incoming_frame.columns
        ):
            p_vol = pd.to_numeric(p_sub["volume"], errors="coerce")
            i_vol = pd.to_numeric(i_sub["volume"], errors="coerce")
            p_vpts = [(d, float(v)) for d, v in zip(p_sub[date_col], p_vol) if pd.notna(v)]
            i_vpts = [(d, float(v)) for d, v in zip(i_sub[date_col], i_vol) if pd.notna(v)]
            v_hit = detect_unit_shift(
                p_vpts,
                i_vpts,
                series_key=sym,
                field="volume",
                frequency="daily",
                relative_tolerance=relative_tolerance,
                extreme_threshold=extreme_threshold,
                overlap_only=True,
                min_overlap_points=3,
            )
            if v_hit is not None:
                findings.append(v_hit)

    return findings


def _is_ratio_outlier(val: float, baseline: float, ratio_threshold: float) -> bool:
    if baseline <= 0.0 or val <= 0.0:
        return False
    return (val / baseline) > ratio_threshold or (baseline / val) > ratio_threshold


def find_positive_unit_outlier_positions(
    ordered_values: Sequence[float],
    *,
    ratio_threshold: float = 20.0,
    min_obs: int = 5,
    min_abs_baseline: float = 1.0,
    max_outlier_fraction: float = 0.25,
) -> set[int]:
    """Identify minority (>ratio_threshold) unit-shift outliers in a positive time-ordered series."""
    n = len(ordered_values)
    if n < min_obs or any((not math.isfinite(v) or v <= 0.0) for v in ordered_values):
        return set()

    global_med = _median(ordered_values)
    if global_med < min_abs_baseline:
        return set()

    cand_pos = [i for i, v in enumerate(ordered_values) if _is_ratio_outlier(v, global_med, ratio_threshold)]
    if not cand_pos or len(cand_pos) > max(1, int(max_outlier_fraction * n)):
        return set()

    cand_set = set(cand_pos)
    clean_vals = [v for i, v in enumerate(ordered_values) if i not in cand_set]
    if len(clean_vals) < max(3, min_obs - len(cand_pos)):
        return set()

    clean_med = _median(clean_vals)
    if clean_med < min_abs_baseline:
        return set()

    quarantined: set[int] = set()
    for pos in cand_pos:
        val = ordered_values[pos]
        if not _is_ratio_outlier(val, clean_med, ratio_threshold):
            continue
        left_nbrs = [ordered_values[j] for j in range(pos - 1, -1, -1) if j not in cand_set][:5]
        right_nbrs = [ordered_values[j] for j in range(pos + 1, n) if j not in cand_set][:5]
        nbrs = left_nbrs + right_nbrs
        if not nbrs:
            continue
        nbr_med = _median(nbrs)
        if nbr_med >= min_abs_baseline and _is_ratio_outlier(val, nbr_med, ratio_threshold):
            quarantined.add(pos)
    return quarantined


def quarantine_frame_unit_outliers(
    frame: pd.DataFrame | None,
    *,
    symbol_col: str = "symbol",
    date_col: str = "trade_date",
    source_col: str = "source",
    price_fields: Sequence[str] = ("close_price", "value", "price", "sett_price"),
    ratio_threshold: float = 20.0,
    min_obs: int = 5,
    min_abs_baseline: float = 1.0,
    max_outlier_fraction: float = 0.25,
) -> pd.DataFrame:
    """Quarantine >20x unit-shifted rows on read (cross-source or isolated minority spikes).

    Protects signed series (rates, spreads, COT net positions) and low-magnitude yields
    below ``min_abs_baseline`` from false positives while deterministically dropping corrupted
    rows such as USD/lb vs cents/lb commodity ingestions.
    """
    if frame is None or frame.empty:
        return pd.DataFrame() if frame is None else frame
    if symbol_col not in frame.columns or date_col not in frame.columns:
        return frame

    drop_indices: list[object] = []
    sym_series = frame[symbol_col].astype(str)

    for sym in sym_series.dropna().unique():
        sub = frame.loc[sym_series == sym]
        val_col = next((c for c in price_fields if c in sub.columns and sub[c].notna().any()), None)
        if val_col is None:
            continue

        nums = pd.to_numeric(sub[val_col], errors="coerce")
        finite_mask = nums.notna() & (nums.abs() < float("inf"))
        sub_fin = sub.loc[finite_mask]
        nums_fin = nums.loc[finite_mask]
        if len(nums_fin) < min_obs or (nums_fin <= 0.0).any():
            continue

        sym_drops: set[object] = set()

        # 1. Cross-source check when multiple providers coexist in the frame
        if source_col in sub_fin.columns:
            srcs = sub_fin[source_col].fillna("").astype(str).str.strip().str.lower()
            non_empty = srcs[srcs != ""]
            if non_empty.nunique() >= 2:
                counts = non_empty.value_counts()
                if "bloomberg" in counts.index and int(counts["bloomberg"]) >= 3:
                    base_src = "bloomberg"
                else:
                    ordered_srcs = sorted(
                        counts.index,
                        key=lambda s: (-int(counts[s]), 1 if s == "public_market" else 0, s),
                    )
                    base_src = ordered_srcs[0]
                base_med = _median([float(v) for v in nums_fin.loc[srcs == base_src]])
                if base_med >= min_abs_baseline:
                    for src_name in non_empty.unique():
                        if src_name == base_src:
                            continue
                        src_mask = srcs == src_name
                        src_med = _median([float(v) for v in nums_fin.loc[src_mask]])
                        if _is_ratio_outlier(src_med, base_med, ratio_threshold):
                            bad_idx = list(sub_fin.index[src_mask])
                            sym_drops.update(bad_idx)
                            logger.warning(
                                "UNIT_SHIFT_QUARANTINED_ON_READ: dropped %d %s row(s) for %s "
                                "(source=%s median=%.4g vs %s median=%.4g).",
                                len(bad_idx),
                                val_col,
                                sym,
                                src_name,
                                src_med,
                                base_src,
                                base_med,
                            )

        # 2. Time-ordered positive minority (>20x global + local neighbor) check
        rem = sub_fin.drop(index=list(sym_drops)) if sym_drops else sub_fin
        if len(rem) >= min_obs:
            rem_dates = pd.to_datetime(rem[date_col], errors="coerce")
            order = rem_dates.argsort(kind="mergesort")
            ordered_idx = list(rem.index[order])
            ordered_vals = [float(nums_fin.loc[idx]) for idx in ordered_idx]
            bad_pos = find_positive_unit_outlier_positions(
                ordered_vals,
                ratio_threshold=ratio_threshold,
                min_obs=min_obs,
                min_abs_baseline=min_abs_baseline,
                max_outlier_fraction=max_outlier_fraction,
            )
            if bad_pos:
                bad_idx = [ordered_idx[p] for p in sorted(bad_pos)]
                sym_drops.update(bad_idx)
                logger.warning(
                    "UNIT_SHIFT_QUARANTINED_ON_READ: dropped %d outlier row(s) for %s.%s "
                    "(dates=%s, values=%s).",
                    len(bad_idx),
                    sym,
                    val_col,
                    [str(rem_dates.loc[i])[:10] for i in bad_idx],
                    [round(float(nums_fin.loc[i]), 6) for i in bad_idx],
                )

        drop_indices.extend(sym_drops)

    if not drop_indices:
        return frame
    return frame.drop(index=drop_indices)


__all__ = [
    "DEFAULT_PRICE_FIELDS",
    "UnitConversionRule",
    "UnitRegistry",
    "UnitShiftFinding",
    "canonicalize_unit_name",
    "conversion_factor",
    "convert_frame",
    "convert_value",
    "detect_frame_unit_shifts",
    "detect_unit_shift",
    "find_positive_unit_outlier_positions",
    "get_default_unit_registry",
    "infer_raw_unit",
    "quarantine_frame_unit_outliers",
]
