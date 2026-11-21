"""TDD tests for Item 3.1 (ROADMAP.md Critical Security & Safety §1-5):
1. No hardcoded credentials in bootstrap.py, config/.env.example, Warrant_sql.py
2. No pickle.load in src/dash_app/tabs/equity_tab.py
3. Parameterized SQL in src/data/etf_flows.py & identifier validation in src/data/korea_flows/cache.py
4. Safe AST expression evaluation replacing eval() in src/data/computed_registry.py & src/data/s_data_analysis.py
5. Verified SSL CERT_REQUIRED in pikachu_dash.py
"""

from __future__ import annotations

import ast
from pathlib import Path
import pandas as pd
import pytest


def _find_builtin_eval_calls(path: Path) -> list[int]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    lines = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "eval":
            lines.append(node.lineno)
    return lines


def test_no_hardcoded_credentials_in_flagged_files() -> None:
    env_example = Path("config/.env.example").read_text(encoding="utf-8")
    assert "nas-cy" not in env_example
    assert "Dbuser" not in env_example

    warrant_src = Path("src/strategies/Warrant_sql.py").read_text(encoding="utf-8")
    assert "Admin!23456" not in warrant_src
    assert "nassgcy.synology.me" not in warrant_src

    bootstrap_src = Path("src/data/access/bootstrap.py").read_text(encoding="utf-8")
    assert "Admin!23456" not in bootstrap_src


def test_no_pickle_load_in_equity_tab() -> None:
    eq_src = Path("src/dash_app/tabs/equity_tab.py").read_text(encoding="utf-8")
    assert "pickle.load(" not in eq_src, "Insecure pickle.load() must be replaced with JSON serialization in equity_tab.py"
    assert "import pickle" not in eq_src


def test_sql_parameterization_in_etf_flows_and_korea_cache_identifier_guard() -> None:
    etf_src = Path("src/data/etf_flows.py").read_text(encoding="utf-8")
    assert "ticker_list_str" not in etf_src, "Raw f-string IN ('{ticker_list_str}') must use bound SQL parameters"
    assert ":symbol" in etf_src

    from src.data.korea_flows.cache import _validate_identifier

    assert _validate_identifier("krx_investor_flows") == "krx_investor_flows"
    with pytest.raises(ValueError):
        _validate_identifier("krx_flows; DROP TABLE krx_flows--")


def test_computed_registry_and_s_data_analysis_replace_eval_with_safe_ast() -> None:
    assert _find_builtin_eval_calls(Path("src/data/computed_registry.py")) == []
    assert _find_builtin_eval_calls(Path("src/data/s_data_analysis.py")) == []

    from src.data.computed_registry import _eval_formula
    from src.data.s_data_analysis import s_data_analysis

    s1 = pd.Series([10.0, 20.0], index=["2026-01-01", "2026-01-02"])
    s2 = pd.Series([4.0, 5.0], index=["2026-01-01", "2026-01-02"])
    out = _eval_formula("(${A} - ${B}) * 2.0", {"A": s1, "B": s2})
    assert list(out.values) == [12.0, 30.0]

    with pytest.raises(ValueError):
        _eval_formula("__import__('os').system('echo pwned')", {"A": s1})

    df_test = pd.DataFrame({"val": [2.0, 7.0, 12.0]})
    mask = s_data_analysis.df_eval(df_test, ">5 and <10")
    assert list(mask.values) == [False, True, False]


def test_pikachu_dash_ssl_is_scoped_and_never_disables_verification() -> None:
    dash_src = Path("pikachu_dash.py").read_text(encoding="utf-8")
    assert "CERT_NONE" not in dash_src
    assert "_create_unverified_context" not in dash_src
    assert "check_hostname = False" not in dash_src
    assert "PIKACHU_SSL_CERTIFI_FALLBACK" in dash_src
    assert "ssl.create_default_context = _patched_create_default_context" not in dash_src
