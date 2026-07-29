from datetime import datetime, timezone

import pandas as pd

from src.data.access import DataResult, DataStatus
from src.strategies.macro_runner import load_cached_scores


class _Datasets:
    def __init__(self, results):
        self.results = list(results)
        self.calls = []

    def load(self, dataset_id, *, filters):
        self.calls.append((dataset_id, filters))
        return self.results.pop(0)


class _DAO:
    def __init__(self, results):
        self.datasets = _Datasets(results)


def _result(data, status=DataStatus.VALID):
    return DataResult(
        data=data,
        status=status,
        source="test",
        retrieved_at=datetime.now(timezone.utc),
    )


def test_cached_macro_scores_use_unified_dataset_namespace():
    access = _DAO(
        [
            _result(
                pd.DataFrame(
                    [
                        {
                            "country_code": "US",
                            "report_date": "2026-07-27",
                            "composite_score": 60,
                        },
                        {
                            "country_code": "CN",
                            "report_date": "2026-07-27",
                            "composite_score": 55,
                        },
                        {
                            "country_code": "GB",
                            "report_date": "2026-07-27",
                            "composite_score": 50,
                        },
                    ]
                )
            ),
        ]
    )

    actual = load_cached_scores(["US", "CN"], data_access=access)

    assert actual["country_code"].tolist() == ["US", "CN"]
    assert [call[0] for call in access.datasets.calls] == [
        "macro.scores.latest_all",
    ]


def test_unavailable_macro_score_is_not_substituted():
    unavailable = _result(None, DataStatus.UNAVAILABLE)
    access = _DAO([unavailable])

    assert load_cached_scores(["US"], data_access=access).empty
