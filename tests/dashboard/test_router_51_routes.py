# -*- coding: utf-8 -*-
import json
from pathlib import Path
from unittest.mock import patch
import pytest

from src.dash_app.router import TAB_MAP
import src.dash_app.components.restart_modal as restart_modal


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_remediation_plan_51_routes_in_tab_map():
    plan_path = PROJECT_ROOT / "remediation_plan.json"
    tabs_dir = PROJECT_ROOT / "src" / "dash_app" / "tabs"
    if plan_path.exists():
        data = json.loads(plan_path.read_text(encoding="utf-8"))
        tasks = data.get("tasks", [])
        assert len(tasks) == 51
        for item in tasks:
            desc = item["description"]
            route = desc.split(" on ")[-1].strip()
            assert route in TAB_MAP, f"Route {route} ({item['id']}) missing from TAB_MAP"
            mod_name = TAB_MAP[route]
            mod_file = tabs_dir / f"{mod_name}.py"
            assert mod_file.exists(), f"Module file {mod_file} for route {route} does not exist"
    else:
        assert len(TAB_MAP) >= 51, f"Expected at least 51 routes in TAB_MAP, found {len(TAB_MAP)}"
        for route, mod_name in TAB_MAP.items():
            mod_file = tabs_dir / f"{mod_name}.py"
            assert mod_file.exists(), f"Module file {mod_file} for route {route} does not exist"


def test_all_tab_map_entries_resolve_to_existing_files():
    tabs_dir = PROJECT_ROOT / "src" / "dash_app" / "tabs"
    for route, mod_name in TAB_MAP.items():
        mod_file = tabs_dir / f"{mod_name}.py"
        assert mod_file.exists(), f"TAB_MAP route {route} points to missing {mod_file}"


def test_restart_modal_imports_and_unc_handling():
    assert hasattr(restart_modal, "sys")
    assert hasattr(restart_modal, "tempfile")

    popen_calls = []

    class ImmediateThread:
        def __init__(self, target=None, daemon=None):
            self.target = target

        def start(self):
            if self.target:
                self.target()

    def fake_popen(cmd, **kwargs):
        popen_calls.append((cmd, kwargs))

    with patch.object(restart_modal.threading, "Thread", ImmediateThread), \
         patch.object(restart_modal.time, "sleep", lambda _: None), \
         patch.object(restart_modal.os.path, "exists", lambda p: True), \
         patch.object(restart_modal.subprocess, "Popen", side_effect=fake_popen):
        restart_modal.trigger_detached_restart(delay_seconds=0.0)

    assert len(popen_calls) == 1
    _, kwargs = popen_calls[0]
    assert "cwd" in kwargs
    assert not str(kwargs["cwd"]).startswith("\\\\"), f"cwd should not be a UNC path: {kwargs['cwd']}"


def test_display_page_error_boundary_and_404():
    from src.dash_app.router import display_page

    # 404 test
    not_found = display_page("/non-existent-route-xyz")
    assert not_found is not None
    assert "404" in str(not_found)

    # Error boundary test
    with patch("importlib.import_module") as mock_import:
        class BuggyModule:
            @staticmethod
            def layout():
                raise RuntimeError("Simulated crash in layout()")

        mock_import.return_value = BuggyModule()
        err_div = display_page("/database")
        assert err_div is not None
        assert "Service Offline" in str(err_div)
        assert "Simulated crash in layout()" in str(err_div)
