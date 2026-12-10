"""Typed access to stored trading signals and portfolio positions."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from typing import TYPE_CHECKING, Callable, Protocol

from sqlalchemy import text

from .requests import PortfolioTradeRequest, SignalPublishRequest, TradeInitiationRequest
from .types import DataResult, DataStatus, DataWarning, DatasetPublishResult

if TYPE_CHECKING:
    import pandas as pd
    from sqlalchemy.engine import Engine


class TradingRepository(Protocol):
    """Storage boundary for trading reads."""

    def signals(self, strategy_id: str | None = None) -> pd.DataFrame: ...

    def positions(self, portfolio_id: str) -> pd.DataFrame: ...

    def performance(self) -> pd.DataFrame: ...

    def portfolios(self) -> pd.DataFrame: ...

    def portfolio_positions(self, portfolio_id: int) -> pd.DataFrame: ...

    def portfolio_trades(self, portfolio_id: int, limit: int) -> pd.DataFrame: ...

    def publish_signal(self, request: SignalPublishRequest) -> DatasetPublishResult: ...

    def initiate_trade(self, request: TradeInitiationRequest) -> DatasetPublishResult: ...

    def record_portfolio_trade(
        self, request: PortfolioTradeRequest
    ) -> DatasetPublishResult: ...


class SQLTradingRepository:
    """Read trading state through parameterized, fixed-schema SQL."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def signals(self, strategy_id: str | None = None) -> pd.DataFrame:
        import pandas as pd

        params: dict[str, object] = {}
        strategy_clause = ""
        if strategy_id is not None:
            strategy_clause = " AND strategy = :strategy_id"
            params["strategy_id"] = strategy_id
        statement = text(
            """
            SELECT signal_id, timestamp, asset, direction, strategy, confidence,
                   entry_price, target_price, stop_price, rationale, meta_json,
                   status
            FROM pikachu_v2.signals
            WHERE status = 'active'
            """
            + strategy_clause
            + " ORDER BY timestamp DESC"
        )
        return pd.read_sql(statement, self._engine, params=params)

    def positions(self, portfolio_id: str | int = "main") -> pd.DataFrame:
        import pandas as pd

        pid_str = str(portfolio_id).strip().lower()
        if pid_str in ("main", "fx", "default"):
            statement = text(
                """
                SELECT trade_id, pair, direction, entry_date, status,
                       current_mtm_pips, realised_pnl_pips
                FROM fx_active_trades
                ORDER BY entry_date DESC
                """
            )
            return pd.read_sql(statement, self._engine)
        elif pid_str.isdigit():
            return self.portfolio_positions(int(pid_str))
        else:
            try:
                statement = text(
                    """
                    SELECT pp.position_id, pp.portfolio_id, pp.ticker, pp.asset_class,
                           pp.quantity, pp.average_cost
                    FROM portfolio_positions pp
                    JOIN portfolios p ON pp.portfolio_id = p.portfolio_id
                    WHERE p.name = :pname
                    ORDER BY pp.ticker
                    """
                )
                df = pd.read_sql(statement, self._engine, params={"pname": str(portfolio_id)})
                if df.empty:
                    raise LookupError(f"portfolio is not registered: {portfolio_id}")
                return df
            except Exception:
                raise LookupError(f"portfolio is not registered: {portfolio_id}")

    def performance(self) -> pd.DataFrame:
        import pandas as pd

        return pd.read_sql(
            text(
                """
                SELECT strategy, total_signals, hit_rate, avg_pnl_bps,
                       sharpe_ratio, max_drawdown, updated_at
                FROM pikachu_v2.signal_performance
                ORDER BY strategy
                """
            ),
            self._engine,
        )

    def portfolios(self) -> pd.DataFrame:
        import pandas as pd

        return pd.read_sql(
            text(
                """
                SELECT portfolio_id, name, base_currency
                FROM portfolios
                ORDER BY name
                """
            ),
            self._engine,
        )

    def portfolio_positions(self, portfolio_id: int) -> pd.DataFrame:
        import pandas as pd

        return pd.read_sql(
            text(
                """
                SELECT position_id, portfolio_id, ticker, asset_class,
                       quantity, average_cost
                FROM portfolio_positions
                WHERE portfolio_id = :portfolio_id
                ORDER BY ticker
                """
            ),
            self._engine,
            params={"portfolio_id": portfolio_id},
        )

    def portfolio_trades(self, portfolio_id: int, limit: int) -> pd.DataFrame:
        import pandas as pd

        if not 1 <= limit <= 10_000:
            raise ValueError("limit must be between 1 and 10,000")
        return pd.read_sql(
            text(
                """
                SELECT trade_id, timestamp, ticker, trade_type,
                       quantity, price, notes
                FROM portfolio_trades
                WHERE portfolio_id = :portfolio_id
                ORDER BY timestamp DESC
                LIMIT :limit
                """
            ),
            self._engine,
            params={"portfolio_id": portfolio_id, "limit": limit},
        )

    def publish_signal(self, request: SignalPublishRequest) -> DatasetPublishResult:
        published_at = datetime.now(timezone.utc)
        with self._engine.begin() as connection:
            result = connection.execute(
                text(
                    """
                    INSERT INTO pikachu_v2.signals
                        (signal_id, timestamp, asset, direction, strategy,
                         confidence, entry_price, target_price, stop_price,
                         rationale, meta_json, status)
                    VALUES
                        (:signal_id, :timestamp, :asset, :direction, :strategy,
                         :confidence, :entry_price, :target_price, :stop_price,
                         :rationale, :meta_json, 'active')
                    """
                ),
                {
                    "signal_id": request.signal_id,
                    "timestamp": request.timestamp,
                    "asset": request.asset,
                    "direction": request.direction,
                    "strategy": request.strategy,
                    "confidence": request.confidence,
                    "entry_price": request.entry_price,
                    "target_price": request.target_price,
                    "stop_price": request.stop_price,
                    "rationale": request.rationale,
                    "meta_json": json.dumps(dict(request.metadata), default=str),
                },
            )
        return DatasetPublishResult(
            dataset_id="trading.signals",
            natural_key={"signal_id": request.signal_id},
            published_at=published_at,
            records_updated=max(result.rowcount, 0),
        )

    def initiate_trade(self, request: TradeInitiationRequest) -> DatasetPublishResult:
        with self._engine.begin() as connection:
            signal_result = connection.execute(
                text(
                    """
                    INSERT INTO fx_signal_log
                        (signal_id, timestamp, pair, direction, strategy,
                         confidence, entry_price, target_price, stop_price,
                         rationale, is_optimal)
                    VALUES
                        (:signal_id, :timestamp, :pair, :direction, :strategy,
                         :confidence, :entry_rate, NULL, NULL, :rationale, 1)
                    """
                ),
                {
                    "signal_id": request.signal_id,
                    "timestamp": request.timestamp,
                    "pair": request.pair,
                    "direction": request.direction,
                    "strategy": request.strategy,
                    "confidence": request.confidence,
                    "entry_rate": request.entry_rate,
                    "rationale": request.rationale,
                },
            )
            trade_result = connection.execute(
                text(
                    """
                    INSERT INTO fx_active_trades
                        (trade_id, signal_id, pair, direction, entry_date,
                         entry_rate, current_mtm_pips, status, realised_pnl_pips)
                    VALUES
                        (:trade_id, :signal_id, :pair, :direction, :entry_date,
                         :entry_rate, 0.0, 'open', 0.0)
                    """
                ),
                {
                    "trade_id": request.trade_id,
                    "signal_id": request.signal_id,
                    "pair": request.pair,
                    "direction": request.direction,
                    "entry_date": request.timestamp.date(),
                    "entry_rate": request.entry_rate,
                },
            )
        return DatasetPublishResult(
            dataset_id="trading.active_trades",
            natural_key={
                "trade_id": request.trade_id,
                "signal_id": request.signal_id,
            },
            published_at=request.timestamp,
            records_updated=max(signal_result.rowcount, 0)
            + max(trade_result.rowcount, 0),
        )

    def record_portfolio_trade(
        self,
        request: PortfolioTradeRequest,
    ) -> DatasetPublishResult:
        published_at = datetime.now(timezone.utc)
        delta_quantity = (
            request.quantity
            if request.trade_type in {"BUY", "COVER"}
            else -request.quantity
        )
        with self._engine.begin() as connection:
            trade_result = connection.execute(
                text(
                    """
                    INSERT INTO portfolio_trades
                        (portfolio_id, ticker, trade_type, quantity, price, notes)
                    VALUES
                        (:portfolio_id, :ticker, :trade_type, :quantity, :price, :notes)
                    """
                ),
                {
                    "portfolio_id": request.portfolio_id,
                    "ticker": request.ticker,
                    "trade_type": request.trade_type,
                    "quantity": request.quantity,
                    "price": request.price,
                    "notes": request.notes,
                },
            )
            existing = connection.execute(
                text(
                    """
                    SELECT quantity, average_cost
                    FROM portfolio_positions
                    WHERE portfolio_id = :portfolio_id AND ticker = :ticker
                    """
                ),
                {
                    "portfolio_id": request.portfolio_id,
                    "ticker": request.ticker,
                },
            ).fetchone()
            if existing is None:
                position_result = connection.execute(
                    text(
                        """
                        INSERT INTO portfolio_positions
                            (portfolio_id, ticker, asset_class, quantity, average_cost)
                        VALUES
                            (:portfolio_id, :ticker, 'Equity', :quantity, :average_cost)
                        """
                    ),
                    {
                        "portfolio_id": request.portfolio_id,
                        "ticker": request.ticker,
                        "quantity": delta_quantity,
                        "average_cost": request.price,
                    },
                )
            else:
                old_quantity = float(existing[0] or 0.0)
                old_cost = float(existing[1] or 0.0)
                new_quantity = old_quantity + delta_quantity
                if request.trade_type in {"BUY", "COVER"}:
                    denominator = old_quantity + request.quantity
                    new_cost = (
                        old_quantity * old_cost + request.quantity * request.price
                    ) / (denominator or 1.0)
                else:
                    new_cost = old_cost
                position_result = connection.execute(
                    text(
                        """
                        UPDATE portfolio_positions
                        SET quantity = :quantity, average_cost = :average_cost
                        WHERE portfolio_id = :portfolio_id AND ticker = :ticker
                        """
                    ),
                    {
                        "quantity": new_quantity,
                        "average_cost": new_cost,
                        "portfolio_id": request.portfolio_id,
                        "ticker": request.ticker,
                    },
                )
        return DatasetPublishResult(
            dataset_id="trading.portfolio_trades",
            natural_key={
                "portfolio_id": request.portfolio_id,
                "ticker": request.ticker,
                "published_at": published_at.isoformat(),
            },
            published_at=published_at,
            records_updated=max(trade_result.rowcount, 0)
            + max(position_result.rowcount, 0),
        )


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

    def performance(self) -> DataResult[pd.DataFrame]:
        return self._read(
            dataset_id="trading.signal_performance",
            read=self._repository.performance,
        )

    def portfolios(self) -> DataResult[pd.DataFrame]:
        return self._read(
            dataset_id="trading.portfolios",
            read=self._repository.portfolios,
        )

    def portfolio_positions(self, portfolio_id: int) -> DataResult[pd.DataFrame]:
        return self._read(
            dataset_id=f"trading.portfolio_positions.{portfolio_id}",
            read=lambda: self._repository.portfolio_positions(portfolio_id),
        )

    def portfolio_trades(
        self,
        portfolio_id: int,
        limit: int = 100,
    ) -> DataResult[pd.DataFrame]:
        return self._read(
            dataset_id=f"trading.portfolio_trades.{portfolio_id}",
            read=lambda: self._repository.portfolio_trades(portfolio_id, limit),
        )

    def publish_signal(self, request: SignalPublishRequest) -> DatasetPublishResult:
        return self._repository.publish_signal(request)

    def initiate_trade(self, request: TradeInitiationRequest) -> DatasetPublishResult:
        return self._repository.initiate_trade(request)

    def record_portfolio_trade(
        self,
        request: PortfolioTradeRequest,
    ) -> DatasetPublishResult:
        return self._repository.record_portfolio_trade(request)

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
