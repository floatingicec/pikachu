# -*- coding: utf-8 -*-
"""Google Trends macro-sentiment collector with strict Zero-Mock LKG parquet cache."""
from __future__ import annotations

from datetime import date
import importlib.util
import logging
from pathlib import Path
import re
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from src.data.access.types import DataStatus
from src.rag.ingestion.collectors.bloomberg_commentary import BloombergCommentaryCollector
from src.rag.retrieval.vector_store import VectorIndex
from src.rag.synthesis.sidecar_store import SidecarStore

logger = logging.getLogger(__name__)

DEFAULT_MACRO_BASKETS: Dict[str, List[str]] = {
    "US_RECESSION": ["recession", "unemployment benefits", "layoffs", "job cuts", "bankruptcy"],
    "INFLATION_PRICES": ["inflation", "cpi", "gas prices", "grocery prices", "cost of living"],
    "FED_RATES": ["federal reserve", "interest rates", "rate cut", "treasury yield", "mortgage rates"],
    "FX_CARRY_JPY": ["usd jpy", "carry trade", "bank of japan", "yen", "eur usd"],
    "CHINA_STIMULUS": ["china stimulus", "pboc", "china economy", "yuan", "china property"],
    "TARIFFS_TRADE": ["tariffs", "trade war", "import tariff", "supply chain", "export controls"],
    "GOLD_SAFE_HAVEN": ["buy gold", "gold price", "safe haven", "bitcoin price", "market crash"],
}


def _clean_col_name(raw: str) -> str:
    col = str(raw).split(":")[0].strip().lower()
    return re.sub(r"[^a-z0-9]+", "_", col).strip("_") or "series"


def _normalize_gt_df(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()
    out = df.copy()
    if not isinstance(out.index, pd.DatetimeIndex):
        date_col = out.columns[0]
        out.index = pd.to_datetime(out[date_col], errors="coerce")
        out = out.drop(columns=[date_col])
    if out.index.tz is not None:
        out.index = out.index.tz_convert(None)
    out.index = out.index.normalize()
    out.index.name = "date"
    out = out[out.index.notna()]
    num_cols: List[str] = []
    for c in list(out.columns):
        if str(c).lower() == "ispartial":
            out = out.drop(columns=[c])
            continue
        cleaned = out[c].replace({"<1": "0.5", "< 1": "0.5"})
        out[c] = pd.to_numeric(cleaned, errors="coerce")
        if out[c].notna().any():
            num_cols.append(c)
    if not num_cols:
        return pd.DataFrame()
    out = out[num_cols].sort_index()
    out = out[~out.index.duplicated(keep="last")]
    kw_cols = [c for c in num_cols if c != "composite"]
    if kw_cols and "composite" not in out.columns:
        out["composite"] = out[kw_cols].mean(axis=1, skipna=True)
    return out.astype(float)


class GoogleTrendsCollector:
    """Collects, imports, caches, and narrates Google Trends macro search-interest baskets."""

    def __init__(
        self,
        cache_dir: Path | str | None = None,
        inbox_dir: Path | str | None = None,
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
        self.cache_dir = Path(cache_dir) if cache_dir is not None else (self.data_root / "cache" / "google_trends")
        self.inbox_dir = Path(inbox_dir) if inbox_dir is not None else (self.data_root / "inbox" / "google_trends")
        self.vector_index = vector_index
        self.sidecar_store = sidecar_store

    def import_csv_export(self, csv_path: Path | str, basket_name: str) -> pd.DataFrame:
        """Parse a downloaded Google Trends CSV export and save canonical LKG parquet."""
        src = Path(csv_path)
        if not src.exists():
            raise FileNotFoundError(f"Google Trends CSV not found: {src}")

        lines = src.read_text(encoding="utf-8-sig", errors="replace").splitlines()
        header_idx = 0
        for i, line in enumerate(lines[:10]):
            low = line.strip().lower()
            if low.startswith("week,") or low.startswith("date,") or low.startswith("month,"):
                header_idx = i
                break

        raw_df = pd.read_csv(src, skiprows=header_idx)
        raw_df.columns = [
            raw_df.columns[0] if idx == 0 else _clean_col_name(col)
            for idx, col in enumerate(raw_df.columns)
        ]
        norm = _normalize_gt_df(raw_df)
        if norm.empty:
            return norm
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        out_path = self.cache_dir / f"{basket_name.upper()}.parquet"
        norm.to_parquet(out_path)
        return norm

    def _check_inbox_csv(self, basket_name: str) -> Optional[pd.DataFrame]:
        if not self.inbox_dir.exists():
            return None
        for cand in (
            self.inbox_dir / f"{basket_name}.csv",
            self.inbox_dir / f"{basket_name.upper()}.csv",
            self.inbox_dir / f"{basket_name.lower()}.csv",
        ):
            if cand.exists():
                return self.import_csv_export(cand, basket_name.upper())
        return None

    def fetch_basket(
        self,
        basket_name: str,
        *,
        timeframe: str = "today 5-y",
        geo: str = "",
        allow_network: bool = True,
    ) -> Dict[str, Any]:
        """Fetch live via ``pytrends`` when available, or fall back cleanly to CSV/LKG cache (Zero-Mock)."""
        bname = basket_name.upper()
        keywords = DEFAULT_MACRO_BASKETS.get(bname)
        if not keywords:
            return {
                "status": DataStatus.UNAVAILABLE.value,
                "data_status": DataStatus.UNAVAILABLE,
                "basket_name": bname,
                "rows": 0,
                "columns": [],
                "parquet_path": None,
                "df": pd.DataFrame(),
                "reason": f"Unknown basket_name: {basket_name!r}",
            }

        cache_fp = self.cache_dir / f"{bname}.parquet"
        net_err: Optional[str] = None

        if allow_network and importlib.util.find_spec("pytrends") is not None:
            try:
                from pytrends.request import TrendReq

                pt = TrendReq(hl="en-US", tz=0, timeout=(5, 10), retries=1, backoff_factor=0.5)
                pt.build_payload(keywords[:5], cat=0, timeframe=timeframe, geo=geo, gprop="")
                raw = pt.interest_over_time()
                raw.columns = [_clean_col_name(c) if c != "isPartial" else c for c in raw.columns]
                norm = _normalize_gt_df(raw)
                if not norm.empty:
                    self.cache_dir.mkdir(parents=True, exist_ok=True)
                    norm.to_parquet(cache_fp)
                    return {
                        "status": DataStatus.VALID.value,
                        "data_status": DataStatus.VALID,
                        "source": "pytrends",
                        "basket_name": bname,
                        "rows": int(len(norm)),
                        "columns": list(norm.columns),
                        "parquet_path": str(cache_fp),
                        "df": norm,
                    }
            except Exception as exc:
                net_err = str(exc)
                logger.warning("pytrends fetch failed for %s: %s", bname, exc)
        elif allow_network:
            net_err = "pytrends package not installed"

        csv_df = self._check_inbox_csv(bname)
        if csv_df is not None and not csv_df.empty:
            return {
                "status": DataStatus.VALID.value,
                "data_status": DataStatus.VALID,
                "source": "csv_inbox",
                "basket_name": bname,
                "rows": int(len(csv_df)),
                "columns": list(csv_df.columns),
                "parquet_path": str(cache_fp),
                "df": csv_df,
            }

        if cache_fp.exists():
            cached_df = self.load_cached_series(bname)
            if not cached_df.empty:
                st = DataStatus.DEGRADED if allow_network else DataStatus.VALID
                return {
                    "status": st.value,
                    "data_status": st,
                    "source": "lkg_parquet",
                    "basket_name": bname,
                    "rows": int(len(cached_df)),
                    "columns": list(cached_df.columns),
                    "parquet_path": str(cache_fp),
                    "df": cached_df,
                    "reason": net_err,
                }

        return {
            "status": DataStatus.UNAVAILABLE.value,
            "data_status": DataStatus.UNAVAILABLE,
            "basket_name": bname,
            "rows": 0,
            "columns": [],
            "parquet_path": None,
            "df": pd.DataFrame(),
            "reason": net_err or "No cached Google Trends parquet or inbox CSV found; network fetch disabled/unavailable.",
        }

    def load_cached_series(self, basket_name: Optional[str] = None) -> pd.DataFrame:
        """Read-only loader returning cached weekly Google Trends basket & keyword series."""
        if not self.cache_dir.exists():
            return pd.DataFrame()
        if basket_name is not None:
            fp = self.cache_dir / f"{basket_name.upper()}.parquet"
            if not fp.exists():
                return pd.DataFrame()
            try:
                return _normalize_gt_df(pd.read_parquet(fp))
            except Exception:
                return pd.DataFrame()

        frames: List[pd.DataFrame] = []
        for fp in sorted(self.cache_dir.glob("*.parquet")):
            try:
                sub = _normalize_gt_df(pd.read_parquet(fp))
            except Exception:
                continue
            if sub.empty:
                continue
            bname = fp.stem.upper()
            sub.columns = [f"{bname}__{c}" for c in sub.columns]
            frames.append(sub)
        return pd.concat(frames, axis=1).sort_index() if frames else pd.DataFrame()

    @staticmethod
    def compute_trend_surges(df: pd.DataFrame, window: int = 52) -> pd.DataFrame:
        """Compute trailing 52-week search-interest z-scores and week-over-week momentum."""
        if df is None or df.empty:
            return pd.DataFrame(columns=["series", "latest_level", "wow_chg", "z_score_52w", "percentile_52w", "latest_date"])
        rows: List[Dict[str, Any]] = []
        w = max(8, int(window))
        min_p = max(4, min(12, w // 3))
        for col in df.select_dtypes(include=[np.number]).columns:
            ser = pd.to_numeric(df[col], errors="coerce").dropna().sort_index()
            if len(ser) < min_p:
                continue
            roll_mean = ser.rolling(w, min_periods=min_p).mean()
            roll_std = ser.rolling(w, min_periods=min_p).std(ddof=0).replace(0.0, np.nan)
            z_ser = (ser - roll_mean) / roll_std
            latest_val = float(ser.iloc[-1])
            prev_val = float(ser.iloc[-2]) if len(ser) >= 2 else latest_val
            latest_z = float(z_ser.iloc[-1]) if np.isfinite(z_ser.iloc[-1]) else 0.0
            tail = ser.iloc[-w:]
            pctile = float((tail <= latest_val).mean() * 100.0)
            rows.append({
                "series": str(col),
                "latest_level": round(latest_val, 3),
                "wow_chg": round(latest_val - prev_val, 3),
                "z_score_52w": round(latest_z, 3),
                "percentile_52w": round(pctile, 1),
                "latest_date": ser.index[-1].strftime("%Y-%m-%d"),
            })
        out = pd.DataFrame(rows)
        return out.sort_values("z_score_52w", ascending=False).reset_index(drop=True) if not out.empty else out

    def publish_trend_narratives_to_rag(self) -> Dict[str, Any]:
        """Publish concise factual weekly surge summaries for cached baskets into RAG."""
        if not self.cache_dir.exists():
            return {"baskets": 0, "ingested": 0, "skipped_duplicate": 0, "items": []}
        parquets = sorted(self.cache_dir.glob("*.parquet"))
        if not parquets:
            return {"baskets": 0, "ingested": 0, "skipped_duplicate": 0, "items": []}

        collector = BloombergCommentaryCollector(
            data_root=self.data_root,
            vector_index=self.vector_index,
            sidecar_store=self.sidecar_store,
        )
        ingested = 0
        skipped = 0
        items: List[Dict[str, Any]] = []
        for fp in parquets:
            bname = fp.stem.upper()
            df = self.load_cached_series(bname)
            if df.empty:
                continue
            surges = self.compute_trend_surges(df, window=52)
            if surges.empty:
                continue
            as_of = str(surges["latest_date"].iloc[0])
            comp_row = surges[surges["series"] == "composite"]
            comp_str = ""
            if not comp_row.empty:
                r = comp_row.iloc[0]
                comp_str = f"Basket Composite={r['latest_level']:.1f} (52W Z={r['z_score_52w']:+.2f}, WoW={r['wow_chg']:+.1f}, {r['percentile_52w']:.0f}th pctile)."
            lines = [
                f"- {row['series']}: level={row['latest_level']:.1f}, 52W_Z={row['z_score_52w']:+.2f}, WoW={row['wow_chg']:+.1f}, pctile={row['percentile_52w']:.0f}%"
                for _, row in surges.iterrows()
            ]
            body = (
                f"Google Trends Macro Search Interest Update — {bname} (as of {as_of})\n"
                f"{comp_str}\n\n" + "\n".join(lines)
            )
            res = collector.ingest_text_commentary(
                title=f"Google Trends Weekly Surge — {bname} ({as_of})",
                body=body,
                source="Google Trends Monitor",
                pub_date=as_of or date.today().isoformat(),
                topic=f"Sentiment / {bname}",
                author="Google Trends Collector",
            )
            if res.get("status") == "ingested":
                ingested += 1
            elif res.get("status") == "skipped_duplicate":
                skipped += 1
            items.append({"basket": bname, **res})
        return {"baskets": len(parquets), "ingested": ingested, "skipped_duplicate": skipped, "items": items}


__all__ = ["DEFAULT_MACRO_BASKETS", "GoogleTrendsCollector"]
