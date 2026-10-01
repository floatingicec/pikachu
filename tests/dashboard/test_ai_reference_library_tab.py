from src.dash_app.tabs.ai_reference_library_tab import (
    filter_reference_projects,
    github_reference_projects,
    reference_categories,
)


REQUIRED_FIELDS = {
    "name",
    "repository",
    "url",
    "category",
    "why_useful",
    "borrowable_patterns",
    "fit_for_project",
    "status",
}


def test_github_reference_projects_are_structured_records():
    projects = github_reference_projects()

    assert len(projects) >= 8
    for project in projects:
        assert REQUIRED_FIELDS <= set(project)
        assert project["url"].startswith("https://github.com/")
        assert project["borrowable_patterns"]
        assert project["fit_for_project"]


def test_reference_library_keeps_vibe_trading_as_ai_workflow_reference():
    projects = github_reference_projects()
    vibe = next(project for project in projects if project["repository"] == "HKUDS/Vibe-Trading")

    assert vibe["category"] == "Agentic Trading Workflow"
    assert "AI Command Center" in vibe["fit_for_project"]
    assert "research" in vibe["why_useful"].lower()


def test_reference_categories_are_sorted_and_unique():
    categories = reference_categories(github_reference_projects())

    assert categories == sorted(set(categories))
    assert "Agentic Trading Workflow" in categories


def test_filter_reference_projects_by_category():
    projects = github_reference_projects()
    filtered = filter_reference_projects(projects, category="Backtesting and Trading Engines")

    assert filtered
    assert {project["category"] for project in filtered} == {"Backtesting and Trading Engines"}


def test_reference_library_contains_arcticdb():
    projects = github_reference_projects()
    arctic = next((project for project in projects if project["repository"] == "man-group/ArcticDB"), None)

    assert arctic is not None
    assert arctic["category"] == "Quant Data Infrastructure"
    assert "DataHub" in arctic["fit_for_project"]
    assert "DataFrame" in arctic["why_useful"]

