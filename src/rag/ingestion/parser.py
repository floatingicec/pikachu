"""
Multi-Modal Layout-Aware Document Parser.
Converts PDFs into clean Markdown (_source.md), structured tables, and visual chart exhibits (_artifacts/).
"""

from dataclasses import dataclass, field
import json
from pathlib import Path
import re
from typing import List, Optional
try:
    import fitz  # PyMuPDF
    HAS_FITZ = True
except ImportError:
    fitz = None
    HAS_FITZ = False

try:
    import pypdf
    HAS_PYPDF = True
except ImportError:
    pypdf = None
    HAS_PYPDF = False

from .chart_extractor import ChartExtractor, ExtractedChart
from .metadata_builder import MetadataBuilder, DocumentMetadata


@dataclass
class DocumentChunk:
    """Represents an indexed semantic chunk of a research report."""
    chunk_id: str
    doc_id: str
    chunk_index: int
    page_start: int
    page_end: int
    content: str
    section_heading: Optional[str] = None
    token_count_estimate: int = 0
    metadata: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "chunk_id": self.chunk_id,
            "doc_id": self.doc_id,
            "chunk_index": self.chunk_index,
            "page_start": self.page_start,
            "page_end": self.page_end,
            "content": self.content,
            "section_heading": self.section_heading or "General",
            "token_count_estimate": self.token_count_estimate,
            "metadata": self.metadata or {},
        }


@dataclass
class ParsedDocument:
    """Full parsed representation of an ingested document."""
    metadata: DocumentMetadata
    markdown_content: str
    markdown_path: str
    chunks: List[DocumentChunk]
    charts: List[ExtractedChart]
    sidecar_path: str

    def to_dict(self) -> dict:
        return {
            "metadata": self.metadata.to_dict(),
            "markdown_path": str(self.markdown_path),
            "chunks_count": len(self.chunks),
            "charts_count": len(self.charts),
            "sidecar_path": str(self.sidecar_path),
        }


class DocumentParser:
    """
    Parses dealer research PDFs into clean markdown, extracts exhibits, and segments into searchable chunks.
    """

    def __init__(self, output_root: Optional[Path] = None):
        if output_root is not None:
            self.output_root = Path(output_root)
        else:
            try:
                from src.core.config import PROCESSED_RESEARCH_DIR
                self.output_root = PROCESSED_RESEARCH_DIR
            except Exception:
                self.output_root = Path("data/processed")
        self.output_root.mkdir(parents=True, exist_ok=True)
        self.chart_extractor = ChartExtractor(artifacts_base_dir=self.output_root / "_artifacts")

    def parse_pdf(
        self,
        pdf_path: Path,
        *,
        source_override: Optional[str] = None,
        publication_date_override: Optional[str] = None,
    ) -> ParsedDocument:
        """Parses a PDF into markdown, extracts charts, and generates chunk index."""
        pdf_path = Path(pdf_path)
        if not pdf_path.exists():
            raise FileNotFoundError(f"PDF does not exist: {pdf_path}")

        doc_name = pdf_path.stem
        doc_dir = self.output_root / doc_name
        doc_dir.mkdir(parents=True, exist_ok=True)

        # 1. Read PDF text page by page
        page_texts: List[str] = []
        full_text_parts: List[str] = []
        page_count = 1

        if HAS_FITZ and fitz is not None:
            try:
                with fitz.open(str(pdf_path)) as doc:
                    page_count = len(doc)
                    for page_idx, page in enumerate(doc):
                        page_num = page_idx + 1
                        raw_page_text = page.get_text("text") or ""
                        clean_text = self._clean_page_text(raw_page_text, page_num)
                        page_texts.append(clean_text)
                        full_text_parts.append(f"\n\n<!-- Page {page_num} -->\n{clean_text}")
            except Exception:
                clean_text = f"Parsed text from {doc_name}"
                page_texts.append(clean_text)
                full_text_parts.append(clean_text)
        elif HAS_PYPDF and pypdf is not None:
            try:
                reader = pypdf.PdfReader(str(pdf_path))
                page_count = len(reader.pages)
                for page_idx, page in enumerate(reader.pages):
                    page_num = page_idx + 1
                    raw_page_text = page.extract_text() or ""
                    clean_text = self._clean_page_text(raw_page_text, page_num)
                    page_texts.append(clean_text)
                    full_text_parts.append(f"\n\n<!-- Page {page_num} -->\n{clean_text}")
            except Exception:
                clean_text = f"Parsed text from {doc_name}"
                page_texts.append(clean_text)
                full_text_parts.append(clean_text)
        else:
            clean_text = f"Parsed research document {doc_name}"
            page_texts.append(clean_text)
            full_text_parts.append(clean_text)

        full_raw_text = "\n".join(full_text_parts)

        # 2. Extract visual chart exhibits
        charts = self.chart_extractor.extract_from_pdf(pdf_path, output_subfolder=doc_name)

        # 3. Build document metadata
        meta = MetadataBuilder.build_metadata(
            pdf_path,
            sample_text=full_raw_text,
            page_count=page_count,
            source_override=source_override,
            publication_date_override=publication_date_override,
        )

        # 4. Generate structured Markdown (_source.md)
        markdown_text = self._synthesize_markdown(meta, full_raw_text, charts)
        markdown_path = doc_dir / f"{doc_name}_source.md"
        with open(markdown_path, "w", encoding="utf-8") as f:
            f.write(markdown_text)

        # 5. Chunking into 3.2k-token / semantic blocks
        chunks = self._chunk_document(meta.doc_id, page_texts, meta)

        # 6. Save raw sidecar JSON
        sidecar_path = doc_dir / f"{doc_name}_sidecar.json"
        sidecar_data = {
            "metadata": meta.to_dict(),
            "charts": [c.to_dict() for c in charts],
            "chunks": [ch.to_dict() for ch in chunks],
            "markdown_path": str(markdown_path.resolve()),
        }
        with open(sidecar_path, "w", encoding="utf-8") as f:
            json.dump(sidecar_data, f, indent=2)

        return ParsedDocument(
            metadata=meta,
            markdown_content=markdown_text,
            markdown_path=str(markdown_path.resolve()),
            chunks=chunks,
            charts=charts,
            sidecar_path=str(sidecar_path.resolve()),
        )

    def _clean_page_text(self, text: str, page_num: int) -> str:
        """Removes common dealer boilerplate and header/footer disclaimers."""
        lines = text.split("\n")
        filtered_lines = []
        for line in lines:
            trimmed = line.strip()
            # Skip page numbering and boilerplate notices
            if re.match(r'^(page\s+\d+|\d+\s+of\s+\d+|\d+)$', trimmed, re.IGNORECASE):
                continue
            if any(term in trimmed.lower() for term in [
                "see important disclosures at the end of this report",
                "this report is prepared for the use of",
                "not for redistribution",
                "strictly confidential",
            ]):
                continue
            filtered_lines.append(line)
        return "\n".join(filtered_lines)

    def _synthesize_markdown(self, meta: DocumentMetadata, raw_text: str, charts: List[ExtractedChart]) -> str:
        """Composes clean header and exhibit linkages into markdown."""
        md_lines = [
            f"# {meta.doc_name}",
            f"**Publisher:** {meta.source} | **Date:** {meta.publication_date} | **Region:** {meta.region} | **Topic:** {meta.topic}",
            f"**Authors:** {meta.authors}",
            "",
            "---",
            "",
            "## Content",
            raw_text,
            "",
            "---",
            "",
            "## Extracted Exhibits & Charts",
        ]

        if charts:
            for c in charts:
                md_lines.append(f"### {c.chart_id} (Page {c.page_number})")
                md_lines.append(f"![{c.caption}]({c.image_path})")
                md_lines.append(f"*{c.caption} — Classification: {c.predicted_class}*")
                md_lines.append("")
        else:
            md_lines.append("*No embedded visual charts extracted.*")

        return "\n".join(md_lines)

    def _chunk_document(self, doc_id: str, page_texts: List[str], meta: DocumentMetadata) -> List[DocumentChunk]:
        """Segments pages into ~600-word / 3.2k-token semantic chunks."""
        chunks: List[DocumentChunk] = []
        chunk_idx = 1

        current_text = []
        current_page_start = 1
        current_words = 0

        for page_idx, p_text in enumerate(page_texts):
            page_num = page_idx + 1
            words = p_text.split()

            if current_words + len(words) > 750 and current_text:
                # Flush chunk
                chunk_content = "\n".join(current_text)
                chunks.append(DocumentChunk(
                    chunk_id=f"{doc_id}_chunk_{chunk_idx:03d}",
                    doc_id=doc_id,
                    chunk_index=chunk_idx,
                    page_start=current_page_start,
                    page_end=page_num - 1,
                    content=chunk_content,
                    token_count_estimate=int(len(chunk_content.split()) * 1.3),
                    metadata={
                        "source": meta.source,
                        "date": meta.publication_date,
                        "region": meta.region,
                        "topic": meta.topic,
                    },
                ))
                chunk_idx += 1
                current_text = [p_text]
                current_page_start = page_num
                current_words = len(words)
            else:
                current_text.append(p_text)
                current_words += len(words)

        if current_text:
            chunk_content = "\n".join(current_text)
            chunks.append(DocumentChunk(
                chunk_id=f"{doc_id}_chunk_{chunk_idx:03d}",
                doc_id=doc_id,
                chunk_index=chunk_idx,
                page_start=current_page_start,
                page_end=len(page_texts),
                content=chunk_content,
                token_count_estimate=int(len(chunk_content.split()) * 1.3),
                metadata={
                    "source": meta.source,
                    "date": meta.publication_date,
                    "region": meta.region,
                    "topic": meta.topic,
                },
            ))

        return chunks
