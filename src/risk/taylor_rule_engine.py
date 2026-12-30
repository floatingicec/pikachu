"""
Taylor Rule engine for computing implied policy rates across various countries.

This module provides the TaylorRuleEngine class, which computes the implied
nominal policy rate for 19 different countries using the classic Taylor Rule
and its variants.
"""

from __future__ import annotations

import datetime
import inspect
import logging
from typing import Any, Dict, List, Optional
import numpy as np
import pandas as pd
from src.data import dao
from src.data.access.live_helpers import load_live_history
from src.data.access.types import DataStatus
from src.data.ingestion.taylor_inputs_sync import get_live_policy_rate_overrides

logger = logging.getLogger(__name__)

_EM_COUNTRY_CODES = frozenset({"CN", "IN", "ID", "MY", "PH", "TH", "VN", "KR", "TW"})

TAYLOR_COUNTRY_CONFIG = {
    'US': {
        'name': 'United States', 'cb_name': 'Federal Reserve', 'currency': 'USD',
        'inflation_target': 2.0, 'neutral_real_rate': 1.25, 'nairu': 4.20, 'okun_factor': 2.0, 'region': 'G7',
        'fred_cpi_series': 'CPIAUCSL', 'fred_gdp_series': 'GDPC1', 'fred_policy_rate_series': 'DFF',
    },
    'CN': {
        'name': 'China', 'cb_name': 'PBOC', 'currency': 'CNY',
        'inflation_target': 2.0, 'neutral_real_rate': 1.75, 'region': 'Asia',
        'fred_cpi_series': 'CHNCPIALLMINMEI', 'fred_gdp_series': 'CHNGDPDEFAULTQ', 'fred_policy_rate_series': None,
    },
    'JP': {
        'name': 'Japan', 'cb_name': 'Bank of Japan', 'currency': 'JPY',
        'inflation_target': 2.0, 'neutral_real_rate': 0.50, 'nairu': 2.60, 'okun_factor': 2.0, 'region': 'G7',
        'fred_cpi_series': 'JPNCPIALLMINMEI', 'fred_gdp_series': 'JPNGDPDEFQISMEI', 'fred_policy_rate_series': 'INTDSRJPM193N',
    },
    'KR': {
        'name': 'South Korea', 'cb_name': 'Bank of Korea', 'currency': 'KRW',
        'inflation_target': 2.0, 'neutral_real_rate': 1.00, 'region': 'Asia',
        'fred_cpi_series': 'KORCPIALLMINMEI', 'fred_gdp_series': 'KORGDPEXPFRQMEI', 'fred_policy_rate_series': 'INTDSRKRM193N',
    },
    'SG': {
        'name': 'Singapore', 'cb_name': 'MAS', 'currency': 'SGD',
        'inflation_target': 2.0, 'neutral_real_rate': 1.25, 'region': 'Asia',
        'fred_cpi_series': 'SGPCPIYOY', 'fred_gdp_series': 'SGPGDPQOISMEI', 'fred_policy_rate_series': None,
    },
    'TH': {
        'name': 'Thailand', 'cb_name': 'Bank of Thailand', 'currency': 'THB',
        'inflation_target': 2.0, 'neutral_real_rate': 1.25, 'region': 'Asia',
        'fred_cpi_series': 'THACPIALLMINMEI', 'fred_gdp_series': 'THAGDPQOISMEI', 'fred_policy_rate_series': None,
    },
    'AU': {
        'name': 'Australia', 'cb_name': 'RBA', 'currency': 'AUD',
        'inflation_target': 2.5, 'neutral_real_rate': 1.25, 'nairu': 4.50, 'okun_factor': 2.0, 'region': 'Asia',
        'fred_cpi_series': 'AUSCPIALLMINMEI', 'fred_gdp_series': 'AUSGDPDEFQISMEI', 'fred_policy_rate_series': 'IR3TIB01AUM156N',
    },
    'NZ': {
        'name': 'New Zealand', 'cb_name': 'RBNZ', 'currency': 'NZD',
        'inflation_target': 2.0, 'neutral_real_rate': 1.25, 'nairu': 4.50, 'okun_factor': 2.0, 'region': 'Asia',
        'fred_cpi_series': 'NZLCPIALLQINMEI', 'fred_gdp_series': 'NZLGDPDEFQISMEI', 'fred_policy_rate_series': 'IR3TIB01NZM156N',
    },
    'IN': {
        'name': 'India', 'cb_name': 'RBI', 'currency': 'INR',
        'inflation_target': 4.0, 'neutral_real_rate': 2.00, 'region': 'Asia',
        'fred_cpi_series': 'INDCPIALLMINMEI', 'fred_gdp_series': None, 'fred_policy_rate_series': 'INTDSRINM193N',
    },
    'ID': {
        'name': 'Indonesia', 'cb_name': 'Bank Indonesia', 'currency': 'IDR',
        'inflation_target': 2.5, 'neutral_real_rate': 2.25, 'region': 'Asia',
        'fred_cpi_series': 'IDNCPIALLMINMEI', 'fred_gdp_series': None, 'fred_policy_rate_series': 'INTDSRIDM193N',
    },
    'MY': {
        'name': 'Malaysia', 'cb_name': 'Bank Negara Malaysia', 'currency': 'MYR',
        'inflation_target': 2.0, 'neutral_real_rate': 1.25, 'region': 'Asia',
        'fred_cpi_series': 'MYSNTL01IXOBM119N', 'fred_gdp_series': None, 'fred_policy_rate_series': 'INTDSRMYM193N',
    },
    'PH': {
        'name': 'Philippines', 'cb_name': 'BSP', 'currency': 'PHP',
        'inflation_target': 3.0, 'neutral_real_rate': 2.00, 'region': 'Asia',
        'fred_cpi_series': 'PHLCPIALLMINMEI', 'fred_gdp_series': None, 'fred_policy_rate_series': 'INTDSRPHM193N',
    },
    'VN': {
        'name': 'Vietnam', 'cb_name': 'SBV', 'currency': 'VND',
        'inflation_target': 4.0, 'neutral_real_rate': 2.00, 'region': 'Asia',
        'fred_cpi_series': None, 'fred_gdp_series': None, 'fred_policy_rate_series': None,
    },
    'TW': {
        'name': 'Taiwan', 'cb_name': 'CBC', 'currency': 'TWD',
        'inflation_target': 2.0, 'neutral_real_rate': 1.00, 'region': 'Asia',
        'fred_cpi_series': None, 'fred_gdp_series': None, 'fred_policy_rate_series': None,
    },
    'GB': {
        'name': 'United Kingdom', 'cb_name': 'Bank of England', 'currency': 'GBP',
        'inflation_target': 2.0, 'neutral_real_rate': 1.25, 'nairu': 4.50, 'okun_factor': 1.5, 'region': 'G7',
        'fred_cpi_series': 'GBRCPIALLMINMEI', 'fred_gdp_series': 'UKNGDPDEFQISMEI', 'fred_policy_rate_series': 'IR3TIB01GBM156N',
    },
    'EZ': {
        'name': 'Eurozone', 'cb_name': 'ECB', 'currency': 'EUR',
        'inflation_target': 2.0, 'neutral_real_rate': 0.75, 'nairu': 6.50, 'okun_factor': 1.5, 'region': 'G7',
        'fred_cpi_series': None, 'fred_gdp_series': None, 'fred_policy_rate_series': None,
    },
    'DE': {
        'name': 'Germany', 'cb_name': 'Bundesbank / ECB', 'currency': 'EUR',
        'inflation_target': 2.0, 'neutral_real_rate': 1.00, 'nairu': 5.80, 'okun_factor': 1.5, 'region': 'G7',
        'fred_cpi_series': 'DEUCPIALLMINMEI', 'fred_gdp_series': 'DEUGDPDEFQISMEI', 'fred_policy_rate_series': 'IR3TIB01DEM156N',
    },
    'FR': {
        'name': 'France', 'cb_name': 'Banque de France / ECB', 'currency': 'EUR',
        'inflation_target': 2.0, 'neutral_real_rate': 1.00, 'nairu': 7.50, 'okun_factor': 1.5, 'region': 'G7',
        'fred_cpi_series': 'FRACPIALLMINMEI', 'fred_gdp_series': 'FRAGDPDEFQISMEI', 'fred_policy_rate_series': 'IR3TIB01FRM156N',
    },
    'IT': {
        'name': 'Italy', 'cb_name': 'Banca d\'Italia / ECB', 'currency': 'EUR',
        'inflation_target': 2.0, 'neutral_real_rate': 1.00, 'nairu': 7.50, 'okun_factor': 1.5, 'region': 'G7',
        'fred_cpi_series': 'ITACPIALLMINMEI', 'fred_gdp_series': 'ITAGDPDEFQISMEI', 'fred_policy_rate_series': 'IR3TIB01ITM156N',
    },
    'CA': {
        'name': 'Canada', 'cb_name': 'Bank of Canada', 'currency': 'CAD',
        'inflation_target': 2.0, 'neutral_real_rate': 1.25, 'nairu': 5.80, 'okun_factor': 2.0, 'region': 'G7',
        'fred_cpi_series': 'CANCPIALLMINMEI', 'fred_gdp_series': 'CANGDPDEFQISMEI', 'fred_policy_rate_series': 'IR3TIB01CAM156N',
    },
}

class TaylorRuleEngine:
    """
    Taylor Rule engine for computing implied policy rates.

    Variants:
    - classic (1993): alpha = 0.5, beta = 0.5
    - modified: alpha = 0.5, beta = 1.0 (more weight on output gap)
    - balanced: alpha = 1.0, beta = 1.0
    """

    VARIANTS = {
        'classic': {'alpha': 0.5, 'beta': 0.5, 'rho': 0.0},
        'modified': {'alpha': 0.5, 'beta': 1.0, 'rho': 0.0},
        'balanced': {'alpha': 1.0, 'beta': 1.0, 'rho': 0.0},
        'inertial': {'alpha': 0.5, 'beta': 0.5, 'rho': 0.7},
        'hawkish': {'alpha': 1.0, 'beta': 0.5, 'rho': 0.0},
    }

    STANCE_LABELS = [
        (2.0, 'Significantly Loose', '#ff1744'),
        (0.5, 'Moderately Loose', '#ffa000'),
        (-0.5, 'Near Neutral', '#00c853'),
        (-2.0, 'Moderately Tight', '#2979ff'),
        (float('-inf'), 'Significantly Tight', '#7c4dff'),
    ]

    def __init__(
        self,
        fred_api_key: str = '',
        allow_negative: bool = True,
        data_access=None,
    ) -> None:
        """Initialize the Taylor Rule engine.

        Args:
            fred_api_key: FRED API key. Falls back to FRED_API_KEY env var.
            allow_negative: If False, floor Taylor rate at 0% (classic ZLB).
        """
        self.fred_api_key = fred_api_key
        self.allow_negative = allow_negative
        self._data_access = data_access or dao
        self._latest_input_cache: Dict[str, pd.DataFrame] = {}

    # ── Data fetching ───────────────────────────────────────────────

    def refresh_live_inputs(self) -> pd.DataFrame:
        """Clear in-memory cache and force a governed DAO refresh of Taylor inputs."""
        self._latest_input_cache.clear()
        return self._load_latest_inputs(region=None, force_refresh=True)

    def _call_datasets_load(
        self,
        dataset_id: str,
        *,
        filters: Dict[str, Any] | None = None,
        max_age_hours: float = 24.0,
        force_refresh: bool = False,
    ) -> Any:
        """Invoke ``datasets.load`` with freshness kwargs while supporting minimal test stubs."""
        load_fn = self._data_access.datasets.load
        kwargs: Dict[str, Any] = {"filters": filters}
        try:
            sig = inspect.signature(load_fn)
            params = sig.parameters
            has_var = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
            if has_var or "max_age_hours" in params:
                kwargs["max_age_hours"] = max_age_hours
            if has_var or "force_refresh" in params:
                kwargs["force_refresh"] = force_refresh
        except (TypeError, ValueError):
            pass
        return load_fn(dataset_id, **kwargs)

    def _apply_live_policy_overlays(self, clean: pd.DataFrame) -> pd.DataFrame:
        """Overlay live canonical daily policy rates on top of DB macro snapshots."""
        clean = clean.copy()
        clean["rate_as_of"] = clean["report_date"]
        overrides = get_live_policy_rate_overrides(self._data_access, allow_ingest=False)
        if not overrides:
            return clean
        for code, (live_rate, rate_dt) in overrides.items():
            mask = clean["country_code"] == code
            if not mask.any():
                continue
            rate_ts = pd.Timestamp(rate_dt)
            idx = clean.loc[mask].sort_values("report_date").index[-1]
            prev_ts = pd.Timestamp(clean.at[idx, "report_date"])
            if rate_ts >= prev_ts:
                clean.at[idx, "policy_rate"] = float(live_rate)
                clean.at[idx, "rate_as_of"] = rate_ts
                if rate_ts > prev_ts:
                    src = str(clean.at[idx, "source"] or "")
                    if "DAO" not in src.upper():
                        clean.at[idx, "source"] = f"{src}+DAO_LIVE" if src else "DAO_LIVE"
        return clean

    def _load_latest_inputs(
        self,
        region: str | None = None,
        *,
        force_refresh: bool = False,
    ) -> pd.DataFrame:
        cache_key = region or "__all__"
        if not force_refresh and cache_key in self._latest_input_cache:
            return self._latest_input_cache[cache_key]

        frame = None
        if self._data_access is not None and hasattr(self._data_access, "datasets"):
            try:
                res = self._call_datasets_load(
                    "macro.taylor.inputs.latest_all",
                    filters={"region": region},
                    max_age_hours=720.0,
                    force_refresh=force_refresh,
                )
                status = getattr(res, "status", None)
                data_obj = getattr(res, "data", res)
                if (
                    status in (None, DataStatus.VALID, DataStatus.DEGRADED, "VALID", "DEGRADED")
                    and isinstance(data_obj, pd.DataFrame)
                    and not data_obj.empty
                ):
                    frame = data_obj
                elif hasattr(res, "require_usable"):
                    frame = res.require_usable()
                else:
                    frame = data_obj
            except Exception as exc:
                logger.warning("DataStatus.UNAVAILABLE: Failed to load macro.taylor.inputs.latest_all: %s", exc)
                frame = None

        if frame is None or not isinstance(frame, pd.DataFrame) or frame.empty:
            raise RuntimeError(
                "DataStatus.UNAVAILABLE: Canonical Taylor inputs ('macro.taylor.inputs.latest_all') "
                "are unavailable in Unified DAO."
            )

        required = {"country_code", "report_date", "inflation", "output_gap", "policy_rate", "source"}
        missing = sorted(required.difference(frame.columns))
        if missing:
            raise RuntimeError("Canonical Taylor inputs are missing: " + ", ".join(missing))
        clean = frame.loc[:, list(required)].copy()
        for column in ("inflation", "output_gap", "policy_rate"):
            clean[column] = pd.to_numeric(clean[column], errors="coerce")
        clean["report_date"] = pd.to_datetime(clean["report_date"])
        clean = clean.dropna(subset=["country_code", "report_date", "inflation", "output_gap", "policy_rate"])
        clean = self._apply_live_policy_overlays(clean)
        self._latest_input_cache[cache_key] = clean
        return clean

    def _fetch_country_data(
        self,
        country_code: str,
        inputs: pd.DataFrame | None = None,
    ) -> Dict[str, Any]:
        """Fetch macroeconomic data for a country from canonical Unified DAO."""
        config = TAYLOR_COUNTRY_CONFIG.get(country_code)
        if not config:
            raise ValueError(f"Unknown country code: {country_code}")

        inputs = self._load_latest_inputs() if inputs is None else inputs
        rows = inputs.loc[inputs["country_code"] == country_code]
        if rows.empty:
            raise RuntimeError(f"Canonical Taylor inputs are unavailable for {country_code}")
        row = rows.sort_values("report_date").iloc[-1]
        rep_dt = pd.Timestamp(row["report_date"]).date()
        rate_ts = row.get("rate_as_of", row["report_date"])
        rate_dt = pd.Timestamp(rate_ts).date() if pd.notna(rate_ts) else rep_dt
        age_days = (datetime.date.today() - rep_dt).days
        status = "VALID" if age_days <= 30 else "DEGRADED"
        return {
            'inflation': float(row["inflation"]),
            'output_gap': float(row["output_gap"]),
            'actual_rate': float(row["policy_rate"]),
            'data_source': str(row["source"]),
            'as_of_date': rep_dt.isoformat(),
            'rate_as_of': rate_dt.isoformat(),
            'data_status': status,
        }

    # ── Core computation ────────────────────────────────────────────

    @staticmethod
    def classify_stance(gap: float) -> tuple:
        """Classify the policy stance based on Taylor gap.

        Returns (label, color) tuple.
        """
        for threshold, label, color in TaylorRuleEngine.STANCE_LABELS:
            if gap >= threshold:
                return label, color
        return 'Unknown', '#78909c'

    def compute_taylor_rate(
        self,
        country_code: str,
        variant: str = 'classic',
        *,
        _inputs: pd.DataFrame | None = None,
    ) -> Dict[str, Any]:
        """
        Compute Taylor Rule implied rate for a single country.

        Returns dict with: country, cb_name, taylor_rate, actual_rate, gap,
        inflation, inflation_target, output_gap, neutral_rate, variant,
        stance, stance_color, data_source
        """
        if variant not in self.VARIANTS:
            raise ValueError(f"Unknown variant: {variant}")

        config = TAYLOR_COUNTRY_CONFIG.get(country_code)
        if not config:
            raise ValueError(f"Unknown country code: {country_code}")

        data = self._fetch_country_data(country_code, _inputs)
        alpha = self.VARIANTS[variant]['alpha']
        beta = self.VARIANTS[variant]['beta']
        rho = float(self.VARIANTS[variant].get('rho', 0.0))

        pi = data['inflation']
        pi_star = config['inflation_target']
        r_star = config['neutral_real_rate']
        y = data['output_gap']
        actual_rate = data['actual_rate']

        # Taylor rule formula: i = r* + pi + alpha * (pi - pi_star) + beta * y
        raw_implied = r_star + pi + alpha * (pi - pi_star) + beta * y
        implied_rate = (rho * actual_rate + (1.0 - rho) * raw_implied) if rho > 0.0 else raw_implied

        if not self.allow_negative:
            implied_rate = max(0.0, implied_rate)

        gap = round(implied_rate - actual_rate, 2)
        gap_bps = round(gap * 100.0, 1)
        stance, stance_color = self.classify_stance(gap)

        return {
            'country': country_code,
            'name': config['name'],
            'cb_name': config['cb_name'],
            'currency': config['currency'],
            'taylor_rate': round(implied_rate, 2),
            'actual_rate': round(actual_rate, 2),
            'gap': gap,
            'gap_bps': gap_bps,
            'inflation': round(pi, 2),
            'inflation_target': pi_star,
            'output_gap': y,
            'neutral_rate': r_star,
            'variant': variant,
            'stance': stance,
            'stance_color': stance_color,
            'data_source': data['data_source'],
            'source': data['data_source'],
            'as_of_date': data['as_of_date'],
            'rate_as_of': data['rate_as_of'],
            'data_status': data['data_status'],
        }

    @staticmethod
    def _normalize_region(region: Optional[str]) -> Optional[str]:
        if region is None:
            return None
        r = str(region).strip().upper()
        if not r or r == "ALL":
            return None
        if r in ("G7", "G10", "DM"):
            return "G7"
        if r == "ASIA":
            return "Asia"
        if r == "EM":
            return "EM"
        return str(region).strip()

    def compute_all_countries(self, variant: str = 'classic', region: Optional[str] = None) -> pd.DataFrame:
        """
        Compute Taylor Rule for all countries. Returns DataFrame.
        Supports region filters: None/'ALL', 'G7'/'G10', 'Asia'/'ASIA', 'EM'.
        """
        norm_region = self._normalize_region(region)
        dao_region = None if norm_region in (None, "EM") else norm_region
        try:
            inputs = self._load_latest_inputs(dao_region)
        except Exception as exc:
            logger.warning("Taylor inputs are unavailable: %s", exc)
            return pd.DataFrame()
        results = []
        for code, config in TAYLOR_COUNTRY_CONFIG.items():
            if norm_region == "EM":
                if code not in _EM_COUNTRY_CODES:
                    continue
            elif norm_region and config['region'] != norm_region:
                continue
            try:
                res = self.compute_taylor_rate(code, variant, _inputs=inputs)
                results.append(res)
            except Exception as e:
                logger.warning(f"Skipping {code} in Taylor computation: {e}")

        return pd.DataFrame(results)

    def compare_variants(self, country_code: str) -> pd.DataFrame:
        """Compare all Taylor Rule variants for a single country.

        Returns DataFrame with columns: variant, label, taylor_rate,
        actual_rate, gap, gap_bps, stance.
        """
        variant_labels = {
            'classic': 'Classic (1993) [0.5π, 0.5y]',
            'modified': 'Modified (1999) [0.5π, 1.0y]',
            'balanced': 'Balanced Approach [1.0π, 1.0y]',
            'inertial': 'Inertial / Smoothed [0.7 lag]',
            'hawkish': 'Inflation-Focused [1.0π, 0.5y]',
        }
        rows = []
        for v_key, v_label in variant_labels.items():
            res = self.compute_taylor_rate(country_code, v_key)
            rows.append({
                'variant': v_key,
                'label': v_label,
                'taylor_rate': res['taylor_rate'],
                'actual_rate': res['actual_rate'],
                'gap': res['gap'],
                'gap_bps': res['gap_bps'],
                'stance': res['stance'],
            })
        return pd.DataFrame(rows)

    def _read_dao_fred_series(self, series_id: str, start_date: datetime.date) -> pd.Series:
        """Read a FRED macro series from governed ``unified_dao.free.fred_history``."""
        free_ns = getattr(self._data_access, "free", None)
        if free_ns is None or not hasattr(free_ns, "fred_history"):
            return pd.Series(dtype=float)
        try:
            res = free_ns.fred_history(series_id=series_id, start_date=start_date, limit=25_000)
            frame = getattr(res, "data", res)
            if frame is None or not isinstance(frame, pd.DataFrame) or frame.empty:
                return pd.Series(dtype=float)
            dt_col = "report_date" if "report_date" in frame.columns else ("date" if "date" in frame.columns else None)
            val_col = "value" if "value" in frame.columns else frame.columns[-1]
            if dt_col is not None:
                s = pd.Series(
                    pd.to_numeric(frame[val_col], errors="coerce").values,
                    index=pd.to_datetime(frame[dt_col], errors="coerce"),
                )
            else:
                s = pd.to_numeric(frame[val_col], errors="coerce")
                s.index = pd.to_datetime(s.index, errors="coerce")
            return s.dropna().sort_index()
        except Exception as exc:
            logger.debug("DAO free.fred_history(%s) unavailable: %s", series_id, exc)
            return pd.Series(dtype=float)

    def _extend_us_series_with_market_dao(
        self,
        effr_m: pd.Series,
        infl_yoy: pd.Series,
        start_date: datetime.date,
    ) -> tuple[pd.Series, pd.Series]:
        """Extend monthly US EFFR & Core CPI YoY tail with canonical market DAO tickers."""
        if not hasattr(self._data_access, "market"):
            return effr_m, infl_yoy
        try:
            res = load_live_history(
                self._data_access,
                ("FDTRMID Index", "FEDL01 Index", "CPI XYOY Index"),
                start=start_date,
                end=datetime.date.today(),
            )
            df = getattr(res, "data", None)
            if df is None or not isinstance(df, pd.DataFrame) or df.empty:
                return effr_m, infl_yoy
            df = df.copy()
            df.index = pd.to_datetime(df.index, errors="coerce")
            for sym in ("FDTRMID Index", "FEDL01 Index"):
                if sym in df.columns:
                    s = pd.to_numeric(df[sym], errors="coerce").dropna().resample("ME").last()
                    if not s.empty:
                        effr_m = s.combine_first(effr_m).sort_index()
                        break
            if "CPI XYOY Index" in df.columns:
                c = pd.to_numeric(df["CPI XYOY Index"], errors="coerce").dropna()
                c = c.loc[c.abs() <= 30.0].resample("ME").last().dropna()
                if not c.empty:
                    infl_yoy = c.combine_first(infl_yoy).sort_index()
        except Exception as exc:
            logger.debug("US market DAO extension skipped: %s", exc)
        return effr_m, infl_yoy

    def _load_us_fred_history(self, years: int = 5) -> pd.DataFrame:
        """Build canonical monthly US inflation, output-gap, and policy-rate history via Unified DAO."""
        start_fetch = datetime.date.today() - datetime.timedelta(days=365 * (years + 6))
        cpi_s = self._read_dao_fred_series("CPILFESL", start_fetch)
        if cpi_s.empty:
            cpi_s = self._read_dao_fred_series("CPIAUCSL", start_fetch)
        effr_s = self._read_dao_fred_series("DFF", start_fetch)
        if effr_s.empty:
            effr_s = self._read_dao_fred_series("EFFR", start_fetch)
        ip_s = self._read_dao_fred_series("INDPRO", start_fetch)

        infl_yoy = pd.Series(dtype=float)
        if not cpi_s.empty:
            cpi_m = cpi_s.resample("ME").last().ffill()
            infl_yoy = (cpi_m / cpi_m.shift(12) - 1.0) * 100.0
        effr_m = effr_s.resample("ME").last().ffill() if not effr_s.empty else pd.Series(dtype=float)
        effr_m, infl_yoy = self._extend_us_series_with_market_dao(effr_m, infl_yoy, start_fetch)
        if infl_yoy.empty or effr_m.empty:
            return pd.DataFrame()

        if not ip_s.empty:
            ip_m = ip_s.resample("ME").last().ffill()
            log_ip = np.log(ip_m.clip(lower=1e-6))
            trend = log_ip.rolling(window=60, min_periods=24).mean()
            out_gap = ((log_ip - trend) * 100.0).clip(lower=-10.0, upper=10.0)
        else:
            out_gap = pd.Series(0.0, index=infl_yoy.index)

        combined = pd.DataFrame({
            "inflation": infl_yoy,
            "actual_rate": effr_m,
            "output_gap": out_gap,
        }).ffill().dropna()
        cutoff = pd.Timestamp(datetime.date.today() - datetime.timedelta(days=365 * years))
        combined = combined.loc[combined.index >= cutoff]
        combined.index.name = "date"
        return combined

    def get_historical_taylor(self, country_code: str, years: int = 5, variant: str = 'classic') -> pd.DataFrame:
        """
        Return monthly time series of Taylor rate vs actual rate.
        Returns DataFrame with columns: date, taylor_rate, actual_rate, gap, inflation, output_gap
        """
        if variant not in self.VARIANTS:
            raise ValueError(f"Unknown variant: {variant}")
        config = TAYLOR_COUNTRY_CONFIG.get(country_code)
        if not config:
            raise ValueError(f"Unknown country code: {country_code}")

        start_date = datetime.date.today() - datetime.timedelta(days=365 * years)
        df = pd.DataFrame()
        try:
            raw = self._data_access.datasets.load(
                "macro.taylor.inputs.history",
                filters={
                    "country_code": country_code,
                    "start_date": start_date,
                },
            ).require_usable()
            required = {"report_date", "inflation", "output_gap", "policy_rate"}
            if raw is not None and not raw.empty and not required.difference(raw.columns):
                work = raw.rename(columns={"report_date": "date", "policy_rate": "actual_rate"}).copy()
                work["date"] = pd.to_datetime(work["date"])
                for column in ("inflation", "output_gap", "actual_rate"):
                    work[column] = pd.to_numeric(work[column], errors="coerce")
                df = work.dropna(subset=["date", "inflation", "output_gap", "actual_rate"]).set_index("date").sort_index()
        except Exception as exc:
            logger.debug(
                "DAO macro.taylor.inputs.history unavailable for %s: %s",
                country_code,
                exc,
            )

        if (df.empty or len(df) < 6) and country_code == "US":
            fred_df = self._load_us_fred_history(years=years)
            if not fred_df.empty:
                df = fred_df

        if df.empty:
            return pd.DataFrame()

        alpha = self.VARIANTS[variant]['alpha']
        beta = self.VARIANTS[variant]['beta']
        rho = float(self.VARIANTS[variant].get('rho', 0.0))
        pi_star = config['inflation_target']
        r_star = config['neutral_real_rate']

        raw_taylor = r_star + df['inflation'] + alpha * (df['inflation'] - pi_star) + beta * df['output_gap']
        if rho > 0.0:
            lagged = df['actual_rate'].shift(1).fillna(df['actual_rate'])
            df['taylor_rate'] = rho * lagged + (1.0 - rho) * raw_taylor
        else:
            df['taylor_rate'] = raw_taylor
        if not self.allow_negative:
            df['taylor_rate'] = df['taylor_rate'].clip(lower=0.0)
        df['gap'] = df['taylor_rate'] - df['actual_rate']

        return df[
            ["taylor_rate", "actual_rate", "gap", "inflation", "output_gap"]
        ].reset_index()

    def sensitivity_analysis(self, country_code: str, variant: str = 'classic') -> pd.DataFrame:
        """
        Compute sensitivity of Taylor rate to parameter changes.
        Varies r* by ±50bps and π* by ±100bps.
        Returns DataFrame with: parameter, change, taylor_rate, gap
        """
        base_res = self.compute_taylor_rate(country_code, variant)
        config = TAYLOR_COUNTRY_CONFIG[country_code]
        data = self._fetch_country_data(country_code)
        
        alpha = self.VARIANTS[variant]['alpha']
        beta = self.VARIANTS[variant]['beta']
        rho = float(self.VARIANTS[variant].get('rho', 0.0))
        pi = data['inflation']
        y = data['output_gap']
        actual_rate = data['actual_rate']
        
        scenarios = [
            ('neutral_real_rate', -0.5),
            ('neutral_real_rate', +0.5),
            ('inflation_target', -1.0),
            ('inflation_target', +1.0)
        ]
        
        results = []
        for param, change in scenarios:
            r_star = config['neutral_real_rate']
            pi_star = config['inflation_target']
            
            if param == 'neutral_real_rate':
                r_star += change
            elif param == 'inflation_target':
                pi_star += change
                
            raw_implied = r_star + pi + alpha * (pi - pi_star) + beta * y
            implied_rate = (rho * actual_rate + (1.0 - rho) * raw_implied) if rho > 0.0 else raw_implied
            if not self.allow_negative:
                implied_rate = max(0.0, implied_rate)
            
            results.append({
                'parameter': param,
                'change': change,
                'taylor_rate': round(implied_rate, 2),
                'gap': round(implied_rate - actual_rate, 2)
            })
            
        return pd.DataFrame(results)
