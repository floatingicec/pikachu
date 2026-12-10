import re

__all__ = ["_tenor_sort_key", "_tenor_to_years"]


def _tenor_sort_key(tenor: str) -> float:
    """Sort tenor labels in true chronological order using absolute year fractions."""
    return _tenor_to_years(tenor)


def _tenor_to_years(tenor: str) -> float:
    """Convert tenor label to numerical years for proportional X-axis plotting."""
    tenor = tenor.strip().upper()
    if tenor in ['O/N', 'ON', 'O/NIGHT']:
        return 1 / 365.0
    if tenor in ['T/N', 'TN']:
        return 2 / 365.0
    if tenor in ['S/N', 'SN']:
        return 3 / 365.0
    if tenor in ['1W', 'SW']:
        return 7 / 365.0

    match = re.match(r'^(\d+)\s*([A-Z]+)$', tenor)
    if match:
        val = float(match.group(1))
        unit = match.group(2)
        if unit in ['D', 'DAY', 'DAYS']:
            return val / 365.0
        if unit in ['W', 'WK', 'WEEKS']:
            return (val * 7) / 365.0
        if unit in ['M', 'MO', 'MTH', 'MONTHS']:
            return val / 12.0
        if unit in ['Y', 'YR', 'YEARS']:
            return val

    try:
        return float(tenor)
    except ValueError:
        return 999.0
