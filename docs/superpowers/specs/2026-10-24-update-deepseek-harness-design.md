# Design: Updating DeepSeek Harness CLI (`@deepseek-ai/dsh`)

## Goal
Upgrade the global DeepSeek Harness (`@deepseek-ai/dsh`) installation from version `0.2.0-rc.2` to the latest release candidate `0.2.1-rc.2`, and verify CLI operability.

## Context & Target
* **Package:** `@deepseek-ai/dsh`
* **Distribution Tag:** `latest` (`0.2.1-rc.2`)
* **Registry:** npm (`https://registry.npmjs.org/`)
* **Execution Location:** Global npm modules directory (`C:\Users\carso\AppData\Roaming\npm`)

## Architecture & Steps
1. **Pre-check:** Verify no active `dsh` or orphan `node` processes hold locks on the package files.
2. **Upgrade Execution:** Run `npm install -g @deepseek-ai/dsh@latest`.
3. **Verification:**
   - Execute `dsh --version` and assert output matches `0.2.1-rc.2`.
   - Execute `dsh --help` to ensure runtime libraries and subcommands resolve without error.
   - Run `npm list -g --depth=0` to ensure package registration is healthy.

## Error Handling
* If `EPERM` or `EBUSY` occurs during file replacement, check task list for running node/dsh processes and terminate them before retrying.
* If network connectivity stalls during npm download, use exponential retry or specify `--registry=https://registry.npmjs.org/`.
