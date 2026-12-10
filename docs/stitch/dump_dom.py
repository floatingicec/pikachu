import asyncio, os
from playwright.async_api import async_playwright

async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page(viewport={'width': 800, 'height': 600})
        file_path = os.path.abspath('docs/stitch/test_perspective.html').replace('\\', '/')
        await page.goto(f'file:///{file_path}')
        await asyncio.sleep(2)
        
        info = await page.evaluate("""() => {
            const v = document.querySelector('perspective-viewer');
            if (!v) return 'no viewer';
            
            function dump(node, indent=0) {
                let out = ' '.repeat(indent) + node.nodeName;
                if (node.id) out += '#' + node.id;
                if (node.className) out += '.' + node.className;
                if (node.nodeType === 1) {
                    const cs = window.getComputedStyle(node);
                    out += ' [color: ' + cs.color + ', bg: ' + cs.backgroundColor + ']';
                }
                out += '\\n';
                if (node.shadowRoot) {
                    out += ' '.repeat(indent + 2) + '#shadow-root\\n';
                    for (const c of node.shadowRoot.childNodes) {
                        out += dump(c, indent + 4);
                    }
                }
                for (const c of node.childNodes) {
                    out += dump(c, indent + 2);
                }
                return out;
            }
            
            return dump(v);
        }""")
        print(info)
        await browser.close()

asyncio.run(main())
