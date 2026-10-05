# Maybe: Future Optimizations & Improvements

This file tracks potential improvements and architectural changes that are under consideration but have not yet been implemented.

## 1. Bloomberg API Limit Optimization: "Batch Ingestion"
- **Problem**: Dashboard components currently hit the Bloomberg API reactively, causing potential rate limiting ("busting the limit").
- **Proposed Solution**: Move to a "Pull Once, Serve Many" model.
    - Implement a background ingestion service that runs on a schedule.
    - Consolidate all ticker requests into batch BQL/BDP calls.
    - Save results to a local high-performance Data Mart (e.g., Parquet snapshots in `src/data/market/`).
    - Update dashboard components to read exclusively from local snapshots instead of querying Bloomberg live.
- **Benefits**: Reduced API costs, near-instantaneous UI performance, and built-in data versioning for 100% accuracy audits.

## 2. Dash Migration
- **Problem**: The project is currently a mix of Streamlit (`src/dashboard/`) and a partial Dash framework (`src/dash_app/`).
- **Proposed Solution**: Migrate from Streamlit to a fully Dash-based dashboard.
    - Use the existing `src/dash_app/` structure as a baseline.
    - Implement a "Strangler Fig" migration, porting high-latency/complex tabs one by one.
- **Benefits**: Better scalability, more control over complex UI state, and alignment with modern professional trading UI standards.

## 3. Automated Pricing Verification Pipeline
- **Problem**: Manual verification of pricing engines against Bloomberg is inefficient.
- **Proposed Solution**: Create an automated "Dual-Runner" pipeline.
    - Engines are refactored to pure functions accepting injected data.
    - A CI/CD integration test runs local models against a pre-fetched Bloomberg Golden Record.
    - Drift exceeding a tolerance threshold (e.g., 0.1 bps) triggers an automated failure/alert.
- **Benefits**: Institutional-grade accuracy assurance.
