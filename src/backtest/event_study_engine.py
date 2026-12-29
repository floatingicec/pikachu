# -*- coding: utf-8 -*-
import pandas as pd
import numpy as np
import copy
import hashlib
import inspect
import json
import os
import re
import time
from datetime import date, datetime, timedelta, timezone
import logging
from zoneinfo import ZoneInfo

# Overlapping/importing existing modules
from src.data.s_data_analysis import s_data_analysis
from src.data import dao, unified_dao
from src.data.access.context import get_current_context, snapshot_context
from src.data.access.requests import DatasetRequest
from src.data.access.types import AccessPolicy
from src.backtest.pit_clock import (
    CLOCK_ASIA_CLOSE,
    CLOCK_LONDON_CLOSE,
    CLOCK_NY_CLOSE,
    DecisionClock,
    needs_cross_tz_lag,
)
from src.backtest.pnl_vector import RollDataRequiredError, RollSpec, interval_roll_bps

# Try importing quantstats for world-class metrics, fallback to local computations
try:
    import quantstats as qs
    HAS_QS = True
except ImportError:
    HAS_QS = False

logger = logging.getLogger(__name__)

_EVENT_STUDY_CACHE_DIR = os.path.abspath(os.path.join(".dash_cache", "event_study"))
_MEMORY_CACHE: dict[str, tuple[dict, float]] = {}
_TENOR_RE = re.compile(r"(\d+(?:\.\d+)?)\s*Y|GT(\d+)|(\d+)YR", re.IGNORECASE)
_TENOR_MONTH_RE = re.compile(r"(\d+(?:\.\d+)?)\s*M(?:O)?(?![A-Z0-9])", re.IGNORECASE)
_INDEXER_TOLERANCE = pd.Timedelta(days=10)


def _infer_rates_tenor_years(ticker: str) -> float:
    """Infer benchmark maturity in years from rates ticker symbol."""
    t_up = str(ticker or "").upper()
    match = _TENOR_RE.search(t_up)
    if match:
        for grp in match.groups():
            if grp is not None:
                val = float(grp)
                if 0.25 <= val <= 50.0:
                    return val
    m_match = _TENOR_MONTH_RE.search(t_up)
    if m_match:
        val = float(m_match.group(1)) / 12.0
        if 0.05 <= val <= 50.0:
            return val
    return 5.0


def _resolve_rates_duration_convexity(
    ticker: str, entry_yield_pct: float
) -> tuple[float, float]:
    """Compute exact semi-annual par-bond modified duration and convexity."""
    tenor = _infer_rates_tenor_years(ticker)
    y = max(1e-4, float(entry_yield_pct) / 100.0)
    n_periods = max(1.0, tenor * 2.0)
    half_y = y / 2.0
    disc_n = (1.0 + half_y) ** (-n_periods)
    mod_dur = (1.0 - disc_n) / y
    convexity = (2.0 / (y * y)) * (1.0 - disc_n) - (2.0 * tenor) / (
        y * ((1.0 + half_y) ** (n_periods + 1.0))
    )
    return float(max(0.1, mod_dur)), float(max(0.0, convexity))


def _rates_price_return_bps(
    curr_yield_pct: float,
    entry_yield_pct: float,
    mod_dur: float,
    convexity: float,
    dir_coef: float,
) -> float:
    """Convert yield move (percentage points) into DV01 + convexity price return in bps."""
    dy = (float(curr_yield_pct) - float(entry_yield_pct)) / 100.0
    price_ret = (-mod_dur * dy + 0.5 * convexity * (dy ** 2)) * float(dir_coef)
    return float(price_ret * 10000.0)

_ROLL_CLOCK_PRESETS: dict[str, DecisionClock] = {
    "9am_london": DecisionClock("LONDON_9AM", 9, 0, "Europe/London"),
    "4pm_london": CLOCK_LONDON_CLOSE,
    "london_close": CLOCK_LONDON_CLOSE,
    "5pm_ny": CLOCK_NY_CLOSE,
    "ny_close": CLOCK_NY_CLOSE,
    "asia_close": CLOCK_ASIA_CLOSE,
    "4pm_hk": CLOCK_ASIA_CLOSE,
    "4pm_asia": CLOCK_ASIA_CLOSE,
    "16:30": DecisionClock("CUT_1630", 16, 30, "Asia/Hong_Kong"),
}


def _resolve_roll_clock(roll_time_cut: str | DecisionClock | None) -> DecisionClock:
    """Map roll_time_cut string or preset to a timezone-aware DecisionClock."""
    if isinstance(roll_time_cut, DecisionClock):
        return roll_time_cut
    key = str(roll_time_cut or "5pm_ny").strip().lower()
    if key in _ROLL_CLOCK_PRESETS:
        return _ROLL_CLOCK_PRESETS[key]
    if ":" in key and len(key) <= 5:
        hour_s, min_s = key.split(":", 1)
        return DecisionClock(f"CUT_{key.replace(':', '')}", int(hour_s), int(min_s), "Asia/Hong_Kong")
    return CLOCK_NY_CLOSE


def _to_utc_datetime(value: object) -> datetime:
    """Convert datetime/Timestamp/ISO string to a timezone-aware UTC datetime."""
    dt = value.to_pydatetime() if isinstance(value, pd.Timestamp) else value
    if not isinstance(dt, datetime):
        dt = pd.Timestamp(dt).to_pydatetime()  # type: ignore[arg-type]
    if dt.tzinfo is None or dt.utcoffset() is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _resolve_snapshot_cutoff_from_dao(ctx: object, dao_client: object) -> datetime | None:
    """Resolve active context pinned snapshot_id to its manifest UTC created_at cutoff."""
    if ctx is None:
        return None
    snaps = getattr(ctx, "requested_snapshots", None) or getattr(ctx, "resolved_snapshots", None)
    if not snaps:
        return None
    snap_id = snaps.get("market.daily_prices") or next(iter(snaps.values()), None)
    if not snap_id or dao_client is None:
        return None
    comps = getattr(dao_client, "_components", None)
    if comps is None and hasattr(dao_client, "_get_components"):
        try:
            comps = dao_client._get_components()
        except Exception:
            comps = None
    if comps is None:
        return None
    for holder in (getattr(comps, "query", None), getattr(getattr(comps, "datasets", None), "_repository", None)):
        store = getattr(holder, "_snapshot_store", None)
        if store is not None and hasattr(store, "resolve"):
            try:
                manifest = store.resolve(snap_id)
                if manifest is not None and getattr(manifest, "created_at", None) is not None:
                    return _to_utc_datetime(manifest.created_at)
            except Exception:
                continue
    return None


def _resolve_context_cutoff(ctx: object, dao_client: object = None) -> datetime | None:
    """Return active context knowledge_cutoff or resolved pinned snapshot cutoff."""
    if ctx is None:
        return None
    ctx_cutoff = getattr(ctx, "knowledge_cutoff", None)
    if ctx_cutoff is not None:
        return _to_utc_datetime(ctx_cutoff)
    return _resolve_snapshot_cutoff_from_dao(ctx, dao_client)


def _resolve_knowledge_cutoff(
    end=None,
    simulation_date=None,
    knowledge_cutoff: datetime | None = None,
    dao_client: object = None,
) -> datetime:
    """Resolve timezone-aware UTC knowledge_cutoff from explicit arg, context, simulation_date, or end."""
    if knowledge_cutoff is not None:
        return _to_utc_datetime(knowledge_cutoff)
    if simulation_date is None:
        ctx_cutoff = _resolve_context_cutoff(get_current_context(), dao_client=dao_client)
        if ctx_cutoff is not None:
            return ctx_cutoff
    if simulation_date is not None:
        if isinstance(simulation_date, datetime):
            return _to_utc_datetime(simulation_date)
        if isinstance(simulation_date, str) and any(ch in simulation_date for ch in ("T", ":", " ")):
            return _to_utc_datetime(simulation_date)
        d = pd.Timestamp(simulation_date).date()
        return datetime(d.year, d.month, d.day, 23, 59, 59, tzinfo=timezone.utc)
    if end is not None:
        d = pd.Timestamp(end).date()
        return datetime(d.year, d.month, d.day, 23, 59, 59, tzinfo=timezone.utc)
    return datetime.now(timezone.utc)


def _clone_study_result(out: dict) -> dict:
    """Return a deep copy of study results and DataFrames to prevent cache aliasing."""
    cloned = {
        k: (v.copy(deep=True) if isinstance(v, pd.DataFrame) else copy.deepcopy(v))
        for k, v in out.items()
        if k != "pnl_vectors"
    }
    if "pnl_vectors" in out:
        cloned["pnl_vectors"] = [
            v.copy(deep=True) if isinstance(v, pd.DataFrame) else copy.deepcopy(v)
            for v in out["pnl_vectors"]
        ]
    return cloned


def _build_study_cache_payload(
    asset_class: str,
    ticker: str,
    trigger_dates: list,
    direction: str,
    holding_months: int,
    roll_clock: DecisionClock,
    roll_mode: str,
    roll_value_bps: float | None,
    pre_event_days: int,
    sim_cap: date,
    cutoff: datetime,
    ctx: object,
) -> dict:
    """Build deterministic PIT-aware cache key payload."""
    snaps = getattr(ctx, "requested_snapshots", None) if ctx is not None else None
    snap_items = sorted(snaps.items()) if snaps else []
    return {
        "v": 3,
        "ac": str(asset_class or "").lower(),
        "t": str(ticker or "").upper(),
        "dates": sorted(str(d) for d in trigger_dates),
        "dir": str(direction or "long").lower(),
        "h": int(holding_months or 3),
        "roll_clock": [roll_clock.name, roll_clock.hour, roll_clock.minute, roll_clock.tz_name],
        "mode": str(roll_mode or "legacy"),
        "val": float(roll_value_bps or 0.0),
        "pre": int(pre_event_days or 0),
        "sim_cap": sim_cap.isoformat(),
        "cutoff": cutoff.isoformat(),
        "snapshot_ids": snap_items,
    }


def _effective_trigger_date(
    trig_dt: pd.Timestamp,
    spot_symbol: str,
    roll_clock: DecisionClock,
) -> tuple[pd.Timestamp, bool]:
    """Shift post-cutoff event releases or cross-TZ market closes by +1 business day."""
    event_after_cutoff = False
    if trig_dt.tzinfo is not None:
        trig_local = trig_dt.tz_convert(roll_clock.tz_name)
        base_day = trig_local.tz_localize(None).normalize()
        event_utc = trig_dt.tz_convert(timezone.utc).to_pydatetime()
        event_after_cutoff = event_utc > roll_clock.cutoff_utc(base_day.date())
    else:
        base_day = trig_dt.normalize()
        if trig_dt.hour != 0 or trig_dt.minute != 0 or trig_dt.second != 0:
            local_dt = datetime(
                base_day.year, base_day.month, base_day.day,
                trig_dt.hour, trig_dt.minute, trig_dt.second,
                tzinfo=ZoneInfo(roll_clock.tz_name),
            )
            event_after_cutoff = local_dt.astimezone(timezone.utc) > roll_clock.cutoff_utc(base_day.date())
    market_after_cutoff = needs_cross_tz_lag(spot_symbol, roll_clock, ref_date=base_day.date())
    if event_after_cutoff or market_after_cutoff:
        return (base_day + pd.offsets.BDay(1)).normalize(), True
    return base_day, False


def _load_dataset_backtest(dao_client, dataset_id: str, filters: dict, cutoff: datetime):
    req = DatasetRequest(
        dataset_id=dataset_id,
        filters=filters,
        policy=AccessPolicy.BACKTEST,
        knowledge_cutoff=cutoff,
    )
    load_fn = dao_client.datasets.load
    params = inspect.signature(load_fn).parameters
    accepts_kwargs = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
    if accepts_kwargs or "request" in params or "policy" in params:
        return load_fn(req)
    with snapshot_context(policy=AccessPolicy.BACKTEST, knowledge_cutoff=cutoff):
        return load_fn(dataset_id, filters=filters)

class EventStudyEngine:
    """
    World-Class Multi-Asset Event Study Trade Valuation Engine.
    Values trade paths including Spot returns and custom Carry/Roll curves.
    """
    def __init__(self, data_access=None):
        self._custom_dao = data_access is not None
        self._dao = data_access or dao
        self._unified_dao = self._dao

    @staticmethod
    def _normalize_history(frame: pd.DataFrame, symbol: str) -> pd.DataFrame:
        if frame is None or frame.empty:
            raise ValueError(f"History frame for {symbol} is empty.")
        if symbol in frame.columns:
            res = frame[[symbol]].copy()
            res.columns = ["close"]
            if not isinstance(res.index, pd.DatetimeIndex):
                res.index = pd.to_datetime(res.index)
            return res.dropna().sort_index()
        if (isinstance(frame.index, pd.DatetimeIndex) or frame.index.name in ("datetime", "trade_date")) and len(frame.columns) == 1:
            res = frame.copy()
            res.columns = ["close"]
            if not isinstance(res.index, pd.DatetimeIndex):
                res.index = pd.to_datetime(res.index)
            return res.dropna().sort_index()
        date_column = "trade_date" if "trade_date" in frame.columns else ("datetime" if "datetime" in frame.columns else None)
        if date_column is not None:
            normalized = frame.copy()
            if "symbol" in normalized.columns:
                sym_matches = normalized[normalized["symbol"] == symbol]
                if not sym_matches.empty:
                    normalized = sym_matches
            close_col = next((c for c in ("close_price", "close", "price", "value", "rate", "sett_price") if c in normalized.columns), None)
            if close_col:
                normalized[date_column] = pd.to_datetime(normalized[date_column])
                return normalized.rename(columns={date_column: "datetime", close_col: "close"}).set_index("datetime").sort_index()[["close"]].dropna()
        raise ValueError(f"Unified DAO history format unrecognized for {symbol}.")

    def _market_history(
        self,
        symbol: str,
        start,
        end,
        *,
        knowledge_cutoff: datetime | None = None,
    ) -> tuple[pd.DataFrame, list[str]]:
        cutoff = _resolve_knowledge_cutoff(end=end, knowledge_cutoff=knowledge_cutoff)
        try:
            kwargs = {
                "symbols": (symbol,),
                "start": start,
                "end": end,
                "fields": ("close_price",),
                "policy": AccessPolicy.BACKTEST,
                "knowledge_cutoff": cutoff,
            }
            result = self._unified_dao.market.history(**kwargs)
            frame = result.data if getattr(result, "data", None) is not None and not getattr(result.data, "empty", True) else None
            if frame is None or frame.empty:
                return pd.DataFrame(), [warning.message for warning in getattr(result, "warnings", ())]
            warnings = [warning.message for warning in getattr(result, "warnings", ())]
            return self._normalize_history(frame, symbol), warnings
        except Exception as e:
            return pd.DataFrame(), [str(e)]

    def _resolve_symbol(self, asset_class: str, ticker: str) -> str:
        spot_symbol, _ = self._get_table_names(asset_class, ticker)
        return spot_symbol

    def _get_table_names(self, asset_class: str, ticker: str) -> tuple[str, str | None]:
        """
        Maps standard asset class ticker keys to database tables: (Spot Table, Roll/Fwd Table)
        """
        ac = (asset_class or "").lower()
        t = (ticker or "").upper().strip()

        if ac == "fx":
            mapping = {
                "DXY": ("DXY Index", None),
                "DXY INDEX": ("DXY Index", None),
                "EURUSD": ("EURUSD Curncy", "fx_carry"),
                "GBPUSD": ("GBPUSD Curncy", "fx_carry"),
                "USDJPY": ("USDJPY Curncy", "fx_carry"),
                "AUDUSD": ("AUDUSD Curncy", "fx_carry"),
                "NZDUSD": ("NZDUSD Curncy", "fx_carry"),
                "USDCNH": ("USDCNH Curncy", "fx_carry"),
                "USDCAD": ("USDCAD Curncy", "fx_carry"),
                "USDCHF": ("USDCHF Curncy", "fx_carry"),
                "USDSGD": ("USDSGD Curncy", "fx_carry"),
                "USDKRW": ("USDKRW Curncy", "fx_carry"),
                "USDILS": ("USDILS Curncy", "fx_carry"),
                "USDTHB": ("USDTHB Curncy", "fx_carry"),
            }
            if t in mapping:
                return mapping[t]
            if len(t) == 3 and t.isalpha():
                return (f"{t} Index", None)
            return (f"{t} Curncy", "fx_carry")
            
        elif ac == "commodities":
            mapping = {
                "GOLD": ("GC1 Comdty", None),
                "XAUUSD": ("XAU Curncy", None),
                "SILVER": ("SI1 Comdty", None),
                "COPPER": ("HG1 Comdty", None),
                "ALUMINUM": ("LA1 Comdty", None),
                "CO2": ("MO1 Comdty", None)
            }
            return mapping.get(t, ("GC1 Comdty", None))

        elif ac == "rates":
            mapping = {
                "USGG10YR": ("USGG10YR Index", None),
                "US10Y": ("USGG10YR Index", None),
                "USGG2YR": ("USGG2YR Index", None),
                "US2Y": ("USGG2YR Index", None),
                "GT10": ("GT10 Govt", None)
            }
            return mapping.get(t, (f"{t} Index", None))

        elif ac == "equities":
            mapping = {
                "SPX": ("SPX Index", None),
                "NASDAQ": ("CCMP Index", None),
                "NDX": ("NDX Index", None),
                "HSI": ("HSI Index", None),
                "KOSPI": ("KOSPI Index", None)
            }
            return mapping.get(t, (f"{t} Index", None))

        return (f"{t} Curncy", None)

    @staticmethod
    def _normalize_fx_ticker(asset_class: str, ticker: str) -> tuple[str | None, str | None]:
        raw_ticker = str(ticker or "").upper().replace("/", "").strip()
        if raw_ticker.endswith(" INDEX"):
            norm = raw_ticker[:-6].strip()
        elif raw_ticker.endswith(" CURNCY"):
            norm = raw_ticker[:-7].strip()
        else:
            norm = raw_ticker
        if (asset_class or "").lower() == "fx":
            if len(norm) not in (3, 6) or not norm.isalpha():
                return None, (
                    f"FX pair {ticker!r} was not found: use a six-letter pair "
                    "such as USDJPY or a 3-letter FX index such as DXY."
                )
            return norm, None
        return ticker, None

    @staticmethod
    def _deserialize_cached_study(raw: dict) -> dict:
        out = dict(raw)
        out["results_df"] = pd.DataFrame(raw.get("results_df", []))
        vectors = []
        for rows in raw.get("pnl_vectors", []):
            if not rows:
                vectors.append(pd.DataFrame())
                continue
            df_v = pd.DataFrame(rows)
            if "date" in df_v.columns:
                df_v["date"] = pd.to_datetime(df_v["date"])
                df_v = df_v.set_index("date", drop=False).rename_axis("date_index")
            vectors.append(df_v)
        out["pnl_vectors"] = vectors
        return out

    def _get_cached_study(self, cache_payload: dict) -> tuple[str | None, dict | None]:
        if self._custom_dao:
            return None, None
        try:
            from src.backtest.manifest import CACHE_SCHEMA_VERSION, build_versioned_cache_key, compute_config_hash

            cfg_hash = compute_config_hash(cache_payload)
            pub_ts = str(cache_payload.get("simulation_date") or cache_payload.get("cutoff") or "")
            cache_key = build_versioned_cache_key(cfg_hash, pub_ts, CACHE_SCHEMA_VERSION)
            if cache_key in _MEMORY_CACHE:
                cached_res, ts = _MEMORY_CACHE[cache_key]
                if time.time() - ts < 86400:
                    return cache_key, _clone_study_result(cached_res)
            cache_file = os.path.join(_EVENT_STUDY_CACHE_DIR, f"{cache_key}.json")
            if os.path.exists(cache_file) and (time.time() - os.path.getmtime(cache_file) < 86400):
                with open(cache_file, "r", encoding="utf-8") as f:
                    cached_res = self._deserialize_cached_study(json.load(f))
                _MEMORY_CACHE[cache_key] = (_clone_study_result(cached_res), time.time())
                return cache_key, _clone_study_result(cached_res)
            return cache_key, None
        except Exception:
            return None, None

    @staticmethod
    def _save_cached_study(cache_key: str | None, out: dict) -> None:
        if not cache_key:
            return
        try:
            from src.backtest.manifest import CACHE_SCHEMA_VERSION, sanitize_strict_json

            _MEMORY_CACHE[cache_key] = (_clone_study_result(out), time.time())
            os.makedirs(_EVENT_STUDY_CACHE_DIR, exist_ok=True)
            cache_file = os.path.join(_EVENT_STUDY_CACHE_DIR, f"{cache_key}.json")
            tmp_file = f"{cache_file}.{os.getpid()}.tmp"
            payload = dict(out)
            payload["schema_version"] = CACHE_SCHEMA_VERSION
            res_df = out.get("results_df")
            if isinstance(res_df, pd.DataFrame) and not res_df.empty:
                try:
                    res_df.to_parquet(os.path.join(_EVENT_STUDY_CACHE_DIR, f"{cache_key}.results.parquet"), index=False)
                except Exception:
                    pass
            payload["results_df"] = res_df.to_dict(orient="records") if isinstance(res_df, pd.DataFrame) else []
            payload["pnl_vectors"] = [
                v.to_dict(orient="records") for v in out.get("pnl_vectors", [])
            ]
            with open(tmp_file, "w", encoding="utf-8") as f:
                json.dump(sanitize_strict_json(payload), f, allow_nan=False)
            os.replace(tmp_file, cache_file)
        except Exception:
            pass

    def _load_spot_history(
        self, spot_symbol: str, ticker: str, query_start, query_end, cutoff: datetime, warnings: list[str]
    ) -> tuple[pd.DataFrame, dict | None]:
        try:
            spot_df, spot_warnings = self._market_history(
                spot_symbol, query_start, query_end, knowledge_cutoff=cutoff
            )
            if spot_df.empty and str(ticker).upper() == "NDX":
                spot_df, spot_warnings = self._market_history(
                    "CCMP Index", query_start, query_end, knowledge_cutoff=cutoff
                )
            warnings.extend(spot_warnings)
        except Exception as e:
            logger.error("Unified DAO market history failed for %s: %s", spot_symbol, e)
            return pd.DataFrame(), {
                "success": False,
                "msg": f"Unified DAO market history is unavailable for {spot_symbol}. The event study is blocked.",
            }
        if spot_df.empty:
            return pd.DataFrame(), {
                "success": False,
                "msg": f"Unified DAO returned no spot history for {spot_symbol}. The event study is blocked.",
            }
        return spot_df, None

    def _load_fx_carry(
        self, ticker: str, query_start, query_end, cutoff: datetime, requested_roll_mode: str, warnings: list[str]
    ) -> tuple[pd.DataFrame, dict | None]:
        try:
            carry_result = _load_dataset_backtest(
                self._unified_dao, "analytics.fx_carry.history", {"start_date": query_start}, cutoff
            )
            carry_df = carry_result.require_usable().copy()
            warnings.extend(warning.message for warning in carry_result.warnings)
            if "pair" in carry_df.columns:
                carry_df = carry_df[carry_df["pair"] == ticker]
            if "analysis_date" not in carry_df.columns or "carry_bps" not in carry_df.columns:
                raise ValueError("carry history requires analysis_date and carry_bps columns")
            carry_df["analysis_date"] = pd.to_datetime(carry_df["analysis_date"])
            carry_df = carry_df.set_index("analysis_date").sort_index()
            carry_df = carry_df[carry_df.index <= pd.Timestamp(query_end)]
            return carry_df, None
        except Exception as e:
            logger.warning("Unified DAO carry history failed for %s: %s", ticker, e)
            if requested_roll_mode == "canonical_annualized_bps":
                return pd.DataFrame(), {
                    "success": False,
                    "msg": f"Requested canonical roll data is unavailable for {ticker}; the event study was not run.",
                }
            warnings.append(f"Carry history is unavailable for {ticker}; legacy roll P&L is excluded.")
            return pd.DataFrame(), None

    def _load_carry_history(
        self, ac: str, ticker: str, spot_df: pd.DataFrame, fwd_symbol: str | None,
        query_start, query_end, cutoff: datetime, requested_roll_mode: str, warnings: list[str],
    ) -> tuple[pd.DataFrame, dict | None]:
        load_market_roll = requested_roll_mode in {"legacy", "canonical_annualized_bps"}
        if not load_market_roll or fwd_symbol is None:
            return pd.DataFrame(), None
        if ac == "fx":
            return self._load_fx_carry(ticker, query_start, query_end, cutoff, requested_roll_mode, warnings)
        if ac in {"commodities", "equities", "rates"}:
            try:
                fwd_df, fwd_warnings = self._market_history(
                    fwd_symbol, query_start, query_end, knowledge_cutoff=cutoff
                )
                warnings.extend(fwd_warnings)
                aligned = spot_df.join(fwd_df, lsuffix="_spot", rsuffix="_fwd").dropna()
                aligned["carry_bps"] = ((aligned["close_spot"] - aligned["close_fwd"]) / aligned["close_spot"]) * 365.0 * 100.0
                return aligned[["carry_bps"]].rename_axis("analysis_date"), None
            except Exception as e:
                logger.warning("Unified DAO futures roll failed for %s: %s", ticker, e)
                if requested_roll_mode == "canonical_annualized_bps":
                    return pd.DataFrame(), {
                        "success": False,
                        "msg": f"Requested canonical forward/roll data is unavailable for {ticker}; the event study was not run.",
                    }
                warnings.append(f"Forward history is unavailable for {ticker}; legacy roll P&L is excluded.")
        return pd.DataFrame(), None

    @staticmethod
    def _build_roll_spec(
        requested_roll_mode: str, roll_value_bps: float | None, roll_time_cut: str,
        ticker: str, carry_df: pd.DataFrame, spot_df: pd.DataFrame, warnings: list[str],
    ) -> tuple[RollSpec | None, dict | None]:
        if requested_roll_mode == "canonical_annualized_bps" and carry_df.empty:
            return None, {
                "success": False,
                "msg": f"Requested canonical roll data is not configured for {ticker}; choose Spot only or a manual roll assumption.",
            }
        if requested_roll_mode in {"manual_annualized_bps", "annualized_bps"}:
            spec = RollSpec(mode="annualized_bps", value_bps=roll_value_bps, source="manual", strict=True, time_cut=roll_time_cut)
        elif requested_roll_mode in {"manual_daily_bps", "daily_bps"}:
            spec = RollSpec(mode="daily_bps", value_bps=roll_value_bps, source="manual", strict=True, time_cut=roll_time_cut)
        elif requested_roll_mode == "canonical_annualized_bps":
            carry_series = carry_df["carry_bps"]
            if not carry_series.empty and not spot_df.empty:
                last_carry_dt = carry_series.index.max()
                if spot_df.index.max() > last_carry_dt:
                    warnings.append(
                        f"Canonical carry history for {ticker} ends on {last_carry_dt.strftime('%Y-%m-%d')}; "
                        "carrying latest rate forward for subsequent trading days."
                    )
                carry_series = carry_series.reindex(carry_series.index.union(spot_df.index)).sort_index().ffill(limit=5)
            spec = RollSpec(mode="annualized_bps", series=carry_series, source=f"unified_dao:{ticker}:{roll_time_cut}", strict=True, time_cut=roll_time_cut)
        elif requested_roll_mode in {"none", "spot_only"}:
            spec = RollSpec.none()
        elif requested_roll_mode == "legacy":
            spec = (
                RollSpec(mode="annualized_bps", series=carry_df["carry_bps"], source=f"unified_dao:{ticker}:legacy", strict=False, time_cut=roll_time_cut)
                if not carry_df.empty and "carry_bps" in carry_df.columns
                else RollSpec.none()
            )
        else:
            return None, {"success": False, "msg": f"Unsupported roll mode: {requested_roll_mode}."}
        if spec.normalized_mode() != "none" and spec.value_bps is None and spec.series is None:
            return None, {"success": False, "msg": "The selected manual roll mode requires a roll value in basis points."}
        return spec, None

    @staticmethod
    def _build_path_metrics(
        holding_dates: pd.DatetimeIndex, spot_path: np.ndarray, path_roll_bps: pd.Series,
        entry_spot: float, is_rates: bool, mod_dur: float, dir_coef: float,
        convexity: float = 0.0,
    ) -> tuple[list[float], list[float], list[float], float]:
        path_returns, cumulative_spot_path, cumulative_roll_path = [], [], []
        cum_carry_bps = 0.0
        for k in range(len(holding_dates)):
            curr_spot = spot_path[k]
            if is_rates:
                spot_ret_bps = _rates_price_return_bps(curr_spot, entry_spot, mod_dur, convexity, dir_coef)
            else:
                spot_ret_bps = ((curr_spot - entry_spot) / entry_spot) * 10000.0 * dir_coef
            if k > 0:
                cum_carry_bps += float(path_roll_bps.iloc[k]) * dir_coef
            path_returns.append(spot_ret_bps + cum_carry_bps)
            cumulative_spot_path.append(spot_ret_bps)
            cumulative_roll_path.append(cum_carry_bps)
        return path_returns, cumulative_spot_path, cumulative_roll_path, cum_carry_bps

    @staticmethod
    def _build_pnl_vector(
        holding_dates: pd.DatetimeIndex, ticker: str, dir_coef: float, spot_path: np.ndarray,
        cumulative_spot_path: list[float], cumulative_roll_path: list[float], path_returns: list[float],
        roll_spec: RollSpec,
    ) -> pd.DataFrame:
        spot_cumulative = pd.Series(cumulative_spot_path, index=holding_dates)
        roll_cumulative = pd.Series(cumulative_roll_path, index=holding_dates)
        total_cumulative = pd.Series(path_returns, index=holding_dates)
        vec = pd.DataFrame({
            "date": holding_dates, "instrument": ticker, "position": dir_coef, "mark": spot_path,
            "daily_spot_pnl": spot_cumulative.diff().fillna(spot_cumulative.iloc[0]),
            "daily_carry_pnl": 0.0, "daily_curve_pnl": 0.0,
            "daily_roll_pnl": roll_cumulative.diff().fillna(roll_cumulative.iloc[0]),
            "daily_transaction_cost": 0.0, "daily_fx_conversion_pnl": 0.0, "daily_residual_pnl": 0.0,
            "daily_total_pnl": total_cumulative.diff().fillna(total_cumulative.iloc[0]),
            "cumulative_total_pnl": total_cumulative,
            "data_status": "SPOT_ONLY" if roll_spec.normalized_mode() == "none" else "COMPLETE",
            "roll_source": roll_spec.source, "pnl_unit": "bps",
        }, index=holding_dates)
        vec.index.name = "date_index"
        return vec

    @staticmethod
    def _build_symmetric_trajectory(
        trig_dt: pd.Timestamp, spot_df: pd.DataFrame, entry_idx: int, entry_spot: float,
        path_returns: list[float], pre_steps: int, max_len: int, is_rates: bool, mod_dur: float, dir_coef: float,
        convexity: float = 0.0,
    ) -> dict:
        if pre_steps > 0:
            pre_start_idx = max(0, entry_idx - pre_steps)
            pre_prices = spot_df.iloc[pre_start_idx:entry_idx]["close"].values
            if is_rates:
                pre_bps = [_rates_price_return_bps(p, entry_spot, mod_dur, convexity, dir_coef) for p in pre_prices]
            else:
                pre_bps = [((p - entry_spot) / entry_spot) * 10000.0 * dir_coef for p in pre_prices]
            if len(pre_bps) < pre_steps:
                pad_val = pre_bps[0] if pre_bps else 0.0
                pre_bps = [pad_val] * (pre_steps - len(pre_bps)) + pre_bps
        else:
            pre_bps = []
        post_bps = list(path_returns)
        if len(post_bps) < max_len:
            post_bps = post_bps + [post_bps[-1]] * (max_len - len(post_bps))
        else:
            post_bps = post_bps[:max_len]
        return {"label": trig_dt.strftime("%Y-%m-%d"), "year": str(trig_dt.year), "path_bps": pre_bps + post_bps}

    @staticmethod
    def _resolve_entry_exit_window(
        trig_dt: pd.Timestamp, spot_df: pd.DataFrame, spot_symbol: str,
        roll_clock: DecisionClock, holding_months: int, warnings: list[str],
    ):
        effective_dt, shifted = _effective_trigger_date(trig_dt, spot_symbol, roll_clock)
        if shifted:
            msg = f"Applied roll_time_cut={roll_clock.name}: shifted post-cutoff entry availability by +1 business day."
            if msg not in warnings:
                warnings.append(msg)
        try:
            entry_idx = spot_df.index.get_indexer([effective_dt], method="bfill", tolerance=_INDEXER_TOLERANCE)[0]
            if entry_idx < 0 or entry_idx >= len(spot_df):
                return None
            entry_date = spot_df.index[entry_idx]
            target_exit = entry_date + timedelta(days=holding_months * 30)
            exit_idx = spot_df.index.get_indexer([target_exit], method="ffill", tolerance=_INDEXER_TOLERANCE)[0]
        except Exception:
            return None
        if exit_idx <= entry_idx:
            return None
        return entry_idx, exit_idx, entry_date, spot_df.index[exit_idx]

    def _simulate_single_trigger(
        self, trig_date, spot_df: pd.DataFrame, spot_symbol: str, roll_clock: DecisionClock,
        roll_spec: RollSpec, asset_class: str, ticker: str, dir_coef: float,
        holding_months: int, pre_steps: int, max_len: int, warnings: list[str],
    ) -> tuple[dict | None, dict | None]:
        trig_dt = pd.to_datetime(trig_date)
        bounds = self._resolve_entry_exit_window(
            trig_dt, spot_df, spot_symbol, roll_clock, holding_months, warnings
        )
        if bounds is None:
            return None, None
        entry_idx, exit_idx, entry_date, exit_date = bounds
        entry_spot, exit_spot = float(spot_df.iloc[entry_idx]["close"]), float(spot_df.iloc[exit_idx]["close"])
        holding_dates = spot_df.index[entry_idx:exit_idx + 1]
        spot_path = spot_df.loc[holding_dates, "close"].values
        try:
            path_roll_bps = interval_roll_bps(pd.DatetimeIndex(holding_dates), pd.Series(1.0, index=holding_dates), roll_spec)
        except RollDataRequiredError as exc:
            return None, {"success": False, "msg": str(exc)}
        is_rates = (asset_class or "").lower() == "rates"
        mod_dur, convexity = _resolve_rates_duration_convexity(ticker, entry_spot) if is_rates else (0.0, 0.0)
        if is_rates and not any("ModDur" in w for w in warnings):
            warnings.append(f"Rates P&L for {ticker} computed via analytical ModDur ({mod_dur:.2f}y) + Convexity ({convexity:.1f}).")
        path_returns, cum_spot, cum_roll, cum_carry_bps = self._build_path_metrics(
            holding_dates, spot_path, path_roll_bps, entry_spot, is_rates, mod_dur, dir_coef, convexity=convexity
        )
        spot_ret_bps = _rates_price_return_bps(exit_spot, entry_spot, mod_dur, convexity, dir_coef) if is_rates else ((exit_spot - entry_spot) / entry_spot) * 10000.0 * dir_coef
        arr_p = np.asarray(path_returns, dtype=float)
        trade_max_dd = float(np.min(arr_p - np.maximum.accumulate(arr_p))) if len(arr_p) else 0.0
        total_ret_bps = spot_ret_bps + cum_carry_bps
        return {
            "path_returns": path_returns, "cum_spot": cum_spot, "cum_roll": cum_roll, "final_ret": total_ret_bps / 10000.0,
            "pnl_vector": self._build_pnl_vector(holding_dates, ticker, dir_coef, spot_path, cum_spot, cum_roll, path_returns, roll_spec),
            "trajectory": self._build_symmetric_trajectory(trig_dt, spot_df, entry_idx, entry_spot, path_returns, pre_steps, max_len, is_rates, mod_dur, dir_coef, convexity=convexity),
            "result_row": {
                "Trigger Date": trig_dt.strftime("%Y-%m-%d"), "Entry Date": entry_date.strftime("%Y-%m-%d"),
                "Exit Date": exit_date.strftime("%Y-%m-%d"), "Entry Spot": round(entry_spot, 4),
                "Exit Spot": round(exit_spot, 4), "Spot Return (%)": round(spot_ret_bps / 100.0, 2),
                "Roll Return (bps)": round(cum_carry_bps, 1), "Total Return (bps)": round(total_ret_bps, 1),
                "Max Drawdown (bps)": round(trade_max_dd, 1), "P&L Path": path_returns,
            },
        }, None

    @staticmethod
    def _compute_risk_stats(returns_series: pd.Series, max_len: int) -> tuple[float, float, float, float, float, float]:
        arr = pd.to_numeric(returns_series, errors="coerce").dropna().to_numpy(dtype=float)
        if len(arr) == 0:
            return 0.0, 0.0, 0.0, 0.0, 0.0, 1.0
        var_95 = float(np.percentile(arr, 5))
        tail = arr[arr <= var_95]
        cvar_95 = float(np.mean(tail)) if len(tail) > 0 else var_95
        avg_r = float(np.mean(arr))
        std_r = float(np.std(arr, ddof=1)) if len(arr) > 1 else 0.0
        ann_scale = float(np.sqrt(252.0 / float(max(1, int(max_len)))))
        sharpe = (avg_r / std_r) * ann_scale if std_r > 1e-12 else 0.0
        down_semi = float(np.sqrt(np.mean(np.minimum(arr, 0.0) ** 2)))
        sortino = (avg_r / down_semi) * ann_scale if down_semi > 1e-12 else 0.0
        win_rate = float(np.mean(arr > 0.0) * 100.0)
        pos_sum = float(np.sum(arr[arr > 0.0]))
        neg_sum = float(np.sum(arr[arr < 0.0]))
        pf = abs(pos_sum / neg_sum) if abs(neg_sum) > 1e-12 else (float("inf") if pos_sum > 0 else 1.0)
        return var_95, cvar_95, float(sharpe), float(sortino), win_rate, float(pf)

    def _aggregate_study_results(
        self, trades: list[dict], roll_spec: RollSpec, roll_time_cut: str,
        warnings: list[str], pre_steps: int, max_len: int,
    ) -> dict:
        df_results = pd.DataFrame([t["result_row"] for t in trades])
        std_paths, std_spots, std_rolls, std_dds = [], [], [], []
        for t in trades:
            p, sp, rp = t["path_returns"], t["cum_spot"], t["cum_roll"]
            if len(p) < max_len:
                p, sp, rp = p + [p[-1]] * (max_len - len(p)), sp + [sp[-1]] * (max_len - len(sp)), rp + [rp[-1]] * (max_len - len(rp))
            else:
                p, sp, rp = p[:max_len], sp[:max_len], rp[:max_len]
            arr = np.asarray(p, dtype=float)
            std_paths.append(p)
            std_spots.append(sp)
            std_rolls.append(rp)
            std_dds.append((arr - np.maximum.accumulate(arr)).tolist())
        trajs = [t["trajectory"] for t in trades]
        sym_matrix = np.array([item["path_bps"] for item in trajs])
        var_95, cvar_95, sharpe, sortino, win_rate, pf = self._compute_risk_stats(pd.Series([t["final_ret"] for t in trades]), max_len)
        tuw_vals = [sum(1 for d in dd if d < 0) / len(dd) * 100.0 for dd in std_dds if dd]
        return {
            "success": True, "data_source": "unified_dao",
            "roll_status": "SPOT_ONLY" if roll_spec.normalized_mode() == "none" else "COMPLETE",
            "roll_source": roll_spec.source, "roll_time_cut": roll_time_cut, "warnings": warnings,
            "results_df": df_results, "pnl_vectors": [t["pnl_vector"] for t in trades],
            "summary": {
                "Total Trades": len(df_results), "Hit Rate (%)": round(win_rate, 1),
                "Average Return (bps)": round(df_results["Total Return (bps)"].mean(), 1),
                "Max Return (bps)": round(df_results["Total Return (bps)"].max(), 1),
                "Min Return (bps)": round(df_results["Total Return (bps)"].min(), 1),
                "Sharpe Ratio": round(sharpe, 2),
                "Sortino Ratio": round(sortino, 2) if not np.isnan(sortino) else 0.0,
                "Profit Factor": round(pf, 2) if (not np.isnan(pf) and not np.isinf(pf)) else 1.0,
                "Historical VaR (95%, bps)": round(var_95 * 10000.0, 1),
                "CVaR (95%, bps)": round(cvar_95 * 10000.0, 1),
                "Time Under Water (%)": round(float(np.mean(tuw_vals)) if tuw_vals else 0.0, 1),
            },
            "avg_path": list(np.mean(std_paths, axis=0)), "avg_spot_path": list(np.mean(std_spots, axis=0)),
            "avg_roll_path": list(np.mean(std_rolls, axis=0)), "std_path": list(np.std(std_paths, axis=0)),
            "drawdown_path": np.mean(std_dds, axis=0).tolist(), "worst_drawdown_path": np.min(std_dds, axis=0).tolist(),
            "t_axis": list(range(-pre_steps, max_len)), "median_path": np.median(sym_matrix, axis=0).tolist(),
            "q25_path": np.percentile(sym_matrix, 25, axis=0).tolist(),
            "q75_path": np.percentile(sym_matrix, 75, axis=0).tolist(), "event_trajectories": trajs,
        }

    def _resolve_study_scope(
        self, trigger_dates: list, holding_months: int, pre_event_days: int, simulation_date,
    ) -> tuple[date, date, date, datetime, object]:
        parsed_dates = [pd.to_datetime(v) for v in trigger_dates]
        pre_buf = max(int(pre_event_days or 0) * 2 + 20, 10)
        query_start = (min(parsed_dates) - timedelta(days=pre_buf)).date()
        ctx = get_current_context()
        if simulation_date is not None:
            cutoff = _resolve_knowledge_cutoff(simulation_date=simulation_date, dao_client=self._unified_dao)
            sim_cap = cutoff.date()
            query_end = min((max(parsed_dates) + timedelta(days=holding_months * 30 + 10)).date(), sim_cap)
            return query_start, query_end, sim_cap, cutoff, ctx
        ctx_cutoff = _resolve_context_cutoff(ctx, dao_client=self._unified_dao)
        sim_cap = ctx_cutoff.date() if ctx_cutoff is not None else datetime.now(timezone.utc).date()
        query_end = min((max(parsed_dates) + timedelta(days=holding_months * 30 + 10)).date(), sim_cap)
        cutoff = ctx_cutoff if ctx_cutoff is not None else _resolve_knowledge_cutoff(
            end=query_end, simulation_date=None, dao_client=self._unified_dao
        )
        return query_start, query_end, sim_cap, cutoff, ctx

    def _prepare_study_inputs(
        self, asset_class: str, ticker: str, query_start: date, query_end: date,
        cutoff: datetime, roll_mode: str, roll_value_bps: float | None, roll_time_cut: str,
    ) -> tuple[tuple[str, pd.DataFrame, RollSpec, list[str]] | None, dict | None]:
        spot_symbol, fwd_symbol = self._get_table_names(asset_class, ticker)
        warnings: list[str] = []
        spot_df, err = self._load_spot_history(spot_symbol, ticker, query_start, query_end, cutoff, warnings)
        if err:
            return None, err
        ac = (asset_class or "equities").lower()
        req_mode = str(roll_mode or "legacy").strip().lower()
        carry_df, err = self._load_carry_history(ac, ticker, spot_df, fwd_symbol, query_start, query_end, cutoff, req_mode, warnings)
        if err:
            return None, err
        roll_spec, err = self._build_roll_spec(req_mode, roll_value_bps, roll_time_cut, ticker, carry_df, spot_df, warnings)
        if err:
            return None, err
        return (spot_symbol, spot_df, roll_spec, warnings), None

    def run_event_study(
        self, asset_class: str = "equities", ticker: str = "SPX", trigger_dates: list = None,
        direction: str = "long", holding_months: int = 3, roll_time_cut: str = "5pm_ny",
        roll_mode: str = "legacy", roll_value_bps: float | None = None, pre_event_days: int = 0,
        simulation_date=None,
    ) -> dict:
        """Runs the multi-asset event study under BACKTEST policy and DecisionClock roll_time_cut."""
        ticker, err_msg = self._normalize_fx_ticker(asset_class, ticker)
        if err_msg:
            return {"success": False, "msg": err_msg}
        if not trigger_dates:
            return {"success": False, "msg": "At least one trigger date is required."}
        roll_clock = _resolve_roll_clock(roll_time_cut)
        query_start, query_end, sim_cap, cutoff, ctx = self._resolve_study_scope(
            trigger_dates, holding_months, pre_event_days, simulation_date
        )
        cache_payload = _build_study_cache_payload(
            asset_class, ticker, trigger_dates, direction, holding_months,
            roll_clock, roll_mode, roll_value_bps, pre_event_days, sim_cap, cutoff, ctx,
        )
        cache_key, cached = self._get_cached_study(cache_payload)
        if cached is not None:
            return cached
        prepared, err = self._prepare_study_inputs(
            asset_class, ticker, query_start, query_end, cutoff, roll_mode, roll_value_bps, roll_time_cut,
        )
        if err:
            return err
        spot_symbol, spot_df, roll_spec, warnings = prepared
        dir_coef = 1.0 if (direction or "long").lower() == "long" else -1.0
        max_len, pre_steps = holding_months * 22, max(int(pre_event_days or 0), 0)
        trades = []
        for trig_date in trigger_dates:
            trade, err = self._simulate_single_trigger(
                trig_date, spot_df, spot_symbol, roll_clock, roll_spec, asset_class, ticker,
                dir_coef, holding_months, pre_steps, max_len, warnings,
            )
            if err:
                return err
            if trade is not None:
                trades.append(trade)
        if not trades:
            return {"success": False, "msg": "No trades could be simulated for the provided trigger dates."}
        out = self._aggregate_study_results(trades, roll_spec, roll_time_cut, warnings, pre_steps, max_len)
        self._save_cached_study(cache_key, out)
        return out

    # ------------------------------------------------------------------
    # Event Return Analyzer: symmetric before/after window
    # ------------------------------------------------------------------

    def run_event_return_analysis(
        self,
        symbol: str,
        event_dates: list,
        days_before: int = 30,
        days_after: int = 30,
    ) -> dict:
        """
        Analyse instrument returns in a symmetric window around event dates.

        For each event date, fetches price history covering [T-days_before, T+days_after],
        computes cumulative return indexed to T=0 (the event), and returns individual
        paths plus the cross-event average path with standard deviation and IQR bands.
        """
        warnings: list[str] = []
        if not event_dates:
            return {"success": False, "msg": "At least one event date is required."}

        parsed_dates = [pd.to_datetime(d) for d in event_dates]

        # Generous calendar-day buffer so we have enough trading days
        cal_buffer_before = int(days_before * 1.8) + 10
        cal_buffer_after = int(days_after * 1.8) + 10
        query_start = (min(parsed_dates) - timedelta(days=cal_buffer_before)).date()
        query_end = (max(parsed_dates) + timedelta(days=cal_buffer_after)).date()

        # Fetch price history
        try:
            spot_df, spot_warnings = self._market_history(symbol, query_start, query_end)
            warnings.extend(spot_warnings)
        except Exception as e:
            logger.error("Market history failed for %s: %s", symbol, e)
            return {
                "success": False,
                "msg": f"Could not load market data for {symbol}: {e}",
            }

        if spot_df.empty:
            return {"success": False, "msg": f"No price history returned for {symbol}."}

        total_window = days_before + days_after + 1
        t_axis = list(range(-days_before, days_after + 1))

        events = []
        all_paths = []

        for event_dt in parsed_dates:
            # Find the closest trading day to the event date
            try:
                event_idx = spot_df.index.get_indexer([event_dt], method="nearest", tolerance=_INDEXER_TOLERANCE)[0]
            except Exception:
                warnings.append(f"Could not locate {event_dt.date()} in price data, skipping.")
                continue
            if event_idx < 0 or event_idx >= len(spot_df):
                warnings.append(f"Event date {event_dt.date()} outside price range, skipping.")
                continue

            start_idx = event_idx - days_before
            end_idx = event_idx + days_after

            if start_idx < 0 or end_idx >= len(spot_df):
                warnings.append(
                    f"Insufficient data around {event_dt.date()} "
                    f"(need {days_before}d before and {days_after}d after), skipping."
                )
                continue

            window_prices = spot_df.iloc[start_idx : end_idx + 1]["close"].values
            event_price = float(spot_df.iloc[event_idx]["close"])

            # Cumulative return in % indexed to T=0
            cum_returns = ((window_prices / event_price) - 1.0) * 100.0

            if len(cum_returns) != total_window:
                # Edge: pad or truncate
                if len(cum_returns) < total_window:
                    pad = [cum_returns[-1]] * (total_window - len(cum_returns))
                    cum_returns = np.concatenate([cum_returns, pad])
                else:
                    cum_returns = cum_returns[:total_window]

            all_paths.append(cum_returns.tolist())

            actual_event_date = spot_df.index[event_idx]
            ret_before = float(cum_returns[0])  # return at T=-days_before vs T=0
            ret_after = float(cum_returns[-1])   # return at T=+days_after vs T=0

            events.append({
                "event_date": event_dt.strftime("%Y-%m-%d"),
                "matched_date": actual_event_date.strftime("%Y-%m-%d"),
                "event_price": round(event_price, 4),
                "return_before_pct": round(-ret_before, 2),  # how much it moved into the event
                "return_after_pct": round(ret_after, 2),
                "path": cum_returns.tolist(),
            })

        if not events:
            return {"success": False, "msg": "No events could be analysed with available data."}

        # Cross-event statistics
        paths_array = np.array(all_paths)
        avg_path = np.mean(paths_array, axis=0).tolist()
        std_path = np.std(paths_array, axis=0).tolist()
        median_path = np.median(paths_array, axis=0).tolist()
        q25_path = np.percentile(paths_array, 25, axis=0).tolist()
        q75_path = np.percentile(paths_array, 75, axis=0).tolist()

        # Summary stats on the post-event return (value at T=+days_after)
        post_returns = [e["return_after_pct"] for e in events]
        pre_returns = [e["return_before_pct"] for e in events]

        summary = {
            "events_analysed": len(events),
            "symbol": symbol,
            "window": f"T-{days_before} to T+{days_after}",
            "avg_return_after_pct": round(np.mean(post_returns), 2),
            "median_return_after_pct": round(np.median(post_returns), 2),
            "best_return_after_pct": round(max(post_returns), 2),
            "worst_return_after_pct": round(min(post_returns), 2),
            "hit_rate_pct": round(sum(1 for r in post_returns if r > 0) / len(post_returns) * 100, 1),
            "avg_return_before_pct": round(np.mean(pre_returns), 2),
        }

        return {
            "success": True,
            "warnings": warnings,
            "events": events,
            "avg_path": avg_path,
            "std_path": std_path,
            "median_path": median_path,
            "q25_path": q25_path,
            "q75_path": q75_path,
            "t_axis": t_axis,
            "summary": summary,
        }
