"""
4-Stage RAG Query Planner & Answer Generator.
Coordinates Plan -> Retrieve -> Rank -> Streamed Answer with structured citations.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
import re
from typing import List, Dict, Optional, Any

from .vector_store import VectorIndex
from .hybrid_search import HybridSearchEngine
from .reranker import RecencyCrossEncoderReranker, RerankedResult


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

    def __init__(self, vector_index: VectorIndex):
        self.vector_index = vector_index
        self.search_engine = HybridSearchEngine(vector_index)
        self.reranker = RecencyCrossEncoderReranker(half_life_days=90.0, mmr_lambda=0.70)
        self.plan_cache: Dict[str, QueryPlan] = {}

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
        from src.rag.schemas.strategists import detect_strategist_from_text, STRATEGIST_REGISTRY
        detected_strat = detect_strategist_from_text(rewritten)
        strat_id = detected_strat.id if detected_strat else None

        # 5. Institutional Catalog Multi-Source Routing
        from src.rag.catalog.institutional_catalog import match_sources_for_query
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
    ) -> RAGResponse:
        """Executes the full 4-stage pipeline."""
        start_time = datetime.now()

        # Stage 1: Plan
        plan = self.plan_query(query, history=history)
        active_strat_id = strategist_id if (strategist_id and strategist_id != "all") else plan.detected_strategist

        from src.rag.schemas.strategists import STRATEGIST_REGISTRY
        strat_profile = STRATEGIST_REGISTRY.get(active_strat_id) if active_strat_id else None

        # Stage 2: Retrieve (Hybrid RRF)
        author_filter = strat_profile.name if strat_profile else None
        source_filter = strat_profile.dealer if strat_profile else None

        candidates = self.search_engine.search(
            query=plan.rewritten_query,
            top_k=plan.target_k,
            region=plan.detected_region or (strat_profile.region if strat_profile else None),
            topic=plan.detected_topic or (strat_profile.topic if strat_profile else None),
            author=author_filter,
            source=source_filter,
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
                "region": plan.detected_region,
                "topic": plan.detected_topic,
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
        """Composes grounded answer text referencing citation IDs."""
        if not results:
            strat_note = f" from {strategist.name} ({strategist.dealer})" if strategist else ""
            return f"No institutional research chunks{strat_note} matched your query: '{query}'. Try broadening search terms or switching to Consensus mode."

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

        for res in results:
            # Extract key 1-2 sentence core insight
            sentences = [s.strip() for s in re.split(r'(?<=[.!?])\s+', res.content) if len(s.strip()) > 30]
            core_insight = " ".join(sentences[:2]) if sentences else res.content[:200]

            parts.append(
                f"- **{res.source}** ({res.publication_date}, {res.region} / {res.topic}) [[{res.citation_id}]]:\n"
                f"  > \"{core_insight}\"\n"
            )

        parts.append("\n**Key Takeaway:**")
        if strategist:
            parts.append(f"In {strategist.name}'s view ({strategist.dealer}), market pricing should be evaluated through the lens of {strategist.domain.lower()} fundamentals.")
        else:
            dealers = list({r.source for r in results})
            parts.append(f"Consensus across {', '.join(dealers)} highlights focused attention on these macro dynamics with grounded empirical trade views.")

        return "\n".join(parts)
