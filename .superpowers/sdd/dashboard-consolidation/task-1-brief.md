# Task 1 Brief: Scaffold `src/analytics/` & Extract Shared Utility Functions

## Objective
Scaffold the `src/analytics/` and `src/analytics/curves/` packages, implement and test `tenor_utils.py` for numerical tenor conversions, and extract `ai_tool_catalog`, `ai_committee_presets`, `build_research_run_card`, and `build_agentic_workflow_record` into `src/core/agentic_workflow.py`.

## Files to Touch
- Create: `src/analytics/__init__.py`
- Create: `src/analytics/curves/__init__.py`
- Create: `src/analytics/curves/tenor_utils.py`
- Modify: `src/core/agentic_workflow.py`
- Create / Test: `tests/analytics/test_tenor_utils.py`

## Instructions
1. Write the failing unit test `tests/analytics/test_tenor_utils.py`:
```python
import pytest
from src.analytics.curves.tenor_utils import _tenor_to_years, _tenor_sort_key


def test_tenor_to_years_standard():
    assert _tenor_to_years("1Y") == 1.0
    assert _tenor_to_years("6M") == 0.5
    assert _tenor_to_years("3M") == 0.25
    assert _tenor_to_years("2Y") == 2.0
    assert _tenor_to_years("10Y") == 10.0


def test_tenor_to_years_short_end():
    assert _tenor_to_years("O/N") == pytest.approx(1 / 365.0)
    assert _tenor_to_years("1W") == pytest.approx(7 / 365.0)


def test_tenor_sort_key():
    tenors = ["10Y", "1M", "3M", "1Y", "2Y", "O/N"]
    sorted_tenors = sorted(tenors, key=_tenor_sort_key)
    assert sorted_tenors == ["O/N", "1M", "3M", "1Y", "2Y", "10Y"]
```

2. Run pytest to verify it fails with `ModuleNotFoundError`:
```bash
pytest tests/analytics/test_tenor_utils.py -v
```

3. Create `src/analytics/__init__.py` and `src/analytics/curves/__init__.py`.

4. Implement `src/analytics/curves/tenor_utils.py`:
```python
import re

__all__ = ["_tenor_sort_key", "_tenor_to_years"]


def _tenor_sort_key(tenor: str) -> float:
    """Sort tenor labels in true chronological order using absolute year fractions."""
    return _tenor_to_years(tenor)


def _tenor_to_years(tenor: str) -> float:
    """Convert tenor label to numerical years for proportional X-axis plotting."""
    tenor = tenor.strip().upper()
    if tenor in ['O/N', 'ON', 'O/NIGHT']:
        return 1 / 365.0
    if tenor in ['T/N', 'TN']:
        return 2 / 365.0
    if tenor in ['S/N', 'SN']:
        return 3 / 365.0
    if tenor in ['1W', 'SW']:
        return 7 / 365.0

    match = re.match(r'^(\d+)\s*([A-Z]+)$', tenor)
    if match:
        val = float(match.group(1))
        unit = match.group(2)
        if unit in ['D', 'DAY', 'DAYS']:
            return val / 365.0
        if unit in ['W', 'WK', 'WEEKS']:
            return (val * 7) / 365.0
        if unit in ['M', 'MO', 'MTH', 'MONTHS']:
            return val / 12.0
        if unit in ['Y', 'YR', 'YEARS']:
            return val

    try:
        return float(tenor)
    except ValueError:
        return 999.0
```

5. In `src/core/agentic_workflow.py`, extract the tool catalog and committee presets data structures and functions:
   - `_TOOL_CATALOG`
   - `_COMMITTEE_PRESETS`
   - `ai_tool_catalog() -> list[dict[str, str]]`
   - `ai_committee_presets() -> list[dict[str, Any]]`
   - `build_research_run_card(prompt, preset_id, selected_tools, created_at=None) -> dict[str, Any]`
   - `build_agentic_workflow_record(run_card: dict[str, Any]) -> dict[str, Any]`
   (copied from `src/dashboard/ai_command_center_tab.py` lines 25-250).

6. Run pytest to verify all tests pass:
```bash
pytest tests/analytics/test_tenor_utils.py -v
```

7. Commit the changes:
```bash
git add src/analytics/ src/core/agentic_workflow.py tests/analytics/
git commit -m "feat(analytics): scaffold analytics package and extract tenor/agentic helpers"
```

8. Write your completion report to `.superpowers/sdd/dashboard-consolidation/task-1-report.md`.
