# -*- coding: utf-8 -*-
"""Canonical cross-tab TradeTicket contract for dcc.Store(id='global-state').

Unifies PM idea-to-execution handoffs across:
  Scanner / Trade Idea Funnel -> Trade Expression -> Strategy Backtester
  -> Portfolio Stress / Scenario Planner -> XVA & SA-CCR -> OMS Blotter.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, Optional
import uuid


def _normalize_direction(direction: Any) -> str:
    raw = str(direction or "LONG").strip().upper()
    if raw in {"-1", "-1.0", "SHORT", "SELL", "BEARISH", "PAY"}:
        return "SHORT"
    if raw in {"1", "1.0", "+1", "LONG", "BUY", "BULLISH", "RECEIVE"}:
        return "LONG"
    if "SHORT" in raw or "SELL" in raw or "PAY" in raw or "BEAR" in raw:
        return "SHORT"
    return "LONG"


def _clean_float(value: Any, default: Optional[float] = None) -> Optional[float]:
    if value is None or value == "":
        return default
    try:
        num = float(value)
        if num != num or num in (float("inf"), float("-inf")):
            return default
        return num
    except (TypeError, ValueError):
        return default


def _infer_asset_class(symbol: str, asset_class: Optional[str] = None) -> str:
    if asset_class and str(asset_class).strip():
        ac = str(asset_class).strip().lower()
        if "rate" in ac or "fixed" in ac or "bond" in ac or "irs" in ac:
            return "rates"
        if "fx" in ac or "curncy" in ac or "currency" in ac:
            return "fx"
        if "comm" in ac or "metal" in ac or "energy" in ac or "gold" in ac:
            return "commodity"
        if "vol" in ac or "vix" in ac:
            return "vol"
        if "cred" in ac or "oas" in ac or "cdx" in ac:
            return "credit"
        if "eq" in ac or "stock" in ac:
            return "equity"
    up = str(symbol or "").upper()
    if any(k in up for k in ("USGG", "USOSFR", "OIS", "SOFR", "ESTR", "SORA", "TONA", "IRS", "2S10S", "US10Y")):
        return "rates"
    if any(k in up for k in ("XAU", "XAG", "CL1", "CO1", "GC1", "HG1", "COMDTY")):
        return "commodity"
    if "VIX" in up:
        return "vol"
    if any(k in up for k in ("SPX", "NDX", "HSI", "NKY", "ES1", "EQUITY")):
        return "equity"
    return "fx"


@dataclass
class TradeTicket:
    """Canonical trade ticket shared across Dash tabs via dcc.Store('global-state')."""

    symbol: str
    asset_class: str = "fx"
    direction: str = "LONG"  # "LONG" | "SHORT"
    notional: float = 10_000_000.0
    entry_level: Optional[float] = None
    stop_loss: Optional[float] = None
    take_profit: Optional[float] = None
    horizon_days: int = 90
    strategy: str = "discretionary"
    conviction: Optional[float] = None
    source_tab: str = "unknown"
    ticket_id: str = field(default_factory=lambda: str(uuid.uuid4())[:12])
    created_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )
    rationale: str = ""
    sensitivity: float = 1.0
    counterparty_name: str = "PB"
    counterparty_rating: str = "A"
    # V2 Idea Generation Workflow fields (100% backward-compatible defaults)
    instrument_type: str = "spot"  # spot|forward|spread|fly|vanilla_option|digital|erko|rko|dnt|basket
    secondary_symbol: Optional[str] = None
    option_spec: Dict[str, Any] = field(default_factory=dict)
    backtest_target: str = ""  # "strategy" (/backtest) | "fx_vol" (/fxvol?tab=tab-vol-backtest)
    backtest_params: Dict[str, Any] = field(default_factory=dict)
    signal_snapshot: Dict[str, Any] = field(default_factory=dict)
    backtest_summary: Dict[str, Any] = field(default_factory=dict)
    tracker_status: str = "Idea"  # Idea|Backtested|Watching|Live|Closed|Rejected

    def __post_init__(self) -> None:
        self.symbol = str(self.symbol or "").strip()
        if not self.symbol:
            raise ValueError("TradeTicket.symbol must be a non-empty string.")
        self.asset_class = _infer_asset_class(self.symbol, self.asset_class)
        self.direction = _normalize_direction(self.direction)
        notional_val = _clean_float(self.notional, 10_000_000.0)
        self.notional = abs(notional_val if notional_val is not None and notional_val != 0.0 else 10_000_000.0)
        self.entry_level = _clean_float(self.entry_level, None)
        self.stop_loss = _clean_float(self.stop_loss, None)
        self.take_profit = _clean_float(self.take_profit, None)
        try:
            self.horizon_days = max(1, int(self.horizon_days or 90))
        except (TypeError, ValueError):
            self.horizon_days = 90
        conv_val = _clean_float(self.conviction, None)
        self.conviction = max(0.0, min(100.0, conv_val)) if conv_val is not None else None
        sens_val = _clean_float(self.sensitivity, 1.0)
        self.sensitivity = sens_val if sens_val is not None and sens_val > 0.0 else 1.0
        self.strategy = str(self.strategy or "discretionary").strip()
        self.source_tab = str(self.source_tab or "unknown").strip()
        self.rationale = str(self.rationale or "").strip()
        self.instrument_type = str(self.instrument_type or "spot").strip().lower()
        self.secondary_symbol = str(self.secondary_symbol).strip() if self.secondary_symbol else None
        self.option_spec = dict(self.option_spec) if isinstance(self.option_spec, dict) else {}
        self.backtest_params = dict(self.backtest_params) if isinstance(self.backtest_params, dict) else {}
        self.signal_snapshot = dict(self.signal_snapshot) if isinstance(self.signal_snapshot, dict) else {}
        self.backtest_summary = dict(self.backtest_summary) if isinstance(self.backtest_summary, dict) else {}
        valid_statuses = {"Idea", "Backtested", "Watching", "Live", "Closed", "Rejected"}
        st_raw = str(self.tracker_status or "Idea").strip().title()
        self.tracker_status = st_raw if st_raw in valid_statuses else "Idea"
        bt_tgt = str(self.backtest_target or "").strip().lower()
        if bt_tgt not in {"strategy", "fx_vol"}:
            opt_types = {"vanilla_option", "digital", "erko", "rko", "dnt", "touch", "straddle", "strangle"}
            bt_tgt = "fx_vol" if (self.instrument_type in opt_types or bool(self.option_spec)) else "strategy"
        self.backtest_target = bt_tgt

    @property
    def direction_sign(self) -> float:
        return 1.0 if self.direction == "LONG" else -1.0

    @property
    def expression_view(self) -> str:
        return "bullish" if self.direction == "LONG" else "bearish"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "TradeTicket":
        if not isinstance(data, dict):
            raise ValueError("TradeTicket payload must be a dict.")
        symbol = data.get("symbol") or data.get("ticker") or data.get("Asset") or data.get("Candidate")
        return cls(
            symbol=str(symbol or "").strip(),
            asset_class=data.get("asset_class") or data.get("Asset Class") or "",
            direction=data.get("direction") or data.get("Direction") or "LONG",
            notional=data.get("notional", 10_000_000.0),
            entry_level=data.get("entry_level"),
            stop_loss=data.get("stop_loss"),
            take_profit=data.get("take_profit"),
            horizon_days=data.get("horizon_days", 90),
            strategy=data.get("strategy") or data.get("Strategy") or "discretionary",
            conviction=data.get("conviction") if "conviction" in data else data.get("Conviction"),
            source_tab=data.get("source_tab", "unknown"),
            ticket_id=str(data.get("ticket_id") or str(uuid.uuid4())[:12]),
            created_at=str(
                data.get("created_at")
                or datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
            ),
            rationale=str(data.get("rationale") or data.get("Evidence") or ""),
            sensitivity=data.get("sensitivity", 1.0),
            counterparty_name=str(data.get("counterparty_name") or "PB"),
            counterparty_rating=str(data.get("counterparty_rating") or "A"),
            instrument_type=str(data.get("instrument_type") or "spot"),
            secondary_symbol=data.get("secondary_symbol"),
            option_spec=dict(data.get("option_spec") or {}) if isinstance(data.get("option_spec"), dict) else {},
            backtest_target=str(data.get("backtest_target") or ""),
            backtest_params=dict(data.get("backtest_params") or {}) if isinstance(data.get("backtest_params"), dict) else {},
            signal_snapshot=dict(data.get("signal_snapshot") or {}) if isinstance(data.get("signal_snapshot"), dict) else {},
            backtest_summary=dict(data.get("backtest_summary") or {}) if isinstance(data.get("backtest_summary"), dict) else {},
            tracker_status=str(data.get("tracker_status") or "Idea"),
        )

    def canonical_ticker(self) -> str:
        """Normalize short symbols like 'EURUSD' into canonical DAO tickers like 'EURUSD Curncy'."""
        sym = self.symbol.strip()
        if " " in sym:
            return sym
        up = sym.replace("/", "").upper()
        if self.asset_class == "fx" and len(up) == 6 and up.isalpha():
            return f"{up} Curncy"
        if up in {"SPX", "NDX", "HSI", "HSCEI", "SHCOMP", "NKY", "KOSPI", "MOVE", "VIX", "DXY"}:
            return f"{up} Index"
        if up in {"US10Y", "USGG10YR"}:
            return "USGG10YR Index"
        if up in {"US2Y", "USGG2YR"}:
            return "USGG2YR Index"
        return sym

    def backtest_route(self) -> str:
        """Return target Dash route for 1-click Jump to Backtest."""
        if self.backtest_target == "fx_vol":
            return "/fxvol?tab=tab-vol-backtest"
        return "/backtest"

    def to_fx_vol_backtest_prefill(self) -> Dict[str, Any]:
        """Build prefill dict compatible with `build_fx_vol_backtest_panel(prefill=...)`."""
        pair6 = self.symbol.upper().replace(" CURNCY", "").replace("/", "").replace(" ", "")[:6] or "EURUSD"
        spec = self.option_spec or {}
        struct_map = {
            "digital": "European Digital Call" if str(spec.get("side", "CALL")).upper() == "CALL" else "European Digital Put",
            "erko": "RKO Call" if str(spec.get("side", "CALL")).upper() == "CALL" else "RKO Put",
            "rko": "RKO Call" if str(spec.get("side", "CALL")).upper() == "CALL" else "RKO Put",
            "dnt": "DNT Barrier",
            "vanilla_option": "ATM Straddle",
            "straddle": "ATM Straddle",
        }
        structure = str(spec.get("structure") or struct_map.get(self.instrument_type, "ATM Straddle"))
        tenor = str(spec.get("tenor") or "3M").upper()
        return {
            "pair": pair6,
            "structure": structure,
            "direction": "long" if self.direction == "LONG" else "short",
            "tenor": tenor,
            "strike_otm_pct": _clean_float(spec.get("strike_otm_pct")),
            "barrier_otm_pct": _clean_float(spec.get("barrier_otm_pct")),
            "strike": _clean_float(spec.get("strike")),
            "barrier": _clean_float(spec.get("barrier")),
            "source_tab": self.source_tab,
            "ticket_id": self.ticket_id,
            "auto_run": bool(self.backtest_params.get("auto_run", False)),
        }

    def to_strategy_backtest_prefill(self) -> Dict[str, Any]:
        """Build prefill dict for `/backtest` Single-Asset Strategy Backtester."""
        strat_raw = str(self.backtest_params.get("strategy_name") or self.strategy or "").lower()
        if "carry" in strat_raw or "vrp" in strat_raw:
            strat = "vol_risk"
        elif "mean" in strat_raw or "rv" in strat_raw or "revert" in strat_raw or "z" in strat_raw:
            strat = "mean_reversion"
        elif "breakout" in strat_raw:
            strat = "breakout"
        elif "rsi" in strat_raw:
            strat = "rsi_oscillator"
        elif "sma" in strat_raw:
            strat = "sma_crossover"
        elif "opt" in strat_raw or "straddle" in strat_raw:
            strat = "fx_opt_straddle"
        else:
            strat = "momentum"
        return {
            "ticket_id": self.ticket_id,
            "symbol": self.canonical_ticker(),
            "raw_symbol": self.symbol,
            "direction": self.direction,
            "strategy": strat,
            "lookback_days": int(self.backtest_params.get("lookback_days") or max(180, self.horizon_days * 3)),
            "capital": float(min(max(self.notional / 100.0, 50_000.0), 10_000_000.0)),
            "source_tab": self.source_tab,
            "rationale": self.rationale,
            "auto_run": bool(self.backtest_params.get("auto_run", False)),
        }

    def to_scenario_trade_dict(self) -> Dict[str, Any]:
        """Convert to Scenario Planner / TradeIdea compatible dict."""
        clean = self.symbol.upper().replace(" CURNCY", "").replace(" ", "").replace("/", "")
        if clean == "USDCNH":
            inst = "USD_CNH"
        elif clean in {"US10Y", "USD10Y", "USGG10YRINDEX", "USGG10YR"}:
            inst = "US10Y_bps"
        else:
            inst = clean or self.symbol
        return {
            "name": f"{self.direction} {self.symbol} ({self.strategy})",
            "instrument": inst,
            "asset_class": self.asset_class,
            "direction": self.direction_sign,
            "notional": float(self.notional),
            "sensitivity": 8.0 if self.asset_class == "rates" and self.sensitivity == 1.0 else float(self.sensitivity),
            "sensitivity_unit": "duration" if self.asset_class in {"rates", "credit"} else "spot",
            "instrument_type": "Spot",
        }

    def to_backtest_trade_dict(self) -> Dict[str, Any]:
        """Convert to PortfolioBacktester (`pb-trades-store`) compatible dict."""
        if self.asset_class == "rates":
            return {
                "trade_id": f"IRS_{self.ticket_id}",
                "trade_type": "Swap",
                "symbol": self.symbol,
                "notional": float(self.notional),
                "tenor": round(max(self.horizon_days / 365.0, 0.25), 2),
                "direction": "Receive" if self.direction == "LONG" else "Pay",
                "source_tab": self.source_tab,
            }
        return {
            "trade_id": f"FX_{self.ticket_id}" if self.asset_class == "fx" else f"TRD_{self.ticket_id}",
            "trade_type": "FX" if self.asset_class == "fx" else "Spot",
            "symbol": self.symbol,
            "notional": float(self.notional),
            "direction": "Long" if self.direction == "LONG" else "Short",
            "source_tab": self.source_tab,
        }

    def to_xva_trade_dict(self) -> Dict[str, Any]:
        """Convert to XVA / SA-CCR table row dict (monetary units in USD millions)."""
        pair_clean = self.symbol.upper().replace(" CURNCY", "").replace("/", "").replace(" ", "")[:6] or "EURUSD"
        signed_notional_mm = round(self.direction_sign * (float(self.notional) / 1e6), 4)
        return {
            "pair": pair_clean,
            "notional_usd": signed_notional_mm,
            "maturity_days": int(self.horizon_days),
            "mtm": 0.0,
            "collateral": 0.0,
            "counterparty_name": self.counterparty_name,
            "counterparty_rating": self.counterparty_rating,
            "carry_spread_bps": 0.0,
        }


def merge_ticket_into_global_state(
    global_state: Optional[Dict[str, Any]],
    ticket: TradeTicket,
    max_history: int = 20,
) -> Dict[str, Any]:
    """Return a new global-state store dict with `ticket` set as active and appended to history."""
    base: Dict[str, Any] = dict(global_state) if isinstance(global_state, dict) else {}
    t_dict = ticket.to_dict()
    history = [
        item for item in (base.get("ticket_history") or [])
        if isinstance(item, dict) and item.get("ticket_id") != t_dict["ticket_id"]
    ]
    history.insert(0, t_dict)
    base["active_ticket"] = t_dict
    base["ticket_history"] = history[:max_history]
    base["updated_at"] = t_dict["created_at"]
    return base


def extract_active_ticket(global_state: Optional[Dict[str, Any]]) -> Optional[TradeTicket]:
    """Safely deserialize the active TradeTicket from `dcc.Store('global-state')`."""
    if not isinstance(global_state, dict):
        return None
    raw = global_state.get("active_ticket")
    if not isinstance(raw, dict) or not (raw.get("symbol") or raw.get("ticker")):
        return None
    try:
        return TradeTicket.from_dict(raw)
    except Exception:
        return None
