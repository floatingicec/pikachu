# AI Lab Initialization & Resilience Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Stabilize the AI Lab dashboard routes (`/ai-command`, `/llm`, `/modelling`) by implementing robust ingestion circuit breakers and graceful UI degradation.

**Architecture:** 
1. **DAO Layer Resilience**: Introduce asynchronous fetching and timeout handling in the `UnifiedDAO` ingestion pipeline.
2. **Circuit Breaker**: Add a decorator or wrapper for layout generation in `src/dash_app/router.py` to handle component-level initialization failures.
3. **UI Feedback**: Replace indefinite loading states with explicit `dmc.Alert` components for failed datasets.

**Tech Stack:** `Python`, `Dash`, `loguru`, `asyncio`, `Mantine UI`

**Spec:** `discovery_walkthrough.md`, `audit_discovery_report.json`

## Global Constraints
- **Zero Server Restart**: All changes must be hot-reloadable or safe for persistent Waitress daemon.
- **Async Safety**: Data fetching must be non-blocking.
- **Institutional Compliance**: No mock data or hardcoded pass-logic.

## Review Focus
- Check for correct implementation of `DataStatus.UNAVAILABLE` alerts.
- Verify that ingestion timeouts do not cascade to block the entire layout render.

## Task Decomposition

- [ ] **Task 1: Ingestion Timeout Handling**
    - Modify `src/data/access/dispatcher.py` to handle dataset ingestion timeouts explicitly and return a `DataStatus.UNAVAILABLE` state instead of timing out the entire thread.
    - Test: Verify with a mock timeout scenario.
- [ ] **Task 2: Circuit Breaker for Router**
    - Update `src/dash_app/router.py` to wrap the layout generation for the AI Lab tabs. If data ingestion fails or times out, return a fallback layout with an error alert.
    - Test: Navigate to `/ai-command` when the backend service is slow/unavailable and verify the alert renders.
- [ ] **Task 3: UI Feedback Implementation**
    - Add a reusable component in `src/dash_app/components/` to standardise `DataStatus.UNAVAILABLE` error reporting.
    - Test: Ensure all AI Lab modules use this component.

## Execution Method
I recommend **Native execution**, because the tasks are tightly coupled with existing routing and data-access infrastructure and I can perform immediate verification of the DOM rendering for these components.

Does the plan capture what you want, and which approach should we use?
