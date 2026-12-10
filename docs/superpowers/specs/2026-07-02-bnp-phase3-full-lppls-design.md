# BNP Phase 3 Full LPPLS Gold Design

## Goal

Upgrade the gold bubble monitor from a deterministic LPPLS-inspired proxy to an optional full LPPLS fitting engine, while keeping the proxy as a safe fallback for environments without the optimizer or enough data.

## Scope

Phase 3 covers gold only. It will not expand MarFA coverage or change the BNP signal/backtest layer beyond consuming the same `confidence` and `regime` columns already produced by the gold monitor.

## Architecture

Add a focused LPPLS engine in `src/risk/lppls_engine.py`. It will contain pure numerical functions that are unit-testable without Streamlit or SQL:

- `lppls_curve(t, tc, m, omega, a, b, c1, c2)`
- `solve_lppls_linear_params(t, y, tc, m, omega)`
- `fit_lppls_window(prices, max_searches=64, seed=42)`
- `is_valid_lppls_fit(fit)`
- `compute_lppls_confidence(prices, window_lengths=(126, 189, 252), min_fits=3)`

Extend `src/risk/gold_lppls_monitor.py` with:

- `compute_gold_lppls_monitor(prices, window_lengths=(126, 189, 252), min_fits=3, fallback=True)`
- `get_gold_bubble_monitor(..., method="auto")`

Existing `compute_gold_bubble_monitor` remains stable as the fast proxy. Dashboard and signal layer consumers can continue reading `date`, `price`, `confidence`, `regime`, and `drawdown_from_peak`.

## LPPLS Model

Use the standard log-periodic power law structure in a linearized trigonometric form:

`log(p) = A + B * dt^m + C1 * dt^m * cos(omega * log(dt)) + C2 * dt^m * sin(omega * log(dt))`

where `dt = tc - t`.

The nonlinear parameters are `tc`, `m`, and `omega`. The linear parameters `A`, `B`, `C1`, and `C2` are solved by least squares for each nonlinear candidate.

The engine will use `scipy.optimize.differential_evolution` when SciPy is installed. If SciPy is unavailable, fit functions return invalid fit objects and the gold monitor falls back to the proxy with `method="proxy"`.

## Fit Bounds And Validity

Candidate bounds:

- `tc`: from `len(window) + 5` to `len(window) + 126` trading days.
- `m`: `0.1` to `0.9`.
- `omega`: `6.0` to `13.0`.

A fit is bubble-valid when:

- parameters are finite.
- `0.1 <= m <= 0.9`.
- `6.0 <= omega <= 13.0`.
- `B < 0`, indicating faster-than-exponential rise toward `tc`.
- residual RMSE is finite.
- `tc` is after the window end.

## Confidence Indicator

For each date, fit all requested rolling windows that have enough history. Count each valid LPPLS fit as one bubble fit.

`confidence = valid_fit_count / attempted_fit_count`

Regime thresholds remain unchanged:

- `confidence <= 0.1`: `No Bubble`
- `0.1 < confidence <= 0.7`: `Early-Stage Bubble`
- `confidence > 0.7`: `Late-Stage Bubble`

The output also includes diagnostics:

- `method`: `lppls`, `proxy`, or `lppls_partial`.
- `attempted_fits`.
- `valid_fits`.
- `latest_tc`.
- `latest_m`.
- `latest_omega`.
- `latest_rmse`.

## Dashboard

Update the Gold Bubble Monitor tab in `src/dashboard/commodity_tab.py` with a method selector:

- `Auto`
- `Full LPPLS`
- `Fast Proxy`

`Auto` tries full LPPLS and falls back to proxy when necessary. `Full LPPLS` shows a warning if fitting fails. The chart remains price plus confidence, and a diagnostics table shows fit counts and latest parameters.

## Performance Controls

Full LPPLS can be expensive. The dashboard should default to `Auto`, use conservative history/window settings, and expose a max fit-date control if needed. The implementation will compute LPPLS only over trailing history and skip windows with insufficient valid prices.

## Error Handling

- Empty or insufficient inputs return empty DataFrames.
- Missing SciPy does not break imports.
- Optimizer failures produce invalid fit results, not exceptions.
- If fewer than `min_fits` are attempted, the monitor returns proxy output when fallback is enabled.

## Testing

Add `tests/risk/test_lppls_engine.py` and extend `tests/risk/test_gold_lppls_monitor.py` to cover:

- LPPLS curve generation has correct shape and finite values.
- Linear least-squares recovers known linear parameters for fixed nonlinear parameters.
- Fit validity accepts plausible bubble fits and rejects invalid parameter signs.
- Confidence output contains required diagnostics.
- Gold LPPLS monitor falls back to proxy when LPPLS cannot produce enough fits.
- Existing `compute_gold_bubble_monitor` output schema remains stable.

Because project pytest collection currently fails before tests due missing `pytz` in shared `tests/conftest.py`, verification will include direct test-function execution plus the normal pytest command with blocker documentation.

## Non-Goals

- No MarFA expansion in this phase.
- No strategy changes to `bnp_signal_layer.py` unless needed for schema compatibility.
- No dependence on external LPPLS packages.
- No live Bloomberg calls.

## Self-Review

- The spec is limited to the approved Full LPPLS phase.
- Existing Phase 1/2 consumers remain backward compatible.
- The fallback behavior is explicit and testable.
- Model assumptions, bounds, diagnostics, and dashboard changes are defined.
