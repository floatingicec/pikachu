import os, sys, json, time
from playwright.sync_api import sync_playwright

project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if project_root not in sys.path:
    sys.path.insert(0, project_root)

from src.dash_app.router import TAB_MAP

routes = ["/"] + list(TAB_MAP.keys())
print(f"Auditing {len(routes)} tabs across the dashboard...", flush=True)

audit_records = []
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page(viewport={"width": 1600, "height": 1000})

    for idx, route in enumerate(routes, 1):
        url = f"http://127.0.0.1:8050{route}"
        console_errs = []
        page_errs = []
        page.on("console", lambda msg: console_errs.append(msg.text) if msg.type in ["error"] else None)
        page.on("pageerror", lambda err: page_errs.append(str(err)))

        rec = {
            "index": idx,
            "route": route,
            "url": url,
            "timestamp": time.time(),
        }

        try:
            page.goto(url, wait_until="domcontentloaded", timeout=15000)
            page.wait_for_timeout(1500)
            
            fe_errors = page.locator(".dash-fe-error").count()
            plots = page.locator(".js-plotly-plot").count()
            tables = page.locator("table, .dash-table-container, .tabulator, .mantine-Table-root").count()
            alerts = page.locator(".mantine-Alert-root, .alert-warning, .alert-danger").count()
            
            status = "OK"
            if fe_errors > 0 or len(page_errs) > 0:
                status = "CRASH"
            elif alerts > 0:
                status = "WARN"

            rec.update({
                "status": status,
                "fe_errors": fe_errors,
                "page_errors": page_errs,
                "console_errors": console_errs[:5],
                "plots": plots,
                "tables": tables,
                "alerts": alerts,
            })
        except Exception as ex:
            rec.update({
                "status": "FAIL",
                "exception": str(ex)
            })

        audit_records.append(rec)
        print(f"[{rec.get('status', 'FAIL'):5}] ({idx:2d}/{len(routes)}) {route:25} | plots: {rec.get('plots', 0):2d} | tables: {rec.get('tables', 0):2d} | fe: {rec.get('fe_errors', 0)}", flush=True)

    browser.close()

with open("audit.json", "w", encoding="utf-8") as f:
    json.dump(audit_records, f, indent=2)

print(f"\nAudit complete! Saved {len(audit_records)} records to audit.json", flush=True)
