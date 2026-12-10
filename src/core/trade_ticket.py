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
        )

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
