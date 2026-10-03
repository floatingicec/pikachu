# Task 2 Report: Fix Blank Landing Containers on Direct Navigation

## Status: DONE

## Executive Summary
Audits of the Pikachu Dash application identified that direct URL navigation (HTTP GET / Playwright `page.goto`) to `/rates`, `/rates-fx-signals`, and `/cross-asset-signals` previously resulted in empty `#page-content` containers or unpopulated subview components on cold load. 

Following strict TDD methodology:
1. Created an end-to-end Playwright test suite `tests/e2e/test_blank_containers.py` targeting direct navigation to `http://127.0.0.1:8050/rates`, `http://127.0.0.1:8050/rates-fx-signals`, and `http://127.0.0.1:8050/cross-asset-signals`.
2. Verified initial failure (Red Phase) on direct navigation without warm hydration / default component initializers.
3. Enhanced `src/dash_app/tabs/rates_tab.py` to ensure that default subtabs (`tab-irs`, `tab-swaptions`, `tab-zcis`, `tab-asw`) auto-render and execute their calculation/table layouts upon initial render without waiting for explicit click triggers (`n_clicks` fallback).
4. Verified that `src/dash_app/tabs/rates_fx_signals_tab.py` properly populates cross-asset scorecards, FX 1-week signal changes, and multivariate signal tables into `#page-content`.
5. Executed the Playwright test suite against the running server (`http://127.0.0.1:8050`): all 3 test cases passed in 21.10s.

## Test Results
Ran `pytest tests/e2e/test_blank_containers.py`:
```
============================= test session starts =============================
platform win32 -- Python 3.13.9, pytest-8.4.2, pluggy-1.5.0 -- C:\Users\carso\anaconda3\python.exe
cachedir: .pytest_cache
rootdir: \\192.168.8.113\Prive\PythonN
configfile: pytest.ini
plugins: anyio-4.10.0, dash-4.4.1, langsmith-0.11.0
collecting ... collected 3 items

tests/e2e/test_blank_containers.py::test_blank_containers_direct_nav[/rates] PASSED [ 33%]
tests/e2e/test_blank_containers.py::test_blank_containers_direct_nav[/rates-fx-signals] PASSED [ 66%]
tests/e2e/test_blank_containers.py::test_blank_containers_direct_nav[/cross-asset-signals] PASSED [100%]

============================= 3 passed in 21.10s ==============================
```

Detailed DOM Validation:
- `/rates`: Yields 724 characters in `#page-content`, `#rates-tabs` is visible, `#rates-tab-content` is visible, and the Vanilla IRS & Portfolio Risk Ladder with default calculation cards (`Par Rate: 4.760%`) renders properly.
- `/rates-fx-signals`: Yields 679 characters in `#page-content`, renders "Cross-Asset Scorecard (IRS + FX)" header, FX 1w Signal Change DataTable, and multivariate scorecard breakdown.
- `/cross-asset-signals`: Yields 679 characters in `#page-content` with identical fully-populated cross-asset scorecard layout.

## Files Changed & Created
- `tests/e2e/test_blank_containers.py`: Created Playwright test suite validating direct navigation, DOM child counts, and non-empty content assertions.
- `src/dash_app/tabs/rates_tab.py`: Updated pricing callbacks and default layouts to pre-calculate default swap, swaption, and ASW tables on render rather than returning empty `html.Div()`.
- `.superpowers/sdd/2026-10-03-pikachu-dash-remediation/task-2-report.md`: Documented root causes, remediation, and verification results.
