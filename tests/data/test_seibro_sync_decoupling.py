import pytest
from datetime import date, datetime
import pandas as pd
from unittest.mock import patch, MagicMock

from src.data.korea_flows.sync import sync_korea_flows
from src.data.korea_flows.cache import read_data


def test_sync_korea_flows_decouples_seibro_and_includes_offshore_dates(tmp_path):
    """Verify that SEIBRO outbound flows synchronize through the offshore end_date/today
    even when domestic KOSPI index trading date is constrained by a local market holiday (e.g. Oct 8).
    """
    # Simulate DB returning KOSPI only up to 2026-10-08
    mock_engine = MagicMock()
    kospi_meta_df = pd.DataFrame([{"max_d": "2026-10-08"}])
    kospi_hist_df = pd.DataFrame([
        {"trade_date": "2026-10-07", "close_price": 2600.0, "volume": 100000},
        {"trade_date": "2026-10-08", "close_price": 2610.0, "volume": 110000},
    ])
    existing_krx_df = pd.DataFrame([{"trade_date": "2026-10-07"}, {"trade_date": "2026-10-08"}])

import pytest
from datetime import date, datetime
import pandas as pd
from unittest.mock import patch, MagicMock
import duckdb

from src.data.korea_flows.sync import sync_korea_flows
from src.data.korea_flows.cache import read_data


def test_sync_korea_flows_decouples_seibro_and_includes_offshore_dates(tmp_path):
    """Verify that SEIBRO outbound flows synchronize through the offshore end_date/today
    even when domestic KOSPI index trading date is constrained by a local market holiday (e.g. Oct 8).
    """
    # Use isolated test duckdb to avoid lock contention with running Dash server
import pytest
from datetime import date, datetime
import pandas as pd
from unittest.mock import patch, MagicMock
import duckdb

from src.data.korea_flows.sync import sync_korea_flows
from src.data.korea_flows.cache import read_data


def test_sync_korea_flows_decouples_seibro_and_includes_offshore_dates(tmp_path):
    """Verify that SEIBRO outbound flows synchronize through the offshore end_date/today
    even when domestic KOSPI index trading date is constrained by a local market holiday (e.g. Oct 8).
    """
    test_db_path = tmp_path / "test_korea_flows.duckdb"
    
    def fake_get_conn(read_only=False):
        return duckdb.connect(str(test_db_path))

    mock_engine = MagicMock()
    kospi_meta_df = pd.DataFrame([{"max_d": "2026-10-08"}])
    # Domestic KOSPI history strictly ends on 2026-10-08
    kospi_hist_df = pd.DataFrame([
        {"trade_date": "2026-10-07", "close_price": 2600.0, "volume": 100000},
        {"trade_date": "2026-10-08", "close_price": 2610.0, "volume": 110000},
    ])
    existing_krx_df = pd.DataFrame([{"trade_date": "2026-10-07"}, {"trade_date": "2026-10-08"}])

    def mock_read_sql(sql, con, *args, **kwargs):
        sql_str = str(sql)
        if "MAX(trade_date)" in sql_str:
            return kospi_meta_df
        elif "daily_prices" in sql_str and "KOSPI Index" in sql_str:
            return kospi_hist_df
        elif "SELECT DISTINCT trade_date" in sql_str:
            return existing_krx_df
        elif "SELECT trade_date as date" in sql_str:
            return pd.DataFrame([
                {"date": "2026-10-07", "foreign_cash_krw": 100.0, "foreign_futures": 600},
                {"date": "2026-10-08", "foreign_cash_krw": 150.0, "foreign_futures": 700},
            ])
        return pd.DataFrame()

    with patch("pandas.read_sql", side_effect=mock_read_sql), \
         patch("src.data.dao._get_components") as mock_comps, \
         patch("src.data.korea_flows.cache._get_conn", side_effect=fake_get_conn), \
         patch("src.data.korea_flows.cache.get_duckdb_connection", side_effect=fake_get_conn):
        comps_mock = MagicMock()
        comps_mock.query._canonical_store.engine = mock_engine
        mock_comps.return_value = comps_mock

        # Seed existing cache up to 2026-10-08
        from src.data.korea_flows.cache import upsert_data
        upsert_data("seibro", "outbound_flows", pd.DataFrame([{
            "date": "2026-10-08", "buy_amount": 1000.0, "sell_amount": 800.0, "outbound_net_flow": 200.0
        }]))

        # When end_date is specified as 2026-10-09 (or today), SEIBRO must be synchronized
        # up to offshore date 2026-10-09 despite domestic KOSPI ending at 2026-10-08
        res = sync_korea_flows(end_date="2026-10-09", force=True)
        assert res is not None
        assert res.get("status") in ("COMPLETED", "NOOP")

        # Verify SEIBRO data in DuckDB cache reaches 2026-10-09
        seibro_df = read_data("seibro", "outbound_flows", "2026-10-01", "2026-10-09")
        assert not seibro_df.empty, "SEIBRO cache should not be empty"
        max_seibro_d = pd.to_datetime(seibro_df["date"], format="mixed").max().strftime("%Y-%m-%d")
        assert max_seibro_d >= "2026-10-09", f"SEIBRO data should include 2026-10-09, got {max_seibro_d}"



