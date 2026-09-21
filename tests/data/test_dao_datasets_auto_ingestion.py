import pytest
import pandas as pd
from unittest.mock import MagicMock
from src.data.access.facade import UnifiedDAO, DAOComponents, _DatasetNamespace
from src.data.access.types import DataResult, DataStatus, RefreshJobResult
from datetime import datetime, timezone

def test_dao_datasets_load_auto_triggers_refresh_on_miss():
    """Verify that when dao.datasets.load returns UNAVAILABLE or empty, it automatically triggers admin.refresh and reloads."""
    mock_datasets_service = MagicMock()
    
    # First load: returns UNAVAILABLE
    first_result = DataResult(
        data=None,
        status=DataStatus.UNAVAILABLE,
        source="canonical",
        retrieved_at=datetime.now(timezone.utc),
        missing=("test.dataset",),
    )
    # Second load after refresh: returns VALID
    second_result = DataResult(
        data=pd.DataFrame([{"id": 1, "value": 42.0}]),
        status=DataStatus.VALID,
        source="canonical",
        retrieved_at=datetime.now(timezone.utc),
    )
    mock_datasets_service.load.side_effect = [first_result, second_result]
    
    mock_admin_service = MagicMock()
    mock_admin_service.refresh.return_value = RefreshJobResult(
        job_id="test_job_123",
        dataset_id="test.dataset",
        status="COMPLETED",
        started_at=datetime.now(timezone.utc),
        completed_at=datetime.now(timezone.utc),
        records_updated=1,
    )
    
    mock_components = DAOComponents(
        query=MagicMock(),
        admin=mock_admin_service,
        datasets=mock_datasets_service,
    )
    
    dao = UnifiedDAO(lambda: mock_components)
    dataset_ns = _DatasetNamespace(dao)
    
    res = dataset_ns.load("test.dataset")
    
    assert res.status == DataStatus.VALID
    assert res.data is not None
    assert len(res.data) == 1
    assert res.data.iloc[0]["value"] == 42.0
    
    # Verify that refresh was automatically called
    mock_admin_service.refresh.assert_called_once_with(None, dataset_id="test.dataset", symbols=(), force=True)
