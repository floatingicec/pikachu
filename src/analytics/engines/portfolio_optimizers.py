"""Portfolio optimization helpers and Black-Litterman view text parser."""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

_ABS_VIEW_RE = re.compile(
    r"^\s*([A-Za-z0-9._+/ -]+?)\s*:\s*([+-]?\d+(?:\.\d+)?)\s*%?"
    r"(?:\s*@\s*(\d+(?:\.\d+)?)\s*%?)?\s*$"
)
_REL_VIEW_RE = re.compile(
    r"^\s*([A-Za-z0-9._+/ -]+?)\s*(?:>|-)\s*([A-Za-z0-9._+/ -]+?)\s*:\s*"
    r"([+-]?\d+(?:\.\d+)?)\s*%?(?:\s*@\s*(\d+(?:\.\d+)?)\s*%?)?\s*$"
)


def _normalize_pct(raw_val: str, default_scale: float = 100.0) -> float:
    val = float(raw_val)
    return val / default_scale if abs(val) > 1.0 or "%" in raw_val else val


def _normalize_confidence(raw_conf: Optional[str]) -> float:
    if raw_conf is None:
        return 0.50
    val = float(raw_conf)
    conf = val / 100.0 if val > 1.0 else val
    return max(0.05, min(0.99, conf))


def parse_bl_views_text(
    views_text: Optional[str],
    tickers: Optional[List[str]] = None,
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Parse Black-Litterman absolute/relative macro views from newline-separated text.

    Supported formats (one view per line):
      - Absolute: ``SPX: +8% @ 80%``
      - Relative: ``SPX > US10Y: +4% @ 65%``

    Returns:
      ``(parsed_views, warnings)`` where ``parsed_views`` is a list of structured
      view dictionaries and ``warnings`` lists malformed lines or unknown tickers.
    """
    if not views_text or not str(views_text).strip():
        return [], []

    known_upper = {str(t).strip().upper(): str(t).strip() for t in (tickers or [])}
    parsed: List[Dict[str, Any]] = []
    warnings: List[str] = []

    for line_no, raw_line in enumerate(str(views_text).splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue

        rel_match = _REL_VIEW_RE.match(line)
        if rel_match:
            long_tk = rel_match.group(1).strip().upper()
            short_tk = rel_match.group(2).strip().upper()
            ret_val = float(rel_match.group(3)) / 100.0
            conf = _normalize_confidence(rel_match.group(4))
            if known_upper:
                missing = [t for t in (long_tk, short_tk) if t not in known_upper]
                if missing:
                    warnings.append(f"Line {line_no}: unknown ticker(s) {', '.join(missing)}")
                    continue
                long_tk = known_upper[long_tk]
                short_tk = known_upper[short_tk]
            parsed.append({
                "type": "relative",
                "long": long_tk,
                "short": short_tk,
                "asset": f"{long_tk} > {short_tk}",
                "expected_return": ret_val,
                "confidence": conf,
                "raw": line,
            })
            continue

        abs_match = _ABS_VIEW_RE.match(line)
        if abs_match:
            asset_tk = abs_match.group(1).strip().upper()
            ret_val = float(abs_match.group(2)) / 100.0
            conf = _normalize_confidence(abs_match.group(3))
            if known_upper:
                if asset_tk not in known_upper:
                    warnings.append(f"Line {line_no}: unknown ticker {asset_tk}")
                    continue
                asset_tk = known_upper[asset_tk]
            parsed.append({
                "type": "absolute",
                "asset": asset_tk,
                "long": asset_tk,
                "short": None,
                "expected_return": ret_val,
                "confidence": conf,
                "raw": line,
            })
            continue

        warnings.append(f"Line {line_no}: could not parse view '{line}'")

    return parsed, warnings


__all__ = ["parse_bl_views_text"]
