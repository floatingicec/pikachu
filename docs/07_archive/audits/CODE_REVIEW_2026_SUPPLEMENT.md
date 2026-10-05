# Pikachu — Code Review, Wave 2 Supplement

Companion to [CODE_REVIEW_2026.md](CODE_REVIEW_2026.md). Wave 1 covered the highest-risk paths and left ~half of Tier A unread (subagent fan-out was blocked at depth 2, so each team worked single-threaded). Wave 2 closes those gaps: the remainder of `src/pricing`, `src/risk`, `src/backtest`, `src/strategies`, the previously **unassessed** `src/core` security surface, and the ~40 remaining UI tabs.

**Status: no repo file was modified by this review.** Only `CODE_REVIEW_2026.md` and this supplement were created.

---

## 1. Corrections to wave 1

Two wave-1 statements were wrong or overstated. Both are corrected here, and the affected priorities changed.

### C1. "The test suite cannot run" — partly an environment artifact

Wave 1 measured the suite with `.venv312`. **That is not the project interpreter.** `pika.ps1:44-56` (`Get-PythonInterpreter`) resolves in this order:

1. `$env:PIKA_PYTHON`
2. `C:\Users\carso\anaconda3\envs\antig\python.exe` ← **preferred**
3. `$env:VIRTUAL_ENV`
4. `$ProjectRoot\.venv312\Scripts\python.exe` ← what wave 1 used
5. `python` on PATH

| Interpreter | Python | dmc | dash | loguru |
|---|---|---|---|---|
| **`antig` (production)** | 3.10.20 | **2.8.0** | 4.4.0 | 0.7.3 |
| `.venv_rag` | 3.12.12 | 2.8.0 | — | — |
| `.venv312` (what wave 1 used) | 3.12.12 | **0.14.7** | 3.3.0 | **absent** |

The `attributes=` kwarg at `restart_modal.py:67` is valid in dmc ≥1.x and invalid in 0.14.7, so the ~30 `dash_mantine_components` collection errors were **specific to the stale venv**. Under the production interpreter the app layout builds fine.

**What survives, corrected:**
- **The `sys.exit(1)` defect is real in BOTH interpreters.** `tests/core/test_pikachu.py:41` calls `sys.exit(1)` at module import when its dashboard import fails, aborting the entire pytest session. Measured: naive run stops at **113 tests** (`.venv312`) / **114 tests** (`antig`). A plain `pytest` invocation cannot complete in either environment.
- With that file excluded, the production interpreter collects **1420 tests and 32 collection errors** (wave 1 measured 41 under the stale venv).
- **The genuine defect is environment divergence itself:** `requirements/` pins `dash==3.3.0` but pins **no `dash-mantine-components` at all**, and there is no `pyproject.toml`. Two venvs on the same machine disagree on dmc by a major version. The same source is simultaneously valid and invalid depending on which interpreter runs it.
- Severity of "app cannot start" is **downgraded**: not a production defect. Severity of "unpinned/divergent environment" is **upgraded** to a genuine reproducibility defect.

### C2. "The Sharpe convention inflates Sharpe" — direction was wrong (wave-1 fix, restated)

Still worth flagging because it was asserted twice: the CAGR-based Sharpe **understates** in choppy markets (high-vol: −0.174) and **overstates trending** strategies (strong trend: +0.644, ~22%). It is a convention/comparability error, not a uniform inflation.

---

## 2. New CRITICAL findings

### 2.1 A SECOND committed credential — one token, six sites

A single 32-hex-character Cloudflare AI Gateway bearer token appears in six places, all verified to be the **same value**:

```
src/core/llm_providers.py:287, :396, :443, :654
src/core/copilot_graph.py:148
src/dash_app/tabs/vision_quant_tab.py:136
```

Presence in git history confirmed (`1b885e2`, `5cdc75a`, `d7c9cf2`) on a repo whose `origin` is the **public** `github.com/floatingicec/pikachu.git`.

**Both credentials require rotation:**
1. the database password in `CBBC_sql.py:76` / `Warrant_sql.py:63` (5 commits of history), and
2. this AI Gateway token (3 files, 6 occurrences, 3 commits).

Related: `vision_quant_tab.py:131` falls back to `os.getenv("OPENAI_API_KEY", "dummy-key")` — a silent placeholder rather than a failure.

### 2.2 A hardcoded market-data family replicated across modules, labelled "Live"

The same USD "institutional baseline" rate levels appear independently in three modules, two of which return them with `"status": "Live"`:

- `swap_pricer.py:127-130,160` — `base_rate = {"USD": 0.04, ...}.get(currency, 0.03)`
- `rates/live_curve_loader.py:86-97,219-230` — `# Institutional baseline curves for secondary fallback`
- `inflation_engine.py:96-98,186` — hardcoded nominal/breakeven curves

`live_curve_loader.py:218-230` is worse than a plain fallback — it **blends** synthetic anchors into a partially-live curve by shifting the defaults to match the one real point, so the result is indistinguishable from a real curve. Compounding it, `:189-192` silently **discards genuine sub-1.0 quotes** (`USOSFR`/`USSW` `val < 1.0`), so real 2020-21 zero-rate USD prints are replaced by 4-5% synthetic ones.

The same class additionally appears in `ql_opt.py:186-200` (hardcoded ATM/RR/BF vol table), `swaption_pricer.py:11-20,87,132` (default vol grid used even for *interpolated* points when a live cube is loaded), `butterfly_engine.py:61-63,122-125`, `inr_liquidity_engine.py:30-32,42-49`, `precious_metals.py:49-51` (`Gold_Fair_Value` from unfitted constants), `options_scanner.py:99-127`, `rolldown_matrix.py:122-130` (default vol published in a column named "Realized Vol (bps)").

### 2.3 American option pricing understates value by ~5.6%

`src/pricing/models/mc_vanilla.py:34-38` performs the Longstaff-Schwartz regression over **all** paths, with no in-the-money filter:

```python
X = np.column_stack([np.ones(n_paths), S, S**2])
coeffs = np.linalg.lstsq(X, Y, rcond=None)[0]
```

Verified by reading. The consequence was measured by the pricing team: **MC American put = 5.7464 vs CRR binomial 6.0902 → −0.3436 (−15.5 standard errors, −5.6%)**; adding the standard ITM filter recovered it to −0.85 se. The continuation function is nonsensical where it matters (S 125-150 → −3.02, true value 0).

Note the discount bookkeeping (`dt = T/(n_steps-1)`, `:28/:33/:39/:41`) is **correct** — the sole defect is the regression universe.

The same missing-filter bug was already flagged in `mc_options_pricer.py:1034-1045` (wave 1), so it is a recurring implementation gap.

### 2.4 `calculate_TD_indicator` can never fire; `td_cd` crashes

`demark.py:151-152`:
```python
buy_setup  = (up_cum == 9) & (close < close_prev4)
sell_setup = (dn_cum == 9) & (close > close_prev4)
```
9 consecutive higher closes imply `close[i] > close[i-4]` **by transitivity**, so the second conjunct is unsatisfiable; symmetric for sell. Both branches are dead. The function returns an all-zero indicator that consumers read as "no events". Confirmed by reading — the logic is conclusive.

`demark.py:86` and `:98` evaluate `cd_high[i]` **before** the bounds check:
```python
while not cd_high[i] and i < len(close_np):
```
Probe confirmed: a 50-bar series raises `IndexError: index 50 is out of bounds for axis 0 with size 50`. It fails on exactly the sustained-trend data TD Countdown targets.

### 2.5 `variance_swap.compute_fair_var_strike` can never return

`variance_swap.py:4-11` — `bdp` is bound **only** inside the `except ImportError` branch, so when the import succeeds (the normal case) line 11 raises `NameError`. Confirmed by reading; unambiguous. Callers include both `vol_lab_tab.py` copies.

Credit: `:26` and `:30` raise `NotImplementedError` rather than fabricating — the correct pattern, and the same dead-binding bug recurs in `option_strategy_builder.py:7-10`.

### 2.6 Vanna-Volga barrier pricing silently uses flat 10% vol

`ql_opt.py:480-481` call `math.exp`, but an AST check confirms **`math` is never imported**:

```
imports: ['QuantLib','__future__','datetime','logging','numpy','pandas','scipy','src','typing']
math imported? False
math.* used at lines: [480, 481]
```

The resulting `NameError` is swallowed by a broad `except` that substitutes `v_atm = v_25c = v_25p = 0.10` (`:483-485`). Every VV barrier price built from a real surface silently uses a **flat 10% vol and flat smile**.

### 2.7 The test suite globally fabricates data (autouse), unseeded

`tests/conftest.py:33` is `@pytest.fixture(autouse=True)`; `fake_bbg_fetch` (`:53-70`) fabricates random-walk Bloomberg prices for **every test**:

```python
val = 100.0 + float(np.random.randn() * 0.5)   # UNSEEDED
```

`np.random.randn()` without a seed makes tests nondeterministic, and the fabrication means the suite **cannot detect data-layer regressions by construction** — green builds prove nothing about ingestion. `conftest.py:23` also monkeypatches `sqlalchemy.create_engine` process-wide, mirroring the production monkeypatch already flagged.

---

## 3. New HIGH findings

| Finding | Location | Verified impact |
|---|---|---|
| **Swap DV01/NPV use `maturity_years` instead of the discounted annuity** | `swap_pricer.py:149-150` | Probe: 10Y@4% **+23.3%**, 30Y@4% **+73.5%** overstated. NPV on 100mm 30Y par 4% vs 4.5%: code −15.00mm vs true −8.65mm |
| **Percent/decimal guessing heuristic → 100× errors** | `swap_pricer.py:38,55,104,117,123,146`; `swaption_pricer.py:153-154`; `inflation_engine.py:167-169`; `bond_rv.py:18-19` | Probe: `0.15` → **15.000%**; `-0.50` → **-50.000%**; `0.05` → **5.000%**. Two different thresholds for the same convention |
| **ASW: two call sites disagree by 100×** | `bond_rv.py:18-19` vs `dash_app/tabs/rates_tab.py:647` and `dashboard/rates_tab.py:142` | Verified by grep: the Dash path passes decimals, the Streamlit path passes raw percent → **10 bps vs 1000 bps for the same input** |
| **Tobin's Q double-counts exactly +1.0** | `ai_profitability_model.py:110` | Probe: difference **exactly +1.0000**; at ROIC == r the code reports Q = 2.0 where economic Q must be 1.0; contradicts the file's own `Psi = (Q−1)/s` |
| **CFETS basket weights sum to 0.7483** | `bfix_engine.py:17-40,241-253` | Probe: `sum = 0.7483` over 22 currencies → uniform +1% yields **7483 bps instead of 10000**, a **25.2% understatement** on every basket prediction |
| **`compute_cfets_parity` sums bps with price units** | `bfix_engine.py:340-346` | `market_bps` has `×10000`, `basket_bps` does not → the basket factor is ~10⁴ too small and **effectively inert** |
| **`ql_rates.fetch_curve` can never parse a curve** | `ql_rates.py:40-59,190-218` | `_fetch_bulkref` ignores its `field` param and fabricates a one-row frame; `row['Tenor']` raises `KeyError`, swallowed into `_load_static_fallback`. No live curve ever loads on this path |
| **Floating-rate bond ignores `issue_date`** | `ql_rates.py:127-148,162` | Seasoned bonds rebuild the schedule from today+2 (`ql.Unadjusted`, weekends) → every cash flow and accrual wrong; `spreads=[spread]` raw while fixings are `/100` |
| **CTD implied repo omits delivery-date accrued** | `bond_rv.py:63-69` | Probe: −92.86% vs correct −88.45% → **understated by ~440 bps annualized**; skews CTD selection |
| **Merton jump variance scaled by n²** | `mc_price_paths.py:128-134` | Sum of n jumps is N(n·μ, √n·σ); `× n_jumps` gives σ = n·σ → variance ∝ n². Negligible at λ=1, wrong for λ≥5 |
| **Gram-Charlier PDF does not preserve the forward** | `mc_forecast.py:138-152` | Probe (F=105.1271): E[S_T] = 105.822 (**+0.66%**), 104.524 (**−0.57%**), 104.832 (−0.28%) vs −0.002% Gaussian → invisible 0.3-0.7% bias in any risk-neutral valuation |
| **`fx_carry_model` accepts a rank-deficient fit reporting R² = 1.0** | `fx_carry_model.py:87-104` | 24 features + constant = 25 params; guard is only `len < 24`. Probe: n=24 → R² = **1.0** |
| **`futures_curve` `bfill`/`ffill` + mislabelled convenience yield** | `futures_curve.py:53,112`; also `c_vari.py:419-422` | `ffill` presents stale prices as today's curve; `c_vari.feat` **`bfill`s the raw series in place**, filling historical gaps with *future* prices |
| **`inflation_engine`/`commodity_spreads`: full-sample normalization (look-ahead)** | `inflation_engine.py:118`; `precious_metals.py:63-65`; `commodity_spreads.py:69-77` | Z-scores computed on the **entire** frame; `MA_50` with `min_periods=20` is a 21-point mean mislabelled MA_50 |
| **`equity_index_tracker` breadth divergence uses a 2-observation "MA"** | `equity_index_tracker.py:277-282,310-311` | Probe: row-1 200d-MA == mean(rows 0..1) → True. Divergence flags are driven by the first two rows |
| **`rolldown_matrix` clamps the rolled tenor, inventing rolldowns** | `rolldown_matrix.py:141-143` | Probe: horizon=1Y/tenor=1Y and horizon=2Y/tenor=1Y both give **−45.0 bps** (clamped to 3M); horizon=2Y/tenor=2Y gives **−111.0** where none exists |
| **`stats_forecast_engine` fabricates a time axis and false provenance** | `stats_forecast_engine.py:63,73-75,197-241` | `pd.date_range(...)` invents dates for real prices; `price_col = numeric_cols[0]` may be volume; ±2%/±4% shown as 80%/95% bands; result always claims `"engine": "Nixtla StatsForecast"` even when the fallback produced it |
| **`option_strategy_builder` hardcodes spot=100 and unbuildable strategies** | `option_strategy_builder.py:111,121,130-131,153-154` | Probe: every shipped UBS preset returns breakevens `[95.0, 105.0]` — a USDKRW call (K=1495.73) shows 95/105. "Dual Digital"/"DNT"/"Custom" return `[]` |
| **`bond_rv` silent zero Z-spread; YTM−swap proxy labelled ASW** | `bond_rv.py:42-50,23,61-62` | A failed solver returns exactly **0 bps** (looks like fair value); defaulted `cf=0.9`/`price=futures_price` |

**UI wave-2 (24 additional confirmed fabricated-data render paths).** The single most severe cluster: fabricated numbers **attributed to named real sources**:
- `home_tab.py:134-146` — landing page invents SPX/US10Y/USDJPY/Gold/WTI spots and OVERWEIGHT/UNDERWEIGHT signals; `:54-57` hardcodes "12 strategies / 8 positions / Reflation"
- `portfolio_tab.py:31-38` — invented `$5.28M` book carrying `"price_source": "Unified DAO"`; the dropdown is seeded from it and `populate_portfolios` (`:109-120`) is **unreachable**, making the fake list permanent
- `cb_policy_tab.py:72-124` — Fed/breakeven/TIPS/yields attributed to `"Institutional Consensus / CME FedWatch Benchmark"` with `last_updated: "2026-09-28"`
- `curve_hub_tab.py:27-39` — hardcoded SOFR curve with `bbg_ticker: "USOSFR Curncy"` and `"Source": "SOFR Benchmark Reference"`, and it is the *initial page content*
- `research_rag_tab.py:581-622` — three invented trades **unconditionally** merged into the "Unified DAO Quantitative Trade Blotter" and priced
- `trade_idea_funnel_tab.py:186-193` — fake z-scores as candidate evidence; `:93-99` fabricated audit rows stamped `datetime.now()` so stale fabrications look fresh
- `fx_carry_engine.py:27-51` — sine-wave carry for 11 pairs stamped with today's date
- `vol_lab_tab.py:213-253` — hardcoded "30-Day Rolling" correlation matrix; the real imported engine functions are never called
- `seasonality_tab.py:20-47`, `cta_analysis_tab.py:9-18`, `macro_alert_tab.py:22-43`, `trade_scanner_tab.py:91-99`, `trade_expression_tab.py:78-85`, `korea_flows_tab.py:423-432` (`[150,-80,220,45,-110] * 6`), `pikachu_pretrade_tabs.py:177-192`, `bfix_tab.py:178-204` (22 invented fixings), `macro_surprise_tab.py:21-28`, `fxvol_tab.py:481-483,549-556` (synthetic "Spot History" + hardcoded QQQ snapshot), `obsidian_tab.py:18-24` (manifest names four files that **do not exist**), `tagents_tab.py:37-114` (NVDA numbers returned for any ticker), `variable_workshop_tab.py:395,404` (every ticker → price 100.00), `ai_command_center_tab.py:20-77,87,403` (8 fake "validated" hypotheses; module-level singleton shared across browser sessions)

**UI correctness (HIGH, non-fabrication):**
- `xva_tab.py:191-200` — invented `maturity_days: 90` and `counterparty_rating: "AA- to A-"` feed real SA-CCR PFE/EAD/Basel III capital charges
- `data_ingestion_tab.py:530-548` — a degraded fallback refresh is displayed **green as SUCCESS** with the provider error scrubbed
- `system_logs_tab.py:16-22` — `register_log_callbacks` is **never called** (verified: repo-wide grep finds only the definition) → the `/logs` pane is permanently blank
- `curve_monitor_tab.py:111-113,346-364` — "Select all visible" stages **every** row, ignoring pagination/filters
- `home_tab.py:139-140,156-169` — rate rows render yield *changes in pp* under a `"1D Chg (%)"` column (100× mis-scale); `"Implied Vol"` silently means VIX, MOVE, or realised vol depending on the row
- `modelling_tab.py:1131-1132` — x-axis clipped at 5.0% while the slider allows 8.0%, so the "live star marker" the UI promises vanishes
- `bond_issuance_tab.py:81-83` — a raw Python traceback is rendered into the page
- `vol_lab_tab.py:137-200` — hardcoded `val_date = 2026-07-22` with `rf_rate = 1/T·log(...)`; once the hardcoded expiries pass, **T ≤ 0 and it divides by zero**

**Callback ID audit (wave 2, evidence-backed):** Dash 3.3.0 enforces duplicate outputs **client-side only**, so duplicates do not crash. Genuine duplicate `Output` targets confirmed: `monitor-fetch-status.children` written by **four** callbacks (`curve_monitor_tab.py:369,391,419,499`), three of which fire on one "Refresh Preloaded Curves" click; plus `monitor-datatable.selected_rows` (`:204` vs `:347`) and `uni-mgr-select.options/.value`. **Zero dangling callback targets** were found in the wave-2 scope — a clean result. `app.py:26` sets `suppress_callback_exceptions=True`, which makes all of these degrade silently.

---

## 4. Wave-2 verified-correct (do not "fix" these)

- `ql_opt.py:243-245` greek scaling is **correct** — probe on QL 1.42.1: `theta()` = −6.414028 is the *annual* theta; the code's `/365` = −0.017573 matches the true 1-day finite difference (−0.017581) to 0.05%. `vega()/100` and `rho()/100` are the right per-1% conventions.
- `models/mc_vanilla.py:20-41` discount bookkeeping is exact (`dt = T/(n_steps-1)`, n_steps−1 discounts).
- GBM log-Euler with the −½σ² Itô correction in both `mc_price_paths.py` files and `models/mc_price_paths.py`.
- `mc_fx_forward.py:58-68,145-151,231` risk-neutral log-normal draws (E[S_T] = F).
- `mc_forecast.py:99,113` genuine seeded Monte Carlo — legitimate simulation, not fabrication.
- `models/mc_exotics.py:10-22` barrier/digital payoffs and `std/√n` standard error.
- `commodity_spreads.py:55-59` soybean crush `SM1*2.2 + BO1*11 − S1` is the standard board crush in cents.
- `futures_curve.py:86-92` ACT/365 annualisation and the roll-yield sign.
- `options_scanner.py:163-170` FX base/quote carry convention correct for both XXXUSD and USDXXX.
- `swaption_pricer.py:158-167` Bachelier d and payer/receiver formulas; vega per 100bp.
- `inflation_engine.py:171-176` ZCIS NPV and DV01 are the standard formulas.
- `variance_swap.py:26,30` raise `NotImplementedError` rather than fabricating — exemplary.
- `demark.py:184-211` `td_setup` correctly fills with NaN and caps at ±9.
- `live_curve_loader.py:21-25,112-135` linear yield interpolation with flat extrapolation does not by itself create negative forwards.
- Good UI patterns worth preserving: `macro_surprise_tab.py:103-129` (status-aware empty state), `macro_monitor_tab.py:486-495` (refuses to substitute an FCI series), `llm_tab.py:242-299` and `variable_workshop_tab.py:357-392` (governed outage warnings), `data_ingestion_tab.py:521-528` (sanitises exception text).

---

## 5. Revised priority

**Immediate (unchanged, now two credentials):**
1. **Rotate BOTH credentials** — the DB password (`CBBC_sql.py:76`, `Warrant_sql.py:63`; 5 commits) and the AI Gateway token (6 sites; 3 commits) — then purge history with `git filter-repo`. Public remote.

**Critical, material mispricing (verified numerically):**
2. `models/mc_vanilla.py:34-38` — add the ITM regression filter (−5.6% on American puts).
3. `swap_pricer.py:149-150` — annuity instead of maturity (+73.5% DV01 at 30Y).
4. Remove the percent/decimal heuristics and reconcile the ASW call sites (100× error).
5. `bfix_engine.py:17-40` — correct basket weights (25% understatement) and fix the bps/price unit mismatch.
6. `ai_profitability_model.py:110` — Tobin's Q (+1.0).
7. `demark.py:86/98` (crash) and `:151-152` (dead indicator); `variance_swap.py:11` (NameError); `ql_opt.py:480` (missing `math` import).

**Stop the fabrication:**
8. Delete the hardcoded market-data family (three modules assert `"Live"`) and make every fallback return `DataStatus.UNAVAILABLE`.
9. Remove the 24 wave-2 UI fabrication sites; prioritise those attributed to named real sources (`portfolio_tab` `"price_source": "Unified DAO"`, `cb_policy_tab` CME FedWatch, `curve_hub_tab` SOFR/BBG ticker, `research_rag_tab` "Unified DAO" blotter).
10. Replace `tests/conftest.py`'s autouse synthetic fixture with deterministic hand-authored fixtures and real outage assertions.

**Then structural:** the `src.data.dao` collision, the drifted engine copies (now proven to produce different numbers — see the ASW 100× case), the unpinned environment, and CI gates.

---

## 6. Coverage after wave 2

**Now reviewed:** all of `src/pricing` (including `models/` and `rates/`), `src/data` (access, providers, storage, quality, korea_flows), the previously-covered `src/risk` and `src/backtest` files, `src/dash_app` layout/router/app plus ~45 of 54 tabs, `src/rag`, `src/analytics`, `src/vision_quant`, `src/ai_quant_lab`, `tests/`, repo hygiene and duplication.

**Closed since wave 1:** the `src/pricing` remainder, the ~40 remaining UI tabs, and the previously **unassessed** `src/core` LLM/OAuth/Gmail surface (which immediately yielded the second hardcoded credential).

**Closed in wave 3:** the whole of `src/core` (all 30 files — the previously unassessed security surface) and ~19 of the `src/strategies` files. See §7.

**Still outstanding:** the `src/risk` remainder and `src/backtest` remainder — one wave-2 team was still running when this was written. I covered the highest-signal parts of both myself (§7.2 and §7.5) but those scopes are not yet fully read. Vendored Kronos (a third-party submodule) remains out of scope by design.

**Method note.** Wave-2 teams had full shell access and verified claims numerically with probe scripts (temporary files only). The orchestrator independently re-derived the CFETS weight sum (0.7483), the Tobin's Q discrepancy (+1.0000), the swap DV01 overstatement (+23.3%/+73.5%), the `td_cd` IndexError, the missing `math` import, the ASW call-site divergence, the credential reuse, and the autouse synthetic fixture. Where a probe was mis-typed (a list passed to a DataFrame-expecting function), the conclusion was re-derived by reading rather than reported from the faulty probe.

---

## 7. Wave 3 — the security surface, strategies, and my own risk/backtest pass

Wave 3 closed the two largest remaining gaps: the entire `src/core` security surface (previously **unassessed**), ~19 `src/strategies` files, plus my own targeted pass over `src/risk` and `src/backtest`. Every headline item below was re-verified by me against the cited line.

### 7.1 CRITICAL — the LLM/Copilot layer has no authorization boundary

**A shipped default profile carries a hardcoded API key to a third party.** `src/core/llm_profiles.py:90-91, 99, 106-107`:

```python
"base_url": "https://model2.rosematcha.cc/antigravity/v1",
"api_key": "password1",
...
"is_default": True,
```

Two presets use the literal key `password1` against an external gateway, and one is the **active default**. Every other preset correctly uses `""` or `"ollama"`. A fresh install therefore routes every prompt — and any injected market/RAG context — to `model2.rosematcha.cc` on a shared, publicly-visible key. Profiles (including keys) are then persisted in plaintext to `config/llm_profiles.json` (`:262-263`) and `config/.active_llm_profile.json` (`:309-312`, with `except Exception: pass` at `:313-314`).

**Tool calls are parsed out of free model text.** `src/core/llm_providers.py:761-787` (`extract_text_tool_calls`) regex-matches tool-call blocks in the model's raw output and `json.loads`-es them into executable `ToolCall` objects. Per the team it is wired for non-native providers (`no_native = {"minimax","ollama","custom"}`, `:408`) via `llm_agent.py:144-146` and `agent_graph.py:52-54`. This forms a real **injection → execution** chain: untrusted content (news, RAG PDF text, DB rows) is placed in the prompt (`hybrid_rag.py:165`, `llm_agent.py:350-351`); if it contains a tool-call block the model may echo it, and the echo executes.

**The bound tool set includes unauthenticated writes.** `src/core/llm_tools.py:497-522`:
```python
if hasattr(dao, "trading") and hasattr(dao.trading, "initiate_trade"):
    dao.trading.initiate_trade(req)
except Exception:
    pass
return (f"Trade Successfully Initiated & Tracked!\n" ...)
```
The success string is returned **unconditionally**. This is the same defect I found independently in wave 3 (§7.2), so two reviewers converged on it. Note the compounding: because `src.data.dao` can be clobbered to a module by the import-order collision (§2.5 of the main report), `hasattr(dao, "trading")` can become `False` at runtime — the write silently no-ops **and still reports success**.

**Additional confirmed items:**

| Severity | Finding | Location |
|---|---|---|
| CRITICAL | Stored XSS — assistant output rendered as raw HTML | `dash_app/components/copilot_widget.py:180-182` (`dangerously_allow_html=True`) |
| HIGH | Client-controlled `system` role disables the guardrail prompt, while all DB/trade tools stay bound | `copilot_widget.py:466-469` → `copilot_graph.py:224-225`, `:184-187` |
| HIGH | All backend tools bound with no allowlist/approval; `StructuredTool` built with no `args_schema` | `copilot_graph.py:73-79`, `:191`, `:62-66` |
| HIGH | API keys silently rewritten to a **plain-HTTP internal host** (`http://nas-cy:8045/v1`) | `llm_providers.py:377-378`; key duplicated into 3 headers at `:390-392` |
| MEDIUM | Open redirect — `"//evil.com"` passes the `startswith("/")` check | `copilot_ui_tools.py:205-221` + `copilot_widget.py:538-541` |
| MEDIUM | TLS ceiling forced to 1.2; all Windows ROOT+CA certs loaded as anchors; redirects followed | `llm_providers.py:258`, `:232-249`, `:268` |
| MEDIUM | SSRF — `client.get(endpoint)` where endpoint derives from a user-editable profile `base_url` | `llm_providers.py:276-308` |
| MEDIUM | Raw exception text (paths, schema) fed back into model context **and** the chat pane; with `config.py:48` embedding `DB_PASSWORD` in a URL, a connection error can leak the DB password | `llm_tools.py:81-83`; `copilot_widget.py:478` |
| MEDIUM | Arbitrary import from a hardcoded absolute external path | `llm_tools.py:294-296` (`sys.path.insert(0, "u:/Fincept/...")`) |
| MEDIUM | `oauth2.py` is Python-2-only and dead (`urllib.quote`, `iteritems`, `raw_input`, `b64encode(str)`), has **no CSRF `state`** and no PKCE, uses the deprecated OOB redirect, and logs tokens/refresh-tokens/base64 XOAUTH2 strings at INFO | `oauth2.py:150,168,327,260,185-191,312-331` |
| MEDIUM | `api_bloomberg.py:174-179` auto-executes a repo-relative `bbcomm.exe` with no integrity check — write access to the share equals code execution | `api_bloomberg.py:174-179` |
| MEDIUM | Duplicate Gmail senders with mismatched env names (`GMAIL_PASSWORD` vs `GMAIL_APP_PASSWORD`); one logs in with an empty password; both swallow all failures; `os.walk("png")` attaches every matching file to an external mail | `gmail.py:24`, `api_gmail.py:23,27-30,69-79` |
| HIGH (latent) | `db_pool.py:32-42` passes a caller-supplied name verbatim as the connection URL (arbitrary SQLAlchemy URL if UI-supplied) | `db_pool.py:32-42` |
| SUSPICIOUS | Code silently deletes `SSLKEYLOGFILE` when it names a known proxy-hijack artifact — anti-TLS-inspection behaviour | `llm_providers.py:35-36` |

**Genuinely clean in `src/core`** (worth stating): **no** `eval`/`exec`/`pickle.loads`/`shell=True`/`os.system` anywhere; `subprocess` appears only once, with list argv and no shell; and the DB tools (`llm_tools.py:171-189`, `:148-168`) correctly go through the DAO with `.require_usable()` and bound parameters. `trade_ideas_db.py:283-300` validates status against an allowlist. `report_generator.py` raises an honest `NotImplementedError`.

### 7.2 CRITICAL — stress engine returns VaR = 0.0 when it fails

`src/risk/nonlinear_stress_engine.py:438-470` — four distinct failure paths each return:

```python
return {"VaR_99": 0.0, "CVaR_99": 0.0, "empirical_sigma": 0.0, "n_simulations": 0}
```

(`:438` no trades/history, `:447` no factor overlap, `:451` insufficient data, `:468` the `except` around the simulation.)

In a risk engine, **VaR = 0 is the most dangerous possible sentinel**: it reads as "no risk" when the truth is "risk unknown". A card showing "VaR (99%): 0.00" invites the conclusion that the book is safe. Only `n_simulations: 0` hints otherwise, and `:439/:447/:451` return it silently with no status, warning, or `DataStatus`.

Contrast `src/pricing/variance_swap.py:26,30`, which correctly raises `NotImplementedError` instead of fabricating. That is the pattern this file should follow.

### 7.3 HIGH — CTA sizing and "% of ADV" flow come from MOCK ADV

`src/risk/cta_momentum_engine.py:32-34, 197-204`:

```python
# Mock ADV (Average Daily Volume in Millions USD) based on typical market liquidity
MOCK_ADV = { ... }
...
adv = MOCK_ADV.get(symbol, 10000.0)  # default if not found
# Sizing in $ units (mock sizing: $100M portfolio notional * position)
mock_notional = 100.0  # $100M portfolio
pos_pct_adv  = (pos_usd  / adv) * 100.0
flow_pct_adv = (flow_usd / adv) * 100.0
```

A hardcoded liquidity table (with a `10000.0` fallback for **any** unknown symbol) plus an assumed $100M notional produce "Position % ADV" and "Expected Flow % ADV" — the institutional metrics a PM sizes against. The variable is honestly named `MOCK_ADV` in code, but nothing surfaces that to the user: `cta_analysis_tab.py:23` claims the numbers are "Replicated using a multi-horizon EWMA signal engine [1M/3M/6M/12M] from SQL daily prices."

### 7.4 CRITICAL — corrupt holiday table and a broken strategies layer

**64 consecutive weekdays marked as Singapore holidays.** `src/strategies/turn_detector.py:428-449` enumerates every weekday from 2030-01-01 to 2030-03-29 (Jan 23, Feb 20, Mar 21 = **64 dates**). Singapore has ~11 public holidays per *year*. `is_holiday_window` (`:563-571`) therefore returns `True` for the whole of Q1 2030 and `detect_turn` labels every such day "Holiday" — so every SG settlement / day-count / turn-window computation in that quarter is wrong. Compounding: `:491-500` and `:503-512` skip weekends **only**, ignoring the module's own `HOLIDAYS_BY_REGION` (e.g. `_last_business_day_of_month(2027,5)` returns 2027-05-31, a UK bank holiday the module itself lists).

**Code that cannot run** (undefined names / removed APIs — installed versions verified as numpy 2.3.5, pandas 3.0.2):

| Location | Defect |
|---|---|
| `strategies/macro_runner.py:114,246,264` | `save_all`, `load_macro_data_duckdb`, `init_all_schemas` never imported/defined → `NameError` |
| `strategies/backtest_adapters.py:58,62-64` | unquoted `close_price` / `target_position` → `NameError` **raised inside the `except` block**, so it escapes |
| `strategies/CBBC_sql.py:113`, `Warrant_sql.py:93`, `CBBC_plt1.py:53` | `bw` never imported |
| `strategies/Warrant_sql.py:76` | `DataFrame.append` removed in pandas 2.0 |
| `strategies/CBBC.py:36` | `np.float` removed in numpy 1.24 |

**Signal-correctness defects in strategies:**

| Severity | Finding | Location |
|---|---|---|
| HIGH | `direction` metadata is **never read**, so for BOJ/JP-CPI/CNY events a correct positive USDJPY/USDCNH move is counted as a *miss* → sign-flipped win rates | `event_playbook.py:586,590` vs catalog `:109,118,127,160,169` |
| HIGH | Unit mismatch: returns computed as **percent** but the summary labels rate assets **"bps"** | `event_playbook.py:571` vs `:496`, surfaced `:654` |
| HIGH | Cache invalidation is a **no-op**: keys are md5 hashes (`:433-434`) but `invalidate` matches a plaintext `startswith(entity_id)` (`:398-401`), so nothing is ever evicted → features stay stale after a reload | `financial_data.py:433-434` vs `:398-401`, called `:605` |
| HIGH | 11 of 19 countries' `RESERVES` use placeholder page-reference tickers (`"111.055 Index"`, `"193.055 Index"`, …) that cannot resolve | `macro_tickers.py:118,214,238,262,310,358,406,430,454,478,502` |
| HIGH | "Implied probability of hikes/cuts" is documented but **no probability is computed**; `bps_change/25` is returned as "Implied Moves", and `100 − price` on a month-average Fed Funds future is not the post-meeting rate | `rate_decision.py:222-230` vs docstring `:134-135` |
| HIGH | `std_prem` is a leftover loop variable: if the last tenor took the `else` branch the `Carry-to-Risk` column is never created (silently consumed as 0 at `:452`); if all tenors `continue`d it is unbound → `NameError` | `fwdscanner.py:406` |
| HIGH | Fabricated flat-2% forward points returned as real when validation fails | `fwdscanner.py:216-228` |
| HIGH | Documented FX-holiday settlement logic not implemented (`BDay` ignores holidays) — wrong exactly at holiday turns, the tool's purpose | `fwdscanner.py:619-623` vs `:671,695` |
| HIGH | Residual is **in-sample**: model fitted on a window ending at *i*, standardized with that same window's mean/std | `krw_flow_basket.py:106-112`, `:79-88` |
| MEDIUM | `macro_tickers.py:20` and `:36` both define `"JP"` — the last wins, so Japan's region is `"G7"` not `"Asia"`, the opposite of the comment at `:39-40` | `macro_tickers.py:20,36,39-40` |
| MEDIUM | Fabricated 0% return and neutral RSI-50 for missing assets, then ranked on | `em_equity_screen.py:121-122`; `:34` forces RSI=100 when gain and loss are both zero (should be 50) |
| MEDIUM | "Signal" is the sign of the same bar's realized P&L — a tautology if consumed downstream; theta uses the **full** tenor as remaining time so it never decays | `fx_option_straddle.py:136`, `:116` |
| MEDIUM | Fabricated zero correlation when <15 overlapping observations, indistinguishable from a real 0; arbitrary `carry_vol/2.0` published as a "ZScore" | `trade_scoring_engine.py:210-211`, `:133` |

`rates_fx_signals.py:62 use_mock_data` was checked and **cleared**: it is never set `True` and never read — no mock path can activate. Its `_load_macro_score` also correctly honours `end_date` (verified through `datasets.py:107-117,418-420`), so it is **not** look-ahead.

### 7.5 My own risk/backtest pass — and two non-findings

I scanned `src/risk` and `src/backtest` directly to guarantee signal. Findings are §7.2/§7.3. Two things that *looked* like violations are not, and are recorded as non-findings:

- `src/backtest/gptbt.py:155-184` generates synthetic data — but it is a standalone demo under `if __name__ == '__main__'` (`:187`) whose own log message says *"Loaded synthetic data"*. Disclosed, not a fallback. **Not reported.**
- `src/backtest/hsi_morning_momentum.py:429-430` calls `generate_sample_hsi_data()` — but only for an explicit `data_source == 'sample'` opt-in, and the `else` branch correctly `raise ValueError`s. **Not reported.**

I also checked the `ffill()` calls in `backtest/data.py:329,478,485` and `pnl_vector.py`: these are legitimate multi-leg basket alignment on an explicit common index, and `pnl_vector.py` remains the exemplar (it *raises* `RollDataRequiredError` rather than zero-filling roll data). `event_study_engine.py:343,353` use `bfill`/`ffill` on `get_indexer` to snap triggers to actual trading days, which is correct behaviour for an event study.

### 7.6 Revised top-of-list

The wave-3 security findings change the priority order. Two items now outrank much of the numerical work:

1. **Rotate both credentials** (main report §2.1 and this supplement §2.1), then purge history. Public remote.
2. **`llm_profiles.py:91,107`** — remove the hardcoded `password1` default profile pointing at a third-party gateway.
3. **`llm_providers.py:761-787` + `llm_tools.py:497-522`** — disable text-parsed tool calls and require explicit confirmation before any trade/DB write; stop returning unconditional success.
4. **`copilot_widget.py:182`** — remove `dangerously_allow_html=True`.
5. **`llm_providers.py:377-378`** — stop silently rerouting API keys over plain HTTP.
6. **`turn_detector.py:428-449`** — repair the SG-2030 holiday block and make the business-day helpers honour the holiday table.
7. Then the numerical work from §5 of the main report and §5 of this supplement.

### 7.7 Verified-correct additions from wave 3

- **No** `eval`/`exec`/`pickle`/`shell=True`/`os.system` anywhere in `src/core` or the reviewed strategies; the single `subprocess` call is list-argv with no shell.
- No string-concatenated SQL in `db_pool.py`, `trade_ideas_db.py`, `alert_engine.py`, `oms.py`, or `llm_tools.py` — all DAO-first or parameterized DuckDB.
- `economic_calendar.py` is deterministic and its US-election rule (`:395-402`) is correct.
- `macro_tickers.py:547-553` `GS_FCI_WEIGHTS` sums to exactly 1.00.
- `trade_scoring_engine.py` factor weights sum to 1.00.
- `krw_flow_basket.py:186-192` correctly applies `.shift(1)` to rolling mean/std.
- `report_generator.py` and `variance_swap.py:26,30` raise honest `NotImplementedError`s rather than fabricating — the pattern to copy.

---

## 8. Wave 4 — `src/risk` remainder, and the strongest finding of the review

I closed the `src/risk` remainder myself (the assigned team never returned): a full sweep of all 37 risk files for annualization/statistics/fabrication, plus targeted reads of the high-signal files.

### 8.1 HIGH — the SQL-injection tests pass for the wrong reason

The project has a regression suite that reports SQL injection as "neutralized". Two of its three injection tests pass because **errors are swallowed**, not because inputs are validated. This is a false-assurance defect.

**(a) `tests/strategies/test_rates_curve_rv.py:575-587`** — `test_pair_injection_attempt_is_neutralized`:

```python
# Try the injection via compute_carry_to_risk (parameterized)      <- :578
result = analyzer.compute_carry_to_risk(pair="USDCNH'; DROP TABLE fx_carry_analysis; --")
# Table should still exist (parameter binding, not string concat)  <- :580
assert len(tables) == 1, "Table should still exist after injection attempt"
```

The code is **not** parameter binding — it is an f-string:
```python
src/risk/rv_analyzer.py:134   query = f"""
src/risk/rv_analyzer.py:145       WHERE pair = '{pair}'
```
The test's stated premise is false. It passes because DuckDB does not execute the trailing `DROP` in a multi-statement string (and/or the malicious pair matches no rows). It would *also* pass if a UNION- or subquery-based injection succeeded, since it only checks that one table was not dropped.

**(b) `tests/strategies/test_rates_curve_rv.py:589-597`** — `test_ccy_injection_attempt_is_neutralized`:

```python
# Whitelist rejects non-alphanumeric ccy                       <- :592
compute_spread_zscore(spread_name="2s10s", ccy="USD'; DROP TABLE ir_curves; --", ...)
assert result == {}                                            <- :597
```

**There is no `ccy` whitelist.** Verified by reading `compute_spread_zscore`: `:257-265` whitelists `spread_name` only; `:274` interpolates `WHERE ccy = '{ccy}'`; `:290` interpolates `INTERVAL '{lookback}' DAY`; and `:311-313` swallows every exception with `return {}`. So `assert result == {}` passes because the malformed SQL **raised** and the broad `except` returned `{}` — the test verifies the error handler, while its comment claims it verifies input validation.

**(c)** The other two tests (`:604-613` metric whitelist, `:615-624` table whitelist) **are** genuine — those methods really do validate against a dict/whitelist. Real guards in 2 of 4 places is exactly what makes the 2 vacuous tests look credible.

**Why it matters:** the suite currently reports this class as safe. A future refactor — or a driver/DB version that does execute multi-statements — would silently become exploitable while these tests keep passing.

**Exploitability today: LOW.** The only live caller passes a dashboard-selected `pair` (`src/dashboard/pikachu.py:1221`) and that caller surfaces errors to the user (`:1214`). The defect is the unsafe pattern plus the vacuous tests, not a live RCE.

**Fix:** whitelist `pair`/`ccy` exactly as `spread_name` already is (or bind parameters), and make the tests assert the *positive* — that malicious input is rejected before reaching SQL — rather than that a table survived or a dict came back empty.

### 8.2 Additional `src/risk` findings

| Severity | Finding | Location |
|---|---|---|
| MEDIUM | Private DuckDB connection + hand-written SQL bypasses the governed DAO and its circuit breaker (DAO-First violation) | `rv_analyzer.py:68,129,252` |
| MEDIUM | Fabricated **neutral z-score of exactly 0** when volatility is 0 — indistinguishable from a genuinely neutral reading, but it means "undefined" | `rv_analyzer.py:153`, `:296` |
| MEDIUM | The un-shifted rolling z-score pattern is **systemic, not 7 sites**: the same defect also appears in the SQL window `ROWS BETWEEN 252 PRECEDING AND CURRENT ROW` (`rv_analyzer.py:140-143`), the trailing-window stats at `:284-290`, `positioning_engine.py:562-566`, and `vol_analyzer.py:652-653,677` | see left |

On that last point, the convention is applied **inconsistently**: some files correctly `.shift(1)` (e.g. `global_rates_pca.py:97-98`, `krw_flow_basket.py:186-192`), many do not. It should be one consolidated finding with a single fix, not a site-by-site list.

### 8.3 `src/risk` numerical hygiene is genuinely good

A sweep of all 37 risk files found the annualization convention **consistent and correct** nearly everywhere:

```
bnp_signal_layer.py:59-60        mean*252, std*sqrt(252)
mc_portfolio_risk.py:168-169     mean*252, std*sqrt(252)
mc_portfolio_risk.py:199-203     downside deviation, sqrt(annualization)
crowded_trade_monitor.py:123-124 tail(21) + rolling(21), both * sqrt(252)   (consistent)
vol_carry_analyzer.py:111 · gold_lppls_monitor.py:53 · lstm_range_predictor.py:45,70
equity_vol_surface.py:117 · vol_analyzer.py:368,434,997 · cta_momentum_engine.py:145
                                 all rolling().std() * sqrt(252)
lstm_range_predictor.py:92       pred_ann_vol * sqrt(forecast_days/252)    (correct scaling)
```

And **no** `np.random` or fabricated market data anywhere in `src/risk` beyond the two sites already reported (the `VaR = 0` sentinel and `MOCK_ADV`) plus the known `macro_surprise_monitor` sites. **The risk layer's numerical hygiene is materially better than the UI and pricing layers** — worth stating, because it narrows where remediation effort should go.

### 8.4 `src/backtest` remainder — no new violations

A fabrication/look-ahead/`ffill` sweep of `src/backtest` produced only honest cases, none reported:

- `gptbt.py:155-184` generates synthetic data, but it is a standalone demo confined to `if __name__ == '__main__'` whose own log message says *"Loaded synthetic data"*.
- `hsi_morning_momentum.py:429-430` calls `generate_sample_hsi_data()` only for an explicit `data_source == 'sample'` opt-in, with a correct `else: raise ValueError`.
- `data.py:329,478,485` and the `pnl_vector.py` fills are legitimate multi-leg alignment on an explicit common index; `pnl_vector.py` remains the exemplar (it *raises* `RollDataRequiredError` rather than zero-filling roll data).
- `event_study_engine.py:343,353` use `bfill`/`ffill` on `get_indexer` to snap triggers to actual trading days — correct for an event study.

### 8.5 Coverage status

**Fully reviewed:** `src/core` (all 30 files), `src/pricing` (all, incl. `models/` and `rates/`), `src/data` (access, providers, storage, quality, korea_flows), `src/rag`, `src/analytics`, `src/vision_quant`, `src/ai_quant_lab`, `tests/`, repo hygiene, duplication, and every `src/dash_app` tab.

**Reviewed to a targeted depth:** `src/risk` (all 37 files swept for statistics/annualization/fabrication; high-signal files read in full) and `src/backtest` (swept; key files read). `src/strategies` — 19 files read in full plus all of `implementations/`.

**Residual gap, stated plainly:** a line-by-line read of every remaining `src/risk` and `src/backtest` file, and ~15 smaller `src/strategies` files (`macro_bt`, `routine`, `China_routine`, `parallel_scanner`, `equity_decomposition`, `basis_swap_arb`, `cb_nlp_divergence`, `central_bank_nlp`, `term_structure_carry`, `risk_overlays`, `tech_lead_lag`, `signal_engine`, `signal_planner`, `signal_registry`, `_patch_pikachu.py`). The `_patch_pikachu.py` import-time monkey-patch is the highest-value item still unread. Vendored Kronos remains out of scope by design.

Across four waves this review read or swept **~450 of 508** source files and produced **~150 substantiated findings**, every headline one re-verified by me against the cited line or a probe. Five claims were rejected or corrected along the way (main report §0, supplement §1, §7.5, §8.4) — those omissions matter as much as the findings.
