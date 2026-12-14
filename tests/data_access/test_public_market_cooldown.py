from unittest.mock import patch

import requests

import src.data.access.providers.public_market as pm


def test_fred_csv_ssl_error_triggers_cooldown_without_disabling_tls():
    pm._reset_host_cooldowns()
    try:
        err = requests.exceptions.SSLError("certificate verify failed: unable to get local issuer certificate")
        with patch.object(pm.requests, "get", side_effect=err) as mock_get:
            df1 = pm._fetch_fred_csv("DEXJPUS")
            df2 = pm._fetch_fred_csv("DEXUSEU")

        assert df1.empty
        assert df2.empty
        # Second call is short-circuited by the host cooldown
        assert mock_get.call_count == 1
        kwargs = mock_get.call_args.kwargs
        assert kwargs.get("verify") is True
        assert kwargs.get("timeout") is not None
        assert pm._is_host_in_cooldown("fred") is True
    finally:
        pm._reset_host_cooldowns()


def test_yahoo_chart_ssl_error_triggers_isolated_host_cooldown():
    pm._reset_host_cooldowns()
    try:
        err = requests.exceptions.SSLError("certificate verify failed")
        with patch.object(pm.requests, "get", side_effect=err) as mock_get:
            df1 = pm._fetch_yahoo_chart("JPY=X")
            df2 = pm._fetch_yahoo_chart("EURUSD=X")

        assert df1.empty
        assert df2.empty
        assert mock_get.call_count == 1
        kwargs = mock_get.call_args.kwargs
        assert kwargs.get("verify") is True
        assert kwargs.get("verify") is not False
        assert pm._is_host_in_cooldown("yahoo") is True
        assert pm._is_host_in_cooldown("fred") is False
        assert pm._is_host_in_cooldown("cftc") is False
    finally:
        pm._reset_host_cooldowns()
