import os
import json
import logging
import uuid
import datetime as dt
import pandas as pd
from sqlalchemy import text
def _idea_engine():
    try:
        from src.data.access.storage import create_database_engine
        import os
        db_url = os.environ.get('PIKACHU_DB_URL', 'mysql+pymysql://Dbuser:Dbpw!23456@nas-cy:3307/pikachu_v2')
        return create_database_engine(db_url)
    except Exception:
        return None
from src.dashboard.dao_views import close_history

from src.core.config import TRADE_IDEAS_FALLBACK

logger = logging.getLogger(__name__)

FALLBACK_FILE = str(TRADE_IDEAS_FALLBACK)

class IdeaEngine:
    def __init__(self):
        self.engine = _idea_engine()
        self._ensure_table()

    def _ensure_table(self):
        # Unconditionally initialize fallback JSON file first
        if not os.path.exists(FALLBACK_FILE):
            os.makedirs(os.path.dirname(FALLBACK_FILE), exist_ok=True)
            with open(FALLBACK_FILE, "w") as f:
                json.dump([], f)

        if self.engine is not None:
            try:
                with self.engine.begin() as conn:
                    conn.execute(text("""
                        CREATE TABLE IF NOT EXISTS trade_ideas (
                            trade_id         VARCHAR(36) PRIMARY KEY,
                            name             VARCHAR(200) NOT NULL,
                            instrument       VARCHAR(50) NOT NULL DEFAULT '',
                            asset_class      VARCHAR(20) NOT NULL DEFAULT 'fx',
                            direction        DOUBLE NOT NULL DEFAULT 1.0,
                            notional         DOUBLE NOT NULL DEFAULT 1000000.0,
                            sensitivity      DOUBLE DEFAULT 1.0,
                            status           VARCHAR(20) DEFAULT 'active'
                        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                    """))
            except Exception as e:
                logger.warning(f"IdeaEngine: base CREATE TABLE failed: {e}")

            # Incremental column migrations to ensure newer properties are added safely
            columns_to_add = [
                ("ticker", "VARCHAR(60) NOT NULL DEFAULT ''"),
                ("instrument_type", "VARCHAR(20) DEFAULT 'Spot'"),
                ("entry_price", "DOUBLE NOT NULL DEFAULT 0.0"),
                ("current_price", "DOUBLE DEFAULT 0.0"),
                ("target_price", "DOUBLE NOT NULL DEFAULT 0.0"),
                ("stop_loss", "DOUBLE NOT NULL DEFAULT 0.0"),
                ("conviction", "VARCHAR(20) DEFAULT 'Medium'"),
                ("thesis", "TEXT"),
                ("closed_at", "DATETIME DEFAULT NULL"),
                ("realized_pnl", "DOUBLE DEFAULT 0.0"),
                ("strike", "DOUBLE DEFAULT 0.0"),
                ("expiry", "VARCHAR(20) DEFAULT ''"),
                ("option_type", "VARCHAR(10) DEFAULT ''")
            ]
            
            for col_name, col_def in columns_to_add:
                try:
                    with self.engine.begin() as conn:
                        conn.execute(text(f"ALTER TABLE trade_ideas ADD COLUMN {col_name} {col_def}"))
                except Exception:
                    pass

    def add_idea(self, name: str, ticker: str, direction: str, instrument_type: str,
                 entry_price: float, target_price: float, stop_loss: float,
                 conviction: str = "Medium", thesis: str = "",
                 strike: float = 0.0, expiry: str = "", option_type: str = "") -> bool:
        trade_id = str(uuid.uuid4())
        direction_upper = direction.upper()
        dir_num = 1.0 if direction_upper == "LONG" else -1.0
        
        # Infer asset class
        tk = ticker.lower()
        is_rates = "bps" in tk or "rates" in instrument_type.lower()
        is_commodity = "xau" in tk or "gold" in tk
        is_equity = "index" in tk or "spx" in tk
        asset_class = "rates" if is_rates else ("commodity" if is_commodity else ("equity" if is_equity else "fx"))

        if self.engine is not None:
            try:
                with self.engine.begin() as conn:
                    conn.execute(text("""
                        INSERT INTO trade_ideas (trade_id, name, instrument, ticker, direction,
                                                 instrument_type, entry_price, current_price, target_price, stop_loss,
                                                 conviction, thesis, status, strike, expiry, option_type,
                                                 asset_class, notional, sensitivity)
                        VALUES (:trade_id, :name, :instrument, :ticker, :direction_num,
                                :instrument_type, :entry_price, :entry_price, :target_price, :stop_loss,
                                :conviction, :thesis, 'active', :strike, :expiry, :option_type,
                                :asset_class, 1000000.0, 1.0)
                    """), {
                        "trade_id": trade_id, "name": name, "instrument": ticker, "ticker": ticker,
                        "direction_num": dir_num, "instrument_type": instrument_type, "entry_price": entry_price,
                        "target_price": target_price, "stop_loss": stop_loss,
                        "conviction": conviction, "thesis": thesis,
                        "strike": strike, "expiry": expiry, "option_type": option_type,
                        "asset_class": asset_class
                    })
                return True
            except Exception as e:
                logger.warning(f"IdeaEngine: DB add_idea failed: {e}")

        # Fallback to local JSON
        try:
            with open(FALLBACK_FILE, "r") as f:
                data = json.load(f)
            
            data.append({
                "trade_id": trade_id,
                "name": name,
                "ticker": ticker,
                "instrument": ticker,
                "direction": direction_upper,
                "instrument_type": instrument_type,
                "entry_price": entry_price,
                "current_price": entry_price,
                "target_price": target_price,
                "stop_loss": stop_loss,
                "conviction": conviction,
                "thesis": thesis,
                "status": "active",
                "created_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "closed_at": None,
                "realized_pnl": 0.0,
                "strike": strike,
                "expiry": expiry,
                "option_type": option_type,
                "asset_class": asset_class,
                "notional": 1000000.0,
                "sensitivity": 1.0
            })
            
            with open(FALLBACK_FILE, "w") as f:
                json.dump(data, f, indent=2)
            return True
        except Exception as e:
            logger.error(f"IdeaEngine: Fallback add_idea failed: {e}")
            return False

    def get_ideas(self) -> pd.DataFrame:
        if self.engine is not None:
            try:
                df = pd.read_sql(text("SELECT * FROM trade_ideas ORDER BY created_at DESC"), self.engine)
                if not df.empty:
                    # Normalize 'direction' column to string representation if read as double
                    if df["direction"].dtype in [float, int]:
                        df["direction"] = df["direction"].apply(lambda x: "LONG" if x > 0 else "SHORT")
                    # Normalize status to lowercase for consistency
                    df["status"] = df["status"].str.lower()
                    return df
            except Exception as e:
                logger.warning(f"IdeaEngine: DB get_ideas failed: {e}")

        # Fallback to local JSON
        try:
            with open(FALLBACK_FILE, "r") as f:
                data = json.load(f)
            if not data:
                return pd.DataFrame(columns=[
                    "trade_id", "name", "ticker", "direction", "instrument_type",
                    "entry_price", "current_price", "target_price", "stop_loss",
                    "conviction", "thesis", "status", "created_at", "closed_at", "realized_pnl",
                    "strike", "expiry", "option_type"
                ])
            df = pd.DataFrame(data)
            # Normalize column types
            df["entry_price"] = df["entry_price"].apply(pd.to_numeric, errors='coerce')
            df["current_price"] = df["current_price"].apply(pd.to_numeric, errors='coerce')
            df["target_price"] = df["target_price"].apply(pd.to_numeric, errors='coerce')
            df["stop_loss"] = df["stop_loss"].apply(pd.to_numeric, errors='coerce')
            df["realized_pnl"] = df["realized_pnl"].apply(pd.to_numeric, errors='coerce')
            df["status"] = df["status"].str.lower()
            if "strike" in df.columns:
                df["strike"] = df["strike"].apply(pd.to_numeric, errors='coerce')
            else:
                df["strike"] = 0.0
            if "expiry" not in df.columns:
                df["expiry"] = ""
            if "option_type" not in df.columns:
                df["option_type"] = ""
            return df
        except Exception as e:
            logger.error(f"IdeaEngine: Fallback get_ideas failed: {e}")
            return pd.DataFrame()

    def delete_idea(self, trade_id: str) -> bool:
        if self.engine is not None:
            try:
                with self.engine.begin() as conn:
                    conn.execute(text("DELETE FROM trade_ideas WHERE trade_id = :id"), {"id": str(trade_id)})
                return True
            except Exception as e:
                logger.warning(f"IdeaEngine: DB delete_idea failed: {e}")

        # Fallback to local JSON
        try:
            with open(FALLBACK_FILE, "r") as f:
                data = json.load(f)
            
            data = [x for x in data if x.get("trade_id") != str(trade_id)]
            
            with open(FALLBACK_FILE, "w") as f:
                json.dump(data, f, indent=2)
            return True
        except Exception as e:
            logger.error(f"IdeaEngine: Fallback delete_idea failed: {e}")
            return False

    def close_idea(self, trade_id: str, exit_price: float) -> bool:
        df = self.get_ideas()
        if df.empty:
            return False
            
        row = df[df["trade_id"] == str(trade_id)]
        if row.empty:
            return False
            
        entry = float(row.iloc[0]["entry_price"])
        direction = str(row.iloc[0]["direction"]).upper()
        
        # Calculate realized return
        if direction == "LONG":
            pnl = ((exit_price - entry) / entry) * 100.0
        else:
            pnl = ((entry - exit_price) / entry) * 100.0
            
        closed_time = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        if self.engine is not None:
            try:
                with self.engine.begin() as conn:
                    conn.execute(text("""
                        UPDATE trade_ideas
                        SET status = 'closed', current_price = :exit_px,
                            closed_at = :closed_time, realized_pnl = :pnl
                        WHERE trade_id = :id
                    """), {"id": str(trade_id), "exit_px": exit_price, "closed_time": closed_time, "pnl": pnl})
                return True
            except Exception as e:
                logger.warning(f"IdeaEngine: DB close_idea failed: {e}")

        # Fallback to local JSON
        try:
            with open(FALLBACK_FILE, "r") as f:
                data = json.load(f)
            
            for x in data:
                if x.get("trade_id") == str(trade_id):
                    x["status"] = "closed"
                    x["current_price"] = exit_price
                    x["closed_at"] = closed_time
                    x["realized_pnl"] = pnl
                    break
                    
            with open(FALLBACK_FILE, "w") as f:
                json.dump(data, f, indent=2)
            return True
        except Exception as e:
            logger.error(f"IdeaEngine: Fallback close_idea failed: {e}")
            return False

    def update_prices_and_monitor(self) -> bool:
        """Fetch current prices and auto-trigger target/stop-loss executions."""
        df = self.get_ideas()
        if df.empty:
            return False
            
        active_ideas = df[df["status"] == "active"]
        if active_ideas.empty:
            return False
            
        tickers = active_ideas["ticker"].unique().tolist()
        
        end_d = dt.datetime.now()
        start_d = end_d - dt.timedelta(days=10)
        try:
            prices_df = close_history(
                tickers,
                start=start_d,
                end=end_d,
            ).require_usable()
        except Exception as e:
            logger.warning("IdeaEngine: unified price update failed: %s", e)
            return False
            
        if prices_df is None or prices_df.empty:
            return False
            
        updates = []
        for _, row in active_ideas.iterrows():
            id_val = str(row["trade_id"])
            tk = row["ticker"]
            direction = str(row["direction"]).upper()
            entry = float(row["entry_price"])
            target = float(row["target_price"])
            stop = float(row["stop_loss"])
            
            if tk in prices_df.columns:
                valid = prices_df[tk].dropna()
                if not valid.empty:
                    current_px = float(valid.iloc[-1])
                    status = "active"
                    pnl = 0.0
                    closed_time = None
                    
                    # Check Target Met or Stopped Out conditions
                    if direction == "LONG":
                        if current_px >= target:
                            status = "target met"
                            pnl = ((target - entry) / entry) * 100.0
                            closed_time = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                        elif current_px <= stop:
                            status = "stopped out"
                            pnl = ((stop - entry) / entry) * 100.0
                            closed_time = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    else:  # SHORT
                        if current_px <= target:
                            status = "target met"
                            pnl = ((entry - target) / entry) * 100.0
                            closed_time = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                        elif current_px >= stop:
                            status = "stopped out"
                            pnl = ((entry - stop) / entry) * 100.0
                            closed_time = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                            
                    updates.append({
                        "id": id_val,
                        "current_price": current_px,
                        "status": status,
                        "pnl": pnl,
                        "closed_at": closed_time
                    })
                    
        if not updates:
            return False
            
        if self.engine is not None:
            try:
                with self.engine.begin() as conn:
                    for up in updates:
                        conn.execute(text("""
                            UPDATE trade_ideas
                            SET current_price = :px, status = :status,
                                realized_pnl = :pnl, closed_at = :closed_at
                            WHERE trade_id = :id
                        """), {
                            "px": up["current_price"], "status": up["status"],
                            "pnl": up["pnl"], "closed_at": up["closed_at"], "id": up["id"]
                        })
                return True
            except Exception as e:
                logger.warning(f"IdeaEngine: DB batch update failed: {e}")

        # Fallback to local JSON
        try:
            with open(FALLBACK_FILE, "r") as f:
                data = json.load(f)
                
            for up in updates:
                for x in data:
                    if x.get("trade_id") == up["id"]:
                        x["current_price"] = up["current_price"]
                        x["status"] = up["status"]
                        x["realized_pnl"] = up["pnl"]
                        x["closed_at"] = up["closed_at"]
                        break
                        
            with open(FALLBACK_FILE, "w") as f:
                json.dump(data, f, indent=2)
            return True
        except Exception as e:
            logger.error(f"IdeaEngine: Fallback batch update failed: {e}")
            return False
