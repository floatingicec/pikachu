"""The sole application-facing entry point for unified data access."""

from .access.facade import DataAccessConfigurationError, UnifiedDAO


def _build_default_components():
    """Import concrete integrations only when a caller performs a data operation."""
    from .access.bootstrap import build_default_components

    return build_default_components()


dao = UnifiedDAO(_build_default_components)
unified_dao = dao


__all__ = ["DataAccessConfigurationError", "UnifiedDAO", "dao", "unified_dao"]
