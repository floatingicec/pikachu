# Remediation Plan — Pikachu Dashboard (from the live browser audit of 2026-10-07/08)

**Source of truth:** `audit_discovery_report.json` (252 defects, 68/68 routes, 208 inner tabs) and
`discovery_walkthrough.md`. Every workstream below cites the defect IDs that produced it, the rendered
evidence, and the concrete file to change. Nothing here is inferred from source alone — each item was
observed on the live DOM at `http://127.0.0.1:8050/` or in the daemon log `outputs/system_audit.log`.

**Severity mix:** P0 105 · P1 104 · P2 45.

**Definition of done for every item:** the defect ID disappears from a re-run of the harness on the
affected route(s), with a pytest test added (TDD is mandatory per `CLAUDE.md`), and no synthetic data,
raw SQL, or hard-coded absolute paths introduced.

---

## Phase 0 — make the failures diagnosable — **DONE (2026-10-08)**

Several HTTP-500 callbacks could not be attributed to a Python exception because production Dash
returns a generic 500 body and the traceback is not always written to the log sink.

1. **Surface callback exceptions — DONE.** `src/dash_app/callback_guard.py` wraps every
   non-background callback (background ones are skipped because their manager inspects the handler
   signature) and logs `callback FAILED: <callback id>` plus the full stack through the loguru
   pipeline, then re-raises so Dash behaviour is unchanged. Boot check
   (`scripts/audit_browser/verify_app_boot.py`): app imports in 29.9 s,
   **133 / 133 callbacks wrapped**, `/healthz` registered. Idempotent; 4 unit tests.
2. **Server-log capture — CORRECTED, no code change needed.** `dash_err.log` is **not** stale in the
   current deployment: 280 KB, mtime identical to `outputs/system_audit.log`, and it holds 12 real
   tracebacks. My earlier "stale redirect" call described a differently-launched daemon instance, not
   a standing defect. Both sinks are live and the audit harness tails both
   (`SERVER_LOGS = [outputs/system_audit.log, dash_err.log]`).
   **This changes W4 below:** the 500s are not 32 unrelated callback bugs. Every traceback in
   `dash_err.log` is the same shape —
   `RuntimeError: Bloomberg returned no history for requested symbols; wind refresh failed: wind
   worker timed out after 15s; … provider circuit breaker is open …` — i.e. **unhandled provider
   availability errors surfaced as 500s**, which belongs with the circuit-breaker work in Phase 2.
3. **Health endpoint — DONE.** `GET /healthz` (registered on the Flask server by
   `src/dash_app/app.py`) returns `{"status":"ok","service":"pikachu-dash","time":…}`; `?probe=1`
   adds a DAO round-trip (`{"status": <DataStatus>, "rows": n, "warnings": [ … ]}`). The payload
   builder lives in `src/dash_app/health.py` so it is unit-testable without booting the app; it never
   raises. Becomes reachable on the live daemon after the next restart.


---

## Phase 1 — P0 blockers (105 defects)

### W1 · `src/pricing/c_vari.py` — NameError and empty-frame fallbacks  → 16 defective routes
* Evidence: `AUD-0054, AUD-0055, AUD-0066, AUD-0067, AUD-0086, AUD-0087, …` on `/pretrade`,
  `/quantlib`, `/scenario`, `/trade-expression`; daemon log: **`c_vari.load : cp1 load error` (25×)**,
  **`name 'sdl' is not defined` (25×)**, **`c_vari.load : empty df` (24×)**.
* Root cause (verified in source): `src/pricing/c_vari.py` calls `sdl.load_wind(...)` at **line 154**
  and `sdl.load_csv(...)` at **line 160**, but `sdl` is never imported or defined in the module — the
  blanket `except Exception` at line 164 swallows the `NameError`, logs `cp{N} load error`
  (line 165) and `name 'sdl' is not defined` (line 166), then line 168-172 logs `empty df` and leaves
  `df_raw` empty. That is exactly the three log signatures seen 74 times in the audit window.
* Fix (**revised after tracing the callers** — do *not* restore `sdl`): `sdl` was
  `src/data/s_data_load.py`, deleted by commit **8c02f73 "refactor(data): remove legacy data access
  paths"** (2026-07-29) while commit **abbc610** migrated the other consumers to the unified DAO.
  `src/pricing/c_vari.py` was missed: 17+ `sdl.*` call sites remain, so **every** `c_vari.load()` has
  raised `NameError` since that date. The correct fix is to finish the migration:
  1. `src/strategies/signal_base.py:127-155 load_price_series()` → `dao.market.history(HistoryRequest(...))`
     (`src/data/access/facade.py:177`), handling `DataResult` via `require_usable()` /
     `DataStatus.UNAVAILABLE` instead of `except Exception: return None` (line 154-155) — that second
     bare except is what has been silently starving every strategy of its price series.
  2. Same for `src/vision_quant/utils.py:112`, `src/strategies/China_routine.py:13`,
     `src/strategies/CBBC_sql.py:19`; then quarantine/delete `c_vari.py` and the four legacy
     `src/backtest/*` scripts that still import it.
  3. Fix the *second* latent NameError: `src/data/s_data_analysis.py:1048/1050` calls `c_vari(...)`
     without importing it (`rel_perf` with a string ticker).
* Blast radius (**corrected** — the engine, not the tabs): the 13 248 records cluster in exactly four
  10-minute buckets (02:22, 02:23, 23:56, 23:57), and the lines immediately preceding each burst are
  `src.strategies.fwdscanner:_fetch_data` → `src.analytics.engines.trade_idea_funnel_engine:
  generate_and_save_all_ideas` → `src.risk.asymmetry_scanner:scan_vol_surface`. The caller is therefore
  the **idea-generation / signal pipeline**, which runs the strategy suite (each strategy calling
  `load_price_series`) in a loop. My earlier route attribution (`/pretrade`, `/quantlib`, `/scenario`,
  `/trade-expression`) was the audit window that merely *contained* the burst — with two workers those
  attributions can cross over, and driving `/trade-expression`, `/scenario` (and even `/funnel`) on
  demand produced **zero** records because a populated idea store short-circuits regeneration.
  Treat the route field on those defects as approximate; the engine above is the real subject.
* Status: **DONE + verified live (A/B)**.
  * Before (23:55–23:58, same engine active): **6 624** `c_vari` ERROR records, no surfacing of the
    real cause.
  * After the fix (01:19–01:24, engine active again): **0** `c_vari` records and
    **286** explicit warnings from the new loader, e.g.
    `src.strategies.signal_base:load_price_series:158 — load_price_series(USDHKD Curncy):
    status=DataStatus.UNAVAILABLE bloomberg: provider circuit breaker is open; …`
  * Changed: `signal_base.load_price_series` and `vision_quant.utils.fetch_ohlcv` → `dao.market.history`;
    `c_vari.sdl` is a loud typed shim (`LEGACY_LOADER_REMOVED`); `c_vari.load()` records
    `DataStatus.UNAVAILABLE`; `s_data_analysis.rel_perf` uses a DAO helper.
  * Tests: 8 new regression tests (`tests/strategies/test_c_vari_legacy_loader_migration.py`) plus the
    81-test DAO policy/migration suite pass; one stale test corrected
    (`tests/backtest/test_hsi_data_access.py` patched `dao` while the module had migrated to
    `unified_dao` — pre-existing failure, unrelated to this change).
  * Real-DAO smoke test: `load_price_series("EURUSD")` → 86 rows, last trading day **2026-10-06**,
    close 1.12590 (previously a silent `None`).
  * Follow-up: 10 distinct instruments (JYSOA5/KWSW5/THBOS5/JYSOA2/KWSW2/THBOS2/JYSOA10/KWSW10 …)
    are UNAVAILABLE **because the provider circuit breakers are open** — see W6/W7/W8.
* Effort **M** (contained: three call sites + quarantine). Verify: after a **daemon restart** (the
  running process still holds the old modules; `router.py` only hot-reloads `registry` and
  `seasonality_scanner`), re-drive the pipeline through the UI and confirm the log shows zero
  `src.pricing.c_vari` records, then re-run the audit harness on `/funnel`, `/pretrade`, `/signal-radar`.

### W2 · SQLite connection-configuration conflict → 6 defects
* Evidence: `AUD-0020, AUD-0021` (`/korea-flows`), `AUD-0074, AUD-0075` (`/quantlib`),
  `AUD-0089, AUD-0090` (`/scenario`); message: *"Can't open a connection to same database file with a
  different configuration than existing connections"*.
* Root cause: two connection styles point at the same file in one process (likely a read-only
  `?mode=ro&immutable=1` URI vs a read-write connection) inside the DAO layer.
* Fix: single connection factory in `src/data/dao` (one URI/PRAGMA configuration per file), pooled;
  ban ad-hoc `sqlite3.connect` outside it.
* Effort **M**. Verify: `/korea-flows` KPI banner populates without `Connection Error`.

### W3 · Exceptions raised inside background threads → 23 defects
* Evidence: `AUD-0005, AUD-0006, AUD-0010, AUD-0011, AUD-0015, AUD-0016, AUD-0023, …`; tracebacks
  begin at `threading.py::_bootstrap` and end in Dash's update-component path.
* Root cause: work dispatched to threads without an exception boundary; failures surface as 500s.
* Fix: wrap thread/background-callback bodies in `try/except` that logs with context and returns a
  degraded component (not a 500); move heavy work to Dash background callbacks with the configured
  `background_callback_manager`, per `CLAUDE.md`.
* Effort **M** (mechanical, wide). Verify: those routes re-run with zero tracebacks.

### W4 · Remaining HTTP-500 callbacks on 20+ routes → 32 defects
* Evidence: `AUD-0001…AUD-0012, AUD-0013, AUD-0017…AUD-0019, AUD-0024…AUD-0028, AUD-0030, …` on
  `/agents`, `/ai-command(-center)`, `/basis`, `/central-bank`, `/cftc`, `/commodity`, `/correlations`,
  `/cross-asset-signals`, `/cta`, `/korea-flows`, `/kronos`, `/llm`, `/llm-profiles`, `/logs`,
  `/macro-alert`, `/macro-regime`, `/market-pulse`, `/modelling`, `/monte-carlo`, `/portfolio`, …
* **Revised after Phase 0:** these are not 32 independent bugs. With tracebacks now surfaced,
  `dash_err.log` shows all 12 captured failures are the same class —
  `RuntimeError: Bloomberg returned no history for requested symbols; wind refresh failed: wind worker
  timed out after 15s; … provider circuit breaker is open …` — i.e. **provider-availability errors
  escaping the callbacks**. So the work splits into:
  (a) a shared guard that converts `DataAccessError`/provider `RuntimeError` into the
  `DataStatus.UNAVAILABLE` alert the Zero-Mock policy already prescribes (instead of a 500), and
  (b) the circuit-breaker/back-off fix in Phase 2, which removes the underlying failures.
* Effort **M–L**, parallelisable per tab. Verify per route, and re-check `dash_err.log` for new
  traceback shapes.

### W5 · Remove fabricated RV statistics (Zero-Mock violation) → 1 defect (MBO-005)
* Evidence: `rates_rv_scanner_tab.py:108-126` fabricates `1D Chg (bp) = 0.5`, `Mean = Live − 0.05`,
  `Std = 0.12`, **`Z-Score = 0.42` for every tenor** whenever the DAO snapshot is empty — presented in
  the RV table and flat-lining the Z-score bar chart.
* Fix: delete the synthetic branch; return the already-implemented `DataStatus.UNAVAILABLE` alert
  (`:128-138`).
* Effort **S** (P0 because it is fabricated risk data).

---

## Phase 2 — P1 data integrity & availability (104 defects)

> **New lead (from the W1 fix, 2026-10-08 01:19).** The migrated loader now reports *why* data is
> missing: `bloomberg: provider circuit breaker is open; wind: provider circuit breaker is open;
> public_market: provider circuit breaker is open; no provider …`. So a large slice of the
> "data unavailable / BLOCKED / BBG: OFF" state is **provider circuit-breaker state**, not missing
> ingestion — while a direct `EURUSD` query through the DAO returned 86 rows to 2026-10-06.
> Investigate breaker reset/back-off and its interaction with the header cut (`AS OF: 2026-09-28`)
> before spending effort on re-ingestion: check `src/data/access/circuit_breaker.py` plus whatever
> opens the breakers, and whether the dashboard's freshness probe shares the breaker.

### W6 · Governed datasets never published → 25 defects
* Evidence: `AUD-0109…AUD-0117, …` — `equity.china.connect_flows` and
  `equity.china.market_temperature` ("has not been published to the unified data store"), plus
  `[playbook] Canonical release history unavailable for US CPI MoM` (`event_playbook.py:317`) and
  `Error fetching FOMC dots: Data access result is not usable` (`rate_decision.py:332`).
* Fix: either ingest + register the datasets in `UnifiedDAO`/registry, or (if genuinely unavailable)
  remove the surfaces that depend on them and keep the current graceful alerts. Do not silently
  substitute values.
* Effort **L** (data engineering). Verify: alerts gone on `/equity`, `/nowcast`, `/positioning`.

### W7 · Bloomberg coverage gaps → 9 defects + 20 zero-row securities
* Evidence: `AUD-0167…AUD-0175` — `bw: bdp error`, `bw: bdh error`, empty `[]` responses, and
  **`Unknow security`** for `CNH3MDF Index`, `HIBOR3M Index`, `TONA3M Index`, `SORACURN Index`;
  zero-row returns: `YCSW0015 Index` (20×), `YCSW0303`, `GJGB10`, `JYSO10`, `CCSWNI5/10`, `GVSK10YR`,
  `KWSWO5`, `ADSW10`, `USGG10YR`, `YCSW0230`, `YCSW0571`.
* Fix: correct the ticker registry entries (`src/core/dao/registry.py`) for the four mistyped
  securities; add retry/backoff + a circuit breaker on empty responses; surface "0 rows for
  <security>" in the data-quality banner (it already computes quality issues).
* Effort **M**. Verify: `/rates`, `/database`, `/curve-hub` re-run — zero-row count drops.

### W8 · Stale cuts and stale series → 3 defects
* Evidence: `AUD-0201` — every view renders `AS OF: 2026-09-28` (9 days behind runtime) with
  `BLOCKED` / `BBG: OFF` / `WIND: OFF` and *"data access is unavailable"* while the daemon log shows
  successful live Bloomberg fetches; `AUD-0202` — `/rates` **Cycle Regime** max date 2026-07-24
  (75 days); `AUD-0203` — **Taylor Rule** max date 2026-06-20 (109 days).
* Fix: reconcile the header data-cut/status with the actual feed state (the current contradiction
  misleads every analyst); repair the freshness validator/ingestion trigger for the two `/rates`
  panels.
* Effort **M**. Verify: header shows the true cut; stale-date defects disappear.

### W9 · Scanner returns nothing for a valid instrument → 1 finding
* Evidence: `/trade-scanner` renders *"No active trade candidates found for **USDJPY Curncy**"* with
  a G10 pair and default thresholds (`ts-scan-btn` clicked after typing the ticker).
* Fix: inspect confidence/threshold defaults and the candidate pipeline; either widen defaults or
  state explicitly why no candidates exist (which model components were evaluated).
* Effort **M**.

---

## Phase 3 — P2 usability & rendering (45 defects)

### W10 · Cold-load latency blocks a WSGI worker → 10 defects
* Evidence: `AUD-0212…AUD-0226` — `/fxvol` **55.996 s**, `/cta` **30.815 s**, `/korea-flows`
  **18.039 s**, `/commodity` **9.893 s**, `/equity` **4.690 s**; root cause in
  `src/dash_app/router.py:123` (`importlib.import_module` + `reload` inside the routing callback).
* Fix: pre-import tab modules at startup (or lazy-load off the request path / in a background
  callback) and render a skeleton meanwhile. Remove the unconditional `importlib.reload` used for
  hot-reload in production paths.
* Effort **M**. Verify: loguru cold-load warnings disappear; `/fxvol` renders on first visit.

### W11 · Stuck spinners and blank views → 15 defects
* Evidence: `AUD-0205…AUD-0221` — visible `dash-spinner` never cleared on `/cfets`, `/cftc`,
  `/commodity`, `/cta`, `/curve-monitor`, `/data-ingestion`, `/fxvol`, `/llm-profiles`, `/vision-quant`;
  `/rates → CB Pricing` stayed blank behind `EXECUTING … Data feed wait / heavy compute…` for 36 s+
  (interactive evidence, screenshots in `outputs/audit_audit_screens/`).
* Fix: move heavy callbacks off the request path (`background=True`), add client-visible progress and
  a timeout that converts to a diagnostic alert instead of an endless spinner.
* Effort **M–L**.

### W12 · Inner tab switches that never settle → 22 defects
* Evidence: `AUD-0206…AUD-0230`; 15 of them in `pikachu_pretrade_tabs.py`
  (e.g. *'📊 Positioning Heatmap'*, *'📈 Time Series'*, *'🎯 Gamma Exposure'*, *'📊 Playbook Summary'*,
  *'📈 Reaction Chart'* did not settle).
* Fix: audit those tab callbacks for synchronous heavy work / exceptions on activation; make each tab
  render a deterministic placeholder when its data is missing.
* Effort **M**.

### W13 · Presentation defects → 3 defects
* `AUD-0248` — Latin-1 mojibake in rendered text: `rates_rv_scanner_tab.py:43` (`ðŸ” Rates Relative
  Value Scanner`) and `:65` (`â–¶ Run RV Scan`). **S** — re-encode the literals.
* `AUD-0229` — Monte Carlo statistics table printed raw doubles (`100.87882033891486`).
  **DONE + verified live**: new shared helper `src/dash_app/utils/table_format.py::numeric_columns`
  applies `type="numeric"`, `format={"specifier": ".4f"}` to float columns; wired into the four
  `dash_table.DataTable` constructions in `src/dash_app/tabs/monte_carlo_tab.py` (it also DRYs the
  duplicated inline column builder). Re-driving `/monte-carlo` through the UI: **0 cells with ≥8
  decimal places remain** (worst is 6 dp, which is the pricing module's deliberate `f"{v:.6f}"`
  formatting for STDs/Greeks — a style choice, not the defect, so `mc_options_pricer.py` was left
  alone). 3 unit tests.
* `/vision-quant`, `/signal-radar`, `/funnel` thin-content findings — confirm intended empty states.

---

## Phase 4 — prevention (guardrails so this does not recur)

1. **Synthetic-data lint**: a pytest that greps tab/engine modules for literal constant metrics in
   fallback branches (the W5 pattern) and for `np.random` in UI fallbacks.
2. **Callback error contract**: every callback wrapped by a decorator that logs `callback_id` +
   traceback and returns a `dmc.Alert` on failure.
3. **Latency budget test**: CI test that renders each route through the harness and fails if any
   cold-load warning > 5 s (today: `/fxvol` 56 s).
4. **Data-quality gate**: fail the dashboard build if a registered governed dataset has never been
   published (would have caught W6 before release).
5. **Re-run the audit as a regression suite**: `scripts/audit_browser/run_route_audit.py` +
   `aggregate_audit.py` are deterministic; compare `total_bugs_found` per route before/after each
   fix batch.

---

## Suggested sequencing

| Batch | Contents | Expected effect |
|---|---|---|
| 1 (1–2 days) | Phase 0 + W1 + W5 + W13 | removes fabricated data and the single most repeated server error (50 log records) |
| 2 (2–3 days) | W2 + W3 + W4 | clears the P0 500/traceback class (≈60 defects) |
| 3 (1 week) | W6 + W7 + W8 + W9 | data availability/freshness integrity |
| 4 (1 week) | W10 + W11 + W12 | usability: no more blank views or blocked workers |
| 5 (ongoing) | Phase 4 | regression prevention |

## How each fix is verified

```powershell
# re-drive only the affected routes through the real UI and regenerate the ledger
python scripts/audit_browser/run_route_audit.py --routes "/fxvol,/rates,/quantlib" --worker verify --budget 150
python scripts/audit_browser/aggregate_audit.py
python scripts/audit_browser/triage_defects.py     # workstream counts must drop
```

A workstream is closed when its defect IDs are absent from the regenerated
`audit_discovery_report.json` and the corresponding pytest passes.
