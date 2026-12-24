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


class TradeNormalizer:
    """
    Normalizes free-text trade recommendation strings into structured, priceable objects backed by the project's DAO.
    """

    @classmethod
    def normalize_trade_text(cls, raw_trade: str, source_dealer: str = "Dealer") -> TradeNormalisation:
        """
        Parses trade text into a TradeNormalisation instance using deterministic pricing rules,
        compiling rates curve steepeners/flatteners, butterflies, outrights, and FX into DAO pricing formulas.
        """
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

        # Check 3-Leg Curve Fly (e.g. 2s5s10s, 5s10s30s)
        fly_match = re.search(r'([A-Za-z]{3})?\s*(\d+)s(\d+)s(\d+)s?', text, re.IGNORECASE)
        # Check 2-Leg Curve Spread (e.g. 2s10s, 5s30s)
        spread_match = re.search(r'([A-Za-z]{3})?\s*(\d+)s(\d+)s?(?!\d)', text, re.IGNORECASE)

        if fly_match:
            ccy = (fly_match.group(1) or "USD").upper()
            t1 = fly_match.group(2)
            t2 = fly_match.group(3)
            t3 = fly_match.group(4)

            asset_class = "Rates Fly"
            instrument_label = f"{ccy} {t1}s{t2}s{t3}s Fly"
            sym1 = f"{ccy}_SOFR_{t1}Y"
            sym2 = f"{ccy}_SOFR_{t2}Y"
            sym3 = f"{ccy}_SOFR_{t3}Y"
            dao_symbols = [sym1, sym2, sym3]
            pricing_expr = f"-1 * {sym1} + 2 * {sym2} - 1 * {sym3}"
            quote_convention = "spread"
            direction = "fly"
            sign = 1

        elif spread_match:
            ccy = (spread_match.group(1) or "USD").upper()
            t1 = spread_match.group(2)
            t2 = spread_match.group(3)

            asset_class = "Rates Curve"
            instrument_label = f"{ccy} {t1}s{t2}s"
            sym1 = f"{ccy}_SOFR_{t1}Y"
            sym2 = f"{ccy}_SOFR_{t2}Y"
            dao_symbols = [sym1, sym2]
            quote_convention = "spread"

            if "steep" in low or "pay" in low:
                direction = "steepener"
                sign = 1  # 10Y - 2Y widens
                pricing_expr = f"{sym2} - {sym1}"
            elif "flat" in low or "rec" in low:
                direction = "flattener"
                sign = -1
                pricing_expr = f"{sym2} - {sym1}"
            else:
                direction = "steepener"
                sign = 1
                pricing_expr = f"{sym2} - {sym1}"

        # Check FX Spot / Vol
        elif any(pair in low for pair in ["eurusd", "usdjpy", "gbpusd", "audusd", "usdcad", "usdcnh", "eur/usd", "usd/jpy"]):
            asset_class = "FX Spot"
            pair_match = re.search(r'(eurusd|usdjpy|gbpusd|audusd|usdcad|usdcnh|eur/usd|usd/jpy)', low)
            pair_clean = pair_match.group(1).replace("/", "").upper() if pair_match else "EURUSD"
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
                direction = "long" if "buy" in low or "long" in low else "short"
                sign = 1 if direction == "long" else -1
            else:
                pricing_expr = sym
                if "short" in low or "sell" in low:
                    direction = "short"
                    sign = -1
                else:
                    direction = "long"
                    sign = 1

        # Outright duration
        elif any(w in low for w in ["ust 10y", "10y bund", "10y gilt", "10y jgb", "treasury 10y", "long duration"]):
            asset_class = "Rates Outrights"
            instrument_label = "UST 10Y Yield"
            sym = "UST_10Y"
            dao_symbols = [sym]
            quote_convention = "yield"
            unit = "bp"
            pricing_expr = sym
            if "long" in low or "receive" in low or "buy" in low:
                direction = "receive"
                sign = -1  # Yield dropping is profitable
            else:
                direction = "pay"
                sign = 1
        # Equity Index & Macro-Equity Strategy Trades
        elif any(
            kw in low
            for kw in (
                "s&p 500", "spx", "nasdaq", "ndx", "stoxx", "sx5e", "nikkei", "nky",
                "topix", "kospi", "hang seng", "hsi", "csi 300", "nifty", "russell 2000",
                "rty", "msci em",
            )
        ):
            eq_map = (
                (("s&p 500", "spx"), ("S&P 500 (SPX)", "SPX Index")),
                (("nasdaq", "ndx"), ("Nasdaq 100 (NDX)", "NDX Index")),
                (("stoxx", "sx5e"), ("Euro Stoxx 50 (SX5E)", "SX5E Index")),
                (("nikkei", "nky"), ("Nikkei 225 (NKY)", "NKY Index")),
                (("topix",), ("TOPIX", "TPX Index")),
                (("kospi",), ("KOSPI", "KOSPI Index")),
                (("hang seng", "hsi"), ("Hang Seng (HSI)", "HSI Index")),
                (("csi 300",), ("CSI 300", "SHSZ300 Index")),
                (("nifty",), ("Nifty 50", "NIFTY Index")),
                (("russell 2000", "rty"), ("Russell 2000 (RTY)", "RTY Index")),
                (("msci em",), ("MSCI EM (MXEF)", "MXEF Index")),
            )
            label_base, eq_sym = "Global Equities (SPX)", "SPX Index"
            for aliases, (lbl, sym_code) in eq_map:
                if any(a in low for a in aliases):
                    label_base, eq_sym = lbl, sym_code
                    break
            asset_class = "Equities"
            dao_symbols = [eq_sym]
            pricing_expr = eq_sym
            quote_convention = "index"
            unit = "px"
            if any(w in low for w in ("short", "underweight", "sell", "put")):
                direction = "short"
                sign = -1
                instrument_label = f"{label_base} Short / UW"
            else:
                direction = "long"
                sign = 1
                instrument_label = f"{label_base} Long / OW"
        # Macro Commodities Strategy Trades (Gold / Crude / Copper)
        elif any(kw in low for kw in ("gold", "xau", "brent", "wti", "copper")):
            asset_class = "Commodities"
            if "gold" in low or "xau" in low:
                label_base, cmd_sym = "Gold (XAU)", "XAU Curncy"
            elif "brent" in low:
                label_base, cmd_sym = "Brent Crude", "CO1 Comdty"
            elif "wti" in low:
                label_base, cmd_sym = "WTI Crude", "CL1 Comdty"
            else:
                label_base, cmd_sym = "Copper", "HG1 Comdty"
            dao_symbols = [cmd_sym]
            pricing_expr = cmd_sym
            quote_convention = "price"
            unit = "px"
            if any(w in low for w in ("short", "underweight", "sell")):
                direction = "short"
                sign = -1
                instrument_label = f"{label_base} Short"
            else:
                direction = "long"
                sign = 1
                instrument_label = f"{label_base} Long"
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
