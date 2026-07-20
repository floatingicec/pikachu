from __future__ import annotations
import abc
import uuid
from datetime import datetime
from typing import Optional
from sqlalchemy import text as sa_text
from src.core.db_pool import get_pooled_engine
from src.core.settings import settings

class OMSInterface(abc.ABC):
    @abc.abstractmethod
    def initiate_trade(self, pair: str, direction: str, carry_z: float, fwd_z: float, basis_z: float) -> Optional[str]:
        pass

class SQLOMS(OMSInterface):
    def _engine(self):
        return get_pooled_engine("pikachu_v2", "maria")

    def initiate_trade(self, pair: str, direction: str, carry_z: float, fwd_z: float, basis_z: float) -> Optional[str]:
        signal_id = str(uuid.uuid4())
        trade_id = str(uuid.uuid4())
        ts = datetime.utcnow()

        q_sig = """
            INSERT INTO fx_signal_log
                (signal_id, timestamp, pair, direction, strategy,
                 confidence, entry_price, target_price, stop_price,
                 rationale, is_optimal)
            VALUES (:sid, :ts, :pair, :dir, 'carry',
                    60.0, 0.0, 0.0, 0.0,
                    :rationale, 1)
        """
        q_trd = """
            INSERT INTO fx_active_trades
                (trade_id, signal_id, pair, direction, entry_date,
                 entry_rate, current_mtm_pips, status, realised_pnl_pips)
            VALUES (:tid, :sid, :pair, :dir, CURDATE(),
                    0.0, 0.0, 'open', 0.0)
        """
        rationale = f"Auto-initiate: Carry Z={carry_z:.2f}, Fwd Z={fwd_z:.2f}, Basis Z={basis_z:.2f}"
        try:
            eng = self._engine()
            with eng.begin() as conn:
                conn.execute(
                    sa_text(q_sig),
                    {
                        "sid": signal_id, "ts": ts, "pair": pair, "dir": direction,
                        "rationale": rationale,
                    },
                )
                conn.execute(
                    sa_text(q_trd),
                    {"tid": trade_id, "sid": signal_id, "pair": pair, "dir": direction},
                )
            return trade_id
        except Exception:
            return None

def get_oms() -> OMSInterface:
    return SQLOMS()
