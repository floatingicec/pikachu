"""Core contracts, constants, and validation helpers for the Strategy Matrix engine.

Unit conventions (enforced across all downstream runners):
- ``FXPairDataset.vols[tenor][quote_type]``: implied volatility in percentage points
  (e.g. ``10.0`` represents 10% annualized vol, matching Bloomberg ``daily_prices``).
- ``FXPairDataset.carry_diff``, ``rd``, ``rf``: annualized continuously compounded
  rates in decimal (e.g. ``0.04`` represents 4.0% p.a.), satisfying
  ``F = S * exp((rd - rf) * T)`` with ``carry_diff = rd - rf``.
- ``RatesCurveDataset.pillars`` and ``funding_rate``: yields in percentage points
  (e.g. ``4.20`` represents 4.20% p.a.).
"""

from __future__ import annotations

import datetime as dt
import math
from dataclasses import asdict, dataclass, field
from typing import Any, Literal, Sequence

import pandas as pd

HORIZON_SPECS: dict[str, tuple[int, float]] = {
    "1W": (5, 7.0 / 365.0),
    "2W": (10, 14.0 / 365.0),
    "1M": (21, 30.0 / 365.0),
    "3M": (63, 91.0 / 365.0),
}

DEFAULT_WINDOWS: tuple[str, ...] = ("1W", "2W", "1M", "3M")
DEFAULT_FX_PAIRS: tuple[str, ...] = ("EURUSD", "USDJPY", "GBPUSD", "USDCNH", "USDKRW")
DEFAULT_RATES_CURVES: tuple[str, ...] = ("USD_SOFR", "USD_UST", "EUR_ESTR", "SGD_SORA")
DEFAULT_ASSET_CLASSES: tuple[str, ...] = ("FX Spot", "FX Options", "Rates")
DEFAULT_DELTA_GRID: tuple[float, ...] = (0.50, 0.35, 0.25, 0.15, 0.10)
DEFAULT_PCT_OTM_GRID: tuple[float, ...] = (0.0, 0.01, 0.02, 0.03)
DEFAULT_DNT_CORRIDORS: tuple[float, ...] = (0.01, 0.015, 0.02, 0.025)

EM_CURRENCIES: frozenset[str] = frozenset(
    {
        "CNH", "CNY", "KRW", "INR", "IDR", "THB", "TWD", "MYR", "PHP",
        "MXN", "ZAR", "TRY", "PLN", "HUF", "CZK", "BRL", "CLP", "COP",
        "ARS", "VND", "RON",
    }
)

StrikeMode = Literal["fixed", "floating"]
MoneynessMode = Literal["delta", "pct_otm"]
HedgeMode = Literal["both", "unhedged", "delta_hedged"]
FlyWeightMode = Literal["duration_neutral", "equal_50_50"]
EntryMode = Literal["unconditional", "signal"]
SamplingMode = Literal["non_overlapping", "overlapping"]
NativeUnit = Literal["%", "% notional", "bps"]
ValidationTier = Literal["none", "fast", "full"]

_VALID_STRIKE_MODES = frozenset({"fixed", "floating"})
_VALID_MONEYNESS_MODES = frozenset({"delta", "pct_otm"})
_VALID_HEDGE_MODES = frozenset({"both", "unhedged", "delta_hedged"})
_VALID_FLY_WEIGHT_MODES = frozenset({"duration_neutral", "equal_50_50"})
_VALID_ENTRY_MODES = frozenset({"unconditional", "signal"})
_VALID_SAMPLING_MODES = frozenset({"non_overlapping", "overlapping"})
_VALID_VALIDATION_TIERS = frozenset({"none", "fast", "full"})
_VALID_FLOATING_ROLL_DAYS = frozenset({1, 5, 10, 21})


def normalize_fx_pair(pair: str) -> str:
    """Normalize FX pair string (e.g. 'eur/usd', 'EURUSD Curncy') to 'EURUSD'."""
    token = str(pair).strip().upper()
    if token.endswith(" CURNCY"):
        token = token[:-7].strip()
    return token.replace("/", "").replace(" ", "")


def is_em_fx_pair(pair: str) -> bool:
    """Return True if either currency leg belongs to the EM currency set."""
    clean = normalize_fx_pair(pair)
    if len(clean) >= 6:
        return clean[:3] in EM_CURRENCIES or clean[3:6] in EM_CURRENCIES
    return clean in EM_CURRENCIES


def sanitize_json_float(value: float | None) -> float | None:
    """Convert non-finite floats (NaN/Inf) to None for strict JSON safety."""
    if value is None:
        return None
    fval = float(value)
    return fval if math.isfinite(fval) else None


def _validate_enum(name: str, value: str, allowed: frozenset[str]) -> None:
    if value not in allowed:
        raise ValueError(f"Invalid {name}={value!r}; expected one of {sorted(allowed)}")


@dataclass
class MatrixConfig:
    """User and engine configuration for a cross-asset multi-horizon matrix run."""

    start_date: dt.date = field(default_factory=lambda: dt.date(2021, 1, 1))
    end_date: dt.date = field(default_factory=dt.date.today)
    asset_classes: Sequence[str] = DEFAULT_ASSET_CLASSES
    fx_pairs: Sequence[str] = DEFAULT_FX_PAIRS
    rates_curves: Sequence[str] = DEFAULT_RATES_CURVES
    windows: Sequence[str] = DEFAULT_WINDOWS
    strike_mode: StrikeMode = "fixed"
    floating_roll_days: int = 5
    moneyness_mode: MoneynessMode = "delta"
    delta_grid: Sequence[float] = DEFAULT_DELTA_GRID
    pct_otm_grid: Sequence[float] = DEFAULT_PCT_OTM_GRID
    dnt_corridors: Sequence[float] = DEFAULT_DNT_CORRIDORS
    hedge_mode: HedgeMode = "both"
    fly_weight_mode: FlyWeightMode = "duration_neutral"
    entry_mode: EntryMode = "unconditional"
    signal_name: str = "tsmom"
    signal_threshold: float = 0.0
    sampling_mode: SamplingMode = "non_overlapping"
    target_vol: float = 0.10
    spot_tc_bps: float = 2.0
    em_spot_tc_bps: float = 5.0
    option_tc_vol_pts: float = 0.15
    rates_tc_bps: float = 0.5
    include_dnt: bool = True
    execution_lag_bars: int = 1
    validation_tier: ValidationTier = "none"

    def __post_init__(self) -> None:
        self.asset_classes = tuple(str(a) for a in self.asset_classes)
        self.fx_pairs = tuple(normalize_fx_pair(p) for p in self.fx_pairs)
        self.rates_curves = tuple(str(c).strip().upper() for c in self.rates_curves)
        self.windows = tuple(str(w).strip().upper() for w in self.windows)
        self.delta_grid = tuple(float(d) for d in self.delta_grid)
        self.pct_otm_grid = tuple(float(m) for m in self.pct_otm_grid)
        self.dnt_corridors = tuple(float(c) for c in self.dnt_corridors)
        if not isinstance(self.execution_lag_bars, bool):
            self.execution_lag_bars = int(self.execution_lag_bars)
        self._validate()

    def _validate(self) -> None:
        if self.start_date > self.end_date:
            raise ValueError(f"start_date ({self.start_date}) must be <= end_date ({self.end_date})")
        if not self.windows:
            raise ValueError("windows must contain at least one horizon")
        unknown_w = [w for w in self.windows if w not in HORIZON_SPECS]
        if unknown_w:
            raise ValueError(f"Unsupported horizons {unknown_w}; allowed={list(HORIZON_SPECS)}")
        _validate_enum("strike_mode", self.strike_mode, _VALID_STRIKE_MODES)
        _validate_enum("moneyness_mode", self.moneyness_mode, _VALID_MONEYNESS_MODES)
        _validate_enum("hedge_mode", self.hedge_mode, _VALID_HEDGE_MODES)
        _validate_enum("fly_weight_mode", self.fly_weight_mode, _VALID_FLY_WEIGHT_MODES)
        _validate_enum("entry_mode", self.entry_mode, _VALID_ENTRY_MODES)
        _validate_enum("sampling_mode", self.sampling_mode, _VALID_SAMPLING_MODES)
        _validate_enum("validation_tier", self.validation_tier, _VALID_VALIDATION_TIERS)
        if isinstance(self.floating_roll_days, bool) or self.floating_roll_days not in _VALID_FLOATING_ROLL_DAYS:
            raise ValueError(
                f"Invalid floating_roll_days={self.floating_roll_days!r}; "
                f"expected one of {sorted(_VALID_FLOATING_ROLL_DAYS)}"
            )
        if self.target_vol <= 0.0:
            raise ValueError("target_vol must be > 0")
        if isinstance(self.execution_lag_bars, bool) or self.execution_lag_bars < 0:
            raise ValueError(
                f"Invalid execution_lag_bars={self.execution_lag_bars!r}; expected integer >= 0"
            )


@dataclass
class StrategyWindowRow:
    """Unified comparison row combining native desk P&L and risk-normalized KPIs."""

    row_id: str
    asset_class: str
    instrument: str
    strategy: str
    direction: str
    moneyness: str
    strike_mode: str
    hedge_mode: str
    window: str
    entry_mode: str
    sampling_mode: str
    native_total_pnl: float | None = None
    native_mean_trade_pnl: float | None = None
    native_unit: str = "%"
    carry_theta_share_pct: float | None = None
    ann_return_pct: float | None = None
    ann_vol_pct: float | None = None
    sharpe: float | None = None
    sortino: float | None = None
    calmar: float | None = None
    max_dd_pct: float | None = None
    dsr: float | None = None
    hit_rate_pct: float | None = None
    payoff_ratio: float | None = None
    n_trades: int = 0
    start_date: str | None = None
    end_date: str | None = None
    data_status: str = "VALID"
    data_provenance: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-safe dictionary with non-finite floats mapped to None."""
        raw = asdict(self)
        for key, val in raw.items():
            if isinstance(val, float):
                raw[key] = sanitize_json_float(val)
        return raw


@dataclass
class StrategyDetail:
    """Per-row drill-down artifact with equity curves, regime splits, and trade ledger."""

    row_id: str
    dates: list[str] = field(default_factory=list)
    native_equity: list[float] = field(default_factory=list)
    vol_target_equity: list[float] = field(default_factory=list)
    drawdown_pct: list[float] = field(default_factory=list)
    daily_returns: list[float] = field(default_factory=list)
    regime_stats: dict[str, dict[str, Any]] = field(default_factory=dict)
    trade_ledger: pd.DataFrame = field(default_factory=pd.DataFrame)

    @property
    def trades_df(self) -> pd.DataFrame:
        """Alias for trade_ledger for compatibility with tests and callers."""
        return self.trade_ledger

    @trades_df.setter
    def trades_df(self, value: pd.DataFrame) -> None:
        self.trade_ledger = value


@dataclass
class MatrixRunResult:
    """Complete output of a cross-asset multi-horizon matrix run."""

    config: MatrixConfig
    rows: list[StrategyWindowRow] = field(default_factory=list)
    details: dict[str, StrategyDetail] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    n_trials: int = 0
    generated_at: str = field(default_factory=lambda: dt.datetime.now(dt.timezone.utc).isoformat())
    data_status: str = "VALID"
    data_snapshot_ids: list[str] = field(default_factory=list)
    data_grading: int = 1
    pit_warnings: list[str] = field(default_factory=list)
    validation_report: dict[str, Any] | None = None
    manifest: Any | None = None

    def to_frame(self) -> pd.DataFrame:
        """Convert strategy rows into a tabular DataFrame."""
        if not self.rows:
            return pd.DataFrame()
        return pd.DataFrame([row.to_dict() for row in self.rows])

    @property
    def summary_df(self) -> pd.DataFrame:
        """Convenience property returning rows as DataFrame."""
        return self.to_frame()


@dataclass
class FXPairDataset:
    """Aligned historical FX spot, carry/rates (decimal), and vol smiles (pct pts)."""

    pair: str
    spot: pd.Series = field(default_factory=lambda: pd.Series(dtype=float))
    high: pd.Series = field(default_factory=lambda: pd.Series(dtype=float))
    low: pd.Series = field(default_factory=lambda: pd.Series(dtype=float))
    forward_points: dict[str, pd.Series] = field(default_factory=dict)
    carry_diff: pd.Series = field(default_factory=lambda: pd.Series(dtype=float))
    rd: pd.Series = field(default_factory=lambda: pd.Series(dtype=float))
    rf: pd.Series = field(default_factory=lambda: pd.Series(dtype=float))
    vols: dict[str, dict[str, pd.Series]] = field(default_factory=dict)
    vol_clamped_2w: pd.Series = field(default_factory=lambda: pd.Series(dtype=bool))
    pip_scale: float = 10000.0
    is_em: bool = False
    data_status: str = "VALID"
    data_provenance: str = ""
    warnings: list[str] = field(default_factory=list)
    resolved_tickers: dict[str, str] = field(default_factory=dict)


@dataclass
class RatesCurveDataset:
    """Aligned historical rates curve pillars and funding rate (percentage points)."""

    curve_id: str = ""
    currency: str = "USD"
    curve_name: str | None = None
    pillars: dict[float, pd.Series] = field(default_factory=dict)
    funding_rate: pd.Series = field(default_factory=lambda: pd.Series(dtype=float))
    data_status: str = "VALID"
    data_provenance: str = ""
    warnings: list[str] = field(default_factory=list)
    resolved_tickers: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.curve_id and self.curve_name:
            self.curve_id = self.curve_name
        elif not self.curve_name and self.curve_id:
            self.curve_name = self.curve_id


@dataclass
class MatrixMarketBundle:
    """Single-batch market data bundle passed to all matrix strategy runners."""

    config: MatrixConfig
    fx: dict[str, FXPairDataset] = field(default_factory=dict)
    rates: dict[str, RatesCurveDataset] = field(default_factory=dict)
    usd_ois_rate: pd.Series = field(default_factory=lambda: pd.Series(dtype=float))
    warnings: list[str] = field(default_factory=list)
    available_symbols: set[str] = field(default_factory=set)
    data_snapshot_ids: list[str] = field(default_factory=list)
    data_grading: int = 1
    pit_warnings: list[str] = field(default_factory=list)
