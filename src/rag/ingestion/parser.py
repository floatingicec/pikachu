"""
Multi-Modal Layout-Aware Document Parser.
Converts PDFs into clean Markdown (_source.md), structured tables, and visual chart exhibits (_artifacts/).
"""

from dataclasses import dataclass, field
import hashlib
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
        safe_slug = (
            f"{doc_name[:60]}_{hashlib.md5(doc_name.encode('utf-8')).hexdigest()[:8]}"
            if len(doc_name) > 72
            else doc_name
        )
        doc_dir = self.output_root / safe_slug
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
                        if self._is_disclosure_page(raw_page_text, page_num, page_count):
                            break
                        clean_text = self._clean_page_text(raw_page_text, page_num)
                        if clean_text.strip():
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
                    if self._is_disclosure_page(raw_page_text, page_num, page_count):
                        break
                    clean_text = self._clean_page_text(raw_page_text, page_num)
                    if clean_text.strip():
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
        charts = self.chart_extractor.extract_from_pdf(pdf_path, output_subfolder=safe_slug)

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
        markdown_path = doc_dir / f"{safe_slug}_source.md"
        with open(markdown_path, "w", encoding="utf-8") as f:
            f.write(markdown_text)

        # 5. Chunking into 3.2k-token / semantic blocks
        chunks = self._chunk_document(meta.doc_id, page_texts, meta)

        # 6. Save raw sidecar JSON
        sidecar_path = doc_dir / f"{safe_slug}_sidecar.json"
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

    def parse_markdown(
        self,
        md_path: Path,
        *,
        source_override: Optional[str] = None,
        publication_date_override: Optional[str] = None,
    ) -> ParsedDocument:
        """Directly parses a Markdown/text research document without any PDF round-trip."""
        md_path = Path(md_path)
        if not md_path.exists():
            raise FileNotFoundError(f"Document does not exist: {md_path}")

        doc_name = md_path.stem
        safe_slug = (
            f"{doc_name[:60]}_{hashlib.md5(doc_name.encode('utf-8')).hexdigest()[:8]}"
            if len(doc_name) > 72
            else doc_name
        )
        doc_dir = self.output_root / safe_slug
        doc_dir.mkdir(parents=True, exist_ok=True)

        raw_text = md_path.read_text(encoding="utf-8", errors="replace")
        # Split into logical sections (by top-level headings) for clean disclosure truncation & chunking
        sections = [s.strip() for s in re.split(r"\n(?=##\s+)", raw_text) if s.strip()]
        if not sections:
            sections = [raw_text.strip() or f"Parsed document {doc_name}"]

        cleaned_sections: List[str] = []
        for idx, sec in enumerate(sections, 1):
            if idx > 1 and self._is_disclosure_page(sec, page_num=idx, total_pages=len(sections)):
                break
            cleaned = self._clean_page_text(sec, page_num=idx)
            if cleaned:
                cleaned_sections.append(cleaned)
        if not cleaned_sections:
            cleaned_sections = [raw_text.strip()[:4000] or doc_name]

        full_clean_text = "\n\n".join(cleaned_sections)
        meta = MetadataBuilder.build_metadata(
            md_path,
            sample_text=full_clean_text,
            page_count=max(1, len(cleaned_sections)),
            source_override=source_override,
            publication_date_override=publication_date_override,
        )

        markdown_text = self._synthesize_markdown(meta, full_clean_text, [])
        markdown_path = doc_dir / f"{safe_slug}_source.md"
        with open(markdown_path, "w", encoding="utf-8") as f:
            f.write(markdown_text)

        chunks = self._chunk_document(meta.doc_id, cleaned_sections, meta)
        sidecar_path = doc_dir / f"{safe_slug}_sidecar.json"
        sidecar_data = {
            "metadata": meta.to_dict(),
            "charts": [],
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
            charts=[],
            sidecar_path=str(sidecar_path.resolve()),
        )

    def parse_document(
        self,
        file_path: Path,
        *,
        source_override: Optional[str] = None,
        publication_date_override: Optional[str] = None,
    ) -> ParsedDocument:
        """Dispatches `.md`/`.txt` directly to `parse_markdown()` and `.pdf` to `parse_pdf()`."""
        p = Path(file_path)
        if p.suffix.lower() in (".md", ".markdown", ".txt"):
            return self.parse_markdown(
                p,
                source_override=source_override,
                publication_date_override=publication_date_override,
            )
        return self.parse_pdf(
            p,
            source_override=source_override,
            publication_date_override=publication_date_override,
        )

    _DISCLOSURE_HEADING_RE = re.compile(
        r"^(?:appendix\s*[:\-]?\s*)?(?:"
        r"important\s+disclosures?|"
        r"disclosure\s+appendix|"
        r"other\s+disclosures?|"
        r"required\s+disclosures?|"
        r"regulatory\s+disclosures?|"
        r"global\s+research\s+disclosures?|"
        r"analyst\s+certification[s]?|"
        r"general\s+disclaimers?|"
        r"disclosures?\s*(?:&|and)\s*disclaimers?|"
        r"legal\s+(?:notice|disclaimer|disclosures?)|"
        r"conflicts?\s+of\s+interest"
        r")\b",
        re.IGNORECASE,
    )
    _DISCLOSURE_BODY_SIGNALS = (
        "analyst certification",
        "important disclosures",
        "disclosure appendix",
        "conflicts of interest",
        "finra",
        "investment banking services",
        "rating distribution",
        "for institutional investors only",
        "no representation or warranty",
    )

    @classmethod
    def _is_disclosure_page(cls, raw_text: str, page_num: int, total_pages: int = 1) -> bool:
        """Detects back-matter legal/compliance disclosure appendix pages to skip indexing them."""
        if page_num <= 1 or not raw_text:
            return False
        lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
        if not lines:
            return False
        # 1. Explicit disclosure heading near the top of the page
        for ln in lines[:15]:
            if len(ln) <= 90 and cls._DISCLOSURE_HEADING_RE.match(ln):
                return True
        # 2. Dense legal boilerplate page (>= 2 compliance signals in lower half or any late page)
        low = raw_text.lower()
        hits = sum(1 for sig in cls._DISCLOSURE_BODY_SIGNALS if sig in low)
        if hits >= 3:
            return True
        if hits >= 2 and total_pages >= 3 and page_num >= max(2, int(total_pages * 0.6)):
            return True
        return False

    def _clean_page_text(self, text: str, page_num: int) -> str:
        """Removes dealer boilerplate, header/footer disclaimers, and excess table whitespace."""
        lines = text.split("\n")
        filtered_lines = []
        for line in lines:
            trimmed = re.sub(r"[ \t]{2,}", " ", line).strip()
            if not trimmed:
                if filtered_lines and filtered_lines[-1] != "":
                    filtered_lines.append("")
                continue
            # Skip page numbering and boilerplate notices
            if re.match(r"^(page\s+\d+|\d+\s+of\s+\d+|\d+)$", trimmed, re.IGNORECASE):
                continue
            low = trimmed.lower()
            if any(term in low for term in (
                "see important disclosures at the end of this report",
                "for important disclosures, refer to",
                "this report is prepared for the use of",
                "not for redistribution",
                "strictly confidential",
                "all rights reserved",
                "please see analyst certification",
                "for institutional clients only",
                "for professional investors only",
            )):
                continue
            filtered_lines.append(trimmed)
        return "\n".join(filtered_lines).strip()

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
                if c.image_path:
                    md_lines.append(f"![{c.caption}]({c.image_path})")
                md_lines.append(f"*{c.caption} — Classification: {c.predicted_class} ({c.width}x{c.height})*")
                md_lines.append("")
        else:
            md_lines.append("*No embedded visual charts extracted.*")

        return "\n".join(md_lines)

    @staticmethod
    def _split_oversized_text(text: str, max_words: int = 450, overlap_words: int = 40) -> List[str]:
        """Splits a dense page/section into bounded ~350-450 word segments with light overlap."""
        words = text.split()
        if len(words) <= max_words:
            return [text] if words else []

        # Prefer splitting on paragraph/line boundaries before falling back to word windows
        paragraphs = [p.strip() for p in re.split(r"\n{2,}|\n", text) if p.strip()]
        segments: List[str] = []
        cur_parts: List[str] = []
        cur_words = 0

        for para in paragraphs:
            p_words = para.split()
            if len(p_words) > max_words:
                if cur_parts:
                    segments.append("\n".join(cur_parts))
                    cur_parts, cur_words = [], 0
                step = max(1, max_words - overlap_words)
                for start in range(0, len(p_words), step):
                    segments.append(" ".join(p_words[start : start + max_words]))
                continue

            if cur_words + len(p_words) > max_words and cur_parts:
                seg_text = "\n".join(cur_parts)
                segments.append(seg_text)
                tail_words = seg_text.split()[-overlap_words:] if overlap_words > 0 else []
                overlap_str = " ".join(tail_words)
                cur_parts = [overlap_str, para] if overlap_str else [para]
                cur_words = len(tail_words) + len(p_words)
            else:
                cur_parts.append(para)
                cur_words += len(p_words)

        if cur_parts:
            segments.append("\n".join(cur_parts))
        return segments

    def _chunk_document(
        self,
        doc_id: str,
        page_texts: List[str],
        meta: DocumentMetadata,
        target_words: int = 350,
        max_words: int = 450,
        overlap_words: int = 40,
    ) -> List[DocumentChunk]:
        """Segments pages into token-efficient ~350-450 word (~450-600 token) semantic chunks."""
        chunks: List[DocumentChunk] = []
        chunk_idx = 1

        current_text: List[str] = []
        current_page_start = 1
        current_words = 0

        def _flush(text_str: str, p_start: int, p_end: int) -> None:
            nonlocal chunk_idx
            cleaned = text_str.strip()
            if not cleaned:
                return
            chunks.append(DocumentChunk(
                chunk_id=f"{doc_id}_chunk_{chunk_idx:03d}",
                doc_id=doc_id,
                chunk_index=chunk_idx,
                page_start=p_start,
                page_end=max(p_start, p_end),
                content=cleaned,
                token_count_estimate=int(len(cleaned.split()) * 1.3),
                metadata={
                    "source": meta.source,
                    "date": meta.publication_date,
                    "region": meta.region,
                    "topic": meta.topic,
                    "doc_name": meta.doc_name,
                },
            ))
            chunk_idx += 1

        for page_idx, p_text in enumerate(page_texts):
            page_num = page_idx + 1
            if not p_text or not p_text.strip():
                continue
            words = p_text.split()

            # Oversized single page (e.g., dense valuation/model table) -> split strictly within max_words
            if len(words) > max_words:
                if current_text:
                    _flush("\n".join(current_text), current_page_start, page_num - 1)
                    current_text, current_words = [], 0
                for seg in self._split_oversized_text(p_text, max_words=max_words, overlap_words=overlap_words):
                    _flush(seg, page_num, page_num)
                current_page_start = page_num + 1
                continue

            if current_words + len(words) > target_words and current_text:
                flushed_str = "\n".join(current_text)
                _flush(flushed_str, current_page_start, page_num - 1)
                tail_words = flushed_str.split()[-overlap_words:] if overlap_words > 0 else []
                overlap_str = " ".join(tail_words)
                current_text = [overlap_str, p_text] if overlap_str else [p_text]
                current_page_start = page_num
                current_words = len(tail_words) + len(words)
            else:
                if not current_text:
                    current_page_start = page_num
                current_text.append(p_text)
                current_words += len(words)

        if current_text:
            _flush("\n".join(current_text), current_page_start, len(page_texts))

        return chunks
