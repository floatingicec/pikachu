
import src.core.api_bloomberg as bw

def check_options_prices():
    print("Fetching PX_LAST for HSI Options chain...")
    query = "get(PX_LAST) for(options('HSI Index'))"
    
    try:
        df = bw.bql(query)
        if df is not None:
            print(f"Success! Retrieved prices for {len(df)} options.")
            print(df.head(10))
        else:
            print("Query returned None.")
    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    check_options_prices()
