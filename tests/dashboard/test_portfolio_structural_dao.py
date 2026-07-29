import inspect

from src.dashboard.engines import portfolio_engine


def test_structural_pricer_receives_portfolio_engine_dao():
    source = inspect.getsource(
        portfolio_engine.PortfolioEngine._value_position_structurally
    )

    assert "data_access=self._dao" in source
