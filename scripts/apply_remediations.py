import os

# 1. Patch src/pricing/ql_opt.py
ql_opt_path = r'src/pricing/ql_opt.py'
with open(ql_opt_path, 'r', encoding='utf-8') as f:
    content = f.read()

old_block = '''        logger.info(f"Fetching market vol for {pair} {tenor}...")
        df = bw.bdp(tickers, "px_last")
        
        # Extract values (converting from percentage to decimal if needed, but BVOL is usually in percent)
        # Standard convention for create_vol_curve expects decimal (e.g., 0.12 for 12%)
        # Extract values
        def get_val(t):
            try:
                if df is not None and not df.empty and t in df.index and 'value' in df.columns:
                    val = df.loc[t, 'value']
                    if not pd.isna(val):
                        return float(val) / 100.0
            except Exception:
                pass
            
            # Database Fallback
            try:
                from sqlalchemy import text
                from src.data import dao
                engine = get_pooled_engine("pikachu_v2", "maria")
                query = text("SELECT px_last FROM daily_prices WHERE ticker = :t ORDER BY as_of_date DESC LIMIT 1")
                with engine.connect() as conn:
                    res = conn.execute(query, {"t": t}).fetchall()
                if res and res[0][0]:
                    return float(res[0][0]) / 100.0
            except Exception as db_e:
                logger.debug(f"DB fallback failed for {t}: {db_e}")
                
            logger.warning(f"Warning: Could not fetch {t}")
            return 0.0'''

new_block = '''        logger.info(f"Fetching market vol for {pair} {tenor}...")
        df = None
        try:
            from src.core import api_bloomberg as bw
            df = bw.bdp(tickers, "px_last")
        except Exception:
            df = None
        
        def get_val(t):
            try:
                if df is not None and not df.empty and t in df.index and 'value' in df.columns:
                    val = df.loc[t, 'value']
                    if not pd.isna(val):
                        return float(val) / 100.0
            except Exception:
                pass
            
            # Database Fallback via unified DAO
            try:
                from src.data import dao
                res = dao.market.history(symbols=(t,), lookback_days=10, fields=('close_price',))
                if hasattr(res, 'require_usable'):
                    h_df = res.require_usable()
                    if not h_df.empty and 'close_price' in h_df.columns:
                        last_px = h_df['close_price'].dropna().iloc[-1]
                        return float(last_px) / 100.0
            except Exception as db_e:
                logger.debug(f"DB fallback failed for {t}: {db_e}")
                
            logger.warning(f"Warning: Could not fetch {t}")
            return 0.0'''

if old_block in content:
    with open(ql_opt_path, 'w', encoding='utf-8') as f:
        f.write(content.replace(old_block, new_block, 1))
    print('[+] ql_opt.py patched')
else:
    print('[-] ql_opt.py old_block not found')

# 2. Patch src/dash_app/tabs/xva_tab.py
xva_path = r'src/dash_app/tabs/xva_tab.py'
with open(xva_path, 'r', encoding='utf-8') as f:
    xva_content = f.read()

# Replace prevent_initial_call='initial_duplicate' with allow_duplicate=True on outputs or prevent_initial_call=False/True
xva_content_fixed = xva_content.replace("prevent_initial_call='initial_duplicate'", "prevent_initial_call=False")
if xva_content != xva_content_fixed:
    with open(xva_path, 'w', encoding='utf-8') as f:
        f.write(xva_content_fixed)
    print('[+] xva_tab.py fixed prevent_initial_call')

# 3. Patch src/dash_app/tabs/data_analysis_tab.py to ensure da-csv-upload is always in layout
da_tab_path = r'src/dash_app/tabs/data_analysis_tab.py'
with open(da_tab_path, 'r', encoding='utf-8') as f:
    da_content = f.read()

da_old_layout = '''        dbc.Row([
            dbc.Col([
                html.Div(id='da-load-ui', className='mb-2'),
                dbc.Button('Load Data', id='da-load-btn', color='primary')
            ])
        ], className='mb-3'),'''

da_new_layout = '''        dbc.Row([
            dbc.Col([
                html.Div(id='da-load-ui', className='mb-2'),
                dcc.Upload(
                    id='da-csv-upload',
                    children=html.Div(['Drag & Drop or ', html.A('Select CSV file')]),
                    style={
                        'width': '100%',
                        'height': '60px',
                        'lineHeight': '60px',
                        'borderWidth': '1px',
                        'borderStyle': 'dashed',
                        'borderRadius': '5px',
                        'textAlign': 'center',
                        'backgroundColor': '#1a1a1a',
                        'color': '#cccccc',
                        'display': 'none'
                    }
                ),
                dbc.Button('Load Data', id='da-load-btn', color='primary')
            ])
        ], className='mb-3'),'''

da_old_render = '''@callback(Output('da-load-ui', 'children'), Input('da-source', 'value'))
def render_load_ui(source):
    if source == 'csv':
        return dcc.Upload(
            id='da-csv-upload',
            children=html.Div(['Drag & Drop or ', html.A('Select CSV file')]),
            style={
                'width': '100%',
                'height': '60px',
                'lineHeight': '60px',
                'borderWidth': '1px',
                'borderStyle': 'dashed',
                'borderRadius': '5px',
                'textAlign': 'center',
                'backgroundColor': '#1a1a1a',
                'color': '#cccccc'
            }
        )
    if source == 'sample':
        return dbc.Alert('Built-in sample market data (USD/JPY synthetic series with volatility & intervention regimes).', color='info', className='py-2 mb-2')
    return html.Div()'''

da_new_render = '''@callback(
    Output('da-load-ui', 'children'),
    Output('da-csv-upload', 'style'),
    Input('da-source', 'value')
)
def render_load_ui(source):
    if source == 'csv':
        upload_style = {
            'width': '100%',
            'height': '60px',
            'lineHeight': '60px',
            'borderWidth': '1px',
            'borderStyle': 'dashed',
            'borderRadius': '5px',
            'textAlign': 'center',
            'backgroundColor': '#1a1a1a',
            'color': '#cccccc',
            'display': 'block',
            'marginBottom': '10px'
        }
        return (
            dbc.Alert('Upload a CSV file with date and price columns for research analysis.', color='secondary', className='py-1 mb-2'),
            upload_style
        )
    upload_style = {'display': 'none'}
    if source == 'sample':
        return (
            dbc.Alert('Built-in sample market data (USD/JPY synthetic series with volatility & intervention regimes).', color='info', className='py-2 mb-2'),
            upload_style
        )
    return (html.Div(), upload_style)'''

if da_old_layout in da_content and da_old_render in da_content:
    da_content = da_content.replace(da_old_layout, da_new_layout, 1)
    da_content = da_content.replace(da_old_render, da_new_render, 1)
    with open(da_tab_path, 'w', encoding='utf-8') as f:
        f.write(da_content)
    print('[+] data_analysis_tab.py patched')
else:
    print('[-] data_analysis_tab.py layout/render patterns not matched')

# 4. Patch src/dash_app/tabs/monte_carlo_tab.py defensive wrapper
mc_path = r'src/dash_app/tabs/monte_carlo_tab.py'
with open(mc_path, 'r', encoding='utf-8') as f:
    mc_content = f.read()

mc_old = '''    try:
        prices = _load_portfolio_history(tickers, _start, _end)
        price_data = {ticker: prices[ticker].dropna() for ticker in tickers}
    except Exception as exc:
        message = f'Portfolio Monte Carlo is blocked: {exc}. No synthetic price paths were substituted.'
        figure = _unavailable_figure(message)
        return (dbc.Alert(message, color='danger'), figure, _unavailable_figure(message), _unavailable_figure(message))
    res = mc_portfolio_risk.run_portfolio_simulation(tickers=tickers, n_simulations=n, time_horizon=horizon, method=method, risk_free_rate=rfr, price_data=price_data, seed=42)
    metrics_df = res['metrics_df']'''

mc_new = '''    try:
        prices = _load_portfolio_history(tickers, _start, _end)
        price_data = {ticker: prices[ticker].dropna() for ticker in tickers}
        res = mc_portfolio_risk.run_portfolio_simulation(tickers=tickers, n_simulations=n, time_horizon=horizon, method=method, risk_free_rate=rfr, price_data=price_data, seed=42)
        metrics_df = res.get('metrics_df', pd.DataFrame())
    except Exception as exc:
        message = f'Portfolio Monte Carlo is blocked: {exc}. No synthetic price paths were substituted.'
        figure = _unavailable_figure(message)
        return (dbc.Alert(message, color='danger'), figure, _unavailable_figure(message), _unavailable_figure(message))'''

if mc_old in mc_content:
    mc_content = mc_content.replace(mc_old, mc_new, 1)
    with open(mc_path, 'w', encoding='utf-8') as f:
        f.write(mc_content)
    print('[+] monte_carlo_tab.py patched')
else:
    print('[-] monte_carlo_tab.py pattern not matched')
