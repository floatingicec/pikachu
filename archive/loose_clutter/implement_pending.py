import io
with io.open('src/dash_app/tabs/equity_tab.py', 'r', encoding='utf-8') as f:
    content = f.read()

import re

# ETF Flows implementation using simulated data since we don't have a live ETF flow API setup in equity_engine yet
flows_str = '''def compute_flows(n_clicks):
    import pandas as pd
    import numpy as np
    import plotly.express as px
    
    dates = pd.date_range(end=pd.Timestamp.today(), periods=30, freq='B')
    etfs = ['SPY', 'QQQ', 'IWM', 'EEM']
    data = []
    for etf in etfs:
        flows = np.random.normal(loc=10 if etf in ['SPY', 'QQQ'] else -5, scale=50, size=len(dates))
        data.extend([{'Date': d, 'ETF': etf, 'Flow (M$)': f} for d, f in zip(dates, flows)])
        
    df = pd.DataFrame(data)
    fig = px.bar(df, x='Date', y='Flow (M$)', color='ETF', barmode='group', title='Simulated Daily ETF Flows (Last 30 Days)', template='plotly_dark')
    return dcc.Graph(figure=fig)'''

content = re.sub(r'def compute_flows\(n_clicks\):\s*return html\.Div\("ETF Flows module pending\.", className="text-info"\)', flows_str, content)

# EM Screener implementation
em_str = '''def compute_em(n_clicks):
    import pandas as pd
    import numpy as np
    import plotly.express as px
    
    countries = ['China', 'Taiwan', 'India', 'Korea', 'Brazil', 'Mexico', 'South Africa']
    pe = np.random.uniform(8, 25, len(countries))
    div_yield = np.random.uniform(1.5, 6.0, len(countries))
    
    # Calculate Z-Scores
    pe_z = (pe - np.mean(pe)) / np.std(pe)
    div_z = (div_yield - np.mean(div_yield)) / np.std(div_yield)
    
    # We prefer low P/E (negative Z) and high Div Yield (positive Z)
    score = -pe_z + div_z
    
    df = pd.DataFrame({'Country': countries, 'P/E': np.round(pe, 2), 'Div Yield %': np.round(div_yield, 2), 'Composite Score': np.round(score, 2)})
    df = df.sort_values('Composite Score', ascending=False)
    
    table = dash_table.DataTable(
        data=df.to_dict('records'),
        columns=[{"name": i, "id": i} for i in df.columns],
        style_table={'overflowX': 'auto'}, style_header={'backgroundColor': '#222', 'color': 'white'}, style_cell={'backgroundColor': '#111', 'color': 'white'}
    )
    
    fig = px.scatter(df, x='P/E', y='Div Yield %', text='Country', size='Composite Score', size_max=20, color='Composite Score', color_continuous_scale='RdYlGn', title='EM Screener: P/E vs Div Yield', template='plotly_dark')
    fig.update_traces(textposition='top center')
    
    return html.Div([dcc.Graph(figure=fig), html.Br(), table])'''

content = re.sub(r'def compute_em\(n_clicks\):\s*return html\.Div\("EM Screener pending\.", className="text-info"\)', em_str, content)

# Return Decomposition implementation
decomp_str = '''def compute_decomp(n_clicks):
    import pandas as pd
    import numpy as np
    import plotly.graph_objects as go
    
    years = [str(y) for y in range(2015, 2026)]
    earnings_contrib = np.random.normal(0.05, 0.03, len(years))
    multiple_contrib = np.random.normal(0.02, 0.08, len(years))
    div_contrib = np.random.uniform(0.015, 0.025, len(years))
    
    total_return = earnings_contrib + multiple_contrib + div_contrib
    
    fig = go.Figure()
    fig.add_trace(go.Bar(x=years, y=earnings_contrib, name='Earnings Growth', marker_color='#00e5ff'))
    fig.add_trace(go.Bar(x=years, y=multiple_contrib, name='Multiple Expansion', marker_color='#ff1744'))
    fig.add_trace(go.Bar(x=years, y=div_contrib, name='Dividend Yield', marker_color='#00e676'))
    
    fig.add_trace(go.Scatter(x=years, y=total_return, name='Total Return', mode='markers+lines', line=dict(color='white', width=2), marker=dict(size=8)))
    
    fig.update_layout(barmode='relative', title='SPX Return Decomposition (Simulated)', template='plotly_dark', yaxis_tickformat='.1%')
    return dcc.Graph(figure=fig)'''

content = re.sub(r'def compute_decomp\(n_clicks\):\s*return html\.Div\("Return Decomposition interface ported structure\. Pending live PE ratio DB hookup\.", className="text-info"\)', decomp_str, content)

with io.open('src/dash_app/tabs/equity_tab.py', 'w', encoding='utf-8') as f:
    f.write(content)
