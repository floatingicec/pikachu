import os
import json
import logging
from dash import html, dcc
import dash_bootstrap_components as dbc

logger = logging.getLogger(__name__)

PAGE_META_FILE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))),
    'config',
    'page_metadata.json'
)

def load_all_metadata():
    if os.path.exists(PAGE_META_FILE):
        try:
            with open(PAGE_META_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception as e:
            logger.error(f'Error reading page metadata: {e}')
    return {}

load_page_metadata = load_all_metadata

def save_all_metadata(data):
    try:
        os.makedirs(os.path.dirname(PAGE_META_FILE), exist_ok=True)
        with open(PAGE_META_FILE, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        return True
    except Exception as e:
        logger.error(f'Error saving page metadata: {e}')
        return False

save_page_metadata = save_all_metadata

def get_page_doc(pathname):
    norm_path = (pathname or '/').strip().lower().rstrip('/')
    if norm_path in ('', '/home'):
        norm_path = '/'
    meta = load_all_metadata()
    data = None
    if norm_path in meta:
        data = dict(meta[norm_path])
    else:
        for k, v in meta.items():
            if k.lower().rstrip('/') == norm_path or v.get('route', '').lower().rstrip('/') == norm_path:
                data = dict(v)
                break
    if not data:
        page_name = norm_path.strip('/').replace('-', ' ').title() or 'Overview'
        data = {
            'title': page_name,
            'group_label': 'General',
            'description': f'Institutional quant analytics, monitoring, and execution workbench for {page_name}.',
            'sources': ['Institutional Bloomberg Market Data feeds', 'UnifiedDAO cross-asset staging database'],
            'calc_method': ['Real-time continuous mark-to-market calculations', 'Institutional risk and analytics models'],
            'steps': ['Select target parameters and filters from the control panel', 'Execute quantitative analytics pipeline', 'Inspect generated analytical figures and data tables']
        }
    
    # Normalize aliases across schema versions
    if 'information_sources' not in data and 'sources' in data:
        data['information_sources'] = data['sources']
    if 'sources' not in data and 'information_sources' in data:
        data['sources'] = data['information_sources']

    if 'calculation_method' not in data and 'calc_method' in data:
        data['calculation_method'] = data['calc_method']
    if 'calc_method' not in data and 'calculation_method' in data:
        data['calc_method'] = data['calculation_method']

    if 'how_to_steps' not in data and 'steps' in data:
        data['how_to_steps'] = data['steps']
    if 'steps' not in data and 'how_to_steps' in data:
        data['steps'] = data['how_to_steps']

    return data

get_page_metadata = get_page_doc

def save_page_doc(pathname, doc_data):
    norm_path = (pathname or '/').strip().lower().rstrip('/')
    if norm_path in ('', '/home'):
        norm_path = '/'
    meta = load_all_metadata()
    target_key = None
    if norm_path in meta:
        target_key = norm_path
    else:
        for k, v in meta.items():
            if k.lower().rstrip('/') == norm_path or v.get('route', '').lower().rstrip('/') == norm_path:
                target_key = k
                break
    if not target_key:
        target_key = norm_path
    meta[target_key] = doc_data
    return save_all_metadata(meta)

def render_page_doc_banner(pathname):
    page_info = get_page_doc(pathname)
    title = page_info.get('title', 'Page Guide & Methodology')
    desc = page_info.get('description', '')
    sources = page_info.get('information_sources', [])
    calc_methods = page_info.get('calculation_method', [])
    steps = page_info.get('how_to_steps', [])

    if isinstance(sources, str):
        sources = [s.strip() for s in sources.split('\n') if s.strip()]
    if isinstance(calc_methods, str):
        calc_methods = [c.strip() for c in calc_methods.split('\n') if c.strip()]
    if isinstance(steps, str):
        steps = [s.strip() for s in steps.split('\n') if s.strip()]

    clean_path = (pathname or 'home').replace('/', '_').replace('-', '_').strip('_') or 'home'
    collapse_id = f'doc-collapse-{clean_path}'
    btn_id = f'doc-btn-{clean_path}'

    content = dbc.Card(
        dbc.CardBody([
            html.Div([
                html.Span(desc, style={'fontSize': '0.92rem', 'color': 'var(--text-primary, #e2e8f0)', 'lineHeight': '1.5'}),
            ], className='mb-3'),
            dbc.Row([
                dbc.Col([
                    html.Div([
                        html.Span('📊 ', style={'fontSize': '1.1rem'}),
                        html.Strong('Information Sources', style={'color': '#60a5fa', 'fontSize': '0.88rem', 'textTransform': 'uppercase', 'letterSpacing': '0.5px'})
                    ], className='d-flex align-items-center mb-1'),
                    html.Ul([html.Li(s, style={'fontSize': '0.85rem', 'color': 'var(--text-secondary, #94a3b8)', 'marginBottom': '3px'}) for s in sources] if sources else [html.Li('Institutional live market feeds', style={'fontSize': '0.85rem'})], className='ps-3 mb-0')
                ], md=4, className='mb-2 mb-md-0 border-end border-secondary border-opacity-25'),
                dbc.Col([
                    html.Div([
                        html.Span('⚙️ ', style={'fontSize': '1.1rem'}),
                        html.Strong('Calculation Method', style={'color': '#34d399', 'fontSize': '0.88rem', 'textTransform': 'uppercase', 'letterSpacing': '0.5px'})
                    ], className='d-flex align-items-center mb-1'),
                    html.Ul([html.Li(c, style={'fontSize': '0.85rem', 'color': 'var(--text-secondary, #94a3b8)', 'marginBottom': '3px'}) for c in calc_methods] if calc_methods else [html.Li('Standard quantitative model engines', style={'fontSize': '0.85rem'})], className='ps-3 mb-0')
                ], md=4, className='mb-2 mb-md-0 border-end border-secondary border-opacity-25'),
                dbc.Col([
                    html.Div([
                        html.Span('🧭 ', style={'fontSize': '1.1rem'}),
                        html.Strong('Steps to Create Output', style={'color': '#f59e0b', 'fontSize': '0.88rem', 'textTransform': 'uppercase', 'letterSpacing': '0.5px'})
                    ], className='d-flex align-items-center mb-1'),
                    html.Ol([html.Li(st, style={'fontSize': '0.85rem', 'color': 'var(--text-secondary, #94a3b8)', 'marginBottom': '3px'}) for st in steps] if steps else [html.Li('Configure parameters and evaluate outputs', style={'fontSize': '0.85rem'})], className='ps-3 mb-0')
                ], md=4)
            ])
        ], style={'backgroundColor': 'rgba(30, 41, 59, 0.7)', 'backdropFilter': 'blur(6px)', 'border': '1px solid rgba(148, 163, 184, 0.15)', 'borderRadius': '8px', 'padding': '14px 18px'})
    )

    banner = html.Div([
        html.Div([
            dbc.Button(
                [
                    html.Span('📘 Guide & Methodology: ', style={'fontWeight': '600', 'color': '#93c5fd'}),
                    html.Span(title, style={'color': '#e2e8f0', 'fontWeight': '500'}),
                    html.Span(' ▾', id=f'{btn_id}-arrow', style={'fontSize': '0.8rem', 'marginLeft': '6px', 'color': '#94a3b8', 'display': 'inline-block', 'transition': 'transform 0.2s ease'})
                ],
                id=btn_id,
                color='link',
                size='sm',
                className='text-decoration-none p-0 d-flex align-items-center doc-banner-toggle-btn',
            ),
        ], className='d-flex align-items-center justify-content-between px-2 py-1 mb-2', style={'backgroundColor': 'rgba(15, 23, 42, 0.6)', 'borderRadius': '6px', 'border': '1px solid rgba(148, 163, 184, 0.12)'}),
        dbc.Collapse(content, id=collapse_id, is_open=False, className='doc-banner-collapse')
    ], className='mb-3 doc-banner-wrapper', style={'transition': 'all 0.2s ease'})

    return banner

render_doc_banner = render_page_doc_banner

