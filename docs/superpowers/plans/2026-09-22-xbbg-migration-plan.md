# Design Proposal: Migrating from `pdblp` to `xbbg`

The objective is to replace `pdblp` with `xbbg` as the underlying Bloomberg API provider within `src.core.api_bloomberg.py`.

## 1. Mapping Strategy

| `pdblp` Method | `xbbg` Equivalent | Notes |
| :--- | :--- | :--- |
| `con.ref(tickers, fields)` | `xbbg.blp.bdp(tickers, fields)` | `xbbg` returns a DataFrame directly. |
| `con.bdh(tickers, fields, ...)` | `xbbg.blp.bdh(tickers, fields, ...)` | `xbbg` handles historical date ranges cleanly. |
| `con.bdib(...)` | `xbbg.blp.bdib(...)` | `xbbg` intraday supports similar arguments. |
| `con.bulkref(ticker, field)` | `xbbg.blp.bds(ticker, field)` | `bds` (Bloomberg Data Set) is the standard `xbbg` equivalent. |

## 2. Implementation Facade
To maintain backward compatibility, I will update `src.core.api_bloomberg.py` to route all existing method names to the `xbbg.blp` functions.

### Proposed Changes:
1.  **Imports**: Replace `import pdblp` with `from xbbg import blp`.
2.  **`get_connection` facade**: Since `xbbg` manages its own session/connection internally (and doesn't require a persistent `pdblp.BCon` object in the same way), I will keep `get_connection` as a no-op return or a wrapper that ensures the `xbbg` session is authenticated.
3.  **Refactor `bdp`, `bdh`, `bdib`, `bulkref`**:
    ```python
    def bdp(tickers, fields, ...):
        return blp.bdp(tickers, fields)
    
    def bdh(tickers, fields, ...):
        return blp.bdh(tickers, fields, ...)
    ```

## 3. Risk Assessment
- **Return Type Consistency**: `pdblp` and `xbbg` return DataFrames, but column/index naming might differ. I will add a normalization step in the facade to ensure the return format matches what dashboard engines currently expect.
- **BQL**: `xbbg` is primarily a wrapper for core Bloomberg API calls. The BQL logic already residing in `src.core.api_bloomberg` using `bql` module/`blp` library will remain untouched to minimize risk.

Does this design look acceptable to you, and may I proceed with the implementation?
