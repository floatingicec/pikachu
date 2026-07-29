"""Typed access to instrument metadata and trading calendars."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING, Callable, Protocol, Sequence

from sqlalchemy import text

from .types import DataResult, DataStatus, DataWarning

if TYPE_CHECKING:
    import pandas as pd
    from sqlalchemy.engine import Engine


class ReferenceRepository(Protocol):
    def instruments(self, symbols: Sequence[str]) -> pd.DataFrame: ...

    def calendar(self, exchange: str, year: int) -> pd.DataFrame: ...


class SQLReferenceRepository:
    """Read reference data without exposing the database engine."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def instruments(self, symbols: Sequence[str]) -> pd.DataFrame:
        import pandas as pd

        normalized = tuple(dict.fromkeys(symbol.strip() for symbol in symbols if symbol.strip()))
        if normalized:
            placeholders = ", ".join(f":symbol_{index}" for index in range(len(normalized)))
            statement = text(
                "SELECT DISTINCT symbol FROM daily_prices "
                f"WHERE symbol IN ({placeholders}) ORDER BY symbol"
            )
            params = {f"symbol_{index}": symbol for index, symbol in enumerate(normalized)}
        else:
            statement = text("SELECT DISTINCT symbol FROM daily_prices ORDER BY symbol")
            params = {}
        return pd.read_sql(statement, self._engine, params=params)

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


__all__ = ["ReferenceRepository", "ReferenceService", "SQLReferenceRepository"]
