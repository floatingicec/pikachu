"""
Chart & Figure Extractor.
Extracts deduplicated chart/figure metadata (with real PyMuPDF layout bounding boxes)
from research PDFs. By default (`save_images=False`), avoids writing thousands of
inflated PNGs to disk; callers can render any exhibit on demand via `render_page_exhibit()`.
"""

from dataclasses import dataclass, field
import io
import json
from pathlib import Path
from typing import List, Optional, Set
from PIL import Image

try:
    import fitz  # PyMuPDF — fast, handles XObject xref dedup & real bboxes cleanly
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


@dataclass
class ExtractedChart:
    """Represents a chart exhibit with provenance and normalized layout bounding box."""
    chart_id: str
    page_number: int
    image_path: str
    width: int
    height: int
    predicted_class: str  # e.g., 'line_chart', 'bar_chart', 'wide_exhibit'
    caption: Optional[str] = None
    bbox: Optional[List[float]] = None  # [l, t, r, b] in normalized coordinates
    prov: Optional[dict] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "chart_id": self.chart_id,
            "page_number": self.page_number,
            "image_path": str(self.image_path),
            "width": self.width,
            "height": self.height,
            "predicted_class": self.predicted_class,
            "caption": self.caption,
            "bbox": self.bbox or [0.0, 0.0, 1.0, 1.0],
            "prov": self.prov or {},
        }


class ChartExtractor:
    """
    Extracts deduplicated chart metadata from PDFs via PyMuPDF (with pypdf fallback).
    Defaults to metadata-only (`save_images=False`) to eliminate multi-GB PNG bloat
    while preserving page numbers, dimensions, and real bounding boxes for on-demand crops.
    """

    def __init__(
        self,
        artifacts_base_dir: Optional[Path] = None,
        *,
        save_images: bool = False,
        max_charts_per_doc: int = 30,
        min_width: int = 240,
        min_height: int = 160,
    ):
        if artifacts_base_dir is not None:
            self.artifacts_base_dir = Path(artifacts_base_dir)
        else:
            try:
                from src.core.config import PROCESSED_RESEARCH_DIR
                self.artifacts_base_dir = PROCESSED_RESEARCH_DIR / "_artifacts"
            except Exception:
                self.artifacts_base_dir = Path("data/processed/_artifacts")
        self.save_images = bool(save_images)
        self.max_charts_per_doc = max(1, int(max_charts_per_doc))
        self.min_width = max(1, int(min_width))
        self.min_height = max(1, int(min_height))

    @staticmethod
    def _classify_aspect(w: int, h: int) -> str:
        aspect = w / max(h, 1)
        if 1.2 <= aspect <= 2.2:
            return "line_chart"
        if aspect < 1.2:
            return "bar_chart"
        return "wide_exhibit"

    def extract_from_pdf(
        self,
        pdf_path: Path,
        output_subfolder: Optional[str] = None,
        *,
        save_images: Optional[bool] = None,
    ) -> List[ExtractedChart]:
        """
        Extracts unique visual chart metadata from PDF pages, deduplicating repeated
        XObject logos/watermarks by xref and filtering out small icons.
        Only writes PNG files to disk when `save_images=True`.
        """
        pdf_path = Path(pdf_path)
        if not pdf_path.exists():
            raise FileNotFoundError(f"PDF file not found: {pdf_path}")

        write_pngs = self.save_images if save_images is None else bool(save_images)
        doc_name = output_subfolder or pdf_path.stem
        target_dir = self.artifacts_base_dir / doc_name
        if write_pngs:
            target_dir.mkdir(parents=True, exist_ok=True)

        extracted_charts: List[ExtractedChart] = []

        if HAS_FITZ and fitz is not None:
            extracted_charts = self._extract_via_fitz(
                pdf_path, doc_name, target_dir, write_pngs=write_pngs
            )
        elif HAS_PYPDF and pypdf is not None:
            extracted_charts = self._extract_via_pypdf(
                pdf_path, doc_name, target_dir, write_pngs=write_pngs
            )

        if write_pngs:
            manifest_path = target_dir / "charts_manifest.json"
            with open(manifest_path, "w", encoding="utf-8") as f:
                json.dump([c.to_dict() for c in extracted_charts], f, indent=2)

        return extracted_charts

    def _extract_via_fitz(
        self,
        pdf_path: Path,
        doc_name: str,
        target_dir: Path,
        *,
        write_pngs: bool,
    ) -> List[ExtractedChart]:
        extracted: List[ExtractedChart] = []
        seen_xrefs: Set[int] = set()
        chart_counter = 1

        try:
            with fitz.open(str(pdf_path)) as doc:
                # Count xref occurrences across pages so repeated header/footer/watermark XObjects are skipped
                xref_page_hits: dict[int, int] = {}
                for page in doc:
                    for info in page.get_images(full=False):
                        xr = int(info[0])
                        xref_page_hits[xr] = xref_page_hits.get(xr, 0) + 1

                for page_idx, page in enumerate(doc):
                    if len(extracted) >= self.max_charts_per_doc:
                        break
                    page_num = page_idx + 1
                    pw = max(float(page.rect.width), 1.0)
                    ph = max(float(page.rect.height), 1.0)

                    for info in page.get_images(full=True):
                        if len(extracted) >= self.max_charts_per_doc:
                            break
                        xref = int(info[0])
                        w = int(info[2])
                        h = int(info[3])

                        # Skip repeated logos/watermarks (appearing on 3+ pages) or already-recorded xrefs
                        if xref in seen_xrefs or xref_page_hits.get(xref, 0) >= 3:
                            continue
                        if w < self.min_width or h < self.min_height:
                            continue

                        seen_xrefs.add(xref)
                        pred_class = self._classify_aspect(w, h)

                        # Compute real normalized bbox when available
                        bbox = [0.05, 0.10, 0.95, 0.85]
                        try:
                            rect = page.get_image_bbox(info)
                            if rect and not rect.is_empty:
                                bbox = [
                                    round(max(0.0, min(1.0, rect.x0 / pw)), 4),
                                    round(max(0.0, min(1.0, rect.y0 / ph)), 4),
                                    round(max(0.0, min(1.0, rect.x1 / pw)), 4),
                                    round(max(0.0, min(1.0, rect.y1 / ph)), 4),
                                ]
                        except Exception:
                            pass

                        img_path_str = ""
                        if write_pngs:
                            try:
                                base_img = doc.extract_image(xref)
                                raw_bytes = base_img.get("image")
                                if raw_bytes:
                                    pil_img = Image.open(io.BytesIO(raw_bytes))
                                    chart_filename = f"exhibit_{chart_counter:03d}_p{page_num}_{pred_class}.png"
                                    img_save_path = target_dir / chart_filename
                                    pil_img.save(img_save_path, format="PNG")
                                    img_path_str = str(img_save_path)
                            except Exception:
                                continue

                        extracted.append(
                            ExtractedChart(
                                chart_id=f"{doc_name}_chart_{chart_counter:03d}",
                                page_number=page_num,
                                image_path=img_path_str,
                                width=w,
                                height=h,
                                predicted_class=pred_class,
                                caption=f"Exhibit {chart_counter} from {pdf_path.name} (Page {page_num})",
                                bbox=bbox,
                                prov={
                                    "page_no": page_num,
                                    "doc_name": pdf_path.name,
                                    "xref": xref,
                                    "source_pdf": str(pdf_path),
                                },
                            )
                        )
                        chart_counter += 1
        except Exception:
            return extracted

        return extracted

    def _extract_via_pypdf(
        self,
        pdf_path: Path,
        doc_name: str,
        target_dir: Path,
        *,
        write_pngs: bool,
    ) -> List[ExtractedChart]:
        extracted: List[ExtractedChart] = []
        chart_counter = 1
        try:
            reader = pypdf.PdfReader(str(pdf_path))
        except Exception:
            return extracted

        for page_idx, page in enumerate(reader.pages):
            if len(extracted) >= self.max_charts_per_doc:
                break
            page_num = page_idx + 1
            for img_file in page.images:
                if len(extracted) >= self.max_charts_per_doc:
                    break
                try:
                    pil_img = Image.open(io.BytesIO(img_file.data))
                    w, h = pil_img.size
                    if w < self.min_width or h < self.min_height:
                        continue
                    pred_class = self._classify_aspect(w, h)
                    img_path_str = ""
                    if write_pngs:
                        chart_filename = f"exhibit_{chart_counter:03d}_p{page_num}_{pred_class}.png"
                        img_save_path = target_dir / chart_filename
                        pil_img.save(img_save_path, format="PNG")
                        img_path_str = str(img_save_path)
                    extracted.append(
                        ExtractedChart(
                            chart_id=f"{doc_name}_chart_{chart_counter:03d}",
                            page_number=page_num,
                            image_path=img_path_str,
                            width=w,
                            height=h,
                            predicted_class=pred_class,
                            caption=f"Exhibit {chart_counter} from {pdf_path.name} (Page {page_num})",
                            bbox=[0.05, 0.10, 0.95, 0.85],
                            prov={"page_no": page_num, "doc_name": pdf_path.name, "source_pdf": str(pdf_path)},
                        )
                    )
                    chart_counter += 1
                except Exception:
                    continue
        return extracted

    @staticmethod
    def render_page_exhibit(
        pdf_path: Path,
        page_number: int,
        output_path: Optional[Path] = None,
        *,
        bbox: Optional[List[float]] = None,
        dpi: int = 150,
    ) -> Optional[bytes]:
        """On-demand exhibit renderer from source PDF (avoids storing GBs of eager PNGs)."""
        if not HAS_FITZ or fitz is None:
            return None
        pdf_path = Path(pdf_path)
        if not pdf_path.exists():
            return None
        try:
            with fitz.open(str(pdf_path)) as doc:
                idx = max(0, min(int(page_number) - 1, len(doc) - 1))
                page = doc[idx]
                clip = None
                if bbox and len(bbox) == 4:
                    pw, ph = float(page.rect.width), float(page.rect.height)
                    clip = fitz.Rect(bbox[0] * pw, bbox[1] * ph, bbox[2] * pw, bbox[3] * ph)
                pix = page.get_pixmap(dpi=dpi, clip=clip)
                png_bytes = pix.tobytes("png")
                if output_path is not None:
                    out_p = Path(output_path)
                    out_p.parent.mkdir(parents=True, exist_ok=True)
                    out_p.write_bytes(png_bytes)
                return png_bytes
        except Exception:
            return None
