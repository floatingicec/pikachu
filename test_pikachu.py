import sys
import os

# Add U:\PythonN to sys.path
sys.path.insert(0, os.path.abspath("."))

# Mock streamlit before importing
import unittest.mock as mock
st_mock = mock.MagicMock()

# --- FIX: Fix the ValueError: not enough values to unpack crash ---
# When the dashboard calls st.columns([1, 1, 1]), it expects a list/tuple of mocked column objects back.
# We intercept calls to st.columns and return a list of MagicMocks equal to the requested size.
def mock_columns(spec, *args, **kwargs):
    if isinstance(spec, int):
        num = spec
    elif getattr(spec, '__iter__', False):
        num = len(list(spec))
    else:
        num = 1
    return [mock.MagicMock() for _ in range(num)]

st_mock.columns.side_effect = mock_columns

# Also mock tabs unpacking
def mock_tabs(spec, *args, **kwargs):
    if getattr(spec, '__iter__', False):
        num = len(list(spec))
    else:
        num = 1
    return [mock.MagicMock() for _ in range(num)]

st_mock.tabs.side_effect = mock_tabs

sys.modules['streamlit'] = st_mock

try:
    import src.dashboard.pikachu as pikachu
except Exception as e:
    print(f"Failed to import pikachu: {e}")
    sys.exit(1)

import inspect

functions = [f for f in dir(pikachu) if inspect.isfunction(getattr(pikachu, f))]
print(f"Found {len(functions)} functions.")

for name in functions:
    func = getattr(pikachu, name)
    print(f"Testing {name}...")
    try:
        # Mock st.session_state
        pikachu.st.session_state = mock.MagicMock()
        pikachu.st.session_state.current_section = "worksheet"
        func()
        print(f"  [OK] {name}")
    except TypeError as e:
        # Expected if function takes arguments
        print(f"  [SKIPPED - requires args] {name}")
    except Exception as e:
        print(f"  [FAIL] {name}: {type(e).__name__} - {e}")
