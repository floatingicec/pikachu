# Helper script to patch pikachu.py with new sections
import os
import logging

logger = logging.getLogger(__name__)

path = r'U:\PythonN\pikachu.py'
with open(path, 'r', encoding='utf-8') as f:
    content = f.read()

changes = 0

# 1. Add imports after RiskV imports block
old_import = '    HAS_RISKV = False\r\n    print(f"[pikachu] RiskV not available: {e}")\r\n\r\n# Session state'

new_import = '''    HAS_RISKV = False\r
    print(f"[pikachu] RiskV not available: {e}")\r
\r
# CFTC Positioning Engine\r
try:\r
    from src.risk.positioning_engine import PositioningEngine, get_positioning_engine\r
    HAS_POSITIONING = True\r
except ImportError as e:\r
    HAS_POSITIONING = False\r
    print(f"[pikachu] Positioning engine not available: {e}")\r
\r
# Event Playbook\r
try:\r
    from src.strategies.event_playbook import EventPlaybook, get_event_playbook, list_available_events, list_available_assets, EVENT_CATALOG, DEFAULT_REACTION_ASSETS\r
    HAS_PLAYBOOK = True\r
except ImportError as e:\r
    HAS_PLAYBOOK = False\r
    print(f"[pikachu] Event Playbook not available: {e}")\r
\r
# Session state'''

if old_import in content:
    content = content.replace(old_import, new_import)
    changes += 1
        logger.info('OK: imports added')
    else:
        logger.debug('SKIP: import block not found')

# 2. Add entries to SECTIONS list
old_sections = '    ("\u2639\ufe0f RiskV",             "riskv"),\r\n    ("\U0001f916 AI",                  None),'
# Try with the actual emoji
old_sections2 = '("📈 RiskV",             "riskv"),\r\n    ("🤖 AI",                  None),'

for old_s in [old_sections, old_sections2]:
    if old_s in content:
        new_s = old_s.replace(
            '("🤖 AI",                  None),',
            '("📡 COT Positioning",   "positioning"),\r\n    ("📅 Event Playbook",    "playbook"),\r\n    ("🤖 AI",                  None),'
        )
        content = content.replace(old_s, new_s)
        changes += 1
        logger.info('OK: SECTIONS updated')
        break
else:
    # Try a simpler approach - find and replace
    if '"riskv"),' in content and '"🤖 AI"' in content:
        content = content.replace(
            '("📈 RiskV",             "riskv"),\r\n    ("🤖 AI",',
            '("📈 RiskV",             "riskv"),\r\n    ("📡 COT Positioning",   "positioning"),\r\n    ("📅 Event Playbook",    "playbook"),\r\n    ("🤖 AI",'
        )
        changes += 1
        logger.info('OK: SECTIONS updated (alt)')
    else:
        logger.debug('SKIP: SECTIONS not found')

# 3. Add SECTION_TITLES entries  
old_titles = '    "cross_asset":  "📊 Cross-Asset Correlation",\r\n}'
new_titles = '    "cross_asset":  "📊 Cross-Asset Correlation",\r\n    "positioning": "📡 CFTC COT Positioning",\r\n    "playbook":    "📅 Event Playbook",\r\n}'

if old_titles in content:
    content = content.replace(old_titles, new_titles)
    changes += 1
        logger.info('OK: SECTION_TITLES updated')
    else:
        logger.debug('SKIP: SECTION_TITLES not found')

# 4. Add routing in _render_section
old_routing = '    elif section == "cross_asset":\r\n        render_cross_asset_tab()'
new_routing = '    elif section == "cross_asset":\r\n        render_cross_asset_tab()\r\n    elif section == "positioning":\r\n        render_positioning_tab()\r\n    elif section == "playbook":\r\n        render_event_playbook_tab()'

if old_routing in content:
    content = content.replace(old_routing, new_routing)
    changes += 1
        logger.info('OK: routing updated')
    else:
        logger.debug('SKIP: routing not found')

with open(path, 'w', encoding='utf-8') as f:
    f.write(content)

logger.info(f'Total changes: {changes}')
