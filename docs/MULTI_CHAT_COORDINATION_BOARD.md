# Multi-Chat Coordination Board (`C:\PythonN`)

**Updated:** `2026-12-31 01:10 HKT`  
**Status:** **WAVE 1 + WAVE 2 PHASES A–D + COPILOT PHASE 2/2b 100% COMPLETE ON `master` (`2604fd22`)**  
**Coordinator Chat:** [Argon Pikachu Orchestrator v2](conversation://f5496ba6-067a-43ff-9acc-a92ea5b916c0) (`f5496ba6-067a-43ff-9acc-a92ea5b916c0`)  
**Canonical Repo:** `C:\PythonN` (`master`)  
**Machine-Readable Lock Registry:** [ownership_lock.json](file:///C:/PythonN/.coordination/ownership_lock.json)  
**Pre-Edit Lock Check:** `C:\Users\carso\anaconda3\envs\antig\python.exe C:\PythonN\scripts\check_coordination_locks.py --stream <your-stream> <files...>`

> [!NOTE]
> **`U:\PythonN` Archived & Push-Only Backup Active:** `U:\PythonN` `master` (`0a6e3b7d`) is archived safely on `archive/u-phase4-2026-12-24`. All 7 missing Phase 4 backtest hardening fixes + 3 missing Phase 3 test files are reconciled into `C:\PythonN` `master`. Backup sync runs one-way via `scripts/sync_nas_backup.ps1` → `U:\PythonN_canonical.git` (fetching `canonical-master` into `U:\PythonN` without touching its working tree).

## Mechanical Guardrails Active
- **Git `pre-commit` Hook:** `scripts/git_hooks/pre-commit` → `.git/hooks/pre-commit` invokes `check_coordination_locks.py --check-staged` across `C:\PythonN` and all `.worktrees/*` (`PIKACHU_COORDINATOR_OVERRIDE=1` for Coordinator merges).
- **Single-Instance Per-Port Lock:** `pikachu_dash.py` acquires `data/logs/pikachu_dash_{port}.lock` + exclusive TCP probe before launching Waitress/watchdog. Use `PORT=8051`/`8052` + `PIKACHU_DAO_WATCHDOG_ENABLED=0` for feature worktree UAT.

---

## 1. Wave 1 Consolidation — COMPLETE (`C:\PythonN` `master`)

All 5 Wave 1 streams are cleanly consolidated onto `C:\PythonN` `master` with atomic commits:

| Stream | Chat | Commit SHA(s) on `master` | Scope Consolidated |
| :--- | :--- | :--- | :--- |
| **`rates-quant`** | [Argon / Rates RV](conversation://0289deee-74b6-45e0-a7b8-f16d98177f75) (`0289deee`) | `b95c02de..44d8db7d`, `7f0be59d` | Forward RV Grid, real-vol rolldown, long-end 20Y/30Y slope extrapolation, staleness flags (`feat/forward-rv-grid` archived pointer preserved at `7f0be59d`) |
| **`fx-forward`** | [FX Forward Pricing](conversation://dde9cf94-184b-4117-a326-4c780e4245dc) (`dde9cf94`) | `15b273e3` | `>=50bps` Turn Rich/Cheap trade ideas + `ForwardScanner` bias fix |
| **`rag`** | [RAG](conversation://b9f0aedc-6c3e-4208-b653-1eda4c174b3d) (`b9f0aedc`) | `6be62ef5` | Harvester relevance scoring + 5-layer AI chain scope |
| **`korea` + AG Grid** | [Korea](conversation://7fed2ed4-fb92-475c-b147-2ec90cec85ca) (`7fed2ed4`) | `5e5facfd` | Institutional display overhaul, ECOS `802Y001` sync, shared AG Grid polish (AG Grid now **FROZEN**) |
| **`copilot` + SiliconFlow** | [AI Copilot Eval](conversation://5e63e62d-509d-473e-9e6c-f2fe9fd322da) (`5e63e62d`) + Coordinator | `a09680a2` | 32-capability registry, QuantLib 1.43 swap fix, DAO intelligence, MCP server, SiliconFlow wiring |

---

## 2. Wave 2 Isolated Worktrees & Ownership Matrix

| Stream | Chat | Status | Worktree Path & Branch | Exclusive Zone | Key Constraint |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`rates-pages`** | [Rates Fixing / Pages](conversation://cea63b16-d8a3-4693-a286-558cb00173e1) (`cea63b16`) | `WAVE_2_READY_WORKTREE` | `C:\PythonN\.worktrees\rates-pages-upgrade` (`feat/rates-pages-upgrade`) | `rates_desk_chrome.py`, `rates_bg_jobs.py`, `rate_decision.py`, Phase A–D tabs (`curve_hub`, `curve_monitor`, `cb_policy`, `singapore_rates`, `interbank_liquidity`, `india_rates`, `bond_issuance`, `rates_rv`, `xva`, `vol_lab`), `rates_tab.py`, `quantlib_tab.py`, `router.py` | **UNBLOCKED** inside worktree only! Preserve `0289deee`'s Forward RV Grid & `7f0be59d` staleness/long-end (`rates_tab.py`), `dde9cf94`'s Turn Rich/Cheap cards (`quantlib_tab.py`), and keep `router.py` additive-only. No edits to `src/pricing/rates/**`. |
| **`rates-quant`** | [Argon Pikachu Orchestrator v2](conversation://f5496ba6-067a-43ff-9acc-a92ea5b916c0) (`f5496ba6`) | `WAVE_2_READY_WORKTREE` | `C:\PythonN\.worktrees\rates-quant-engines` (`feat/rates-quant-engines`) | `src/pricing/rates/**`, `src/analytics/engines/rates_forward_rv_engine.py`, `tests/pricing/test_*rates*`, `test_forward_rv_grid.py`, `test_rolldown_matrix_realised_vol.py`, `test_curve_history_allow_ingest.py` | **Engines only** — NO UI tab edits (`rates_tab.py`, `quantlib_tab.py`, `router.py`). Keep public signatures backward-compatible. |
| **`copilot`** | [AI Copilot Eval](conversation://5e63e62d-509d-473e-9e6c-f2fe9fd322da) (`5e63e62d`) | `WAVE_2_READY_WORKTREE` | `C:\PythonN\.worktrees\copilot-orchestration` (`feat/copilot-orchestration`) | `src/core/capabilities/**`, `copilot_graph.py`, `llm_providers.py`, `llm_tools.py`, `mcp_client.py`, `tool_schema.py`, `copilot_widget.py`, `src/gateway/**`, `tests/core/test_capability_registry.py`, `tests/gateway/**` | MUST preserve `profile_to_provider_config()` SiliconFlow fix. Wrap engines via read-only adapters; no tab UI rewrites. |
| **`korea`** | [Korea](conversation://7fed2ed4-fb92-475c-b147-2ec90cec85ca) (`7fed2ed4`) | `WAVE_1_MERGED_IDLE` | Merged (`5e5facfd`) | `korea_flows_*`, `src/data/korea_flows/**`, `tests/unit/test_korea_*` | Shared AG Grid files are now **FROZEN**. |
| **`fx-forward`** | [FX Forward Pricing](conversation://dde9cf94-184b-4117-a326-4c780e4245dc) (`dde9cf94`) | `WAVE_1_MERGED_IDLE` | Merged (`15b273e3`) | `turn_predictor.py`, `fx_points_engine.py`, `fwdscanner.py`, `tests/pricing/test_turn_predictor.py` | `quantlib_tab.py` handed off to `rates-pages` for Wave 2 Phase D. |
| **`rag`** | [RAG](conversation://b9f0aedc-6c3e-4208-b653-1eda4c174b3d) (`b9f0aedc`) | `WAVE_1_MERGED_IDLE` | Merged (`6be62ef5`) | `config/harvester_rules.yaml`, `rag_harvester_view.py`, `src/rag/ingestion/**`, `tests/rag/**` | Complete on `master`. |
| **`coordinator`** | [Argon Pikachu Orchestrator v2](conversation://f5496ba6-067a-43ff-9acc-a92ea5b916c0) (`f5496ba6`) | `ACTIVE_COORDINATOR` | `C:\PythonN` (`master`) | `.gitignore`, `AGENTS.md`, `docs/MULTI_CHAT_COORDINATION_BOARD.md`, `.coordination/**`, `scripts/check_coordination_locks.py`, `test_copilot_siliconflow_profile.py` | Owns frozen shared files, Wave 3 merges, and single-PID port `8050`. |

---

## 3. Frozen Shared Files (Post-Wave 1)

Coordinator (`f5496ba6`) approval required to edit:
- `assets/ag_grid_theme.css`
- `assets/dashAgGridComponentFunctions.js`
- `src/dash_app/components/ag_grid.py`
- `src/dash_app/layout.py`
- `src/data/access/facade.py`
- `src/analytics/engines/swap_pricing_engine.py`

---

## 4. Wave 2 Merged Milestones & Wave 3 Plan

| Batch | Commit SHA(s) on `master` | Scope Merged |
| :--- | :--- | :--- |
| **Wave 2 Batch 1 (`rates-quant` + `rates-pages` Phase A)** | `10105725`, `9fb79b3c` | Cross-market beta spreads, multi-window regression, curve dynamics, `rates_desk_chrome.py`, `rates_bg_jobs.py`, `/curve-hub`, `/curve-monitor`, `/cb-policy` |
| **Wave 2 Batch 2 (Lock/PID fix + Phase B + Copilot Phase 2)** | `13181dfe`, `eefc1a8a`, `4afb471f` | Windows PID-header lockfile overwrite fix, `/rates-rv` dynamic cards & Funnel staging, `/rates` Curve Dynamics & Beta Spread panel, `DESK_COMMAND_SPECS` (8 desks) + 7 `configure_*_page` relay tools |
| **Wave 2 Batch 3 (Phase C + Copilot Phase 2b Relay Consumers)** | `6b642678` (`94a5dca5`), `8fb4cc46` (`24947329`) | `/singapore-rates` provenance/UNAVAILABLE annotations/staging, `/interbank-liquidity` SG de-dup + `/india-rates` alias, `/bond-issuance` zero-mock + live `dao.market.latest_quotes` FX divisors, and `consume_copilot_page_command` consumers across all **7 flagship desks** (`/rates`, `/rates-rv`, `/curve-hub`, `/cb-policy`, `/fxvol`, `/fx-carry`, `/portfolio`) |
| **Wave 2 Batch 4 (Phase D Stage 1 & Stage 2 — COMPLETE)** | `ffde2ae3` (`80556be5`), `2604fd22` (`4b7bed63`) | `irs_xva_engine.py` (humped IRS CVA/DVA/FVA/PFE + gap-safe realized vol), `bachelier_vol_cube.py` (Normal-SABR cube + DB-only `pricing.swaption_vol_cube`/`MOVE Index` check), `/quantlib` (`Sample Data` removed, live DAO curve loader, Turn Idea staging preserving Turn Rich/Cheap cards), `/xva` (`xva-irs` 4th flagship tab), `/vol-lab` (`tab-swaption-cube` 5th flagship tab) |

**Temporary Phase 2b Lock Grants:** Reverted (`fxvol_tab.py`, `fx_carry_tab.py`, `portfolio_tab.py` removed from `copilot.exclusive_globs` after `8fb4cc46` merged).

**Wave 3 — Sequential Verified Merge Protocol:**
1. Confirm zero file overlap between active worktree branches and run `check_coordination_locks.py`.
2. Merge sequentially into `C:\PythonN` `master`, fast-forward all 3 worktrees, and run combined pytest + callback graph check.
3. Sync one-way NAS backup (`scripts/sync_nas_backup.ps1` → `U:\PythonN_canonical.git`).
4. Perform **ONE** clean single-PID restart of port `8050` (verify `/healthz` HTTP `200` and `LOCKFILE_PID == LIVE_PID`).

---

## 5. Pre-Edit Verification Command

```powershell
C:\Users\carso\anaconda3\envs\antig\python.exe C:\PythonN\scripts\check_coordination_locks.py --stream <your-stream> <files...>
```

Valid `--stream` values: `korea`, `copilot`, `rates-quant`, `rates-pages`, `fx-forward`, `rag`, `coordinator`.
