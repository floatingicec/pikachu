# Pikachu — Full-Project Code Review

**Scope:** ~116,000 LOC across 508 source files (excluding the Kronos submodule) + 293 test files.
**Focus:** data correctness & financial logic first, then UI/data-fidelity.
**Method:** five parallel review teams (quant logic, data integrity, UI, cross-cutting, peripheral), with the orchestrator independently re-verifying every headline finding before it appears here. Findings that failed verification were **dropped** (see *Rejected findings*).
**Tree reviewed:** branch `refactor/dashboard-consolidation-dash-standard` @ `f6441fa` **plus 74 uncommitted changes** (33 modified, 2 deleted, 38 untracked). Findings describe the working tree, not HEAD.
**Status: no files were modified by this review.** This document is the only artifact created.

> **VERDICT: BLOCK.** The project cannot substantiate its own `CLAUDE.md` claim of *"Architecturally remediated and institutional-grade compliant (V2.0.2)."* Fabricated market data is rendered as real in production UI and pricing paths, the primary safety controls (circuit breaker, freshness gate) do not function as documented, and the test suite cannot run to completion.

---

## 0. What this review verified — and what it rejected

Verification was adversarial by design. Five claims were tested and three did not survive:

| Claim | Origin | Verdict |
|---|---|---|
| Circuit breaker is inert because the decorator never applies | orchestrator's own first reading | **REJECTED — my error.** `CircuitBreaker.__call__` doubles as the decorator, so the wrapper *does* install. Empirically disproved. The real defect is the call site (§2.7). |
| Vol cone `max` column is a copy of the 75th percentile | Tier A | **REJECTED.** `vol_analyzer.py:1010` overwrites it with the correct `rolling_rv.max()` one line later. Output is correct. |
| Kronos `.pyc` and 28 JSONs are committed build artifacts | Tier C | **REJECTED.** Kronos is a git submodule; its contents are untracked by the parent. The real defect is different and worse (§2.14). |
| `analytics/engines` has 31 files vs `dashboard/engines` 26 | Tier C | **REJECTED on count.** Direct census: **31 vs 31, zero missing.** The *drift* conclusion is correct (§2.13). |
| Sharpe is "inflated" by the CAGR convention | Tier A | **CORRECTED.** Numerically the bias is volatility-drag driven: it *understates* Sharpe generally (−0.17 in high-vol) but *overstates* trending strategies by up to +0.64. Substance holds, direction fixed (§2.4). |

Everything else below was confirmed by reading the cited line or executing a probe.

---

## 1. Severity summary

| # | Finding | Severity | Evidence |
|---|---|---|---|
| 1 | Committed plaintext DB credential, in a repo with a public remote | **CRITICAL (act now)** | §2.1 |
| 2 | Fabricated market data rendered as real, on page load, unlabelled | **CRITICAL** | §2.2 |
| 3 | Future data returned for past requests (`tail(30)`) — backtest contamination | **CRITICAL** | §2.3 |
| 4 | Sharpe ratio is not a Sharpe ratio; `rf` silently 0 | **HIGH** | §2.4 |
| 5 | `src.data.dao` import-order collision breaks the DAO object | **HIGH** | §2.5 |
| 6 | Test suite cannot run: 41 collection errors | **HIGH** | §2.6 |
| 7 | Circuit breaker defeated by its call site | **HIGH** | §2.7 |
| 8 | Freshness gate: naive-vs-aware clock, wrong by host UTC offset | **HIGH** | §2.8 |
| 9 | OHLC fabricated from close → ATR/intrabar vol silently 0 | **HIGH** | §2.9 |
| 10 | TLS verification disabled process-wide on import | **HIGH** | §2.10 |
| 11 | RAG indexes placeholder text as retrievable "evidence" | **HIGH** | §2.11 |
| 12 | Fabricated FOMC actuals/surveys in a freshness module | **HIGH** | §2.12 |
| 13 | Duplicated engine trees have already drifted (8/31 files) | **HIGH** | §2.13 |
| 14 | Kronos submodule has no `.gitmodules` — clones break | **MEDIUM** | §2.14 |
| 15 | Zero-mock violations certified as "RESOLVED" in the audit ledger | **HIGH (governance)** | §3 |

---

## 2. Findings

### 2.1 CRITICAL — Commit the credential to rotation, immediately

`src/strategies/CBBC_sql.py:76` and `src/strategies/Warrant_sql.py:63` contain a plaintext username and password in a database connection URL.

```
CBBC_sql.py:76:   #engine = sql.create_engine('mysql+mysqldb://Cbbc:<PASSWORD>@nassgcy.synology.me:9000/Cbbc')
Warrant_sql.py:63:#engine =sql.create_engine('mssql+pyodbc://Cbbc:<PASSWORD>@nassgcy.synology.me:9010/CBBC?driver=SQL Server')
```

Both lines are **commented out**, but they are committed and I verified the string is present in **five commits of history** (`git log -S` → `374d1c0`, `d7c9cf2`, `48307e0`, `d670608`, `66c65f2`).

**This is the one item requiring immediate human action.** The repository has a public remote:

```
origin  https://github.com/floatingicec/pikachu.git
```

**Treat the credential as disclosed. Rotate it, then purge history (`git filter-repo`).**
Credit where due: the *live* code treats these as env vars — `os.getenv("CBBC_PASSWORD", "")` at `CBBC_sql.py:25-26` and `Warrant_sql.py:61` — so the fix is already applied; only the residue remains.

---

### 2.2 CRITICAL — Fabricated market data presented to the user as real

The project mandate is absolute: *"Zero Mock / Synthetic Data. Fallbacks must signal `DataStatus.UNAVAILABLE`."* It is violated systematically, and the most serious instances are **unlabelled and rendered on initial page load**. `DataStatus` appears in only 5 of the reviewed UI modules.

| Site | What the user sees |
|---|---|
| `dash_app/tabs/database_tab.py:136-148` | **Worst instance.** Invented instruments (`SPX`, …) stamped with **today's date**, rendered inside the *Database Viewer* — a provenance tool actively lying about provenance. |
| `dash_app/tabs/equity_tab.py:664-688, 818` | Terminal fallback after two real providers fail (`:778`, `:815` both `except Exception: pass`). Fabricates constituent prices *and* volumes from a 22-entry hardcoded price table (`:639-662`), seeded by `sum(ord(c))`, spiking volume on every 3rd symbol (`:682`). Feeds attribution/breadth charts. |
| `dash_app/tabs/backtest_tab.py:232-254` | Random 90-day equity curve, plus **hardcoded `'1.84'` Sharpe and `'58.4%'` win rate** as string literals, under a banner calling it an *"Institutional Baseline Strategy"*. Rendered as the landing view (`:387`). |
| `dash_app/tabs/signal_radar_tab.py:82-88, 149-152` | Hardcoded z-scores `[0.42, -1.15, 1.85, -0.31]` drive displayed **LONG/SHORT verdicts** when the DAO returns nothing. Footnote at `:101` asserts *"Z-Score is calculated as a 60-day moving average deviation"* — a **false provenance claim** (and the lookback is per-signal, not 60). |
| `dash_app/tabs/rates_tab.py:449-454` | Fallback to constant `pd.Series(4.25)` / `pd.Series(7.15)` produces visible *"Actual Yield 7.150%" / "Residual Z-Score" / "Trade Signal"* cards. The fallback is logged to a logger the user never sees. |
| `dash_app/tabs/cfets_tab.py:23-29, 136` | Random-walk index under the claim *"Real-time replication of the CFETS RMB exchange rate index using official 2024 weights."* |
| `dash_app/tabs/kronos_tab.py:138-151` | Fabricated OHLC **fed into the forecasting engines**, so the AI forecast input was invented. |
| `pricing/fx_carry_data.py:86-94, 130-134` | Bloomberg outage → `np.random.randn(len(dates)) + 100` for **every ticker including spot**, then **rebased to 100** so it reads as a clean normalized FX series. Nothing flags fabrication. |
| `pricing/rates/em_rates_factor_model.py:77-78, 152-176` | Synthetic benchmark with **hardcoded per-currency coefficients** → OLS fitted **on its own generator** → reports a high R² and emits a *"Pay EM Rates"* trade signal. Seeded, so it is reproducible and therefore *more* persuasive. |
| `strategies/regime_model.py:17-20` | `scores[-30:, 2] += np.linspace(0, 2, 30)  # Favor Slowdown` — a **hardcoded forward bias** injected into the most recent 30 days, engineering a bearish regime turn by construction. |
| `strategies/fci_model.py:11-21` | Entirely mock (`docstring: "Generate mock"`), *and* standardizes on full-sample mean/std — in-sample normalization. |
| `risk/macro_surprise_monitor.py:97-112, 170-177` | Hardcoded breakeven/DXY base levels + random walk → feeds *"Strong Positive/Negative"* surprise labels. |
| `vision_quant/scorer.py:64-96` | Neutral `score: 2.0` returned for every ticker, with a no-op `try/except`; enters the scorecard indistinguishable from a measured 2.0. |

**The pattern was introduced deliberately, as a "fix":**

```
bff6c39 fix(tabs): ensure default chart figures contain pre-populated benchmark traces
```

That commit subject is the same change class `known_bug.md` records closing 15+ routes via *"pre-rendered"*, *"pre-populated"*, *"seeded"*, and *"embedded"* data.

---

### 2.3 CRITICAL — Future data returned for past requests (point-in-time leak)

`src/data/access/providers/public_market.py:245-248` and `:271-274`:

```python
mask = (df_yf['date_str'] >= start_str) & (df_yf['date_str'] <= end_str)
sub = df_yf.loc[mask]
if sub.empty:
    sub = df_yf.tail(30)          # <-- returns the MOST RECENT 30 rows
```

When the requested range yields nothing, the provider returns the **most recent 30 observations regardless of the requested range**, and publishes them with `provider_timestamp=now` (`:303-318`).

**Impact:** a request for 2019 data returns 2024 data, timestamped as fresh, with no error and no warning. This is a genuine look-ahead leak into backtests — the single most damaging defect class for a backtesting platform. `provider_timestamp` is the local fetch time, not the vendor vintage, so the freshness framework sees a zero-age batch.

**Fix:** return empty and let the coordinator signal `UNAVAILABLE`. Never substitute a different date range.

---

### 2.4 HIGH — The Sharpe ratio is not a Sharpe ratio

`src/backtest/metrics.py:87, 95, 98-100`:

```python
self.annualized_return = (1 + self.total_return) ** (1 / years) - 1   # geometric CAGR
self.volatility = self.returns.std() * np.sqrt(252)                    # arithmetic ann. vol
excess_return = self.annualized_return - self.risk_free_rate
self.sharpe_ratio = excess_return / self.volatility
```

A geometric numerator over an arithmetic denominator is not the standard estimator (`mean(excess)/std(excess)*√252`). Measured divergence over six regimes:

| Regime | Project | Standard | Error |
|---|---|---|---|
| low vol, steady drift | 1.955 | 1.876 | +0.079 |
| normal equity vol | 0.873 | 0.897 | −0.024 |
| high vol, same drift | −0.312 | −0.138 | −0.174 |
| volatile + fat tails | 0.492 | 0.605 | −0.113 |
| one big crash | 2.043 | 1.874 | +0.169 |
| **strong trend** | **3.552** | **2.908** | **+0.644** |

The bias is volatility-drag driven: it **understates** Sharpe in choppy markets and **overstates trending strategies by up to 22%** — exactly the comparison that matters when ranking strategies.

Compounding it: `engine.py:480-485` and `622-627` construct `PerformanceMetrics(...)` **without passing `risk_free_rate`**, so it silently defaults to `0.0` despite the docstring advertising it.

**Also wrong in the same family:** `event_study_engine.py:504-505` annualizes by holding-period length and then sets `sortino = sharpe` — the "Sortino Ratio" column is a literal copy of Sharpe. `:530-531` wraps VaR in `abs()`, so a losing strategy displays the same "Historical VaR (95%)" as a winning one.

---

### 2.5 HIGH — `src.data.dao` import-order collision (verified by probe)

`src/data/__init__.py:13` binds the DAO **object**:

```python
dao = UnifiedDAO(_build_default_components)
```

But `src/data/dao/` is also a **package** (containing `base.py`). Importing that subpackage — which `src/data/access/facade.py:202` does via `from src.data.dao.base import circuit_breaker` — **rebinds `src.data.dao` to the module**, clobbering the object:

```
1. after `import src.data`             : src.data.dao -> UnifiedDAO
2. after importing the dao SUBPACKAGE  : src.data.dao -> module
3. CONFIRMED AttributeError: module 'src.data.dao' has no attribute 'market'
```

**Impact:** `from src.data import dao; dao.market.history(...)` works or crashes **depending on import order**. This is a latent production landmine and it is the root cause of 3 of the collection errors in §2.6.

**Fix:** rename the package (e.g. `src/data/_dao_base/`) or the object export. Do not keep both names.

---

### 2.6 HIGH — The test suite cannot run

Measured with the project's own interpreter:

```
INTERNALERROR> File "tests\core\test_pikachu.py", line 41, in <module>
INTERNALERROR>     sys.exit(1)
SystemExit: 1
================== 113 tests collected (0:02:17) ==================
```

With that one file excluded:

```
============ 1400 tests collected, 41 errors in 357.53s (0:05:57) =============
```

**41 collection errors**, three root causes:

1. **`sys.exit(1)` at module import** — `tests/core/test_pikachu.py:41`. A script masquerading as a test aborts the *entire* pytest session when its dashboard import fails. This alone reduced collection to 113 tests.
2. **`dash_mantine_components` version mismatch (~30 errors)** — installed `dmc 0.14.7` with `dash 3.3.0`, but the source passes `attributes=` to `dmc.Button`, which 0.14.7 rejects:
   ```
   TypeError: The `dash_mantine_components.Button` component (version 0.14.7)
   with the ID "btn-open-restart-modal" received an unexpected keyword argument: `attributes`
   ```
   Every test that imports the Dash app dies. `attributes=` is a dmc ≥1.x API.
3. **`src.data.dao` collision (3 errors)** — §2.5.

**The certification claim "100% test pass rate" cannot be reproduced on this checkout.** Note also that `loguru` — the *mandated* logger — is **not installed** in `.venv312`, so any module importing it fails.

*Fair assessment of the tests themselves:* the suite is better than the above suggests. **Zero** `@pytest.mark.skip`/`xfail`, **49 test files assert on `DataStatus.UNAVAILABLE`** (the zero-mock contract *is* tested), and genuinely good guards exist (`tests/analytics/test_engines_import.py:40` `test_zero_src_dashboard_imports_in_analytics`; `tests/core/test_alert_engine.py:54`). Weaknesses: 208 `is not None` assertions, assertion-free tests (`tests/core/test_all_imports.py:24`), a tautology at `tests/rag/test_dao_pricer.py:58`, and **no coverage of any CRITICAL fabrication path** in §2.2. Critically, `tests/conftest.py:33` is an **autouse fixture that fabricates random-walk Bloomberg/Wind data for every test** — so the suite cannot detect data-layer regressions by construction.

---

### 2.7 HIGH — The circuit breaker is defeated by its call site

`src/data/access/facade.py:202-205` applies the decorator **inside** `history()`, so a fresh breaker is constructed per request:

```python
from src.data.dao.base import circuit_breaker
@circuit_breaker(failure_threshold=3, recovery_timeout=60)   # inside the method body
def _execute_history_query(req):
    return self._dao._get_components().query.history(req)
```

`circuit_breaker()` (`base.py:46-48`) builds a **new** `CircuitBreaker` on every invocation, so `failure_count` resets each call and **the threshold of 3 is unreachable**. Probes confirmed two further defects:

- **Non-exception failures are invisible** (`base.py:33`): a provider that degrades by *returning* `DataStatus.UNAVAILABLE` — the documented, mandated degradation path — is never counted. 10 consecutive `UNAVAILABLE` returns did not trip it.
- **Not thread-safe**: `failure_count`, `last_failure_time`, `is_open` are mutated with no lock while `query.py:107` and `public_market.py:292` use thread pools. `failure_count += 1` is a non-atomic read-modify-write.
- **Duplicate implementation**: `src/data/dao/base.py` (loguru) vs `src/data/access/circuit_breaker.py` (stdlib `logging`) — divergent, and only one satisfies the logging mandate.

**Impact:** a dead vendor is re-hit on every request with no fast-fail — precisely the cascading-UI failure the mandate exists to prevent.

---

### 2.8 HIGH — The freshness gate is off by the host's UTC offset

`src/data/access/facade.py:386-389`:

```python
as_of_naive = result.as_of.replace(tzinfo=None) if hasattr(result.as_of, 'replace') else result.as_of
age = (datetime.now() - as_of_naive).total_seconds() / 3600
if age > max_age_hours:
```

`as_of` is UTC by construction (`query.py:845`), and stripping `tzinfo` then subtracting naive local time mixes two clocks. On a KST host (UTC+9) that is a 9-hour error.

Further: the "24h threshold" is a **default parameter** (`:373`), so any caller can disable it; `market.history` has no 24h gate at all (only `datasets.load` does); and the age is calendar-naive, so Friday's close is flagged stale every Monday. `_is_current` (`query.py:769`) and `_is_usable_fallback` (`:785`) are allowed to differ by an unbounded gap.

**Fix:** `age = (datetime.now(timezone.utc) - result.as_of).total_seconds()/3600`, and compare against the last *expected* trading session from the calendar at `bootstrap.py:190-205`.

---

### 2.9 HIGH — OHLC fabricated from close, defeating volatility estimators

`src/data/access/providers/bloomberg.py:246-251`:

```python
if raw_field == "PX_LAST":
    obs["close_price"] = raw_val
    obs["value"] = raw_val
    obs["open_price"] = raw_val
    obs["high_price"] = raw_val
    obs["low_price"] = raw_val
```

Requesting a single `PX_LAST` sets open = high = low = close. **`high - low` is exactly 0.0** — a real-looking number that silently zeroes true range, ATR and every intrabar volatility estimate. It also *passes* validation: no nulls, ranges satisfied.

Related, same file `:154-155`: `quotes.reindex(index=dates).ffill()` with **no limit**, so a halted symbol or a holiday week is reported as carrying its last price for every intervening day — artificial zero-return days that understate volatility and inflate Sharpe.

---

### 2.10 HIGH — TLS verification disabled process-wide at import

`src/vision_quant/__init__.py:7-15`:

```python
def _patched_request(self, *args, **kwargs):
    kwargs["verify"] = False
    return _original_request(self, *args, **kwargs)
requests.Session.request = _patched_request
```

Monkeypatches `curl_cffi`'s `Session.request` **at import time, globally**. Any module importing `vision_quant` silently disables certificate validation for every `curl_cffi` request in the process — real MITM exposure, plus action-at-a-distance that no caller can see.

**Fix:** scope the `verify=False` to the single call that needs it, or configure a CA bundle.

---

### 2.11 HIGH — RAG indexes placeholder text as retrievable "evidence"

`src/rag/ingestion/parser.py:104-111`:

```python
except Exception as e:
    clean_text = f"Parsed text from {doc_name}"
    page_texts.append(clean_text)
```

A failed PDF parse appends a literal placeholder string that is then chunked and written to the sidecar — becoming **searchable, citable "evidence"**. The `except` binds `e` and never logs it. `src/rag` contains **zero** occurrences of `DataStatus`/`UNAVAILABLE`.

Same class: `src/rag/extractors/report_extractor.py:123-145` emits **canned quotes** attributed to real research on a keyword match; `src/rag/pricing/dao_pricer.py:177-195` substitutes hardcoded prices (`EURUSD → 1.0850`, `USDJPY → 152.50`) that flow into P&L and `TARGET_HIT`/`STOPPED_OUT` status, despite an `UNPRICED` path already existing at `:111`.

**Also:** `src/rag/retrieval/vector_store.py:30, 47-62` — `embedding` is a declared but **never-computed** field with no column in the schema. `hybrid_search.py:74-94` derives its "dense" ranking from the **same `sparse_hits` list**, so the RRF fusion combines two rankings of one candidate set. There is no dense retrieval; "hybrid" is term-density re-ranking. `vector_store.py:92` interpolates query terms into SQL (`LIKE '%{t}%'`) while `region`/`topic` *are* parameterized.

---

### 2.12 HIGH — Fabricated FOMC actuals inside a freshness module

`src/data/sync_freshness.py:26-37`:

```python
"actual":  5.25 if "2024" in d else (4.75 if "2025" in d else 4.25),
"survey":  5.25 if "2024" in d else (4.75 if "2025" in d else 4.25),
"surprise": 0.0,
"bucket": "IN_LINE"
```

`actual` and `survey` are derived from the **year substring of the date string**; `surprise` is hardcoded `0.0` for *every* event including future 2026 meetings that have not occurred; `bucket` is always `IN_LINE`. `get_latest_market_date()` (`:17-18`) returns a hardcoded `date(2026, 9, 28)`.

**Impact:** the FOMC surprise series is a constant. It is not merely wrong — it carries zero information while looking statistically clean.

`src/data/access/storage/mariadb.py:96-140` holds a 45-line invented-price table (`_baseline_price_for_symbol`, default `return 100.0`). It is currently dead code on the live read path (which correctly returns `None`), but it is a loaded gun in the canonical storage layer.

---

### 2.13 HIGH — Duplicated engine trees have already drifted

`src/analytics/engines/` vs `src/dashboard/engines/` — MD5 census over all 31 pairs:

- **23 identical, 8 drifted:** `bond_pricing_engine`, `idea_engine`, `option_pricing_engine`, `quantlib_dash_engine`, `rates_rv_engine`, `rates_rv_scanner_engine`, `trade_idea_funnel_engine`, `__init__.py`
- Curves: `curve_cache_manager.py` identical, but `curve_hub_rates_adapter.py` is **23,425 B vs 20,956 B** (12% larger); three other curve adapters also drifted.

So the duplication is not merely structural — **a fix applied to one copy does not reach the other.**

**Which tree is live is the inverse of what the branch name implies:**

- `src.analytics` is referenced outside its own tree by exactly **2 files, both tests**.
- `src.dashboard` is imported by **39 files outside itself**, including ~30 `dash_app` tabs.

The "consolidation target" is dead weight and the legacy tree is the live dependency. **Deleting `src/dashboard/` — as the branch name suggests — would break the Dash app at 52 import sites.** Note also that `src/dashboard/curve_cache_manager.py:280-306` imports `streamlit`, so the Dash app pulls Streamlit in at runtime through it.

---

### 2.14 MEDIUM — Orphaned submodule: new clones cannot build

`git ls-files -s src/models/kronos` → mode `160000` (a gitlink) at commit `67b630e`. So Kronos **is** a submodule — not "committed build artifacts" as one team claimed.

But there is **no `.gitmodules` file**. Without it the submodule has no URL or path mapping, so a fresh `git clone --recurse-submodules` cannot materialise it, and the Kronos/Chronos tabs break on any new checkout. (180 files exist locally; only the gitlink is tracked.)

Related: `src/metrics/` and `src/presentation/` are **empty and untracked** (`git ls-files` → 0 entries) — harmless, cosmetic cleanup only.

---

### 2.15 Additional confirmed findings

| Severity | Finding | Location |
|---|---|---|
| HIGH | `except Exception: return None` erases the absent-vs-unreadable distinction on the hottest read path | `data/access/storage/mariadb.py:284-285` |
| HIGH | `errors='coerce'` turns non-numeric strings into NaN **after** validation passed | `data/access/query.py:1082` |
| HIGH | Positional `INSERT ... SELECT *` with unvalidated f-string identifiers → silent column transposition (e.g. buy/sell swapped) | `data/korea_flows/cache.py:37-58` |
| HIGH | SQL built by f-string interpolation of a ticker list | `data/etf_flows.py:39-48, 106-112` |
| HIGH | `pd.read_sql(text('SELECT * ...'))` bypassing the DAO | `analytics/engines/idea_engine.py:92` (both copies) |
| HIGH | Global `sqlalchemy.create_engine` monkeypatch at import | `dashboard/pikachu.py:15-19` |
| HIGH | Event-study Sharpe annualized by holding-period; `sortino = sharpe`; VaR sign stripped | `backtest/event_study_engine.py:504-505, 530-531` |
| HIGH | Vol curve 3x9 subtracts the wrong front tenor (`v6`; should be `v3`, since `fva_3x9` is built from `v3,v9`) → published `Z 3x9` column wrong | `risk/vol_analyzer.py:752` |
| HIGH | Z-score includes the current bar in 7 strategy sites (no `.shift(1)`), when sibling files *do* shift correctly | `vol_risk_premium.py:16`, `positioning_exhaustion.py:11`, `fx_skew_reversion.py:10`, `cross_fx_vecm.py:19`, `vol_regime.py:31`, `mtf_momentum.py:67,74` |
| HIGH | PCA eigenvector sign not canonicalized → PC1/PC2 signals can flip sign between days with no market change | `strategies/global_rates_pca.py:59-70` |
| HIGH | Seasonality scanner selects and ranks on the same in-sample windows — no holdout, no multiple-testing correction | `strategies/seasonality_scanner.py:118-156` |
| HIGH | Silent `except` returns zeroed Greeks and zero P&L, so a broken option looks like a flat, riskless position | `backtest/portfolio_backtester.py:563-572` |
| HIGH | LSM regresses on **all** paths including knocked-out ones (the vanilla routine correctly restricts to ITM) → American barrier prices biased low | `pricing/mc_options_pricer.py:1034-1045` |
| MEDIUM | MC Greeks mix analytic Gamma/Vega/Theta/Rho with pathwise Delta; units differ per-1%-vol / per-1%-rate / per-day yet plot on one axis | `pricing/mc_options_pricer.py:164-209` |
| MEDIUM | American LSM discounts the terminal payoff one step too many, exercised paths one too few | `pricing/mc_options_pricer.py:673-705` |
| MEDIUM | Timezone-naive timestamps *assumed* to be UTC at both storage boundaries → point-in-time gates shift by exchange offset | `data/access/storage/snapshots.py:53-60`, `mariadb.py:92` |
| MEDIUM | `except Exception: pass` around snapshot creation reports a storage failure as "you didn't pin a snapshot" | `data/access/query.py:606-609` |
| MEDIUM | Non-atomic parquet write + `inserted_count = len(valid_df)` set even when the DB write failed → job reports success for rows that never reached the DB; hardcoded `U:/` path | `data/ingestion/citi_velocity_ingest.py:64-68, 284-290` |
| MEDIUM | `decode`-time `.env` search resolves to `src/.env`, not the root `.env` → DB URLs built with empty credentials, failing as apparent network faults | `core/cfg_base.py:13-15` |
| MEDIUM | Log path is cwd-relative and does work at import | `core/logging_setup.py:7-8` |
| MEDIUM | 24 hardcoded absolute paths (`U:\PythonN`, `C:\Users\carso\anaconda3\envs\antig\python.exe`), incl. a personal conda interpreter as the *primary* Bloomberg bridge → data provenance depends on whose machine ran it | `core/hybrid_rag.py:24`, `risk/rv_analyzer.py:13`, `dash_app/components/restart_modal.py:24-25`, `data/access/providers/bloomberg.py:220,457` |
| MEDIUM | `require.txt` is a 337-line `conda list` dump with unresolvable `file:///C:/ci/...` URLs; no `pyproject.toml`; Python 3.9 (env.yml) vs 3.12 (runtime) contradiction | `requirements/` |
| MEDIUM | Function-length mandate violated ~14×: `modelling_tab.layout()` ≈ **716 lines**; `pikachu.render_worksheet_tab()` ≈ **401** | `dash_app/tabs/modelling_tab.py:44`, `dashboard/pikachu.py:224` |
| MEDIUM | loguru mandate violated: **9** loguru importers vs **250+** `logging.getLogger`; no trace-id propagation anywhere | repo-wide |
| MEDIUM | Health surface untrustworthy: a **failed** DAO probe returns `{"status": "READY", "coverage": 1.0}`; `BBG: ON`/`Wind: ON` badges are set from a value never probed | `dash_app/layout.py:494-503, 598-599` |
| MEDIUM | `theme-selector` dropdown is completely inert (no callbacks anywhere) | `dash_app/layout.py:194` |
| LOW | `eval()` escapable (dunder chain executes) but **not attacker-reachable** — formula comes from in-repo `ComputedDef`, only caller is `vision_quant_tab.py:199`. Hardening item, not an RCE. | `data/computed_registry.py:119-125` |
| LOW | `pickle.load` on local cache files | `backtest/event_study_engine.py:185`, `dash_app/tabs/equity_tab.py:193` |
| LOW | `test_path_traversal.py` asserts on its **own local helper**, not the product; the real guard `dashboard/obsidian_tab.py:32` is **untested** | root + `obsidian_tab.py` |

---

## 3. Governance finding — the audit ledger contradicts the code

This is the root cause of §2.2, and it is more serious than any individual bug.

`known_bug.md` certifies the platform **"100% RESOLVED (52/52 Routes Passing · 0 Active Defects Remaining)"**. Its remediation column lists, verbatim:

- *"Added automatic DAO fallback cache generating Top Movers Waterfall & Sector Treemaps"*
- *"Seeded historical foreign vs retail net buy cumulative lines"*
- *"Embedded complete 22-currency CFETS reference fixings table"*
- *"Pre-populated forward curve and roll monitor comparison figures"*
- *"Pre-rendered multi-scenario PnL heatmaps & Sharpe ratio rankings"*
- *"Pre-seeded ... Institutional Multi-Asset Book"*
- *"Auto-seeded 3 cross-asset candidates"*
- *"Initialized Monte Carlo paths, VaR distributions, and option payoffs on mount"*

**These "fixes" are the fabrication sites in §2.2.** The audit ledger closed defects by introducing precisely the practice `CLAUDE.md` forbids, and `known_bug.md` is committed to history. Commit `bff6c39` (*"ensure default chart figures contain pre-populated benchmark traces"*) and `tests/data/test_mock_seed.py` — which **brute-forces seeds until synthetic gold matches a real price of 1866.44** — show the same intent.

Meanwhile `CLAUDE.md:6` still asserts *"Audit Status: Architecturally remediated and institutional-grade compliant (V2.0.2)."* **Certification and code disagree.** Any future audit that trusts `known_bug.md` will re-certify the same defects.

---

## 4. What is genuinely good (do not refactor these away)

The review found real engineering quality, and it should be preserved:

- **Secrets hygiene is better than the audit text implies.** No hardcoded API keys in `src/`; `.env`, `data.db`, `*.log` are all correctly gitignored **and untracked** (verified with `git ls-files`). `.gitignore` is thorough. `connections.py:16-20` actively redacts passwords from URLs in error paths. The *only* credential exposure is the commented-out residue in §2.1.
- **DAO-First is broadly adopted** — ~183 `from src.data import dao` sites.
- **Backtest execution integrity is correct**, which is rare: `engine.py:268-296` executes prior-bar signals at today's mark (with the comment *"This removes same-close look-ahead"*), `pnl_vector.py:160` uses `target.shift(1)`, costs and turnover are charged, and `pnl_vector.py:114-125` **raises `RollDataRequiredError`** rather than zero-filling missing roll data — exemplary.
- **IR curve conventions are correct**: per-market day counts (Actual360 vs Actual365Fixed), correct calendars (TARGET, HongKong, China IB, SouthKorea Settlement), `ModifiedFollowing`, `eom=True`, and a correct `(df_start − df_end)/pv01` forward swap formula.
- **Black-Scholes d1/d2, gamma, vega, theta, rho** are all standard and correct; the GBM simulation uses the proper Itô-corrected log-Euler drift with `default_rng(seed)` (no global-state mutation). The Newton-Raphson IV solver is correct.
- **Walk-forward optimization does not contaminate train with test** (`optimization.py:319-346`).
- **VaR/CVaR sign direction is correct** in `metrics.py:193-196` (left tail, sign preserved) — contrast the sign-stripping in `event_study_engine.py:530`.
- **`backtest/data.py:143-179`** fails loudly with `RuntimeError` and enforces `AccessPolicy.BACKTEST` — the correct pattern the pricing/risk/UI layers should copy.
- **The test suite has real substance**: zero skips/xfails, 49 files asserting `DataStatus.UNAVAILABLE`, architecture guards, and an anti-fabrication test (`tests/core/test_alert_engine.py:54`).
- **`ai_quant_lab/ml_service.py`** raises rather than substituting defaults — clean.

---

## 5. Prioritised remediation

**Now (today):**
1. **Rotate the credential** in §2.1, then `git filter-repo` to purge it from the 5 commits of history.

**Then — stop the bleeding (small, local, high-impact):**
2. Delete every fabrication site in §2.2; return `DataStatus.UNAVAILABLE` and render an explicit outage state. Start with `database_tab.py`, `equity_tab.py:818`, `backtest_tab.py`.
3. Fix `public_market.py:248,274` (`tail(30)`) — the look-ahead leak.
4. Fix `facade.py:386-389` (aware-vs-naive) and move the breaker out of the per-call closure (§2.7).
5. Fix `bloomberg.py:246-251` (OHLC) and remove the unbounded `ffill` at `:154-155`.
6. Fix `metrics.py:98-100` and thread the real `risk_free_rate` through `engine.py`.
7. Scope the `verify=False` patch (§2.10).
8. Make `tests/core/test_pikachu.py` not call `sys.exit()` at import; pin `dash_mantine_components` to match the `attributes=` API. Then get a clean collection.

**Then — structural:**
9. Resolve the `src.data.dao` collision (§2.5) — it is a latent production landmine.
10. Fix the 8 drifted engine copies and make one tree canonical; **do not** delete `src/dashboard/` before relocating its 52 import sites.
11. Delete `_generate_synthetic_benchmark`, `_get_benchmark_fallback`, and `sync_freshness.get_synced_event_history`.
12. Add `.gitmodules` (or document the local-only dependency).
13. Add CI gates: ruff complexity (function length), a `logging.getLogger` ban, a secret scanner, and a test asserting every fallback path returns `UNAVAILABLE`.
14. **Correct `CLAUDE.md`** — remove the "institutional-grade compliant" claim until §2 is remediated.

---

## 6. Coverage and limitations

**Reviewed:** all of `src/pricing`, `src/risk`, `src/strategies`, `src/backtest` (Tier A deep); `src/data` incl. `access/`, `providers/`, `storage/`, `quality/`, `korea_flows/` (Tier A deep); ~45 of 54 `src/dash_app/tabs` plus `layout.py`, `router.py`, `app.py` (Tier B); `src/core`, `tests/`, repo hygiene, duplication, secrets (cross-cutting); `src/rag`, `src/analytics`, `src/vision_quant`, `src/ai_quant_lab` (Tier C light).

**Not fully covered — do not read silence as a clean bill of health:**
- `src/core` LLM/OAuth/Gmail token handling (`oauth2.py`, `gmail.py`, `llm_providers.py`, `llm_tools.py`, `api_bloomberg.py`) — **unassessed**, and a plausible next security pass.
- ~9 `dash_app` tabs not opened; ~290 test files not read individually.
- The vendored Kronos submodule (third-party; out of scope by design).
- Roughly half of Tier A's target files were not reached, because subagent fan-out below the orchestrator was blocked at depth 2 — every team worked single-threaded. The reports mark their own gaps; those gaps are real.

**Method:** findings required a quoted line or a command/probe result. Four subagent claims were rejected or corrected (§0). Sandbox read-only restrictions blocked directory enumeration and shell access for the subagents; the orchestrator re-verified every headline finding with shell access, `git`, and direct Python probes. `pytest` ground truth was obtained by the orchestrator.

**No files were modified by this review.** `CODE_REVIEW_2026.md` is the sole artifact.
