import time
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page(viewport={"width": 1600, "height": 1000})
    
    # 1. Test QuantLib Options Pricer Tab
    print("Testing QuantLib Options Tab...")
    page.goto("http://127.0.0.1:8050/quantlib", wait_until="load")
    page.wait_for_timeout(1500)
    
    opt_tab = page.query_selector("a.nav-link:has-text('Options Pricer'), button:has-text('Options Pricer')")
    if opt_tab:
        opt_tab.click()
        page.wait_for_timeout(1000)
        
    btn = page.query_selector("#ql-opt-price-btn")
    if btn:
        btn.click()
        page.wait_for_timeout(2000)
        
    res_text = page.inner_text("#ql-opt-results") if page.query_selector("#ql-opt-results") else ""
    print(f"QuantLib Options Result:\n{res_text[:300]}")
    
    # 2. Test Event Study Vector Backtest
    print("\nTesting Event Study Vector Backtest...")
    page.goto("http://127.0.0.1:8050/event-study", wait_until="load")
    page.wait_for_timeout(1500)
    
    run_btn = page.query_selector("#ev-run-btn")
    if run_btn:
        run_btn.click()
        page.wait_for_timeout(3000)
        
    ev_container = page.inner_text("#ev-results-container") if page.query_selector("#ev-results-container") else ""
    ev_graphs = len(page.query_selector_all(".js-plotly-plot"))
    print(f"Event Study Result: Graphs={ev_graphs}, Container:\n{ev_container[:300]}")
    
    browser.close()
