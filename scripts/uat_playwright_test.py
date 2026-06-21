import sys
import time
from playwright.sync_api import sync_playwright, TimeoutError

APP_URL = "http://localhost:8503"

def extract_streamlit_error(page) -> str:
    """Scans the DOM for visible Streamlit error containers and extracts the stack trace."""
    error_selectors = [
        'div[data-testid="stException"]',
        'div.stAlert:has-text("ModuleNotFoundError")',
        'div.stAlert:has-text("Traceback")',
        'div.stAlert:has-text("Error")'
    ]
    
    for selector in error_selectors:
        error_box = page.locator(selector).first
        if error_box.is_visible():
            return error_box.inner_text()
    return None

def log_bug_report(component: str, trigger_action: str, exception_text: str):
    """Outputs the formatted bug report."""
    print("\n" + "="*50)
    print("[BUG] PLAYWRIGHT UAT BUG REPORT")
    print(f"- Target Component: {component}")
    print(f"- Triggering Playwright Action Sequence:\n  ```python\n  {trigger_action}\n  ```")
    print(f"- Observed Exception Text:\n  ```text\n{exception_text}\n  ```")
    print("="*50 + "\n")

def run_uat():
    with sync_playwright() as p:
        print(f"Launching Playwright UAT Engine for {APP_URL}...")
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={'width': 1920, 'height': 1080})
        page = context.new_page()

        try:
            page.goto(APP_URL, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_selector('[data-testid="stSidebar"]', timeout=60000)
            time.sleep(2)
            
            # Find all sidebar groups
            sidebar = page.locator('[data-testid="stSidebar"]')
            
            # The sidebar items are in elements with data-testid="stExpander"
            expanders = sidebar.locator('[data-testid="stExpander"]').all()
            print(f"Found {len(expanders)} sidebar groups.")
            
            errors_found = 0
            
            for i in range(len(expanders)):
                expander = sidebar.locator('[data-testid="stExpander"]').nth(i)
                
                # Check if it's collapsed, if so click to expand
                # In streamlit, the summary element has an aria-expanded attribute
                summary = expander.locator('summary')
                is_expanded = summary.get_attribute('aria-expanded') == 'true'
                
                group_name = summary.inner_text().strip()
                # Clean group name of emojis for printing safety
                group_name_clean = "".join(c for c in group_name if ord(c) < 128)
                print(f"\nChecking Group: {group_name_clean}")
                
                if not is_expanded:
                    summary.click()
                    time.sleep(1)
                
                # Find all buttons within this expander
                buttons = expander.locator('button[kind="secondary"]').all()
                
                for j in range(len(buttons)):
                    # Re-locate elements to avoid stale references
                    current_expander = sidebar.locator('[data-testid="stExpander"]').nth(i)
                    current_button = current_expander.locator('button[kind="secondary"]').nth(j)
                    
                    button_name = current_button.inner_text().strip()
                    button_name_clean = "".join(c for c in button_name if ord(c) < 128)
                    print(f"  Clicking: {button_name_clean}")
                    
                    current_button.click()
                    time.sleep(3) # Wait for page to render
                    
                    error = extract_streamlit_error(page)
                    if error:
                        log_bug_report(f"{group_name_clean} -> {button_name_clean}", "button.click()", error)
                        errors_found += 1
                        
                        # Dismiss the error so we can continue testing
                        print("  [!] Error recorded. Continuing to next tab...")
                    else:
                        print("  OK")
            
            print(f"\nUAT Run Completed. Found {errors_found} errors.")

        except TimeoutError:
            print("[ERROR] Error: Timed out waiting for the application to load.")
        finally:
            browser.close()

if __name__ == "__main__":
    run_uat()
