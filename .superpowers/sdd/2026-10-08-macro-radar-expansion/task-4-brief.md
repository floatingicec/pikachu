# Task 4 Brief: Live Browser Playwright Verification & Final Sign-Off

## Requirements
1. Run automated Playwright browser verification script targeting `http://127.0.0.1:8050/macro-monitor`:
   - Assert `.dash-fe-error` count is 0.
   - Assert that exactly 8 radar cards are rendered in the DOM.
   - Assert zero occurrences of `+nan`, `$nan`, `nanσ`, or `nan` across all card text.
   - Assert that all 8 required indicators are visible and formatted with proper units:
     - "US 2s10s Spread" (with `bps`)
     - "US 10Y Breakeven" (with `%`)
     - "Global Manufacturing PMI" (diffusion value between 35 and 65)
     - "Copper / Gold Ratio"
     - "HY Corporate Credit (HYG)" (with `$`)
     - "US Dollar Index (DXY)"
     - "CBOE VIX Index"
     - Asian Basket (e.g. "SGD 6M Forward Basket" or "THB 6M Forward Basket")
2. Push all commits to `master` on `origin` (`git push origin master`).
3. Write execution report to `.superpowers/sdd/2026-10-08-macro-radar-expansion/task-4-report.md`.

## Report File
Write full execution details to: `.superpowers/sdd/2026-10-08-macro-radar-expansion/task-4-report.md`
