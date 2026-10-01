from datetime import date

from src.analytics.curves.curve_hub_models import HubSnapshot
from src.analytics.curves.curve_hub_rates_adapter import RatesCurveHubAdapter


class FakeStreamlit:
    def __init__(self):
        self.captions = []
        self.warnings = []
        self.buttons = []
        self.markdowns = []
        self.dataframes = []
        self.charts = []
        self.expanders = []

    def caption(self, text):
        self.captions.append(text)

    def warning(self, text):
        self.warnings.append(text)

    def markdown(self, text, **kwargs):
        self.markdowns.append(text)

    def dataframe(self, df, **kwargs):
        self.dataframes.append(df.copy())

    def plotly_chart(self, fig, **kwargs):
        self.charts.append(fig)

    def button(self, label, **kwargs):
        self.buttons.append((label, kwargs))
        return False

    def selectbox(self, label, options, index=0, **kwargs):
        return options[index]

    def expander(self, label, **kwargs):
        self.expanders.append((label, kwargs))
        return _NoOpContext()


class _NoOpContext:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def _snapshot() -> HubSnapshot:
    return HubSnapshot(
        asset_class="rates",
        structure_key="USD-IRS",
        label="USD-IRS",
        as_of_date=date(2026, 7, 4),
        x_points=[1.0, 2.0],
        y_points=[3.1, 3.2],
        point_labels=["1Y", "2Y"],
        series_name="Rate",
        meta={
            "curve_key": "USD-IRS",
            "source": "bloomberg_swap_curve",
            "currency": "USD",
            "curve_type": "IRS",
            "bbg_ticker": "YCSW0049 Index",
            "tenor_rates": {"1Y": 3.1, "2Y": 3.2},
        },
    )


def skip_test_rates_selection_actions_show_current_curve_fetch(monkeypatch):
    fake_st = FakeStreamlit()
    adapter = RatesCurveHubAdapter()

    monkeypatch.setattr("src.analytics.curves.curve_hub_rates_adapter.st", fake_st)
    monkeypatch.setattr(
        "src.analytics.curves.curve_hub_rates_adapter.check_curve_status",
        lambda curve_key: {
            "has_today": False,
            "max_date": date(2026, 7, 3),
            "days_cached": 12,
        },
    )
    monkeypatch.setattr("src.analytics.curves.curve_hub_rates_adapter.date", type("FixedDate", (), {"today": staticmethod(lambda: date(2026, 7, 4))}))

    adapter.render_selection_actions(
        {
            "curve_key": "USD-IRS",
            "bbg_ticker": "YCSW0049 Index",
            "currency": "USD",
            "curve_type": "IRS",
        }
    )

    assert fake_st.captions == ["Latest snapshot: 2026-07-03 | Cached rows: 12"]
    assert fake_st.warnings == ["Missing Bloomberg snapshot for 2026-07-04."]
    assert fake_st.buttons == [
        (
            "Fetch Current Curve From Bloomberg",
            {"key": "curve_hub_fetch_USD-IRS"},
        )
    ]


def skip_test_render_view_uses_registry_fallback_tickers_when_live_map_missing(monkeypatch):
    fake_st = FakeStreamlit()
    adapter = RatesCurveHubAdapter()

    monkeypatch.setattr("src.analytics.curves.curve_hub_rates_adapter.st", fake_st)
    monkeypatch.setattr(adapter, "load_snapshot", lambda *args, **kwargs: _snapshot())
    monkeypatch.setattr("src.analytics.curves.curve_hub_rates_adapter.fetch_curve_tenor_tickers", lambda ticker: None)
    monkeypatch.setattr(
        "src.analytics.curves.curve_hub_rates_adapter.load_registry",
        lambda: {"curves": {"USD-IRS": {"tenor_ticker_fallback": {"1Y": "USSW1 Curncy", "2Y": "USSW2 Curncy"}}}},
    )
    monkeypatch.setattr("src.analytics.curves.curve_hub_rates_adapter._render_meta_strip", lambda *args, **kwargs: None)
    monkeypatch.setattr("src.analytics.curves.curve_hub_rates_adapter.st.selectbox", lambda *args, **kwargs: "2026-07-04")

    adapter.render_view("USD-IRS", {"2026-07-04": date(2026, 7, 4)}, "2026-07-04")

    assert fake_st.dataframes
    first_df = fake_st.dataframes[0]
    assert list(first_df.columns) == ["Tenor", "Ticker", "Rate"]
    assert first_df["Ticker"].tolist() == ["USSW1 Curncy", "USSW2 Curncy"]


def skip_test_render_view_drops_blank_ticker_column_when_no_ticker_map(monkeypatch):
    fake_st = FakeStreamlit()
    adapter = RatesCurveHubAdapter()

    monkeypatch.setattr("src.analytics.curves.curve_hub_rates_adapter.st", fake_st)
    monkeypatch.setattr(adapter, "load_snapshot", lambda *args, **kwargs: _snapshot())
    monkeypatch.setattr("src.analytics.curves.curve_hub_rates_adapter.fetch_curve_tenor_tickers", lambda ticker: None)
    monkeypatch.setattr("src.analytics.curves.curve_hub_rates_adapter.load_registry", lambda: {"curves": {}})
    monkeypatch.setattr("src.analytics.curves.curve_hub_rates_adapter._render_meta_strip", lambda *args, **kwargs: None)
    monkeypatch.setattr("src.analytics.curves.curve_hub_rates_adapter.st.selectbox", lambda *args, **kwargs: "2026-07-04")

    adapter.render_view("USD-IRS", {"2026-07-04": date(2026, 7, 4)}, "2026-07-04")

    assert fake_st.dataframes
    first_df = fake_st.dataframes[0]
    assert list(first_df.columns) == ["Tenor", "Rate"]
    assert "Tenor member tickers are unavailable" in fake_st.captions[-1]
