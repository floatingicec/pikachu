import pytest
from src.dash_app.tabs import monte_carlo_tab, rates_rv_scanner_tab, vision_quant_tab, quantlib_tab, macro_surprise_tab


def test_monte_carlo_figures_have_traces():
    fig1 = monte_carlo_tab._default_mc_path_fig("Test Paths")
    assert len(fig1.data) >= 1
    fig2 = monte_carlo_tab._default_mc_dist_fig("Test Dist")
    assert len(fig2.data) >= 1


def test_vision_quant_figure_has_traces():
    fig = vision_quant_tab._default_vision_chart()
    assert len(fig.data) >= 1


def test_quantlib_figure_has_traces():
    fig = quantlib_tab._empty_figure("Test")
    assert len(fig.data) >= 1


def test_macro_surprise_figure_has_traces():
    fig = macro_surprise_tab._default_macro_details_fig()
    assert len(fig.data) >= 1
