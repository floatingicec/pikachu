"""Shadow parity comparison utilities for legacy vs unified DAO outputs."""

from dataclasses import dataclass, field
from typing import Any
import numpy as np
import pandas as pd


@dataclass(frozen=True)
class ParityReport:
    dataset_id: str
    passed: bool
    legacy_rows: int
    unified_rows: int
    coverage_delta: float
    value_mismatches: int
    details: dict[str, Any] = field(default_factory=dict)


def compare_frames(
    legacy_df: pd.DataFrame | None,
    unified_df: pd.DataFrame | None,
    *,
    dataset_id: str = "default",
    tolerance_bps: float = 5.0,
) -> ParityReport:
    if legacy_df is None or unified_df is None:
        both_none = legacy_df is None and unified_df is None
        return ParityReport(
            dataset_id=dataset_id,
            passed=both_none,
            legacy_rows=0 if legacy_df is None else len(legacy_df),
            unified_rows=0 if unified_df is None else len(unified_df),
            coverage_delta=0.0 if both_none else 1.0,
            value_mismatches=0 if both_none else 1,
            details={"error": "One or both frames were None"},
        )

    leg_n = len(legacy_df)
    uni_n = len(unified_df)
    cov_delta = abs(leg_n - uni_n) / max(leg_n, uni_n, 1)

    common_cols = [c for c in legacy_df.columns if c in unified_df.columns]
    mismatches = 0
    tol_frac = tolerance_bps / 10000.0

    for col in common_cols:
        s_leg = pd.to_numeric(legacy_df[col], errors="coerce")
        s_uni = pd.to_numeric(unified_df[col], errors="coerce")
        if s_leg.dropna().empty or s_uni.dropna().empty:
            continue
        align_leg, align_uni = s_leg.align(s_uni, join="inner")
        if align_leg.empty:
            continue
        diff = np.abs(align_leg.values - align_uni.values)
        denom = np.maximum(np.abs(align_leg.values), 1e-8)
        rel_diff = diff / denom
        mismatches += int(np.sum(rel_diff > tol_frac))

    passed = (cov_delta == 0.0) and (mismatches == 0)
    return ParityReport(
        dataset_id=dataset_id,
        passed=passed,
        legacy_rows=leg_n,
        unified_rows=uni_n,
        coverage_delta=cov_delta,
        value_mismatches=mismatches,
        details={"common_columns": common_cols},
    )
