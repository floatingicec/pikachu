import re

with open('src/data/access/storage/mariadb.py', 'r', encoding='utf-8') as f:
    content = f.read()

content = content.replace('                query = f\"\"\"', '        query = f\"\"\"')

with open('src/data/access/storage/mariadb.py', 'w', encoding='utf-8') as f:
    f.write(content)
