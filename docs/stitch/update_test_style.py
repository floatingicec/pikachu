with open('docs/stitch/test_perspective.html', 'r', encoding='utf-8') as f:
    html = f.read()

# Add styling to perspective-viewer
html = html.replace(
    'perspective-viewer { width: 100%; height: 100%; }',
    'perspective-viewer { width: 100%; height: 100%; color: #e6edf3 !important; background-color: #12161f !important; }'
)

with open('docs/stitch/test_perspective.html', 'w', encoding='utf-8') as f:
    f.write(html)
print('Updated test_perspective.html with color styling')
