# -*- coding: utf-8 -*-
"""
macro_runner.py — Pikachu Macro Framework Runner

Ties together:
  1. Data fetching (macro_data_fetcher)
  2. Scoring (macro_scoring)
  3. Storage (macro_storage)

Usage:
    from macro_runner import MacroRunner

    runner = MacroRunner()
    results = runner.run_full_pipeline()  # Fetch + Score + Save
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

import pandas as pd
from sqlalchemy import bindparam, inspect, text
from sqlalchemy.engine import Engine

from src.core.db_pool import get_pooled_engine
from src.data import dao, unified_dao
from src.strategies.macro_framework import COUNTRY_INFO, DEFAULT_WEIGHTS
from src.data.macro_data_fetcher import (
    MacroDataCollector,
    fetch_macro_data,
    resolve_publication_lag_days,
)
from src.strategies.macro_scoring import MacroScoringEngine, compute_all_scores

logger = logging.getLogger(__name__)

_ANGLE_TO_SCORE_COLS: Dict[str, Tuple[str, Optional[str]]] = {
    "CA": ("bop_score", "ca_score"),
    "BOP": ("bop_score", "ca_score"),
    "CPI": ("inflation_score", "cpi_score"),
    "INFLATION": ("inflation_score", "cpi_score"),
    "GROWTH": ("growth_score", None),
    "FCI": ("financial_score", "fci_score"),
    "FINANCIAL": ("financial_score", "fci_score"),
    "MON": ("monetary_score", "mon_score"),
    "MONETARY": ("monetary_score", "mon_score"),
    "GFS": ("fiscal_score", "gfs_score"),
    "FISCAL": ("fiscal_score", "gfs_score"),
    "TOT": ("tot_score", None),
    "KA": ("capital_flows_score", "ka_score"),
    "CAPITAL_FLOWS": ("capital_flows_score", "ka_score"),
    "WGI": ("political_score", "wgi_score"),
    "POLITICAL": ("political_score", "wgi_score"),
}

_MACRO_SCORE_COLS: Tuple[str, ...] = (
    "country_code", "report_date",
    "bop_score", "inflation_score", "growth_score", "financial_score",
    "monetary_score", "fiscal_score", "tot_score", "capital_flows_score",
    "political_score", "ca_score", "cpi_score", "fci_score", "mon_score",
    "gfs_score", "ka_score", "wgi_score",
    "composite_score", "overall_sentiment", "created_at",
)

_MACRO_DATA_COLS: Tuple[str, ...] = (
    "country_code", "report_date", "angle", "indicator_code",
    "metric_name", "metric_value", "source",
    "observation_date", "release_date", "available_at",
)


def _resolve_engine(engine: Optional[Engine] = None) -> Engine:
    """Return explicit engine or pooled pikachu_v2 SQLAlchemy engine."""
    return engine if engine is not None else get_pooled_engine("pikachu_v2")


def _to_date(val: Any, fallback: Optional[date] = None) -> Optional[date]:
    """Coerce date/datetime/Timestamp/ISO string to datetime.date."""
    if val is None or (isinstance(val, float) and pd.isna(val)) or pd.isna(val):
        return fallback
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    ts = pd.to_datetime(val, errors="coerce")
    return fallback if pd.isna(ts) else ts.date()


def _to_naive_datetime(val: Any, fallback_date: date) -> datetime:
    """Coerce datetime/Timestamp/date to naive UTC datetime for SQL compatibility."""
    if val is None or pd.isna(val):
        return datetime.combine(fallback_date, datetime.min.time())
    ts = pd.to_datetime(val, errors="coerce")
    if pd.isna(ts):
        return datetime.combine(fallback_date, datetime.min.time())
    if ts.tzinfo is not None:
        ts = ts.tz_convert("UTC").tz_localize(None)
    return ts.to_pydatetime()


_DDL_MACRO_DATA_TMPL = """
    CREATE TABLE IF NOT EXISTS macro_data (
        id {pk},
        country_code VARCHAR(5) NOT NULL,
        report_date DATE NOT NULL,
        angle VARCHAR(10) NOT NULL,
        indicator_code VARCHAR(30) NOT NULL,
        metric_name VARCHAR(100) NULL,
        metric_value DECIMAL(18,8) NULL,
        source VARCHAR(20) NULL,
        observation_date DATE NULL,
        release_date DATE NULL,
        available_at DATETIME NULL,
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        UNIQUE (country_code, report_date, angle, indicator_code)
    )
"""

_DDL_MACRO_SCORES_TMPL = """
    CREATE TABLE IF NOT EXISTS macro_scores (
        id {pk},
        country_code VARCHAR(10) NOT NULL,
        report_date DATE NOT NULL,
        bop_score DECIMAL(8,4) NULL,
        inflation_score DECIMAL(8,4) NULL,
        growth_score DECIMAL(8,4) NULL,
        financial_score DECIMAL(8,4) NULL,
        monetary_score DECIMAL(8,4) NULL,
        fiscal_score DECIMAL(8,4) NULL,
        tot_score DECIMAL(8,4) NULL,
        capital_flows_score DECIMAL(8,4) NULL,
        political_score DECIMAL(8,4) NULL,
        ca_score DECIMAL(8,4) NULL,
        cpi_score DECIMAL(8,4) NULL,
        fci_score DECIMAL(8,4) NULL,
        mon_score DECIMAL(8,4) NULL,
        gfs_score DECIMAL(8,4) NULL,
        ka_score DECIMAL(8,4) NULL,
        wgi_score DECIMAL(8,4) NULL,
        composite_score DECIMAL(8,4) NULL,
        overall_sentiment VARCHAR(20) NULL,
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
"""


def init_macro_tables(engine: Optional[Engine] = None) -> None:
    """Create macro_data and macro_scores tables if absent (SQLite or MariaDB)."""
    eng = _resolve_engine(engine)
    pk = (
        "INTEGER PRIMARY KEY AUTOINCREMENT"
        if eng.dialect.name == "sqlite"
        else "BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY"
    )
    with eng.begin() as conn:
        conn.execute(text(_DDL_MACRO_DATA_TMPL.format(pk=pk)))
        conn.execute(text(_DDL_MACRO_SCORES_TMPL.format(pk=pk)))


def init_all_schemas(engine: Optional[Engine] = None) -> None:
    """Backward-compatible alias for init_macro_tables."""
    init_macro_tables(engine=engine)


def _ensure_table(eng: Engine, table_name: str) -> None:
    """Initialize macro tables only when the target table does not yet exist."""
    if not inspect(eng).has_table(table_name):
        init_macro_tables(engine=eng)


def _extract_macro_row(row: pd.Series, default_cc: str) -> Optional[Dict[str, Any]]:
    """Normalize a single macro observation row with publication-lag metadata."""
    raw_val = row.get("metric_value") if "metric_value" in row.index else row.get("value")
    num_val = pd.to_numeric(raw_val, errors="coerce")
    if pd.isna(num_val):
        return None
    rep_date = _to_date(
        row.get("report_date") if "report_date" in row.index else row.get("date")
    )
    if rep_date is None:
        return None
    ind_code = str(
        row.get("indicator_code")
        or row.get("indicator")
        or row.get("metric_name")
        or ""
    ).strip()
    source = str(row.get("source") or "unknown").strip()
    obs_date = _to_date(row.get("observation_date"), fallback=rep_date) or rep_date
    lag_days = resolve_publication_lag_days(source, ind_code)
    rel_date = _to_date(row.get("release_date"), fallback=obs_date + timedelta(days=lag_days))
    rel_date = rel_date or (obs_date + timedelta(days=lag_days))
    avail_at = _to_naive_datetime(row.get("available_at"), rel_date)
    return {
        "country_code": str(row.get("country_code") or default_cc).strip(),
        "report_date": rep_date,
        "angle": str(row.get("angle") or "").strip(),
        "indicator_code": ind_code,
        "metric_name": str(row.get("metric_name") or ind_code).strip(),
        "metric_value": float(num_val),
        "source": source,
        "observation_date": obs_date,
        "release_date": rel_date,
        "available_at": avail_at,
    }


def _collect_macro_rows(
    data: Union[Dict[str, pd.DataFrame], pd.DataFrame, None],
) -> List[Dict[str, Any]]:
    """Flatten country-keyed DataFrames or a single DataFrame into row dicts."""
    if data is None:
        return []
    items = [("", data)] if isinstance(data, pd.DataFrame) else list(data.items())
    rows: List[Dict[str, Any]] = []
    for cc, frame in items:
        if frame is None or frame.empty:
            continue
        for _, raw_row in frame.iterrows():
            parsed = _extract_macro_row(raw_row, str(cc))
            if parsed is not None:
                rows.append(parsed)
    return rows


def save_macro_data(
    data: Union[Dict[str, pd.DataFrame], pd.DataFrame, None],
    engine: Optional[Engine] = None,
) -> int:
    """Upsert macro observations into macro_data with PIT lag timestamps."""
    rows = _collect_macro_rows(data)
    if not rows:
        return 0
    eng = _resolve_engine(engine)
    _ensure_table(eng, "macro_data")
    cols_csv = ", ".join(_MACRO_DATA_COLS)
    vals_csv = ", ".join(f":{c}" for c in _MACRO_DATA_COLS)
    update_cols = (
        "metric_name", "metric_value", "source",
        "observation_date", "release_date", "available_at",
    )
    if eng.dialect.name == "sqlite":
        upd = ", ".join(f"{c} = excluded.{c}" for c in update_cols)
        sql = (
            f"INSERT INTO macro_data ({cols_csv}) VALUES ({vals_csv}) "
            f"ON CONFLICT(country_code, report_date, angle, indicator_code) "
            f"DO UPDATE SET {upd}"
        )
    else:
        upd = ", ".join(f"{c} = VALUES({c})" for c in update_cols)
        sql = (
            f"INSERT INTO macro_data ({cols_csv}) VALUES ({vals_csv}) "
            f"ON DUPLICATE KEY UPDATE {upd}"
        )
    with eng.begin() as conn:
        conn.execute(text(sql), rows)
    return len(rows)


def _normalize_score_record(record: Any) -> Dict[str, Any]:
    """Map CountryScore or dict to both descriptive and abbreviated score columns."""
    raw = record.to_dict() if hasattr(record, "to_dict") else dict(record)
    out: Dict[str, Any] = {col: None for col in _MACRO_SCORE_COLS}
    out["country_code"] = str(raw["country_code"]).strip()
    out["report_date"] = _to_date(raw.get("report_date"), fallback=date.today())
    out["composite_score"] = (
        float(raw["composite_score"]) if raw.get("composite_score") is not None else None
    )
    out["overall_sentiment"] = str(raw.get("overall_sentiment") or "neutral")
    out["created_at"] = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)

    for col in _MACRO_SCORE_COLS:
        if col.endswith("_score") and raw.get(col) is not None:
            out[col] = float(raw[col])

    angles_map = raw.get("angles") or {}
    for angle_key, payload in angles_map.items():
        val = payload.get("score") if isinstance(payload, dict) else payload
        if val is None or pd.isna(val):
            continue
        mapping = _ANGLE_TO_SCORE_COLS.get(str(angle_key).strip().upper())
        if mapping is None:
            continue
        desc_col, abbr_col = mapping
        out[desc_col] = float(val)
        if abbr_col is not None:
            out[abbr_col] = float(val)
    return out


def save_macro_scores(
    scores: Optional[Sequence[Any]],
    engine: Optional[Engine] = None,
) -> int:
    """Persist country macro score snapshots idempotently per (country_code, report_date)."""
    if not scores:
        return 0
    rows = [_normalize_score_record(rec) for rec in scores]
    eng = _resolve_engine(engine)
    _ensure_table(eng, "macro_scores")
    cols_csv = ", ".join(_MACRO_SCORE_COLS)
    vals_csv = ", ".join(f":{c}" for c in _MACRO_SCORE_COLS)
    del_sql = text(
        "DELETE FROM macro_scores "
        "WHERE country_code = :country_code AND report_date = :report_date"
    )
    ins_sql = text(f"INSERT INTO macro_scores ({cols_csv}) VALUES ({vals_csv})")
    keys = [
        {"country_code": r["country_code"], "report_date": r["report_date"]}
        for r in rows
    ]
    with eng.begin() as conn:
        conn.execute(del_sql, keys)
        conn.execute(ins_sql, rows)
    return len(rows)


def save_all(
    data: Union[Dict[str, pd.DataFrame], pd.DataFrame, None] = None,
    scores: Optional[Sequence[Any]] = None,
    sync_to_maria: bool = False,
    engine: Optional[Engine] = None,
) -> Dict[str, int]:
    """Persist raw macro_data and macro_scores via parameterized SQLAlchemy."""
    _ = sync_to_maria  # Retained for backward compatibility; writes go straight to SQL.
    eng = _resolve_engine(engine)
    n_data = save_macro_data(data, engine=eng)
    n_scores = save_macro_scores(scores, engine=eng)
    return {"macro_data": n_data, "macro_scores": n_scores}


def load_macro_data_sql(
    countries: Optional[List[str]] = None,
    angles: Optional[List[str]] = None,
    engine: Optional[Engine] = None,
) -> pd.DataFrame:
    """Load macro_data observations using parameterized SQLAlchemy filters."""
    eng = _resolve_engine(engine)
    if not inspect(eng).has_table("macro_data"):
        return pd.DataFrame()
    existing = {c["name"] for c in inspect(eng).get_columns("macro_data")}
    select_cols = [c for c in (*_MACRO_DATA_COLS, "created_at") if c in existing]
    clauses: List[str] = []
    params: Dict[str, Any] = {}
    bind_params = []
    if countries:
        clauses.append("country_code IN :countries")
        params["countries"] = list(countries)
        bind_params.append(bindparam("countries", expanding=True))
    if angles:
        clauses.append("angle IN :angles")
        params["angles"] = list(angles)
        bind_params.append(bindparam("angles", expanding=True))
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    stmt = text(
        f"SELECT {', '.join(select_cols)} FROM macro_data{where} "
        "ORDER BY country_code, angle, indicator_code, report_date"
    )
    if bind_params:
        stmt = stmt.bindparams(*bind_params)
    with eng.connect() as conn:
        result = conn.execute(stmt, params)
        rows = result.fetchall()
        return pd.DataFrame(rows, columns=list(result.keys()))


def load_macro_data_duckdb(
    countries: Optional[List[str]] = None,
    angles: Optional[List[str]] = None,
    engine: Optional[Engine] = None,
) -> pd.DataFrame:
    """Deprecated alias forwarding to load_macro_data_sql."""
    return load_macro_data_sql(countries=countries, angles=angles, engine=engine)

# Try to import ticker map
try:
    from src.strategies.macro_tickers import BBG_ECST_TICKERS, MACRO_COUNTRIES_LIST
    DEFAULT_COUNTRIES = MACRO_COUNTRIES_LIST
except ImportError:
    BBG_ECST_TICKERS = {}
    DEFAULT_COUNTRIES = ["CN", "KR", "US", "SG", "TH"]


def _taylor_row_enrichment_records(row: Any, existing: pd.DataFrame) -> List[Dict[str, Any]]:
    """Build fresh CPI_Y / missing OUTPUT_GAP rows from a single Taylor DAO record."""
    cc = str(getattr(row, "country_code", "") or "").strip().upper()
    if not cc:
        return []
    rep_dt = pd.to_datetime(getattr(row, "report_date", None), errors="coerce")
    rep_date = rep_dt.date() if pd.notna(rep_dt) else date.today()
    out: List[Dict[str, Any]] = []
    infl = pd.to_numeric(getattr(row, "inflation", None), errors="coerce")
    if pd.notna(infl):
        cpi_rows = existing[existing["angle"] == "CPI"] if not existing.empty and "angle" in existing.columns else pd.DataFrame()
        max_cpi_dt = pd.to_datetime(cpi_rows["report_date"], errors="coerce").max() if not cpi_rows.empty else pd.NaT
        if cpi_rows.empty or pd.isna(max_cpi_dt) or rep_date > max_cpi_dt.date():
            out.append({
                "country_code": cc, "report_date": rep_date, "angle": "CPI",
                "indicator_code": "CPI_Y", "metric_name": "CPI Annual % (Taylor DAO)",
                "value": float(infl), "source": "DAO_BBG_TAYLOR",
            })
    gap = pd.to_numeric(getattr(row, "output_gap", None), errors="coerce")
    if pd.notna(gap):
        gr_rows = existing[existing["angle"] == "GROWTH"] if not existing.empty and "angle" in existing.columns else pd.DataFrame()
        if gr_rows.empty:
            out.append({
                "country_code": cc, "report_date": rep_date, "angle": "GROWTH",
                "indicator_code": "OUTPUT_GAP", "metric_name": "Output Gap % (Taylor DAO)",
                "value": float(gap), "source": "DAO_BBG_TAYLOR",
            })
    return out


def enrich_raw_data_from_taylor_inputs(
    raw_data: Dict[str, pd.DataFrame],
    taylor_df: Optional[pd.DataFrame] = None,
) -> Dict[str, pd.DataFrame]:
    """Enrich macro raw_data with fresher DAO Taylor CPI and missing countries (e.g. TW)."""
    enriched = {cc: (df.copy() if isinstance(df, pd.DataFrame) else pd.DataFrame()) for cc, df in (raw_data or {}).items()}
    if taylor_df is None:
        try:
            from src.data import dao as _dao
            res = _dao.datasets.load("macro.taylor.inputs.latest_all")
            taylor_df = res.require_usable() if hasattr(res, "require_usable") else getattr(res, "data", None)
        except Exception as exc:
            logger.warning("Taylor DAO enrichment skipped (DB unavailable): %s", exc)
            return enriched
    if taylor_df is None or taylor_df.empty or "country_code" not in taylor_df.columns:
        return enriched
    for row in taylor_df.itertuples(index=False):
        cc = str(getattr(row, "country_code", "") or "").strip().upper()
        cur = enriched.get(cc, pd.DataFrame())
        if not cur.empty and "value" not in cur.columns and "metric_value" in cur.columns:
            cur = cur.rename(columns={"metric_value": "value"})
        add_rows = _taylor_row_enrichment_records(row, cur)
        if add_rows:
            enriched[cc] = pd.concat([cur, pd.DataFrame(add_rows)], ignore_index=True) if not cur.empty else pd.DataFrame(add_rows)
        elif cc in enriched:
            enriched[cc] = cur
    return enriched


def recompute_scores_from_db(
    countries: Optional[List[str]] = None,
    save: bool = True,
    engine: Optional[Engine] = None,
) -> Dict[str, "CountryScore"]:
    """Recompute and optionally persist macro_scores strictly from DB + Taylor DAO."""
    eng = _resolve_engine(engine)
    target_countries = list(countries or DEFAULT_COUNTRIES)
    df = load_macro_data_sql(countries=target_countries, engine=eng)
    raw_by_cc: Dict[str, pd.DataFrame] = {}
    if not df.empty:
        work = df.copy()
        if "value" not in work.columns and "metric_value" in work.columns:
            work = work.rename(columns={"metric_value": "value"})
        for cc, grp in work.groupby("country_code"):
            raw_by_cc[str(cc).upper()] = grp.reset_index(drop=True)
    raw_by_cc = enrich_raw_data_from_taylor_inputs(raw_by_cc)
    scoring_countries = list(dict.fromkeys([c for c in target_countries if c in raw_by_cc] + sorted(raw_by_cc)))
    scorer = MacroScoringEngine()
    scores = scorer.compute_scores(raw_by_cc, weights=DEFAULT_WEIGHTS.copy(), countries=scoring_countries)
    if save and scores:
        save_macro_scores([cs.to_dict() for cs in scores.values()], engine=eng)
    return scores


# =============================================================================
# Macro Runner
# =============================================================================

class MacroRunner:
    """
    Main runner for the macro framework pipeline.

    Usage:
        runner = MacroRunner()
        runner.run_full_pipeline()  # Fetch + Score + Save

        # Or step by step:
        runner.fetch_data()
        runner.compute_scores()
        runner.save()
    """

    def __init__(
        self,
        countries: Optional[List[str]] = None,
        weights: Optional[Dict[str, float]] = None,
        lookback_years: int = 10,
    ):
        self.countries = countries or DEFAULT_COUNTRIES
        self.weights = weights or DEFAULT_WEIGHTS.copy()
        self.lookback_years = lookback_years

        self._raw_data: Dict[str, pd.DataFrame] = {}
        self._scores: Dict[str, "CountryScore"] = {}
        self._scores_df: Optional[pd.DataFrame] = None
        self._last_run: Optional[datetime] = None

    def fetch_data(self) -> Dict[str, pd.DataFrame]:
        """Fetch raw macro data from Bloomberg (primary) and free APIs."""
        logger.info(f"Fetching macro data for {self.countries}...")
        collector = MacroDataCollector(self.countries, bbg_ticker_map=BBG_ECST_TICKERS)
        self._raw_data = collector.fetch_all(lookback_years=self.lookback_years)
        logger.info(f"Fetched data for {len(self._raw_data)} countries")
        return self._raw_data

    def compute_scores(self) -> Dict[str, "CountryScore"]:
        """Compute macro scores from raw data."""
        if not self._raw_data:
            logger.warning("No raw data — run fetch_data() first")
            return {}

        logger.info("Computing macro scores...")
        self._raw_data = enrich_raw_data_from_taylor_inputs(self._raw_data)
        engine = MacroScoringEngine()
        self._scores = engine.compute_scores(
            self._raw_data,
            weights=self.weights,
            countries=self.countries,
        )
        self._scores_df = engine.get_scores_dataframe()
        logger.info("Scores computed")
        return self._scores

    def save(
        self,
        sync_to_maria: bool = False,
        engine: Optional[Engine] = None,
    ) -> Dict[str, int]:
        """Save raw observations and scores via parameterized SQLAlchemy."""
        if not self._scores:
            logger.warning("No scores to save — run compute_scores() first")
            return {}

        scores_list = [cs.to_dict() for cs in self._scores.values()]
        results = save_all(
            data=self._raw_data,
            scores=scores_list,
            sync_to_maria=sync_to_maria,
            engine=engine,
        )
        logger.info(f"Saved: {results}")
        return results

    def run_full_pipeline(
        self,
        sync_to_maria: bool = False,
    ) -> Tuple[Dict[str, "CountryScore"], pd.DataFrame]:
        """
        Run the full pipeline: fetch + score + save.

        Args:
            sync_to_maria: Whether to also backup to MariaDB

        Returns:
            (scores_dict, scores_dataframe)
        """
        self.fetch_data()
        self.compute_scores()
        self.save(sync_to_maria=sync_to_maria)
        self._last_run = datetime.now()
        return self._scores, self._scores_df

    def get_rankings(self) -> pd.DataFrame:
        """Get composite score rankings."""
        if self._scores_df is None:
            return pd.DataFrame()
        return self._scores_df[[
            "country_code", "country_name", "composite_score", "overall_sentiment"
        ]].sort_values("composite_score", ascending=False)

    def get_angle_ranking(self, angle: str) -> pd.DataFrame:
        """Get rankings for a specific angle."""
        if self._scores_df is None:
            return pd.DataFrame()

        angle_col = f"{angle}_score"
        if angle_col not in self._scores_df.columns:
            return pd.DataFrame()

        df = self._scores_df[[
            "country_code", "country_name", angle_col, f"{angle}_sentiment"
        ]].copy()
        df.columns = ["country_code", "country_name", "score", "sentiment"]
        df = df.sort_values("score", ascending=False)
        df["rank"] = range(1, len(df) + 1)
        return df[["rank", "country_code", "country_name", "score", "sentiment"]]

    def get_top_countries(
        self,
        n: int = 3,
        by_angle: Optional[str] = None,
    ) -> List[str]:
        """Get top N countries."""
        if by_angle:
            df = self.get_angle_ranking(by_angle)
            return df.head(n)["country_code"].tolist()
        else:
            return self.get_rankings().head(n)["country_code"].tolist()

    @property
    def scores(self) -> Dict[str, "CountryScore"]:
        return self._scores

    @property
    def scores_dataframe(self) -> pd.DataFrame:
        return self._scores_df

    @property
    def last_run(self) -> Optional[datetime]:
        return self._last_run


# =============================================================================
# Convenience Functions
# =============================================================================

def run_macro_framework(
    countries: Optional[List[str]] = None,
    sync_to_maria: bool = False,
) -> Tuple[Dict[str, "CountryScore"], pd.DataFrame]:
    """
    Run the full macro framework pipeline.

    Usage:
        scores, df = run_macro_framework()
    """
    runner = MacroRunner(countries=countries)
    return runner.run_full_pipeline(sync_to_maria=sync_to_maria)


def load_cached_scores(
    countries: Optional[List[str]] = None,
    *,
    data_access=None,
) -> pd.DataFrame:
    """
    Load the latest governed scores through the unified unified_dao.

    Returns latest scores for given countries (or all if not specified).
    """
    access = data_access or dao
    selected = countries or DEFAULT_COUNTRIES
    try:
        frame = access.datasets.load(
            "macro.scores.latest_all",
            filters={},
        ).require_usable()
    except Exception as exc:
        logger.warning("Governed macro scores are unavailable: %s", exc)
        return pd.DataFrame()
    required = {"country_code", "report_date", "composite_score"}
    missing = sorted(required.difference(frame.columns))
    if missing:
        logger.warning(
            "Governed macro scores are missing columns: %s", ", ".join(missing)
        )
        return pd.DataFrame()
    return frame.loc[frame["country_code"].isin(selected)].reset_index(drop=True)


def load_cached_data(
    countries: Optional[List[str]] = None,
    angles: Optional[List[str]] = None,
    engine: Optional[Engine] = None,
) -> Dict[str, pd.DataFrame]:
    """Load cached raw macro_data observations via SQLAlchemy."""
    df = load_macro_data_sql(countries=countries, angles=angles, engine=engine)
    if df.empty or "country_code" not in df.columns:
        return {}
    return {str(cc): group.reset_index(drop=True) for cc, group in df.groupby("country_code")}


# =============================================================================
# CLI Test
# =============================================================================

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)

    print("=== Macro Framework Runner Test ===")

    # Initialize schemas
    print("\n1. Initializing storage schemas...")
    init_all_schemas()

    # Run pipeline
    print("\n2. Running full pipeline...")
    runner = MacroRunner()
    scores, df = runner.run_full_pipeline()

    print(f"\nScores computed for {len(scores)} countries")

    # Display rankings
    print("\nComposite Rankings:")
    rankings = runner.get_rankings()
    print(rankings.to_string(index=False))

    # Display BOP rankings
    print("\nBOP Rankings:")
    bop = runner.get_angle_ranking("bop")
    print(bop.to_string(index=False))

    print(f"\nLast run: {runner.last_run}")

