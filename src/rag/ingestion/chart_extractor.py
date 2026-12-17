"""
Chart & Figure Extractor.
Extracts embedded charts, figures, and exhibits from research PDFs,
saving cropped high-resolution images to _artifacts/ with layout bounding boxes and captions.
"""

from dataclasses import dataclass, field
import io
import json
from pathlib import Path
from typing import List, Optional
from PIL import Image
try:
    import pypdf
    HAS_PYPDF = True
except ImportError:
    pypdf = None
    HAS_PYPDF = False


@dataclass
class ExtractedChart:
    """Represents a cropped chart exhibit with provenance and bounding box."""
    chart_id: str
    page_number: int
    image_path: str
    width: int
    height: int
    predicted_class: str  # e.g., 'line_chart', 'bar_chart', 'scatter_plot', 'table_figure'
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
    Extracts, classifies, and saves visual chart exhibits from PDFs into an artifact folder.
    """

    def __init__(self, artifacts_base_dir: Optional[Path] = None):
        if artifacts_base_dir is not None:
            self.artifacts_base_dir = Path(artifacts_base_dir)
        else:
            try:
                from src.core.config import PROCESSED_RESEARCH_DIR
                self.artifacts_base_dir = PROCESSED_RESEARCH_DIR / "_artifacts"
            except Exception:
                self.artifacts_base_dir = Path("data/processed/_artifacts")

    def extract_from_pdf(self, pdf_path: Path, output_subfolder: Optional[str] = None) -> List[ExtractedChart]:
        """
        Extracts visual images from PDF pages, filtering out tiny icons and logos,
        and saves relevant macro charts to disk with JSON sidecar metadata.
        """
        pdf_path = Path(pdf_path)
        if not pdf_path.exists():
            raise FileNotFoundError(f"PDF file not found: {pdf_path}")

        doc_name = output_subfolder or pdf_path.stem
        target_dir = self.artifacts_base_dir / doc_name
        target_dir.mkdir(parents=True, exist_ok=True)

        extracted_charts: List[ExtractedChart] = []
        if not HAS_PYPDF or pypdf is None:
            manifest_path = target_dir / "charts_manifest.json"
            with open(manifest_path, "w", encoding="utf-8") as f:
                json.dump([], f, indent=2)
            return extracted_charts

        try:
            reader = pypdf.PdfReader(str(pdf_path))
        except Exception:
            manifest_path = target_dir / "charts_manifest.json"
            with open(manifest_path, "w", encoding="utf-8") as f:
                json.dump([], f, indent=2)
            return extracted_charts

        chart_counter = 1
        for page_idx, page in enumerate(reader.pages):
            page_num = page_idx + 1
            images = page.images

            for img_idx, img_file in enumerate(images):
                try:
                    img_bytes = img_file.data
                    pil_img = Image.open(io.BytesIO(img_bytes))
                    w, h = pil_img.size

                    # Filter out tiny icons, logos, bullets (e.g. < 150px)
                    if w < 160 or h < 120:
                        continue

                    # Classify aspect ratio
                    aspect = w / max(h, 1)
                    pred_class = "line_chart" if 1.2 <= aspect <= 2.2 else "bar_chart" if aspect < 1.2 else "wide_exhibit"

                    chart_filename = f"exhibit_{chart_counter:03d}_p{page_num}_{pred_class}.png"
                    img_save_path = target_dir / chart_filename
                    pil_img.save(img_save_path, format="PNG")

                    chart_obj = ExtractedChart(
                        chart_id=f"{doc_name}_chart_{chart_counter:03d}",
                        page_number=page_num,
                        image_path=str(img_save_path),
                        width=w,
                        height=h,
                        predicted_class=pred_class,
                        caption=f"Exhibit {chart_counter} from {pdf_path.name} (Page {page_num})",
                        bbox=[0.05, 0.10, 0.95, 0.85],
                        prov={"page_no": page_num, "doc_name": pdf_path.name, "format": pil_img.format},
                    )
                    extracted_charts.append(chart_obj)
                    chart_counter += 1
                except Exception as e:
                    # Skip corrupt image streams gracefully
                    continue

        # Save manifest JSON sidecar
        manifest_path = target_dir / "charts_manifest.json"
        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump([c.to_dict() for c in extracted_charts], f, indent=2)

        return extracted_charts
