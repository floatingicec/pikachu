"""
Quantitative Trade Idea Normalizer & DAO Pricing Compiler.
Translates free-text trade recommendations into TradeNormalisation schemas and DAO pricing formulas.
"""

import re
from typing import List, Optional
from src.rag.schemas.trade_idea import (
    TradeNormalisation,
    TradeAssetClass,
    TradeDirection,
    TradeUnit,
    TradeQuoteConvention,
)


VALID_ISO_CURRENCIES = frozenset({
    "USD", "EUR", "GBP", "JPY", "CHF", "AUD", "NZD", "CAD",
    "CNH", "CNY", "HKD", "SGD", "KRW", "TWD", "INR",
    "MXN", "ZAR", "BRL", "SEK", "NOK", "PLN", "CZK", "HUF",
    "THB", "IDR", "MYR", "PHP", "TRY", "ILS", "CLP", "COP",
})

_CCY_BENCHMARK_NAME = {
    "USD": "SOFR",
    "EUR": "ESTR",
    "GBP": "SONIA",
    "JPY": "TONAR",
    "CHF": "SARON",
    "AUD": "AONIA",
    "CAD": "CORRA",
    "SGD": "SORA",
    "HKD": "HIBOR",
    "CNH": "NDIRS",
    "CNY": "NDIRS",
    "KRW": "CD",
    "INR": "MIBOR",
}

_SOVEREIGN_OUTRIGHT_SPECS = (
    (("10y bund", "bund 10y", "german 10y", "dbr 10y", "bund"), "German 10Y Bund Yield", "DE_10Y"),
    (("10y gilt", "gilt 10y", "uk 10y", "ukt 10y", "gilt"), "UK 10Y Gilt Yield", "UK_10Y"),
    (("10y jgb", "jgb 10y", "japan 10y", "japanese 10y", "jgb"), "Japan 10Y JGB Yield", "JP_10Y"),
    (("10y oat", "oat 10y", "french 10y"), "French 10Y OAT Yield", "FR_10Y"),
    (("10y btp", "btp 10y", "italian 10y"), "Italian 10Y BTP Yield", "IT_10Y"),
    (("ust 10y", "10y ust", "treasury 10y", "10y treasury", "us 10y", "long duration", "short duration"), "UST 10Y Yield", "UST_10Y"),
)

_FX_PAIRS_PATTERN = (
    r'\b('
    r'eur/?usd|usd/?jpy|gbp/?usd|aud/?usd|nzd/?usd|usd/?cad|usd/?chf|'
    r'usd/?cnh|usd/?cny|usd/?sgd|usd/?hkd|usd/?krw|usd/?twd|usd/?inr|'
    r'usd/?mxn|usd/?zar|eur/?gbp|eur/?jpy|eur/?chf|gbp/?jpy|aud/?jpy'
    r')\b'
)


class TradeNormalizer:
    """
    Normalizes free-text trade recommendation strings into structured, priceable objects backed by the project's DAO.
    """

    @staticmethod
    def _resolve_curve_currency(prefix_candidate: Optional[str], full_text: str) -> str:
        """Resolve a valid ISO-3 currency code, ignoring English action stop-words like BUY/SELL/PAY."""
        if prefix_candidate:
            cand_u = prefix_candidate.strip().upper()
            if cand_u in VALID_ISO_CURRENCIES:
                return cand_u
        # Search for an explicit ISO-3 currency token anywhere in the trade text
        for tok in re.findall(r'\b([A-Za-z]{3})\b', full_text):
            tok_u = tok.upper()
            if tok_u in VALID_ISO_CURRENCIES:
                return tok_u
        # Regional sovereign hints
        low = full_text.lower()
        if any(w in low for w in ("bund", "estr", "euribor", "euro", "ecb")):
            return "EUR"
        if any(w in low for w in ("gilt", "sonia", "boe", "sterling")):
            return "GBP"
        if any(w in low for w in ("jgb", "tonar", "tona", "boj", "yen")):
            return "JPY"
        if any(w in low for w in ("saron", "snb", "swiss")):
            return "CHF"
        return "USD"

    @classmethod
    def normalize_trade_text(cls, raw_trade: str, source_dealer: str = "Dealer") -> TradeNormalisation:
        """
        Parses trade text into a TradeNormalisation instance using deterministic pricing rules,
        compiling rates curve steepeners/flatteners, butterflies, outrights, and FX into DAO pricing formulas.
        """
        del source_dealer
        text = raw_trade.strip()
        low = text.lower()

        # 1. Detect Asset Class & Instrument Label
        asset_class: TradeAssetClass = "Rates Curve"
        direction: TradeDirection = "long"
        sign: int = 1
        unit: TradeUnit = "bp"
        quote_convention: TradeQuoteConvention = "spread"
        pricing_expr: Optional[str] = None
        dao_symbols: List[str] = []
        entry: Optional[float] = None
        target: Optional[float] = None
        stop: Optional[float] = None

        # Regex for entry, target, stop with flexible prefixes and prepositions
        entry_match = re.search(r'(?:entry|enter(?:ing)?|at|from)\s*(?:at|from|[:@=])?\s*([+-]?\d+(?:\.\d+)?)', low)
        target_match = re.search(r'(?:target(?:ing)?|tp|objective|to)\s*(?:at|to|[:@=])?\s*([+-]?\d+(?:\.\d+)?)', low)
        stop_match = re.search(r'(?:stop(?:ping)?|sl|loss)\s*(?:at|loss|[:@=])?\s*([+-]?\d+(?:\.\d+)?)', low)

        if entry_match:
            try:
                entry = float(entry_match.group(1))
            except ValueError:
                pass
        if target_match:
            try:
                target = float(target_match.group(1))
            except ValueError:
                pass
        if stop_match:
            try:
                stop = float(stop_match.group(1))
            except ValueError:
                pass

        # Check 3-Leg Curve Fly (e.g. USD 2s5s10s, Buy 5s10s30s) with strict word boundaries
        fly_match = re.search(r'(?:\b([A-Za-z]{3})\s+)?\b(\d+)s(\d+)s(\d+)s?\b', text, re.IGNORECASE)
        # Check 2-Leg Curve Spread (e.g. EUR 2s10s, Pay 5s30s) with strict word boundaries
        spread_match = re.search(r'(?:\b([A-Za-z]{3})\s+)?\b(\d+)s(\d+)s?\b', text, re.IGNORECASE)
        fx_match = re.search(_FX_PAIRS_PATTERN, low)

        if fly_match:
            ccy = cls._resolve_curve_currency(fly_match.group(1), text)
            bench = _CCY_BENCHMARK_NAME.get(ccy, "IRS")
            t1, t2, t3 = fly_match.group(2), fly_match.group(3), fly_match.group(4)

            asset_class = "Rates Fly"
            instrument_label = f"{ccy} {t1}s{t2}s{t3}s Fly"
            sym1 = f"{ccy}_{bench}_{t1}Y"
            sym2 = f"{ccy}_{bench}_{t2}Y"
            sym3 = f"{ccy}_{bench}_{t3}Y"
            dao_symbols = [sym1, sym2, sym3]
            pricing_expr = f"-1 * {sym1} + 2 * {sym2} - 1 * {sym3}"
            quote_convention = "spread"
            direction = "fly"
            sign = -1 if any(w in low for w in ("receive belly", "buy fly", "long belly", "sell wings")) else 1

        elif spread_match:
            ccy = cls._resolve_curve_currency(spread_match.group(1), text)
            bench = _CCY_BENCHMARK_NAME.get(ccy, "IRS")
            t1, t2 = spread_match.group(2), spread_match.group(3)

            asset_class = "Rates Curve"
            instrument_label = f"{ccy} {t1}s{t2}s"
            sym1 = f"{ccy}_{bench}_{t1}Y"
            sym2 = f"{ccy}_{bench}_{t2}Y"
            dao_symbols = [sym1, sym2]
            quote_convention = "spread"
            pricing_expr = f"{sym2} - {sym1}"

            if "flat" in low or re.search(r'\brec(?:eive)?\b', low):
                direction = "flattener"
                sign = -1
            else:
                direction = "steepener"
                sign = 1  # Far tenor - near tenor widens

        elif fx_match:
            asset_class = "FX Spot"
            pair_clean = fx_match.group(1).replace("/", "").upper()
            instrument_label = f"{pair_clean} Spot"
            sym = f"{pair_clean} Curncy"
            dao_symbols = [sym]
            quote_convention = "price"
            unit = "px"

            if "vol" in low or "straddle" in low or "risk reversal" in low:
                asset_class = "FX Vol / Options"
                unit = "vol"
                quote_convention = "volatility"
                vol_sym = f"{pair_clean}_3M_ATM_VOL"
                dao_symbols = [vol_sym]
                pricing_expr = vol_sym
                direction = "long" if ("buy" in low or "long" in low) else "short"
                sign = 1 if direction == "long" else -1
            else:
                pricing_expr = sym
                if "short" in low or "sell" in low:
                    direction = "short"
                    sign = -1
                else:
                    direction = "long"
                    sign = 1

        else:
            matched_sov = None
            for triggers, label, sym in _SOVEREIGN_OUTRIGHT_SPECS:
                if any(re.search(rf'\b{re.escape(trig)}\b', low) for trig in triggers):
                    matched_sov = (label, sym)
                    break

            if matched_sov is not None:
                instrument_label, sym = matched_sov
                asset_class = "Rates Outrights"
                dao_symbols = [sym]
                quote_convention = "yield"
                unit = "bp"
                pricing_expr = sym
                if any(re.search(rf'\b{w}\b', low) for w in ("long", "receive", "buy")):
                    direction = "receive"
                    sign = -1  # Yield dropping is profitable
                else:
                    direction = "pay"
                    sign = 1
            else:
                instrument_label = text[:40]
                pricing_expr = None

        return TradeNormalisation(
            asset_class=asset_class,
            instrument_label=instrument_label,
            dao_symbols=dao_symbols,
            pricing_expression=pricing_expr,
            direction=direction,
            sign=sign,
            entry=entry,
            target=target,
            stop=stop,
            dealer_current=entry,
            unit=unit,
            quote_convention=quote_convention,
            priceable_claim=pricing_expr is not None,
            confidence=0.95 if pricing_expr else 0.70,
            rationale=text,
        )

    @classmethod
    def batch_normalize(cls, raw_trades: List[str], source_dealer: str = "Dealer") -> List[TradeNormalisation]:
        """Normalizes a list of trade bullet strings."""
        return [cls.normalize_trade_text(t, source_dealer=source_dealer) for t in raw_trades if t.strip()]
