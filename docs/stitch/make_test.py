import pyarrow as pa
import pandas as pd
import base64

ff_df = pd.DataFrame([
    {'Contract': 'Month 1', 'Price': 95.17, 'Implied Rate': 4.83, 'Contract Horizon': 1},
    {'Contract': 'Month 2', 'Price': 95.35, 'Implied Rate': 4.65, 'Contract Horizon': 2},
    {'Contract': 'Month 3', 'Price': 95.60, 'Implied Rate': 4.40, 'Contract Horizon': 3},
    {'Contract': 'Month 4', 'Price': 95.85, 'Implied Rate': 4.15, 'Contract Horizon': 4},
    {'Contract': 'Month 5', 'Price': 96.05, 'Implied Rate': 3.95, 'Contract Horizon': 5},
    {'Contract': 'Month 6', 'Price': 96.25, 'Implied Rate': 3.75, 'Contract Horizon': 6},
])

table = pa.Table.from_pandas(ff_df, preserve_index=False)
sink = pa.BufferOutputStream()
with pa.ipc.new_stream(sink, table.schema) as writer:
    writer.write_table(table)
b64 = base64.b64encode(sink.getvalue().to_pybytes()).decode('ascii')

html_content = f"""<!DOCTYPE html>
<html>
<head>
    <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/@finos/perspective-viewer@3.1.3/dist/css/pro-dark.css" />
    <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/@finos/perspective-viewer-datagrid@3.1.3/dist/css/perspective-viewer-datagrid.css" />
    <style>
        body {{ background: #0e0e13; color: #fff; font-family: sans-serif; padding: 20px; }}
        #container {{ width: 600px; height: 350px; background: #12161f; border: 1px solid #263042; border-radius: 6px; }}
        perspective-viewer {{
            width: 100%;
            height: 100%;
            color: #e6edf3 !important;
            background-color: #12161f !important;
            --root--background: #12161f !important;
            --plugin--background: #12161f !important;
            --inactive--color: #8b949e !important;
            --inactive--border-color: rgba(255, 255, 255, 0.15) !important;
            --active--color: #00d4ff !important;
            --icon--color: #e6edf3 !important;
            --rt-pos-cell--color: #00e676 !important;
            --rt-neg-cell--color: #ff5252 !important;
        }}
    </style>
</head>
<body>
    <h2>Fed Funds Test - High Contrast Dark Theme</h2>
    <div id="container"></div>
    <script type="module">
        import perspective from "https://cdn.jsdelivr.net/npm/@finos/perspective@3.1.3/dist/cdn/perspective.js";
        import "https://cdn.jsdelivr.net/npm/@finos/perspective-viewer@3.1.3/dist/cdn/perspective-viewer.js";
        import "https://cdn.jsdelivr.net/npm/@finos/perspective-viewer-datagrid@3.1.3/dist/cdn/perspective-viewer-datagrid.js";
        
        try {{
            const worker = await perspective.worker();
            const bin = atob("{b64}");
            const bytes = new Uint8Array(bin.length);
            for(let i=0; i<bin.length; i++) bytes[i] = bin.charCodeAt(i);
            
            const table = await worker.table(bytes.buffer);
            const viewer = document.createElement('perspective-viewer');
            viewer.setAttribute('theme', 'Pro Dark');
            document.getElementById('container').appendChild(viewer);
            await viewer.load(table);
            await viewer.restore({{
                theme: 'Pro Dark',
                plugin: 'Datagrid',
                columns: ['Contract', 'Price', 'Implied Rate', 'Contract Horizon']
            }});
            
            // Apply high-contrast Shadow DOM styles
            if (viewer.shadowRoot) {{
                const style = document.createElement('style');
                style.textContent = `
                    #main_panel_container {{ background-color: #12161f !important; }}
                    regular-table {{ color: #e6edf3 !important; background-color: #12161f !important; }}
                    regular-table th span {{ color: #00d4ff !important; font-weight: 700 !important; }}
                    regular-table td.psp-align-left {{ color: #e6edf3 !important; font-weight: 500 !important; }}
                    regular-table td.psp-align-right {{ color: #7dc3f0 !important; }}
                `;
                viewer.shadowRoot.appendChild(style);
            }}
            const datagrid = viewer.querySelector('perspective-viewer-datagrid');
            if (datagrid && datagrid.shadowRoot) {{
                const style = document.createElement('style');
                style.textContent = `
                    regular-table {{ color: #e6edf3 !important; background-color: #12161f !important; }}
                    regular-table th span {{ color: #00d4ff !important; font-weight: 700 !important; }}
                    regular-table td.psp-align-left {{ color: #e6edf3 !important; font-weight: 500 !important; }}
                    regular-table td.psp-align-right {{ color: #7dc3f0 !important; }}
                `;
                datagrid.shadowRoot.appendChild(style);
            }}
            
            window.__TEST_READY = true;
            console.log('TEST RESTORED OK');
        }} catch(e) {{
            console.error('ERROR IN TEST:', e);
            document.body.innerHTML += '<p style="color:red">' + e.message + '</p>';
        }}
    </script>
</body>
</html>"""

with open('docs/stitch/test_perspective.html', 'w', encoding='utf-8') as f:
    f.write(html_content)
print('Wrote updated test_perspective.html')
