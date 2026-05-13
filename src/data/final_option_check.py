
import src.core.api_bloomberg as bw

def final_option_field_check():
    ticker = 'BBG0118LF442'
    # Try very simple lowercase names which are common in BQL system fields
    fields = ['strike', 'expiry', 'id', 'px_last']
    
    query = f"get({', '.join(fields)}) for('{ticker}')"
    print(f"Query: {query}")
    
    try:
        df = bw.bql(query)
        if df is not None:
            print("\nSuccess!")
            print(df)
        else:
            print("Failed.")
    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    final_option_field_check()
