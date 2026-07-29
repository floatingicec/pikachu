import pandas as pd
import pytest
from src.data.access.parity import compare_frames


def test_parity_report_detects_value_and_coverage_drift():
    legacy_df = pd.DataFrame(
        {"USGG10YR Index": [4.0, 4.1, 4.2]},
        index=pd.to_datetime(["2026-07-26", "2026-07-27", "2026-07-28"]),
    )
    unified_df = pd.DataFrame(
        {"USGG10YR Index": [4.0, 4.5]},
        index=pd.to_datetime(["2026-07-26", "2026-07-27"]),
    )
    report = compare_frames(legacy_df, unified_df, tolerance_bps=5.0)
    assert not report.passed
    assert report.value_mismatches == 1
    assert report.coverage_delta != 0.0
