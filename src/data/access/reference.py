"""Typed access to instrument metadata and trading calendars."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING, Callable, Protocol, Sequence

from sqlalchemy import text

from .types import DataResult, DataStatus, DataWarning

if TYPE_CHECKING:
    import pandas as pd
    from sqlalchemy.engine import Engine


CANONICAL_TICKER_MAP: dict[str, str] = {
    # G10 & Major FX Pairs (Shorthand & ISO Slash)
    "USDJPY": "USDJPY Curncy",
    "USD/JPY": "USDJPY Curncy",
    "EURUSD": "EURUSD Curncy",
    "EUR/USD": "EURUSD Curncy",
    "GBPUSD": "GBPUSD Curncy",
    "GBP/USD": "GBPUSD Curncy",
    "AUDUSD": "AUDUSD Curncy",
    "AUD/USD": "AUDUSD Curncy",
    "USDCAD": "USDCAD Curncy",
    "USD/CAD": "USDCAD Curncy",
    "USDCHF": "USDCHF Curncy",
    "USD/CHF": "USDCHF Curncy",
    "NZDUSD": "NZDUSD Curncy",
    "NZD/USD": "NZDUSD Curncy",
    "USDCNH": "USDCNH Curncy",
    "USD/CNH": "USDCNH Curncy",
    "USDCNY": "USDCNY Curncy",
    "USD/CNY": "USDCNY Curncy",
    "EURJPY": "EURJPY Curncy",
    "EUR/JPY": "EURJPY Curncy",
    "GBPJPY": "GBPJPY Curncy",
    "GBP/JPY": "GBPJPY Curncy",
    "AUDJPY": "AUDJPY Curncy",
    "AUD/JPY": "AUDJPY Curncy",
    "CADJPY": "CADJPY Curncy",
    "CAD/JPY": "CADJPY Curncy",
    "CHFJPY": "CHFJPY Curncy",
    "CHF/JPY": "CHFJPY Curncy",
    "NZDJPY": "NZDJPY Curncy",
    "NZD/JPY": "NZDJPY Curncy",
    "EURGBP": "EURGBP Curncy",
    "EUR/GBP": "EURGBP Curncy",
    "EURCHF": "EURCHF Curncy",
    "EUR/CHF": "EURCHF Curncy",
    "EURAUD": "EURAUD Curncy",
    "EUR/AUD": "EURAUD Curncy",
    "EURCAD": "EURCAD Curncy",
    "EUR/CAD": "EURCAD Curncy",
    "AUDNZD": "AUDNZD Curncy",
    "AUD/NZD": "AUDNZD Curncy",
    "AUDCAD": "AUDCAD Curncy",
    "AUD/CAD": "AUDCAD Curncy",
    "GBPAUD": "GBPAUD Curncy",
    "GBP/AUD": "GBPAUD Curncy",
    "GBPCAD": "GBPCAD Curncy",
    "GBP/CAD": "GBPCAD Curncy",
    "USDMXN": "USDMXN Curncy",
    "USD/MXN": "USDMXN Curncy",
    "USDZAR": "USDZAR Curncy",
    "USD/ZAR": "USDZAR Curncy",
    "USDTRY": "USDTRY Curncy",
    "USD/TRY": "USDTRY Curncy",
    "USDKRW": "USDKRW Curncy",
    "USD/KRW": "USDKRW Curncy",
    "USDSGD": "USDSGD Curncy",
    "USD/SGD": "USDSGD Curncy",
    "USDTHB": "USDTHB Curncy",
    "USD/THB": "USDTHB Curncy",
    "USDTWD": "USDTWD Curncy",
    "USD/TWD": "USDTWD Curncy",
    "USDINR": "USDINR Curncy",
    "USD/INR": "USDINR Curncy",
    "USDIDR": "USDIDR Curncy",
    "USD/IDR": "USDIDR Curncy",
    "USDMYR": "USDMYR Curncy",
    "USD/MYR": "USDMYR Curncy",
    "USDPHP": "USDPHP Curncy",
    "USD/PHP": "USDPHP Curncy",
    # Sovereign Bond Yields & Rates
    "GVSK10YR": "GVSK10YR Index",
    "GVSK10YR Index": "GVSK10YR Index",
    "KTB10Y": "GVSK10YR Index",
    "KTB 10Y": "GVSK10YR Index",
    "KTB": "GVSK10YR Index",
    # Base Currencies & FX Indices
    "JPY": "JPY Curncy",
    "EUR": "EUR Curncy",
    "GBP": "GBP Curncy",
    "AUD": "AUD Curncy",
    "CAD": "CAD Curncy",
    "CHF": "CHF Curncy",
    "NZD": "NZD Curncy",
    "CNH": "CNH Curncy",
    "CNY": "CNY Curncy",
    "SGD": "SGD Curncy",
    "THB": "THB Curncy",
    "KRW": "KRW Curncy",
    "DXY": "DXY Curncy",
    "BBDXY": "BBDXY Index",
    "ASIADOLR": "ASIADOLR Index",
    "LACI": "LACI Index",
    # Precious Metals & Commodities
    "XAU": "XAU Curncy",
    "XAUUSD": "XAU Curncy",
    "GOLD": "XAU Curncy",
    "XAG": "XAG Curncy",
    "XAGUSD": "XAG Curncy",
    "SILVER": "XAG Curncy",
    "GC1": "GC1 Comdty",
    "CL1": "CL1 Comdty",
    "WTI": "CL1 Comdty",
    "CRUDE": "CL1 Comdty",
    "CO1": "CO1 Comdty",
    "BRENT": "CO1 Comdty",
    "CO2": "CO2 Comdty",
    "HGA": "HGA Comdty",
    "COPPER": "HGA Comdty",
    "LA1": "LA1 Comdty",
    "ALUMINUM": "LA1 Comdty",
    # Equities & Indices
    "HSI": "HSI Index",
    "HANG SENG": "HSI Index",
    "HANG SENG INDEX": "HSI Index",
    "HSTECH": "HSTECH Index",
    "HSCEI": "HSCEI Index",
    "SPX": "SPX Index",
    "S&P500": "SPX Index",
    "SP500": "SPX Index",
    "SPY": "SPY US Equity",
    "QQQ": "QQQ US Equity",
    "GLD": "GLD US Equity",
    "TLT": "TLT US Equity",
    "HYG": "HYG US Equity",
    "EEM": "EEM US Equity",
    "IWM": "IWM US Equity",
    "DIA": "DIA US Equity",
    "AGG": "AGG US Equity",
    "EFA": "EFA US Equity",
    "FXI": "FXI US Equity",
    "NDX": "NQA Index",
    "NASDAQ": "NQA Index",
    "NQA": "NQA Index",
    "VIX": "VIX Index",
    "KOSPI": "KOSPI Index",
    "KOSPI2": "KOSPI2 Index",
    "KOSPI200": "KOSPI2 Index",
    "KOSPI 200": "KOSPI2 Index",
    "FTSE_A50": "XIN9I Index",
    "FTSE CHINA A50": "XIN9I Index",
    "A50": "XIN9I Index",
    "TWSE": "TWSE Index",
    "DAX": "DAX Index",
    "CAC": "CAC Index",
    "AS51": "AS51 Index",
    "ASX200": "AS51 Index",
    "AEX": "AEX Index",
    "000300": "000300 Index",
    "CSI300": "000300 Index",
    "CSI 300": "000300 Index",
    "SHSZ300": "000300 Index",
    "SHSZ300 Index": "000300 Index",
    "ES1": "ES1 Index",
    "NQ1": "NQ1 Index",
    "XLE": "XLE US Equity",
    # Rates, Yields & Fixings (Canonical Verified Symbols)
    "US10Y": "USGG10YR Index",
    "USGG10Y": "USGG10YR Index",
    "USGG10YR": "USGG10YR Index",
    "US10": "USGG10YR Index",
    "US2Y": "USGG2YR Index",
    "USGG2Y": "USGG2YR Index",
    "USGG2YR": "USGG2YR Index",
    "US5Y": "USGG5YR Index",
    "USGG5Y": "USGG5YR Index",
    "USGG5YR": "USGG5YR Index",
    "US30Y": "USGG30YR Index",
    "USGG30Y": "USGG30YR Index",
    "USGG30YR": "USGG30YR Index",
    # Global Sovereign Bond Yields (G7 + Asia)
    "GER2Y": "GDBR2 Index",
    "GER5Y": "GDBR5 Index",
    "GER10Y": "GDBR10 Index",
    "GER30Y": "GDBR30 Index",
    "GDBR10Y": "GDBR10 Index",
    "JPN2Y": "GJGB2 Index",
    "JPN5Y": "GJGB5 Index",
    "JPN10Y": "GJGB10 Index",
    "JPN30Y": "GJGB30 Index",
    "GJGB10Y": "GJGB10 Index",
    "UK2Y": "GUKG2 Index",
    "UK5Y": "GUKG5 Index",
    "UK10Y": "GUKG10 Index",
    "UK30Y": "GUKG30 Index",
    "GUKG10Y": "GUKG10 Index",
    "CAN2Y": "GCAN2YR Index",
    "CAN5Y": "GCAN5YR Index",
    "CAN10Y": "GCAN10YR Index",
    "CAN30Y": "GCAN30YR Index",
    "FRA2Y": "GFRN2 Index",
    "FRA5Y": "GFRN5 Index",
    "FRA10Y": "GFRN10 Index",
    "FRA30Y": "GFRN30 Index",
    "ITA2Y": "GBTPGR2 Index",
    "ITA5Y": "GBTPGR5 Index",
    "ITA10Y": "GBTPGR10 Index",
    "ITA30Y": "GBTPGR30 Index",
    "AUD2Y": "GACGB2 Index",
    "AUD5Y": "GACGB5 Index",
    "AUD10Y": "GACGB10 Index",
    "AUD30Y": "GACGB30 Index",
    "GACGB10Y": "GACGB10 Index",
    "NZD2Y": "GNZGB2 Index",
    "NZD5Y": "GNZGB5 Index",
    "NZD10Y": "GNZGB10 Index",
    "SWISS10Y": "GSWISS10 Index",
    "CNY2Y": "GCNY2YR Index",
    "CNY5Y": "GCNY5YR Index",
    "CNY10Y": "GCNY10YR Index",
    "CNY30Y": "GCNY30YR Index",
    "GCNY10Y": "GCNY10YR Index",
    "KRW2Y": "GVSK2YR Index",
    "KRW5Y": "GVSK5YR Index",
    "KRW10Y": "GVSK10YR Index",
    "KRW30Y": "GVSK30YR Index",
    "GVSK10Y": "GVSK10YR Index",
    "SGD2Y": "MASB2Y Index",
    "SGD5Y": "MASB5Y Index",
    "SGD10Y": "MASB10Y Index",
    "SGD20Y": "MASB20Y Index",
    "SGD30Y": "MASB30Y Index",
    "MASB10": "MASB10Y Index",
    "INR2Y": "GIND2YR Index",
    "INR5Y": "GIND5YR Index",
    "INR10Y": "GIND10YR Index",
    "GIND10Y": "GIND10YR Index",
    "IDR2Y": "GIDN2YR Index",
    "IDR5Y": "GIDN5YR Index",
    "IDR10Y": "GIDN10YR Index",
    "GIDN10Y": "GIDN10YR Index",
    # Benchmark OIS & Rates Swaps
    "USOSFR1": "USOSFR1 Curncy",
    "USOSFR2": "USOSFR2 Curncy",
    "USOSFR5": "USOSFR5 Curncy",
    "USOSFR10": "USOSFR10 Curncy",
    "USOSFR30": "USOSFR30 Curncy",
    "EUSA1": "EUSA1 Curncy",
    "EUSA2": "EUSA2 Curncy",
    "EUSA5": "EUSA5 Curncy",
    "EUSA10": "EUSA10 Curncy",
    "EUSA30": "EUSA30 Curncy",
    "JYSO1": "JYSO1 Curncy",
    "JYSO2": "JYSO2 Curncy",
    "JYSO5": "JYSO5 Curncy",
    "JYSO10": "JYSO10 Curncy",
    "JYSO30": "JYSO30 Curncy",
    "BPSWS1": "BPSWS1 Curncy",
    "BPSWS2": "BPSWS2 Curncy",
    "BPSWS5": "BPSWS5 Curncy",
    "BPSWS10": "BPSWS10 Curncy",
    "BPSWS30": "BPSWS30 Curncy",
    "CDSO1": "CDSO1 Curncy",
    "CDSO2": "CDSO2 Curncy",
    "CDSO5": "CDSO5 Curncy",
    "CDSO10": "CDSO10 Curncy",
    "SDSOA1": "SDSOA1 Curncy",
    "SDSOA2": "SDSOA2 Curncy",
    "SDSOA5": "SDSOA5 Curncy",
    "SDSOA10": "SDSOA10 Curncy",
    "SDSOA30": "SDSOA30 Curncy",
    "CCSWNI1": "CCSWNI1 Curncy",
    "CCSWNI2": "CCSWNI2 Curncy",
    "CCSWNI5": "CCSWNI5 Curncy",
    "CCSWNI10": "CCSWNI10 Curncy",
    "HDSW1": "HDSW1 Curncy",
    "HDSW2": "HDSW2 Curncy",
    "HDSW5": "HDSW5 Curncy",
    "HDSW10": "HDSW10 Curncy",
    "KWSWO1": "KWSWO1 Curncy",
    "KWSWO2": "KWSWO2 Curncy",
    "KWSWO5": "KWSWO5 Curncy",
    "KWSWO10": "KWSWO10 Curncy",
    "KWSWNI1": "KWSWNI1 Curncy",
    "KWSWNI2": "KWSWNI2 Curncy",
    "KWSWNI5": "KWSWNI5 Curncy",
    "KWSWNI10": "KWSWNI10 Curncy",
    # Fixings
    "FED_RATE": "FEDL01 Index",
    "FEDL01": "FEDL01 Index",
    "DFF": "FEDL01 Index",
    "SOFRRATE": "SOFRRATE Index",
    "ESTRON": "ESTRON Index",
    "EUR003M": "EUR003M Index",
    "MUTSCALM": "MUTSCALM Index",
    "SONIO/N": "SONIO/N Index",
    "SIBCSORA": "SIBCSORA Index",
    "HIHD03M": "HIHD03M Index",
    "KWCDC": "KWCDC Index",
    "BBSW3M": "BBSW3M Index",
    "CNRR007": "CNRR007 Index",
    "DR007": "CNRR007 Index",
    "ESTR": "ESTRON Index",
    "TY1": "TY1 Comdty",
    "TY": "TY1 Comdty",
    "FV1": "FV1 Comdty",
    "FV": "FV1 Comdty",
    "TU1": "TU1 Comdty",
    "TU": "TU1 Comdty",
    "FF1": "FF1 Comdty",
    "FF": "FF1 Comdty",
    "FF2": "FF2 Comdty",
    "FF3": "FF3 Comdty",
    "FF4": "FF4 Comdty",
    "FF5": "FF5 Comdty",
    "FF6": "FF6 Comdty",
    "FF7": "FF7 Comdty",
    "FF8": "FF8 Comdty",
    "FF9": "FF9 Comdty",
    "FF10": "FF10 Comdty",
    "FF11": "FF11 Comdty",
    "FF12": "FF12 Comdty",
    "SFR1": "SFR1 Comdty",
    "SFR": "SFR1 Comdty",
    "SFR2": "SFR2 Comdty",
    "SFR3": "SFR3 Comdty",
    "SFR4": "SFR4 Comdty",
    "SFR5": "SFR5 Comdty",
    "SFR6": "SFR6 Comdty",
    "SFR7": "SFR7 Comdty",
    "SFR8": "SFR8 Comdty",
}


ISO_CURRENCY_CODES: frozenset[str] = frozenset(
    {
        "USD", "EUR", "JPY", "GBP", "AUD", "CAD", "CHF", "NZD", "CNH", "CNY",
        "HKD", "SGD", "KRW", "TWD", "INR", "IDR", "MYR", "PHP", "THB", "VND",
        "ZAR", "MXN", "TRY", "BRL", "CLP", "COP", "PEN", "PLN", "CZK", "HUF",
        "ILS", "SAR", "AED", "SEK", "NOK", "DKK", "RUB", "DXY",
    }
)


def resolve_canonical_symbol(symbol: str) -> str:
    """Map any alias, shorthand, or slash notation to the single canonical storage symbol."""
    if not symbol or not isinstance(symbol, str):
        return symbol
    cleaned = symbol.strip()
    if not cleaned:
        return cleaned

    # Already fully-qualified yellow key
    suffixes = (" Curncy", " Index", " Comdty", " Equity", " Corp", " Govt", " Mtge", " Muni", " Pfd")
    if any(cleaned.endswith(suffix) for suffix in suffixes):
        return cleaned

    # Direct dictionary lookup
    if cleaned in CANONICAL_TICKER_MAP:
        return CANONICAL_TICKER_MAP[cleaned]
    upper = cleaned.upper()
    if upper in CANONICAL_TICKER_MAP:
        return CANONICAL_TICKER_MAP[upper]

    # Slash notation normalization (e.g., USD/JPY -> USDJPY)
    unslashed = upper.replace("/", "")
    if unslashed in CANONICAL_TICKER_MAP:
        return CANONICAL_TICKER_MAP[unslashed]

    # 6-letter FX currency pair default
    if len(unslashed) == 6 and unslashed.isalpha():
        c1, c2 = unslashed[:3], unslashed[3:]
        if c1 in ISO_CURRENCY_CODES or c2 in ISO_CURRENCY_CODES:
            return f"{unslashed} Curncy"

    # 3-letter base currency default (strictly validated against ISO currencies)
    if len(unslashed) == 3 and unslashed in ISO_CURRENCY_CODES:
        return f"{unslashed} Curncy"

    return cleaned


def resolve_canonical_batch(symbols: Sequence[str]) -> tuple[str, ...]:
    """Map a sequence of symbols to their canonical storage representations."""
    return tuple(resolve_canonical_symbol(s) for s in symbols)


class ReferenceRepository(Protocol):
    def instruments(self, symbols: Sequence[str]) -> pd.DataFrame: ...

    def calendar(self, exchange: str, year: int) -> pd.DataFrame: ...


class SQLReferenceRepository:
    """Read reference data without exposing the database engine."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def instruments(self, symbols: Sequence[str]) -> pd.DataFrame:
        import pandas as pd

        canonical_symbols = resolve_canonical_batch([s.strip() for s in symbols if s.strip()])
        normalized = tuple(dict.fromkeys(canonical_symbols))
        if normalized:
            placeholders = ", ".join(f":symbol_{index}" for index in range(len(normalized)))
            statement = text(
                "SELECT DISTINCT symbol FROM daily_prices "
                f"WHERE symbol IN ({placeholders}) ORDER BY symbol"
            )
            params = {f"symbol_{index}": symbol for index, symbol in enumerate(normalized)}
            return pd.read_sql(statement, self._engine, params=params)
        else:
            try:
                statement = text(
                    "SELECT DISTINCT symbol FROM daily_prices "
                    "WHERE trade_date >= DATE_SUB(NOW(), INTERVAL 30 DAY) ORDER BY symbol"
                )
                res = pd.read_sql(statement, self._engine)
                if not res.empty:
                    return res
            except Exception:
                pass
            statement = text("SELECT DISTINCT symbol FROM daily_prices ORDER BY symbol")
            return pd.read_sql(statement, self._engine)

    def calendar(self, exchange: str, year: int) -> pd.DataFrame:
        import pandas as pd

        dates = pd.bdate_range(start=f"{year}-01-01", end=f"{year}-12-31")
        return pd.DataFrame(
            {
                "trade_date": dates.date,
                "is_business_day": True,
                "exchange": exchange,
            }
        )


class ReferenceService:
    def __init__(self, repository: ReferenceRepository) -> None:
        self._repository = repository

    def instruments(self, symbols: Sequence[str] = ()) -> DataResult[pd.DataFrame]:
        return self._read(
            dataset_id="reference.instruments",
            read=lambda: self._repository.instruments(symbols),
        )

    def calendar(self, exchange: str = "US", year: int = 2026) -> DataResult[pd.DataFrame]:
        if not exchange.strip():
            raise ValueError("exchange must not be empty")
        if not 1900 <= year <= 2200:
            raise ValueError("year must be between 1900 and 2200")
        result = self._read(
            dataset_id=f"reference.calendar.{exchange}.{year}",
            read=lambda: self._repository.calendar(exchange, year),
        )
        if result.status is DataStatus.VALID:
            return DataResult(
                data=result.data,
                status=DataStatus.DEGRADED,
                source=result.source,
                as_of=result.as_of,
                retrieved_at=result.retrieved_at,
                coverage=result.coverage,
                warnings=(
                    DataWarning(
                        code="ESTIMATED_TRADING_CALENDAR",
                        message="Calendar excludes weekends but is not holiday-verified.",
                        severity="warning",
                        details={"exchange": exchange, "year": year},
                    ),
                ),
            )
        return result

    def resolve_canonical(self, symbol: str) -> str:
        """Map any alias to its canonical storage ticker."""
        return resolve_canonical_symbol(symbol)

    def resolve_canonical_batch(self, symbols: Sequence[str]) -> tuple[str, ...]:
        """Map a collection of aliases to their canonical storage tickers."""
        return resolve_canonical_batch(symbols)

    def _read(
        self,
        *,
        dataset_id: str,
        read: Callable[[], pd.DataFrame],
    ) -> DataResult[pd.DataFrame]:
        retrieved_at = datetime.now(timezone.utc)
        try:
            frame = read()
        except Exception as exc:
            return _unavailable(dataset_id, retrieved_at, type(exc).__name__)
        if frame is None or frame.empty:
            return _unavailable(dataset_id, retrieved_at, "empty_result")
        return DataResult(
            data=frame,
            status=DataStatus.VALID,
            source="canonical",
            as_of=retrieved_at,
            retrieved_at=retrieved_at,
            coverage=1.0,
        )


def _unavailable(
    dataset_id: str,
    retrieved_at: datetime,
    reason: str,
) -> DataResult[pd.DataFrame]:
    return DataResult(
        data=None,
        status=DataStatus.UNAVAILABLE,
        source="canonical",
        retrieved_at=retrieved_at,
        missing=(dataset_id,),
        warnings=(
            DataWarning(
                code="REFERENCE_DATA_UNAVAILABLE",
                message=f"Required reference data {dataset_id!r} is unavailable.",
                severity="critical",
                details={"dataset_id": dataset_id, "reason": reason},
            ),
        ),
    )


__all__ = [
    "CANONICAL_TICKER_MAP",
    "ReferenceRepository",
    "ReferenceService",
    "SQLReferenceRepository",
    "resolve_canonical_batch",
    "resolve_canonical_symbol",
]
