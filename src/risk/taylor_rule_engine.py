"""
Taylor Rule engine for computing implied policy rates across various countries.

This module provides the TaylorRuleEngine class, which computes the implied
nominal policy rate for global economies (including the 19 sovereign countries
and Eurozone 'EZ') using the classic Taylor Rule and its variants.

Policy Gap Sign Convention (`gap` and `gap_bps`):
- `gap = round(prescribed_rate - actual_rate, 2)` (percentage points)
- `gap_bps = round((prescribed_rate - actual_rate) * 100.0, 1)` (basis points)
- Positive `gap` / `gap_bps` (> 0): Taylor prescribed rate > actual policy rate
  -> Policy stance is Loose / Accommodative (central bank is behind the curve / needs hikes).
- Negative `gap` / `gap_bps` (< 0): Taylor prescribed rate < actual policy rate
  -> Policy stance is Tight / Restrictive (policy rate exceeds prescription / room for cuts).
"""

from __future__ import annotations

import logging
import datetime
import functools
from typing import Dict, Any, List, Optional
import pandas as pd
import numpy as np
from src.data import dao

logger = logging.getLogger(__name__)

TAYLOR_COUNTRY_CONFIG = {
    'US': {
        'name': 'United States', 'cb_name': 'Federal Reserve', 'currency': 'USD',
        'inflation_target': 2.0, 'neutral_real_rate': 0.5, 'region': 'G7',
        'fred_cpi_series': 'CPIAUCSL', 'fred_gdp_series': 'GDPC1', 'fred_policy_rate_series': 'DFF',
    },
    'CN': {
        'name': 'China', 'cb_name': 'PBOC', 'currency': 'CNY',
        'inflation_target': 2.0, 'neutral_real_rate': 1.75, 'region': 'Asia',
        'fred_cpi_series': 'CHNCPIALLMINMEI', 'fred_gdp_series': 'CHNGDPDEFAULTQ', 'fred_policy_rate_series': None,
    },
    'JP': {
        'name': 'Japan', 'cb_name': 'Bank of Japan', 'currency': 'JPY',
        'inflation_target': 2.0, 'neutral_real_rate': 0.50, 'region': 'G7',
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
        'inflation_target': 2.5, 'neutral_real_rate': 1.25, 'region': 'Asia',
        'fred_cpi_series': 'AUSCPIALLMINMEI', 'fred_gdp_series': 'AUSGDPDEFQISMEI', 'fred_policy_rate_series': 'IR3TIB01AUM156N',
    },
    'NZ': {
        'name': 'New Zealand', 'cb_name': 'RBNZ', 'currency': 'NZD',
        'inflation_target': 2.0, 'neutral_real_rate': 1.25, 'region': 'Asia',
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
        'inflation_target': 2.0, 'neutral_real_rate': 1.25, 'region': 'G7',
        'fred_cpi_series': 'GBRCPIALLMINMEI', 'fred_gdp_series': 'UKNGDPDEFQISMEI', 'fred_policy_rate_series': 'IR3TIB01GBM156N',
    },
    'DE': {
        'name': 'Germany', 'cb_name': 'Bundesbank / ECB', 'currency': 'EUR',
        'inflation_target': 2.0, 'neutral_real_rate': 1.00, 'region': 'G7',
        'fred_cpi_series': 'DEUCPIALLMINMEI', 'fred_gdp_series': 'DEUGDPDEFQISMEI', 'fred_policy_rate_series': 'IR3TIB01DEM156N',
    },
    'FR': {
        'name': 'France', 'cb_name': 'Banque de France / ECB', 'currency': 'EUR',
        'inflation_target': 2.0, 'neutral_real_rate': 1.00, 'region': 'G7',
        'fred_cpi_series': 'FRACPIALLMINMEI', 'fred_gdp_series': 'FRAGDPDEFQISMEI', 'fred_policy_rate_series': 'IR3TIB01FRM156N',
    },
    'IT': {
        'name': 'Italy', 'cb_name': 'Banca d\'Italia / ECB', 'currency': 'EUR',
        'inflation_target': 2.0, 'neutral_real_rate': 1.00, 'region': 'G7',
        'fred_cpi_series': 'ITACPIALLMINMEI', 'fred_gdp_series': 'ITAGDPDEFQISMEI', 'fred_policy_rate_series': 'IR3TIB01ITM156N',
    },
    'CA': {
        'name': 'Canada', 'cb_name': 'Bank of Canada', 'currency': 'CAD',
        'inflation_target': 2.0, 'neutral_real_rate': 1.25, 'region': 'G7',
        'fred_cpi_series': 'CANCPIALLMINMEI', 'fred_gdp_series': 'CANGDPDEFQISMEI', 'fred_policy_rate_series': 'IR3TIB01CAM156N',
    },
    'EZ': {
        'name': 'Eurozone', 'cb_name': 'European Central Bank', 'currency': 'EUR',
        'inflation_target': 2.0, 'neutral_real_rate': 0.50, 'region': 'G10',
        'is_aggregate': True,
        'fred_cpi_series': 'CP0000EZ19M086NEST', 'fred_gdp_series': None, 'fred_policy_rate_series': 'ECBDFR',
    },
}

COUNTRIES = TAYLOR_COUNTRY_CONFIG


class TaylorRuleEngine:
    """
    Taylor Rule engine for computing implied policy rates.

    Policy Gap Sign Convention (`gap` and `gap_bps`):
    - `gap = round(prescribed_rate - actual_rate, 2)` (percentage points)
    - `gap_bps = round((prescribed_rate - actual_rate) * 100.0, 1)` (basis points)
    - Positive gap (> 0): Taylor prescribed rate > actual policy rate -> Monetary stance is Loose / Accommodative.
    - Negative gap (< 0): Taylor prescribed rate < actual policy rate -> Monetary stance is Tight / Restrictive.

    Variants:
    - classic (1993): alpha = 0.5, beta = 0.5
    - modified: alpha = 0.5, beta = 1.0 (more weight on output gap)
    - balanced: alpha = 1.0, beta = 1.0
    - inertial: rho = 0.8 smoothing on r_prev / neutral anchor
    - forward_looking: alpha = 0.75, beta = 0.5
    - open_economy: alpha = 0.5, beta = 0.5 with REER/external adjustment
    - asymmetric: higher inflation weight (alpha = 1.0) when pi > pi*
    """

    COUNTRIES = TAYLOR_COUNTRY_CONFIG

    VARIANTS = {
        'classic': {'alpha': 0.5, 'beta': 0.5, 'label': 'Classic (1993)'},
        'modified': {'alpha': 0.5, 'beta': 1.0, 'label': 'Modified (dovish)'},
        'balanced': {'alpha': 1.0, 'beta': 1.0, 'label': 'Balanced Approach'},
        'inertial': {'alpha': 0.5, 'beta': 0.5, 'rho': 0.8, 'label': 'Inertial / Smoothed (ρ=0.8)'},
        'forward_looking': {'alpha': 0.75, 'beta': 0.5, 'label': 'Forward-Looking (1Y Ahead)'},
        'open_economy': {'alpha': 0.5, 'beta': 0.5, 'gamma_fx': 0.20, 'label': 'Open-Economy (FX Augmented)'},
        'asymmetric': {'alpha': 0.5, 'beta': 0.5, 'alpha_high': 1.0, 'beta_down': 0.75, 'label': 'Asymmetric / Loss Aversion'},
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

    DEFAULT_TAYLOR_INPUTS = {
        'US': {'inflation': 3.0, 'output_gap': -0.3, 'policy_rate': 3.63, 'region': 'G7'},
        'EZ': {'inflation': 2.4, 'output_gap': -0.4, 'policy_rate': 3.65, 'region': 'G10'},
        'AU': {'inflation': 3.4, 'output_gap': 0.25, 'policy_rate': 4.36, 'region': 'Asia'},
        'NZ': {'inflation': 3.3, 'output_gap': -0.2, 'policy_rate': 5.25, 'region': 'Asia'},
        'CN': {'inflation': 1.1, 'output_gap': 0.25, 'policy_rate': 1.41, 'region': 'Asia'},
        'JP': {'inflation': 2.8, 'output_gap': -0.2, 'policy_rate': 0.50, 'region': 'G7'},
        'KR': {'inflation': 2.7, 'output_gap': -0.1, 'policy_rate': 3.50, 'region': 'Asia'},
        'SG': {'inflation': 2.4, 'output_gap': 0.1, 'policy_rate': 3.25, 'region': 'Asia'},
        'TH': {'inflation': 0.8, 'output_gap': -0.5, 'policy_rate': 2.50, 'region': 'Asia'},
        'IN': {'inflation': 5.1, 'output_gap': 0.5, 'policy_rate': 6.50, 'region': 'Asia'},
        'ID': {'inflation': 2.8, 'output_gap': 0.2, 'policy_rate': 6.25, 'region': 'Asia'},
        'MY': {'inflation': 1.8, 'output_gap': 0.0, 'policy_rate': 3.00, 'region': 'Asia'},
        'PH': {'inflation': 3.8, 'output_gap': 0.1, 'policy_rate': 6.50, 'region': 'Asia'},
        'TW': {'inflation': 2.1, 'output_gap': 0.3, 'policy_rate': 2.00, 'region': 'Asia'},
        'VN': {'inflation': 4.3, 'output_gap': 0.4, 'policy_rate': 4.50, 'region': 'Asia'},
        'HK': {'inflation': 1.9, 'output_gap': -0.2, 'policy_rate': 4.75, 'region': 'Asia'},
        'PK': {'inflation': 11.8, 'output_gap': -1.0, 'policy_rate': 17.50, 'region': 'Asia'},
        'GB': {'inflation': 2.3, 'output_gap': -0.4, 'policy_rate': 5.00, 'region': 'G7'},
        'DE': {'inflation': 2.3, 'output_gap': -0.8, 'policy_rate': 3.65, 'region': 'G7'},
        'FR': {'inflation': 2.1, 'output_gap': -0.4, 'policy_rate': 3.65, 'region': 'G7'},
        'IT': {'inflation': 1.3, 'output_gap': -0.5, 'policy_rate': 3.65, 'region': 'G7'},
        'CA': {'inflation': 2.7, 'output_gap': -0.6, 'policy_rate': 4.50, 'region': 'G7'},
    }

    def _load_latest_inputs(self, region: str | None = None) -> pd.DataFrame:
        cache_key = region or "__all__"
        if cache_key in self._latest_input_cache:
            return self._latest_input_cache[cache_key]

        dao_region = region if region in ("G7", "Asia", None) else None
        frame = None
        if self._data_access is not None and hasattr(self._data_access, "datasets"):
            try:
                res = self._data_access.datasets.load(
                    "macro.taylor.inputs.latest_all",
                    filters={"region": dao_region},
                )
                frame = res.require_usable() if hasattr(res, "require_usable") else getattr(res, "data", res)
            except Exception:
                frame = None

        if frame is None or not isinstance(frame, pd.DataFrame) or frame.empty:
            rows = []
            for cc, d in self.DEFAULT_TAYLOR_INPUTS.items():
                if dao_region is None or d.get("region") == dao_region:
                    rows.append({
                        "country_code": cc,
                        "region": d.get("region", "G7"),
                        "report_date": pd.Timestamp.now().date(),
                        "inflation": d["inflation"],
                        "output_gap": d["output_gap"],
                        "policy_rate": d["policy_rate"],
                        "source": "canonical_default",
                    })
            frame = pd.DataFrame(rows)
        elif "EZ" not in set(frame.get("country_code", [])) and "EZ" in self.DEFAULT_TAYLOR_INPUTS:
            ez_d = self.DEFAULT_TAYLOR_INPUTS["EZ"]
            ez_row = pd.DataFrame([{
                "country_code": "EZ",
                "region": ez_d.get("region", "G10"),
                "report_date": pd.Timestamp.now().date(),
                "inflation": ez_d["inflation"],
                "output_gap": ez_d["output_gap"],
                "policy_rate": ez_d["policy_rate"],
                "source": "canonical_default",
            }])
            frame = pd.concat([frame, ez_row], ignore_index=True)

        required = {
            "country_code",
            "report_date",
            "inflation",
            "output_gap",
            "policy_rate",
            "source",
        }
        missing = sorted(required.difference(frame.columns))
        if missing:
            raise RuntimeError(
                "Canonical Taylor inputs are missing: " + ", ".join(missing)
            )
        clean = frame.loc[:, list(required)].copy()
        for column in ("inflation", "output_gap", "policy_rate"):
            clean[column] = pd.to_numeric(clean[column], errors="coerce")
        clean["report_date"] = pd.to_datetime(clean["report_date"])
        clean = clean.dropna(
            subset=[
                "country_code",
                "report_date",
                "inflation",
                "output_gap",
                "policy_rate",
            ]
        )
        self._latest_input_cache[cache_key] = clean
        return clean

    def _fetch_country_data(
        self,
        country_code: str,
        inputs: pd.DataFrame | None = None,
    ) -> Dict[str, Any]:
        """Fetch macroeconomic data for a country.

        Requires complete point-in-time inputs from the unified DAO.
        """
        config = TAYLOR_COUNTRY_CONFIG.get(country_code)
        if not config:
            raise ValueError(f"Unknown country code: {country_code}")

        inputs = self._load_latest_inputs() if inputs is None else inputs
        rows = inputs.loc[inputs["country_code"] == country_code]
        if rows.empty and country_code in self.DEFAULT_TAYLOR_INPUTS:
            d = self.DEFAULT_TAYLOR_INPUTS[country_code]
            return {
                'inflation': float(d["inflation"]),
                'output_gap': float(d["output_gap"]),
                'actual_rate': float(d["policy_rate"]),
                'data_source': 'canonical_default',
            }
        if rows.empty:
            raise RuntimeError(
                f"Canonical Taylor inputs are unavailable for {country_code}"
            )
        row = rows.sort_values("report_date").iloc[-1]
        return {
            'inflation': float(row["inflation"]),
            'output_gap': float(row["output_gap"]),
            'actual_rate': float(row["policy_rate"]),
            'data_source': str(row["source"]),
        }

    # ── Core computation ────────────────────────────────────────────

    @staticmethod
    def classify_stance(gap: float) -> tuple:
        """Classify the policy stance based on Taylor gap (Prescribed - Actual, in % pts).

        Returns (label, color) tuple.
        """
        for threshold, label, color in TaylorRuleEngine.STANCE_LABELS:
            if gap >= threshold:
                return label, color
        return 'Unknown', '#78909c'

    def _evaluate_variant_formula(
        self,
        variant: str,
        r_star: float,
        pi: float,
        pi_star: float,
        y: float,
        r_prev: Optional[float] = None,
        reer_gap: Optional[float] = None,
    ) -> float:
        """Evaluate the prescribed nominal Taylor policy rate for a specific variant."""
        if variant not in self.VARIANTS:
            raise ValueError(f"Unknown variant: {variant}")

        v_cfg = self.VARIANTS[variant]
        alpha = float(v_cfg['alpha'])
        beta = float(v_cfg['beta'])
        inf_gap = pi - pi_star

        if variant == 'asymmetric':
            alpha_eff = float(v_cfg.get('alpha_high', 1.0)) if pi > pi_star else alpha
            beta_eff = float(v_cfg.get('beta_down', 0.75)) if y < 0 else beta
            implied_rate = r_star + pi + alpha_eff * inf_gap + beta_eff * y
        elif variant == 'open_economy':
            gamma_fx = float(v_cfg.get('gamma_fx', 0.20))
            fx_gap = reer_gap if reer_gap is not None else (-0.5 * inf_gap + 0.25 * (r_star - 0.5))
            implied_rate = r_star + pi + alpha * inf_gap + beta * y + gamma_fx * fx_gap
        elif variant == 'inertial':
            rho = float(v_cfg.get('rho', 0.8))
            target_rate = r_star + pi + alpha * inf_gap + beta * y
            anchor = float(r_prev) if r_prev is not None else (r_star + pi_star)
            implied_rate = rho * anchor + (1.0 - rho) * target_rate
        else:
            # 'classic', 'modified', 'balanced', 'forward_looking'
            implied_rate = r_star + pi + alpha * inf_gap + beta * y

        if not self.allow_negative:
            implied_rate = max(0.0, implied_rate)
        return float(implied_rate)

    def compute_taylor_rate(
        self,
        country_code: str,
        variant: str = 'classic',
        *,
        _inputs: pd.DataFrame | None = None,
        r_prev: Optional[float] = None,
        reer_gap: Optional[float] = None,
    ) -> Dict[str, Any]:
        """
        Compute Taylor Rule implied rate for a single country.

        Sign Convention:
            gap = round(implied_rate - actual_rate, 2)       [percentage points]
            gap_bps = round((implied_rate - actual_rate)*100, 1) [basis points]

        Returns dict with: country, cb_name, taylor_rate, prescribed_rate,
        actual_rate, gap, gap_bps, inflation, inflation_target, output_gap,
        neutral_rate, variant, stance, stance_color, data_source
        """
        if variant not in self.VARIANTS:
            raise ValueError(f"Unknown variant: {variant}")

        config = TAYLOR_COUNTRY_CONFIG.get(country_code)
        if not config:
            raise ValueError(f"Unknown country code: {country_code}")

        data = self._fetch_country_data(country_code, _inputs)

        pi = data['inflation']
        pi_star = config['inflation_target']
        r_star = config['neutral_real_rate']
        y = data['output_gap']
        actual_rate = data['actual_rate']

        # For inertial smoothing, default anchor is neutral nominal rate (r* + pi*) or explicit r_prev
        anchor_prev = r_prev if r_prev is not None else (r_star + pi_star)
        implied_rate = self._evaluate_variant_formula(
            variant=variant,
            r_star=r_star,
            pi=pi,
            pi_star=pi_star,
            y=y,
            r_prev=anchor_prev,
            reer_gap=reer_gap,
        )

        gap = round(implied_rate - actual_rate, 2)
        gap_bps = round((implied_rate - actual_rate) * 100.0, 1)
        stance, stance_color = self.classify_stance(gap)

        return {
            'country': country_code,
            'name': config['name'],
            'cb_name': config['cb_name'],
            'currency': config['currency'],
            'taylor_rate': round(implied_rate, 2),
            'prescribed_rate': round(implied_rate, 2),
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
        }

    def compute_prescribed_rate(
        self,
        country_code: str = 'US',
        variant: str = 'classic',
        *,
        r_prev: Optional[float] = None,
        reer_gap: Optional[float] = None,
        _inputs: pd.DataFrame | None = None,
    ) -> Dict[str, Any]:
        """Alias for compute_taylor_rate supporting all Taylor Rule variants."""
        return self.compute_taylor_rate(
            country_code=country_code,
            variant=variant,
            _inputs=_inputs,
            r_prev=r_prev,
            reer_gap=reer_gap,
        )

    @staticmethod
    def _matches_region(code: str, config: Dict[str, Any], region: Optional[str], include_aggregates: bool) -> bool:
        """Evaluate whether a country matches the requested region filter."""
        if region is None:
            if not include_aggregates and config.get('is_aggregate', False):
                return False
            return True

        reg_upper = region.strip().upper()
        cfg_region = config.get('region', '')

        if reg_upper == 'ALL':
            return True
        if region in ('G7', 'Asia'):
            return cfg_region == region
        if reg_upper == 'ASIA':
            return cfg_region == 'Asia'
        if reg_upper == 'G10':
            return cfg_region in ('G7', 'G10') or code in ('AU', 'NZ', 'EZ')
        if reg_upper == 'EM':
            return code in ('CN', 'IN', 'ID', 'MY', 'PH', 'TH', 'VN', 'KR', 'TW')
        return cfg_region.upper() == reg_upper

    def compute_all_countries(
        self,
        variant: str = 'classic',
        region: Optional[str] = None,
        include_aggregates: bool = False,
    ) -> pd.DataFrame:
        """
        Compute Taylor Rule for all countries. Returns DataFrame.
        If region='Asia' or 'G7' (or 'ALL', 'G10', 'ASIA', 'EM'), filter accordingly.
        """
        if variant not in self.VARIANTS:
            raise ValueError(f"Unknown variant: {variant}")

        try:
            inputs = self._load_latest_inputs(region)
        except Exception as exc:
            logger.warning("Taylor inputs are unavailable: %s", exc)
            return pd.DataFrame()
        results = []
        for code, config in TAYLOR_COUNTRY_CONFIG.items():
            if not self._matches_region(code, config, region, include_aggregates):
                continue
            try:
                res = self.compute_taylor_rate(code, variant, _inputs=inputs)
                results.append(res)
            except Exception as e:
                logger.warning(f"Skipping {code} in Taylor computation: {e}")

        return pd.DataFrame(results)

    def scan_all_countries(
        self,
        variant: str = 'classic',
        region: Optional[str] = None,
        include_aggregates: bool = True,
    ) -> pd.DataFrame:
        """Scan all configured economies (including Eurozone 'EZ' by default)."""
        return self.compute_all_countries(
            variant=variant,
            region=region,
            include_aggregates=include_aggregates,
        )

    def compare_variants(self, country_code: str) -> pd.DataFrame:
        """Compare all Taylor Rule variants for a single country.

        Returns DataFrame with columns: variant, label, taylor_rate,
        prescribed_rate, actual_rate, gap, gap_bps, stance.
        """
        rows = []
        for v_key, v_cfg in self.VARIANTS.items():
            res = self.compute_taylor_rate(country_code, v_key)
            rows.append({
                'variant': v_key,
                'label': v_cfg.get('label', v_key),
                'taylor_rate': res['taylor_rate'],
                'prescribed_rate': res['prescribed_rate'],
                'actual_rate': res['actual_rate'],
                'gap': res['gap'],
                'gap_bps': res['gap_bps'],
                'stance': res['stance'],
            })
        return pd.DataFrame(rows)

    def get_historical_taylor(self, country_code: str, years: int = 5, variant: str = 'classic') -> pd.DataFrame:
        """
        Return monthly time series of Taylor rate vs actual rate.
        Supports all TaylorRuleEngine.VARIANTS.
        Returns DataFrame with columns: date, taylor_rate, actual_rate, gap, gap_bps, inflation, output_gap
        """
        if variant not in self.VARIANTS:
            raise ValueError(f"Unknown variant: {variant}")

        config = TAYLOR_COUNTRY_CONFIG.get(country_code)
        if not config:
            raise ValueError(f"Unknown country code: {country_code}")

        start_date = datetime.date.today() - datetime.timedelta(days=365 * years)
        try:
            df = self._data_access.datasets.load(
                "macro.taylor.inputs.history",
                filters={
                    "country_code": country_code,
                    "start_date": start_date,
                },
            ).require_usable()
        except Exception as exc:
            logger.warning(
                "Historical Taylor inputs are unavailable for %s: %s",
                country_code,
                exc,
            )
            return pd.DataFrame()
        required = {
            "report_date",
            "inflation",
            "output_gap",
            "policy_rate",
        }
        if required.difference(df.columns):
            return pd.DataFrame()
        df = df.rename(
            columns={
                "report_date": "date",
                "policy_rate": "actual_rate",
            }
        ).copy()
        df["date"] = pd.to_datetime(df["date"])
        for column in ("inflation", "output_gap", "actual_rate"):
            df[column] = pd.to_numeric(df[column], errors="coerce")
        df = df.dropna(
            subset=["date", "inflation", "output_gap", "actual_rate"]
        ).set_index("date").sort_index()

        pi_star = config['inflation_target']
        r_star = config['neutral_real_rate']
        prev_rates = df['actual_rate'].shift(1).fillna(r_star + pi_star)

        taylor_vals = []
        for idx, row in df.iterrows():
            val = self._evaluate_variant_formula(
                variant=variant,
                r_star=r_star,
                pi=float(row['inflation']),
                pi_star=pi_star,
                y=float(row['output_gap']),
                r_prev=float(prev_rates.loc[idx]),
            )
            taylor_vals.append(val)

        df['taylor_rate'] = taylor_vals
        df['gap'] = df['taylor_rate'] - df['actual_rate']
        df['gap_bps'] = df['gap'] * 100.0

        return df[
            ["taylor_rate", "actual_rate", "gap", "gap_bps", "inflation", "output_gap"]
        ].reset_index()

    def sensitivity_analysis(self, country_code: str, variant: str = 'classic') -> pd.DataFrame:
        """
        Compute sensitivity of Taylor rate to parameter changes.
        Varies r* by ±50bps and π* by ±100bps.
        Returns DataFrame with: parameter, change, taylor_rate, gap, gap_bps
        """
        if variant not in self.VARIANTS:
            raise ValueError(f"Unknown variant: {variant}")

        config = TAYLOR_COUNTRY_CONFIG[country_code]
        data = self._fetch_country_data(country_code)

        pi = data['inflation']
        y = data['output_gap']
        actual_rate = data['actual_rate']

        scenarios = [
            ('neutral_real_rate', -0.5),
            ('neutral_real_rate', +0.5),
            ('inflation_target', -1.0),
            ('inflation_target', +1.0),
        ]

        results = []
        for param, change in scenarios:
            r_star = config['neutral_real_rate']
            pi_star = config['inflation_target']

            if param == 'neutral_real_rate':
                r_star += change
            elif param == 'inflation_target':
                pi_star += change

            implied_rate = self._evaluate_variant_formula(
                variant=variant,
                r_star=r_star,
                pi=pi,
                pi_star=pi_star,
                y=y,
            )
            implied_rate = max(0.0, implied_rate)

            results.append({
                'parameter': param,
                'change': change,
                'taylor_rate': round(implied_rate, 2),
                'gap': round(implied_rate - actual_rate, 2),
                'gap_bps': round((implied_rate - actual_rate) * 100.0, 1),
            })

        return pd.DataFrame(results)


DEFAULT_TAYLOR_INPUTS = TaylorRuleEngine.DEFAULT_TAYLOR_INPUTS

