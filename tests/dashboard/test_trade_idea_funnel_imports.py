import subprocess
import sys


def test_trade_idea_funnel_imports_without_streamlit_runtime_startup():
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "import src.dash_app.tabs.trade_idea_funnel_tab; print('import-ok')",
        ],
        capture_output=True,
        text=True,
        timeout=8,
    )

    assert proc.returncode == 0, proc.stderr
    assert "import-ok" in proc.stdout
