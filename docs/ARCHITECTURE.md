# System Architecture

This document serves as the "North Star" for the Pikachu quantitative analytics and dashboard platform. It outlines how data flows from external providers into the local DuckDB data hub, gets processed by domain-specific engines, and is finally served to the user via the Dash UI.

## High-Level Data Flow

```mermaid
graph TD
    %% Data Sources
    subgraph "External Providers"
        BBG[Bloomberg / pdblp]
        Wind[WindPy]
        YF[Yahoo Finance]
    end

    %% Data Hub Layer
    subgraph "Data Hub (src/data/)"
        Repo[Data Repositories]
        DuckDB[(DuckDB Files)]
    end

    %% Analytics & Pricing Layer
    subgraph "Analytics & Pricing"
        Engines[src/dashboard/engines/]
        Pricing[src/pricing/]
        Backtest[src/backtest/]
        Risk[src/risk/]
        Models[src/models/]
    end

    %% UI Layer
    subgraph "Presentation Layer"
        Tabs[src/dash_app/tabs/]
        App[pikachu_dash.py]
    end

    %% Relationships
    BBG --> Repo
    Wind --> Repo
    YF --> Repo
    
    Repo <--> DuckDB
    
    DuckDB --> Engines
    DuckDB --> Pricing
    
    Engines --> Tabs
    Pricing --> Tabs
    Backtest --> Tabs
    
    Tabs --> App
```

## Component Architecture

The project is structured around a strict separation of concerns, broken down into the following key packages:

### 1. Data Hub (`src/data/` and `*.duckdb`)
*   **Role**: Handles all data ingestion, caching, and database interaction.
*   **Mechanism**: Fetches market data via Bloomberg, Wind, and standard web APIs. Stores time-series data locally in DuckDB files (`macro_framework.duckdb`, `riskv.duckdb`, `ticker_registry.duckdb`) for offline-first performance and fast OLAP queries.
*   **Best Practice**: Tabs and Engines should **never** make direct API calls to Bloomberg or Wind. They must fetch from the local Data Hub, which handles caching and fallback logic.

### 2. Analytics & Engines (`src/dashboard/engines/`, `src/pricing/`, `src/backtest/`)
*   **Role**: The "brain" of the platform. Converts raw data into tradable signals and analytics.
*   **Key Engines**:
    *   `MacroMonitorEngine`: Processes macro data into regime probabilities (e.g., Expansion, Slowdown) and Financial Conditions Indices (FCI). [Read the BNP Macro Methodology](file:///u:/PythonN/docs/methodologies/BNP_MarFA%20Macro.md).
    *   `RatesCurveEngine`: Wraps QuantLib to construct zero curves, forward curves, and pricing structures from market data.
    *   `RelativeValueEngine`: Computes Z-scores, cointegration, and pair-trading signals.
*   **Pricing Models**: `src/pricing/` contains domain-specific implementations like FX Options (Vanna-Volga, Local Vol) and Bond Asset Swaps.

### 3. Presentation Layer (`src/dash_app/tabs/` and `pikachu_dash.py`)
*   **Role**: The Dash UI framework that serves the final output to the user.
*   **Mechanism**: `pikachu_dash.py` initializes the Dash app and router. The `src/dash_app/tabs/` directory contains isolated, componentized tabs (e.g., FX Vol, Central Bank Policy, Macro Monitor).
*   **Legacy Note**: The project is currently transitioning from a Streamlit-based UI (`src/dashboard/`) to a Dash-based UI (`src/dash_app/`). See [UI Comparison](file:///C:/Users/carso/.gemini/antigravity/brain/07ca7084-b61e-4537-beed-e4fc883dccbf/ui_comparison.md) for migration status.

## Core Methodologies

The quantitative engines in this project are built on established institutional research frameworks. The original methodology documents and whitepapers are consolidated in the `docs/methodologies/` directory.

*   [Methodologies Index](file:///u:/PythonN/docs/methodologies/README.md)
*   **Key Models**:
    *   **Macro Regimes**: BNP Paribas MarFA Macro Regime Identification.
    *   **CTA Momentum**: UBS Q-Series CTA replication.
    *   **Statistical Arbitrage**: Deutsche Bank Mean Reversion & Factors.

## Adding a New Feature

When adding a new feature or tab to the platform, follow this sequence:
1.  **Data**: Add the required symbols/tickers to the DuckDB `ticker_registry`. Ensure `src/data/` fetchers are pulling and caching the data correctly.
2.  **Engine**: Build a new calculation engine in `src/dashboard/engines/` or `src/pricing/` that consumes data from the Data Hub and outputs structured DataFrames or dictionaries. Write unit tests for the engine logic.
3.  **UI Tab**: Create a new tab file in `src/dash_app/tabs/` that imports the engine, defines the Dash layout, and maps callbacks to the engine's methods.
4.  **Router**: Register the new tab in `pikachu_dash.py` (or the Dash router configuration).
