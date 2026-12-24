"""Shared pytest fixtures for src/tests/ so MariaDB alert & write sandboxing applies everywhere."""

import importlib.util
from pathlib import Path
import sys

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

_ROOT_CONFTEST = _REPO_ROOT / "tests" / "conftest.py"
_spec = importlib.util.spec_from_file_location("_pikachu_root_tests_conftest", _ROOT_CONFTEST)
assert _spec is not None and _spec.loader is not None
_root_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_root_mod)

pytest_collection_modifyitems = _root_mod.pytest_collection_modifyitems  # noqa: F401
sandbox_live_issue_store = _root_mod.sandbox_live_issue_store  # noqa: F401
