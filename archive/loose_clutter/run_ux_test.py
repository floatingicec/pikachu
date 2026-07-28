from playwright.sync_api import sync_playwright
import time

def test_dash_ux():
    with open("ux_test_results.txt", "w") as f:
        f.write("Starting precise test...\n")
        
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            
            page.goto("http://localhost:8050/")
            page.wait_for_selector(".mantine-AppShell-root", timeout=10000)
            
            links = page.locator('a.mantine-NavLink-root').all()
            hrefs = []
            for l in links:
                href = l.get_attribute("href")
                if href and href != "/" and not href.startswith("/coming-soon"):
                    hrefs.append(href)
                    
            unique_hrefs = sorted(list(set(hrefs)))
            
            errors = []
            with open("ux_test_results.txt", "a") as f:
                f.write("Testing " + str(len(unique_hrefs)) + " links...\n")
            
            for href in unique_hrefs:
                try:
                    page.locator('a[href="' + href + '"]').first.click()
                    time.sleep(1) 
                    
                    error_overlay = page.evaluate('''() => {
                        const win = document.querySelector('.dash-debug-window');
                        if (win && win.innerText.includes('Exception')) return win.innerText;
                        
                        const body = document.body.innerText.toLowerCase();
                        if (body.includes("internal server error") && !body.includes("plotly cloud")) return "Internal Server Error";
                        
                        return null;
                    }''')
                    
                    if error_overlay:
                        errors.append(href + " -> DASH EXCEPTION: " + error_overlay[:200].replace('\n', ' '))
                    
                    page_content = page.locator("#page-content").inner_text().strip()
                    if not page_content:
                        time.sleep(1)
                        page_content = page.locator("#page-content").inner_text().strip()
                        if not page_content:
                            errors.append(href + " -> BLANK_PAGE")
                            
                except Exception as e:
                    errors.append(href + " -> TIMEOUT/EXCEPTION")
                    
            browser.close()
            
            with open("ux_test_results.txt", "a") as f:
                if errors:
                    f.write("Found UX issues:\n")
                    for e in errors:
                        f.write("  - " + e + "\n")
                else:
                    f.write("UX Test Complete: All tabs rendered perfectly without blank pages or visible exceptions.\n")
                    
    except Exception as exc:
        with open("ux_test_results.txt", "a") as f:
            f.write("Fatal error: " + str(exc) + "\n")

if __name__ == "__main__":
    test_dash_ux()
