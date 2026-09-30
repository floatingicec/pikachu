import datetime
import logging
from sqlalchemy import Column, String, Integer, Float, DateTime
from sqlalchemy.orm import declarative_base
from threading import Lock

logger = logging.getLogger(__name__)

Base = declarative_base()

class SeasonalityMetrics(Base):
    __tablename__ = 'market_seasonality_metrics'
    ticker = Column(String, primary_key=True)
    window = Column(Integer, primary_key=True)
    hit_rate = Column(Float)
    sharpe = Column(Float)
    z_score = Column(Float)
    phase = Column(String)
    updated_at = Column(DateTime, default=lambda: datetime.datetime.now(datetime.timezone.utc))

class SeasonalityMetricsStore:
    def __init__(self, session):
        self.session = session
        self._lock = Lock()

    @staticmethod
    def require_usable(func):
        def wrapper(self, *args, **kwargs):
            try:
                return func(self, *args, **kwargs)
            except Exception as e:
                logger.error(f"SeasonalityStore access failed: {e}")
                raise
        return wrapper

    @require_usable
    def get(self, ticker, window):
        return self.session.query(SeasonalityMetrics).filter_by(ticker=ticker, window=window).first()

    @require_usable
    def upsert(self, ticker, window, hit_rate, sharpe, z_score, phase):
        with self._lock:
            record = self.get(ticker, window)
            if record:
                record.hit_rate = hit_rate
                record.sharpe = sharpe
                record.z_score = z_score
                record.phase = phase
                record.updated_at = datetime.datetime.now(datetime.timezone.utc)
            else:
                record = SeasonalityMetrics(
                    ticker=ticker, window=window, hit_rate=hit_rate, 
                    sharpe=sharpe, z_score=z_score, phase=phase
                )
                self.session.add(record)
            self.session.commit()
