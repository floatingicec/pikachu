"""
Unified Data Access Object (DAO) for APAC Fixing Predictor.
Zero-Mock canonical data access across:
1. Canonical SQL (`daily_prices` & `curve_objects`)
2. Local Parquet cache (`data/cache/rates_fixing/*.parquet` with date32 pushdown)
3. Public Central Bank & FRED feeds (`public_feeds.py`)
4. Governed Bloomberg `bdh` (non-BACKTEST policies or explicit backfill)
"""

from __future__ import annotations

import datetime
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from sqlalchemy import bindparam, text

from src.core.config import PROJECT_ROOT
from src.data import dao as data_dao
from src.data.access.types import AccessPolicy, DataResult, DataStatus, DataWarning
from src.pricing.rates.fixing_predictor.public_feeds import (
    fetch_bot_thor_history,
    fetch_fred_rate_csv,
    fetch_hkma_daily_liquidity,
    fetch_mas_sora_history,
)
from src.pricing.rates.fixing_predictor.types import (
    BENCHMARK_SPECS,
    BenchmarkId,
    DataSourceType,
    MarketObservation,
    TradePrint,
)

logger = logging.getLogger(__name__)

BBG_TICKER_MAP: Dict[BenchmarkId, Dict[str, str]] = {
    BenchmarkId.HIBOR_ON: {
        "fixing": "HIHDO/N Index",
        "policy": "HKBASE Index",
        "sofr": "SOFRRATE Index",
        "spot": "USDHKD Curncy",
        "fwd_on": "HKDON Curncy",
        "fwd_tn": "HKDTN Curncy",
        "fwd_1m": "HKD1M Curncy",
    },
    BenchmarkId.HIBOR_1M: {
        "fixing": "HIHD01M Index",
        "policy": "HKBASE Index",
        "sofr": "SOFRRATE Index",
        "spot": "USDHKD Curncy",
        "fwd_on": "HKDON Curncy",
        "fwd_tn": "HKDTN Curncy",
        "fwd_1m": "HKD1M Curncy",
    },
    BenchmarkId.SORA_ON: {
        "fixing": "SIBCSORA Index",
        "policy": "MASB4W Index",
        "sofr": "SOFRRATE Index",
        "spot": "USDSGD Curncy",
        "fwd_on": "SGDON Curncy",
        "fwd_tn": "SGDTN Curncy",
        "fwd_1m": "SGD1M Curncy",
    },
    BenchmarkId.THOR_ON: {
        "fixing": "TTHORON Index",
        "policy": "THRP1DAY Index",
        "sofr": "SOFRRATE Index",
        "spot": "USDTHB Curncy",
        "fwd_on": "THBON Curncy",
        "fwd_tn": "THBTN Curncy",
        "fwd_1m": "THB1M Curncy",
    },
}

_CURVE_KEY_MAP: Dict[BenchmarkId, Tuple[str, ...]] = {
    BenchmarkId.HIBOR_ON: ("HKD-OIS", "HKD-1m", "HKD-3m"),
    BenchmarkId.HIBOR_1M: ("HKD-OIS", "HKD-1m", "HKD-3m"),
    BenchmarkId.SORA_ON: ("SGD-OIS",),
    BenchmarkId.THOR_ON: ("THB-OIS-Onsh", "THB-OIS"),
}

_MIN_PANEL_ROWS = 10
_FFILL_COLS = (
    "policy_rate",
    "us_sofr",
    "spot_fx",
    "fwd_points",
    "fwd_tenor_days",
    "fwd_on",
    "fwd_tn",
    "fwd_1m",
    "liquidity_metric",
    "ois_1w",
    "ois_1m",
    "ois_3m",
)


def _check_bbg_port(host: str = "127.0.0.1", port: int = 8194) -> bool:
    """Fast TCP probe to avoid blocking when Bloomberg Terminal is closed."""
    import socket

    try:
        with socket.create_connection((host, port), timeout=0.2):
            return True
    except OSError:
        return False


def _merge_frames(primary: Optional[pd.DataFrame], secondary: Optional[pd.DataFrame]) -> Optional[pd.DataFrame]:
    """Merge two DatetimeIndex frames preferring primary non-null values."""
    has_p = primary is not None and not primary.empty
    has_s = secondary is not None and not secondary.empty
    if has_p and has_s:
        return primary.combine_first(secondary)
    if has_p:
        return primary.copy()
    if has_s:
        return secondary.copy()
    return None


def _parse_tenor_dict(raw_json: Any) -> Dict[str, float]:
    """Parse JSON tenor_rates payload from curve_objects into uppercase float map."""
    data = json.loads(raw_json) if isinstance(raw_json, str) else raw_json
    if not isinstance(data, dict):
        return {}
    out: Dict[str, float] = {}
    for k, v in data.items():
        try:
            if v is not None:
                out[str(k).strip().upper()] = float(v)
        except (TypeError, ValueError):
            continue
    return out


class UnifiedFixingDAO:
    """Zero-Mock Data Access Object for APAC short-term rates fixing prediction."""

    def __init__(
        self,
        primary_source: DataSourceType = DataSourceType.DAO_DATABASE,
        cache_dir: Optional[Path] = None,
    ):
        self.primary_source = primary_source
        default_dir = PROJECT_ROOT / "data" / "cache" / "rates_fixing"
        self.cache_dir = Path(cache_dir) if cache_dir is not None else default_dir
        self._bbg_tested = False
        self._bbg_available = False

    def _parquet_path(self, benchmark_id: BenchmarkId) -> Path:
        return self.cache_dir / f"{benchmark_id.value.lower()}.parquet"

    def _read_daily_prices_sql(
        self,
        benchmark_id: BenchmarkId,
        start_date: datetime.date,
        end_date: datetime.date,
    ) -> pd.DataFrame:
        """Query canonical daily_prices using dialect-neutral SQL (MariaDB & SQLite)."""
        tkrs = BBG_TICKER_MAP[benchmark_id]
        rev_map = {tkr: col for col, tkr in tkrs.items() if tkr}
        col_rename = {"fixing": "fixing", "policy": "policy_rate", "sofr": "us_sofr", "spot": "spot_fx"}
        stmt = text(
            "SELECT symbol, field, trade_date, COALESCE(close_price, sett_price) AS val "
            "FROM daily_prices WHERE symbol IN :symbols "
            "AND trade_date >= :start_dt AND trade_date <= :end_dt ORDER BY trade_date ASC"
        ).bindparams(bindparam("symbols", expanding=True))
        with data_dao.canonical_connection() as conn:
            rows = conn.execute(
                stmt, {"symbols": list(rev_map.keys()), "start_dt": start_date, "end_dt": end_date}
            ).fetchall()
        if not rows:
            return pd.DataFrame()
        raw = pd.DataFrame(rows, columns=["symbol", "field", "trade_date", "val"])
        raw["date"] = pd.to_datetime(raw["trade_date"]).dt.normalize()
        raw["val"] = pd.to_numeric(raw["val"], errors="coerce")
        raw["_pref"] = (raw["field"].astype(str) == "close_price").astype(int)
        raw = raw.dropna(subset=["val"]).sort_values(["date", "_pref"]).drop_duplicates(["symbol", "date"], keep="last")
        piv = raw.pivot(index="date", columns="symbol", values="val")
        return piv.rename(columns={t: col_rename.get(c, c) for t, c in rev_map.items()})

    def _read_curve_objects_sql(
        self,
        benchmark_id: BenchmarkId,
        start_date: datetime.date,
        end_date: datetime.date,
    ) -> pd.DataFrame:
        """Query canonical curve_objects for front-end OIS tenors (1W, 1M, 3M)."""
        curve_keys = _CURVE_KEY_MAP[benchmark_id]
        stmt = text(
            "SELECT curve_key, as_of_date, tenor_rates FROM curve_objects "
            "WHERE curve_key IN :keys AND as_of_date >= :start_dt AND as_of_date <= :end_dt "
            "ORDER BY as_of_date ASC"
        ).bindparams(bindparam("keys", expanding=True))
        with data_dao.canonical_connection() as conn:
            rows = conn.execute(stmt, {"keys": list(curve_keys), "start_dt": start_date, "end_dt": end_date}).fetchall()
        if not rows:
            return pd.DataFrame()
        prio = {k: len(curve_keys) - idx for idx, k in enumerate(curve_keys)}
        parsed: List[Dict[str, Any]] = []
        for ck, as_of_dt, raw_json in rows:
            tenors = _parse_tenor_dict(raw_json)
            if not tenors:
                continue
            parsed.append({
                "date": as_of_dt,
                "_prio": prio.get(ck, 0),
                "ois_1w": tenors.get("1W"),
                "ois_1m": tenors.get("1M"),
                "ois_3m": tenors.get("3M"),
                "_ois_on": tenors.get("ON"),
            })
        if not parsed:
            return pd.DataFrame()
        df = pd.DataFrame(parsed)
        df["date"] = pd.to_datetime(df["date"]).dt.normalize()
        return df.sort_values(["date", "_prio"], ascending=[True, False]).groupby("date").first().drop(columns=["_prio"])

    def _read_canonical_sql(
        self,
        benchmark_id: BenchmarkId,
        start_date: datetime.date,
        end_date: datetime.date,
        *,
        allow_curve_proxy: bool = False,
    ) -> Optional[pd.DataFrame]:
        """Load canonical daily_prices and curve_objects series for a benchmark."""
        try:
            dp_df = self._read_daily_prices_sql(benchmark_id, start_date, end_date)
        except Exception as exc:
            logger.debug("Canonical daily_prices query failed for %s: %s", benchmark_id.value, exc)
            dp_df = pd.DataFrame()
        try:
            crv_df = self._read_curve_objects_sql(benchmark_id, start_date, end_date)
        except Exception as exc:
            logger.debug("Canonical curve_objects query failed for %s: %s", benchmark_id.value, exc)
            crv_df = pd.DataFrame()
        merged = _merge_frames(dp_df, crv_df)
        if merged is None:
            return None
        if allow_curve_proxy and ("fixing" not in merged.columns or merged["fixing"].isna().all()):
            proxy_col = "ois_1m" if benchmark_id == BenchmarkId.HIBOR_1M else "_ois_on"
            if proxy_col in merged.columns and merged[proxy_col].notna().any():
                merged["fixing"] = merged[proxy_col]
                merged["_curve_proxied"] = True
        return merged.drop(columns=["_ois_on"], errors="ignore")

    def _read_parquet_cache(
        self,
        benchmark_id: BenchmarkId,
        start_date: datetime.date,
        end_date: datetime.date,
    ) -> Optional[pd.DataFrame]:
        """Read cached Parquet series using pyarrow date32 predicate pushdown."""
        path = self._parquet_path(benchmark_id)
        if not path.exists():
            return None
        try:
            df = pd.read_parquet(
                path,
                filters=[("date", ">=", start_date), ("date", "<=", end_date)],
            )
            if df.empty or "date" not in df.columns:
                return None
            df["date"] = pd.to_datetime(df["date"]).dt.normalize()
            return df.sort_values("date").drop_duplicates("date", keep="last").set_index("date")
        except Exception as exc:
            logger.warning("Failed reading Parquet cache %s: %s", path, exc)
            return None

    def _write_parquet_cache(self, benchmark_id: BenchmarkId, df: pd.DataFrame) -> Path:
        """Atomically persist panel to Parquet with date32 index normalization."""
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        path = self._parquet_path(benchmark_id)
        merged = df.copy()
        if path.exists():
            try:
                existing = pd.read_parquet(path)
                existing["date"] = pd.to_datetime(existing["date"]).dt.normalize()
                existing = existing.set_index("date")
                merged = merged.combine_first(existing)
            except Exception as exc:
                logger.warning("Existing Parquet cache %s unreadable, overwriting: %s", path, exc)
        out = merged.sort_index().reset_index()
        out = out.rename(columns={out.columns[0]: "date"})
        out["date"] = pd.to_datetime(out["date"]).dt.date
        table = pa.Table.from_pandas(out, preserve_index=False)
        idx = table.schema.get_field_index("date")
        table = table.set_column(idx, "date", pa.array(out["date"].tolist(), type=pa.date32()))
        tmp_path = path.with_suffix(".parquet.tmp")
        pq.write_table(table, tmp_path)
        os.replace(tmp_path, path)
        return path

    def _fetch_bbg_history(
        self,
        benchmark_id: BenchmarkId,
        start_date: datetime.date,
        end_date: datetime.date,
    ) -> Optional[pd.DataFrame]:
        """Fetch historical series via governed Bloomberg xbbg wrapper if terminal is open."""
        if self._bbg_tested and not self._bbg_available:
            return None
        self._bbg_tested = True
        self._bbg_available = _check_bbg_port()
        if not self._bbg_available:
            return None
        try:
            from xbbg import blp

            tkrs = BBG_TICKER_MAP[benchmark_id]
            req = [t for t in tkrs.values() if t]
            raw = blp.bdh(req, "PX_LAST", start_date.isoformat(), end_date.isoformat())
            pdf = raw.to_pandas() if hasattr(raw, "to_pandas") else raw
            if pdf is None or pdf.empty:
                return None
            if isinstance(pdf.columns, pd.MultiIndex):
                pdf = pdf.droplevel(1, axis=1)
            pdf.index = pd.to_datetime(pdf.index).normalize()
            pdf.index.name = "date"
            rev = {t: ("policy_rate" if c == "policy" else "us_sofr" if c == "sofr" else "spot_fx" if c == "spot" else c) for c, t in tkrs.items()}
            return pdf.rename(columns=rev)
        except Exception as exc:
            logger.debug("Bloomberg bdh query failed for %s: %s", benchmark_id.value, exc)
            return None

    def _assign_forward_points(self, benchmark_id: BenchmarkId, df: pd.DataFrame) -> pd.DataFrame:
        """Resolve tenor-matched forward points and exact tenor days."""
        out = df.copy()
        if benchmark_id == BenchmarkId.HIBOR_1M:
            if "fwd_1m" in out.columns and out["fwd_1m"].notna().any():
                out["fwd_points"] = out.get("fwd_points", out["fwd_1m"]).combine_first(out["fwd_1m"])
            out["fwd_tenor_days"] = 30.0
            return out
        pts = out["fwd_points"].copy() if "fwd_points" in out.columns else pd.Series(float("nan"), index=out.index)
        tenor = out["fwd_tenor_days"].copy() if "fwd_tenor_days" in out.columns else pd.Series(1.0, index=out.index)
        for col, t_days in (("fwd_on", 1.0), ("fwd_tn", 1.0), ("fwd_1m", 30.0)):
            if col in out.columns:
                mask = pts.isna() & out[col].notna()
                pts = pts.where(~mask, out[col])
                tenor = tenor.where(~mask, t_days)
        out["fwd_points"] = pts
        out["fwd_tenor_days"] = tenor.fillna(1.0)
        return out

    def _normalize_panel(self, benchmark_id: BenchmarkId, df: pd.DataFrame) -> pd.DataFrame:
        """Apply causal ffill on reference series and compute derived calendar/spread fields."""
        out = df.copy()
        out.index = pd.to_datetime(out.index).normalize()
        out.index.name = "date"
        out = out.sort_index()
        out = self._assign_forward_points(benchmark_id, out)
        for col in _FFILL_COLS:
            if col in out.columns:
                out[col] = pd.to_numeric(out[col], errors="coerce").ffill()
        out["fixing"] = pd.to_numeric(out["fixing"], errors="coerce")
        out = out.dropna(subset=["fixing"])
        if "policy_rate" in out.columns:
            out["spread"] = out["fixing"] - out["policy_rate"]
        out["is_month_end"] = out.index.is_month_end
        out["is_quarter_end"] = out.index.is_quarter_end
        out["benchmark_id"] = benchmark_id.value
        return out

    def _build_unavailable(self, benchmark_id: BenchmarkId, count: int) -> DataResult[pd.DataFrame]:
        """Construct explicit DataStatus.UNAVAILABLE result with actionable warning."""
        msg = f"Insufficient fixing observations for {benchmark_id.value}: {count} < {_MIN_PANEL_ROWS}."
        return DataResult(
            data=None,
            status=DataStatus.UNAVAILABLE,
            source=DataSourceType.DAO_DATABASE.value,
            missing=("fixing",),
            warnings=(DataWarning(code="FIXING_DATA_UNAVAILABLE", message=msg, severity="critical"),),
        )

    def load_historical_panel(
        self,
        benchmark_id: BenchmarkId,
        start_date: datetime.date,
        end_date: datetime.date,
        *,
        policy: AccessPolicy = AccessPolicy.BACKTEST,
        allow_curve_proxy: bool = False,
    ) -> DataResult[pd.DataFrame]:
        """Load historical panel via SQL -> Parquet -> governed Bloomberg (non-BACKTEST)."""
        sql_df = self._read_canonical_sql(benchmark_id, start_date, end_date, allow_curve_proxy=allow_curve_proxy)
        pq_df = self._read_parquet_cache(benchmark_id, start_date, end_date)
        merged = _merge_frames(sql_df, pq_df)
        source = DataSourceType.DAO_DATABASE.value if sql_df is not None else DataSourceType.PARQUET_CACHE.value
        valid_cnt = int(merged["fixing"].notna().sum()) if (merged is not None and "fixing" in merged.columns) else 0
        if valid_cnt < _MIN_PANEL_ROWS and policy != AccessPolicy.BACKTEST:
            bbg_df = self._fetch_bbg_history(benchmark_id, start_date, end_date)
            if bbg_df is not None and not bbg_df.empty:
                merged = _merge_frames(merged, bbg_df)
                source = DataSourceType.BLOOMBERG_XBBG.value
        if merged is None or "fixing" not in merged.columns:
            return self._build_unavailable(benchmark_id, 0)
        panel = self._normalize_panel(benchmark_id, merged)
        if len(panel) < _MIN_PANEL_ROWS:
            return self._build_unavailable(benchmark_id, len(panel))
        missing = tuple(c for c in ("policy_rate", "us_sofr", "spot_fx", "fwd_points") if c not in panel.columns or panel[c].isna().all())
        proxied = bool(panel.pop("_curve_proxied").any()) if "_curve_proxied" in panel.columns else False
        status = DataStatus.DEGRADED if (missing or proxied) else DataStatus.VALID
        warnings: List[DataWarning] = []
        if missing:
            warnings.append(DataWarning(code="PARTIAL_FEATURES", message=f"Missing columns: {', '.join(missing)}", severity="warning"))
        if proxied:
            warnings.append(DataWarning(code="CURVE_PROXIED_FIXING", message="Fixing proxied from OIS curve_objects", severity="warning"))
        return DataResult(data=panel, status=status, source=source, coverage=1.0, missing=missing, warnings=tuple(warnings))

    def _fetch_public_benchmark_feed(
        self,
        benchmark_id: BenchmarkId,
        start_date: datetime.date,
        end_date: datetime.date,
    ) -> pd.DataFrame:
        """Fetch benchmark-specific public central bank history."""
        if benchmark_id in (BenchmarkId.HIBOR_ON, BenchmarkId.HIBOR_1M):
            df = fetch_hkma_daily_liquidity(start_date, end_date)
            if df.empty:
                return df
            fix_col = "hibor_overnight" if benchmark_id == BenchmarkId.HIBOR_ON else "hibor_fixing_1m"
            out = df.copy()
            if fix_col in out.columns:
                out["fixing"] = out[fix_col]
            if "disc_win_base_rate" in out.columns:
                out["policy_rate"] = out["disc_win_base_rate"]
            return out
        if benchmark_id == BenchmarkId.SORA_ON:
            df = fetch_mas_sora_history(start_date, end_date)
            if not df.empty and "mas_bill_4w" in df.columns:
                df["policy_rate"] = df["mas_bill_4w"]
            return df
        return fetch_bot_thor_history(start_date, end_date)

    def backfill(
        self,
        benchmark_id: BenchmarkId,
        start_date: datetime.date,
        end_date: datetime.date,
        *,
        include_bbg: bool = False,
    ) -> DataResult[pd.DataFrame]:
        """Backfill public feeds + canonical SQL FX/OIS (+ optional BBG) to Parquet cache."""
        pub_df = self._fetch_public_benchmark_feed(benchmark_id, start_date, end_date)
        sofr_df = fetch_fred_rate_csv("SOFR", start_date, end_date)
        if not sofr_df.empty and "sofr" in sofr_df.columns:
            sofr_df = sofr_df.rename(columns={"sofr": "us_sofr"})
        sql_df = self._read_canonical_sql(benchmark_id, start_date, end_date)
        merged = _merge_frames(pub_df, sql_df)
        merged = _merge_frames(merged, sofr_df)
        if include_bbg:
            merged = _merge_frames(merged, self._fetch_bbg_history(benchmark_id, start_date, end_date))
        if merged is None or "fixing" not in merged.columns:
            return self._build_unavailable(benchmark_id, 0)
        panel = self._normalize_panel(benchmark_id, merged)
        if len(panel) < _MIN_PANEL_ROWS:
            return self._build_unavailable(benchmark_id, len(panel))
        self._write_parquet_cache(benchmark_id, panel)
        missing = tuple(c for c in ("policy_rate", "us_sofr", "spot_fx", "fwd_points") if c not in panel.columns or panel[c].isna().all())
        status = DataStatus.DEGRADED if missing else DataStatus.VALID
        warns = (DataWarning(code="PARTIAL_FEATURES", message=f"Missing columns: {', '.join(missing)}", severity="warning"),) if missing else ()
        return DataResult(data=panel, status=status, source=DataSourceType.PARQUET_CACHE.value, coverage=1.0, missing=missing, warnings=warns)

    def get_historical_fixings(
        self,
        benchmark_id: BenchmarkId,
        start_date: datetime.date,
        end_date: datetime.date,
    ) -> pd.DataFrame:
        """Backward-compatible accessor delegating to load_historical_panel."""
        res = self.load_historical_panel(benchmark_id, start_date, end_date, policy=AccessPolicy.BACKTEST)
        if res.status == DataStatus.UNAVAILABLE or res.data is None:
            msg = res.warnings[0].message if res.warnings else "Data unavailable"
            logger.warning("get_historical_fixings unavailable for %s: %s", benchmark_id.value, msg)
            empty = pd.DataFrame()
            empty.attrs["data_status"] = DataStatus.UNAVAILABLE.value
            empty.attrs["warnings"] = [w.message for w in res.warnings]
            return empty
        res.data.attrs["data_status"] = res.status.value
        res.data.attrs["warnings"] = [w.message for w in res.warnings]
        return res.data

    def get_intraday_trades(
        self,
        benchmark_id: BenchmarkId,
        trade_date: datetime.date,
        up_to_time: Optional[datetime.time] = None,
    ) -> List[TradePrint]:
        """Load genuine recorded trade prints from local storage; returns [] if absent."""
        tape_path = self.cache_dir / "trades" / f"{benchmark_id.value.lower()}_{trade_date.isoformat()}.parquet"
        if not tape_path.exists():
            return []
        try:
            df = pd.read_parquet(tape_path)
            trades: List[TradePrint] = []
            for idx, row in df.iterrows():
                ts = pd.Timestamp(row["timestamp"]).to_pydatetime()
                if up_to_time is not None and ts.time() > up_to_time:
                    continue
                trades.append(TradePrint(
                    trade_id=str(row.get("trade_id", f"{benchmark_id.value}_{idx}")),
                    timestamp=ts,
                    benchmark_id=benchmark_id,
                    rate=float(row["rate"]),
                    volume=float(row["volume"]),
                ))
            trades.sort(key=lambda t: t.timestamp)
            return trades
        except Exception as exc:
            logger.warning("Failed loading trade tape %s: %s", tape_path, exc)
            return []

    def get_market_observation(
        self,
        benchmark_id: BenchmarkId,
        as_of: datetime.datetime,
    ) -> Optional[MarketObservation]:
        """Build point-in-time MarketObservation from real canonical/cached history, or None."""
        end_d = as_of.date()
        start_d = end_d - datetime.timedelta(days=60)
        res = self.load_historical_panel(benchmark_id, start_d, end_d, policy=AccessPolicy.ANALYSIS)
        if res.status == DataStatus.UNAVAILABLE or res.data is None or res.data.empty:
            logger.warning("Market observation unavailable for %s as of %s", benchmark_id.value, end_d)
            return None
        df = res.data.loc[res.data.index <= pd.Timestamp(end_d)]
        if df.empty:
            return None
        last = df.iloc[-1]
        prior_rows = df.loc[df.index < pd.Timestamp(end_d)]
        prior_fix = float(prior_rows["fixing"].iloc[-1]) if not prior_rows.empty else float(last["fixing"])
        spread = df["spread"].dropna() if "spread" in df.columns else pd.Series(dtype=float)
        vol5 = float(spread.tail(5).std()) if len(spread) >= 2 else 0.05
        vol20 = float(spread.tail(20).std()) if len(spread) >= 2 else 0.05
        return MarketObservation(
            benchmark_id=benchmark_id,
            timestamp=as_of,
            policy_rate=float(last.get("policy_rate", prior_fix)),
            us_sofr=float(last.get("us_sofr", prior_fix)),
            prior_fixing=prior_fix,
            spot_fx=float(last.get("spot_fx", 1.0)),
            forward_points=float(last.get("fwd_points", 0.0)),
            forward_tenor_days=int(last.get("fwd_tenor_days", 30 if benchmark_id == BenchmarkId.HIBOR_1M else 1)),
            liquidity_metric=float(last.get("liquidity_metric", 0.0)),
            day_of_week=end_d.weekday(),
            is_month_end=bool(last.get("is_month_end", False)),
            is_quarter_end=bool(last.get("is_quarter_end", False)),
            days_to_month_end=max(0, 30 - end_d.day),
            realized_vol_5d=0.05 if pd.isna(vol5) else vol5,
            realized_vol_20d=0.05 if pd.isna(vol20) else vol20,
        )
