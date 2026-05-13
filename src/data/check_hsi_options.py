
import src.core.api_bloomberg as bw

def check_hsi_options():
    print("Checking HSI Options Metadata...")
    # Use one of the IDs found previously
    ticker = 'BBG0118LF442' 
    
    # Try multiple field names to see which ones are recognized for options
    fields = [
        'NAME', 'OPT_STRIKE_PX', 'OPT_EXPIRE_DT', 'PUT_CALL', 
        'PX_LAST', 'IVOL_MID', 'OPEN_INT'
    ]
    
    query = f"get({', '.join(fields)}) for('{ticker}')"
    print(f"Query: {query}")
    
    try:
        df = bw.bql(query)
        if df is not None:
            print("\nOption Data Found:")
            print(df.transpose())
        else:
            print("Failed to fetch option metadata. Trying broad get(ID) for options('HSI Index')...")
            # Simple check if options() function works for a single underlying
            q2 = "get(ID) for(options('HSI Index'))"
            df2 = bw.bql(q2)
            if df2 is not None:
                print(f"Total HSI options found: {len(df2)}")
                print(df2.head())
    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    check_hsi_options()
