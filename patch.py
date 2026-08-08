import re

with open('src/data/access/storage/mariadb.py', 'r', encoding='utf-8') as f:
    content = f.read()

new_query = '''        query = f\"\"\"
            SELECT dp.id, dp.symbol, dp.field, dp.trade_date, dp.open_price, dp.high_price, dp.low_price, dp.close_price, dp.sett_price, dp.volume, dp.open_interest, dp.created_at, dp.source, dp.dataset_version, dp.is_manual_override, COALESCE(dv.available_at, dp.created_at) AS available_at
            FROM {self._table_name} dp
            LEFT JOIN {self._version_table} dv 
              ON dp.dataset_version = dv.version_id 
             AND dv.dataset_id = :dataset_id
            WHERE dp.trade_date >= :start 
              AND dp.trade_date <= :end
              AND dp.symbol IN ({symbols}) 
              AND dp.field IN ({fields})
              AND (dv.published = TRUE OR dp.dataset_version IS NULL)
        \"\"\"'''

content = re.sub(
    r'query = f\"\"\"\s*SELECT dp\.id.*?\s*WHERE \(dv\.dataset_id = :dataset_id OR dp\.dataset_version IS NULL\).*?AND dp\.symbol IN \(\{symbols\}\) AND dp\.field IN \(\{fields\}\)\s*\"\"\"',
    new_query,
    content,
    flags=re.DOTALL
)

with open('src/data/access/storage/mariadb.py', 'w', encoding='utf-8') as f:
    f.write(content)
print('Patched mariadb.py')
