"""
4-Stage RAG Query Planner & Answer Generator.
Coordinates Plan -> Retrieve -> Rank -> Streamed Answer with structured citations.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
import logging
import os
import re
from typing import Callable, List, Dict, Optional, Any

from .vector_store import VectorIndex, tokenize_query
from .hybrid_search import HybridSearchEngine
from .reranker import RecencyCrossEncoderReranker, RerankedResult
from src.rag.schemas.strategists import detect_strategist_from_text, STRATEGIST_REGISTRY
from src.rag.catalog.institutional_catalog import match_sources_for_query

logger = logging.getLogger(__name__)

_BOILERPLATE_PATTERNS = (
    "registered with sebi",
    "national stock exchange",
    "bombay stock exchange",
    "analyst certification",
    "important disclosures",
    "see page ",
    "all rights reserved",
    "not for redistribution",
    "j.p. morgan securities",
    "morgan securities plc",
    "goldman sachs & co. llc",
    "member finra",
    "member sipc",
    "regulation ac",
    "equity research",
    "bloomberg:",
    "for institutional clients only",
    "being provided for the exclusive use of",
    "legal-disclaimers",
    "without the written consent of",
    "strictly prohibited to use or share",
    "redistributed without the written consent",
    "other disclosures",
    "accessible by a third-party",
)
_EMAIL_OR_PHONE_RE = re.compile(r"([a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}|\(\d{2,3}-\d{2,4}\)\s*\d{3,4}-\d{4})", re.IGNORECASE)


def _is_boilerplate_sentence(sentence: str) -> bool:
    low = (sentence or "").strip().lower()
    if len(low) < 25:
        return True
    if any(pat in low for pat in _BOILERPLATE_PATTERNS):
        return True
    if _EMAIL_OR_PHONE_RE.search(low):
        return True
    return False


def _default_llm_synthesize(prompt: str) -> str:
    """Invoke the active (or backup) LangChain chat model profile for grounded RAG synthesis."""
    if os.environ.get("PYTEST_CURRENT_TEST"):
        raise RuntimeError("Skip live LLM calls during pytest unless explicitly injected")
    from langchain_core.messages import HumanMessage, SystemMessage
    from src.core.copilot_graph import get_chat_model
    from src.core.llm_profiles import get_active_profile, get_backup_profile

    profiles = [p for p in (get_active_profile(), get_backup_profile()) if p]
    messages = [
        SystemMessage(
            content=(
                "You are an institutional macro & cross-asset research analyst. "
                "Synthesize a concise, direct answer grounded ONLY in the numbered research excerpts provided. "
                "Cite sources inline as [1], [2], etc. Ignore legal disclaimers, analyst emails, and contact headers. "
                "If the excerpts do not directly answer the question, state clearly what the available excerpts cover instead."
            )
        ),
        HumanMessage(content=prompt),
    ]
    last_exc: Optional[Exception] = None
    for profile in profiles:
        try:
            model = get_chat_model(profile)
            resp = model.invoke(messages)
            text = getattr(resp, "content", resp)
            if isinstance(text, list):
                text = "\n".join(str(part.get("text", part)) if isinstance(part, dict) else str(part) for part in text)
            cleaned = str(text or "").strip()
            if cleaned:
                return cleaned
        except Exception as exc:
            last_exc = exc
            continue
    raise RuntimeError(f"All configured LLM profiles failed for RAG synthesis: {last_exc}")


@dataclass
class QueryPlan:
    """Planned execution strategy for a user query."""
    original_query: str
    rewritten_query: str
    detected_region: Optional[str]
    detected_topic: Optional[str]
    target_k: int
    cache_expiry: datetime
    detected_strategist: Optional[str] = None
    suggested_data_sources: List[Dict[str, Any]] = field(default_factory=list)
    config_flags: Dict[str, bool] = field(default_factory=lambda: {
        "gap_critic": False,
        "dao_pricing_specialist": False,
        "entity_facets": False,
    })


@dataclass
class RAGResponse:
    """Complete RAG response containing synthesized answer and verified citations."""
    query: str
    answer_text: str
    citations: List[Dict[str, Any]]
    execution_plan: Dict[str, Any]
    retrieval_latency_ms: float


class QueryPlanner:
    """
    Executes the institutional 4-stage RAG query loop:
    1. Plan (rewrite & scope)
    2. Retrieve (Hybrid RRF dense + sparse)
    3. Rank (Cross-encoder + 90d recency decay + MMR)
    4. Answer (12k token context with numbered citations)
    """

    def __init__(
        self,
        vector_index: VectorIndex,
        llm_synthesizer: Optional[Callable[[str], str]] = None,
    ):
        self.vector_index = vector_index
        self.search_engine = HybridSearchEngine(vector_index)
        self.reranker = RecencyCrossEncoderReranker(half_life_days=90.0, mmr_lambda=0.70)
        self.plan_cache: Dict[str, QueryPlan] = {}
        self._llm_synthesizer = llm_synthesizer if llm_synthesizer is not None else _default_llm_synthesize

    def plan_query(self, query: str, history: Optional[List[Dict[str, str]]] = None) -> QueryPlan:
        """Stage 1: Generates execution plan with query rewrite and topic/region scoping."""
        clean_q = query.strip()

        # Check cache (5-minute TTL)
        now = datetime.now()
        if clean_q in self.plan_cache:
            cached = self.plan_cache[clean_q]
            if now < cached.cache_expiry:
                return cached

        # 1. Follow-up query rewriting (only if history exists)
        rewritten = clean_q
        if history and len(history) > 0:
            last_turn = history[-1].get("content", "")
            if any(ref in clean_q.lower() for ref in ["what about it", "how does that", "and for", "why?", "compare them"]):
                rewritten = f"{last_turn} {clean_q}"

        # 2. Rule-based Region Detection
        low = rewritten.lower()
        region = None
        if any(w in low for w in ["fed", "fomc", "treasury", "ust", "usd", "cpi", "us economy"]):
            region = "US"
        elif any(w in low for w in ["ecb", "bund", "oat", "btp", "euro", "eurozone", "lagarde"]):
            region = "Euro"
        elif any(w in low for w in ["boe", "bank of england", "gilt", "sonia", "uk"]):
            region = "UK"
        elif any(w in low for w in ["boj", "bank of japan", "jgb", "jpy", "ueda"]):
            region = "Japan"
        elif any(w in low for w in ["china", "pboc", "india", "rbi", "em", "asia", "sgd", "mas"]):
            region = "EM"

        # 3. Rule-based Topic Detection
        topic = None
        if any(w in low for w in ["cpi", "inflation", "pce", "core inflation", "shelter"]):
            topic = "Inflation"
        elif any(w in low for w in ["yield curve", "swap", "rates", "steepener", "flattener", "fly", "duration"]):
            topic = "Rates"
        elif any(w in low for w in ["fx", "dollar", "yen", "euro", "volatility", "options", "sgd", "sneer", "s$neer"]):
            topic = "FX"
        elif any(w in low for w in ["hike", "cut", "central bank", "monetary policy", "hawk", "dove", "mas"]):
            topic = "Monetary Policy"

        # 4. Strategist Persona Detection
        detected_strat = detect_strategist_from_text(rewritten)
        strat_id = detected_strat.id if detected_strat else None

        # 5. Institutional Catalog Multi-Source Routing
        suggested_sources = [s.to_dict() for s in match_sources_for_query(clean_q)]

        plan = QueryPlan(
            original_query=clean_q,
            rewritten_query=rewritten,
            detected_region=region,
            detected_topic=topic,
            detected_strategist=strat_id,
            suggested_data_sources=suggested_sources,
            target_k=50,
            cache_expiry=now + timedelta(minutes=5),
        )

        self.plan_cache[clean_q] = plan
        return plan

    def execute_rag(
        self,
        query: str,
        history: Optional[List[Dict[str, str]]] = None,
        top_sources: int = 6,
        strategist_id: Optional[str] = None,
        region: Optional[str] = None,
        topic: Optional[str] = None,
    ) -> RAGResponse:
        """Executes the full 4-stage pipeline."""
        start_time = datetime.now()

        # Stage 1: Plan
        plan = self.plan_query(query, history=history)
        active_strat_id = strategist_id if (strategist_id and strategist_id != "all") else plan.detected_strategist

        strat_profile = STRATEGIST_REGISTRY.get(active_strat_id) if active_strat_id else None

        explicit_region = region if (region and region != "All") else None
        explicit_topic = topic if (topic and topic != "All") else None

        effective_region = explicit_region or plan.detected_region or (strat_profile.region if strat_profile else None)
        effective_topic = explicit_topic or plan.detected_topic or (strat_profile.topic if strat_profile else None)

        # Stage 2: Retrieve (Hybrid BM25 + TF-IDF Cosine/Subword + RRF)
        # Explicit UI filters are applied strictly (with graceful fallback);
        # auto-detected region/topic act as soft preference boosts so taxonomy mismatches never drop ground truth.
        author_filter = strat_profile.name if strat_profile else None
        source_filter = strat_profile.dealer if strat_profile else None

        candidates = self.search_engine.search(
            query=plan.rewritten_query,
            top_k=plan.target_k,
            region=explicit_region,
            topic=explicit_topic,
            author=author_filter,
            source=source_filter,
            preferred_region=effective_region,
            preferred_topic=effective_topic,
        )

        # Stage 3: Rank (Cross-Encoder + 90d Recency + MMR)
        reranked = self.reranker.rerank(
            query=plan.rewritten_query,
            candidates=candidates,
            top_n=top_sources,
        )

        # Stage 4: Answer Synthesis with Numbered Citations
        answer_text = self._synthesize_answer(query, reranked, strategist=strat_profile)

        latency_ms = (datetime.now() - start_time).total_seconds() * 1000.0

        return RAGResponse(
            query=query,
            answer_text=answer_text,
            citations=[r.to_dict() for r in reranked],
            execution_plan={
                "rewritten_query": plan.rewritten_query,
                "region": effective_region,
                "topic": effective_topic,
                "strategist": strat_profile.name if strat_profile else "All Dealers (Consensus)",
                "suggested_data_sources": plan.suggested_data_sources,
                "candidate_pool_size": len(candidates),
                "final_source_count": len(reranked),
            },
            retrieval_latency_ms=latency_ms,
        )

    def _synthesize_answer(
        self,
        query: str,
        results: List[RerankedResult],
        strategist: Optional[Any] = None,
    ) -> str:
        """Composes grounded answer text via active LLM with disclaimer-filtered extractive fallback."""
        if not results:
            strat_note = f" from {strategist.name} ({strategist.dealer})" if strategist else ""
            return f"No institutional research chunks{strat_note} matched your query: '{query}'. Try broadening search terms or switching to Consensus mode."

        # Clean each chunk's non-boilerplate text for both LLM context and fallback quoting
        cleaned_excerpts: List[tuple[RerankedResult, str]] = []
        q_terms = set(tokenize_query(query))
        for res in results:
            raw_sents = [s.strip() for s in re.split(r'(?<=[.!?])\s+', res.content or "") if s.strip()]
            clean_sents = [s for s in raw_sents if not _is_boilerplate_sentence(s)]
            if not clean_sents:
                clean_sents = [s for s in raw_sents if len(s) > 30]
            if clean_sents and q_terms:
                scored = sorted(
                    enumerate(clean_sents),
                    key=lambda pair: (
                        sum(1 for t in q_terms if t in pair[1].lower()),
                        -pair[0],
                    ),
                    reverse=True,
                )
                top_indices = sorted(idx for idx, _ in scored[:3])
                excerpt = " ".join(clean_sents[i] for i in top_indices)
            elif clean_sents:
                excerpt = " ".join(clean_sents[:3])
            else:
                excerpt = (res.content or "")[:280]
            cleaned_excerpts.append((res, excerpt))

        # Stage 4A: Attempt grounded LLM synthesis using the active profile
        if self._llm_synthesizer is not None:
            context_blocks = [
                f"[{res.citation_id}] {res.source} ({res.publication_date}, {res.region} / {res.topic}, doc={res.doc_id}):\n{excerpt[:1200]}"
                for res, excerpt in cleaned_excerpts
            ]
            strat_instruction = (
                f"\nFrame the answer through the analytical lens of {strategist.name} ({strategist.dealer} — {strategist.domain}).\n"
                if strategist
                else ""
            )
            prompt = (
                f"User Question: {query}\n{strat_instruction}\n"
                f"Retrieved Institutional Research Excerpts:\n\n" + "\n\n".join(context_blocks)
            )
            try:
                llm_text = self._llm_synthesizer(prompt)
                if llm_text and llm_text.strip():
                    header = (
                        f"### 👤 {strategist.name} ({strategist.dealer} — {strategist.domain})\n\n"
                        if strategist
                        else f"### Research Synthesis for: *\"{query}\"*\n\n"
                    )
                    return header + llm_text.strip()
            except Exception as exc:
                logger.debug("RAG LLM synthesis unavailable, using clean extractive fallback: %s", exc)

        # Stage 4B: Disclaimer-filtered extractive fallback
        if strategist:
            parts = [
                f"### 👤 {strategist.name} ({strategist.dealer} — {strategist.domain})\n",
                f"*{strategist.framework_summary}*\n\n",
                f"**Direct Assessment on: \"{query}\"**\n",
            ]
        else:
            parts = [
                f"### Research Synthesis for: *\"{query}\"*\n",
                "Based on institutional dealer research reports:\n",
            ]

        for res, core_insight in cleaned_excerpts:
            parts.append(
                f"- **{res.source}** ({res.publication_date}, {res.region} / {res.topic}) "
                f"[\\[{res.citation_id}\\]](#rag-citation-{res.citation_id}):\n"
                f"  > \"{core_insight}\"\n"
            )

        parts.append("\n**Key Takeaway:**")
        if strategist:
            parts.append(f"In {strategist.name}'s view ({strategist.dealer}), market pricing should be evaluated through the lens of {strategist.domain.lower()} fundamentals.")
        else:
            dealers = sorted({r.source for r in results})
            parts.append(f"Grounded excerpts retrieved from {', '.join(dealers)} across {len(results)} citation(s).")

        return "\n".join(parts)
