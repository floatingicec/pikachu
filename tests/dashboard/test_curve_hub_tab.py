import importlib
from datetime import date

from src.analytics.curves.curve_hub_models import HubAssetCapabilities, HubRecord, HubSnapshot


hub = importlib.import_module("src.dash_app.tabs.curve_hub_tab")


class DummyRatesAdapter:
    asset_class = "rates"
    capabilities = HubAssetCapabilities(
        supports_members=True,
        supports_status=True,
        supports_refresh=True,
    )

    def __init__(self):
        self.render_view_calls = []
        self.render_members_calls = []
        self.render_refresh_calls = []
        self.render_status_calls = []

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

    def render_view(self, selected_key, date_options, selected_date_str):
        self.render_view_calls.append((selected_key, dict(date_options), selected_date_str))

    def render_members(self, selected_record):
        self.render_members_calls.append(dict(selected_record))

    def render_refresh(self, selected_record, filtered_records, all_records):
        self.render_refresh_calls.append(
            (dict(selected_record), list(filtered_records), list(all_records))
        )

    def render_status(self, records):
        self.render_status_calls.append(list(records))


class DummyFxAdapter:
    asset_class = "fx_forwards"
    capabilities = HubAssetCapabilities(
        supports_members=False,
        supports_status=False,
        supports_refresh=True,
    )

    def __init__(self):
        self.list_records_calls = 0
        self.load_dates_calls = []
        self.render_view_calls = []
        self.render_refresh_calls = []

    def list_records(self):
        self.list_records_calls += 1
        return [
            HubRecord(
                asset_class="fx_forwards",
                structure_key="USDCNH",
                label="USDCNH",
                filters={"region": "Asia", "currency": "CNH", "curve_type": "FX"},
                detail_text="Asia | 12 snapshots",
            )
        ]

    def load_dates(self, structure_key):
        self.load_dates_calls.append(structure_key)
        return [date(2026, 7, 3)]

    def load_snapshot(self, structure_key, as_of_date, options=None):
        return HubSnapshot(
            asset_class="fx_forwards",
            structure_key=structure_key,
            label="USDCNH",
            as_of_date=as_of_date,
            x_points=[1 / 12, 0.25],
            y_points=[7.21, 7.24],
            point_labels=["1M", "3M"],
            series_name="Forward Rate",
            meta={"pair": "USDCNH"},
        )

    def render_view(self, selected_key, date_options, selected_date_str):
        self.render_view_calls.append((selected_key, dict(date_options), selected_date_str))

    def render_refresh(self, selected_record, filtered_records, all_records):
        self.render_refresh_calls.append(
            (dict(selected_record), list(filtered_records), list(all_records))
        )


class DummyNoDateFxAdapter(DummyFxAdapter):
    def load_dates(self, structure_key):
        self.load_dates_calls.append(structure_key)
        return []


class _FakeContext:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class FakeStreamlit:
    def __init__(self):
        self.session_state = {}
        self.selectbox_calls = []
        self.tabs_calls = []

    def markdown(self, *args, **kwargs):
        return None

    def warning(self, *args, **kwargs):
        return None

    def info(self, *args, **kwargs):
        return None

    def caption(self, *args, **kwargs):
        return None

    def columns(self, spec):
        return [_FakeContext() for _ in spec]

    def selectbox(self, label, options, index=0, key=None, format_func=None):
        options = list(options)
        self.selectbox_calls.append(
            {
                "label": label,
                "options": options,
                "index": index,
                "key": key,
            }
        )
        if key and key in self.session_state and self.session_state[key] in options:
            return self.session_state[key]
        return options[index]

    def multiselect(self, *args, **kwargs):
        return []

    def text_input(self, *args, **kwargs):
        return ""

    def checkbox(self, *args, **kwargs):
        return False

    def tabs(self, labels):
        labels = list(labels)
        self.tabs_calls.append(labels)
        return [_FakeContext() for _ in labels]


def test_asset_class_options_start_with_rates():
    adapters = {"Rates": DummyRatesAdapter()}

    options = hub._asset_class_options(adapters)

    assert options == ["Rates"]


def test_build_adapters_registers_rates_fx_forwards_and_commodities():
    adapters = hub._build_adapters()

    assert list(adapters.keys())[:3] == ["Rates", "FX Forwards", "Commodity"]
    assert adapters["Rates"].asset_class == "rates"
    assert adapters["FX Forwards"].asset_class == "fx_forwards"
    assert adapters["Commodity"].asset_class == "commodity"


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


def test_empty_records_message_names_selected_asset():
    assert "Rates" in hub._empty_records_message("Rates")
    assert "FX Forwards" in hub._empty_records_message("FX Forwards")
    assert "populate_curve_objects.py" not in hub._empty_records_message("FX Forwards")


def test_render_curve_hub_defaults_to_rates_shell_with_full_rates_tabs(monkeypatch):
    fake_st = FakeStreamlit()
    rates_adapter = DummyRatesAdapter()
    fx_adapter = DummyFxAdapter()

    monkeypatch.setattr(hub, "st", fake_st)
    monkeypatch.setattr(hub, "_build_adapters", lambda: {"FX Forwards": fx_adapter, "Rates": rates_adapter})
    monkeypatch.setattr(hub, "_render_curve_browser_styles", lambda: None)
    monkeypatch.setattr(hub, "_render_curve_view", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("shell should delegate view rendering")), raising=False)
    monkeypatch.setattr(hub, "_render_member_editor", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("shell should delegate members rendering")), raising=False)
    monkeypatch.setattr(hub, "_render_refresh_controls", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("shell should delegate refresh rendering")), raising=False)
    monkeypatch.setattr(hub, "_render_status_panel", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("shell should delegate status rendering")), raising=False)

    hub.render_curve_hub_tab()

    asset_call = fake_st.selectbox_calls[0]
    assert asset_call == {
        "label": "Asset Class",
        "options": ["FX Forwards", "Rates"],
        "index": 1,
        "key": "curve_hub_asset_class",
    }
    assert fake_st.tabs_calls == [["View", "Members", "Refresh", "Status"]]
    assert rates_adapter.render_view_calls == [("USD-IRS", {"2026-07-03": date(2026, 7, 3)}, "2026-07-03")]
    assert len(rates_adapter.render_members_calls) == 1
    assert len(rates_adapter.render_refresh_calls) == 1
    assert len(rates_adapter.render_status_calls) == 1


def test_render_curve_hub_switches_to_selected_asset_class_tabs(monkeypatch):
    fake_st = FakeStreamlit()
    fake_st.session_state["curve_hub_asset_class"] = "FX Forwards"
    rates_adapter = DummyRatesAdapter()
    fx_adapter = DummyFxAdapter()

    monkeypatch.setattr(hub, "st", fake_st)
    monkeypatch.setattr(hub, "_build_adapters", lambda: {"Rates": rates_adapter, "FX Forwards": fx_adapter})
    monkeypatch.setattr(hub, "_render_curve_browser_styles", lambda: None)
    monkeypatch.setattr(hub, "_render_curve_view", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("shell should delegate view rendering")), raising=False)
    monkeypatch.setattr(hub, "_render_refresh_controls", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("shell should delegate refresh rendering")), raising=False)

    hub.render_curve_hub_tab()

    assert fake_st.tabs_calls == [["View", "Refresh"]]
    assert fx_adapter.list_records_calls == 1
    assert fx_adapter.load_dates_calls == ["USDCNH"]
    assert fx_adapter.render_view_calls == [("USDCNH", {"2026-07-03": date(2026, 7, 3)}, "2026-07-03")]
    assert len(fx_adapter.render_refresh_calls) == 1


def test_render_curve_hub_keeps_refresh_available_without_snapshots(monkeypatch):
    fake_st = FakeStreamlit()
    fake_st.session_state["curve_hub_asset_class"] = "FX Forwards"
    fx_adapter = DummyNoDateFxAdapter()

    monkeypatch.setattr(hub, "st", fake_st)
    monkeypatch.setattr(hub, "_build_adapters", lambda: {"FX Forwards": fx_adapter})
    monkeypatch.setattr(hub, "_render_curve_browser_styles", lambda: None)

    hub.render_curve_hub_tab()

    assert fake_st.tabs_calls == [["View", "Refresh"]]
    assert fx_adapter.render_view_calls == []
    assert len(fx_adapter.render_refresh_calls) == 1
