"""
Central Bank Hawk/Dove Policy Scoring & 2-Tier Escalation Cascade.
Faithfully models Institutional Slide 18, 19, 20 & 21 scoring rubrics,
abstention gates, and cost-efficient 79% cheap / 21% flagship escalation ladder.
"""

import re
from typing import List, Optional, Tuple
from src.rag.schemas.hawk_dove import (
    HawkDoveScoreExtract,
    EnsembleProvenance,
    PolicyStance,
    PolicyBias,
    PolicyPace,
    PolicyNextMove,
)

_PRE_NEGATION_RE = re.compile(
    r"\b(?:"
    r"no|not|never|neither|nor|without|against|hardly|scarcely|"
    r"unlikely(?:\s+to)?|doubtful|improbable|"
    r"rule[sd]?\s+out|ruling\s+out|ruled\s+out|"
    r"don'?t|do\s+not|doesn'?t|does\s+not|did\s+not|didn'?t|"
    r"won'?t|will\s+not|would\s+not|wouldn'?t|cannot|can'?t|"
    r"no\s+longer|no\s+need\s+(?:for|to)|little\s+need\s+(?:for|to)|"
    r"not\s+expect(?:ing)?|don'?t\s+expect|do\s+not\s+expect|"
    r"stop(?:ped)?|end(?:ed|ing)?|done\s+with|done\s+raising|"
    r"push(?:ed|ing)?\s+back\s+on|reject(?:ed|ing)?|avoid(?:ing)?|"
    r"no\s+appetite\s+(?:for|to)|not\s+warrant(?:ed)?|unwarranted|unnecessary"
    r")\b",
    re.IGNORECASE,
)

_POST_NEGATION_RE = re.compile(
    r"^\s*(?:is|are|was|were|remain[s]?|look[s]?|seem[s]?|appear[s]?)?\s*"
    r"(?:unlikely|not\s+(?:likely|needed|necessary|warranted|appropriate|expected|on\s+the\s+table)|"
    r"off\s+the\s+table|ruled\s+out|unnecessary|unwarranted|behind\s+us|over|unlikely\s+to\s+be\s+needed)\b",
    re.IGNORECASE,
)

_CLAUSE_BREAK_RE = re.compile(r"[.;!?,\n]|\b(?:but|however|although|though|yet|whereas|while)\b", re.IGNORECASE)


class HawkDoveCascadeScorer:
    """
    Evaluates central bank communications across a strict 21-point rubric (-10 to +10),
    enforcing abstention gates and a 2-tier cost/confidence escalation ladder.
    """

    # Scoring Rubric Benchmark Boundaries (Slide 19 / IMG_2778.JPG)
    # -10: Emergency easing / extraordinary liquidity
    # -8/-9: Aggressive / 50bp+ front-loaded cut
    # -5/-6: Standard 25bp cut / easing bias
    # -1 to -3: Hold with dovish lean / downside inflation risks
    # 0: Data-dependent hold / balanced two-sided risks
    # +1 to +3: Hold with hawkish lean / upside inflation concerns / higher-for-longer
    # +5/+6: Standard 25bp hike / firm tightening bias
    # +8/+9: Aggressive / 50bp+ front-loaded hike
    # +10: Emergency tightening / inflation crisis defense

    @staticmethod
    def _is_match_negated(low_text: str, start: int, end: int) -> bool:
        """Detect clause-scoped pre- or post-negation around a cue phrase match."""
        # Prefix window inside the same clause (up to 48 chars before match)
        raw_pre = low_text[max(0, start - 48):start]
        parts = _CLAUSE_BREAK_RE.split(raw_pre)
        clause_pre = parts[-1] if parts else raw_pre
        if _PRE_NEGATION_RE.search(clause_pre):
            return True

        # Suffix window inside the same clause (up to 40 chars after match)
        raw_post = low_text[end:min(len(low_text), end + 40)]
        post_parts = _CLAUSE_BREAK_RE.split(raw_post)
        clause_post = post_parts[0] if post_parts else raw_post
        if _POST_NEGATION_RE.search(clause_post):
            return True
        return False

    @classmethod
    def score_text_heuristic(cls, text: str, speaker_name: str, institution: str, date: str) -> HawkDoveScoreExtract:
        """
        Fast offline heuristic evaluation modeling the 21-point rubric, clause-scoped negation,
        and abstention gate. Explicitly tags ``mode='heuristic_offline'`` with no LLM model IDs.
        """
        low = text.lower()

        # 1. Abstention Gate Check
        # If speech is purely academic, retrospective, historical, or administrative
        conjuncture_keywords = [
            "inflation", "policy rate", "target rate", "monetary policy", "labor market",
            "employment", "economic outlook", "hike", "cut", "tightening", "easing",
            "restrictive", "accommodative", "balance sheet", "qt", "fomc", "mpc",
            "governing council", "hawkish", "dovish",
        ]
        has_conjuncture = any(k in low for k in conjuncture_keywords)

        if not has_conjuncture or len(text.strip()) < 20:
            return HawkDoveScoreExtract(
                speaker_name=speaker_name,
                institution=institution,
                date=date,
                event_type="speech",
                expresses_conjuncture_view=False,
                key_phrases=["Speech focuses on structural/retrospective topics without monetary policy forward guidance."],
                reasoning="No forward-looking conjuncture view expressed; abstaining from score.",
                score=None,
                confidence=1.0,
                ensemble=EnsembleProvenance(
                    prompt_version="hawk_dove_heuristic_v1.0",
                    mode="heuristic_offline",
                    pass1_model_a=None,
                    pass1_score_a=None,
                    pass1_model_b=None,
                    pass1_score_b=None,
                    escalated=False,
                    score_range=None,
                ),
            )

        # 2. Extract Key Policy Signals (ordered longest/most specific first to avoid double-counting)
        hawkish_cues = [
            ("emergency tightening", 10),
            ("50 basis point hike", 8),
            ("hike by 50 basis points", 8),
            ("raise rates by 50 basis points", 8),
            ("further rate hikes", 6),
            ("additional rate hikes", 6),
            ("rate hikes", 4),
            ("raise rates", 5),
            ("tightening is required", 5),
            ("higher for longer", 3),
            ("inflation persistence", 3),
            ("upside risks to inflation", 2),
            ("premature to cut", 2),
            ("restrictive stance", 2),
            ("hawkish", 2),
        ]

        dovish_cues = [
            ("emergency cut", -10),
            ("50 basis point cut", -8),
            ("cut by 50 basis points", -8),
            ("lower rates by 50 basis points", -8),
            ("further rate cuts", -6),
            ("additional rate cuts", -6),
            ("rate cuts", -4),
            ("lower rates", -5),
            ("easing policy", -5),
            ("downside risks to growth", -3),
            ("labor market cooling", -2),
            ("inflation returning to target", -2),
            ("scope for easing", -3),
            ("policy is too restrictive", -4),
            ("dovish", -2),
        ]

        scores_detected: List[int] = []
        key_phrases: List[str] = []
        matched_spans: List[Tuple[int, int]] = []

        def _overlaps(s: int, e: int) -> bool:
            return any(not (e <= ms or s >= me) for ms, me in matched_spans)

        for label, cue_list in (("Hawkish", hawkish_cues), ("Dovish", dovish_cues)):
            for phrase, s_val in cue_list:
                pat = re.compile(rf"\b{re.escape(phrase)}\b", re.IGNORECASE)
                for m in pat.finditer(low):
                    s, e = m.start(), m.end()
                    if _overlaps(s, e):
                        continue
                    matched_spans.append((s, e))
                    if cls._is_match_negated(low, s, e):
                        # Negating a hawkish cue (e.g. "no further rate hikes", "not hawkish")
                        # yields a dampened opposite lean (never the un-negated direction).
                        dampened = max(1, int(round(abs(s_val) * 0.35)))
                        eff_val = -dampened if s_val > 0 else dampened
                        scores_detected.append(eff_val)
                        key_phrases.append(
                            f"Negated {label.lower()} signal: '{phrase}' (adjusted weight {eff_val:+d})"
                        )
                    else:
                        scores_detected.append(s_val)
                        key_phrases.append(f"{label} signal: '{phrase}' (weight {s_val:+d})")

        if not scores_detected:
            # Balanced data dependent hold
            final_score = 0
            stance: PolicyStance = "about right"
            bias: PolicyBias = "neutral"
            next_move: PolicyNextMove = "hold"
            reasoning = "Speaker emphasizes data-dependence and balanced two-sided risks around inflation and employment."
        else:
            final_score = int(round(sum(scores_detected) / len(scores_detected)))
            final_score = max(-10, min(10, final_score))

            if final_score >= 4:
                stance = "too loose"
                bias = "tightening"
                next_move = "hike"
                reasoning = "Speaker signals firm preference for policy tightening to curb persistent inflation pressures."
            elif final_score >= 1:
                stance = "about right"
                bias = "tightening"
                next_move = "hold"
                reasoning = "Speaker leans hawkish, favoring restrictive rates for longer before considering cuts."
            elif final_score <= -4:
                stance = "too tight"
                bias = "easing"
                next_move = "cut"
                reasoning = "Speaker signals policy stance is overly restrictive and advocates for standard/accelerated cuts."
            elif final_score <= -1:
                stance = "about right"
                bias = "easing"
                next_move = "hold"
                reasoning = "Speaker leans dovish, noting progress on disinflation and vulnerability in growth/labor."
            else:
                stance = "about right"
                bias = "neutral"
                next_move = "hold"
                reasoning = "Balanced stance with neutral forward guidance."

        return HawkDoveScoreExtract(
            speaker_name=speaker_name,
            institution=institution,
            date=date,
            event_type="speech",
            expresses_conjuncture_view=True,
            key_phrases=key_phrases or ["Emphasizes data-dependent hold."],
            reasoning=reasoning,
            stance=stance,
            next_move=next_move,
            bias=bias,
            pace="standard",
            score=final_score,
            confidence=0.55 if scores_detected else 0.40,
            ensemble=EnsembleProvenance(
                prompt_version="hawk_dove_heuristic_v1.0",
                mode="heuristic_offline",
                pass1_model_a=None,
                pass1_score_a=None,
                pass1_model_b=None,
                pass1_score_b=None,
                escalated=False,
                score_range=None,
            ),
        )

    @classmethod
    def evaluate_escalation_ladder(
        cls,
        score_a: Optional[int],
        abstain_a: bool,
        score_b: Optional[int],
        abstain_b: bool,
        has_dissent: bool = False,
    ) -> Tuple[bool, Optional[str]]:
        """
        Implements Slide 21 escalation gate rules:
        - Escalate if score difference >= 3 points
        - Escalate if one abstains and the other scores
        - Escalate if either score is extreme (|s| >= 7)
        - Escalate if a dissenting vote is recorded
        """
        # Rule 1: Abstention clash
        if abstain_a != abstain_b:
            return True, "Abstention split: One model abstained while the other scored."

        # If both abstain, no escalation needed
        if abstain_a and abstain_b:
            return False, None

        if score_a is None or score_b is None:
            return True, "Missing score on non-abstaining run."

        # Rule 2: Score divergence >= 3
        diff = abs(score_a - score_b)
        if diff >= 3:
            return True, f"Score divergence: Model A ({score_a}) vs Model B ({score_b}) diff = {diff} >= 3."

        # Rule 3: Extreme score |s| >= 7
        if abs(score_a) >= 7 or abs(score_b) >= 7:
            return True, f"Tail risk score: Model A ({score_a}) or Model B ({score_b}) has |s| >= 7."

        # Rule 4: Dissenting vote
        if has_dissent:
            return True, "Dissenting vote recorded in meeting records."

        # 79% of rows resolve here without escalation
        return False, None
