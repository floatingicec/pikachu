from src.data.access import DataResult, DataStatus, DataWarning
from src.dash_app.tabs import macro_scoring_tab


def test_macro_scoring_surfaces_dao_availability_warning(monkeypatch):
    class _Datasets:
        def load(self, *_args, **_kwargs):
            return DataResult(
                data=None,
                status=DataStatus.UNAVAILABLE,
                warnings=(
                    DataWarning(
                        code="DATASET_UNAVAILABLE",
                        message="macro scores have not been published",
                        severity="critical",
                    ),
                ),
            )

    class _DAO:
        datasets = _Datasets()

    monkeypatch.setattr(macro_scoring_tab, "dao", _DAO())

    status, payload = macro_scoring_tab.fetch_macro_scores(1)

    assert payload is None
    assert "macro scores have not been published" in str(status)
