"""Validated, immutable request contracts for unified data access."""

from dataclasses import dataclass, field
from datetime import date, datetime
import math
import re
from types import MappingProxyType
from typing import Mapping

from .types import AccessPolicy


_DATASET_IDENTIFIER = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]*$")
_TABLE_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _freeze_mapping(value: Mapping[str, object]) -> Mapping[str, object]:
    return MappingProxyType(dict(value))


def _require_aware(value: datetime | None) -> None:
    if value is not None and (value.tzinfo is None or value.utcoffset() is None):
        raise ValueError("knowledge_cutoff must be timezone-aware")


def _require_dataset_id(value: str) -> None:
    if not _DATASET_IDENTIFIER.fullmatch(value):
        raise ValueError(f"invalid dataset identifier: {value!r}")


def _require_table_identifier(value: str, label: str) -> None:
    if not _TABLE_IDENTIFIER.fullmatch(value):
        raise ValueError(f"invalid {label} identifier: {value!r}")


def _normalize_nonempty_strings(values: tuple[str, ...], label: str) -> tuple[str, ...]:
    normalized: list[str] = []
    seen: set[str] = set()

    def _collect(items):
        if items is None:
            return
        if isinstance(items, str):
            v = items.strip()
            if v and v not in seen:
                normalized.append(v)
                seen.add(v)
        elif isinstance(items, (list, tuple, set)):
            for elem in items:
                _collect(elem)
        else:
            v = str(items).strip()
            if v and v not in seen:
                normalized.append(v)
                seen.add(v)

    _collect(values)
    if not normalized:
        raise ValueError(f"{label} must not be empty")
    return tuple(normalized)


@dataclass(frozen=True)
class HistoryRequest:
    symbols: tuple[str, ...]
    start: date
    end: date
    fields: tuple[str, ...] = ("close_price",)
    dataset_id: str = "market.daily_prices"
    frequency: str = "DAILY"
    policy: AccessPolicy = AccessPolicy.INTERACTIVE
    snapshot_id: str | None = None
    knowledge_cutoff: datetime | None = None
    require_verified_pit: bool = False

    def __post_init__(self) -> None:
        _require_dataset_id(self.dataset_id)
        start_val = self.start
        if isinstance(start_val, str):
            start_val = date.fromisoformat(start_val.strip())
        elif isinstance(start_val, datetime):
            start_val = start_val.date()
        object.__setattr__(self, 'start', start_val)

        end_val = self.end
        if isinstance(end_val, str):
            end_val = date.fromisoformat(end_val.strip())
        elif isinstance(end_val, datetime):
            end_val = end_val.date()
        object.__setattr__(self, 'end', end_val)
        object.__setattr__(self, "symbols", _normalize_nonempty_strings(self.symbols, "symbols"))
        object.__setattr__(self, "fields", _normalize_nonempty_strings(self.fields, "fields"))
        if self.end < self.start:
            raise ValueError("end must not be before start")
        _require_aware(self.knowledge_cutoff)
        if not isinstance(self.policy, AccessPolicy):
            object.__setattr__(self, "policy", AccessPolicy(self.policy))


@dataclass(frozen=True)
class DatasetRequest:
    dataset_id: str
    filters: Mapping[str, object] = field(default_factory=dict)
    policy: AccessPolicy = AccessPolicy.INTERACTIVE
    snapshot_id: str | None = None
    knowledge_cutoff: datetime | None = None
    require_verified_pit: bool = False

    def __post_init__(self) -> None:
        _require_dataset_id(self.dataset_id)
        object.__setattr__(self, "filters", _freeze_mapping(self.filters))
        _require_aware(self.knowledge_cutoff)
        if not isinstance(self.policy, AccessPolicy):
            object.__setattr__(self, "policy", AccessPolicy(self.policy))


@dataclass(frozen=True)
class TableBrowseRequest:
    database: str
    table: str
    columns: tuple[str, ...] = ()
    filters: Mapping[str, object] = field(default_factory=dict)
    limit: int = 100
    offset: int = 0
    order_by: str | None = None

    def __post_init__(self) -> None:
        _require_table_identifier(self.database, "database")
        _require_table_identifier(self.table, "table")
        for column in self.columns:
            _require_table_identifier(column, "column")
        object.__setattr__(self, "filters", _freeze_mapping(self.filters))
        if not 1 <= self.limit <= 10_000:
            raise ValueError("limit must be between 1 and 10_000")
        if type(self.offset) is not int or self.offset < 0:
            raise ValueError("offset must be a non-negative integer")
        if self.order_by is not None:
            if not isinstance(self.order_by, str) or not self.order_by.strip():
                raise ValueError("order_by must be a non-empty string or None")
            for part in self.order_by.split(","):
                part = part.strip()
                tokens = part.split()
                if len(tokens) == 1:
                    _require_table_identifier(tokens[0], "order_by column")
                elif len(tokens) == 2:
                    _require_table_identifier(tokens[0], "order_by column")
                    if tokens[1].upper() not in {"ASC", "DESC"}:
                        raise ValueError(f"invalid order direction: {tokens[1]!r}")
                else:
                    raise ValueError(f"invalid order_by segment: {part!r}")
            object.__setattr__(self, "order_by", self.order_by.strip())


@dataclass(frozen=True)
class EditRequest:
    dataset_id: str
    natural_key: Mapping[str, object]
    changes: Mapping[str, object]
    actor: str
    reason: str

    def __post_init__(self) -> None:
        _require_dataset_id(self.dataset_id)
        object.__setattr__(self, "natural_key", _freeze_mapping(self.natural_key))
        object.__setattr__(self, "changes", _freeze_mapping(self.changes))


@dataclass(frozen=True)
class RefreshRequest:
    dataset_id: str
    symbols: tuple[str, ...] = ()
    force: bool = False

    def __post_init__(self) -> None:
        _require_dataset_id(self.dataset_id)


@dataclass(frozen=True)
class CurveSnapshotPublishRequest:
    curve_key: str
    currency: str
    curve_type: str
    as_of_date: date
    source: str
    bbg_ticker: str | None
    curve_id: int
    tenor_rates: Mapping[str, float]

    def __post_init__(self) -> None:
        for label in ("curve_key", "currency", "curve_type", "source"):
            value = getattr(self, label)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{label} must be a non-empty string")
        if type(self.curve_id) is not int or self.curve_id < 0:
            raise ValueError("curve_id must be a non-negative integer")
        normalized: dict[str, float] = {}
        for tenor, rate in self.tenor_rates.items():
            if not isinstance(tenor, str) or not tenor.strip():
                raise ValueError("tenor names must be non-empty strings")
            if not isinstance(rate, (int, float)):
                raise ValueError("tenor rates must be numeric")
            normalized[tenor.strip()] = float(rate)
        if not normalized:
            raise ValueError("tenor_rates must not be empty")
        object.__setattr__(self, "tenor_rates", MappingProxyType(normalized))


@dataclass(frozen=True)
class BfixPriceRecord:
    currency: str
    f043_base_price: float
    f193_curr_price: float
    is_ndf_fallback: bool = False

    def __post_init__(self) -> None:
        currency = self.currency.strip().upper()
        if not currency:
            raise ValueError("currency must be a non-empty string")
        for name in ("f043_base_price", "f193_curr_price"):
            value = float(getattr(self, name))
            if not math.isfinite(value) or value <= 0:
                raise ValueError(f"{name} must be a finite positive number")
            object.__setattr__(self, name, value)
        object.__setattr__(self, "currency", currency)


@dataclass(frozen=True)
class BfixSnapshotPublishRequest:
    target_date: date
    records: tuple[BfixPriceRecord, ...]

    def __post_init__(self) -> None:
        records = tuple(self.records)
        if not records:
            raise ValueError("records must not be empty")
        currencies = [record.currency for record in records]
        if len(set(currencies)) != len(currencies):
            raise ValueError("records must contain unique currencies")
        object.__setattr__(self, "records", records)


@dataclass(frozen=True)
class SignalPublishRequest:
    signal_id: str
    timestamp: datetime
    asset: str
    direction: str
    strategy: str
    confidence: float
    entry_price: float
    target_price: float | None = None
    stop_price: float | None = None
    rationale: str = ""
    metadata: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for label in ("signal_id", "asset", "direction", "strategy"):
            value = getattr(self, label)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{label} must be a non-empty string")
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError("confidence must be between 0 and 1")
        if self.timestamp.tzinfo is None or self.timestamp.utcoffset() is None:
            raise ValueError("timestamp must be timezone-aware")
        object.__setattr__(self, "metadata", _freeze_mapping(self.metadata))


@dataclass(frozen=True)
class TradeInitiationRequest:
    trade_id: str
    signal_id: str
    timestamp: datetime
    pair: str
    direction: str
    entry_rate: float
    strategy: str
    confidence: float
    rationale: str

    def __post_init__(self) -> None:
        for label in ("trade_id", "signal_id", "pair", "strategy", "rationale"):
            value = getattr(self, label)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{label} must be a non-empty string")
        normalized_direction = self.direction.strip().upper()
        if normalized_direction not in {"LONG", "SHORT"}:
            raise ValueError("direction must be LONG or SHORT")
        object.__setattr__(self, "direction", normalized_direction)
        if self.entry_rate <= 0:
            raise ValueError("entry_rate must be positive")
        if not 0.0 <= self.confidence <= 100.0:
            raise ValueError("confidence must be between 0 and 100")
        _require_aware(self.timestamp)


@dataclass(frozen=True)
class PortfolioTradeRequest:
    portfolio_id: int
    ticker: str
    trade_type: str
    quantity: float
    price: float
    notes: str = ""

    def __post_init__(self) -> None:
        if type(self.portfolio_id) is not int or self.portfolio_id < 1:
            raise ValueError("portfolio_id must be a positive integer")
        if not isinstance(self.ticker, str) or not self.ticker.strip():
            raise ValueError("ticker must be a non-empty string")
        trade_type = self.trade_type.strip().upper()
        if trade_type not in {"BUY", "SELL", "SHORT", "COVER"}:
            raise ValueError("trade_type must be BUY, SELL, SHORT, or COVER")
        if self.quantity <= 0:
            raise ValueError("quantity must be positive")
        if self.price <= 0:
            raise ValueError("price must be positive")
        object.__setattr__(self, "ticker", self.ticker.strip())
        object.__setattr__(self, "trade_type", trade_type)
