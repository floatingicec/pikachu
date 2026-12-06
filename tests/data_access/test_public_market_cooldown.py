import subprocess
from types import SimpleNamespace
from unittest.mock import patch

import src.data.access.providers.public_market as pm


def test_fred_csv_ssl_exit_60_triggers_cooldown_without_disabling_tls():
    pm._reset_host_cooldowns()
    try:
        err = subprocess.CalledProcessError(60, ["curl.exe"], stderr="SSL certificate problem")
        with patch.object(pm.subprocess, "run", side_effect=err) as mock_run:
            df1 = pm._fetch_fred_csv("DEXJPUS")
            df2 = pm._fetch_fred_csv("DEXUSEU")

        assert df1.empty
        assert df2.empty
        assert mock_run.call_count == 1
        cmd = mock_run.call_args[0][0]
        assert "--connect-timeout" in cmd
        assert "--max-time" in cmd
        assert "-k" not in cmd
        assert "--insecure" not in cmd
    finally:
        pm._reset_host_cooldowns()


def test_yahoo_chart_ssl_exit_60_triggers_isolated_host_cooldown():
    pm._reset_host_cooldowns()
    try:
        fail_proc = SimpleNamespace(returncode=60, stdout="", stderr="SSL certificate problem")
        with patch.object(pm.subprocess, "run", return_value=fail_proc) as mock_run:
            df1 = pm._fetch_yahoo_chart("JPY=X")
            df2 = pm._fetch_yahoo_chart("EURUSD=X")

        assert df1.empty
        assert df2.empty
        assert mock_run.call_count == 1
        assert pm._is_host_in_cooldown("yahoo") is True
        assert pm._is_host_in_cooldown("fred") is False
        assert pm._is_host_in_cooldown("cftc") is False
    finally:
        pm._reset_host_cooldowns()
