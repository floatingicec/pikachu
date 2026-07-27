"""Typed access to stored trading signals and portfolio positions."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING, Callable, Protocol

from sqlalchemy import text

from .types import DataResult, DataStatus, DataWarning

if TYPE_CHECKING:
    import pandas as pd
    from sqlalchemy.engine import Engine


class TradingRepository(Protocol):
    """Storage boundary for trading reads."""

    def signals(self, strategy_id: str | None = None) -> pd.DataFrame: ...

    def positions(self, portfolio_id: str) -> pd.DataFrame: ...


class SQLTradingRepository:
    """Read trading state through parameterized, fixed-schema SQL."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def signals(self, strategy_id: str | None = None) -> pd.DataFrame:
        import pandas as pd

        where_clause = ""
        params: dict[str, object] = {}
        if strategy_id is not None:
            where_clause = " WHERE strategy = :strategy_id"
            params["strategy_id"] = strategy_id
        statement = text(
            """
            SELECT timestamp, pair, direction, strategy, confidence,
                   entry_price, is_optimal, forward_pips_pnl
            FROM fx_signal_log
            """
            + where_clause
            + " ORDER BY timestamp DESC LIMIT 200"
        )
        return pd.read_sql(statement, self._engine, params=params)

    def positions(self, portfolio_id: str) -> pd.DataFrame:
        import pandas as pd

        if portfolio_id != "main":
            raise LookupError(f"portfolio is not registered: {portfolio_id}")
        statement = text(
            """
            SELECT trade_id, pair, direction, entry_date, status,
                   current_mtm_pips, realised_pnl_pips
            FROM fx_active_trades
            ORDER BY entry_date DESC
            """
        )
        return pd.read_sql(statement, self._engine)


class TradingService:
    """Return trading data without converting failures into empty successes."""

    def __init__(self, repository: TradingRepository) -> None:
        self._repository = repository

    def signals(self, strategy_id: str | None = None) -> DataResult[pd.DataFrame]:
        return self._read(
            dataset_id="trading.signals",
            read=lambda: self._repository.signals(strategy_id),
        )

    def positions(self, portfolio_id: str = "main") -> DataResult[pd.DataFrame]:
        return self._read(
            dataset_id=f"trading.positions.{portfolio_id}",
            read=lambda: self._repository.positions(portfolio_id),
        )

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
                code="TRADING_DATA_UNAVAILABLE",
                message=f"Required trading data {dataset_id!r} is unavailable.",
                severity="critical",
                details={"dataset_id": dataset_id, "reason": reason},
            ),
        ),
    )


__all__ = ["SQLTradingRepository", "TradingRepository", "TradingService"]
