import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from sqlalchemy import text
from src.data.access.storage.connections import create_database_engine

from datetime import date, datetime
from sqlalchemy import text
from src.data import dao

comps = dao._get_components()
engine = comps.query._canonical_store.engine

now = datetime.now()
as_of = date(2026, 10, 10)

CB_UPDATES = [
    {
        'cb': 'FED',
        'rate': 3.88,
        'range': '3.75 - 4.00',
        'next_mtg': date(2026, 10, 28),
        'unemp': 4.2,
        'gdp_nowcast': 2.7,
        'hold_prob': 0.15,
        'cut_25bp_prob': 0.80,
        'cut_50bp_prob': 0.05,
        'hike_25bp_prob': 0.0,
        'as_of': as_of,
        'ts': now
    },
    {
        'cb': 'BOE',
        'rate': 3.75,
        'range': '3.75',
        'next_mtg': date(2026, 11, 5),
        'unemp': 4.4,
        'gdp_nowcast': 1.1,
        'hold_prob': 0.60,
        'cut_25bp_prob': 0.40,
        'cut_50bp_prob': 0.0,
        'hike_25bp_prob': 0.0,
        'as_of': as_of,
        'ts': now
    },
    {
        'cb': 'ECB',
        'rate': 2.50,
        'range': '2.50',
        'next_mtg': date(2026, 10, 29),
        'unemp': 6.4,
        'gdp_nowcast': 0.8,
        'hold_prob': 0.35,
        'cut_25bp_prob': 0.60,
        'cut_50bp_prob': 0.05,
        'hike_25bp_prob': 0.0,
        'as_of': as_of,
        'ts': now
    },
    {
        'cb': 'BOJ',
        'rate': 0.50,
        'range': '0.50',
        'next_mtg': date(2026, 10, 30),
        'unemp': 2.5,
        'gdp_nowcast': 0.5,
        'hold_prob': 0.70,
        'cut_25bp_prob': 0.0,
        'cut_50bp_prob': 0.0,
        'hike_25bp_prob': 0.30,
        'as_of': as_of,
        'ts': now
    }
]

with engine.begin() as conn:
    for u in CB_UPDATES:
        conn.execute(
            text("""
                UPDATE central_bank_policy_snapshots
                SET current_rate = :rate,
                    current_range = :range,
                    next_meeting = :next_mtg,
                    as_of_date = :as_of,
                    unemployment = :unemp,
                    gdp_nowcast = :gdp_nowcast,
                    hold_prob = :hold_prob,
                    cut_25bp_prob = :cut_25bp_prob,
                    cut_50bp_prob = :cut_50bp_prob,
                    hike_25bp_prob = :hike_25bp_prob,
                    provider_timestamp = :ts
                WHERE central_bank = :cb
            """),
            u
        )
print("Successfully synchronized central bank policy snapshots.")
