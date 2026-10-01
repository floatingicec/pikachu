# Task 5 Report: Simplify pika.ps1 CLI to Plotly Dash Standard

## Summary
Updated `pika.ps1` to establish Plotly Dash (port 8050) as the sole, official managed dashboard service of the Pikachu platform. Retired all Streamlit background process tracking, port 8503 health probes, and execution commands.

## Key Changes
1. **Plotly Dash Exclusivity**:
   - `Show-Status` checks and reports only Dash UI health on port 8050.
   - Streamlit commands (`pika streamlit`, `pika both`, `pika stop streamlit`, `pika restart streamlit`, `pika logs streamlit`) cleanly output:
     `[RETIRED] Streamlit has been decommissioned in favor of Plotly Dash. Unified dashboard is active on http://localhost:8050.`
2. **Help Documentation**:
   - Updated `pika --help` to document the unified Plotly Dash CLI interface.

## Verification
- `powershell -File .\pika.ps1 status`: Confirmed Dash UI is [ONLINE] at http://localhost:8050 (PID: 14920, HTTP: 200 OK).
- `powershell -File .\pika.ps1 streamlit`: Confirmed clean retirement notice is displayed.
- `powershell -File .\pika.ps1 help`: Confirmed updated help message.
