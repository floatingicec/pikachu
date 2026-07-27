from __future__ import annotations
import abc
import uuid
from datetime import date, datetime, timedelta, timezone

from src.data import dao
from src.data.access.requests import TradeInitiationRequest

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
        history = dao.market.history(
            symbols=(ticker,),
            start=date.today() - timedelta(days=7),
            end=date.today(),
            fields=("close_price",),
        ).require_usable()
        entry_rate = float(history.sort_values("trade_date").iloc[-1]["close_price"])
        rationale = f"Auto-initiate: Carry Z={carry_z:.2f}, Fwd Z={fwd_z:.2f}, Basis Z={basis_z:.2f}"
        result = dao.trading.initiate_trade(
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

def get_oms() -> OMSInterface:
    return SQLOMS()
