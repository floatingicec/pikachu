from pathlib import Path
import py_compile


def test_every_python_source_compiles():
    failures = []
    for root in (Path("src"), Path("tests"), Path("sql"), Path("scripts")):
        for path in root.rglob("*.py"):
            try:
                py_compile.compile(str(path), doraise=True)
            except py_compile.PyCompileError as exc:
                failures.append(f"{path}: {exc.msg}")
    assert failures == []
