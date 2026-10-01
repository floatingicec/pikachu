import pytest
from src.data.access.circuit_breaker import circuit_breaker
from src.data.access.types import DataStatus

class MockDAO:
    @circuit_breaker(failure_threshold=2, recovery_timeout=1)
    def fetch_data(self):
        raise ConnectionError('Service Unavailable')

def test_circuit_breaker_trips_after_failures():
    dao = MockDAO()
    res1 = dao.fetch_data()
    assert res1.status == DataStatus.UNAVAILABLE
    res2 = dao.fetch_data()
    assert res2.status == DataStatus.UNAVAILABLE
    res3 = dao.fetch_data()
    assert res3.warnings[0].code == 'CIRCUIT_OPEN'
