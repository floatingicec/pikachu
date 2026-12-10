import asyncio, os
from playwright.async_api import async_playwright

async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page(viewport={'width': 800, 'height': 600})
        file_path = os.path.abspath('docs/stitch/test_perspective.html').replace('\\', '/')
        await page.goto(f'file:///{file_path}')
        await asyncio.sleep(2)
        
        info = await page.evaluate('''() => {
            const v = document.querySelector('perspective-viewer');
            if (!v) return 'no viewer';
            
            // Look deeply inside shadow roots
            function searchShadow(root, depth=0) {
                if (!root || depth > 5) return [];
                let res = [];
                for (const child of root.querySelectorAll('*')) {
                    const cs = window.getComputedStyle(child);
                    if (child.tagName === 'TH' || child.tagName === 'TD' || child.tagName.includes('TABLE')) {
                        res.push({
                            tag: child.tagName,
                            class: child.className,
                            text: child.innerText ? child.innerText.slice(0, 20) : '',
                            color: cs.color,
                            bg: cs.backgroundColor
                        });
                    }
                    if (child.shadowRoot) {
                        res = res.concat(searchShadow(child.shadowRoot, depth + 1));
                    }
                }
                return res;
            }
            
            return {
                themeAttr: v.getAttribute('theme'),
                viewerBg: window.getComputedStyle(v).backgroundColor,
                viewerColor: window.getComputedStyle(v).color,
                shadowElements: v.shadowRoot ? searchShadow(v.shadowRoot) : []
            };
        }''')
        print(info)
        await browser.close()

asyncio.run(main())
