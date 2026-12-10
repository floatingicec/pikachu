"""Canonical dataclasses, constants, and helpers for the Strategy Matrix engine."""

from __future__ import annotations

import datetime as dt
import math
from dataclasses import asdict, dataclass, field
from typing import Any

import pandas as pd

DEFAULT_ASSET_CLASSES: tuple[str, ...] = ("FX Spot", "FX Options", "Rates")
DEFAULT_FX_PAIRS: tuple[str, ...] = (
    "EURUSD",
    "USDJPY",
    "GBPUSD",
    "USDCNH",
    "USDKRW",
)
DEFAULT_RATES_CURVES: tuple[str, ...] = (
    "USD_SOFR",
    "USD_UST",
    "EUR_ESTR",
    "SGD_SORA",
)
DEFAULT_WINDOWS: tuple[str, ...] = ("1W", "2W", "1M", "3M")

# (trading_bars, calendar_year_fraction)
HORIZON_SPECS: dict[str, tuple[int, float]] = {
    "1W": (5, 7.0 / 365.0),
    "2W": (10, 14.0 / 365.0),
    "1M": (21, 30.0 / 365.0),
    "3M": (63, 91.0 / 365.0),
}

_EM_CURRENCIES: frozenset[str] = frozenset({
    "CNH", "CNY", "KRW", "TWD", "INR", "IDR", "MYR", "PHP", "THB",
    "SGD", "HKD", "MXN", "ZAR", "BRL", "TRY", "PLN", "HUF", "CZK",
    "CLP", "COP", "ILS", "VND", "ARS",
})


def sanitize_json_float(value: Any) -> float | None:
    """Convert value to a JSON-safe finite float, or None for NaN/Inf/None."""
    if value is None:
        return None
    try:
        fval = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(fval):
        return None
    return fval


def normalize_fx_pair(pair: str) -> str:
    """Normalize FX pair string (e.g. 'EUR/USD Curncy' -> 'EURUSD')."""
    clean = (
        str(pair or "")
        .upper()
        .replace("CURNCY", "")
        .replace("/", "")
        .replace("-", "")
        .replace("_", "")
        .replace(" ", "")
        .strip()
    )
    return clean[:6] if len(clean) >= 6 else clean


def is_em_fx_pair(pair: str) -> bool:
    """Return True if either leg of an FX pair is an EM/Asia currency."""
    clean = normalize_fx_pair(pair)
    if len(clean) >= 6:
        base, quote = clean[:3], clean[3:6]
        return base in _EM_CURRENCIES or quote in _EM_CURRENCIES
    return clean in _EM_CURRENCIES


@dataclass
class MatrixConfig:
    """Configuration for cross-asset multi-horizon strategy matrix runs."""

    start_date: dt.date = field(default_factory=lambda: dt.date(2021, 1, 1))
    end_date: dt.date = field(default_factory=dt.date.today)
    asset_classes: tuple[str, ...] = DEFAULT_ASSET_CLASSES
    fx_pairs: tuple[str, ...] = DEFAULT_FX_PAIRS
    rates_curves: tuple[str, ...] = DEFAULT_RATES_CURVES
    windows: tuple[str, ...] = DEFAULT_WINDOWS
    strike_mode: str = "fixed"
    floating_roll_days: int = 5
    moneyness_mode: str = "delta"
    hedge_mode: str = "both"
    fly_weight_mode: str = "duration_neutral"
    entry_mode: str = "unconditional"
    signal_name: str = "tsmom"
    signal_threshold: float = 0.0
    sampling_mode: str = "non_overlapping"
    delta_grid: tuple[float, ...] = (0.5, 0.35, 0.25, 0.15, 0.1)
    pct_otm_grid: tuple[float, ...] = (0.0, 0.01, 0.02, 0.03)
    include_dnt: bool = True
    dnt_corridors: tuple[float, ...] = (0.01, 0.015, 0.02, 0.025)
    target_vol: float = 0.10
    spot_tc_bps: float = 2.0
    em_spot_tc_bps: float = 5.0
    option_tc_vol_pts: float = 0.15
    rates_tc_bps: float = 0.5

    def __post_init__(self) -> None:
        if isinstance(self.start_date, str):
            self.start_date = dt.date.fromisoformat(self.start_date[:10])
        if isinstance(self.end_date, str):
            self.end_date = dt.date.fromisoformat(self.end_date[:10])
        self.asset_classes = tuple(self.asset_classes)
        self.fx_pairs = tuple(self.fx_pairs)
        self.rates_curves = tuple(self.rates_curves)
        self.windows = tuple(self.windows)
        self.delta_grid = tuple(float(x) for x in self.delta_grid)
        self.pct_otm_grid = tuple(float(x) for x in self.pct_otm_grid)
        self.dnt_corridors = tuple(float(c) for c in self.dnt_corridors)


@dataclass
class FXPairDataset:
    """Bundled market data for a single FX pair."""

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
    data_status: str = "UNAVAILABLE"
    data_provenance: str = ""
    warnings: list[str] = field(default_factory=list)
    resolved_tickers: dict[str, str] = field(default_factory=dict)


@dataclass
class RatesCurveDataset:
    """Bundled yield-curve history for a single rates curve."""

    curve_id: str
    currency: str = "USD"
    pillars: dict[float, pd.Series] = field(default_factory=dict)
    funding_rate: pd.Series = field(default_factory=lambda: pd.Series(dtype=float))
    data_status: str = "UNAVAILABLE"
    data_provenance: str = ""
    warnings: list[str] = field(default_factory=list)
    resolved_tickers: dict[str, str] = field(default_factory=dict)


@dataclass
class MatrixMarketBundle:
    """Batch-loaded multi-asset market bundle for one matrix execution."""

    config: MatrixConfig
    fx: dict[str, FXPairDataset] = field(default_factory=dict)
    rates: dict[str, RatesCurveDataset] = field(default_factory=dict)
    usd_ois_rate: pd.Series = field(default_factory=lambda: pd.Series(dtype=float))
    warnings: list[str] = field(default_factory=list)
    available_symbols: set[str] = field(default_factory=set)


@dataclass
class StrategyWindowRow:
    """Summary KPI row for one (asset, instrument, strategy, window) cell."""

    row_id: str
    asset_class: str
    instrument: str
    strategy: str
    direction: str
    moneyness: str = "-"
    strike_mode: str = "Fixed"
    hedge_mode: str = "Unhedged"
    window: str = "1M"
    entry_mode: str = "unconditional"
    sampling_mode: str = "non_overlapping"
    native_total_pnl: float | None = 0.0
    native_mean_trade_pnl: float | None = 0.0
    native_unit: str = "%"
    carry_theta_share_pct: float | None = 0.0
    ann_return_pct: float | None = 0.0
    ann_vol_pct: float | None = 0.0
    sharpe: float | None = 0.0
    sortino: float | None = 0.0
    calmar: float | None = 0.0
    max_dd_pct: float | None = 0.0
    dsr: float | None = 0.0
    hit_rate_pct: float | None = 0.0
    payoff_ratio: float | None = None
    n_trades: int = 0
    start_date: str | None = None
    end_date: str | None = None
    data_status: str = "VALID"
    data_provenance: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize row to a flat dictionary."""
        return asdict(self)


@dataclass
class StrategyDetail:
    """Drill-down time series and trade execution ledger for one matrix row."""

    row_id: str
    dates: list[str] = field(default_factory=list)
    native_equity: list[float] = field(default_factory=list)
    vol_target_equity: list[float] = field(default_factory=list)
    drawdown_pct: list[float] = field(default_factory=list)
    daily_returns: list[float] = field(default_factory=list)
    regime_stats: dict[str, dict[str, Any]] = field(default_factory=dict)
    trade_ledger: pd.DataFrame = field(default_factory=pd.DataFrame)


@dataclass
class MatrixRunResult:
    """Complete output of a cross-asset strategy matrix execution."""

    config: MatrixConfig
    rows: list[StrategyWindowRow] = field(default_factory=list)
    details: dict[str, StrategyDetail] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    n_trials: int = 0
    generated_at: str = field(default_factory=lambda: dt.datetime.now(dt.timezone.utc).isoformat())
    data_status: str = "VALID"

    @property
    def summary_df(self) -> pd.DataFrame:
        """Build a summary DataFrame across all rows."""
        if not self.rows:
            return pd.DataFrame()
        return pd.DataFrame([r.to_dict() for r in self.rows])
