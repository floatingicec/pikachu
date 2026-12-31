from __future__ import annotations


import logging
import math
from typing import Any

import pandas as pd

CANDIDATE_COLUMNS = [
    "Candidate",
    "Asset Class",
    "Source",
    "Expression",
    "Priority",
    "Evidence",
]

REVIEW_COLUMNS = CANDIDATE_COLUMNS + [
    "|Z-Score|",
    "Decision Score",
    "Suggested Risk Size",
    "PM Action",
    "Rank Reason",
    "Validation Target",
    "Validation Strategy",
    "Validation Note",
    "Signal Target",
    "Signal Engine",
    "Signal Name",
]

from src.analytics.engines.rates_rv_engine import RatesRVEngine

class TradeIdeaFunnelEngine:
    CANDIDATE_COLUMNS = CANDIDATE_COLUMNS
    REVIEW_COLUMNS = REVIEW_COLUMNS

    @staticmethod
    def _extract_zscore_evidence(evidence: str) -> list[float]:
        import re

        pattern = r"(?:\bz(?:-?score)?\b|z=)\s*[:=]?\s*([-+]?\d+(?:\.\d+)?)"
        return [float(match) for match in re.findall(pattern, str(evidence), flags=re.IGNORECASE)]

    @staticmethod
    def _extract_numeric_evidence(evidence: str, pattern: str) -> float | None:
        import re

        match = re.search(pattern, str(evidence), flags=re.IGNORECASE)
        if not match:
            return None
        try:
            val = float(match.group(1))
        except (TypeError, ValueError):
            return None
        return val if math.isfinite(val) else None

    @classmethod
    def _extract_ann_vol_pct(cls, row: pd.Series | dict[str, Any]) -> float | None:
        """Extract annualized volatility in percent from structured column or numeric evidence token."""
        for col in ("Ann Vol (%)", "ann_vol_pct", "vol_pct", "ann_vol", "daily_vol"):
            val = row.get(col) if isinstance(row, dict) else (row[col] if col in row.index else None)
            if val is not None and pd.notna(val):
                try:
                    num = float(val)
                except (TypeError, ValueError):
                    continue
                if math.isfinite(num) and num > 0:
                    if col == "daily_vol":
                        return (num / 100.0 if num > 0.25 else num) * math.sqrt(252.0) * 100.0
                    if col == "ann_vol" and num <= 1.5:
                        return num * 100.0
                    return num
        evidence = str(row.get("Evidence", "") if isinstance(row, dict) else row.get("Evidence", ""))
        return cls._extract_numeric_evidence(
            evidence,
            r"\b(?:ann(?:ualized)?[_\s]*)?vol\s*[:=]\s*(\d+(?:\.\d+)?)\s*%",
        )

    @classmethod
    def _extract_carry_bps(cls, row: pd.Series | dict[str, Any]) -> float | None:
        """Extract numeric carry (bps) from structured column or numeric evidence token."""
        for col in ("carry_bps", "Carry (bps)"):
            val = row.get(col) if isinstance(row, dict) else (row[col] if col in row.index else None)
            if val is not None and pd.notna(val):
                try:
                    num = float(val)
                except (TypeError, ValueError):
                    continue
                if math.isfinite(num):
                    return num
        evidence = str(row.get("Evidence", "") if isinstance(row, dict) else row.get("Evidence", ""))
        return cls._extract_numeric_evidence(
            evidence,
            r"\bcarry\s*[:=]?\s*([-+]?\d+(?:\.\d+)?)\s*bps?\b",
        )

    @staticmethod
    def _infer_canonical_direction(symbol: str, asset_class: str, z: float, mom_delta: float) -> str:
        """Determine trade direction respecting yield-vs-price quoting conventions.

        For yield-quoted rates instruments (e.g. ``USGG10YR Index``), high yield
        (``z >= +1.0``) means cheap bonds -> fading dislocation is ``LONG`` Duration,
        and low yield (``z <= -1.0``) is ``SHORT`` Duration. Within the neutral band,
        falling yield (``mom_delta < 0``) signals ``LONG`` Duration momentum.
        """
        sym_u = str(symbol or "").upper().strip()
        is_yield_series = (
            str(asset_class or "").strip().lower() == "rates"
            or sym_u.startswith(("USGG", "GTDEM", "GTGBP", "GTJPY", "USOSFR", "EESWE", "JYSO", "BPSWS"))
        )
        if is_yield_series:
            if z >= 1.0:
                return "LONG"
            if z <= -1.0:
                return "SHORT"
            return "LONG" if mom_delta < 0 else "SHORT"
        if z >= 1.0:
            return "SHORT"
        if z <= -1.0:
            return "LONG"
        return "LONG" if mom_delta > 0 else "SHORT"

    @classmethod
    def _review_score_and_reason(cls, row: pd.Series) -> tuple[float, str, float]:
        """Compute quantitative continuous PM review score (zero buzzword-scraping bonuses)."""
        reasons: list[str] = []

        priority = str(row.get("Priority", "")).strip().lower()
        prio_pts = 0.0
        if priority == "high":
            prio_pts = 15.0
            reasons.append("High priority")
        elif priority in {"review", "watch"}:
            prio_pts = 6.0
            reasons.append(priority.title())

        source = str(row.get("Source", ""))
        src_pts = 0.0
        if any(token in source for token in ("RV", "Carry", "Rates")):
            src_pts = 8.0
            reasons.append(f"{source} model")
        elif any(token in source for token in ("Signal", "Asymmetry", "Vol", "Macro", "Canonical", "Taylor", "COT")):
            src_pts = 6.0
            reasons.append(f"{source} model")

        evidence = str(row.get("Evidence", ""))
        zscores = cls._extract_zscore_evidence(evidence)
        max_abs_z = max((abs(num) for num in zscores), default=0.0)
        z_pts = 28.0 * math.tanh(max_abs_z / 2.2)
        if max_abs_z >= 2.0:
            reasons.append(f"large dislocation (|z|={max_abs_z:.2f})")
        elif max_abs_z >= 1.0:
            reasons.append(f"|z|={max_abs_z:.2f}")

        # Quantitative carry-to-vol / Sharpe / percentile-tail extremity (strictly numeric, never keyword presence)
        quant_pts = 0.0
        carry_bps = cls._extract_carry_bps(row)
        ann_vol_pct = cls._extract_ann_vol_pct(row)
        if carry_bps is not None and ann_vol_pct is not None and ann_vol_pct > 0:
            carry_to_vol = (abs(carry_bps) / 100.0) / max(ann_vol_pct, 0.5)
            quant_pts += 12.0 * math.tanh(carry_to_vol)
            reasons.append(f"carry/vol={carry_to_vol:.2f}")
        elif carry_bps is not None:
            quant_pts += 6.0 * math.tanh(abs(carry_bps) / 150.0)
            reasons.append(f"carry={carry_bps:+.0f}bp")

        sharpe_val = cls._extract_numeric_evidence(
            evidence, r"\bsharpe\s*[:=]\s*([-+]?\d+(?:\.\d+)?)"
        )
        if sharpe_val is not None:
            quant_pts += 8.0 * math.tanh(max(sharpe_val, 0.0) / 1.5)
            reasons.append(f"sharpe={sharpe_val:.2f}")

        pct_val = cls._extract_numeric_evidence(
            evidence, r"\b(?:60d\s+)?(?:percentile|pct)\s*[:=]?\s*(\d+(?:\.\d+)?)\s*%"
        )
        if pct_val is not None and 0.0 <= pct_val <= 100.0:
            tail_ext = abs(pct_val - 50.0) / 50.0
            quant_pts += 4.0 * tail_ext

        # Smooth continuous 10..99 score so ties near 100 are eliminated
        raw_score = 38.0 + prio_pts + src_pts + z_pts + quant_pts
        score = round(max(10.0, min(99.0, raw_score)), 1)
        return score, " | ".join(reasons) if reasons else "Baseline candidate", round(max_abs_z, 2)

    @staticmethod
    def _suggested_risk_size(
        score: float,
        max_abs_z: float,
        ann_vol_pct: float | None = None,
        daily_vol: float | None = None,
        target_vol_pct: float = 10.0,
        nav_usd: float = 10_000_000.0,
    ) -> str:
        """Compute volatility-scaled suggested risk allocation (% NAV and 1D 95% VaR)."""
        eff_ann_vol_pct: float | None = None
        if daily_vol is not None and math.isfinite(daily_vol) and daily_vol > 0:
            dv_dec = daily_vol / 100.0 if daily_vol > 0.25 else daily_vol
            eff_ann_vol_pct = dv_dec * math.sqrt(252.0) * 100.0
        elif ann_vol_pct is not None and math.isfinite(ann_vol_pct) and ann_vol_pct > 0:
            eff_ann_vol_pct = float(ann_vol_pct)

        if eff_ann_vol_pct is not None:
            conviction_mult = min(
                1.5,
                max(0.35, 0.45 + (score - 45.0) / 55.0 + 0.12 * min(max_abs_z, 3.0)),
            )
            vol_scale = float(target_vol_pct) / max(eff_ann_vol_pct, 1.0)
            nav_pct = round(min(5.0, max(0.20, 1.0 * conviction_mult * vol_scale)), 2)
            daily_sigma = (eff_ann_vol_pct / 100.0) / math.sqrt(252.0)
            var_k = max(1, int(round(nav_usd * (nav_pct / 100.0) * daily_sigma * 1.645 / 1000.0)))
            return f"{nav_pct:.2f}% NAV (${var_k}k VaR)"

        nav_pct = round(min(2.5, max(0.25, 0.35 + (score - 45.0) / 30.0 + 0.15 * min(max_abs_z, 3.0))), 2)
        var_k = int(round(nav_pct * 100.0))
        return f"{nav_pct:.2f}% NAV (${var_k}k VaR)"

    @staticmethod
    def _pm_action(score: float) -> str:
        if score >= 80:
            return "Prioritize for scenario and risk review"
        if score >= 65:
            return "Review expression and backtest fit"
        return "Monitor until evidence strengthens"

    @classmethod
    def enrich_candidates_for_review(cls, candidates: pd.DataFrame) -> pd.DataFrame:
        """Add PM decision fields without changing the stored candidate schema."""
        if candidates.empty:
            return pd.DataFrame(columns=cls.REVIEW_COLUMNS)

        missing = [col for col in cls.CANDIDATE_COLUMNS if col not in candidates.columns]
        if missing:
            return pd.DataFrame(columns=cls.REVIEW_COLUMNS)

        review = candidates.loc[:, cls.CANDIDATE_COLUMNS].copy()
        scored = candidates.apply(cls._review_score_and_reason, axis=1)
        scores = [s for s, _, _ in scored]
        zvals = [z for _, _, z in scored]
        vols = [cls._extract_ann_vol_pct(candidates.iloc[i]) for i in range(len(candidates))]
        review["|Z-Score|"] = zvals
        review["Decision Score"] = scores
        review["Suggested Risk Size"] = [
            cls._suggested_risk_size(s, z, ann_vol_pct=v)
            for s, z, v in zip(scores, zvals, vols)
        ]
        review["PM Action"] = review["Decision Score"].apply(cls._pm_action)
        review["Rank Reason"] = [r for _, r, _ in scored]
        handoffs = review.apply(lambda row: cls.candidate_to_backtest_prefill(row.to_dict()), axis=1)
        review["Validation Target"] = [handoff["bt_symbol"] for handoff in handoffs]
        review["Validation Strategy"] = [handoff["bt_strategy"] for handoff in handoffs]
        review["Validation Note"] = [handoff["bt_validation_note"] for handoff in handoffs]
        signal_handoffs = review.apply(lambda row: cls.candidate_to_signal_prefill(row.to_dict()), axis=1)
        review["Signal Target"] = [handoff["sig_target"] for handoff in signal_handoffs]
        review["Signal Engine"] = [handoff["sig_engine"] for handoff in signal_handoffs]
        review["Signal Name"] = [handoff["sig_name"] for handoff in signal_handoffs]
        return review.sort_values(
            ["Decision Score", "|Z-Score|", "Candidate"],
            ascending=[False, False, True],
        ).reset_index(drop=True)

    @staticmethod
    def _candidate_instrument(candidate_name: str) -> tuple[str, str]:
        name = str(candidate_name).strip()
        if not name:
            return "", ""
        instrument, action = name.rsplit(" ", maxsplit=1) if " " in name else (name, "")
        return instrument, action.upper()

    @staticmethod
    def _fx_backtest_symbol(instrument: str) -> str:
        clean = instrument.upper().replace(" ", "")
        if len(clean) == 6 and clean.isalpha():
            return f"{clean} Curncy"
        return instrument

    @classmethod
    def candidate_to_backtest_prefill(cls, candidate: dict[str, Any]) -> dict[str, Any]:
        """Map a funnel candidate into a validation/backtest configuration hint."""
        instrument, action = cls._candidate_instrument(str(candidate.get("Candidate", "")))
        asset_class = str(candidate.get("Asset Class", "")).lower()
        source = str(candidate.get("Source", "")).lower()
        expression = str(candidate.get("Expression", "")).lower()

        if asset_class == "rates" or "rates" in source:
            return {
                "bt_symbol": instrument,
                "bt_strategy": "global_rates_pca",
                "bt_mode": "vectorized",
                "bt_params": {
                    "rolling_window": 120,
                    "variance_threshold": 0.95,
                    "z_window": 60,
                },
                "bt_validation_note": "Rates validation: compare the candidate against a global rates PCA dislocation backtest and scenario/risk review.",
            }

        if "vol" in source or "vol" in expression:
            return {
                "bt_symbol": cls._fx_backtest_symbol(instrument),
                "bt_strategy": "vol_risk",
                "bt_mode": "vectorized",
                "bt_params": {
                    "rv_window": 20,
                    "z_threshold": 1.5,
                },
                "bt_validation_note": "FX vol validation: test whether volatility risk premium signals support the option expression.",
            }

        if asset_class == "fx" or len(instrument.replace(" ", "")) == 6:
            return {
                "bt_symbol": cls._fx_backtest_symbol(instrument),
                "bt_strategy": "momentum",
                "bt_mode": "vectorized",
                "bt_params": {
                    "mom_period": 20,
                    "threshold": 0.002,
                },
                "bt_validation_note": f"FX directional validation: test {instrument} {action or 'direction'} against a simple momentum baseline before sizing.",
            }

        return {
            "bt_symbol": instrument,
            "bt_strategy": "mean_reversion",
            "bt_mode": "vectorized",
            "bt_params": {
                "bb_period": 20,
                "bb_std": 2.0,
            },
            "bt_validation_note": "Generic validation: use a mean-reversion baseline and require scenario/risk review before promotion.",
        }

    @staticmethod
    def _safe_identifier(value: str) -> str:
        import re

        cleaned = re.sub(r"[^A-Za-z0-9]+", "_", str(value).strip())
        return cleaned.strip("_") or "Candidate"

    @classmethod
    def candidate_to_signal_prefill(cls, candidate: dict[str, Any]) -> dict[str, Any]:
        """Map a funnel candidate into a Signal Radar configuration draft."""
        instrument, action = cls._candidate_instrument(str(candidate.get("Candidate", "")))
        source = str(candidate.get("Source", ""))
        source_lower = source.lower()
        expression_lower = str(candidate.get("Expression", "")).lower()
        asset_class = str(candidate.get("Asset Class", "")).lower()
        evidence = str(candidate.get("Evidence", ""))

        if "vol" in source_lower or "vol" in expression_lower:
            engine = "VolatilityRiskPremium"
            params = {"rolling_window": 60, "z_threshold": 1.5}
        elif "carry" in source_lower or "carry" in expression_lower:
            engine = "TermStructureCarry"
            params = {"rolling_window": 60, "z_threshold": 2.0}
        elif "rates" in source_lower or asset_class == "rates":
            engine = "MacroRegimeTrend"
            params = {"rolling_window": 90, "z_threshold": 1.5}
        elif "signal" in source_lower:
            engine = "MacroRegimeTrend"
            params = {"rolling_window": 60, "z_threshold": 2.0}
        else:
            engine = "MacroRegimeTrend"
            params = {"rolling_window": 60, "z_threshold": 2.0}

        target = cls._fx_backtest_symbol(instrument) if asset_class == "fx" or len(instrument.replace(" ", "")) == 6 else instrument
        name_parts = [instrument, action, source.replace(" ", "_")]
        name = cls._safe_identifier("_".join(part for part in name_parts if part))
        return {
            "sig_name": name,
            "sig_target": target,
            "sig_engine": engine,
            "sig_params": params,
            "sig_desc": f"{source} candidate from Trade Idea Funnel. Evidence: {evidence}",
        }

    @staticmethod
    def encode_prefill_payload(payload: dict[str, Any]) -> str:
        """Encode a prefill payload for safe use in a Dash URL query string."""
        import base64
        import json

        raw = json.dumps(payload or {}, separators=(",", ":"), sort_keys=True).encode("utf-8")
        return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")

    @staticmethod
    def decode_prefill_payload(search: str | None) -> dict[str, Any]:
        """Decode a prefill query string produced by encode_prefill_payload."""
        if not search:
            return {}

        import base64
        import json
        from urllib.parse import parse_qs, urlparse

        text = str(search).strip()
        query = urlparse(text).query if "?" in text else text.lstrip("?")
        token = parse_qs(query).get("prefill", [None])[0]
        if not token:
            return {}

        try:
            padded = token + ("=" * (-len(token) % 4))
            decoded = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
        except Exception:
            return {}
        return decoded if isinstance(decoded, dict) else {}

    @classmethod
    def build_prefill_href(cls, route: str, payload: dict[str, Any]) -> str:
        """Attach an encoded prefill payload to a workflow route."""
        return f"{route}?prefill={cls.encode_prefill_payload(payload)}"

    @classmethod
    def candidate_to_action_pack(cls, candidate: dict[str, Any]) -> dict[str, Any]:
        """Collect the concrete workflow handoffs for a candidate into one PM action pack."""
        scenario = cls.candidate_to_scenario_prefill(candidate)
        backtest = cls.candidate_to_backtest_prefill(candidate)
        signal = cls.candidate_to_signal_prefill(candidate)
        return {
            "candidate": str(candidate.get("Candidate", "")),
            "priority": str(candidate.get("Priority", "")),
            "evidence": str(candidate.get("Evidence", "")),
            "actions": [
                {
                    "label": "Scenario",
                    "route": "/scenario",
                    "href": cls.build_prefill_href("/scenario", scenario),
                    "summary": f"{scenario['idea_direction']} {scenario['idea_ticker']}",
                    "payload": scenario,
                },
                {
                    "label": "Backtest",
                    "route": "/backtest",
                    "href": cls.build_prefill_href("/backtest", backtest),
                    "summary": f"{backtest['bt_strategy']} on {backtest['bt_symbol']}",
                    "payload": backtest,
                },
                {
                    "label": "Signal",
                    "route": "/signals",
                    "href": cls.build_prefill_href("/signals", signal),
                    "summary": f"{signal['sig_engine']} on {signal['sig_target']}",
                    "payload": signal,
                },
            ],
        }

    @classmethod
    def top_action_packs(cls, candidates: pd.DataFrame, limit: int = 3) -> list[dict[str, Any]]:
        """Return action packs for the highest-ranked candidates."""
        if candidates.empty:
            return []
        review = cls.enrich_candidates_for_review(candidates)
        if review.empty:
            return []
        return [cls.candidate_to_action_pack(row.to_dict()) for _, row in review.head(limit).iterrows()]

    @classmethod
    def build_fx_carry_candidates(cls, carry: pd.DataFrame) -> pd.DataFrame:
        """Normalize FX carry scanner rows for the common planning queue."""
        if carry.empty:
            return pd.DataFrame(columns=cls.CANDIDATE_COLUMNS)

        required = {"pair", "carry_bps", "carry_zscore", "fwd_zscore", "basis_zscore"}
        if not required.issubset(carry.columns):
            return pd.DataFrame(columns=cls.CANDIDATE_COLUMNS)

        candidates: list[dict[str, str]] = []
        for row in carry.itertuples(index=False):
            pair = str(row.pair)
            carry_bps = float(row.carry_bps)
            carry_z = float(row.carry_zscore)
            forward_z = float(row.fwd_zscore)
            basis_z = float(row.basis_zscore)
            direction = "LONG" if carry_bps >= 0 else "SHORT"
            dir_sign = 1.0 if carry_bps >= 0 else -1.0
            priority = "High" if abs(carry_z) >= 2.0 and (dir_sign * forward_z) > -1.0 else "Watch"
            candidates.append(
                {
                    "Candidate": f"{pair} {direction}",
                    "Asset Class": "FX",
                    "Source": "FX Carry",
                    "Expression": "Forward",
                    "Priority": priority,
                    "Evidence": (
                        f"Carry {carry_bps:+.0f} bps | Carry Z {carry_z:+.1f} | "
                        f"Forward Z {forward_z:+.1f}"
                        + (f" | Basis Z {basis_z:+.1f}" if math.isfinite(basis_z) else " | Basis Z N/A")
                    ),
                }
            )

        result = pd.DataFrame(candidates, columns=cls.CANDIDATE_COLUMNS)
        return result.sort_values("Priority", key=lambda s: s.eq("High"), ascending=False).reset_index(drop=True)

    @classmethod
    def build_rates_rv_idea_candidates(cls, ideas: pd.DataFrame) -> pd.DataFrame:
        """Convert RatesRVEngine.generate_trade_ideas() output to CANDIDATE_COLUMNS format."""
        if ideas.empty:
            return pd.DataFrame(columns=cls.CANDIDATE_COLUMNS)

        required = {"Currency", "Tenor", "Strategy", "Direction", "Conviction", "Rationale"}
        if not required.issubset(ideas.columns):
            return pd.DataFrame(columns=cls.CANDIDATE_COLUMNS)

        rows: list[dict[str, str]] = []
        for row in ideas.itertuples(index=False):
            conviction = int(row.Conviction)
            rows.append({
                "Candidate": f"{row.Currency} {row.Tenor} {row.Direction}",
                "Asset Class": "Rates",
                "Source": "Rates RV Engine",
                "Expression": row.Strategy,
                "Priority": "High" if conviction >= 4 else "Watch",
                "Evidence": str(row.Rationale),
            })
        return pd.DataFrame(rows, columns=cls.CANDIDATE_COLUMNS)

    @classmethod
    def build_fx_vol_candidates(cls, ideas: pd.DataFrame) -> pd.DataFrame:
        """Convert FXAnalyticsEngine.generate_trade_ideas() output to CANDIDATE_COLUMNS format."""
        if ideas.empty:
            return pd.DataFrame(columns=cls.CANDIDATE_COLUMNS)

        required = {"Pair", "Strategy", "Direction", "Conviction", "Rationale"}
        if not required.issubset(ideas.columns):
            return pd.DataFrame(columns=cls.CANDIDATE_COLUMNS)

        rows: list[dict[str, str]] = []
        for row in ideas.itertuples(index=False):
            conviction = int(row.Conviction)
            rows.append({
                "Candidate": f"{row.Pair} {row.Direction}",
                "Asset Class": "FX",
                "Source": "FX Vol Engine",
                "Expression": row.Strategy,
                "Priority": "High" if conviction >= 4 else "Watch",
                "Evidence": str(row.Rationale),
            })
        return pd.DataFrame(rows, columns=cls.CANDIDATE_COLUMNS)

    @classmethod
    def build_asymmetry_candidates(cls, ideas: list) -> pd.DataFrame:
        """Convert AsymmetryScanner.get_all_opportunities() output to CANDIDATE_COLUMNS format."""
        if not ideas:
            return pd.DataFrame(columns=cls.CANDIDATE_COLUMNS)

        rows: list[dict[str, str]] = []
        for opp in ideas:
            rows.append({
                "Candidate": f"{opp.instrument} {opp.direction}",
                "Asset Class": "Cross-Asset",
                "Source": f"Asymmetry ({opp.scanner})",
                "Expression": "Asymmetry Trade",
                "Priority": "High" if opp.confidence == "High" else "Watch",
                "Evidence": opp.rationale,
            })
        return pd.DataFrame(rows, columns=cls.CANDIDATE_COLUMNS)

    @classmethod
    def build_signal_candidates(cls, ideas: list) -> pd.DataFrame:
        """Convert SignalEngine.run_all_strategies() output to CANDIDATE_COLUMNS format."""
        if not ideas:
            return pd.DataFrame(columns=cls.CANDIDATE_COLUMNS)
            
        rows: list[dict[str, str]] = []
        for sig in ideas:
            direction = "LONG" if sig.direction > 0 else "SHORT"
            rows.append({
                "Candidate": f"{sig.asset} {direction}",
                "Asset Class": "Cross-Asset",
                "Source": f"Signal ({sig.strategy})",
                "Expression": "Quantitative Signal",
                "Priority": "High" if sig.confidence >= 0.8 else "Watch",
                "Evidence": sig.rationale,
            })
        return pd.DataFrame(rows, columns=cls.CANDIDATE_COLUMNS)

    @classmethod
    def _generate_fast_canonical_candidates(cls) -> pd.DataFrame:
        """Compute live cross-asset Z-score trade candidates directly from canonical daily_prices (< 0.5s)."""
        import datetime as _dt
        from src.data import unified_dao
        from src.data.access.types import AccessPolicy

        specs = [
            ("EURUSD Curncy", "EURUSD", "FX", "Spot / 3M Risk Reversal", "EURUSD Spot"),
            ("USDJPY Curncy", "USDJPY", "FX", "Spot / Carry", "USDJPY Spot"),
            ("EURV1M Curncy", "EURUSD 1M Vol", "FX", "1M Straddle / VRP", "EURV1M"),
            ("JPYV1M Curncy", "USDJPY 1M Vol", "FX", "1M Straddle / Skew", "JPYV1M"),
            ("USGG10YR Index", "US 10Y Duration", "Rates", "UST 10Y Outright", "US10Y"),
            ("SPX Index", "SPX Equity", "Equity", "Index Futures", "SPX"),
            ("HSI Index", "HSI Equity", "Equity", "Index Futures", "HSI"),
            ("XAU Curncy", "Gold (XAU)", "Commodity", "Spot / Futures", "XAU"),
            ("CL1 Comdty", "WTI Crude (CL1)", "Commodity", "Front-Month Future", "CL1"),
        ]
        now_utc = _dt.datetime.now(_dt.timezone.utc)
        end_d = _dt.date.today()
        start_d = end_d - _dt.timedelta(days=180)
        syms = tuple(s[0] for s in specs)
        try:
            from src.data.access.live_helpers import load_live_history
            res = load_live_history(
                unified_dao,
                symbols=syms,
                start=start_d,
                end=end_d,
                fields=("close_price",),
            )
            df = getattr(res, "data", None)
        except Exception:
            df = None
        if not isinstance(df, pd.DataFrame) or df.empty:
            return pd.DataFrame(columns=cls.CANDIDATE_COLUMNS)

        rows = []
        for sym, label, asset_cls, expr, short_name in specs:
            if sym not in df.columns:
                continue
            s = pd.to_numeric(df[sym], errors="coerce").dropna()
            if len(s) < 30:
                continue
            win = min(60, len(s))
            sub = s.tail(win)
            std = float(sub.std())
            if std <= 1e-8:
                continue
            z = float((s.iloc[-1] - sub.mean()) / std)
            pct = float((sub <= s.iloc[-1]).mean() * 100.0)
            mom_delta = float(s.iloc[-1] - s.iloc[-min(20, len(s))])
            direction = cls._infer_canonical_direction(sym, asset_cls, z, mom_delta)
            is_yield = asset_cls.lower() == "rates" or sym.upper().startswith(("USGG", "GTDEM", "GTGBP", "GTJPY", "USOSFR"))
            if is_yield:
                # Approximate 10Y duration-equivalent annualized price vol (%) from daily yield change std
                dy = sub.diff().dropna()
                ann_vol_pct = float(dy.std() * math.sqrt(252.0) * 7.8) if len(dy) >= 5 else 0.0
            else:
                rets = sub.pct_change().dropna()
                ann_vol_pct = float(rets.std() * math.sqrt(252.0) * 100.0) if len(rets) >= 5 else 0.0
            vol_token = f" | vol={ann_vol_pct:.1f}%" if math.isfinite(ann_vol_pct) and ann_vol_pct > 0 else ""
            priority = "High" if abs(z) >= 1.5 else "Watch"
            rows.append({
                "Candidate": f"{label} {direction}",
                "Asset Class": asset_cls,
                "Source": "Canonical Cross-Asset Z",
                "Expression": expr,
                "Priority": priority,
                "Evidence": f"{short_name} close {float(s.iloc[-1]):.2f} | z={z:+.2f}{vol_token} | 60D pct={pct:.0f}%",
            })
        return pd.DataFrame(rows, columns=cls.CANDIDATE_COLUMNS)

    @classmethod
    def build_macro_scoring_candidates(cls, scores: pd.DataFrame) -> pd.DataFrame:
        """Convert 9-Angle Macro Scoring rows (min 4/9 angle coverage) into CANDIDATE_COLUMNS."""
        if scores is None or scores.empty:
            return pd.DataFrame(columns=cls.CANDIDATE_COLUMNS)
        from src.strategies.macro_framework import COUNTRY_INFO

        angle_cols = [
            "bop_score", "inflation_score", "growth_score", "financial_score",
            "monetary_score", "fiscal_score", "tot_score", "capital_flows_score", "political_score",
        ]
        short_cols = ["CA", "CPI", "GROWTH", "FCI", "MON", "GFS", "TOT", "KA", "WGI"]
        cols_present = [c for c in angle_cols if c in scores.columns] or [c for c in short_cols if c in scores.columns]
        cc_col = "country_code" if "country_code" in scores.columns else ("Country" if "Country" in scores.columns else None)
        comp_col = "composite_score" if "composite_score" in scores.columns else ("Composite Score" if "Composite Score" in scores.columns else None)
        sent_col = "overall_sentiment" if "overall_sentiment" in scores.columns else ("Sentiment" if "Sentiment" in scores.columns else None)
        if not cc_col or not comp_col or not cols_present:
            return pd.DataFrame(columns=cls.CANDIDATE_COLUMNS)

        work = scores.copy()
        work["_comp"] = pd.to_numeric(work[comp_col], errors="coerce")
        work["_n_ang"] = work[cols_present].apply(pd.to_numeric, errors="coerce").notna().sum(axis=1)
        elig = work[(work["_n_ang"] >= 4) & work["_comp"].notna()].copy()
        if len(elig) < 3:
            return pd.DataFrame(columns=cls.CANDIDATE_COLUMNS)
        std = float(elig["_comp"].std())
        if not math.isfinite(std) or std <= 1e-8:
            return pd.DataFrame(columns=cls.CANDIDATE_COLUMNS)
        mean_v = float(elig["_comp"].mean())
        rows: list[dict[str, str]] = []
        for _, r in elig.iterrows():
            z = float((r["_comp"] - mean_v) / std)
            if abs(z) < 0.8:
                continue
            cc = str(r[cc_col]).upper().strip()
            ccy = COUNTRY_INFO.get(cc, {}).get("currency", cc)
            direction = "LONG" if z > 0 else "SHORT"
            sent = str(r.get(sent_col, "neutral") if sent_col else "neutral")
            rows.append({
                "Candidate": f"{ccy} Macro {direction}",
                "Asset Class": "FX",
                "Source": "Macro Scoring",
                "Expression": "Macro Fundamental Basket",
                "Priority": "High" if abs(z) >= 1.5 else "Watch",
                "Evidence": f"Score {float(r['_comp']):.1f}/100 ({int(r['_n_ang'])}/9 angles) | z={z:+.2f} | {sent}",
            })
        return pd.DataFrame(rows, columns=cls.CANDIDATE_COLUMNS)

    @classmethod
    def build_taylor_rule_candidates(cls, taylor_df: pd.DataFrame) -> pd.DataFrame:
        """Convert Taylor Rule policy gaps (|gap_bps| >= 100) into rates PAY/RECEIVE candidates."""
        if taylor_df is None or taylor_df.empty:
            return pd.DataFrame(columns=cls.CANDIDATE_COLUMNS)
        req = {"currency", "taylor_rate", "actual_rate", "gap_bps"}
        if not req.issubset(taylor_df.columns):
            return pd.DataFrame(columns=cls.CANDIDATE_COLUMNS)

        work = taylor_df.copy()
        work["_gap"] = pd.to_numeric(work["gap_bps"], errors="coerce")
        work = work[work["_gap"].notna()].copy()
        if work.empty:
            return pd.DataFrame(columns=cls.CANDIDATE_COLUMNS)
        std = float(work["_gap"].std()) if len(work) > 1 else 100.0
        std = std if (math.isfinite(std) and std > 1e-6) else 100.0
        mean_g = float(work["_gap"].mean())
        rows: list[dict[str, str]] = []
        for _, r in work.iterrows():
            gap = float(r["_gap"])
            if abs(gap) < 100.0:
                continue
            ccy = str(r["currency"]).upper().strip()
            direction = "PAY" if gap >= 100.0 else "RECEIVE"
            z = (gap - mean_g) / std
            stance = str(r.get("stance") or "Policy Gap")
            rows.append({
                "Candidate": f"{ccy} 2Y {direction}",
                "Asset Class": "Rates",
                "Source": "Taylor Rule",
                "Expression": "2Y OIS Policy Gap",
                "Priority": "High" if abs(gap) >= 175.0 else "Watch",
                "Evidence": f"Taylor {float(r['taylor_rate']):.2f}% vs Policy {float(r['actual_rate']):.2f}% ({gap:+.0f} bps) | z={z:+.2f} | {stance}",
            })
        return pd.DataFrame(rows, columns=cls.CANDIDATE_COLUMNS)

    @classmethod
    def build_cftc_cot_candidates(cls, fx_snaps: list, cmd_df: pd.DataFrame | None = None) -> pd.DataFrame:
        """Convert CFTC COT FX & commodity crowding extremes (|3Y z| >= 1.5) with strict IMM polarity."""
        quote_usd_imm = {"EUR", "GBP", "AUD", "NZD"}
        rows: list[dict[str, str]] = []
        for snap in fx_snaps or []:
            z = getattr(snap, "zscore_3y", None)
            if z is None or not math.isfinite(float(z)) or abs(float(z)) < 1.5:
                continue
            z = float(z)
            asset = str(getattr(snap, "asset", "")).upper().strip()
            pair = str(getattr(snap, "ccy_pair", asset)).upper().strip()
            # Crowded short foreign ccy (z < 0) -> squeeze UP foreign ccy
            is_quote_usd = asset in quote_usd_imm
            direction = ("LONG" if is_quote_usd else "SHORT") if z <= -1.5 else ("SHORT" if is_quote_usd else "LONG")
            pct = float(getattr(snap, "percentile_3y", 50.0) or 50.0)
            sig = str(getattr(snap, "signal", "EXTREME"))
            sqz = str(getattr(snap, "squeeze_risk", "ELEVATED"))
            rows.append({
                "Candidate": f"{pair} {direction}",
                "Asset Class": "FX",
                "Source": "CFTC COT Positioning",
                "Expression": "Contrarian Squeeze / Crowding",
                "Priority": "High" if abs(z) >= 2.0 else "Watch",
                "Evidence": f"COT 3Y z={z:+.2f} ({pct:.0f}%ile) | {sig} | Squeeze {sqz}",
            })
        if isinstance(cmd_df, pd.DataFrame) and not cmd_df.empty and "3Y Z-Score" in cmd_df.columns:
            for _, r in cmd_df.iterrows():
                try:
                    z = float(r["3Y Z-Score"])
                except (TypeError, ValueError):
                    continue
                if not math.isfinite(z) or abs(z) < 1.5:
                    continue
                contract = str(r.get("Contract") or r.get("Commodity") or "").strip()
                direction = "LONG" if z <= -1.5 else "SHORT"
                pct = float(r.get("3Y %ile", 50.0) or 50.0)
                sig = str(r.get("Crowding Signal") or "EXTREME")
                rows.append({
                    "Candidate": f"{contract} {direction}",
                    "Asset Class": "Commodity",
                    "Source": "CFTC COT Positioning",
                    "Expression": "Contrarian Squeeze / Crowding",
                    "Priority": "High" if abs(z) >= 2.0 else "Watch",
                    "Evidence": f"COT 3Y z={z:+.2f} ({pct:.0f}%ile) | {sig}",
                })
        return pd.DataFrame(rows, columns=cls.CANDIDATE_COLUMNS)

    @classmethod
    def generate_and_save_all_ideas(cls) -> None:
        """Run scanners concurrently with strict timeouts so UI clicks never stall."""
        import concurrent.futures
        import datetime
        from src.core.trade_ideas_db import save_candidates

        def _run_fx_carry():
            from src.analytics.engines.fx_carry_engine import FXCarryEngine
            from src.data import unified_dao
            df = FXCarryEngine.fetch_latest_fx_carry()
            if df is None or df.empty:
                df = unified_dao.datasets.load("analytics.fx_carry.latest", max_age_hours=24.0).require_usable()
            return cls.build_fx_carry_candidates(df)

        def _run_rates_rv():
            import src.core.config_ideas as cfg
            engine = RatesRVEngine()
            parts = []
            for currency, curve_key in [("USD", "USD-IRS"), ("EUR", "EUR-IRS"), ("HKD", "HKD-OIS")]:
                ideas = engine.generate_trade_ideas(currency, curve_key, datetime.date.today(), lookback_days=cfg.RATES_RV_LOOKBACK_DAYS)
                parts.append(cls.build_rates_rv_idea_candidates(ideas))
            return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=cls.CANDIDATE_COLUMNS)

        def _run_fx_vol():
            from src.risk.fx_analytics_engine import get_fx_analytics_engine
            import src.core.config_ideas as cfg
            fx_engine = get_fx_analytics_engine()
            pairs = ["EURUSD", "USDJPY", "GBPUSD", "AUDUSD", "USDCAD", "USDCNH", "USDCHF"]
            ideas = fx_engine.generate_trade_ideas(pairs, tenor="3M", lookback_years=cfg.FX_VOL_LOOKBACK_YEARS)
            return cls.build_fx_vol_candidates(ideas)

        def _run_signal():
            from src.strategies.signal_engine import SignalEngine
            import src.core.config_ideas as cfg
            signal_engine = SignalEngine(min_confidence=cfg.SIGNAL_MIN_CONFIDENCE)
            return cls.build_signal_candidates(signal_engine.run_all_strategies())

        def _run_macro_scoring():
            from src.data import unified_dao
            df = unified_dao.datasets.load("macro.scores.latest_all", filters={}).require_usable()
            return cls.build_macro_scoring_candidates(df)

        def _run_taylor_rule():
            from src.risk.taylor_rule_engine import TaylorRuleEngine
            df = TaylorRuleEngine().compute_all_countries()
            return cls.build_taylor_rule_candidates(df)

        def _run_cftc_cot():
            from src.risk.positioning_engine import PositioningEngine
            pe = PositioningEngine()
            fx_snaps = pe.get_fx_positioning()
            cmd_out = pe.get_commodity_positioning()
            cmd_df = cmd_out[0] if isinstance(cmd_out, (list, tuple)) and cmd_out else (cmd_out if isinstance(cmd_out, pd.DataFrame) else pd.DataFrame())
            return cls.build_cftc_cot_candidates(fx_snaps, cmd_df)

        tasks = {
            "Canonical Cross-Asset": cls._generate_fast_canonical_candidates,
            "FX Carry": _run_fx_carry,
            "Rates RV": _run_rates_rv,
            "FX Vol": _run_fx_vol,
            "Signal Engine": _run_signal,
            "Macro Scoring": _run_macro_scoring,
            "Taylor Rule": _run_taylor_rule,
            "CFTC COT": _run_cftc_cot,
        }
        import threading
        import time

        _log = logging.getLogger(__name__)
        sem = threading.Semaphore(8)
        res_lock = threading.Lock()
        results: dict[str, tuple[pd.DataFrame | None, Exception | None]] = {}

        def _worker(task_name: str, fn) -> None:
            with sem:
                try:
                    out = fn()
                    with res_lock:
                        results[task_name] = (out, None)
                except Exception as exc:
                    with res_lock:
                        results[task_name] = (None, exc)

        # Use daemon threads so timed-out scanners never stall Python interpreter
        # shutdown via concurrent.futures.thread._python_exit.
        threads: list[tuple[str, threading.Thread]] = []
        for name, fn in tasks.items():
            th = threading.Thread(
                target=_worker,
                args=(name, fn),
                name=f"funnel-{name}",
                daemon=True,
            )
            th.start()
            threads.append((name, th))

        deadline = time.monotonic() + 4.5
        for _name, th in threads:
            remaining = deadline - time.monotonic()
            if remaining > 0.0:
                th.join(timeout=remaining)

        frames = []
        with res_lock:
            snapshot = dict(results)
        for name, _th in threads:
            if name not in snapshot:
                _log.warning("Scanner %s timed out (>4.5s); skipped", name)
                continue
            res_df, exc = snapshot[name]
            if exc is not None:
                _log.warning("Scanner %s failed: %s", name, exc)
            elif isinstance(res_df, pd.DataFrame) and not res_df.empty:
                frames.append(res_df)

        if frames:
            all_candidates = pd.concat(frames, ignore_index=True).drop_duplicates(subset=["Candidate", "Source"])
            if not all_candidates.empty:
                save_candidates(all_candidates)

    @classmethod
    def load_candidates(cls) -> pd.DataFrame:
        """Load active candidates from the database."""
        try:
            from src.core.trade_ideas_db import load_active_candidates
            df = load_active_candidates()
            if df is not None and not df.empty:
                return df
        except Exception as e:
            logging.getLogger(__name__).error(f"Failed to load ideas from DB: {e}")
        return pd.DataFrame(columns=cls.CANDIDATE_COLUMNS)

    @classmethod
    def candidate_to_scenario_prefill(cls, candidate: dict[str, Any]) -> dict[str, str]:
        """Translate asset-specific actions into the Scenario Planner's directions."""
        name = str(candidate["Candidate"])
        instrument, action = name.rsplit(" ", maxsplit=1)
        action_clean = action.upper().strip()
        direction = {
            "LONG": "LONG",
            "SHORT": "SHORT",
            "RECEIVE": "LONG",
            "PAY": "SHORT",
            "STEEPENER": "LONG",
            "FLATTENER": "SHORT",
            "CARRY": "LONG",
            "RV": "LONG",
        }.get(action_clean, "LONG")
        return {
            "idea_name": name,
            "idea_ticker": instrument,
            "idea_direction": direction,
            "idea_thesis": str(candidate.get("Evidence", "")),
        }

