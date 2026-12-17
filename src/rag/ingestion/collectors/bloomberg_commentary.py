# -*- coding: utf-8 -*-
"""Bloomberg desk commentary, dealer CTA mention extractor & local inbox collector."""
from __future__ import annotations

from datetime import date, datetime
from email import policy
from email.parser import Parser
import hashlib
import json
import logging
from pathlib import Path
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence

from src.data.access.types import DataStatus
from src.rag.retrieval.vector_store import IndexedChunk, VectorIndex
from src.rag.synthesis.sidecar_store import SidecarStore

logger = logging.getLogger(__name__)

_DEALER_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Barclays", re.compile(r"\bbarclays\b", re.IGNORECASE)),
    ("UBS", re.compile(r"\b(?:ubs|q-?series)\b", re.IGNORECASE)),
    ("BofA", re.compile(r"\b(?:bofa|bank\s+of\s+america|baml)\b", re.IGNORECASE)),
    ("Goldman Sachs", re.compile(r"\b(?:goldman\s+sachs|goldman|\bgs\b)\b", re.IGNORECASE)),
    ("Nomura", re.compile(r"\bnomura\b", re.IGNORECASE)),
    ("SocGen", re.compile(r"\b(?:socgen|soci[eé]t[eé]\s+g[eé]n[eé]rale)\b", re.IGNORECASE)),
    ("Morgan Stanley", re.compile(r"\bmorgan\s+stanley\b", re.IGNORECASE)),
    ("JPMorgan", re.compile(r"\b(?:jpmorgan|jp\s+morgan|\bjpm\b)\b", re.IGNORECASE)),
    ("Citi", re.compile(r"\b(?:citigroup|citi)\b", re.IGNORECASE)),
)

_ASSET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("SPX Index", re.compile(r"\b(?:spx|s&p\s*500|s&p500|e-?mini|es1|us\s+equities)\b", re.IGNORECASE)),
    ("NDX Index", re.compile(r"\b(?:ndx|nasdaq\s*100|nasdaq|nq1)\b", re.IGNORECASE)),
    ("SX5E Index", re.compile(r"\b(?:sx5e|euro\s*stoxx\s*50|eurostoxx)\b", re.IGNORECASE)),
    ("HSI Index", re.compile(r"\b(?:hsi|hang\s+seng)\b", re.IGNORECASE)),
    ("NKY Index", re.compile(r"\b(?:nky|nikkei\s*225|nikkei)\b", re.IGNORECASE)),
    ("EURUSD Curncy", re.compile(r"\b(?:eurusd|eur/usd|eur-usd)\b", re.IGNORECASE)),
    ("USDJPY Curncy", re.compile(r"\b(?:usdjpy|usd/jpy|usd-jpy)\b", re.IGNORECASE)),
    ("GBPUSD Curncy", re.compile(r"\b(?:gbpusd|gbp/usd|gbp-usd)\b", re.IGNORECASE)),
    ("AUDUSD Curncy", re.compile(r"\b(?:audusd|aud/usd|aud-usd)\b", re.IGNORECASE)),
    ("USDCAD Curncy", re.compile(r"\b(?:usdcad|usd/cad|usd-cad)\b", re.IGNORECASE)),
    ("USDCNH Curncy", re.compile(r"\b(?:usdcnh|usd/cnh|usdcny|usd/cny)\b", re.IGNORECASE)),
    ("USGG2YR Index", re.compile(r"\b(?:usgg2yr|us\s*2y|2-?year\s+treasur|tu1)\b", re.IGNORECASE)),
    ("USGG10YR Index", re.compile(r"\b(?:usgg10yr|us\s*10y|ust\s*10y|10-?year\s+treasur|ty1)\b", re.IGNORECASE)),
    ("USGG30YR Index", re.compile(r"\b(?:usgg30yr|us\s*30y|30-?year\s+treasur)\b", re.IGNORECASE)),
    ("EUSA10 Curncy", re.compile(r"\b(?:eusa10|bunds?|german\s*10y)\b", re.IGNORECASE)),
    ("HYG US Equity", re.compile(r"\b(?:hyg|cdx\s*hy|us\s+high\s+yield)\b", re.IGNORECASE)),
    ("LQD US Equity", re.compile(r"\b(?:lqd|ig\s+credit|investment\s+grade)\b", re.IGNORECASE)),
    ("CL1 Comdty", re.compile(r"\b(?:wti|cl1|crude\s+oil)\b", re.IGNORECASE)),
    ("CO1 Comdty", re.compile(r"\b(?:brent|co1)\b", re.IGNORECASE)),
    ("GC1 Comdty", re.compile(r"\b(?:gold|xauusd|gc1)\b", re.IGNORECASE)),
    ("HG1 Comdty", re.compile(r"\b(?:copper|hg1)\b", re.IGNORECASE)),
    ("SI1 Comdty", re.compile(r"\b(?:silver|si1)\b", re.IGNORECASE)),
)

_PCTILE_RE = re.compile(
    r"(?:(\d{1,3}(?:\.\d+)?)\s*(?:st|nd|rd|th)?\s*(?:pctile|percentile)|percentile\s*[:=]?\s*(\d{1,3}(?:\.\d+)?))",
    re.IGNORECASE,
)
_FLIP_RE = re.compile(
    r"(?:flip|trigger|stop|reversal|unwind|pivot)\s*(?:level|price|trigger)?\s*(?:at|near|around|below|above|is|:|=)?\s*\$?([0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?)",
    re.IGNORECASE,
)
_EXPLICIT_SIG_RE = re.compile(r"\bsignal\s*[:=]?\s*([+-]?\d+(?:\.\d+)?)", re.IGNORECASE)
_SUPPORTED_SUFFIXES = frozenset({".txt", ".md", ".eml", ".pdf"})


def _slugify(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "_", str(value or "commentary").strip()).strip("_")[:64] or "commentary"


def _chunk_text(text: str, max_chars: int = 1200, overlap: int = 180) -> List[str]:
    clean = re.sub(r"\r\n?", "\n", (text or "").strip())
    if not clean:
        return []
    if len(clean) <= max_chars:
        return [clean]
    chunks: List[str] = []
    start = 0
    step = max(1, max_chars - overlap)
    while start < len(clean):
        end = min(len(clean), start + max_chars)
        if end < len(clean):
            split_at = clean.rfind("\n", start + max_chars // 2, end)
            if split_at == -1:
                split_at = clean.rfind(". ", start + max_chars // 2, end)
            if split_at > start:
                end = split_at + 1
        seg = clean[start:end].strip()
        if seg:
            chunks.append(seg)
        if end >= len(clean):
            break
        start = max(start + 1, end - overlap)
    return chunks


def _infer_stance_and_signal(clause: str) -> tuple[Optional[float], str]:
    m_exp = _EXPLICIT_SIG_RE.search(clause)
    if m_exp:
        try:
            val = max(-1.0, min(1.0, float(m_exp.group(1))))
            stance = "LONG" if val > 0.1 else ("SHORT" if val < -0.1 else "NEUTRAL")
            return val, stance
        except ValueError:
            pass

    low = clause.lower()
    if any(k in low for k in ("max long", "crowded long", "extreme long", "stretched long", "heavy long")):
        return 0.90, "CROWDED LONG"
    if any(k in low for k in ("max short", "crowded short", "extreme short", "stretched short", "heavy short")):
        return -0.90, "CROWDED SHORT"
    if any(k in low for k in ("modest long", "light long", "small long")):
        return 0.40, "MODEST LONG"
    if any(k in low for k in ("modest short", "light short", "small short")):
        return -0.40, "MODEST SHORT"
    if any(k in low for k in ("net long", "long ", "long,", "bullish", "overweight", "buyers")):
        return 0.70, "LONG"
    if any(k in low for k in ("net short", "short ", "short,", "bearish", "underweight", "sellers")):
        return -0.70, "SHORT"
    if any(k in low for k in ("neutral", "flat", "squared")):
        return 0.0, "NEUTRAL"
    return None, "MENTIONED"


def _parse_float(raw: str) -> Optional[float]:
    try:
        return float(str(raw).replace(",", "").strip())
    except ValueError:
        return None


class BloombergCommentaryCollector:
    """Ingests Bloomberg/dealer commentary into DuckDB VectorIndex & SidecarStore."""

    def __init__(
        self,
        inbox_dir: Path | str | None = None,
        research_inbox_dir: Path | str | None = None,
        data_root: Path | str | None = None,
        vector_index: Optional[VectorIndex] = None,
        sidecar_store: Optional[SidecarStore] = None,
    ) -> None:
        if data_root is not None:
            self.data_root = Path(data_root)
        else:
            try:
                from src.core.config import DATA_DIR
                self.data_root = DATA_DIR
            except Exception:
                self.data_root = Path("data")
        self.inbox_dir = Path(inbox_dir) if inbox_dir is not None else (self.data_root / "inbox" / "bloomberg")
        self.research_inbox_dir = (
            Path(research_inbox_dir) if research_inbox_dir is not None else (self.data_root / "inbox" / "research")
        )
        self.vector_index = vector_index or VectorIndex(db_path=self.data_root / "db" / "research_rag.duckdb")
        self.sidecar_store = sidecar_store or SidecarStore(processed_root=self.data_root / "processed")

    def _existing_hashes(self) -> Dict[str, str]:
        hashes: Dict[str, str] = {}
        for sidecar_file in self.sidecar_store.processed_root.glob("*/*_sidecar.json"):
            try:
                with open(sidecar_file, "r", encoding="utf-8") as f:
                    payload = json.load(f)
                meta = payload.get("metadata", {})
                h = meta.get("content_hash")
                if h:
                    hashes[str(h)] = str(meta.get("doc_id") or sidecar_file.stem)
            except Exception:
                continue
        return hashes

    @staticmethod
    def extract_dealer_cta_mentions(text: str) -> List[Dict[str, Any]]:
        """Deterministically parse dealer CTA positioning, crowding & flip levels from text."""
        if not text or not text.strip():
            return []
        sentences = [s.strip() for s in re.split(r"(?<=[.!?\n])\s+", text.strip()) if s.strip()]
        mentions: List[Dict[str, Any]] = []
        last_dealer: Optional[str] = None
        seen_keys: set[tuple[str, str]] = set()

        for sent in sentences:
            dealers = [name for name, pat in _DEALER_PATTERNS if pat.search(sent)]
            if dealers:
                last_dealer = dealers[0]
            assets = [sym for sym, pat in _ASSET_PATTERNS if pat.search(sent)]
            if not assets:
                continue
            active_dealer = dealers[0] if dealers else (last_dealer or "Market Desk")
            signal, stance = _infer_stance_and_signal(sent)
            # Only emit CTA mention if positioning/trigger context or an explicit dealer is present
            has_cta_ctx = bool(
                dealers
                or re.search(r"\b(?:cta|systematic|trend|positioning|flip|trigger|crowded|percentile)\b", sent, re.IGNORECASE)
            )
            if not has_cta_ctx or (signal is None and stance == "MENTIONED"):
                continue

            pctile: Optional[float] = None
            pm = _PCTILE_RE.search(sent)
            if pm:
                pctile = _parse_float(pm.group(1) or pm.group(2) or "")

            flip_level: Optional[float] = None
            fm = _FLIP_RE.search(sent)
            if fm:
                flip_level = _parse_float(fm.group(1))

            for sym in assets:
                key = (active_dealer, sym)
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                mentions.append({
                    "symbol": sym,
                    "dealer": active_dealer,
                    "signal": round(float(signal), 4) if signal is not None else None,
                    "stance": stance,
                    "percentile": pctile,
                    "flip_level": flip_level,
                    "evidence": sent[:240],
                })
        return mentions

    @staticmethod
    def _extract_tickers(text: str, extra_tickers: Sequence[str] = ()) -> List[str]:
        found = [sym for sym, pat in _ASSET_PATTERNS if pat.search(text or "")]
        for tk in extra_tickers:
            s = str(tk or "").strip()
            if s and s not in found:
                found.append(s)
        return found

    def ingest_text_commentary(
        self,
        title: str,
        body: str,
        *,
        source: str = "Bloomberg Commentary",
        pub_date: Optional[str] = None,
        region: str = "Global",
        topic: str = "Macro & Markets",
        author: str = "Bloomberg Desk",
        tickers: Sequence[str] = (),
        metadata_extra: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Chunk, deduplicate by SHA-256, index into DuckDB & persist sidecar JSON."""
        clean_title = str(title or "Market Commentary").strip()
        clean_body = str(body or "").strip()
        if not clean_body:
            return {"status": "empty", "data_status": DataStatus.UNAVAILABLE, "chunks_indexed": 0}

        content_hash = hashlib.sha256(clean_body.encode("utf-8")).hexdigest()
        existing = self._existing_hashes()
        if content_hash in existing:
            return {
                "status": "skipped_duplicate",
                "data_status": DataStatus.VALID,
                "doc_id": existing[content_hash],
                "content_hash": content_hash,
                "chunks_indexed": 0,
                "dealer_cta_mentions": [],
            }

        pub_str = str(pub_date or date.today().isoformat())
        doc_key = f"{_slugify(clean_title)}_{content_hash[:10]}"
        doc_id = f"bbg_{doc_key}"
        full_text = f"{clean_title}\n\n{clean_body}" if clean_title not in clean_body[:200] else clean_body

        found_tickers = self._extract_tickers(full_text, tickers)
        cta_mentions = self.extract_dealer_cta_mentions(full_text)
        chunks_text = _chunk_text(full_text)

        meta_dict: Dict[str, Any] = {
            "doc_id": doc_id,
            "doc_name": clean_title,
            "source": source,
            "publication_date": pub_str,
            "region": region,
            "topic": topic,
            "authors": author,
            "content_hash": content_hash,
            "tickers": found_tickers,
        }
        if metadata_extra:
            meta_dict.update(metadata_extra)

        indexed_chunks: List[IndexedChunk] = []
        sidecar_chunks: List[Dict[str, Any]] = []
        for idx, seg in enumerate(chunks_text):
            cid = f"{doc_id}_c{idx:03d}"
            c_meta = {"chunk_index": idx, "doc_name": clean_title, "tickers": found_tickers, "content_hash": content_hash}
            indexed_chunks.append(
                IndexedChunk(
                    chunk_id=cid,
                    doc_id=doc_id,
                    source=source,
                    publication_date=pub_str,
                    region=region,
                    topic=topic,
                    content=seg,
                    author=author,
                    metadata_json=json.dumps(c_meta),
                )
            )
            sidecar_chunks.append({"chunk_id": cid, "doc_id": doc_id, "content": seg, "metadata": c_meta})

        self.vector_index.insert_chunks(indexed_chunks)
        sidecar_payload = {
            "metadata": meta_dict,
            "dealer_cta_mentions": cta_mentions,
            "extraction": {"dealer_cta_mentions": cta_mentions, "tickers": found_tickers},
            "charts": [],
            "chunks": sidecar_chunks,
        }
        sidecar_path = self.sidecar_store.save_sidecar(doc_key, sidecar_payload)
        return {
            "status": "ingested",
            "data_status": DataStatus.VALID,
            "doc_id": doc_id,
            "doc_name": clean_title,
            "source": source,
            "content_hash": content_hash,
            "chunks_indexed": len(indexed_chunks),
            "tickers": found_tickers,
            "dealer_cta_mentions": cta_mentions,
            "sidecar_path": sidecar_path,
        }

    @staticmethod
    def _parse_eml_file(path: Path) -> tuple[str, str, Optional[str], str]:
        raw_bytes = path.read_bytes()
        msg = Parser(policy=policy.default).parsestr(raw_bytes.decode("utf-8", errors="replace"))
        title = str(msg.get("Subject") or path.stem).strip()
        author = str(msg.get("From") or "Bloomberg Desk").strip()
        pub_date: Optional[str] = None
        if msg.get("Date"):
            try:
                from email.utils import parsedate_to_datetime
                pub_date = parsedate_to_datetime(str(msg["Date"])).date().isoformat()
            except Exception:
                pub_date = None
        body = ""
        if msg.is_multipart():
            parts = [
                part.get_content()
                for part in msg.walk()
                if part.get_content_type() == "text/plain"
            ]
            body = "\n".join(str(p) for p in parts if p)
        else:
            body = str(msg.get_content() or "")
        return title, body, pub_date, author

    def scan_inbox(self) -> Dict[str, Any]:
        """Idempotently scan ``inbox_dir`` & ``research_inbox_dir`` for .txt/.md/.eml/.pdf files."""
        self.inbox_dir.mkdir(parents=True, exist_ok=True)
        self.research_inbox_dir.mkdir(parents=True, exist_ok=True)

        scanned = 0
        ingested = 0
        skipped_duplicate = 0
        errors: List[str] = []
        items: List[Dict[str, Any]] = []
        existing_hashes = self._existing_hashes()

        files: List[tuple[Path, str]] = []
        for root_dir, default_src in ((self.inbox_dir, "Bloomberg Commentary"), (self.research_inbox_dir, "Dealer Research")):
            for fp in sorted(root_dir.glob("*")):
                if fp.is_file() and fp.suffix.lower() in _SUPPORTED_SUFFIXES:
                    files.append((fp, default_src))

        for fp, default_src in files:
            scanned += 1
            ext = fp.suffix.lower()
            try:
                if ext == ".pdf":
                    pdf_hash = hashlib.sha256(fp.read_bytes()).hexdigest()
                    if pdf_hash in existing_hashes:
                        skipped_duplicate += 1
                        items.append({"file": str(fp), "status": "skipped_duplicate", "doc_id": existing_hashes[pdf_hash]})
                        continue
                    from src.rag.pipeline import RAGPipeline
                    pipe = RAGPipeline(data_root=self.data_root)
                    pipe.vector_index = self.vector_index
                    pipe.sidecar_store = self.sidecar_store
                    res = pipe.ingest_pdf(fp, source_override=default_src)
                    ingested += 1
                    items.append({"file": str(fp), "status": "ingested", **res})
                    continue

                if ext == ".eml":
                    title, body, pub_date, author = self._parse_eml_file(fp)
                else:
                    raw_text = fp.read_text(encoding="utf-8", errors="replace").strip()
                    first_line = raw_text.splitlines()[0] if raw_text else ""
                    title = first_line.lstrip("# ").strip() if first_line.startswith("#") else fp.stem.replace("_", " ")
                    body = raw_text
                    pub_date = datetime.fromtimestamp(fp.stat().st_mtime).date().isoformat()
                    author = default_src

                res = self.ingest_text_commentary(
                    title=title,
                    body=body,
                    source=default_src,
                    pub_date=pub_date,
                    author=author,
                    metadata_extra={"inbox_file": str(fp)},
                )
                if res.get("status") == "skipped_duplicate":
                    skipped_duplicate += 1
                elif res.get("status") == "ingested":
                    ingested += 1
                items.append({"file": str(fp), **res})
            except Exception as exc:
                logger.warning("Inbox ingestion failed for %s: %s", fp, exc)
                errors.append(f"{fp.name}: {exc}")

        return {
            "scanned": scanned,
            "ingested": ingested,
            "skipped_duplicate": skipped_duplicate,
            "errors": errors,
            "items": items,
        }

    def capture_bql_market_brief(
        self,
        symbols: Sequence[str] = ("SPX Index", "DXY Curncy", "EURUSD Curncy", "USDJPY Curncy", "USGG10YR Index", "GC1 Comdty", "CL1 Comdty"),
    ) -> Dict[str, Any]:
        """Capture factual Bloomberg market snapshot via ``//blp/refdata`` when terminal is online."""
        from src.data.fx_vol_cuts import is_bloomberg_online

        if not is_bloomberg_online():
            return {
                "status": DataStatus.UNAVAILABLE.value,
                "data_status": DataStatus.UNAVAILABLE,
                "reason": "Bloomberg Terminal (:8194) is offline; cannot capture market brief.",
            }

        try:
            import blpapi
            opts = blpapi.SessionOptions()
            opts.setServerHost("127.0.0.1")
            opts.setServerPort(8194)
            session = blpapi.Session(opts)
            if not session.start():
                raise RuntimeError("Failed to start blpapi Session")
            try:
                if not session.openService("//blp/refdata"):
                    raise RuntimeError("Failed to open //blp/refdata")
                svc = session.getService("//blp/refdata")
                req = svc.createRequest("ReferenceDataRequest")
                for sym in symbols:
                    req.getElement("securities").appendValue(str(sym))
                for fld in ("PX_LAST", "CHG_PCT_1D", "CHG_PCT_5D"):
                    req.getElement("fields").appendValue(fld)
                session.sendRequest(req)
                lines: List[str] = []
                deadline_loops = 0
                while deadline_loops < 40:
                    deadline_loops += 1
                    ev = session.nextEvent(250)
                    for msg in ev:
                        if msg.hasElement("securityData"):
                            sec_arr = msg.getElement("securityData")
                            for i in range(sec_arr.numValues()):
                                sec = sec_arr.getValueAsElement(i)
                                sym = sec.getElementAsString("security")
                                fd = sec.getElement("fieldData")
                                px = fd.getElementAsFloat("PX_LAST") if fd.hasElement("PX_LAST") else None
                                c1 = fd.getElementAsFloat("CHG_PCT_1D") if fd.hasElement("CHG_PCT_1D") else None
                                c5 = fd.getElementAsFloat("CHG_PCT_5D") if fd.hasElement("CHG_PCT_5D") else None
                                if px is not None:
                                    c1s = f"{c1:+.2f}%" if c1 is not None else "n/a"
                                    c5s = f"{c5:+.2f}%" if c5 is not None else "n/a"
                                    lines.append(f"- {sym}: Last={px:.4f} | 1D={c1s} | 5D={c5s}")
                    if ev.eventType() == blpapi.Event.RESPONSE:
                        break
            finally:
                session.stop()
        except Exception as exc:
            return {
                "status": DataStatus.UNAVAILABLE.value,
                "data_status": DataStatus.UNAVAILABLE,
                "reason": f"Bloomberg refdata snapshot failed: {exc}",
            }

        if not lines:
            return {
                "status": DataStatus.UNAVAILABLE.value,
                "data_status": DataStatus.UNAVAILABLE,
                "reason": "Bloomberg returned zero security quotes.",
            }
        today_str = date.today().isoformat()
        body = f"Bloomberg Cross-Asset Snapshot ({today_str})\n\n" + "\n".join(lines)
        return self.ingest_text_commentary(
            title=f"Bloomberg Cross-Asset Snapshot {today_str}",
            body=body,
            source="Bloomberg Terminal Snapshot",
            pub_date=today_str,
            topic="Cross-Asset Market Monitor",
            tickers=list(symbols),
        )


__all__ = ["BloombergCommentaryCollector"]
