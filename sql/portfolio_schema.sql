-- Portfolio Management System Schema

CREATE TABLE IF NOT EXISTS portfolios (
    portfolio_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    description TEXT,
    base_currency TEXT DEFAULT 'USD',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS positions (
    position_id INTEGER PRIMARY KEY AUTOINCREMENT,
    portfolio_id INTEGER NOT NULL,
    ticker TEXT NOT NULL,
    asset_class TEXT,
    quantity REAL NOT NULL DEFAULT 0.0,
    average_cost REAL NOT NULL DEFAULT 0.0,
    current_price REAL,
    currency TEXT DEFAULT 'USD',
    market_value REAL,
    unrealized_pnl REAL,
    realized_pnl REAL DEFAULT 0.0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (portfolio_id) REFERENCES portfolios(portfolio_id)
);

CREATE TABLE IF NOT EXISTS pnl_daily (
    pnl_id INTEGER PRIMARY KEY AUTOINCREMENT,
    portfolio_id INTEGER NOT NULL,
    date DATE NOT NULL,
    total_pnl REAL,
    unrealized_pnl REAL,
    realized_pnl REAL,
    market_value REAL,
    margin_used REAL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (portfolio_id) REFERENCES portfolios(portfolio_id),
    UNIQUE(portfolio_id, date)
);

CREATE TABLE IF NOT EXISTS trade_journal (
    trade_id INTEGER PRIMARY KEY AUTOINCREMENT,
    portfolio_id INTEGER NOT NULL,
    ticker TEXT NOT NULL,
    trade_date TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    trade_type TEXT NOT NULL, -- 'BUY', 'SELL', 'COVER', 'SHORT'
    quantity REAL NOT NULL,
    price REAL NOT NULL,
    commission REAL DEFAULT 0.0,
    notes TEXT,
    rationale TEXT,
    tags TEXT,
    FOREIGN KEY (portfolio_id) REFERENCES portfolios(portfolio_id)
);

CREATE TABLE IF NOT EXISTS position_limits (
    limit_id INTEGER PRIMARY KEY AUTOINCREMENT,
    portfolio_id INTEGER NOT NULL,
    asset_class TEXT,
    ticker TEXT,
    max_exposure_pct REAL,
    max_var_pct REAL,
    stop_loss_pct REAL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (portfolio_id) REFERENCES portfolios(portfolio_id)
);
