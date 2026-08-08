
import time
import sys
from playwright.sync_api import sync_playwright
import traceback

def log(msg):
    print(msg, flush=True)

test_routes = [
    '/equity',
    '/fx-carry',
    '/rates',
    '/commodity',
    '/macro-monitor',
    '/data-ingestion'
]

def test_interactive_tabs():
    results = {}
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        
        for route in test_routes:
            log(f'\n--- Testing {route} ---')
            errors = []
            page.on('pageerror', lambda e: errors.append(f'Uncaught Exception: {e}'))
            page.on('console', lambda msg: errors.append(f'Console {msg.type}: {msg.text}') if msg.type in ['error', 'warning'] else None)
            
            try:
                page.goto(f'http://127.0.0.1:8050{route}')
                time.sleep(3)
                
                dash_error = page.locator('.dash-error-menu')
                if dash_error.count() > 0 and dash_error.is_visible():
                    errors.append(dash_error.inner_text())
                    
                buttons = page.locator('#page-content button, .container-fluid button').all()
                log(f'Found {len(buttons)} buttons')
                for i, btn in enumerate(buttons):
                    try:
                        if btn.is_visible() and btn.is_enabled():
                            text = btn.inner_text()
                            if text and text.strip() != '':
                                log(f'Clicking button: {text.strip()}')
                                btn.click(timeout=1000)
                                time.sleep(1)
                    except Exception as e:
                        log(f'Failed to click button {i}')
                        
                inputs = page.locator('#page-content input[type="text"], .container-fluid input[type="text"]').all()
                log(f'Found {len(inputs)} text inputs')
                for i, inp in enumerate(inputs):
                    try:
                        if inp.is_visible() and inp.is_editable():
                            log(f'Typing in input {i}')
                            inp.fill('TEST', timeout=1000)
                            inp.press('Enter')
                            time.sleep(0.5)
                    except Exception as e:
                        pass
                
                try:
                    page.wait_for_load_state('networkidle', timeout=45000)
                except Exception:
                    log("Network did not idle within 15 seconds")
                
                if dash_error.count() > 0 and dash_error.is_visible():
                    errors.append(dash_error.inner_text())
                    
            except Exception as e:
                errors.append(f'Navigation/Test Exception: {e}')
                
            results[route] = list(set(errors))
            
            if errors:
                log(f'Errors on {route}: {len(errors)}')
                for e in set(errors):
                    log(f' - {str(e)[:200]}')
            else:
                log(f'{route} passed cleanly.')
                
        browser.close()
        return results

if __name__ == '__main__':
    try:
        test_interactive_tabs()
    except Exception as e:
        log(f"Fatal error: {traceback.format_exc()}")
