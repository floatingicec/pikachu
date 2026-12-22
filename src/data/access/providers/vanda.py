"""
Vanda Analytics Structured Data Adapter (Lane 1).
Pulls live structured JSON directly from Vanda's positioning & chart-library endpoints
(zero PDF/OCR round-trips), persists typed tables to DuckDB + Parquet for quant engines,
dashboards, and AI Copilot queries, and emits a compact daily Positioning Snapshot
Markdown brief (~350-450 tokens) for narrative RAG retrieval.
"""
from __future__ import annotations

from datetime import datetime, timezone
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import duckdb
import pandas as pd

logger = logging.getLogger(__name__)

_VANDA_API_BASE = "https://api.vanda-analytics.com"
_VANDA_LAUNCHPAD_URL = "https://www.vanda-analytics.com/launchpad"
_VANDA_TOKEN_PATH = "/auth/access-token"


def _default_data_dir() -> Path:
    try:
        from src.core.config import DATA_DIR
        return Path(DATA_DIR)
    except Exception:
        return Path("data")


def _get_vanda_api_key() -> str:
    env_val = (os.environ.get("VANDA_API_KEY") or "").strip()
    if env_val:
        return env_val
    try:
        from src.core.settings import settings
        return (getattr(settings, "VANDA_API_KEY", "") or "").strip()
    except Exception:
        return ""


class VandaStructuredAdapter:
    """
    Structured adapter for Vanda Analytics dashboards, positioning heatmaps, and chart library.

    Supports:
      - In-browser authenticated fetches via an active Launchpad Playwright `page`
      - Direct `x-api-key` REST calls when Vanda API entitlements are active on `VANDA_API_KEY`
      - Standalone `sync_all()` using saved `config/browser_state/vanda_auth.json`
    """

    def __init__(
        self,
        data_dir: Optional[Path] = None,
        db_path: Optional[Path] = None,
        parquet_dir: Optional[Path] = None,
    ):
        root = Path(data_dir) if data_dir else _default_data_dir()
        self.db_path = Path(db_path) if db_path else (root / "db" / "vanda_analytics.duckdb")
        self.parquet_dir = Path(parquet_dir) if parquet_dir else (root / "parquet")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.parquet_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _fetch_api_key_json(url: str) -> Optional[Any]:
        api_key = _get_vanda_api_key()
        if not api_key:
            return None
        try:
            import requests
            try:
                import certifi
                verify_ca: Any = certifi.where()
            except Exception:
                verify_ca = True
            resp = requests.get(
                url,
                headers={"x-api-key": api_key, "Accept": "application/json"},
                timeout=20,
                verify=verify_ca,
            )
            if resp.status_code == 200:
                return resp.json()
        except Exception:
            pass
        return None

    @staticmethod
    def _fetch_browser_json(page: Any, url: str) -> Optional[Any]:
        if page is None or not hasattr(page, "evaluate"):
            return None
        try:
            res = page.evaluate(
                """async ([tokenPath, apiUrl]) => {
                    try {
                        const tr = await fetch(tokenPath, {credentials: 'include'});
                        if (!tr.ok) return {ok: false, status: tr.status};
                        const tj = await tr.json();
                        const tok = (tj && (tj.token || tj.accessToken || tj.access_token)) || '';
                        if (!tok) return {ok: false, status: 401};
                        const r = await fetch(apiUrl, {
                            credentials: 'omit',
                            headers: {
                                'Authorization': 'Bearer ' + tok,
                                'Accept': 'application/json',
                                'x-client-type': 'web',
                            },
                        });
                        if (!r.ok) return {ok: false, status: r.status};
                        return {ok: true, data: await r.json()};
                    } catch (e) {
                        return {ok: false, error: String(e)};
                    }
                }""",
                [_VANDA_TOKEN_PATH, url],
            )
            if isinstance(res, dict) and res.get("ok"):
                return res.get("data")
        except Exception as exc:
            logger.debug("[vanda_adapter] browser fetch failed for %s: %s", url, exc)
        return None

    def _fetch_json(self, url: str, page: Optional[Any] = None) -> Optional[Any]:
        data = self._fetch_api_key_json(url)
        if data is not None:
            return data
        return self._fetch_browser_json(page, url)

    def fetch_positioning_series_ids(self, page: Optional[Any] = None) -> List[str]:
        """Discovers Vanda's combined cross-asset positioning series IDs (from catalog API or localStorage)."""
        series_ids: List[str] = []
        seen: set[str] = set()

        # 1. Try localStorage combined_positioning catalog (instant, already populated on Launchpad)
        if page is not None and hasattr(page, "evaluate"):
            try:
                ls_labels = page.evaluate(
                    """() => {
                        for (const k of Object.keys(localStorage || {})) {
                            if (k.includes('positioning:catalog:combined_positioning')) {
                                try {
                                    const obj = JSON.parse(localStorage.getItem(k) || '{}');
                                    const arr = Array.isArray(obj.value) ? obj.value : [];
                                    return arr.map(x => (x && x.identity && (x.identity.legacy_series_id || x.identity.series_label)) || '').filter(Boolean);
                                } catch (e) {}
                            }
                        }
                        return [];
                    }"""
                )
                if isinstance(ls_labels, list):
                    for s in ls_labels:
                        s_clean = str(s).strip()
                        if s_clean and s_clean not in seen:
                            seen.add(s_clean)
                            series_ids.append(s_clean)
            except Exception:
                pass

        if series_ids:
            return series_ids

        # 2. Fallback: query `/positioning/catalog` directly and select combined positioning indicators
        url = f"{_VANDA_API_BASE}/positioning/catalog?records_per_page=500&page_number=1"
        payload = self._fetch_json(url, page=page)
        rows = payload.get("data") if isinstance(payload, dict) else payload
        if isinstance(rows, list):
            for entry in rows:
                ident = entry.get("identity") if isinstance(entry, dict) else None
                if not isinstance(ident, dict):
                    continue
                lbl = str(ident.get("legacy_series_id") or ident.get("series_label") or "").strip()
                model_id = str(ident.get("model_id") or "").upper()
                if not lbl or lbl in seen:
                    continue
                if "COMB" in lbl.upper() or "COMB" in model_id:
                    seen.add(lbl)
                    series_ids.append(lbl)
        return series_ids

    def fetch_positioning_latest(
        self,
        page: Optional[Any] = None,
        series_ids: Optional[List[str]] = None,
    ) -> pd.DataFrame:
        """Fetches latest live cross-asset positioning z-scores & crowding signals as a typed DataFrame."""
        sids = series_ids or self.fetch_positioning_series_ids(page=page)
        if not sids:
            return pd.DataFrame()

        captured_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        records: List[Dict[str, Any]] = []
        # Batch up to 120 series_ids per URL to stay well under URL length limits
        batch_size = 120
        for start in range(0, len(sids), batch_size):
            batch = sids[start : start + batch_size]
            url = f"{_VANDA_API_BASE}/positioning/latest?series_ids={','.join(batch)}"
            payload = self._fetch_json(url, page=page)
            items = payload.get("data") if isinstance(payload, dict) else payload
            if not isinstance(items, list):
                continue
            for it in items:
                if not isinstance(it, dict):
                    continue
                val = it.get("value")
                try:
                    zscore = float(val) if val is not None else None
                except (TypeError, ValueError):
                    zscore = None
                if zscore is None:
                    continue
                ts = str(it.get("ts") or "").strip()
                as_of_date = ts[:10] if len(ts) >= 10 else datetime.now(timezone.utc).strftime("%Y-%m-%d")
                records.append({
                    "series_id": str(it.get("series_id") or ""),
                    "series_label": str(it.get("series_label") or it.get("legacy_series_id") or ""),
                    "name": str(it.get("name") or it.get("series_label") or ""),
                    "asset_type": str(it.get("asset_type") or "UNKNOWN"),
                    "ts": ts,
                    "as_of_date": as_of_date,
                    "zscore": round(zscore, 4),
                    "unit": str(it.get("unit") or "zscore"),
                    "signal": str(it.get("signal") or ""),
                    "direction": "LONG" if zscore > 0 else ("SHORT" if zscore < 0 else "FLAT"),
                    "captured_at": captured_at,
                })

        if not records:
            return pd.DataFrame()
        df = pd.DataFrame(records).drop_duplicates(subset=["series_label"], keep="first")
        df = df.sort_values("zscore", ascending=False).reset_index(drop=True)
        return df

    def fetch_chart_catalog(self, page: Optional[Any] = None, limit: int = 50) -> pd.DataFrame:
        """Fetches latest published Vanda Chart Library items as a structured DataFrame."""
        url = f"{_VANDA_API_BASE}/chart-library/charts?sort=updated_at&order=desc&page=1&size={max(1, min(int(limit), 100))}&status=published"
        payload = self._fetch_json(url, page=page)
        items = payload.get("items") if isinstance(payload, dict) else payload
        if not isinstance(items, list) or not items:
            return pd.DataFrame()

        captured_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        rows: List[Dict[str, Any]] = []
        for it in items:
            if not isinstance(it, dict):
                continue
            rows.append({
                "chart_id": str(it.get("chart_id") or ""),
                "title": str(it.get("title") or "").strip(),
                "subtitle": str(it.get("subtitle") or "").strip(),
                "chart_type": str(it.get("chart_type") or ""),
                "data_mode": str(it.get("data_mode") or ""),
                "thumbnail_url": str(it.get("thumbnail_url") or ""),
                "updated_at": str(it.get("updated_at") or it.get("created_at") or ""),
                "captured_at": captured_at,
            })
        return pd.DataFrame(rows)

    def save_snapshots(
        self,
        positioning_df: pd.DataFrame,
        charts_df: Optional[pd.DataFrame] = None,
    ) -> Dict[str, Any]:
        """Persists structured positioning & chart snapshots to DuckDB + Parquet."""
        saved_info: Dict[str, Any] = {
            "positioning_rows": 0,
            "chart_rows": 0,
            "db_path": str(self.db_path),
            "parquet_paths": [],
        }
        try:
            con = duckdb.connect(str(self.db_path))
            try:
                if positioning_df is not None and not positioning_df.empty:
                    con.register("vanda_pos_df", positioning_df)
                    con.execute("CREATE OR REPLACE TABLE vanda_positioning_latest AS SELECT * FROM vanda_pos_df")
                    con.execute(
                        "CREATE TABLE IF NOT EXISTS vanda_positioning_history AS "
                        "SELECT * FROM vanda_pos_df WHERE 1=0"
                    )
                    con.execute(
                        "DELETE FROM vanda_positioning_history "
                        "WHERE (as_of_date, series_label) IN (SELECT as_of_date, series_label FROM vanda_pos_df)"
                    )
                    con.execute("INSERT INTO vanda_positioning_history SELECT * FROM vanda_pos_df")
                    con.unregister("vanda_pos_df")

                    pq_pos = self.parquet_dir / "vanda_positioning_latest.parquet"
                    positioning_df.to_parquet(pq_pos, index=False)
                    saved_info["positioning_rows"] = len(positioning_df)
                    saved_info["parquet_paths"].append(str(pq_pos))

                if charts_df is not None and not charts_df.empty:
                    con.register("vanda_charts_df", charts_df)
                    con.execute("CREATE OR REPLACE TABLE vanda_chart_catalog AS SELECT * FROM vanda_charts_df")
                    con.unregister("vanda_charts_df")

                    pq_charts = self.parquet_dir / "vanda_chart_catalog.parquet"
                    charts_df.to_parquet(pq_charts, index=False)
                    saved_info["chart_rows"] = len(charts_df)
                    saved_info["parquet_paths"].append(str(pq_charts))
            finally:
                con.close()
        except Exception as exc:
            logger.warning("[vanda_adapter] Failed persisting structured snapshots: %s", exc)
            saved_info["error"] = str(exc)
        return saved_info

    @staticmethod
    def build_positioning_snapshot_markdown(
        positioning_df: pd.DataFrame,
        charts_df: Optional[pd.DataFrame] = None,
    ) -> Tuple[str, str]:
        """
        Synthesizes a token-efficient (~350-450 token) Daily Vanda Positioning Snapshot Markdown brief
        for narrative RAG retrieval. Returns `(as_of_date, markdown_text)`.
        """
        if positioning_df is None or positioning_df.empty:
            return datetime.now(timezone.utc).strftime("%Y-%m-%d"), ""

        as_of = str(positioning_df["as_of_date"].max() or datetime.now(timezone.utc).strftime("%Y-%m-%d"))
        total_n = len(positioning_df)
        n_long = int((positioning_df["zscore"] > 0).sum())
        n_short = int((positioning_df["zscore"] < 0).sum())
        n_crowded_long = int((positioning_df["signal"] == "crowded_long").sum())
        n_crowded_short = int((positioning_df["signal"] == "crowded_short").sum())

        lines = [
            f"# Vanda Cross-Asset Positioning Snapshot ({as_of})",
            f"**Publisher:** Vanda Research | **Date:** {as_of} | **Topic:** Positioning & Sentiment",
            f"**Breadth:** {total_n} indicators ({n_long} Long / {n_short} Short; {n_crowded_long} Crowded Long, {n_crowded_short} Crowded Short)",
            "",
            "## Asset-Class Positioning Summary (Mean Z-Score)",
            "| Asset Class | Count | Mean Z-Score | Max Long | Max Short |",
            "|---|---:|---:|---|---|",
        ]
        for asset_type, grp in positioning_df.groupby("asset_type"):
            top_row = grp.loc[grp["zscore"].idxmax()]
            bot_row = grp.loc[grp["zscore"].idxmin()]
            lines.append(
                f"| {asset_type} | {len(grp)} | {grp['zscore'].mean():+.2f} | "
                f"{top_row['name']} ({top_row['zscore']:+.2f}) | {bot_row['name']} ({bot_row['zscore']:+.2f}) |"
            )

        lines.extend([
            "",
            "## Top 10 Stretched Longs",
            "| Indicator | Series | Asset | Z-Score | Signal | Date |",
            "|---|---|---|---:|---|---|",
        ])
        for _, row in positioning_df.head(10).iterrows():
            lines.append(
                f"| {row['name']} | {row['series_label']} | {row['asset_type']} | "
                f"{row['zscore']:+.2f} | {row['signal'] or '-'} | {row['as_of_date']} |"
            )

        lines.extend([
            "",
            "## Top 10 Stretched Shorts",
            "| Indicator | Series | Asset | Z-Score | Signal | Date |",
            "|---|---|---|---:|---|---|",
        ])
        for _, row in positioning_df.tail(10).sort_values("zscore", ascending=True).iterrows():
            lines.append(
                f"| {row['name']} | {row['series_label']} | {row['asset_type']} | "
                f"{row['zscore']:+.2f} | {row['signal'] or '-'} | {row['as_of_date']} |"
            )

        if charts_df is not None and not charts_df.empty:
            lines.extend(["", "## Latest Live Vanda Charts"])
            for _, crow in charts_df.head(8).iterrows():
                sub = f" — {crow['subtitle']}" if crow.get("subtitle") else ""
                lines.append(f"- **{crow['title']}**{sub} (`{crow['updated_at'][:10]}`)")

        return as_of, "\n".join(lines).strip() + "\n"

    def load_latest_positioning(self) -> pd.DataFrame:
        """Reads the latest structured positioning snapshot from DuckDB (fast zero-network query)."""
        if not self.db_path.exists():
            return pd.DataFrame()
        try:
            con = duckdb.connect(str(self.db_path), read_only=True)
            try:
                return con.execute("SELECT * FROM vanda_positioning_latest ORDER BY zscore DESC").fetchdf()
            finally:
                con.close()
        except Exception:
            return pd.DataFrame()

    def load_chart_catalog(self) -> pd.DataFrame:
        """Reads the latest published Vanda Chart Library catalog from DuckDB (zero-network)."""
        if not self.db_path.exists():
            return pd.DataFrame()
        try:
            con = duckdb.connect(str(self.db_path), read_only=True)
            try:
                return con.execute("SELECT * FROM vanda_chart_catalog ORDER BY updated_at DESC").fetchdf()
            finally:
                con.close()
        except Exception:
            return pd.DataFrame()

    def sync_from_page(self, page: Any) -> Dict[str, Any]:
        """Runs a full structured positioning + chart library sync using an already-open Launchpad page."""
        pos_df = self.fetch_positioning_latest(page=page)
        charts_df = self.fetch_chart_catalog(page=page, limit=50)
        saved = self.save_snapshots(pos_df, charts_df)
        as_of, snapshot_md = self.build_positioning_snapshot_markdown(pos_df, charts_df)
        saved["as_of_date"] = as_of
        saved["snapshot_markdown"] = snapshot_md
        return saved

    def sync_all(self, headless: bool = True) -> Dict[str, Any]:
        """Standalone structured sync: opens Launchpad with saved `vanda_auth.json` and persists snapshots."""
        from playwright.sync_api import sync_playwright
        from src.rag.ingestion.portal_auth import PortalAuthManager

        auth = PortalAuthManager()
        with sync_playwright() as p:
            ctx, is_auth = auth.get_authenticated_context(p, "vanda", headless=headless)
            try:
                if not is_auth:
                    return {"error": "Vanda session is not active. Run Login: Vanda first."}
                pg = ctx.new_page()
                pg.goto(_VANDA_LAUNCHPAD_URL, timeout=45000, wait_until="domcontentloaded")
                pg.wait_for_timeout(5000)
                return self.sync_from_page(pg)
            finally:
                try:
                    ctx.close()
                except Exception:
                    pass
