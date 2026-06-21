from sqlalchemy import create_engine, inspect
import pandas as pd

try:
    sql_string = "mysql+pymysql://Dbuser:Dbpw!23456@192.168.8.113:3307/daily_data"
    engine = create_engine(sql_string)
    
    inspector = inspect(engine)
    tables = inspector.get_table_names()
    print("Tables in daily_data:")
    for t in tables[:20]: # Print first 20 tables
        print(f" - {t}")
        
    if tables:
        first_table = tables[0]
        print(f"\nSchema of '{first_table}':")
        df = pd.read_sql(f"SELECT * FROM `{first_table}` LIMIT 1", engine)
        print(df.columns.tolist())

except Exception as e:
    print(f"Error: {e}")
