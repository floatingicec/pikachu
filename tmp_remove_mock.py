import sys; sys.path.insert(0, 'U:\\PythonN')
from src.core.cfg_base import sql_string
from sqlalchemy import create_engine, text

engine = create_engine(f'{sql_string}pikachu_v2')
with engine.begin() as conn:
    result = conn.execute(text("DELETE FROM curve_objects WHERE source = 'ql_bootstrap'"))
    print(f'Deleted {result.rowcount} mock curve snapshots')

with engine.connect() as conn:
    remaining = conn.execute(text('SELECT COUNT(*) FROM curve_objects')).scalar()
    by_source = conn.execute(text('SELECT source, COUNT(*) FROM curve_objects GROUP BY source')).fetchall()
    print(f'Remaining: {remaining}')
    for r in by_source:
        print(f'  {r[0]}: {r[1]}')
