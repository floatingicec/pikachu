"""CLI entrypoint to sync live Taylor Rule macro inputs via Unified DAO.

Delegates strictly to ``src.data.ingestion.taylor_inputs_sync.sync_taylor_inputs``
(zero hardcoded policy rates or static G7 benchmarks).
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.data.ingestion.taylor_inputs_sync import sync_taylor_inputs


def sync_macro_taylor(force: bool = True) -> dict:
    """Run governed live Taylor Rule sync and print summary."""
    res = sync_taylor_inputs(force=force)
    print(
        f"Taylor Rule sync status={res.get('status')} "
        f"records={res.get('records_updated', 0)} "
        f"as_of={res.get('as_of')} "
        f"countries={len(res.get('countries', []))}"
    )
    return res


if __name__ == "__main__":
    sync_macro_taylor(force=True)
