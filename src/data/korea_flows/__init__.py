# -*- coding: utf-8 -*-
from __future__ import annotations

import logging
from typing import Optional
import pandas as pd

from .cache import read_data, upsert_data
from .sync import sync_korea_flows

__version__ = "0.1.0"
logger = logging.getLogger(__name__)

def fetch_all(start_date: str, end_date: str) -> None:
    """
    Fetch all Korea flow data for the given date range.
    """
    logger.info(f"Fetching all Korea flows data from {start_date} to {end_date}")
    # Integration of all fetchers would go here.
    # We leave this as a stub for the public API.
    pass

def get_cached(source: str, metric: str) -> Optional[pd.DataFrame]:
    """
    Read data from DuckDB cache.
    """
    try:
        df = read_data(source, metric, "1900-01-01", "2099-12-31")
        return df
    except Exception as e:
        logger.error(f"Failed to read cache for {source} {metric}: {e}")
        return None
