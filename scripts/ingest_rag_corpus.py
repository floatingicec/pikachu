# -*- coding: utf-8 -*-
"""
Idempotent RAG Corpus Seeding CLI (`scripts/ingest_rag_corpus.py`).

Populates `data/db/research_rag.duckdb` and `data/processed/` sidecars from real local
sources only (strict Zero-Mock):
  1. Local methodology markdown documents in `docs/03_methodologies/`
  2. Local inbox research & commentary files in `data/inbox/bloomberg/` & `data/inbox/research/`
  3. Cached or inbox-imported Google Trends macro sentiment baskets

Usage:
    python scripts/ingest_rag_corpus.py
    python scripts/ingest_rag_corpus.py --data-root data --docs-dir docs/03_methodologies
"""
from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional, Tuple

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from src.rag.ingestion.collectors.bloomberg_commentary import BloombergCommentaryCollector
from src.rag.ingestion.collectors.google_trends_collector import GoogleTrendsCollector
from src.rag.ingestion.metadata_builder import MetadataBuilder
from src.rag.retrieval.vector_store import VectorIndex
from src.rag.synthesis.sidecar_store import SidecarStore


def _infer_methodology_metadata(md_path: Path, sample_text: str) -> Tuple[str, str, str, str]:
    """Infer (source, topic, region, author) for a local methodology markdown file."""
    stem_low = md_path.stem.lower()
    detected = MetadataBuilder.detect_dealer_source(md_path.name, sample_text=sample_text[:1500])

    if stem_low.startswith("ubs_") or "ubs" in stem_low:
        source = "UBS"
        author = "UBS Q-Series Research"
    elif stem_low.startswith("bnp_"):
        source = "BNP Paribas"
        author = "BNP Paribas Quant Research"
    elif stem_low.startswith("db_"):
        source = "Deutsche Bank"
        author = "Deutsche Bank Quant Research"
    elif detected and detected != "External Research":
        source = detected
        author = f"{detected} Research"
    else:
        source = "Internal Quant Methodology"
        author = "Pikachu Quant Research"

    if "cta" in stem_low or "tsm" in stem_low:
        topic = "CTA / Systematic Momentum"
    elif "marfa" in stem_low or "factor" in stem_low:
        topic = "FX / Macro Factors"
    elif "gold" in stem_low:
        topic = "Commodities / Gold"
    elif "vol_surface" in stem_low or "vanna" in stem_low:
        topic = "FX Volatility / Options"
    elif "tail_hedging" in stem_low:
        topic = "Tail Risk & Hedging"
    elif "meanreversion" in stem_low:
        topic = "Mean Reversion / Quant"
    elif "rates" in stem_low:
        topic = "Rates / EM Asia"
    elif "cfets" in stem_low or "china" in stem_low:
        topic = "FX / China Macro"
    elif "korea" in stem_low:
        topic = "Flows / Korea Markets"
    elif "backtest" in stem_low:
        topic = "Backtesting / Methodology"
    elif "fundamentals" in stem_low:
        topic = "Systematic Fundamentals"
    else:
        topic = "Quant Methodology"

    if "china" in stem_low or "cfets" in stem_low:
        region = "China"
    elif "korea" in stem_low or "asia" in stem_low:
        region = "Asia"
    else:
        region = "Global"

    return source, topic, region, author


def _extract_markdown_title(md_path: Path, raw_text: str) -> str:
    for line in raw_text.splitlines()[:15]:
        s = line.strip()
        if s.startswith("#"):
            title = s.lstrip("# ").strip()
            if title:
                return title
    return md_path.stem.replace("_", " ").strip()


def ingest_methodology_docs(
    collector: BloombergCommentaryCollector,
    docs_dir: Path,
    *,
    include_readme: bool = False,
) -> Dict[str, Any]:
    """Idempotently ingest all real `.md` files in `docs_dir`."""
    if not docs_dir.exists():
        return {"scanned": 0, "ingested": 0, "skipped_duplicate": 0, "chunks_indexed": 0, "errors": [], "items": []}

    scanned = 0
    ingested = 0
    skipped_duplicate = 0
    chunks_indexed = 0
    errors: List[str] = []
    items: List[Dict[str, Any]] = []

    for md_file in sorted(docs_dir.glob("*.md")):
        if not include_readme and md_file.name.lower() == "readme.md":
            continue
        scanned += 1
        try:
            body = md_file.read_text(encoding="utf-8", errors="replace").strip()
            if not body:
                continue
            title = _extract_markdown_title(md_file, body)
            source, topic, region, author = _infer_methodology_metadata(md_file, body)
            pub_date = datetime.fromtimestamp(md_file.stat().st_mtime).date().isoformat()
            res = collector.ingest_text_commentary(
                title=title,
                body=body,
                source=source,
                pub_date=pub_date,
                region=region,
                topic=topic,
                author=author,
                metadata_extra={
                    "corpus_category": "methodology_doc",
                    "source_file": str(md_file.as_posix()),
                    "file_name": md_file.name,
                },
            )
            status = res.get("status")
            if status == "ingested":
                ingested += 1
                chunks_indexed += int(res.get("chunks_indexed", 0))
            elif status == "skipped_duplicate":
                skipped_duplicate += 1
            items.append({
                "file": md_file.name,
                "status": status,
                "source": source,
                "topic": topic,
                "chunks_indexed": int(res.get("chunks_indexed", 0)),
                "doc_id": res.get("doc_id"),
            })
        except Exception as exc:
            errors.append(f"{md_file.name}: {exc}")

    return {
        "scanned": scanned,
        "ingested": ingested,
        "skipped_duplicate": skipped_duplicate,
        "chunks_indexed": chunks_indexed,
        "errors": errors,
        "items": items,
    }


def ingest_rag_corpus(
    *,
    data_root: Path | str = Path("data"),
    docs_dir: Path | str = Path("docs/03_methodologies"),
    include_readme: bool = False,
) -> Dict[str, Any]:
    """Run full idempotent corpus ingestion across methodologies, local inboxes, and Google Trends."""
    root = Path(data_root)
    docs_path = Path(docs_dir)

    vector_index = VectorIndex(db_path=root / "db" / "research_rag.duckdb")
    sidecar_store = SidecarStore(processed_root=root / "processed")

    try:
        bbg_collector = BloombergCommentaryCollector(
            inbox_dir=root / "inbox" / "bloomberg",
            research_inbox_dir=root / "inbox" / "research",
            data_root=root,
            vector_index=vector_index,
            sidecar_store=sidecar_store,
        )
        gt_collector = GoogleTrendsCollector(
            cache_dir=root / "cache" / "google_trends",
            inbox_dir=root / "inbox" / "google_trends",
            data_root=root,
            vector_index=vector_index,
            sidecar_store=sidecar_store,
        )

        # 1. Real methodology markdown docs
        meth_summary = ingest_methodology_docs(bbg_collector, docs_path, include_readme=include_readme)

        # 2. Local inbox files (data/inbox/bloomberg & data/inbox/research)
        inbox_summary = bbg_collector.scan_inbox()

        # 3. Google Trends inbox CSVs (if any) + cached baskets -> RAG narratives
        gt_csv_imported = 0
        if gt_collector.inbox_dir.exists():
            for csv_fp in sorted(gt_collector.inbox_dir.glob("*.csv")):
                try:
                    df = gt_collector.import_csv_export(csv_fp, csv_fp.stem.upper())
                    if not df.empty:
                        gt_csv_imported += 1
                except Exception:
                    continue
        trends_summary = gt_collector.publish_trend_narratives_to_rag()
        trends_summary["csv_imported"] = gt_csv_imported

        # 4. Final live DuckDB corpus stats
        total_chunks, total_docs = vector_index.conn.execute(
            "SELECT COUNT(*), COUNT(DISTINCT doc_id) FROM chunks"
        ).fetchone()
        by_source = vector_index.conn.execute(
            "SELECT source, COUNT(*) AS n_chunks, COUNT(DISTINCT doc_id) AS n_docs "
            "FROM chunks GROUP BY source ORDER BY n_chunks DESC"
        ).fetchall()

        return {
            "db_path": str(vector_index.db_path),
            "methodologies": meth_summary,
            "inbox": {
                "scanned": inbox_summary.get("scanned", 0),
                "ingested": inbox_summary.get("ingested", 0),
                "skipped_duplicate": inbox_summary.get("skipped_duplicate", 0),
                "errors": inbox_summary.get("errors", []),
            },
            "google_trends": {
                "csv_imported": gt_csv_imported,
                "baskets": trends_summary.get("baskets", 0),
                "ingested": trends_summary.get("ingested", 0),
                "skipped_duplicate": trends_summary.get("skipped_duplicate", 0),
            },
            "corpus_totals": {
                "chunks": int(total_chunks or 0),
                "documents": int(total_docs or 0),
                "by_source": [
                    {"source": str(r[0]), "chunks": int(r[1]), "documents": int(r[2])}
                    for r in by_source
                ],
            },
        }
    finally:
        vector_index.close()


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Idempotently seed the Pikachu Research RAG corpus.")
    parser.add_argument("--data-root", default="data", help="Root data directory (default: data)")
    parser.add_argument(
        "--docs-dir",
        default="docs/03_methodologies",
        help="Directory containing local methodology markdown documents",
    )
    parser.add_argument(
        "--include-readme",
        action="store_true",
        help="Also ingest README.md in docs-dir",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print full JSON summary to stdout",
    )
    args = parser.parse_args(argv)

    summary = ingest_rag_corpus(
        data_root=Path(args.data_root),
        docs_dir=Path(args.docs_dir),
        include_readme=bool(args.include_readme),
    )

    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        m = summary["methodologies"]
        ib = summary["inbox"]
        gt = summary["google_trends"]
        tot = summary["corpus_totals"]
        print(f"[RAG Corpus Ingest] DB: {summary['db_path']}")
        print(
            f"  Methodologies: scanned={m['scanned']} ingested={m['ingested']} "
            f"skipped_dup={m['skipped_duplicate']} new_chunks={m['chunks_indexed']} errors={len(m['errors'])}"
        )
        print(
            f"  Local Inbox:   scanned={ib['scanned']} ingested={ib['ingested']} "
            f"skipped_dup={ib['skipped_duplicate']} errors={len(ib['errors'])}"
        )
        print(
            f"  Google Trends: csv_imported={gt['csv_imported']} baskets={gt['baskets']} "
            f"ingested={gt['ingested']} skipped_dup={gt['skipped_duplicate']}"
        )
        print(f"  Live Corpus:   {tot['chunks']} chunks across {tot['documents']} documents")
        for row in tot["by_source"]:
            print(f"    - {row['source']}: {row['chunks']} chunks ({row['documents']} docs)")
        if m["errors"] or ib["errors"]:
            print("  Errors:", m["errors"] + ib["errors"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
