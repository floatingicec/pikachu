import os
import pytest
import pandas as pd
from datetime import date, datetime
from src.data.coverage_registry import CoverageRegistry

TEST_DB = "test_registry.duckdb"

@pytest.fixture
def registry():
    if os.path.exists(TEST_DB):
        try:
            os.remove(TEST_DB)
        except OSError:
            pass
    reg = CoverageRegistry(db_path=TEST_DB)
    yield reg
    reg._con.close()
    if os.path.exists(TEST_DB):
        try:
            os.remove(TEST_DB)
        except OSError:
            pass

def test_registry_schema_and_upsert(registry):
    # Test checking empty registry
    status = registry.check(["EURUSD Curncy"], date(2025, 1, 1), date(2025, 1, 5))
    assert status["EURUSD Curncy"] == "miss"

    # Test update (upsert)
    df = pd.DataFrame({"EURUSD Curncy": [1.1, 1.2]}, 
                      index=pd.to_datetime(["2025-01-01", "2025-01-05"]))
    registry.update("EURUSD Curncy", df)

    # Test hit
    status = registry.check(["EURUSD Curncy"], date(2025, 1, 1), date(2025, 1, 5))
    assert status["EURUSD Curncy"] == "hit"

    # Test partial (out of bounds)
    status = registry.check(["EURUSD Curncy"], date(2024, 12, 31), date(2025, 1, 5))
    assert status["EURUSD Curncy"] == "partial"
