import importlib
from datetime import date

from src.dashboard.curve_hub_models import HubAssetCapabilities, HubRecord, HubSnapshot


hub = importlib.import_module("src.dashboard.curve_hub_tab")


class DummyRatesAdapter:
    asset_class = "rates"
    capabilities = HubAssetCapabilities(
        supports_members=True,
        supports_status=True,
        supports_refresh=True,
    )

    def list_records(self):
        return [
            HubRecord(
                asset_class="rates",
                structure_key="USD-IRS",
                label="USD-IRS | USD IRS",
                filters={"region": "G10", "currency": "USD", "curve_type": "IRS"},
                detail_text="G10 | 25 snapshots | BBG YCSW0049 Index",
            )
        ]

    def load_dates(self, structure_key):
        return [date(2026, 7, 3)]

    def load_snapshot(self, structure_key, as_of_date, options=None):
        return HubSnapshot(
            asset_class="rates",
            structure_key=structure_key,
            label="USD-IRS",
            as_of_date=as_of_date,
            x_points=[1.0, 2.0],
            y_points=[4.1, 4.0],
            point_labels=["1Y", "2Y"],
            series_name="Rate",
            meta={"currency": "USD"},
        )


def test_asset_class_options_start_with_rates():
    adapters = {"Rates": DummyRatesAdapter()}

    options = hub._asset_class_options(adapters)

    assert options == ["Rates"]


def test_tabs_for_rates_include_members_and_status():
    caps = HubAssetCapabilities(
        supports_members=True,
        supports_status=True,
        supports_refresh=True,
    )

    assert hub._tab_labels_for_capabilities(caps) == ["View", "Members", "Refresh", "Status"]


def test_tabs_for_non_rates_hide_members_and_status():
    caps = HubAssetCapabilities(
        supports_members=False,
        supports_status=False,
        supports_refresh=True,
    )

    assert hub._tab_labels_for_capabilities(caps) == ["View", "Refresh"]
