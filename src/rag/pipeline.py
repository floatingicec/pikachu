"""
End-to-End Ingestion & Processing Pipeline Orchestrator.
Orchestrates: Ingest PDF -> Extract Charts & MD -> Extract Schema & Normalize Trades -> Index Vectors -> Save Sidecars.
"""

from pathlib import Path
from typing import List, Optional, Dict, Any
import json

from src.rag.ingestion.parser import DocumentParser, ParsedDocument
from src.rag.extractors.report_extractor import ReportExtractor
from src.rag.extractors.trade_normalizer import TradeNormalizer
from src.rag.retrieval.vector_store import VectorIndex, IndexedChunk
from src.rag.synthesis.sidecar_store import SidecarStore
from src.rag.schemas.trade_idea import TradeNormalisation
from src.rag.tracing.tracer import RAGTracer, RAGJobTrace, _active_job_ctx


class RAGPipeline:
    """
    Main orchestrator for sell-side research ingestion, structured indexing, and retrieval.
    """

    def __init__(
        self,
        data_root: Optional[Path] = None,
        tracer: Optional[RAGTracer] = None,
    ):
        if data_root is not None:
            self.data_root = Path(data_root)
        else:
            try:
                from src.core.config import DATA_DIR
                self.data_root = DATA_DIR
            except Exception:
                self.data_root = Path("data")
        self.processed_dir = self.data_root / "processed"
        self.db_dir = self.data_root / "db"

        self.parser = DocumentParser(output_root=self.processed_dir)
        self.vector_index = VectorIndex(db_path=self.db_dir / "research_rag.duckdb")
        self.sidecar_store = SidecarStore(
            processed_root=self.processed_dir,
            db_path=self.db_dir / "research_rag.duckdb",
            shared_conn=self.vector_index.conn if not self.vector_index.read_only else None,
        )
        self.tracer = tracer or RAGTracer(
            jsonl_path=self.data_root / "logs" / "rag_job_traces.jsonl",
            db_path=self.db_dir / "research_rag.duckdb",
        )

    def ingest_pdf(
        self,
        pdf_path: Path,
        tracer: Optional[RAGTracer] = None,
        trace: Optional[RAGJobTrace] = None,
        source_override: Optional[str] = None,
        publication_date_override: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Runs the full 4-stage pipeline on a research PDF.
        Supports trace propagation, child spans, and sidecar trace_id linking.
        """
        pdf_path = Path(pdf_path)
        effective_tracer = tracer or getattr(self, "tracer", None) or RAGTracer()
        active_job = trace or effective_tracer.get_active_job()
        trace_id = active_job.trace_id if active_job is not None else None

        print(f"[RAG Ingestion] 1/5 Parsing Document: {pdf_path.name}")
        with effective_tracer.span("document_parsing", input_data={"pdf_path": str(pdf_path)}, parent_job=active_job) as span:
            parsed_doc = self.parser.parse_document(
                pdf_path,
                source_override=source_override,
                publication_date_override=publication_date_override,
            )
            if span:
                span.output_summary = {
                    "doc_id": parsed_doc.metadata.doc_id,
                    "chunks": len(parsed_doc.chunks),
                    "charts": len(parsed_doc.charts),
                }

        print(f"[RAG Ingestion] 2/5 Extracting Strict Schema & Trades...")
        with effective_tracer.span("schema_extraction", input_data={"doc_id": parsed_doc.metadata.doc_id}, parent_job=active_job) as span:
            dealer_extract = ReportExtractor.extract(parsed_doc)
            if span:
                span.output_summary = {
                    "trades_extracted": len(dealer_extract.trade_recommendations) if dealer_extract.trade_recommendations else 0,
                    "themes_count": len(dealer_extract.themes) if dealer_extract.themes else 0,
                }

        print(f"[RAG Ingestion] 3/5 Normalizing Trade Recommendations...")
        normalized_trades: List[TradeNormalisation] = []
        with effective_tracer.span("trade_normalization", input_data={"raw_trades_count": len(dealer_extract.trade_recommendations) if dealer_extract.trade_recommendations else 0}, parent_job=active_job) as span:
            if dealer_extract.trade_recommendations:
                normalized_trades = TradeNormalizer.batch_normalize(
                    dealer_extract.trade_recommendations,
                    source_dealer=parsed_doc.metadata.source,
                )
            if span:
                span.output_summary = {"normalized_trades_count": len(normalized_trades)}

        print(f"[RAG Ingestion] 4/5 Indexing {len(parsed_doc.chunks)} Chunks into Vector Store...")
        with effective_tracer.span("vector_embedding_indexing", input_data={"chunks_count": len(parsed_doc.chunks)}, parent_job=active_job) as span:
            indexed_chunks = [
                IndexedChunk(
                    chunk_id=ch.chunk_id,
                    doc_id=parsed_doc.metadata.doc_id,
                    source=parsed_doc.metadata.source,
                    publication_date=parsed_doc.metadata.publication_date,
                    region=parsed_doc.metadata.region,
                    topic=parsed_doc.metadata.topic,
                    author=parsed_doc.metadata.authors,
                    content=ch.content,
                    metadata_json=json.dumps(ch.metadata),
                )
                for ch in parsed_doc.chunks
            ]
            self.vector_index.insert_chunks(indexed_chunks)
            if span:
                span.output_summary = {"indexed_count": len(indexed_chunks)}

        print(f"[RAG Ingestion] 5/5 Updating Precomputed Sidecar...")
        with effective_tracer.span("sidecar_generation", input_data={"doc_id": parsed_doc.metadata.doc_id, "trace_id": trace_id}, parent_job=active_job) as span:
            full_sidecar = {
                "trace_id": trace_id,
                "metadata": parsed_doc.metadata.to_dict(),
                "extraction": dealer_extract.model_dump(),
                "normalized_trades": [t.model_dump() for t in normalized_trades],
                "charts": [c.to_dict() for c in parsed_doc.charts],
                "chunks": [ch.to_dict() for ch in parsed_doc.chunks],
                "markdown_path": parsed_doc.markdown_path,
            }
            sidecar_path = self.sidecar_store.save_sidecar(pdf_path.stem, full_sidecar)
            if span:
                span.output_summary = {"sidecar_path": sidecar_path}

        if active_job:
            if sidecar_path and sidecar_path not in active_job.artifacts_created:
                active_job.artifacts_created.append(sidecar_path)
            if not active_job.doc_id:
                active_job.doc_id = parsed_doc.metadata.doc_id

        return {
            "doc_id": parsed_doc.metadata.doc_id,
            "doc_name": parsed_doc.metadata.doc_name,
            "source": parsed_doc.metadata.source,
            "chunks_indexed": len(parsed_doc.chunks),
            "charts_extracted": len(parsed_doc.charts),
            "trades_count": len(normalized_trades),
            "sidecar_path": sidecar_path,
            "trace_id": trace_id,
        }

    def ingest_document(
        self,
        file_path: Path,
        tracer: Optional[RAGTracer] = None,
        trace: Optional[RAGJobTrace] = None,
        source_override: Optional[str] = None,
        publication_date_override: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Alias for ingest_pdf supporting both PDFs and direct Markdown/text research files."""
        return self.ingest_pdf(
            pdf_path=file_path,
            tracer=tracer,
            trace=trace,
            source_override=source_override,
            publication_date_override=publication_date_override,
        )

    def batch_ingest_directory(self, dir_path: Path) -> List[Dict[str, Any]]:
        """Batch ingests all PDF and Markdown research files in a directory."""
        dir_path = Path(dir_path)
        results = []
        for doc_file in sorted(list(dir_path.glob("*.pdf")) + list(dir_path.glob("*.md"))):
            try:
                res = self.ingest_pdf(doc_file)
                results.append(res)
            except Exception as e:
                print(f"Error ingesting {doc_file.name}: {e}")
        return results
