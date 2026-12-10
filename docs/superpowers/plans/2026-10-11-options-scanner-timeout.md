# Options Scanner Interactive Timeout Remediation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Increase the interactive timeout for options scanning to accommodate variable market data latency while maintaining browser responsiveness.

**Architecture:** Update the interactive callback in `src/dash_app/tabs/fxvol_tab.py` to use a more forgiving timeout or an asynchronous pattern consistent with the Pikachu architecture standards.

**Tech Stack:** Python, Plotly Dash, ThreadPoolExecutor.

**Spec:** CLAUDE.md

## Global Constraints

- **Zero Mock / Synthetic Data Policy**: Strictly enforced.
- **Controlled Concurrency**: Limited to <= 2 concurrent browser contexts.
- **Logging**: Use `import logging; logger = logging.getLogger(__name__)`.
- **Max Function Length**: 50 lines.

## Review Focus

1. **Market Data Latency**: What if market data takes 10s to respond? The UI should handle this gracefully.
2. **Interactive Timeout**: What is the acceptable delay for a user-triggered scan?
3. **Resource Leakage**: Do threads from `ThreadPoolExecutor` correctly terminate?
4. **Data Status**: Does the scanner signal `DataStatus.UNAVAILABLE` when the timeout is reached?
5. **Circuit Breaker**: Does the circuit breaker for DAO fetching trigger correctly on repeated timeouts?

---

### Task 1: Increase Timeout and Add Better Diagnostic Logging

**Files:**
- Modify: `src/dash_app/tabs/fxvol_tab.py:484`

**Interfaces:**
- Consumes: None.
- Produces: Increased timeout in `compute_options_scanners`.

- [ ] **Step 1: Increase the timeout in `src/dash_app/tabs/fxvol_tab.py`**

Modify line 484 to increase `timeout=3.0` to `timeout=10.0` to provide a larger buffer for data ingestion.

- [ ] **Step 2: Add logging to `compute_options_scanners`**

Add `logger.info("Starting options scan...")` and `logger.error("Options scan timed out after 10s")` to the scanner callback for observability in `outputs/system_audit.log`.

- [ ] **Step 3: Verification**

Monitor `outputs/system_audit.log` while triggering the options scanner in the UI to ensure the timeout logs appear as expected and the scan completes within the new 10s window.

- [ ] **Step 4: Commit**

```bash
git add src/dash_app/tabs/fxvol_tab.py
git commit -m "feat: increase options scan timeout and improve logging"
```
