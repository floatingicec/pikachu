# Rectification Prompt — Pikachu Quant Analytics Platform

Copy the block below into a fresh agent session. It is self-contained: the receiving agent needs no prior context, though it should read the two review reports first.

---

## PROMPT (copy from here)

You are a senior engineer remediating a Python quant analytics platform. A full code review has been completed and its findings are authoritative. Your job is to **fix the defects**, not to re-audit them.

### Read first (mandatory)

- `CODE_REVIEW_2026.md` — main findings, severity-ranked
- `CODE_REVIEW_2026_SUPPLEMENT.md` — wave 2–4 findings, corrections, and my own passes

Both are at the project root. Read them completely before writing any code. Do not re-derive findings; they are verified. Section 0 of the main report lists claims that were **rejected** — do not "fix" those.

### Project root and environment truth

Root: `\\192.168.8.113\Prive\PythonN` (Windows UNC path; read/write access available).

**Use the correct interpreter.** `pika.ps1:44-56` resolves the runtime in this order, preferring a conda env:

1. `$env:PIKA_PYTHON`
2. `C:\Users\carso\anaconda3\envs\antig\python.exe` ← **the production runtime**
3. `$env:VIRTUAL_ENV`
4. `<root>\.venv312\Scripts\python.exe` ← **STALE — do not use**

| Interpreter | Python | dmc | dash | loguru |
|---|---|---|---|---|
| `antig` (production) | 3.10.20 | 2.8.0 | 4.4.0 | 0.7.3 |
| `.venv312` (stale) | 3.12.12 | 0.14.7 | 3.3.0 | **missing** |

Running the test suite under `.venv312` produces ~30 spurious collection errors. Always run:

```powershell
& "C:\Users\carso\anaconda3\envs\antig\python.exe" -m pytest ...
```

Known baseline before you start (do not be surprised, and do not report it as your regression):

- `tests/core/test_pikachu.py:41` calls `sys.exit(1)` at import, aborting collection at ~114 tests in **both** interpreters. This is defect #4 below.
- With that file ignored, collection yields **1420 tests and 32 errors** under `antig`.

### Non-negotiable standards (from `CLAUDE.md`)

- **TDD is mandatory.** Every fix needs a test that **fails before** the change and **passes after**. A test that passes both before and after is worthless — the review found several such tests (§8.1 of the supplement). For each fix, first demonstrate the failing test in your report.
- **Zero mock / synthetic data.** Fallbacks must signal `DataStatus.UNAVAILABLE`. Never fabricate a plausible number.
- **DAO-first.** All data access through `src.data.dao` / `src/data/access`. No private connections, no hand-written SQL in feature code.
- **Path portability.** `PROJECT_ROOT` + `pathlib.Path`. No `U:\`, `C:\Users\...`, or drive letters.
- **Logging:** `loguru`. Replace `logging.getLogger` in files you touch.
- **Max function length: 50 lines.** Do not add new violations; decompose functions you must modify.

### Absolute constraints — do not do these

1. **Do NOT delete `src/dashboard/`.** The branch `refactor/dashboard-consolidation-dash-standard` implies it, but `src/dashboard` is the **live** shared engine layer, imported by the Dash app at **52 sites** (39 files outside itself). `src.analytics` is the orphaned copy — referenced outside itself by only 2 test files.
2. **Do NOT "fix" verified-correct code.** Preserve:
   - `backtest/engine.py:268-296` next-bar execution and `pnl_vector.py:160` position lag (correct, includes `RollDataRequiredError`)
   - `pricing/models/mc_vanilla.py` discounting bookkeeping (`dt = T/(n_steps-1)`) — only the LSM regression universe is wrong
   - `ql_opt.py:243-245` greek scaling (`theta()/365`, `vega()/100`, `rho()/100`) — verified correct against QL 1.42.1
   - GBM log-Euler `−½σ²` drift in both `mc_price_paths.py` files
   - `ir_curves.py` day counts, calendars, `ModifiedFollowing`, forward-swap formula
   - `variance_swap.py:26,30` and `report_generator.py` raising `NotImplementedError`
   - `risk/mc_portfolio_risk.py:45,50,64` seeded `default_rng` bootstrap
   - `backtest/data.py:143-179` failing loudly with `RuntimeError`
   - Risk-layer annualization (`mean*252`, `std*sqrt(252)`) — correct across ~12 files
   - `backtest/gptbt.py` and `hsi_morning_momentum.py:429` synthetic paths — these are **disclosed demos / explicit opt-ins**, not violations
3. **Do not touch** the working tree's pre-existing 35 modified/deleted paths except as a specific fix requires. Note the tree is dirty (branch `refactor/dashboard-consolidation-dash-standard` @ `f6441fa` + 74 uncommitted changes).

### Phase 0 — Credentials (do this first; requires the human owner)

Two secrets are committed in a repo whose `origin` is the **public** `github.com/floatingicec/pikachu.git`, and both are in git history.

1. **DB password** — `src/strategies/CBBC_sql.py:76`, `src/strategies/Warrant_sql.py:63` (commented out, but present in 5 commits: `374d1c0`, `d7c9cf2`, `48307e0`, `d670608`, `66c65f2`).
2. **AI-Gateway bearer token** — one 32-hex value at 6 sites: `src/core/llm_providers.py:287,396,443,654`, `src/core/copilot_graph.py:148`, `src/dash_app/tabs/vision_quant_tab.py:136` (in 3 commits: `1b885e2`, `5cdc75a`, `d7c9cf2`).

**You cannot rotate these.** Stop and tell the owner to rotate both, then purge history with `git filter-repo`. Meanwhile, remove the literals and move them to `os.getenv`. Do not print secret values.

Also fix: `src/core/llm_profiles.py:91,107` ships `"api_key": "password1"` as the **default active profile** pointing at a third-party gateway — replace with empty and require configuration.

### Phase 1 — Stop the bleeding (small, local, highest impact)

**1. Remove every fabricated-data path.** Return `DataStatus.UNAVAILABLE` and render an explicit outage state instead. Priority order (all in the reports; the worst offenders):

- `src/dash_app/tabs/database_tab.py:136-148` — invents DB rows stamped with **today's date**, in a *provenance* tool
- `src/dash_app/tabs/portfolio_tab.py:31-38` — invented $5.28M book carrying `"price_source": "Unified DAO"`; also makes `populate_portfolios` (`:109-120`) unreachable so the fake list is permanent
- `src/dash_app/tabs/equity_tab.py:664-688,818` — terminal synthetic index tracker
- `src/dash_app/tabs/backtest_tab.py:232-254` — random equity curve + hardcoded Sharpe `'1.84'`
- `src/dash_app/tabs/cb_policy_tab.py:72-124` — invented Fed/breakeven/TIPS data attributed to *"CME FedWatch Benchmark"* with a `last_updated` date
- `src/dash_app/tabs/curve_hub_tab.py:27-39` — hardcoded SOFR curve with `bbg_ticker: "USOSFR Curncy"` as initial page content
- `src/dash_app/tabs/research_rag_tab.py:581-622` — 3 invented trades **unconditionally** priced into the "Unified DAO" blotter
- `src/dash_app/tabs/signal_radar_tab.py:82-88,149-152` — hardcoded z-scores driving displayed LONG/SHORT verdicts, plus a false footnote at `:101`
- `src/dashboard/engines/fx_carry_engine.py:27-51` — sine-wave carry for 11 pairs
- `src/pricing/fx_carry_data.py:86-94` — random-walk panel for every ticker, rebased to 100 at `:130-134`
- `src/pricing/rates/em_rates_factor_model.py:77-78,152-176` — synthetic benchmark fitted, R² reported, trade signal emitted
- `src/data/sync_freshness.py:17-18,26-37` — fabricated FOMC actuals/surveys
- The remaining ~28 sites: search both reports for "fabricated" / "synthetic".

Add a test asserting `DataStatus.UNAVAILABLE` for each fallback path you remove.

**2. Fix the look-ahead leak.** `src/data/access/providers/public_market.py:245-248,271-274` returns `df_yf.tail(30)` — the **most recent** rows — when a requested past range is empty. A 2019 request silently returns 2024 data. Return empty and signal UNAVAILABLE. This is the single most damaging defect for backtesting.

**3. Fix the OHLC fabrication.** `src/data/access/providers/bloomberg.py:246-251` sets open/high/low = close, making `high - low` exactly 0 and silently zeroing ATR/intrabar vol while passing validation. Leave them `pd.NA`. Also remove the unbounded `ffill` at `:154-155`.

**4. Make the test suite runnable.**
- `tests/core/test_pikachu.py:41` — remove the module-level `sys.exit(1)`.
- Pin `dash-mantine-components` in `requirements/` (currently **unpinned**; format only), and fix the `attributes=` kwarg at `src/dash_app/components/restart_modal.py:67` for the pinned version.
- Fix the `src.data.dao` **name collision**: `src/data/__init__.py:13` binds the `dao` *object*, but `src/data/dao/` is also a *package*, and `facade.py:202` importing it rebinds `src.data.dao` to the module — so `from src.data import dao; dao.market...` works or breaks by import order. Rename either the package or the export.
- Fix the 3 errors from that collision.

**5. Fix the injection tests that pass for the wrong reason** (supplement §8.1). `src/risk/rv_analyzer.py:145` and `:274` interpolate `'{pair}'` / `'{ccy}'` into SQL via f-string, with **no whitelist**, while `tests/strategies/test_rates_curve_rv.py:575-597` asserts safety and its comments claim parameterization. The assertions pass only because `except Exception: return {}` swallows the error. Add real whitelists (as `spread_name` already has at `:257-265`), and rewrite those tests to assert **rejection before SQL** — they must fail against the current code.

### Phase 2 — Numerical and financial correctness (verified by probe)

Each of these was measured; add a test that pins the corrected value.

| Fix | Location | Measured error |
|---|---|---|
| Add the in-the-money LSM regression filter | `src/pricing/models/mc_vanilla.py:34-38` | American put −5.6% (−15.5 se) vs binomial |
| Use the discounted annuity for DV01/NPV, not `maturity_years` | `src/pricing/swap_pricer.py:149-150` | +23.3% (10Y) / **+73.5%** (30Y) |
| Remove the percent/decimal guessing heuristic; pick one convention | `swap_pricer.py:38,55,104,117,123,146`; `swaption_pricer.py:153-154`; `inflation_engine.py:167-169`; `bond_rv.py:18-19` | `0.15` → 15%; `-0.50` → −50% |
| Reconcile the ASW call sites (same engine, different units) | `bond_rv.py:18-19` vs `dash_app/tabs/rates_tab.py:647` and `dashboard/rates_tab.py:142` | 10 bps vs **1000 bps** |
| Correct the CFETS basket weights (must sum to 1.0) | `src/pricing/bfix_engine.py:17-40` | sum = **0.7483** → 25.2% understatement |
| Fix bps/price unit mixing when summing factors | `bfix_engine.py:340-346` | basket term ~10⁴ too small, inert |
| Tobin's Q off by exactly +1 | `src/pricing/ai_profitability_model.py:110` | +1.0000 |
| Correct Sharpe to `mean(excess)/std(excess)*√252` and thread `risk_free_rate` | `src/backtest/metrics.py:87,95,98-100`; `engine.py:480-485,622-627` | up to +0.64 on trending strategies; rf silently 0 |
| Fix `sortino = sharpe` and the wrong annualization; stop `abs()`-ing VaR | `src/backtest/event_study_engine.py:504-505,530-531` | Sortino is a literal copy; loss sign erased |
| `demark.py:86,98` bounds-check order → `IndexError`; `:151-152` is **unsatisfiable** so the indicator can never fire | `src/pricing/demark.py` | crash; permanently all-zero |
| Add `import math` (missing → silent flat 10% vol) | `src/pricing/ql_opt.py:480-481` | Vanna-Volga uses flat smile |
| Bind `bdp` (only assigned in the `except` branch → `NameError`) | `src/pricing/variance_swap.py:7,11` | function can never return |
| Return an explicit unavailable status instead of `VaR_99: 0.0` on 4 failure paths | `src/risk/nonlinear_stress_engine.py:438,447,451,468` | **VaR = 0 reads as "no risk"** |
| Source ADV from the DAO; stop sizing off `MOCK_ADV` | `src/risk/cta_momentum_engine.py:32-34,197-204` | "% of ADV" is fabricated |
| Repair the SG-2030 holiday block (**64 consecutive weekdays**), and make `_add_business_days`/`_last_business_day_of_month` honour `HOLIDAYS_BY_REGION` | `src/strategies/turn_detector.py:428-449,491-512` | all of Q1 2030 wrong |
| Fix undefined names / removed APIs | `strategies/macro_runner.py:114,246,264`; `backtest_adapters.py:58-64`; `CBBC_sql.py:113`; `Warrant_sql.py:93`; `CBBC_plt1.py:53`; `Warrant_sql.py:76` (`DataFrame.append`); `CBBC.py:36` (`np.float`) | `NameError` / removed in pandas 2 & numpy 1.24 |
| Add `.shift(1)` to the rolling z-scores | `vol_risk_premium.py:16`, `positioning_exhaustion.py:11`, `fx_skew_reversion.py:10`, `cross_fx_vecm.py:19`, `vol_implementations/vol_regime.py:31`, `implementations/mtf_momentum.py:67,74`, `implementations/zscore.py:21-22`, `risk/positioning_engine.py:562-566`, `risk/vol_analyzer.py:652-653,677`, `risk/rv_analyzer.py:140-143,284-290` | self-referential z-scores |
| Canonicalize PCA eigenvector sign per rolling window | `src/strategies/global_rates_pca.py:59-70` | PC1/PC2 sign flips with no market change |

### Phase 3 — Security hardening (LLM/Copilot layer)

- `src/dash_app/components/copilot_widget.py:182` — remove `dangerously_allow_html=True` (stored XSS).
- `src/core/llm_providers.py:761-787` — **disable** text-parsed tool calls (`extract_text_tool_calls`), or gate them behind an explicit allowlist and schema validation. This is an injection→execution chain.
- `src/core/llm_tools.py:497-522` — never report success unconditionally; propagate failure.
- `src/core/llm_tools.py:73-83` — stop echoing raw exception text into model context and the chat pane (it can carry the DB password via `config.py:48`).
- `src/core/copilot_graph.py:184-187` — the client-controlled `system` role suppresses `COPILOT_SYSTEM_PROMPT`; enforce it server-side.
- `src/core/llm_providers.py:377-378` — stop silently rerouting API keys to `http://nas-cy:8045/v1` over plain HTTP.
- `src/dash_app/components/copilot_widget.py:538-541` — `"//evil.com"` passes the open-redirect check.
- `src/vision_quant/__init__.py:11-15` — scope the `verify=False` monkeypatch (currently process-wide TLS disable on import).

### Phase 4 — Structural (only after Phases 0–3)

- Reconcile the **8 drifted** engine files between `src/analytics/engines` and `src/dashboard/engines` (23 identical, 8 differ: `bond_pricing_engine`, `idea_engine`, `option_pricing_engine`, `quantlib_dash_engine`, `rates_rv_engine`, `rates_rv_scanner_engine`, `trade_idea_funnel_engine`, `__init__`). Decide one canonical tree; if you delete `src/analytics`, update the 2 test referencers first. The drift is **already producing different numbers** — the ASW 100× case is a direct consequence.
- Add `.gitmodules` for the `src/models/kronos` submodule (`git ls-files -s` shows a gitlink, but no `.gitmodules` exists, so a fresh clone cannot build it).
- Replace `tests/conftest.py:33`'s autouse fixture — it fabricates **unseeded** random-walk Bloomberg data for every test, so the suite cannot detect data-layer regressions. Use deterministic fixtures plus real outage assertions.
- Fix the vacuous tests: `tests/core/test_all_imports.py:24` (no assertion), `tests/dashboard/test_backtest_tab_remediation.py:17` (`assert True`), `tests/rag/test_dao_pricer.py:58` (tautological — derives "expected" from actual).
- Replace hardcoded paths (`U:\PythonN`, `C:\Users\carso\anaconda3\...`) with `PROJECT_ROOT`; fix `core/cfg_base.py:13-15` (the `.env` search resolves to `src/.env`, not the root).
- Create one `pyproject.toml` with pinned dependencies; delete the conda-list dumps in `requirements/`.

### Definition of done

1. Every finding you claim to fix has a test that **failed before** and **passes after**, demonstrated in your report.
2. `pytest` (under the `antig` interpreter) collects cleanly with **0 collection errors** and your new tests pass.
3. No new `np.random` market data, no new hardcoded paths, no new `logging.getLogger`, no new function over 50 lines.
4. Both review reports updated with a remediation log: finding → status → test name → evidence.

### Rules of engagement

- Work in **small, reviewable commits**, one finding per commit where practical.
- **Do not** re-audit or re-report the findings — they are verified. If you believe a finding is wrong, say so once with evidence and move on; do not silently skip it.
- **Do not** report a claim you cannot substantiate with a quoted line or a passing/failing test.
- If a fix requires rotating a secret or a judgement call about product behaviour, **stop and ask**.

## PROMPT (copy to here)
