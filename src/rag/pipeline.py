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


class RAGPipeline:
    """
    Main orchestrator for sell-side research ingestion, structured indexing, and retrieval.
    """

    def __init__(self, data_root: Optional[Path] = None):
        self.data_root = data_root or Path("data")
        self.processed_dir = self.data_root / "processed"
        self.db_dir = self.data_root / "db"

        self.parser = DocumentParser(output_root=self.processed_dir)
        self.vector_index = VectorIndex(db_path=self.db_dir / "research_rag.duckdb")
        self.sidecar_store = SidecarStore(processed_root=self.processed_dir)

    def ingest_pdf(self, pdf_path: Path) -> Dict[str, Any]:
        """
        Runs the full 4-stage pipeline on a research PDF.
        """
        pdf_path = Path(pdf_path)
        print(f"[RAG Ingestion] 1/4 Parsing PDF: {pdf_path.name}")
        parsed_doc = self.parser.parse_pdf(pdf_path)

        print(f"[RAG Ingestion] 2/4 Extracting Strict Schema & Trades...")
        dealer_extract = ReportExtractor.extract(parsed_doc)

        # Normalize trade recommendations
        normalized_trades: List[TradeNormalisation] = []
        if dealer_extract.trade_recommendations:
            normalized_trades = TradeNormalizer.batch_normalize(
                dealer_extract.trade_recommendations,
                source_dealer=parsed_doc.metadata.source
            )

        print(f"[RAG Ingestion] 3/4 Indexing {len(parsed_doc.chunks)} Chunks into Vector Store...")
        indexed_chunks = [
            IndexedChunk(
                chunk_id=ch.chunk_id,
                doc_id=parsed_doc.metadata.doc_id,
                source=parsed_doc.metadata.source,
                publication_date=parsed_doc.metadata.publication_date,
                region=parsed_doc.metadata.region,
                topic=parsed_doc.metadata.topic,
                content=ch.content,
                metadata_json=json.dumps(ch.metadata),
            )
            for ch in parsed_doc.chunks
        ]
        self.vector_index.insert_chunks(indexed_chunks)

        print(f"[RAG Ingestion] 4/4 Updating Precomputed Sidecar...")
        full_sidecar = {
            "metadata": parsed_doc.metadata.to_dict(),
            "extraction": dealer_extract.model_dump(),
            "normalized_trades": [t.model_dump() for t in normalized_trades],
            "charts": [c.to_dict() for c in parsed_doc.charts],
            "chunks": [ch.to_dict() for ch in parsed_doc.chunks],
            "markdown_path": parsed_doc.markdown_path,
        }
        sidecar_path = self.sidecar_store.save_sidecar(pdf_path.stem, full_sidecar)

        return {
            "doc_id": parsed_doc.metadata.doc_id,
            "doc_name": parsed_doc.metadata.doc_name,
            "source": parsed_doc.metadata.source,
            "chunks_indexed": len(parsed_doc.chunks),
            "charts_extracted": len(parsed_doc.charts),
            "trades_count": len(normalized_trades),
            "sidecar_path": sidecar_path,
        }

    def batch_ingest_directory(self, dir_path: Path) -> List[Dict[str, Any]]:
        """Batch ingests all PDFs in a directory."""
        dir_path = Path(dir_path)
        results = []
        for pdf_file in dir_path.glob("*.pdf"):
            try:
                res = self.ingest_pdf(pdf_file)
                results.append(res)
            except Exception as e:
                print(f"Error ingesting {pdf_file.name}: {e}")
        return results
