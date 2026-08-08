import re

with open('src/data/access/storage/mariadb.py', 'r', encoding='utf-8') as f:
    content = f.read()

# Instead of fetching everything in memory, maybe pd.DataFrame(rows) is what takes forever? Wait, no. 
# Look closely at how pandas creates DataFrames from mapped rows.
# "result = connection.execute(text(query), parameters)" followed by "rows = result.mappings().all()"
# Actually, the timeout above was 14 seconds when we did "current = coordinator._canonical_store.read_history(req)".
