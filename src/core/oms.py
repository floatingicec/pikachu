from __future__ import annotations

import abc
from datetime import date, datetime, timedelta, timezone
import logging
from typing import Any
import uuid

from src.data import dao, unified_dao
from src.data.access.frame_utils import pivoted_to_long
from src.data.access.requests import TradeInitiationRequest

logger = logging.getLogger(__name__)
_DEFAULT_DAO = dao


def _resolve_dao() -> Any:
    """Resolve the active DAO client, honoring monkeypatches on oms.dao or oms.unified_dao."""
    if dao is not _DEFAULT_DAO:
        return dao
    if unified_dao is not _DEFAULT_DAO:
        return unified_dao
    return dao


class OMSInterface(abc.ABC):
    @abc.abstractmethod
    def initiate_trade(self, pair: str, direction: str, carry_z: float, fwd_z: float, basis_z: float) -> str:
        pass


class SQLOMS(OMSInterface):
    def initiate_trade(self, pair: str, direction: str, carry_z: float, fwd_z: float, basis_z: float) -> str:
        signal_id = str(uuid.uuid4())
        trade_id = str(uuid.uuid4())
        ts = datetime.now(timezone.utc)
        ticker = pair if " " in pair else f"{pair} Curncy"
        active_dao = _resolve_dao()
        history_raw = active_dao.market.history(
            symbols=(ticker,),
            start=date.today() - timedelta(days=7),
            end=date.today(),
            fields=("close_price",),
        ).require_usable()
        history = pivoted_to_long(history_raw, value_col="close_price")
        clean_hist = history.dropna(subset=["close_price"]).sort_values("trade_date")
        if clean_hist.empty:
            raise ValueError(
                f"DataStatus.UNAVAILABLE: Cannot initiate trade for '{pair}' without a live market price."
            )
        entry_rate = float(clean_hist.iloc[-1]["close_price"])
        if not (entry_rate > 0.0) or entry_rate != entry_rate:
            raise ValueError(
                f"DataStatus.UNAVAILABLE: Invalid non-positive market price ({entry_rate}) for '{pair}'."
            )
        rationale = f"Auto-initiate: Carry Z={carry_z:.2f}, Fwd Z={fwd_z:.2f}, Basis Z={basis_z:.2f}"
        result = active_dao.trading.initiate_trade(
            TradeInitiationRequest(
                trade_id=trade_id,
                signal_id=signal_id,
                timestamp=ts,
                pair=pair,
                direction=direction,
                entry_rate=entry_rate,
                strategy="carry",
                confidence=60.0,
                rationale=rationale,
            )
        )
        return str(result.natural_key["trade_id"])


def get_oms(backend: str = "sql", **kwargs: Any) -> OMSInterface:
    """Instantiate an OMS adapter by backend name ('sql', 'paper', 'ibkr', 'fix')."""
    selected = str(backend or "sql").strip().lower()
    if selected == "sql":
        return SQLOMS()
    from src.core.oms_adapters import FIXOMS, IBKROMS, PaperOMS

    if selected == "paper":
        return PaperOMS(**kwargs)
    if selected == "ibkr":
        return IBKROMS(**kwargs)
    if selected == "fix":
        return FIXOMS(**kwargs)
    raise ValueError(
        f"Unsupported OMS backend: {backend!r}. Expected one of 'sql', 'paper', 'ibkr', 'fix'."
    )

