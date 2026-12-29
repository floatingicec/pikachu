# Multi-Chat Coordination Rules (`C:\PythonN`)

**Status:** **Wave 1 COMPLETE on `master` · Wave 2 Isolated Worktrees ACTIVE.**  
Read [docs/MULTI_CHAT_COORDINATION_BOARD.md](docs/MULTI_CHAT_COORDINATION_BOARD.md) and [.coordination/ownership_lock.json](.coordination/ownership_lock.json) before editing any file.

## 6 Hard Rules

1. **Canonical Repo Only:** All active work belongs in `C:\PythonN` (or your assigned `C:\PythonN\.worktrees\<stream>`). Never edit `U:\PythonN` — it holds diverged Dec-24 `phase4` commits (`0a6e3b7d`) not reconciled with `C:\PythonN`; do not force-overwrite it either.
2. **Check Ownership Before Editing:** Run:
   ```powershell
   C:\Users\carso\anaconda3\envs\antig\python.exe C:\PythonN\scripts\check_coordination_locks.py --stream <your-stream> <files...>
   ```
   Do not edit files returning `BLOCKED` without Coordinator (`f4b5e69d`) approval.
3. **Use Your Wave 2 Worktree:** Never run `git checkout`, `git switch`, `git stash`, `git reset`, `git add -A`, or `git add .` in shared `C:\PythonN` (`master`). Heavy Wave 2 work runs exclusively inside:
   - `rates-pages` (`cea63b16`) → `C:\PythonN\.worktrees\rates-pages-upgrade` (`feat/rates-pages-upgrade`)
   - `rates-quant` (`0289deee`) → `C:\PythonN\.worktrees\rates-quant-engines` (`feat/rates-quant-engines`)
   - `copilot` (`5e63e62d`) → `C:\PythonN\.worktrees\copilot-orchestration` (`feat/copilot-orchestration`)
4. **Frozen Shared Files:** Coordinator (`f4b5e69d`) approval is required for `assets/ag_grid_theme.css`, `assets/dashAgGridComponentFunctions.js`, `src/dash_app/components/ag_grid.py`, `src/dash_app/layout.py`, `src/data/access/facade.py`, and `src/analytics/engines/swap_pricing_engine.py`. **Preserve SiliconFlow `profile_to_provider_config()` in `copilot_graph.py`.**
5. **Preserve Shipped Wave 1 Features & Signatures:**
   - `rates_tab.py`: preserve `0289deee`'s Forward RV Grid & `7f0be59d` staleness/long-end fixes.
   - `quantlib_tab.py`: preserve `dde9cf94`'s Turn Rich/Cheap cards.
   - `router.py`: additive URL aliases only.
   - `src/pricing/rates/**`: backward-compatible public signatures only.
6. **Single-Owner Port `8050` (Mechanically Locked):** `pikachu_dash.py` now enforces a per-port OS lock (`data/logs/pikachu_dash_{port}.lock` + TCP probe). Port `8050` serves canonical `master` **only**; test worktree UIs on `PORT=8051`/`8052` with `PIKACHU_DAO_WATCHDOG_ENABLED=0`.
7. **Mechanical Git `pre-commit` Lock Hook:** `.git/hooks/pre-commit` (template in `scripts/git_hooks/pre-commit`) runs `check_coordination_locks.py --check-staged` on every commit across `C:\PythonN` and all `.worktrees/*`, blocking cross-stream edits and unapproved commits to `master` (Coordinator merges set `PIKACHU_COORDINATOR_OVERRIDE=1`).
8. **One-Way NAS Backup:** `U:\PythonN` (`0a6e3b7d`) is archived at `archive/u-phase4-2026-12-24`; all 7 missing Phase 4 hardening fixes + 3 missing Phase 3 test files are reconciled into `C:\PythonN` `master`. Sync backup exclusively via `scripts/sync_nas_backup.ps1` → `U:\PythonN_canonical.git`.

## Quick Ownership Table

| Stream | Chat ID | Status / Worktree | Exclusive Zone |
| :--- | :--- | :--- | :--- |
| `rates-pages` | `cea63b16` | Wave 2 `.worktrees\rates-pages-upgrade` | Phase A–D tabs, `rates_desk_chrome.py`, `rates_bg_jobs.py`, `rate_decision.py`, `rates_tab.py`, `quantlib_tab.py`, `router.py` (additive) |
| `rates-quant` | `0289deee` | Wave 2 `.worktrees\rates-quant-engines` | `src/pricing/rates/**`, `rates_forward_rv_engine.py`, `tests/pricing/*` (no UI edits) |
| `copilot` | `5e63e62d` | Wave 2 `.worktrees\copilot-orchestration` | `src/core/capabilities/**`, `copilot_graph.py`, `llm_providers.py`, `llm_tools.py`, `copilot_widget.py`, `src/gateway/**` |
| `korea` | `7fed2ed4` | Wave 1 merged (`5e5facfd`) | `korea_flows_*`, `src/data/korea_flows/**`, `tests/unit/test_korea_*` (AG Grid frozen) |
| `fx-forward` | `dde9cf94` | Wave 1 merged (`15b273e3`) | `turn_predictor.py`, `fx_points_engine.py`, `fwdscanner.py`, `test_turn_predictor.py` |
| `rag` | `b9f0aedc` | Wave 1 merged (`6be62ef5`) | `config/harvester_rules.yaml`, `rag_harvester_view.py`, `src/rag/ingestion/**`, `tests/rag/**` |
| `coordinator` | `f4b5e69d` | `C:\PythonN` (`master`) | `.gitignore`, `AGENTS.md`, board/locks, `check_coordination_locks.py`, port `8050`, Wave 3 merges |
