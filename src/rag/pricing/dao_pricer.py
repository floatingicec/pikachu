"""
DAO Pricing Engine & Mark-to-Market Valuation Adapter.
Prices normalized research trades directly against market curves and time-series
loaded via the project's Unified DAO (src.data.dao).

Enforces Strict Zero-Mock Policy: missing DAO quotes fail closed as ``UNPRICED``
(``DataStatus.UNAVAILABLE``) with zero hardcoded fallback prices.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from datetime import date, timedelta
import logging
import operator
import re
import time
from typing import Dict, List, Optional, Tuple

from src.data.access.types import DataStatus
from src.rag.schemas.trade_idea import TradeNormalisation

logger = logging.getLogger(__name__)

_ARITH_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}

_ARITH_UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}


def _safe_eval_arithmetic(expr: str) -> float:
    """Safely evaluate a pure numeric arithmetic expression via AST without dynamic evaluation."""
    tree = ast.parse(expr, mode="eval")

    def _walk(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return _walk(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return float(node.value)
        if isinstance(node, ast.UnaryOp) and type(node.op) in _ARITH_UNARY_OPS:
            return float(_ARITH_UNARY_OPS[type(node.op)](_walk(node.operand)))
        if isinstance(node, ast.BinOp) and type(node.op) in _ARITH_BIN_OPS:
            left = _walk(node.left)
            right = _walk(node.right)
            if isinstance(node.op, ast.Div) and abs(right) < 1e-12:
                raise ZeroDivisionError("Division by zero in pricing expression")
            return float(_ARITH_BIN_OPS[type(node.op)](left, right))
        raise ValueError(f"Disallowed AST node in pricing expression: {type(node).__name__}")

    return _walk(tree)


@dataclass
class TradeValuation:
    """Live mark-to-market performance and risk metrics for a trade recommendation."""
    instrument_label: str
    asset_class: str
    direction: str
    sign: int
    entry_level: Optional[float]
    current_market_level: Optional[float]
    target_level: Optional[float]
    stop_level: Optional[float]
    unit: str
    unrealized_pnl: Optional[float]
    pnl_percent_to_target: Optional[float]
    status: str  # "ACTIVE", "TARGET_HIT", "STOPPED_OUT", "UNPRICED"
    underlying_quotes: Dict[str, float]
    pricing_expression: Optional[str]
    data_status: str = DataStatus.VALID.value


class DAOPricer:
    """
    Evaluates TradeNormalisation objects against live market curves via the Unified DAO.
    """
    _quote_cache: Dict[Tuple[str, str], Tuple[float, float]] = {}  # (symbol, val_date_iso) -> (ts, quote)

    @classmethod
    def get_symbol_quote(cls, sym: str, val_date: date, start_date: date) -> Optional[float]:
        """Resolve a live canonical quote from Unified DAO; return None on miss (fail-closed)."""
        now = time.time()
        cache_key = (sym, val_date.isoformat())
        if cache_key in cls._quote_cache:
            ts, val = cls._quote_cache[cache_key]
            if (now - ts) < 300.0:  # 5 min TTL
                return val

        quote_val: Optional[float] = None
        try:
            from src.data import dao

            canonical_sym = dao.reference.resolve_canonical(sym)
            hist_res = dao.market.ensure_history(
                symbols=(canonical_sym,),
                start=start_date,
                end=val_date,
                fields=("close_price",),
                allow_ingest=False,
            )
            df = getattr(hist_res, "data", None)
            if (
                getattr(hist_res, "status", None) in (DataStatus.VALID, DataStatus.DEGRADED)
                and df is not None
                and not df.empty
            ):
                close_col = "close_price" if "close_price" in df.columns else df.columns[-1]
                clean = df[close_col].dropna()
                if not clean.empty:
                    quote_val = float(clean.iloc[-1])
        except Exception as exc:
            logger.debug("DAO quote unavailable for %s as of %s: %s", sym, val_date, exc)
            quote_val = None

        if quote_val is not None:
            cls._quote_cache[cache_key] = (now, quote_val)
        return quote_val

    @classmethod
    def price_trade(
        cls,
        trade: TradeNormalisation,
        valuation_date: Optional[date] = None,
        preloaded_quotes: Optional[Dict[str, Optional[float]]] = None,
    ) -> TradeValuation:
        """Calculate live mark-to-market level and P&L using Unified DAO data (fail-closed)."""
        val_date = valuation_date or date.today()
        start_date = val_date - timedelta(days=10)

        quotes: Dict[str, float] = {}
        missing_quote = False
        for sym in trade.dao_symbols:
            if preloaded_quotes is not None and sym in preloaded_quotes:
                val = preloaded_quotes[sym]
            else:
                val = cls.get_symbol_quote(sym, val_date, start_date)
            if val is None:
                missing_quote = True
            else:
                quotes[sym] = float(val)

        current_lvl: Optional[float] = None
        if not missing_quote and trade.pricing_expression:
            raw_lvl = cls._evaluate_expression(trade.pricing_expression, quotes)
            if raw_lvl is not None:
                # Canonical curves store yields in %; convert spread expressions to bp when trade unit is bp
                if trade.unit == "bp" and trade.quote_convention == "spread":
                    current_lvl = round(raw_lvl * 100.0, 4)
                else:
                    current_lvl = raw_lvl

        pnl = None
        pct_target = None
        status = "ACTIVE"
        data_status = DataStatus.VALID.value

        if current_lvl is None:
            status = "UNPRICED"
            data_status = DataStatus.UNAVAILABLE.value
        elif trade.entry is not None:
            scale_bp = 100.0 if (trade.unit == "bp" and trade.quote_convention == "yield") else 1.0
            raw_diff = (current_lvl - trade.entry) * trade.sign * scale_bp
            pnl = round(raw_diff, 4)

            if trade.target is not None:
                total_target_diff = abs(trade.target - trade.entry) * scale_bp
                if total_target_diff > 0:
                    pct_target = round((pnl / total_target_diff) * 100.0, 1)

            if trade.target is not None:
                if (trade.sign == 1 and current_lvl >= trade.target) or (trade.sign == -1 and current_lvl <= trade.target):
                    status = "TARGET_HIT"
            if trade.stop is not None:
                if (trade.sign == 1 and current_lvl <= trade.stop) or (trade.sign == -1 and current_lvl >= trade.stop):
                    status = "STOPPED_OUT"

        return TradeValuation(
            instrument_label=trade.instrument_label,
            asset_class=trade.asset_class,
            direction=trade.direction,
            sign=trade.sign,
            entry_level=trade.entry,
            current_market_level=current_lvl,
            target_level=trade.target,
            stop_level=trade.stop,
            unit=trade.unit or "bp",
            unrealized_pnl=pnl,
            pnl_percent_to_target=pct_target,
            status=status,
            underlying_quotes=quotes,
            pricing_expression=trade.pricing_expression,
            data_status=data_status,
        )

    @classmethod
    def batch_price_trades(
        cls,
        trades: List[TradeNormalisation],
        valuation_date: Optional[date] = None,
    ) -> List[TradeValuation]:
        """Evaluate a batch of normalized trades with pre-fetched canonical symbol quotes."""
        val_date = valuation_date or date.today()
        start_date = val_date - timedelta(days=10)

        unique_syms = {s for t in trades for s in t.dao_symbols}
        quotes: Dict[str, Optional[float]] = {}
        if unique_syms:
            from concurrent.futures import ThreadPoolExecutor, as_completed

            with ThreadPoolExecutor(max_workers=min(8, len(unique_syms))) as executor:
                future_to_sym = {
                    executor.submit(cls.get_symbol_quote, s, val_date, start_date): s
                    for s in unique_syms
                }
                for future in as_completed(future_to_sym):
                    s = future_to_sym[future]
                    try:
                        quotes[s] = future.result()
                    except Exception:
                        quotes[s] = None

        return [cls.price_trade(t, valuation_date=val_date, preloaded_quotes=quotes) for t in trades]

    @staticmethod
    def _evaluate_expression(expr: Optional[str], quotes: Dict[str, float]) -> Optional[float]:
        """Safely evaluate algebraic pricing expression over quotes via AST."""
        if not expr:
            return None
        safe_expr = expr
        for sym in sorted(quotes.keys(), key=len, reverse=True):
            safe_expr = re.sub(rf"\b{re.escape(sym)}\b", str(quotes[sym]), safe_expr)

        try:
            if not re.match(r"^[\d\s\+\-\*\/\.\(\)]+$", safe_expr):
                return None
            return round(_safe_eval_arithmetic(safe_expr), 4)
        except Exception:
            return None
