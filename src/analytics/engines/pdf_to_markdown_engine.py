from __future__ import annotations
"""PDF/document → Markdown engine with a two-path backend.

Backend selection logic
-----------------------
1. **PaddleOCR path** (PDF files only)
   Uses PyMuPDF to render each page to a 300-DPI image, then runs
   PaddleOCR (PP-StructureV3) to extract text and tables with layout
   awareness.  Produces far better results on scanned documents,
   complex financial tables, and CJK text than MarkItDown.

2. **MarkItDown path** (all other formats + PDF fallback)
   Microsoft MarkItDown handles .docx, .xlsx, .pptx, .html, .csv,
   .epub, images, audio, ZIP, and URLs natively.  Also used as the
   PDF fallback when paddleocr / pymupdf are not installed.

Both paths are imported lazily so the dashboard starts even when the
optional OCR packages are absent.
"""



import io
import logging
import os
import tempfile
from pathlib import Path
from typing import Iterator

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Supported file extensions (used by the tab to build the upload filter)
# ---------------------------------------------------------------------------
SUPPORTED_EXTENSIONS: dict[str, str] = {
    ".pdf":   "PDF Document",
    ".docx":  "Word Document",
    ".pptx":  "PowerPoint",
    ".xlsx":  "Excel Workbook",
    ".html":  "HTML Page",
    ".htm":   "HTML Page",
    ".csv":   "CSV Data",
    ".json":  "JSON Data",
    ".xml":   "XML Data",
    ".epub":  "EPUB eBook",
    ".zip":   "ZIP Archive",
    ".msg":   "Outlook Message",
    ".png":   "Image (PNG)",
    ".jpg":   "Image (JPEG)",
    ".jpeg":  "Image (JPEG)",
    ".gif":   "Image (GIF)",
    ".bmp":   "Image (BMP)",
    ".tiff":  "Image (TIFF)",
    ".tif":   "Image (TIFF)",
    ".webp":  "Image (WebP)",
    ".mp3":   "Audio (MP3)",
    ".wav":   "Audio (WAV)",
    ".m4a":   "Audio (M4A)",
    ".flac":  "Audio (FLAC)",
}

UPLOAD_EXTENSIONS = list(SUPPORTED_EXTENSIONS.keys())


# ---------------------------------------------------------------------------
# Availability probes — cached at module level
# ---------------------------------------------------------------------------
_PADDLE_AVAILABLE: bool | None = None
_DOCLING_AVAILABLE: bool | None = None

def _docling_available() -> bool:
    """True when docling package is importable."""
    global _DOCLING_AVAILABLE
    if _DOCLING_AVAILABLE is not None:
        return _DOCLING_AVAILABLE
    try:
        from docling.document_converter import DocumentConverter as _TestDocling  # type: ignore
        _DOCLING_AVAILABLE = True
    except Exception:
        _DOCLING_AVAILABLE = False
    return _DOCLING_AVAILABLE


def _paddle_available() -> bool:
    """True when both pymupdf and paddleocr are importable."""
    global _PADDLE_AVAILABLE
    if _PADDLE_AVAILABLE is not None:
        return _PADDLE_AVAILABLE
    if os.environ.get("ENABLE_PADDLEOCR", "0") != "1":
        _PADDLE_AVAILABLE = False
        return False
    try:
        import subprocess, sys
        res = subprocess.run([sys.executable, "-c", "import fitz, paddleocr"], capture_output=True, timeout=2, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000))
        _PADDLE_AVAILABLE = (res.returncode == 0)
    except Exception:
        _PADDLE_AVAILABLE = False
    return _PADDLE_AVAILABLE


# ---------------------------------------------------------------------------
# Docling engine (PDF & Research Reports)
# ---------------------------------------------------------------------------
class DoclingEngine:
    """PDF → Markdown via IBM Docling (TableFormer & layout analysis).

    State-of-the-art document intelligence for complex multi-column broker reports
    (e.g., J.P. Morgan Markets, Goldman Sachs) with nested tables and callout boxes.
    """

    def __init__(self) -> None:
        from docling.document_converter import DocumentConverter as _DoclingConverter  # type: ignore
        self._converter = _DoclingConverter()

    def convert_path(
        self,
        path: str | Path,
        *,
        page_callback: "((int, int) -> None) | None" = None,
    ) -> dict:
        path = Path(path)
        if not path.exists():
            return {"success": False, "error": f"File not found: {path}"}

        try:
            conv_result = self._converter.convert(str(path))
            full_md = conv_result.document.export_to_markdown()
            total_pages = getattr(conv_result.document, "num_pages", 1)

            if page_callback:
                page_callback(total_pages, total_pages)

            return {
                "success": True,
                "text": full_md,
                "pages": total_pages,
                "engine": "docling",
                "filename": path.name,
                "ext": path.suffix.lower(),
            }
        except Exception as exc:
            logger.exception("Docling conversion failed for %s", path)
            return {"success": False, "error": str(exc)}


# ---------------------------------------------------------------------------
# PaddleOCR engine (PDF-only)
# ---------------------------------------------------------------------------
class PaddleOCREngine:
    """PDF → Markdown via PyMuPDF page render + PaddleOCR PP-StructureV3."""

    # Render resolution — 300 DPI gives good OCR accuracy without huge files
    _DPI = 300
    # Matrix scale factor: 300/72 ≈ 4.167
    _SCALE = _DPI / 72.0

    def __init__(self, lang: str = "ch") -> None:
        """
        Parameters
        ----------
        lang:
            PaddleOCR language code.  ``"ch"`` covers simplified Chinese +
            English (the best model for mixed CJK/Latin finance docs).
            Other common values: ``"en"``, ``"japan"``, ``"korean"``.
        """
        from paddleocr import PPStructure  # type: ignore[import-untyped]
        self._engine = PPStructure(
            lang=lang,
            show_log=False,
            recovery=True,   # attempt to recover reading order
            table=True,      # enable table detection
            image_orientation=True,
        )
        self._lang = lang

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def pdf_page_count(self, path: str | Path) -> int:
        """Return number of pages in *path* (requires pymupdf)."""
        import fitz  # type: ignore[import-untyped]
        doc = fitz.open(str(path))
        n = len(doc)
        doc.close()
        return n

    def convert_path(
        self,
        path: str | Path,
        *,
        page_callback: "((int, int) -> None) | None" = None,
    ) -> dict:
        """Convert a PDF file at *path* to Markdown.

        Parameters
        ----------
        path:
            Absolute path to the PDF.
        page_callback:
            Optional ``(current_page, total_pages)`` callback invoked after
            each page is processed — use this to stream progress to the UI.

        Returns
        -------
        ``{'success': True, 'text': str, 'pages': int, 'engine': 'paddleocr'}``
        or ``{'success': False, 'error': str}``.
        """
        import fitz  # type: ignore[import-untyped]
        import numpy as np  # type: ignore[import-untyped]

        path = Path(path)
        if not path.exists():
            return {"success": False, "error": f"File not found: {path}"}

        try:
            doc = fitz.open(str(path))
            total = len(doc)
            pages_md: list[str] = []

            mat = fitz.Matrix(self._SCALE, self._SCALE)

            for i, page in enumerate(doc, start=1):
                # Render page to RGB pixmap
                pix = page.get_pixmap(matrix=mat, alpha=False)
                img_bytes = pix.tobytes("png")

                # Convert to numpy array for PaddleOCR
                from PIL import Image  # type: ignore[import-untyped]
                img = Image.open(io.BytesIO(img_bytes)).convert("RGB")
                img_np = np.array(img)

                # Run PP-Structure
                result = self._engine(img_np)
                page_md = self._structure_to_markdown(result, page_num=i)
                pages_md.append(page_md)

                if page_callback:
                    page_callback(i, total)

            doc.close()

            full_md = "\n\n---\n\n".join(pages_md)
            return {
                "success": True,
                "text": full_md,
                "pages": total,
                "engine": "paddleocr",
                "filename": path.name,
                "ext": ".pdf",
            }

        except Exception as exc:
            logger.exception("PaddleOCR conversion failed for %s", path)
            return {"success": False, "error": str(exc)}

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _structure_to_markdown(result: list, *, page_num: int) -> str:
        """Convert PP-Structure output list to Markdown text."""
        lines: list[str] = [f"## Page {page_num}\n"]
        for region in result:
            region_type = region.get("type", "").lower()
            res = region.get("res", {})

            if region_type == "table":
                # res is an HTML string for tables
                html_table = res if isinstance(res, str) else res.get("html", "")
                if html_table:
                    lines.append(_html_table_to_markdown(html_table))
                    lines.append("")

            elif region_type == "title":
                text = _extract_text(res)
                if text:
                    lines.append(f"### {text}\n")

            elif region_type in {"text", "figure_caption", "reference", "equation"}:
                text = _extract_text(res)
                if text:
                    lines.append(text)
                    lines.append("")

            elif region_type == "figure":
                lines.append("*[Figure — image content omitted]*\n")

        return "\n".join(lines)


def _extract_text(res: object) -> str:
    """Pull plain text from a PP-Structure text region result."""
    if isinstance(res, str):
        return res.strip()
    if isinstance(res, dict):
        return res.get("text", "").strip()
    if isinstance(res, list):
        # Each item: {'text': '...', 'confidence': 0.99}
        parts = []
        for item in res:
            if isinstance(item, dict):
                parts.append(item.get("text", ""))
            elif isinstance(item, (list, tuple)) and item:
                # Older PaddleOCR format: [[box], [text, conf]]
                inner = item[-1]
                if isinstance(inner, (list, tuple)) and inner:
                    parts.append(str(inner[0]))
        return " ".join(p for p in parts if p).strip()
    return ""


def _html_table_to_markdown(html: str) -> str:
    """Convert an HTML table string to a GFM Markdown table.

    Falls back to raw HTML wrapped in a code block if parsing fails.
    """
    try:
        from html.parser import HTMLParser

        class _TableParser(HTMLParser):
            def __init__(self) -> None:
                super().__init__()
                self.rows: list[list[str]] = []
                self._current_row: list[str] = []
                self._current_cell: list[str] = []
                self._in_cell = False

            def handle_starttag(self, tag: str, attrs: list) -> None:
                if tag in ("tr",):
                    self._current_row = []
                elif tag in ("td", "th"):
                    self._in_cell = True
                    self._current_cell = []

            def handle_endtag(self, tag: str) -> None:
                if tag in ("td", "th"):
                    self._in_cell = False
                    self._current_row.append(" ".join(self._current_cell).strip())
                elif tag == "tr":
                    if self._current_row:
                        self.rows.append(self._current_row)

            def handle_data(self, data: str) -> None:
                if self._in_cell:
                    self._current_cell.append(data.strip())

        parser = _TableParser()
        parser.feed(html)

        if not parser.rows:
            return f"```html\n{html}\n```"

        # Build GFM table
        widths = [max(len(cell) for cell in col) for col in zip(*parser.rows)]
        sep = "| " + " | ".join("-" * w for w in widths) + " |"
        md_rows: list[str] = []
        for i, row in enumerate(parser.rows):
            cells = [cell.ljust(widths[j]) if j < len(widths) else cell
                     for j, cell in enumerate(row)]
            md_rows.append("| " + " | ".join(cells) + " |")
            if i == 0:
                md_rows.append(sep)
        return "\n".join(md_rows)

    except Exception:
        return f"```html\n{html}\n```"


# ---------------------------------------------------------------------------
# MarkItDown engine (all formats + PDF fallback)
# ---------------------------------------------------------------------------
class MarkItDownEngine:
    """Converts files/URLs to Markdown using Microsoft MarkItDown.

    This is the primary backend for non-PDF files and the fallback for PDFs
    when PaddleOCR is unavailable.
    """

    def __init__(self) -> None:
        from markitdown import MarkItDown
        self._converter = MarkItDown()

    def convert_path(self, file_path: str, **_) -> dict:
        path = Path(file_path)
        if not path.exists():
            return {"success": False, "error": f"File not found: {file_path}"}
        try:
            result = self._converter.convert(str(path))
            return {
                "success": True,
                "text": result.text_content,
                "filename": path.name,
                "ext": path.suffix.lower(),
                "engine": "markitdown",
            }
        except Exception as exc:
            logger.exception("MarkItDown conversion failed for %s", file_path)
            return {"success": False, "error": str(exc)}

    def convert_stream(self, stream: object, filename: str) -> dict:
        ext = Path(filename).suffix.lower()
        try:
            result = self._converter.convert(stream)
            return {
                "success": True,
                "text": result.text_content,
                "filename": filename,
                "ext": ext,
                "engine": "markitdown",
            }
        except Exception as exc:
            logger.exception("MarkItDown stream conversion failed for %s", filename)
            return {"success": False, "error": str(exc)}

    def convert_url(self, url: str) -> dict:
        try:
            result = self._converter.convert(url)
            return {
                "success": True,
                "text": result.text_content,
                "filename": url,
                "ext": ".url",
                "engine": "markitdown",
            }
        except Exception as exc:
            logger.exception("MarkItDown URL conversion failed for %s", url)
            return {"success": False, "error": str(exc)}

    def save_to_file(self, markdown_text: str, output_path: str) -> bool:
        try:
            Path(output_path).parent.mkdir(parents=True, exist_ok=True)
            with open(output_path, "w", encoding="utf-8") as f:
                f.write(markdown_text)
            return True
        except Exception as exc:
            logger.error("Failed to save markdown to %s: %s", output_path, exc)
            return False


# ---------------------------------------------------------------------------
# Unified converter — picks backend automatically
# ---------------------------------------------------------------------------
class DocumentConverter:
    """High-level converter that selects the best backend per file type.

    Priority for PDFs:
    1. Docling (IBM TableFormer for multi-column broker reports & tables)
    2. PaddleOCR (PP-StructureV3 for scanned CJK documents)
    3. MarkItDown (Universal fallback)

    Usage
    -----
    >>> conv = DocumentConverter()
    >>> result = conv.convert_path("/path/to/report.pdf")
    >>> print(result["engine"])   # "docling", "paddleocr", or "markitdown"
    """

    def __init__(
        self,
        ocr_lang: str = "ch",
        force_markitdown: bool = False,
        preferred_pdf_backend: str = "auto",
    ) -> None:
        self._force_markitdown = force_markitdown
        self._ocr_lang = ocr_lang
        self._preferred_pdf_backend = preferred_pdf_backend
        self._markitdown: MarkItDownEngine | None = None
        self._paddle: PaddleOCREngine | None = None
        self._docling: DoclingEngine | None = None

    # --- lazy init ---
    def _get_markitdown(self) -> MarkItDownEngine:
        if self._markitdown is None:
            self._markitdown = MarkItDownEngine()
        return self._markitdown

    def _get_docling(self) -> "DoclingEngine | None":
        if self._force_markitdown:
            return None
        if self._docling is None and _docling_available():
            try:
                self._docling = DoclingEngine()
            except Exception as exc:
                logger.warning("Docling init failed (%s); using fallback.", exc)
        return self._docling

    def _get_paddle(self) -> "PaddleOCREngine | None":
        if self._force_markitdown:
            return None
        if self._paddle is None and _paddle_available():
            try:
                self._paddle = PaddleOCREngine(lang=self._ocr_lang)
            except Exception as exc:
                logger.warning("PaddleOCR init failed (%s); using MarkItDown fallback.", exc)
        return self._paddle

    # --- public API ---
    def convert_path(
        self,
        file_path: str,
        *,
        page_callback: "((int, int) -> None) | None" = None,
    ) -> dict:
        """Convert a file to Markdown. Returns the same dict shape as each engine."""
        path = Path(file_path)
        if not path.exists():
            return {"success": False, "error": f"File not found: {file_path}"}
        ext = path.suffix.lower()
        if ext == ".pdf":
            # 1. Try Docling if requested or auto
            if self._preferred_pdf_backend in ("docling", "auto") and not self._force_markitdown:
                docling = self._get_docling()
                if docling is not None:
                    return docling.convert_path(file_path, page_callback=page_callback)

            # 2. Try PaddleOCR if requested or auto
            if self._preferred_pdf_backend in ("paddleocr", "auto") and not self._force_markitdown:
                paddle = self._get_paddle()
                if paddle is not None:
                    return paddle.convert_path(file_path, page_callback=page_callback)

        # Fallback / non-PDF
        return self._get_markitdown().convert_path(file_path)

    def convert_url(self, url: str) -> dict:
        return self._get_markitdown().convert_url(url)

    @property
    def docling_available(self) -> bool:
        """True when IBM Docling is present in the environment."""
        return _docling_available()

    @property
    def ocr_available(self) -> bool:
        """True when PaddleOCR + PyMuPDF are present in the environment."""
        return _paddle_available()

    @property
    def active_pdf_backend(self) -> str:
        if not self._force_markitdown:
            if self._preferred_pdf_backend == "docling" and _docling_available():
                return "Docling (IBM TableFormer)"
            if _docling_available() and self._preferred_pdf_backend == "auto":
                return "Docling (IBM TableFormer)"
            if _paddle_available():
                return "PaddleOCR (PP-StructureV3)"
        return "MarkItDown"

