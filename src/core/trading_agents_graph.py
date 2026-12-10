from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, TypedDict

import numpy as np
import pandas as pd
from langgraph.graph import END, START, StateGraph

from src.core.llm_profiles import (
    get_active_profile,
    get_backup_profile,
    get_profile,
    profile_to_provider_config,
)
from src.core.llm_providers import PROVIDER_MODELS, get_provider, load_provider_config
from src.data import unified_dao
from src.data.access.frame_utils import pivoted_to_long
from src.data.access.types import DataStatus
from src.rag.synthesis.sidecar_store import SidecarStore

logger = logging.getLogger(__name__)

LLM_LIVE_LABEL = "LLM Live"
QUANT_FALLBACK_LABEL = "Quantitative Evidence Fallback (LLM Offline)"
QUANT_ONLY_LABEL = "Quantitative Evidence Mode (Deterministic)"

_MACRO_BENCHMARKS: tuple[str, ...] = ("DXY Curncy", "USGG10YR Index", "VIX Index")
_BULL_TERMS: tuple[str, ...] = ("bullish", "long", "upside", "buy", "overweight", "positive", "outperform", "carry")
_BEAR_TERMS: tuple[str, ...] = ("bearish", "short", "downside", "sell", "underweight", "negative", "recession", "correction")


class TradingAgentsState(TypedDict, total=False):
    ticker: str
    canonical_ticker: str
    as_of_date: str
    provider: str
    use_llm: bool
    debate_rounds: int
    data_status: str
    evidence_packet: dict[str, Any]
    analyst_reports: dict[str, Any]
    bull_case: dict[str, Any]
    bear_case: dict[str, Any]
    debate_history: list[dict[str, Any]]
    risk_assessment: dict[str, Any]
    scorecard: list[dict[str, Any]]
    final_decision: dict[str, Any]
    llm_status: dict[str, Any]
    research_only: bool
    can_execute_trade: bool
    warnings: list[str]
    audit_log: list[dict[str, str]]


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _parse_as_of_date(as_of_date: str | date | datetime | None) -> date:
    if isinstance(as_of_date, datetime):
        return as_of_date.date()
    if isinstance(as_of_date, date):
        return as_of_date
    if isinstance(as_of_date, str) and as_of_date.strip():
        try:
            return date.fromisoformat(as_of_date.strip()[:10])
        except ValueError:
            logger.warning("Invalid as_of_date '%s'; falling back to today.", as_of_date)
    return date.today()


def _append_audit(state: dict[str, Any], stage: str, message: str) -> list[dict[str, str]]:
    log = list(state.get("audit_log", []))
    log.append({"stage": stage, "timestamp": _utc_now_iso(), "message": message})
    return log


def _resolve_symbol(dao_client: Any, raw_ticker: str) -> str:
    clean = (raw_ticker or "").strip()
    if not clean:
        return ""
    ref = getattr(dao_client, "reference", None)
    if ref is not None and callable(getattr(ref, "resolve_canonical", None)):
        try:
            resolved = ref.resolve_canonical(clean)
            if isinstance(resolved, str) and resolved.strip():
                return resolved.strip()
        except Exception as exc:
            logger.warning("Canonical ticker resolution failed for '%s': %s", clean, exc)
    return clean


def _extract_close_series(frame: pd.DataFrame | None, candidate_symbols: tuple[str, ...]) -> pd.Series:
    if frame is None or not isinstance(frame, pd.DataFrame) or frame.empty:
        return pd.Series(dtype=float)
    long_df = pivoted_to_long(frame, value_col="close_price")
    if long_df.empty or "close_price" not in long_df.columns:
        return pd.Series(dtype=float)
    if "symbol" in long_df.columns:
        matched = long_df[long_df["symbol"].astype(str).isin(candidate_symbols)]
        if not matched.empty:
            long_df = matched
        elif long_df["symbol"].nunique() > 1:
            return pd.Series(dtype=float)
    if "trade_date" in long_df.columns:
        long_df = long_df.dropna(subset=["trade_date", "close_price"]).sort_values("trade_date")
        long_df = long_df.drop_duplicates(subset=["trade_date"], keep="last")
        series = pd.Series(long_df["close_price"].astype(float).to_numpy(), index=pd.to_datetime(long_df["trade_date"]))
    else:
        series = pd.to_numeric(long_df["close_price"], errors="coerce").dropna().astype(float)
    return series.replace([np.inf, -np.inf], np.nan).dropna()


def _fetch_history_with_symbol(dao_client: Any, ticker: str, canonical: str, end_day: date) -> tuple[pd.Series, str, str, str]:
    from src.data.access.types import AccessPolicy

    start_day = end_day - timedelta(days=260)
    cutoff_utc = datetime.now(timezone.utc)
    candidates: list[str] = [canonical] if canonical else []
    if ticker and ticker not in candidates:
        candidates.append(ticker)
    # Try standard Bloomberg suffixes only for bare single-token tickers (e.g. NVDA, AAPL, SPY, SPX)
    raw_base = (canonical or ticker or "").strip().upper()
    if raw_base and " " not in raw_base and "_" not in raw_base and len(raw_base) <= 8 and raw_base.isalnum():
        for suffix in (" US Equity", " Index", " Curncy"):
            cand = f"{raw_base}{suffix}"
            if cand not in candidates:
                candidates.append(cand)

    for sym in candidates:
        try:
            res = dao_client.market.history(
                symbols=(sym,),
                start=start_day,
                end=end_day,
                fields=("close_price",),
                policy=AccessPolicy.BACKTEST,
                knowledge_cutoff=cutoff_utc,
            )
        except TypeError:
            try:
                res = dao_client.market.history(
                    symbols=(sym,),
                    start=start_day,
                    end=end_day,
                    fields=("close_price",),
                )
            except Exception as exc:
                logger.warning("DAO market.history failed for '%s': %s", sym, exc)
                continue
        except Exception as exc:
            logger.warning("DAO market.history failed for '%s': %s", sym, exc)
            continue
        status_val = getattr(res, "status", DataStatus.VALID)
        status_str = status_val.value if hasattr(status_val, "value") else str(status_val)
        data_obj = getattr(res, "data", res) if not isinstance(res, pd.DataFrame) else res
        if status_str in (DataStatus.UNAVAILABLE.value, DataStatus.INVALID.value):
            continue
        series = _extract_close_series(data_obj, (sym, canonical, ticker))
        if not series.empty:
            source = str(getattr(res, "source", None) or "unified_dao")
            return series, status_str, source, sym
    return pd.Series(dtype=float), DataStatus.UNAVAILABLE.value, "unified_dao", canonical


def _fetch_history_series(dao_client: Any, ticker: str, canonical: str, end_day: date) -> tuple[pd.Series, str, str]:
    series, status_str, source, _matched = _fetch_history_with_symbol(dao_client, ticker, canonical, end_day)
    return series, status_str, source


def _fetch_macro_context(dao_client: Any, end_day: date) -> dict[str, Any]:
    from src.data.access.types import AccessPolicy

    start_day = end_day - timedelta(days=45)
    cutoff_utc = datetime.now(timezone.utc)
    benchmarks: dict[str, dict[str, float]] = {}
    try:
        try:
            res = dao_client.market.history(
                symbols=_MACRO_BENCHMARKS,
                start=start_day,
                end=end_day,
                fields=("close_price",),
                policy=AccessPolicy.BACKTEST,
                knowledge_cutoff=cutoff_utc,
            )
        except TypeError:
            res = dao_client.market.history(
                symbols=_MACRO_BENCHMARKS,
                start=start_day,
                end=end_day,
                fields=("close_price",),
            )
        data_obj = getattr(res, "data", None)
        if isinstance(data_obj, pd.DataFrame) and not data_obj.empty:
            for sym in _MACRO_BENCHMARKS:
                col = _extract_close_series(data_obj, (sym,))
                if len(col) >= 2 and abs(float(col.iloc[0])) > 1e-12:
                    chg = (float(col.iloc[-1]) / float(col.iloc[0]) - 1.0) * 100.0
                    benchmarks[sym] = {"last": round(float(col.iloc[-1]), 4), "change_pct": round(chg, 2)}
    except Exception as exc:
        logger.debug("Optional macro benchmark context unavailable: %s", exc)
    return {"available": bool(benchmarks), "benchmarks": benchmarks}


def _compute_rsi_14(close: pd.Series) -> float:
    delta = close.diff().dropna()
    if delta.empty:
        return 50.0
    gains = delta.clip(lower=0.0)
    losses = (-delta).clip(lower=0.0)
    avg_gain = float(gains.ewm(alpha=1.0 / 14.0, adjust=False, min_periods=1).mean().iloc[-1])
    avg_loss = float(losses.ewm(alpha=1.0 / 14.0, adjust=False, min_periods=1).mean().iloc[-1])
    if avg_gain <= 1e-12 and avg_loss <= 1e-12:
        return 50.0
    if avg_loss <= 1e-12:
        return 100.0
    rs = avg_gain / avg_loss
    return round(100.0 - (100.0 / (1.0 + rs)), 2)


def _historical_var_cvar(rets: pd.Series, alpha: float) -> tuple[float, float]:
    if rets.empty:
        return 0.0, 0.0
    arr = rets.to_numpy(dtype=float)
    q = float(np.percentile(arr, (1.0 - alpha) * 100.0))
    tail = arr[arr <= q]
    var_pct = max(0.0, -q * 100.0)
    cvar_raw = float(-tail.mean() * 100.0) if tail.size > 0 else var_pct
    cvar_pct = max(var_pct, max(0.0, cvar_raw))
    return round(var_pct, 3), round(cvar_pct, 3)


def _pct_return(close: pd.Series, lookback: int) -> float | None:
    if len(close) <= lookback:
        return None
    base = float(close.iloc[-(lookback + 1)])
    if abs(base) <= 1e-12:
        return None
    return round(((float(close.iloc[-1]) / base) - 1.0) * 100.0, 2)


def _ann_vol_pct(rets: pd.Series, window: int) -> float:
    if len(rets) < 2:
        return 0.0
    val = float(rets.tail(window).std(ddof=1) * np.sqrt(252.0) * 100.0)
    return 0.0 if not np.isfinite(val) else round(val, 2)


def _compute_price_metrics(close: pd.Series) -> dict[str, Any]:
    last_price = float(close.iloc[-1])
    ema_20 = float(close.ewm(span=20, adjust=False).mean().iloc[-1])
    ema_50 = float(close.ewm(span=50, adjust=False).mean().iloc[-1])
    macd_line = close.ewm(span=12, adjust=False).mean() - close.ewm(span=26, adjust=False).mean()
    macd_sig = macd_line.ewm(span=9, adjust=False).mean()
    rets = close.pct_change().replace([np.inf, -np.inf], np.nan).dropna()
    dd_series = ((close / close.cummax().replace(0.0, np.nan)) - 1.0).dropna()
    var_95, cvar_95 = _historical_var_cvar(rets, 0.95)
    var_99, cvar_99 = _historical_var_cvar(rets, 0.99)
    win20 = close.tail(20)
    std20 = float(win20.std(ddof=1)) if len(win20) >= 2 else 0.0
    zscore_20 = round((last_price - float(win20.mean())) / std20, 2) if std20 > 1e-12 else 0.0
    denom = abs(ema_50)
    ema_trend_pct = round(((ema_20 - ema_50) / denom) * 100.0, 2) if denom > 1e-12 else 0.0
    px_vs_ema50 = round(((last_price - ema_50) / denom) * 100.0, 2) if denom > 1e-12 else 0.0
    return {
        "last_price": round(last_price, 4),
        "last_date": str(close.index[-1])[:10] if len(close.index) > 0 else "",
        "observations": int(len(close)),
        "rsi_14": _compute_rsi_14(close),
        "ema_20": round(ema_20, 4),
        "ema_50": round(ema_50, 4),
        "ema_trend_pct": ema_trend_pct,
        "price_vs_ema50_pct": px_vs_ema50,
        "macd": round(float(macd_line.iloc[-1]), 4),
        "macd_signal": round(float(macd_sig.iloc[-1]), 4),
        "macd_hist": round(float((macd_line - macd_sig).iloc[-1]), 4),
        "return_5d_pct": _pct_return(close, 5),
        "return_20d_pct": _pct_return(close, 20),
        "return_60d_pct": _pct_return(close, 60),
        "realized_vol_20d_ann": _ann_vol_pct(rets, 20),
        "realized_vol_60d_ann": _ann_vol_pct(rets, 60),
        "max_drawdown_pct": round(float(dd_series.min() * 100.0), 2) if not dd_series.empty else 0.0,
        "var_95_1d_pct": var_95,
        "cvar_95_1d_pct": cvar_95,
        "var_99_1d_pct": var_99,
        "cvar_99_1d_pct": cvar_99,
        "zscore_20d": zscore_20,
    }


def _ticker_search_tokens(ticker: str, canonical: str) -> list[str]:
    tokens: set[str] = set()
    for raw in (ticker, canonical):
        clean = (raw or "").strip().lower()
        if not clean:
            continue
        tokens.add(clean)
        stem = clean.split()[0].replace("/", "")
        if len(stem) >= 3:
            tokens.add(stem)
        if len(stem) == 6 and stem.isalpha():
            tokens.add(f"{stem[:3]}/{stem[3:]}")
    return sorted(tokens, key=len, reverse=True)


def _score_text_sentiment(texts: list[str]) -> float | None:
    if not texts:
        return None
    joined = " ".join(texts).lower()
    bull = sum(joined.count(term) for term in _BULL_TERMS)
    bear = sum(joined.count(term) for term in _BEAR_TERMS)
    total = bull + bear
    return 0.0 if total == 0 else round(float((bull - bear) / total), 3)


def _collect_doc_matches(doc: dict[str, Any], tokens: list[str]) -> tuple[list[dict[str, str]], list[dict[str, Any]]]:
    meta = doc.get("metadata", {}) or {}
    source = str(meta.get("source") or "Institutional Research")
    pub_date = str(meta.get("publication_date") or "")
    doc_id = str(meta.get("doc_id") or meta.get("doc_name") or "unknown")
    excerpts: list[dict[str, str]] = []
    trade_ideas: list[dict[str, Any]] = []

    extraction = doc.get("extraction", {}) or {}
    summary = str(extraction.get("summary") or "")
    if summary and any(tok in summary.lower() for tok in tokens):
        excerpts.append({"doc_id": doc_id, "source": source, "date": pub_date, "text": summary[:320]})
    for rec in extraction.get("trade_recommendations") or []:
        rec_str = str(rec)
        if any(tok in rec_str.lower() for tok in tokens):
            trade_ideas.append({"source": source, "date": pub_date, "summary": rec_str[:240]})
    for trade in doc.get("normalized_trades") or []:
        if any(tok in json.dumps(trade, default=str).lower() for tok in tokens):
            trade_ideas.append({**trade, "source": source, "date": pub_date})
    for ch in doc.get("chunks") or []:
        content = str(ch.get("content") or ch.get("text") or "")
        if content and any(tok in content.lower() for tok in tokens):
            excerpts.append({"doc_id": doc_id, "source": source, "date": pub_date, "text": content[:320]})
            if len(excerpts) >= 3:
                break
    return excerpts, trade_ideas


def _gather_rag_evidence(store: SidecarStore | None, ticker: str, canonical: str) -> dict[str, Any]:
    empty = {"matched_docs": 0, "excerpts": [], "trade_ideas": [], "sentiment_score": None, "status": "UNAVAILABLE"}
    try:
        active_store = store if store is not None else SidecarStore()
        summaries = active_store.list_documents()
    except Exception as exc:
        logger.warning("SidecarStore access failed: %s", exc)
        return empty
    tokens = _ticker_search_tokens(ticker, canonical)
    all_excerpts: list[dict[str, str]] = []
    all_trades: list[dict[str, Any]] = []
    matched_ids: set[str] = set()
    for item in summaries:
        key = item.get("doc_id") or item.get("doc_name")
        if not key:
            continue
        doc = active_store.get_document(str(key))
        if not isinstance(doc, dict):
            continue
        excerpts, trades = _collect_doc_matches(doc, tokens)
        if excerpts or trades:
            matched_ids.add(str(key))
            all_excerpts.extend(excerpts)
            all_trades.extend(trades)
    texts = [e["text"] for e in all_excerpts] + [json.dumps(t, default=str) for t in all_trades]
    return {
        "matched_docs": len(matched_ids),
        "excerpts": all_excerpts[:5],
        "trade_ideas": all_trades[:5],
        "sentiment_score": _score_text_sentiment(texts),
        "status": "GROUNDED" if matched_ids else "NO_MATCHING_RESEARCH",
    }


def _resolve_candidate_profiles(provider_selector: str) -> list[dict[str, Any]]:
    sel = (provider_selector or "active").strip()
    sel_low = sel.lower()
    candidates: list[dict[str, Any]] = []
    if sel_low in ("", "active"):
        candidates.extend(p for p in (get_active_profile(), get_backup_profile()) if isinstance(p, dict))
    elif sel_low == "backup":
        candidates.extend(p for p in (get_backup_profile(), get_active_profile()) if isinstance(p, dict))
    else:
        named = get_profile(sel)
        if named is not None:
            candidates.append(named)
        elif sel_low in PROVIDER_MODELS:
            cfg = load_provider_config(sel_low)
            candidates.append({"name": f"{sel_low}:{cfg.model}", "provider": cfg.provider, "model": cfg.model, "api_key": cfg.api_key, "base_url": cfg.base_url})
        backup = get_backup_profile()
        if isinstance(backup, dict):
            candidates.append(backup)
    deduped, seen = [], set()
    for prof in candidates:
        name = str(prof.get("name") or f"{prof.get('provider')}:{prof.get('model')}")
        if name not in seen:
            seen.add(name)
            deduped.append(prof)
    return deduped


def _call_single_profile(
    profile: dict[str, Any],
    messages: list[dict[str, str]],
    role: str,
    llm_invoker: Callable[..., str] | None,
) -> str:
    if llm_invoker is not None:
        text = llm_invoker(messages, profile, role)
        if not text or not str(text).strip():
            raise RuntimeError(f"Empty response from custom llm_invoker for role '{role}'")
        return str(text).strip()
    config = profile_to_provider_config(profile)
    if not config.api_key and config.provider not in ("ollama", "custom"):
        raise RuntimeError(f"Missing API key for provider '{config.provider}'")
    prov = get_provider(config)
    text = prov.extract_text(prov.chat_completion(messages, stream=False)).strip()
    if not text:
        raise RuntimeError(f"Empty LLM completion from {config.provider}/{config.model}")
    return text


def _invoke_llm_with_failover(
    state: dict[str, Any],
    messages: list[dict[str, str]],
    role: str,
    llm_invoker: Callable[..., str] | None,
) -> tuple[str | None, dict[str, Any], list[str]]:
    llm_status = dict(state.get("llm_status") or {})
    warnings = list(state.get("warnings", []))
    if not state.get("use_llm", True) or str(state.get("provider", "")).lower() == "quant_only":
        llm_status.update({"mode": QUANT_ONLY_LABEL, "offline": False})
        return None, llm_status, warnings
    if llm_status.get("offline"):
        return None, llm_status, warnings
    attempts = list(llm_status.get("attempts", []))
    for idx, profile in enumerate(_resolve_candidate_profiles(str(state.get("provider", "active")))):
        prof_name = str(profile.get("name") or profile.get("provider", "unknown"))
        try:
            text = _call_single_profile(profile, messages, role, llm_invoker)
            attempts.append({"role": role, "profile": prof_name, "status": "ok"})
            llm_status.update({"mode": LLM_LIVE_LABEL, "active_profile_used": prof_name, "failover_triggered": bool(llm_status.get("failover_triggered") or idx > 0), "offline": False, "attempts": attempts})
            return text, llm_status, warnings
        except Exception as exc:
            logger.warning("TradingAgents LLM profile '%s' failed on role '%s': %s", prof_name, role, exc)
            attempts.append({"role": role, "profile": prof_name, "status": "error", "error": str(exc)[:180]})
    llm_status.update({"mode": QUANT_FALLBACK_LABEL, "active_profile_used": "None", "failover_triggered": True, "offline": True, "attempts": attempts})
    warn_msg = "LLM provider(s) unavailable; transparently using Quantitative Evidence Fallback (LLM Offline)."
    if warn_msg not in warnings:
        warnings.append(warn_msg)
    return None, llm_status, warnings


def _build_technical_report(metrics: dict[str, Any]) -> dict[str, Any]:
    ema_score = float(np.tanh(metrics["ema_trend_pct"] / 2.5))
    px_score = float(np.tanh(metrics["price_vs_ema50_pct"] / 4.0))
    ret20 = metrics["return_20d_pct"] if metrics["return_20d_pct"] is not None else 0.0
    mom_score = float(np.tanh(ret20 / 5.0))
    rsi_norm = (metrics["rsi_14"] - 50.0) / 50.0
    score = round(float(np.clip(0.35 * ema_score + 0.25 * px_score + 0.25 * mom_score + 0.15 * rsi_norm, -1.0, 1.0)), 3)
    signal = "BULLISH" if score >= 0.2 else ("BEARISH" if score <= -0.2 else "NEUTRAL")
    confidence = round(float(np.clip(0.55 + 0.35 * abs(score), 0.5, 0.92)), 2)
    caution = " (Overbought caution)" if metrics["rsi_14"] >= 75 else (" (Oversold caution)" if metrics["rsi_14"] <= 25 else "")
    summary = (
        f"RSI(14)={metrics['rsi_14']:.1f}{caution}, EMA20={metrics['ema_20']:.4f} vs EMA50={metrics['ema_50']:.4f} "
        f"({metrics['ema_trend_pct']:+.2f}%), MACD hist={metrics['macd_hist']:+.4f}, 20D return={ret20:+.2f}%."
    )
    return {
        "role": "Technical Analyst",
        "status": "AVAILABLE",
        "signal": signal,
        "score": score,
        "confidence": confidence,
        "metrics": {k: metrics[k] for k in ("rsi_14", "ema_20", "ema_50", "macd_hist", "return_20d_pct")},
        "summary": summary,
    }


def _build_macro_regime_report(metrics: dict[str, Any], macro_ctx: dict[str, Any]) -> dict[str, Any]:
    ret60 = metrics["return_60d_pct"]
    drift_val = ret60 if ret60 is not None else (metrics["return_20d_pct"] or 0.0)
    risk_adj = float(np.tanh((drift_val / max(metrics["realized_vol_60d_ann"], 6.0)) * 1.6))
    dd_penalty = 0.15 if metrics["max_drawdown_pct"] < -15.0 else 0.0
    score = round(float(np.clip(risk_adj - (dd_penalty if risk_adj > 0 else 0.0), -1.0, 1.0)), 3)
    signal = "CONSTRUCTIVE" if score >= 0.2 else ("DEFENSIVE" if score <= -0.2 else "NEUTRAL")
    confidence = round(float(np.clip(0.50 + 0.30 * abs(score), 0.45, 0.85)), 2)
    macro_note = (
        f"Macro benchmarks loaded: {', '.join(macro_ctx['benchmarks'].keys())}."
        if macro_ctx.get("available")
        else "No external macro benchmark series loaded; grounded strictly in asset drift, vol structure, and drawdown."
    )
    ret60_txt = f"{ret60:+.2f}%" if ret60 is not None else "N/A (<60 bars)"
    summary = (
        f"60D return={ret60_txt}, 20D/60D ann vol={metrics['realized_vol_20d_ann']:.1f}%/{metrics['realized_vol_60d_ann']:.1f}%, "
        f"max drawdown={metrics['max_drawdown_pct']:.2f}%, 20D Z-score={metrics['zscore_20d']:+.2f}. {macro_note}"
    )
    return {
        "role": "Macro & Regime Analyst",
        "status": "AVAILABLE",
        "signal": signal,
        "score": score,
        "confidence": confidence,
        "metrics": {k: metrics[k] for k in ("return_60d_pct", "realized_vol_20d_ann", "realized_vol_60d_ann", "max_drawdown_pct", "zscore_20d")},
        "macro_benchmarks": macro_ctx.get("benchmarks", {}),
        "summary": summary,
    }


def _build_sentiment_rag_report(metrics: dict[str, Any], rag: dict[str, Any]) -> dict[str, Any]:
    ret5 = metrics["return_5d_pct"] if metrics["return_5d_pct"] is not None else 0.0
    price_proxy = float(np.tanh(ret5 / 3.0))
    rag_score = rag.get("sentiment_score")
    if rag.get("matched_docs", 0) > 0 and rag_score is not None:
        score = round(float(np.clip(0.70 * float(rag_score) + 0.30 * price_proxy, -1.0, 1.0)), 3)
        confidence = 0.78
        summary = f"Grounded in {rag['matched_docs']} institutional RAG sidecar(s) (sentiment={rag_score:+.2f}, trade ideas={len(rag['trade_ideas'])}) and 5D flow={ret5:+.2f}%."
    else:
        score = round(float(np.clip(0.45 * price_proxy, -1.0, 1.0)), 3)
        confidence = 0.50
        summary = f"No matching SidecarStore research documents; scored from 5D price-action positioning ({ret5:+.2f}%) only."
    signal = "BULLISH" if score >= 0.2 else ("BEARISH" if score <= -0.2 else "NEUTRAL")
    return {
        "role": "Sentiment & RAG Analyst",
        "status": "AVAILABLE",
        "signal": signal,
        "score": score,
        "confidence": confidence,
        "matched_docs": int(rag.get("matched_docs", 0)),
        "excerpts": list(rag.get("excerpts", [])),
        "trade_ideas": list(rag.get("trade_ideas", [])),
        "summary": summary,
    }


def _build_unavailable_analysts(rag: dict[str, Any]) -> dict[str, Any]:
    msg = "Unavailable: UnifiedDAO returned no usable market history for this ticker."
    return {
        "technical": {"role": "Technical Analyst", "status": "UNAVAILABLE", "signal": "UNAVAILABLE", "score": None, "confidence": 0.0, "metrics": {}, "summary": msg},
        "macro_fundamental": {"role": "Macro & Regime Analyst", "status": "UNAVAILABLE", "signal": "UNAVAILABLE", "score": None, "confidence": 0.0, "metrics": {}, "macro_benchmarks": {}, "summary": msg},
        "sentiment_research": {
            "role": "Sentiment & RAG Analyst",
            "status": "UNAVAILABLE",
            "signal": "UNAVAILABLE",
            "score": None,
            "confidence": 0.0,
            "matched_docs": int(rag.get("matched_docs", 0)),
            "excerpts": list(rag.get("excerpts", [])),
            "trade_ideas": list(rag.get("trade_ideas", [])),
            "summary": f"{msg} Matched RAG sidecars: {int(rag.get('matched_docs', 0))}.",
        },
    }


def _deterministic_debate_round(
    round_idx: int,
    ticker: str,
    metrics: dict[str, Any],
    analysts: dict[str, Any],
) -> tuple[str, str, float, float]:
    tech_s = float(analysts["technical"]["score"])
    macro_s = float(analysts["macro_fundamental"]["score"])
    sent_s = float(analysts["sentiment_research"]["score"])
    bull_score = round(float(np.clip((max(0.0, tech_s) + max(0.0, macro_s) + max(0.0, sent_s)) / 2.2, 0.05, 0.95)), 3)
    bear_score = round(float(np.clip((max(0.0, -tech_s) + max(0.0, -macro_s) + max(0.0, -sent_s)) / 2.2, 0.05, 0.95)), 3)
    bull_text = (
        f"[Round {round_idx} Bull Case - {ticker}] EMA20/50 trend={metrics['ema_trend_pct']:+.2f}%, "
        f"price vs EMA50={metrics['price_vs_ema50_pct']:+.2f}%, RSI(14)={metrics['rsi_14']:.1f}, "
        f"MACD hist={metrics['macd_hist']:+.4f}. Technical={tech_s:+.2f}, Macro={macro_s:+.2f}."
    )
    bear_text = (
        f"[Round {round_idx} Bear Case - {ticker}] 20D ann vol={metrics['realized_vol_20d_ann']:.1f}%, "
        f"1D 95% VaR/CVaR={metrics['var_95_1d_pct']:.2f}%/{metrics['cvar_95_1d_pct']:.2f}%, "
        f"max drawdown={metrics['max_drawdown_pct']:.2f}%, 20D Z-score={metrics['zscore_20d']:+.2f}."
    )
    return bull_text, bear_text, bull_score, bear_score


def _make_debate_messages(role: str, ticker: str, evidence: dict[str, Any], round_idx: int, prior_point: str) -> list[dict[str, str]]:
    stance = "Bullish Researcher" if role == "bull_researcher" else "Bearish Researcher"
    system_prompt = (
        f"You are an institutional {stance} on a quantitative macro desk. "
        "Cite ONLY numbers present in the supplied Evidence Packet JSON. "
        "Never invent valuations, P/E ratios, earnings growth, or external quotes. "
        "Respond concisely in 2-3 sentences."
    )
    user_payload = json.dumps(
        {
            "ticker": ticker,
            "round": round_idx,
            "evidence": evidence.get("price_metrics", {}),
            "rag_matched_docs": evidence.get("rag_evidence", {}).get("matched_docs", 0),
            "prior_counter_argument": prior_point[:280],
        },
        ensure_ascii=True,
    )
    return [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_payload}]


def _compute_risk_assessment(metrics: dict[str, Any], data_status: str) -> dict[str, Any]:
    vol20, vol60 = float(metrics["realized_vol_20d_ann"]), float(metrics["realized_vol_60d_ann"])
    max_dd, var95, cvar95 = float(metrics["max_drawdown_pct"]), float(metrics["var_95_1d_pct"]), float(metrics["cvar_95_1d_pct"])
    rsi = float(metrics["rsi_14"])
    raw_weight = min(4.0, (10.0 / max(vol20, 6.0)) * 2.0)
    haircut, flags = 1.0, []
    if vol20 > 35.0 or (vol60 > 1e-6 and vol20 > 1.35 * vol60):
        flags.append("Elevated Volatility Regime")
        haircut *= 0.75
    if max_dd < -20.0:
        flags.append("Severe Historical Drawdown")
        haircut *= 0.80
    if var95 > 2.5 or cvar95 > 3.5:
        flags.append("Fat-Tail Daily VaR/CVaR")
        haircut *= 0.85
    if rsi >= 75.0 or rsi <= 25.0:
        flags.append("Overextended RSI — Prefer Scaled Entry")
    if data_status == DataStatus.DEGRADED.value:
        flags.append("Degraded / Short Market History")
        haircut *= 0.50
    rec_weight = round(float(np.clip(raw_weight * haircut, 0.25, 4.0)), 2)
    regime = "STRESSED" if len(flags) >= 3 else ("ELEVATED" if flags else ("LOW_VOL" if vol20 < 12.0 else "NORMAL"))
    return {
        "status": "APPROVED_WITH_LIMITS",
        "risk_regime": regime,
        "recommended_weight_pct": rec_weight,
        "max_weight_pct": round(min(4.0, raw_weight), 2),
        "var_95_1d_pct": var95,
        "cvar_95_1d_pct": cvar95,
        "var_99_1d_pct": metrics["var_99_1d_pct"],
        "cvar_99_1d_pct": metrics["cvar_99_1d_pct"],
        "realized_vol_20d_ann": vol20,
        "max_drawdown_pct": max_dd,
        "flags": flags,
        "score": round(float(np.clip(0.85 - 0.28 * len(flags), -0.8, 0.9)), 3),
        "confidence": 0.90,
        "summary": (
            f"Risk regime={regime}; 20D ann vol={vol20:.1f}%, 1D 95%/99% VaR={var95:.2f}%/{metrics['var_99_1d_pct']:.2f}%, "
            f"CVaR={cvar95:.2f}%/{metrics['cvar_99_1d_pct']:.2f}%. Max vol-targeted weight={rec_weight:.2f}%."
        ),
    }


def _build_scorecard(
    analysts: dict[str, Any],
    risk: dict[str, Any],
    action: str,
    composite: float,
    confidence_pct: float,
    target_weight: float,
    unavailable: bool,
) -> list[dict[str, Any]]:
    if unavailable:
        roles = [
            ("Technical Analyst", "Momentum & Trend"),
            ("Macro & Regime Analyst", "Drift, Vol & Drawdown"),
            ("Sentiment & RAG Analyst", "SidecarStore & Flow"),
            ("Risk Desk Overseer", "VaR, CVaR & Vol Sizing"),
            ("Portfolio Manager", "Research-Only Verdict"),
        ]
        return [
            {
                "Agent Role": name,
                "Specialization": spec,
                "Factor Signal": "ABSTAIN_DATA_UNAVAILABLE" if name == "Portfolio Manager" else "UNAVAILABLE",
                "Score": "N/A",
                "Confidence": "0%",
                "Weight": "0%",
            }
            for name, spec in roles
        ]
    tech, macro, sent = analysts["technical"], analysts["macro_fundamental"], analysts["sentiment_research"]
    return [
        {"Agent Role": "Technical Analyst", "Specialization": "RSI-14, EMA20/50, MACD", "Factor Signal": tech["signal"], "Score": f"{tech['score']:+.2f}", "Confidence": f"{int(round(tech['confidence'] * 100))}%", "Weight": "35%"},
        {"Agent Role": "Macro & Regime Analyst", "Specialization": "60D Drift, Vol & Drawdown", "Factor Signal": macro["signal"], "Score": f"{macro['score']:+.2f}", "Confidence": f"{int(round(macro['confidence'] * 100))}%", "Weight": "25%"},
        {"Agent Role": "Sentiment & RAG Analyst", "Specialization": "SidecarStore Research & 5D Flow", "Factor Signal": f"{sent['signal']} ({sent['matched_docs']} docs)", "Score": f"{sent['score']:+.2f}", "Confidence": f"{int(round(sent['confidence'] * 100))}%", "Weight": "20%"},
        {"Agent Role": "Risk Desk Overseer", "Specialization": "VaR-95/99, CVaR & Vol Target", "Factor Signal": f"{risk['risk_regime']} (Cap {risk['recommended_weight_pct']:.2f}%)", "Score": f"{risk['score']:+.2f}", "Confidence": f"{int(round(risk['confidence'] * 100))}%", "Weight": "10%"},
        {"Agent Role": "Portfolio Manager", "Specialization": "Research-Only Capital Allocation", "Factor Signal": f"{action} ({target_weight:.2f}% Research Sizing)", "Score": f"{composite:+.2f}", "Confidence": f"{int(round(confidence_pct))}%", "Weight": "10%"},
    ]


def _node_market_evidence(state: dict[str, Any], active_dao: Any, sidecar_store: SidecarStore | None) -> dict[str, Any]:
    ticker = str(state.get("ticker") or "").strip()
    end_day = _parse_as_of_date(state.get("as_of_date"))
    as_of_str = end_day.isoformat()
    canonical = _resolve_symbol(active_dao, ticker)
    warnings = list(state.get("warnings", []))
    series, dao_status, source, matched_sym = _fetch_history_with_symbol(active_dao, ticker, canonical, end_day)
    if matched_sym:
        canonical = matched_sym
    rag = _gather_rag_evidence(sidecar_store, ticker, canonical)

    if len(series) < 2 or dao_status in (DataStatus.UNAVAILABLE.value, DataStatus.INVALID.value):
        data_status = DataStatus.UNAVAILABLE.value
        price_metrics: dict[str, Any] = {}
        macro_ctx: dict[str, Any] = {"available": False, "benchmarks": {}}
        warnings.append(f"Market history unavailable in UnifiedDAO for '{ticker}' (canonical: '{canonical}') as of {as_of_str}. Verify symbol or ingest data in Data Hub.")
        audit_msg = f"DAO market history UNAVAILABLE for {ticker} ({canonical}); abstaining without fabricated metrics."
    else:
        price_metrics = _compute_price_metrics(series)
        macro_ctx = _fetch_macro_context(active_dao, end_day)
        is_degraded = len(series) < 20 or dao_status == DataStatus.DEGRADED.value
        data_status = DataStatus.DEGRADED.value if is_degraded else DataStatus.VALID.value
        if is_degraded:
            warnings.append(f"Limited market history ({len(series)} observations) for '{canonical}'; indicators are degraded.")
        audit_msg = f"Loaded {len(series)} real DAO observations for {canonical} (status={data_status}, RAG docs={rag['matched_docs']})."

    packet = {
        "ticker": ticker,
        "canonical_ticker": canonical,
        "as_of_date": as_of_str,
        "data_status": data_status,
        "observations": int(len(series)),
        "source": source,
        "price_metrics": price_metrics,
        "macro_context": macro_ctx,
        "rag_evidence": rag,
    }
    return {
        **state,
        "ticker": ticker,
        "canonical_ticker": canonical,
        "as_of_date": as_of_str,
        "data_status": data_status,
        "evidence_packet": packet,
        "research_only": True,
        "can_execute_trade": False,
        "warnings": warnings,
        "audit_log": _append_audit(state, "market_evidence", audit_msg),
    }


def _node_analyst_team(state: dict[str, Any]) -> dict[str, Any]:
    packet = state.get("evidence_packet", {})
    rag = packet.get("rag_evidence", {"matched_docs": 0, "excerpts": [], "trade_ideas": []})
    if state.get("data_status") == DataStatus.UNAVAILABLE.value:
        reports = _build_unavailable_analysts(rag)
        msg = "Analyst team abstained: market data unavailable."
    else:
        metrics = packet["price_metrics"]
        reports = {
            "technical": _build_technical_report(metrics),
            "macro_fundamental": _build_macro_regime_report(metrics, packet.get("macro_context", {})),
            "sentiment_research": _build_sentiment_rag_report(metrics, rag),
        }
        msg = f"Computed analyst scores: tech={reports['technical']['score']:+.2f}, macro={reports['macro_fundamental']['score']:+.2f}, sentiment={reports['sentiment_research']['score']:+.2f}."
    return {**state, "analyst_reports": reports, "audit_log": _append_audit(state, "analyst_team", msg)}


def _node_researcher_debate(state: dict[str, Any], llm_invoker: Callable[..., str] | None) -> dict[str, Any]:
    if state.get("data_status") == DataStatus.UNAVAILABLE.value:
        engine = QUANT_ONLY_LABEL if not state.get("use_llm", True) else QUANT_FALLBACK_LABEL
        return {
            **state,
            "bull_case": {"thesis": "Abstained: DAO market history unavailable.", "conviction": 0.0, "engine": engine},
            "bear_case": {"thesis": "Abstained: DAO market history unavailable.", "conviction": 0.0, "engine": engine},
            "debate_history": [],
            "audit_log": _append_audit(state, "researcher_debate", "Skipped adversarial debate due to unavailable data."),
        }
    rounds = max(1, min(int(state.get("debate_rounds") or 1), 3))
    packet, analysts, ticker = state["evidence_packet"], state["analyst_reports"], state["ticker"]
    metrics = packet["price_metrics"]
    work_state, history, last_bear = dict(state), [], ""

    for r in range(1, rounds + 1):
        det_bull, det_bear, bull_score, bear_score = _deterministic_debate_round(r, ticker, metrics, analysts)
        bull_llm, llm_st, warns = _invoke_llm_with_failover(work_state, _make_debate_messages("bull_researcher", ticker, packet, r, last_bear), "bull_researcher", llm_invoker)
        work_state["llm_status"], work_state["warnings"] = llm_st, warns
        bull_arg = bull_llm or det_bull
        bear_llm, llm_st, warns = _invoke_llm_with_failover(work_state, _make_debate_messages("bear_researcher", ticker, packet, r, bull_arg), "bear_researcher", llm_invoker)
        work_state["llm_status"], work_state["warnings"] = llm_st, warns
        bear_arg = bear_llm or det_bear
        last_bear = bear_arg
        engine = str(work_state["llm_status"].get("mode", QUANT_ONLY_LABEL))
        history.append({"round": r, "bull_argument": bull_arg, "bear_argument": bear_arg, "bull_score": bull_score, "bear_score": bear_score, "engine": engine})

    engine_mode = str(work_state["llm_status"].get("mode", QUANT_ONLY_LABEL))
    return {
        **work_state,
        "bull_case": {"thesis": history[-1]["bull_argument"], "conviction": history[-1]["bull_score"], "engine": engine_mode},
        "bear_case": {"thesis": history[-1]["bear_argument"], "conviction": history[-1]["bear_score"], "engine": engine_mode},
        "debate_history": history,
        "audit_log": _append_audit(work_state, "researcher_debate", f"Completed {rounds} bull/bear debate round(s) via {engine_mode}."),
    }


def _node_risk_overseer(state: dict[str, Any]) -> dict[str, Any]:
    if state.get("data_status") == DataStatus.UNAVAILABLE.value:
        assessment = {
            "status": "BLOCKED_DATA_UNAVAILABLE",
            "risk_regime": "UNKNOWN",
            "recommended_weight_pct": 0.0,
            "max_weight_pct": 0.0,
            "var_95_1d_pct": None,
            "cvar_95_1d_pct": None,
            "var_99_1d_pct": None,
            "cvar_99_1d_pct": None,
            "realized_vol_20d_ann": None,
            "max_drawdown_pct": None,
            "flags": ["Market data unavailable in UnifiedDAO"],
            "score": 0.0,
            "confidence": 1.0,
            "summary": "Risk Desk blocks position sizing because DAO market history is unavailable.",
        }
        msg = "Risk overseer blocked sizing (data unavailable)."
    else:
        assessment = _compute_risk_assessment(state["evidence_packet"]["price_metrics"], str(state.get("data_status")))
        msg = f"Risk overseer evaluated regime={assessment['risk_regime']}, cap={assessment['recommended_weight_pct']:.2f}%."
    return {**state, "risk_assessment": assessment, "audit_log": _append_audit(state, "risk_overseer", msg)}


def _build_unavailable_pm_state(state: dict[str, Any], llm_status: dict[str, Any], engine: str) -> dict[str, Any]:
    scorecard = _build_scorecard(state["analyst_reports"], state["risk_assessment"], "ABSTAIN_DATA_UNAVAILABLE", 0.0, 0.0, 0.0, True)
    decision = {
        "action": "ABSTAIN_DATA_UNAVAILABLE",
        "direction": "NONE",
        "composite_score": 0.0,
        "confidence_pct": 0.0,
        "target_weight_pct": 0.0,
        "entry_style": "NONE",
        "rationale": f"Abstaining on '{state.get('ticker', '')}': UnifiedDAO returned no usable market history. Zero synthetic fallback applied.",
        "execution_plan": "Research-only mode active (can_execute_trade=False). Ingest or validate ticker data in Data Hub first.",
        "engine": engine,
        "llm_status": llm_status,
        "research_only": True,
        "can_execute_trade": False,
    }
    return {
        **state,
        "scorecard": scorecard,
        "final_decision": decision,
        "llm_status": llm_status,
        "research_only": True,
        "can_execute_trade": False,
        "audit_log": _append_audit(state, "pm_decision", "PM issued ABSTAIN_DATA_UNAVAILABLE (research-only)."),
    }


def _node_pm_decision(state: dict[str, Any]) -> dict[str, Any]:
    llm_status = dict(state.get("llm_status") or {"mode": QUANT_ONLY_LABEL, "active_profile_used": "None", "failover_triggered": False, "attempts": []})
    engine = str(llm_status.get("mode", QUANT_ONLY_LABEL))
    if state.get("data_status") == DataStatus.UNAVAILABLE.value:
        return _build_unavailable_pm_state(state, llm_status, engine)

    analysts, risk = state["analyst_reports"], state["risk_assessment"]
    debate_net = float(state["bull_case"]["conviction"]) - float(state["bear_case"]["conviction"])
    composite = round(float(np.clip(0.35 * analysts["technical"]["score"] + 0.25 * analysts["macro_fundamental"]["score"] + 0.20 * analysts["sentiment_research"]["score"] + 0.20 * debate_net, -1.0, 1.0)), 3)
    action = "LONG" if composite >= 0.20 else ("SHORT" if composite <= -0.20 else "HOLD")
    target_weight = 0.0 if action == "HOLD" else round(float(risk["recommended_weight_pct"]) * min(1.0, abs(composite) + 0.35), 2)
    base_conf = (analysts["technical"]["confidence"] + analysts["macro_fundamental"]["confidence"] + analysts["sentiment_research"]["confidence"]) / 3.0
    confidence_pct = round(float(np.clip((base_conf * 0.75 + abs(composite) * 0.25) * 100.0, 20.0, 95.0)), 1)
    metrics = state["evidence_packet"]["price_metrics"]
    decision = {
        "action": action,
        "direction": "NEUTRAL" if action == "HOLD" else action,
        "composite_score": composite,
        "confidence_pct": confidence_pct,
        "target_weight_pct": target_weight,
        "entry_style": "NONE" if action == "HOLD" else ("SCALED_ENTRY" if risk["flags"] else "STANDARD_RESEARCH_STAGING"),
        "rationale": f"[{engine}] Composite score={composite:+.2f} for {state['canonical_ticker']} (Last={metrics['last_price']:.4f}, RSI14={metrics['rsi_14']:.1f}, 20D Vol={metrics['realized_vol_20d_ann']:.1f}%, 1D 95% VaR={metrics['var_95_1d_pct']:.2f}%). Verdict={action} ({target_weight:.2f}% research-only sizing).",
        "execution_plan": "Research-only staging recommendation (can_execute_trade=False). Review in Scenario Planner or RiskV before manual execution.",
        "engine": engine,
        "llm_status": llm_status,
        "research_only": True,
        "can_execute_trade": False,
    }
    return {
        **state,
        "scorecard": _build_scorecard(analysts, risk, action, composite, confidence_pct, target_weight, False),
        "final_decision": decision,
        "llm_status": llm_status,
        "research_only": True,
        "can_execute_trade": False,
        "audit_log": _append_audit(state, "pm_decision", f"PM issued {action} (score={composite:+.2f}, weight={target_weight:.2f}%, engine={engine})."),
    }


def compile_trading_agents_graph(
    dao_client: Any = None,
    sidecar_store: SidecarStore | None = None,
    llm_invoker: Callable[..., str] | None = None,
):
    """Compile the 5-node LangGraph StateGraph for TradingAgents multi-agent debate."""
    active_dao = dao_client if dao_client is not None else unified_dao
    graph = StateGraph(dict)
    graph.add_node("market_evidence", lambda st: _node_market_evidence(st, active_dao, sidecar_store))
    graph.add_node("analyst_team", _node_analyst_team)
    graph.add_node("researcher_debate", lambda st: _node_researcher_debate(st, llm_invoker))
    graph.add_node("risk_overseer", _node_risk_overseer)
    graph.add_node("pm_decision", _node_pm_decision)

    graph.add_edge(START, "market_evidence")
    graph.add_edge("market_evidence", "analyst_team")
    graph.add_edge("analyst_team", "researcher_debate")
    graph.add_edge("researcher_debate", "risk_overseer")
    graph.add_edge("risk_overseer", "pm_decision")
    graph.add_edge("pm_decision", END)
    return graph.compile()


def run_trading_agents_debate(
    ticker: str,
    as_of_date: str | None = None,
    provider: str = "active",
    use_llm: bool = True,
    debate_rounds: int = 1,
    dao_client: Any = None,
    sidecar_store: SidecarStore | None = None,
    llm_invoker: Callable[..., str] | None = None,
) -> dict[str, Any]:
    """Execute the compiled LangGraph TradingAgents debate pipeline end-to-end."""
    compiled = compile_trading_agents_graph(
        dao_client=dao_client,
        sidecar_store=sidecar_store,
        llm_invoker=llm_invoker,
    )
    initial_state: TradingAgentsState = {
        "ticker": (ticker or "").strip(),
        "as_of_date": as_of_date or date.today().isoformat(),
        "provider": provider or "active",
        "use_llm": bool(use_llm),
        "debate_rounds": max(1, min(int(debate_rounds or 1), 3)),
        "research_only": True,
        "can_execute_trade": False,
        "warnings": [],
        "audit_log": [],
        "llm_status": {
            "mode": LLM_LIVE_LABEL if use_llm else QUANT_ONLY_LABEL,
            "active_profile_used": "None",
            "failover_triggered": False,
            "offline": False,
            "attempts": [],
        },
    }
    return dict(compiled.invoke(initial_state))
