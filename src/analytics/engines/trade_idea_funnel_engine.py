from __future__ import annotations


import logging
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
    "Decision Score",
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

    @classmethod
    def _review_score_and_reason(cls, row: pd.Series) -> tuple[int, str]:
        score = 50
        reasons: list[str] = []

        priority = str(row.get("Priority", "")).strip().lower()
        if priority == "high":
            score += 25
            reasons.append("High priority")
        elif priority in {"review", "watch"}:
            score += 8
            reasons.append(priority.title())

        source = str(row.get("Source", ""))
        if any(token in source for token in ("RV", "Carry", "Signal", "Asymmetry", "Vol")):
            score += 8
            reasons.append(f"{source} evidence")

        evidence = str(row.get("Evidence", ""))
        zscores = cls._extract_zscore_evidence(evidence)
        max_abs_z = max((abs(num) for num in zscores), default=0.0)
        if max_abs_z >= 2.0:
            score += 12
            reasons.append("large dislocation")
        if any(word in evidence.lower() for word in ("confirms", "carry", "percentile", "z=")):
            score += 5
            reasons.append("supporting evidence")

        score = max(0, min(100, score))
        return score, " | ".join(reasons) if reasons else "Baseline candidate"

    @staticmethod
    def _pm_action(score: int) -> str:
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
        scored = review.apply(cls._review_score_and_reason, axis=1)
        review["Decision Score"] = [score for score, _ in scored]
        review["PM Action"] = review["Decision Score"].apply(cls._pm_action)
        review["Rank Reason"] = [reason for _, reason in scored]
        handoffs = review.apply(lambda row: cls.candidate_to_backtest_prefill(row.to_dict()), axis=1)
        review["Validation Target"] = [handoff["bt_symbol"] for handoff in handoffs]
        review["Validation Strategy"] = [handoff["bt_strategy"] for handoff in handoffs]
        review["Validation Note"] = [handoff["bt_validation_note"] for handoff in handoffs]
        signal_handoffs = review.apply(lambda row: cls.candidate_to_signal_prefill(row.to_dict()), axis=1)
        review["Signal Target"] = [handoff["sig_target"] for handoff in signal_handoffs]
        review["Signal Engine"] = [handoff["sig_engine"] for handoff in signal_handoffs]
        review["Signal Name"] = [handoff["sig_name"] for handoff in signal_handoffs]
        return review.sort_values(
            ["Decision Score", "Priority", "Candidate"],
            ascending=[False, True, True],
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
            priority = "High" if abs(carry_z) >= 2.0 and forward_z > -1.0 else "Watch"
            candidates.append(
                {
                    "Candidate": f"{pair} {direction}",
                    "Asset Class": "FX",
                    "Source": "FX Carry",
                    "Expression": "Forward",
                    "Priority": priority,
                    "Evidence": (
                        f"Carry {carry_bps:+.0f} bps | Carry Z {carry_z:+.1f} | "
                        f"Forward Z {forward_z:+.1f} | Basis Z {basis_z:+.1f}"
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
    def generate_and_save_all_ideas(cls) -> None:
        """Run all scanners and engines to generate ideas and save them to the DB."""
        import datetime
        from src.core.trade_ideas_db import save_candidates
        
        frames = []
        
        # 1. FX Carry
        try:
            def load_latest_carry():
                from src.data import dao, unified_dao
                return unified_dao.datasets.load("analytics.fx_carry.latest").require_usable()

            frames.append(cls.build_fx_carry_candidates(load_latest_carry()))
        except Exception as e:
            logging.getLogger(__name__).warning("Failed to generate FX Carry ideas: %s", e)
            
        # 2. Rates RV
        try:
            import src.core.config_ideas as cfg
            engine = RatesRVEngine()
            for currency, curve_key in [("USD", "USD-IRS"), ("EUR", "EUR-IRS"), ("HKD", "HKD-OIS")]:
                ideas = engine.generate_trade_ideas(currency, curve_key, datetime.date.today(), lookback_days=cfg.RATES_RV_LOOKBACK_DAYS)
                frames.append(cls.build_rates_rv_idea_candidates(ideas))
        except Exception as e:
            logging.getLogger(__name__).warning("Failed to generate Rates RV ideas: %s", e)

        # 3. FX Vol
        try:
            from src.risk.fx_analytics_engine import get_fx_analytics_engine
            import src.core.config_ideas as cfg
            fx_engine = get_fx_analytics_engine()
            pairs = ["EURUSD", "USDJPY", "GBPUSD", "AUDUSD", "USDCAD", "USDCNH", "USDCHF"]
            ideas = fx_engine.generate_trade_ideas(pairs, tenor="3M", lookback_years=cfg.FX_VOL_LOOKBACK_YEARS)
            frames.append(cls.build_fx_vol_candidates(ideas))
        except Exception as e:
            logging.getLogger(__name__).warning("Failed to generate FX Vol ideas: %s", e)

        # 4. Asymmetry Scanner
        try:
            from src.risk.asymmetry_scanner import get_all_opportunities
            frames.append(cls.build_asymmetry_candidates(get_all_opportunities()))
        except Exception as e:
            logging.getLogger(__name__).warning("Failed to generate Asymmetry ideas: %s", e)
            
        # 5. Signal Engine
        try:
            from src.strategies.signal_engine import SignalEngine
            import src.core.config_ideas as cfg
            signal_engine = SignalEngine(min_confidence=cfg.SIGNAL_MIN_CONFIDENCE)
            frames.append(cls.build_signal_candidates(signal_engine.run_all_strategies()))
        except Exception as e:
            logging.getLogger(__name__).warning("Failed to generate Signal Engine ideas: %s", e)

        if frames:
            all_candidates = pd.concat(frames, ignore_index=True)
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

