"""Deterministic validation of normalized canonical data frames."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from datetime import date, datetime, timezone
from math import isfinite
from types import MappingProxyType
from typing import TypeAlias

import pandas as pd

from ..contracts import DatasetContract
from ..types import DataStatus
from .models import DataIssue, IssueSeverity, ValidationReport


CalendarValue: TypeAlias = date | datetime | pd.Timestamp | str
CalendarBySymbol: TypeAlias = Mapping[str, Iterable[CalendarValue]]
Clock: TypeAlias = Callable[[], datetime]


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class QualityEngine:
    """Apply a dataset contract and explicit plausibility settings to a frame."""

    def __init__(
        self,
        *,
        clock: Clock = _utc_now,
        value_ranges: Mapping[str, tuple[float, float]] | None = None,
        discontinuity_limits: Mapping[str, float] | None = None,
    ) -> None:
        self._clock = clock
        self._value_ranges = _freeze_ranges(value_ranges or {})
        self._discontinuity_limits = _freeze_limits(discontinuity_limits or {})

    def validate(
        self,
        frame: pd.DataFrame,
        contract: DatasetContract,
        calendar: Iterable[CalendarValue] | CalendarBySymbol,
        *,
        requested_symbols: tuple[str, ...] = (),
        comparison_frame: pd.DataFrame | None = None,
        correlation_id: str = "quality-validation",
    ) -> ValidationReport:
        """Validate one normalized canonical frame in a fixed, observable order."""
        _require_frame(frame, "frame")
        if not isinstance(contract, DatasetContract):
            raise TypeError("contract must be a DatasetContract")
        now = _require_aware(self._clock())
        schema_issue = self._schema_issue(frame, contract, now, correlation_id)
        if schema_issue is not None:
            return _report((schema_issue,), 0.0, ())
        issues = self._key_issues(frame, contract, now, correlation_id)
        issues.extend(self._requested_symbol_issues(frame, requested_symbols, contract, now, correlation_id))
        coverage, missing, coverage_issue = self._coverage(frame, calendar, requested_symbols, contract, now, correlation_id)
        if coverage_issue is not None:
            issues.append(coverage_issue)
        issues.extend(self._null_issues(frame, contract, now, correlation_id))
        issues.extend(self._numeric_issues(frame, contract, now, correlation_id))
        issues.extend(self._range_issues(frame, contract, now, correlation_id))
        issues.extend(self._discontinuity_issues(frame, contract, now, correlation_id))
        issues.extend(self._reconciliation_issues(frame, comparison_frame, contract, now, correlation_id))
        return _report(tuple(issues), coverage, missing)

    def _schema_issue(
        self, frame: pd.DataFrame, contract: DatasetContract, now: datetime, correlation_id: str
    ) -> DataIssue | None:
        required = set(contract.natural_key) | set(contract.canonical_fields)
        missing_columns = tuple(sorted(required - set(frame.columns)))
        if missing_columns:
            return _issue(
                contract, "SCHEMA_MISMATCH", "critical", "canonical frame is missing required columns",
                now, correlation_id, fields=missing_columns,
            )
        if frame.empty:
            return _issue(
                contract, "EMPTY_CANONICAL_FRAME", "critical", "canonical frame contains no rows",
                now, correlation_id,
            )
        key_columns = list(contract.natural_key)
        null_key_rows = frame.loc[frame[key_columns].isna().any(axis=1)]
        if not null_key_rows.empty:
            return _issue_from_rows(
                contract, "NULL_NATURAL_KEY", "critical", "canonical rows have null natural-key values",
                null_key_rows, now, correlation_id, fields=contract.natural_key,
            )
        date_col = next((c for c in ("trade_date", "as_of_date", "issue_date", "date") if c in frame.columns), None)
        if date_col is not None:
            invalid_date_rows = frame.loc[~_valid_trade_dates(frame[date_col])]
            if not invalid_date_rows.empty:
                return _issue_from_rows(
                    contract, "INVALID_NATURAL_KEY", "critical",
                    f"canonical rows have malformed {date_col} natural-key values",
                    invalid_date_rows, now, correlation_id, fields=(date_col,),
                )
        return None

    def _key_issues(
        self, frame: pd.DataFrame, contract: DatasetContract, now: datetime, correlation_id: str
    ) -> list[DataIssue]:
        key_columns = list(contract.natural_key)
        issues: list[DataIssue] = []
        duplicate_rows = frame.loc[frame.duplicated(key_columns, keep=False)]
        if not duplicate_rows.empty:
            issues.append(_issue_from_rows(
                contract, "DUPLICATE_NATURAL_KEY", "critical", "canonical rows duplicate a natural key",
                duplicate_rows, now, correlation_id, fields=contract.natural_key,
            ))
        return issues

    def _requested_symbol_issues(
        self,
        frame: pd.DataFrame,
        requested_symbols: tuple[str, ...],
        contract: DatasetContract,
        now: datetime,
        correlation_id: str,
    ) -> list[DataIssue]:
        if "symbol" not in contract.canonical_fields and "symbol" not in contract.natural_key:
            return []
        requested = _normalise_symbols(requested_symbols)
        if not requested:
            return []
        sym_col = next((c for c in ("symbol", "curve_key", "issuer", "expiry") if c in frame.columns), None)
        available = set(_normalise_symbols(tuple(frame[sym_col].dropna().astype(str)))) if sym_col else set()
        absent = tuple(sorted(set(requested) - available))
        if not absent:
            return []
        return [_issue(
            contract, "MISSING_REQUIRED_SYMBOL", "critical", "requested symbols are absent from canonical data",
            now, correlation_id, symbols=absent,
        )]

    def _coverage(
        self,
        frame: pd.DataFrame,
        calendar: Iterable[CalendarValue] | CalendarBySymbol,
        requested_symbols: tuple[str, ...],
        contract: DatasetContract,
        now: datetime,
        correlation_id: str,
    ) -> tuple[float, tuple[str, ...], DataIssue | None]:
        symbols = _normalise_symbols(requested_symbols) or _frame_symbols(frame)
        expected = _expected_symbol_dates(calendar, symbols)
        if not expected or not symbols:
            return 1.0, (), None
        observed = _observed_symbol_dates(frame)
        absent = expected - observed
        coverage = (len(expected) - len(absent)) / len(expected)
        missing_dates = tuple(sorted({day for _, day in absent}))
        if not absent:
            return coverage, missing_dates, None
        issue = _issue(
            contract, "MISSING_EXPECTED_OBSERVATION", "warning",
            "canonical data is missing expected calendar observations", now, correlation_id,
            symbols=tuple(sorted({symbol for symbol, _ in absent})), affected_dates=missing_dates,
        )
        return coverage, missing_dates, issue

    def _null_issues(
        self, frame: pd.DataFrame, contract: DatasetContract, now: datetime, correlation_id: str
    ) -> list[DataIssue]:
        issues: list[DataIssue] = []
        for field, limit in contract.null_limits.items():
            ratio = float(frame[field].isna().mean())
            if ratio <= limit:
                continue
            severity: IssueSeverity = "critical" if field in contract.required_fields or limit == 0 else "warning"
            rows = frame.loc[frame[field].isna()]
            issues.append(_issue_from_rows(
                contract, "NULL_LIMIT_EXCEEDED", severity,
                f"{field} null ratio {ratio:.6f} exceeds configured limit {limit:.6f}",
                rows, now, correlation_id, fields=(field,),
            ))
        return issues

    def _range_issues(
        self, frame: pd.DataFrame, contract: DatasetContract, now: datetime, correlation_id: str
    ) -> list[DataIssue]:
        issues: list[DataIssue] = []
        for field, (minimum, maximum) in self._value_ranges.items():
            if field not in frame.columns:
                continue
            numeric = pd.to_numeric(frame[field], errors="coerce")
            finite = numeric.map(_is_finite_numeric)
            invalid = frame.loc[finite & ((numeric < minimum) | (numeric > maximum))]
            if not invalid.empty:
                issues.append(_issue_from_rows(
                    contract, "VALUE_OUT_OF_RANGE", "critical",
                    f"{field} falls outside configured range [{minimum}, {maximum}]",
                    invalid, now, correlation_id, fields=(field,),
                ))
        return issues

    def _numeric_issues(
        self, frame: pd.DataFrame, contract: DatasetContract, now: datetime, correlation_id: str
    ) -> list[DataIssue]:
        """Reject non-null values that cannot participate in configured numeric checks."""
        issues: list[DataIssue] = []
        configured_fields = tuple(sorted(
            set(self._value_ranges) | set(self._discontinuity_limits)
        ))
        for field in configured_fields:
            if field not in frame.columns:
                continue
            numeric = pd.to_numeric(frame[field], errors="coerce")
            malformed = frame.loc[frame[field].notna() & ~numeric.map(_is_finite_numeric)]
            if malformed.empty:
                continue
            issues.append(_issue_from_rows(
                contract,
                "INVALID_NUMERIC_VALUE",
                "critical",
                f"{field} contains non-null values that are not finite numbers",
                malformed,
                now,
                correlation_id,
                fields=(field,),
            ))
        return issues

    def _discontinuity_issues(
        self, frame: pd.DataFrame, contract: DatasetContract, now: datetime, correlation_id: str
    ) -> list[DataIssue]:
        issues: list[DataIssue] = []
        for field, limit in self._discontinuity_limits.items():
            if field not in frame.columns:
                continue
            discontinuous = _discontinuous_rows(frame, field, limit)
            if not discontinuous.empty:
                issues.append(_issue_from_rows(
                    contract, "DISCONTINUITY_LIMIT_EXCEEDED", "critical",
                    f"{field} changes by more than configured relative limit {limit:.6f}",
                    discontinuous, now, correlation_id, fields=(field,),
                ))
        return issues

    def _reconciliation_issues(
        self,
        frame: pd.DataFrame,
        comparison_frame: pd.DataFrame | None,
        contract: DatasetContract,
        now: datetime,
        correlation_id: str,
    ) -> list[DataIssue]:
        if comparison_frame is None:
            return []
        _require_frame(comparison_frame, "comparison_frame")
        required = set(contract.natural_key) | set(contract.canonical_fields)
        if required - set(comparison_frame.columns):
            return [_issue(
                contract, "RECONCILIATION_SCHEMA_MISMATCH", "critical",
                "comparison frame is missing required canonical columns", now, correlation_id,
            )]
        breached = _reconciliation_rows(frame, comparison_frame, contract)
        if breached.empty:
            return []
        return [_issue_from_rows(
            contract, "RECONCILIATION_TOLERANCE_EXCEEDED", "critical",
            "cross-source values exceed the configured reconciliation tolerance",
            breached, now, correlation_id, fields=contract.canonical_fields,
        )]


def _require_frame(frame: object, label: str) -> None:
    if not isinstance(frame, pd.DataFrame):
        raise TypeError(f"{label} must be a pandas DataFrame")


def _require_aware(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("clock must return a timezone-aware datetime")
    return value


def _freeze_ranges(values: Mapping[str, tuple[float, float]]) -> Mapping[str, tuple[float, float]]:
    frozen: dict[str, tuple[float, float]] = {}
    for field, limits in values.items():
        if not isinstance(field, str) or not field.strip() or len(limits) != 2:
            raise ValueError("value_ranges must map field names to (minimum, maximum) pairs")
        minimum, maximum = (float(limits[0]), float(limits[1]))
        if not all(isfinite(value) for value in (minimum, maximum)) or minimum > maximum:
            raise ValueError("value_ranges must contain finite ordered bounds")
        frozen[field] = (minimum, maximum)
    return MappingProxyType(frozen)


def _freeze_limits(values: Mapping[str, float]) -> Mapping[str, float]:
    frozen: dict[str, float] = {}
    for field, limit in values.items():
        if not isinstance(field, str) or not field.strip():
            raise ValueError("discontinuity_limits must use non-empty field names")
        numeric = float(limit)
        if not isfinite(numeric) or numeric < 0:
            raise ValueError("discontinuity_limits must contain non-negative finite values")
        frozen[field] = numeric
    return MappingProxyType(frozen)


def _normalise_symbols(symbols: Iterable[str]) -> tuple[str, ...]:
    return tuple(sorted({symbol.strip() for symbol in symbols if isinstance(symbol, str) and symbol.strip()}))


def _frame_symbols(frame: pd.DataFrame) -> tuple[str, ...]:
    sym_col = next((c for c in ("symbol", "curve_key", "issuer", "expiry") if c in frame.columns), None)
    return _normalise_symbols(tuple(frame[sym_col].dropna().astype(str))) if sym_col else ()


def _calendar_dates(calendar: Iterable[CalendarValue]) -> tuple[str, ...]:
    return tuple(sorted({_as_date(value) for value in calendar}))


def _expected_symbol_dates(
    calendar: Iterable[CalendarValue] | CalendarBySymbol,
    symbols: tuple[str, ...],
) -> set[tuple[str, str]]:
    """Expand either a shared or per-symbol trading calendar into natural keys."""
    if not isinstance(calendar, Mapping):
        dates = _calendar_dates(calendar)
        return {(symbol, day) for symbol in symbols for day in dates}

    expected: set[tuple[str, str]] = set()
    default_calendar = calendar.get("*", ())
    for symbol in symbols:
        dates = _calendar_dates(calendar.get(symbol, default_calendar))
        expected.update((symbol, day) for day in dates)
    return expected


def _observed_symbol_dates(frame: pd.DataFrame) -> set[tuple[str, str]]:
    sym_col = next((c for c in ("symbol", "curve_key", "issuer", "expiry") if c in frame.columns), None)
    date_col = next((c for c in ("trade_date", "as_of_date", "issue_date", "date", "tenor") if c in frame.columns), None)
    if sym_col is None or date_col is None:
        return set()
    observed: set[tuple[str, str]] = set()
    for symbol, trade_date in zip(frame[sym_col], frame[date_col], strict=True):
        if pd.isna(symbol) or pd.isna(trade_date):
            continue
        normalised_date = _maybe_date(trade_date) or str(trade_date)
        if normalised_date is not None:
            observed.add((str(symbol).strip(), normalised_date))
    return observed


def _as_date(value: CalendarValue | object) -> str:
    try:
        converted = pd.Timestamp(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"invalid calendar or trade-date value: {value!r}") from exc
    if pd.isna(converted):
        raise ValueError(f"invalid calendar or trade-date value: {value!r}")
    return converted.date().isoformat()


def _maybe_date(value: object) -> str | None:
    try:
        return _as_date(value)
    except ValueError:
        return None


def _valid_trade_dates(values: pd.Series) -> pd.Series:
    return pd.to_datetime(values, errors="coerce").notna()


def _issue(
    contract: DatasetContract,
    code: str,
    severity: IssueSeverity,
    message: str,
    seen_at: datetime,
    correlation_id: str,
    *,
    symbols: tuple[str, ...] = (),
    affected_dates: tuple[str, ...] = (),
    fields: tuple[str, ...] = (),
) -> DataIssue:
    seed = DataIssue(
        issue_id="pending", dataset_id=contract.dataset_id, code=code, severity=severity,
        message=message, symbols=symbols, affected_dates=affected_dates,
        first_seen=seen_at, last_seen=seen_at, correlation_id=correlation_id, fields=fields,
    )
    return DataIssue(
        issue_id=seed.fingerprint, dataset_id=seed.dataset_id, code=seed.code,
        severity=seed.severity, message=seed.message, symbols=seed.symbols,
        affected_dates=seed.affected_dates, first_seen=seed.first_seen,
        last_seen=seed.last_seen, correlation_id=seed.correlation_id, fields=seed.fields,
    )


def _issue_from_rows(
    contract: DatasetContract,
    code: str,
    severity: IssueSeverity,
    message: str,
    rows: pd.DataFrame,
    seen_at: datetime,
    correlation_id: str,
    *,
    fields: tuple[str, ...] = (),
) -> DataIssue:
    sym_col = next((c for c in ("symbol", "curve_key", "issuer", "expiry") if c in rows.columns), None)
    symbols = _normalise_symbols(tuple(rows[sym_col].dropna().astype(str))) if sym_col else ()
    dates = tuple(sorted({
        normalised for col in [c for c in ("trade_date", "as_of_date", "issue_date", "date") if c in rows.columns]
        for value in rows[col].dropna()
        if (normalised := _maybe_date(value)) is not None
    }))
    return _issue(
        contract, code, severity, message, seen_at, correlation_id,
        symbols=symbols, affected_dates=dates, fields=fields,
    )


def _report(
    issues: tuple[DataIssue, ...], coverage: float, missing: tuple[str, ...]
) -> ValidationReport:
    status = DataStatus.INVALID if any(issue.severity == "critical" for issue in issues) else (
        DataStatus.DEGRADED
        if any(issue.severity == "warning" for issue in issues)
        else DataStatus.VALID
    )
    return ValidationReport(status=status, coverage=coverage, missing=missing, issues=issues)


def _is_finite_numeric(value: object) -> bool:
    if pd.isna(value):
        return False
    try:
        return isfinite(float(value))
    except (TypeError, ValueError, OverflowError):
        return False


def _discontinuous_rows(frame: pd.DataFrame, field: str, limit: float) -> pd.DataFrame:
    sym_col = next((c for c in ("symbol", "curve_key", "issuer", "expiry") if c in frame.columns), None)
    date_col = next((c for c in ("trade_date", "as_of_date", "issue_date", "date") if c in frame.columns), None)
    if sym_col is None or date_col is None:
        return frame.iloc[0:0]
    working = frame.loc[:, [sym_col, date_col, field]].copy()
    working["_value"] = pd.to_numeric(working[field], errors="coerce")
    working["_date"] = pd.to_datetime(working[date_col], errors="coerce")
    working = working.sort_values([sym_col, "_date"])
    previous = working.groupby(sym_col, sort=False)["_value"].shift()
    denominator = previous.abs()
    change = (working["_value"] - previous).abs() / denominator
    changed = working.index[change.gt(limit) | ((denominator == 0) & working["_value"].ne(0))]
    return frame.loc[changed]


def _reconciliation_rows(
    frame: pd.DataFrame, comparison_frame: pd.DataFrame, contract: DatasetContract
) -> pd.DataFrame:
    keys = list(contract.natural_key)
    fields = list(contract.canonical_fields)
    merged = frame.loc[:, keys + fields].merge(
        comparison_frame.loc[:, keys + fields], on=keys, how="inner", suffixes=("", "__reference")
    )
    breaches = pd.Series(False, index=merged.index)
    for field in fields:
        observed = pd.to_numeric(merged[field], errors="coerce")
        reference = pd.to_numeric(merged[f"{field}__reference"], errors="coerce")
        denominator = reference.abs()
        bps = (observed - reference).abs() / denominator * 10_000
        breaches |= bps.gt(contract.reconciliation_tolerance_bps)
        breaches |= denominator.eq(0) & observed.ne(0) & observed.notna()
    return merged.loc[breaches, keys]
