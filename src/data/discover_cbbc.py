
import src.core.api_bloomberg as bw

def discover_cbbc_fields():
    # Ticker found from options('HSI Index') test
    sample_ticker = 'BBG0118LF442'
    print(f"Discovering fields for sample CBBC: {sample_ticker}")
    
    # Try to get common descriptive fields
    fields = [
        'NAME', 'SECURITY_TYPE', 'SECURITY_TYPE2', 'MARKET_SECTOR_DES',
        'UNDERLYING_ASSET_ID', 'STRIKE_PRICE', 'CALL_LEVEL', 
        'PUT_CALL', 'COUNTRY_ID', 'EXCHANGE_ID'
    ]
    
    query = f"get({', '.join(fields)}) for('{sample_ticker}')"
    print(f"Query: {query}")
    
    try:
        df = bw.bql(query)
        if df is not None:
            print("\nMetadata found:")
            print(df.transpose())
        else:
            print("Failed to fetch metadata.")
    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    discover_cbbc_fields()
