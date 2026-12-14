"""Shared pytest fixtures for src/tests/ so MariaDB alert & write sandboxing applies everywhere."""

from tests.conftest import (  # noqa: F401
    pytest_collection_modifyitems,
    sandbox_live_issue_store,
)
