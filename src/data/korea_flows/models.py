# -*- coding: utf-8 -*-
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Optional, Any
from datetime import datetime
import json
from pathlib import Path

class FreshnessBadge(Enum):
    LIVE = "live"
    SAME_DAY = "same_day"
    T_PLUS_1 = "t_plus_1"
    MONTHLY = "monthly"

@dataclass
class FlowDataPoint:
    date: str
    source: str
    category: str
    metric: str
    value: float
    as_of_timestamp: datetime

@dataclass
class SourceConfig:
    source: str
    type: str
    available_after: Optional[str] = None
    lag_weeks: Optional[int] = None

    @classmethod
    def from_dict(cls, source: str, data: dict[str, Any]) -> SourceConfig:
        return cls(
            source=source,
            type=data.get("type", ""),
            available_after=data.get("available_after"),
            lag_weeks=data.get("lag_weeks")
        )

def get_staleness(source: str, last_update: datetime, config_path: str) -> bool:
    """
    Helper to compute staleness from release schedule.
    Returns True if data is stale.
    """
    path = Path(config_path)
    if not path.exists():
        return False
        
    try:
        with open(path, "r", encoding="utf-8") as f:
            config = json.load(f)
            
        schedule = config.get("release_schedule", {})
        source_data = schedule.get(source)
        if not source_data:
            return False
            
        src_config = SourceConfig.from_dict(source, source_data)
        
        now = datetime.now()
        # Basic staleness check logic
        if src_config.type == "same_day":
            return (now - last_update).days > 0
        elif src_config.type == "t_plus_1":
            return (now - last_update).days > 1
        elif src_config.type == "monthly":
            return (now - last_update).days > 31
            
        return False
    except Exception:
        return False
