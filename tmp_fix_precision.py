"""
Fix curve rates to have consistent 4-decimal precision.
"""
import sys; sys.path.insert(0, 'U:/PythonN')
from sqlalchemy import create_engine, text
from src.core.cfg_base import sql_string
import json

engine = create_engine(f'{sql_string}pikachu_v2')

with engine.begin() as conn:
    rows = conn.execute(text("""
        SELECT id, curve_key, tenor_rates
        FROM curve_objects
        WHERE source = 'bloomberg_swap_curve'
    """)).fetchall()
    
    updated = 0
    for r in rows:
        oid = r[0]
        ckey = r[1]
        tr = json.loads(r[2])
        
        # Round all values to 4 decimal places
        fixed = {k: round(float(v), 4) for k, v in tr.items()}
        
        # Build JSON with explicit 4 decimal formatting
        # Use a custom approach to ensure trailing zeros
        items = []
        for k, v in fixed.items():
            items.append(f'"{k}": {v:.4f}')
        new_json = '{' + ', '.join(items) + '}'
        
        conn.execute(text("""
            UPDATE curve_objects 
            SET tenor_rates = :new_json
            WHERE id = :oid
        """), {'new_json': new_json, 'oid': oid})
        updated += 1
    
    print(f'Updated {updated} curves with 4-decimal precision')

# Verify
print('\n=== Verification ===')
with engine.connect() as c:
    rows = c.execute(text("""
        SELECT curve_key, LEFT(tenor_rates, 120) as sample
        FROM curve_objects
        WHERE source = 'bloomberg_swap_curve'
        ORDER BY curve_key
    """)).fetchall()
    
    for r in rows:
        print(f'  {r[0]:10s} => {r[1]}')
