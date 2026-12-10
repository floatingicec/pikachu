import asyncio, os
from playwright.async_api import async_playwright

async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page(viewport={'width': 800, 'height': 600})
        page.on('console', lambda msg: print('PAGE CONSOLE:', msg.type, msg.text))
        page.on('pageerror', lambda err: print('PAGE ERROR:', err))
        
        file_path = os.path.abspath('docs/stitch/test_perspective.html').replace('\\', '/')
        await page.goto(f'file:///{file_path}')
        
        for _ in range(30):
            ready = await page.evaluate('() => window.__TEST_READY === true')
            if ready:
                print('Ready!')
                break
            await asyncio.sleep(0.5)
        
        await asyncio.sleep(1)
        await page.screenshot(path='docs/stitch/test_perspective_result.png')
        
        info = await page.evaluate('''() => {
            const v = document.querySelector('perspective-viewer');
            if (!v || !v.shadowRoot) return 'no viewer/shadow';
            const reg = v.shadowRoot.querySelector('regular-table');
            if (!reg) return 'no regular-table';
            return {
                innerHTML: reg.innerHTML.slice(0, 500),
                innerText: reg.innerText
            };
        }''')
        print('Info:', info)
        await browser.close()

asyncio.run(main())
