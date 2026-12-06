from types import SimpleNamespace
import sys
from unittest.mock import patch

import pandas as pd

from src.data.access.providers import bloomberg as bbg_mod


def test_bdh_empty_inprocess_xbbg_skips_subprocesses():
    client = bbg_mod._LazyLegacyBloombergClient()
    fake_blp = SimpleNamespace(bdh=lambda **kwargs: pd.DataFrame())
    fake_xbbg = SimpleNamespace(blp=fake_blp)

    with (
        patch.object(bbg_mod, "_is_bloomberg_listening", return_value=True),
        patch.dict(sys.modules, {"xbbg": fake_xbbg}),
        patch.object(client, "_try_xbbg_subprocess", side_effect=AssertionError("should not spawn xbbg subprocess")),
        patch.object(client, "_legacy_pdblp_subprocess", side_effect=AssertionError("should not spawn pdblp subprocess")),
    ):
        result = client.bdh(
            ["USDJPY Curncy"], ["close_price"], "20261205", "20261207",
            ovrds=[], elms=[], longdata=False,
        )

    assert isinstance(result, pd.DataFrame)
    assert result.empty


def test_bdh_empty_xbbg_subprocess_skips_pdblp():
    client = bbg_mod._LazyLegacyBloombergClient()
    ok_empty = SimpleNamespace(returncode=0, stdout="", stderr="")

    with (
        patch.object(bbg_mod, "_is_bloomberg_listening", return_value=True),
        patch.object(client, "_try_xbbg_inprocess", return_value=None),
        patch.object(bbg_mod.os.path, "isfile", return_value=True),
        patch.object(bbg_mod.subprocess, "run", return_value=ok_empty) as mock_run,
        patch.object(client, "_legacy_pdblp_subprocess", side_effect=AssertionError("should not spawn pdblp subprocess")),
    ):
        result = client.bdh(
            ["USDJPY Curncy"], ["close_price"], "20261205", "20261207",
            ovrds=[], elms=[], longdata=False,
        )

    assert isinstance(result, pd.DataFrame)
    assert result.empty
    assert mock_run.call_count == 1


def test_bdh_falls_back_to_pdblp_only_when_both_xbbg_loaders_unavailable():
    client = bbg_mod._LazyLegacyBloombergClient()
    expected = pd.DataFrame([{"symbol": "USDJPY Curncy", "trade_date": "2026-12-04", "close_price": 161.09}])

    with (
        patch.object(bbg_mod, "_is_bloomberg_listening", return_value=True),
        patch.object(client, "_try_xbbg_inprocess", return_value=None),
        patch.object(client, "_try_xbbg_subprocess", return_value=None),
        patch.object(client, "_legacy_pdblp_subprocess", return_value=expected) as mock_pdblp,
    ):
        result = client.bdh(
            ["USDJPY Curncy"], ["close_price"], "20261204", "20261204",
            ovrds=[], elms=[], longdata=False,
        )

    assert mock_pdblp.call_count == 1
    assert len(result) == 1


def test_bulkref_empty_inprocess_xbbg_skips_legacy_subprocess():
    client = bbg_mod._LazyLegacyBloombergClient()
    fake_blp = SimpleNamespace(bds=lambda **kwargs: pd.DataFrame())
    fake_xbbg = SimpleNamespace(blp=fake_blp)

    with (
        patch.dict(sys.modules, {"xbbg": fake_xbbg}),
        patch.object(bbg_mod.subprocess, "run", side_effect=AssertionError("should not spawn legacy subprocess")),
    ):
        result = client.bulkref("YCSW0023 Index", "CURVE_TENOR_RATES")

    assert isinstance(result, pd.DataFrame)
    assert result.empty
