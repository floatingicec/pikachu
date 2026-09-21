import os
import sys
sys.path.append(os.getcwd())

from datetime import datetime, timedelta
import pandas as pd

from src.data.access.facade import UnifiedDAO, DAOComponents
from src.data.access.types import DataStatus, DataResult

class MockQuery:
    def history(self, request): return None

class MockDatasets:
    def __init__(self):
        self.call_count = 0
    def load(self, request, filters=None):
        self.call_count += 1
        print(f'DEBUG: MockDatasets.load called (count={self.call_count})')
        # Return data with 'as_of' 25 hours old on first call
        return DataResult(
            data=pd.DataFrame({'a': [1]}),
            status=DataStatus.VALID,
            as_of=datetime.now() - timedelta(hours=25),
            snapshot_id='test'
        )

class MockAdmin:
    def refresh(self, dataset_id, symbols=(), force=False):
        print('SUCCESS: Refresh was triggered by the DAO!')
        return type('obj', (object,), {'status': 'COMPLETED'})()

datasets_service = MockDatasets()
def factory():
    return DAOComponents(query=MockQuery(), datasets=datasets_service, admin=MockAdmin())

dao = UnifiedDAO(factory)
print('Running DAO freshness enforcement test...')
dao.datasets.load('test_dataset', max_age_hours=24.0)
print('Test execution finished.')