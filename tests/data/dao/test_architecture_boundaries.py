"""Architecture boundary tests using AST import parsing."""

import ast
from pathlib import Path
import pytest


def scan_imports(root: Path, allowed_storage: set = None, allowed_providers: set = None, legacy_pending: set = None):
    allowed_storage = allowed_storage or set()
    allowed_providers = allowed_providers or set()
    legacy_pending = legacy_pending or set()
    violations = []

    for path in root.rglob("*.py"):
        rel_path = str(path).replace("\\", "/")
        if any(part.startswith(".") or part == "__pycache__" for part in path.parts):
            continue
        if rel_path in legacy_pending:
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except Exception:
            continue

        is_storage = any(rel_path.startswith(str(p).replace("\\", "/")) for p in allowed_storage)
        is_provider = any(rel_path.startswith(str(p).replace("\\", "/")) for p in allowed_providers)

        for node in ast.walk(tree):
            mod_names = []
            if isinstance(node, ast.Import):
                mod_names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                mod_names = [node.module]

            for mod in mod_names:
                if not is_storage and any(mod == db_mod or mod.startswith(db_mod + ".") for db_mod in ["sqlalchemy", "pymysql", "mariadb"]):
                    violations.append((rel_path, mod))
                if not is_provider and any(mod == p_mod or mod.startswith(p_mod + ".") for p_mod in ["blpapi", "pdblp", "WindPy"]):
                    violations.append((rel_path, mod))
    return violations


def test_no_forbidden_data_access_imports():
    root = Path("src")
    storage_paths = {Path("src/data/access/storage"), Path("src/data/access/connections.py"), Path("src/data/access/admin.py"), Path("src/data/access/trading.py"), Path("src/data/access/reference.py"), Path("src/data/access/datasets.py"), Path("src/data/access/providers/seasonality_store.py"), Path("src/data/ingestion"), Path("src/core/dao.py"), Path("src/core/db_pool.py"), Path("src/data/s_data_load.py"), Path("src/data/s_sql.py"), Path("src/data/data_loader.py"), Path("src/data/parquet_manager.py"), Path("src/data/precompute_dashboard.py"), Path("src/risk/riskv_db.py"), Path("src/strategies/signal_db.py"), Path("src/strategies/CBBC_sql.py"), Path("src/strategies/Warrant_sql.py"), Path("src/pricing/ql_opt.py"), Path("src/data/etf_flows.py")}
    provider_paths = {Path("src/data/access/providers"), Path("src/data/windpy_wrapper.py"), Path("src/data/windpy_worker.py"), Path("src/core/api_bloomberg.py")}
    legacy_pending = {
        "src/backtest/gptbt.py",
        "src/dashboard/pikachu.py",
        "src/dashboard/utils.py",
        "src/dashboard/utils/__init__.py",
        "src/dashboard/engines/idea_engine.py",
        "src/data/macro_storage.py",
        "src/data/Multi_dm.py",
        "src/data/s_data_analysis.py",
        "src/data/s_data_hub.py",
        "src/data/s_data_plot.py",
        "src/data/s_data_prep.py",
        "src/strategies/China_routine.py",
        "src/strategies/macro_bt.py",
    }
    violations = scan_imports(root, allowed_storage=storage_paths, allowed_providers=provider_paths, legacy_pending=legacy_pending)
    assert violations == []
