import threading
import time
from datetime import timedelta
import pytest
from src.data.access import DatasetContract, HistoryRequest
from test_query_coordinator import (
    NOW,
    _CanonicalStore,
    _Provider,
    _coordinator,
    _canonical_frame,
)

class SlowStore(_CanonicalStore):
    def publish_version(self, batch):
        time.sleep(0.5)
        return super().publish_version(batch)

def test_refresh_contention():
    contract = DatasetContract(
        dataset_id="market.daily_prices",
        version=1,
        canonical_fields=("close_price",),
        required_fields=("close_price",),
        natural_key=("symbol", "trade_date", "field"),
        frequency="business_daily",
        freshness_target_seconds=3_600,
        maximum_usable_age_seconds=7 * 24 * 3_600,
        minimum_coverage=0.995,
        duplicate_policy="reject",
        null_limits={"close_price": 0.0},
        provider_priority=("bloomberg",),
        reconciliation_tolerance_bps=5.0,
        timezone="UTC",
        manual_override_allowed=True,
    )
    history_request = HistoryRequest(
        symbols=("SPX Index",),
        fields=("close_price",),
        start=NOW.date() - timedelta(days=2),
        end=NOW.date() - timedelta(days=1),
    )
    store = SlowStore()
    provider = _Provider("bloomberg", _frame())
    coordinator = _coordinator(contract, store, {"bloomberg": provider})

    def trigger_history():
        coordinator.history(history_request)

    threads = [threading.Thread(target=trigger_history) for _ in range(5)]
    start_time = time.time()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    end_time = time.time()

    # Single-flight coordination deduplicates concurrent refresh calls, so total elapsed time < 2.0s
    assert (end_time - start_time) < 2.0
