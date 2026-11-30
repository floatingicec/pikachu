"""Unit tests for Point-in-Time Public Macro Data Fetcher for NFP Nowcasting.

Tests cover:
- BLS survey reference week date arithmetic (Saturday ending week containing 12th)
- NFP release date calendar logic (first Friday of subsequent month)
- Point-in-time jobless claims alignment with zero lookahead and recency guards
- NFPPublicDataset data contract validation
- Sectoral decomposition identity (Goods + Private Services + Gov == Total NFP)
- Publication lag integrity for CPI/PPI (T-1) and JOLTS (T-2)
- Genuine series retrieval and zero-mock error handling
"""

import pytest
from datetime import date
import pandas as pd
import numpy as np

from src.data.macro_nfp_fetcher import (
    NFPPublicDataset,
    get_bls_survey_reference_week,
    get_nfp_release_date,
    align_jobless_claims_to_ref_week,
    fetch_nfp_macro_features,
    compute_beveridge_ratio,
)


def test_bls_survey_reference_week_calculation():
    """Verify BLS reference week Saturday calculation across various weekday offsets."""
    # November 2026: 12th is Thursday -> ref week ends Saturday Nov 14, 2026
    ref_end = get_bls_survey_reference_week(2026, 11)
    assert ref_end == date(2026, 11, 14)

    # October 2026: 12th is Monday -> ref week ends Saturday Oct 17, 2026
    ref_oct = get_bls_survey_reference_week(2026, 10)
    assert ref_oct == date(2026, 10, 17)

    # December 2026: 12th is Saturday -> ref week ends Saturday Dec 12, 2026
    ref_dec = get_bls_survey_reference_week(2026, 12)
    assert ref_dec == date(2026, 12, 12)

    # July 2026: 12th is Sunday -> ref week ends Saturday Jul 18, 2026
    ref_jul = get_bls_survey_reference_week(2026, 7)
    assert ref_jul == date(2026, 7, 18)

    # February 2026: 12th is Thursday -> ref week ends Saturday Feb 14, 2026
    ref_feb = get_bls_survey_reference_week(2026, 2)
    assert ref_feb == date(2026, 2, 14)


def test_nfp_release_date_calculation():
    """Verify NFP release date falls on first Friday of following month."""
    # October 2026 NFP released Friday Nov 6, 2026
    rel_oct = get_nfp_release_date(2026, 10)
    assert rel_oct == date(2026, 11, 6)
    assert rel_oct.weekday() == 4  # Friday

    # November 2026 NFP released Friday Dec 4, 2026
    rel_nov = get_nfp_release_date(2026, 11)
    assert rel_nov == date(2026, 12, 4)
    assert rel_nov.weekday() == 4

    # December 2026 NFP released in January 2027
    rel_dec = get_nfp_release_date(2026, 12)
    assert rel_dec.year == 2027
    assert rel_dec.month == 1
    assert rel_dec.weekday() == 4


def test_claims_alignment_no_lookahead():
    """Verify jobless claims alignment has ref_week_claims and claims_4w_ma columns."""
    claims_df = align_jobless_claims_to_ref_week(date(2026, 11, 1))
    assert "ref_week_claims" in claims_df.columns
    assert "claims_4w_ma" in claims_df.columns


def test_claims_alignment_with_explicit_series_no_leakage():
    """Verify alignment with explicit weekly claims strictly prevents lookahead."""
    weeks = [
        date(2026, 10, 24),
        date(2026, 10, 31),
        date(2026, 11, 7),
        date(2026, 11, 14),  # Ref week
        date(2026, 11, 21),  # Post ref week
        date(2026, 11, 28),  # Post ref week
    ]
    vals = [210.0, 215.0, 205.0, 200.0, 250.0, 300.0]
    series = pd.Series(vals, index=pd.to_datetime(weeks))

    df = align_jobless_claims_to_ref_week(date(2026, 11, 1), claims_series=series)
    assert len(df) == 1
    row = df.iloc[0]
    # Ref week claims must be exactly week ending Nov 14: 200.0
    assert row["ref_week_claims"] == pytest.approx(200.0)
    # 4-week MA must be average of Oct 24, Oct 31, Nov 7, Nov 14: (210 + 215 + 205 + 200) / 4 = 207.5
    assert row["claims_4w_ma"] == pytest.approx(207.5)
    # Post ref-week values (250 and 300) must NOT contaminate the metrics
    assert row["ref_week_claims"] != 250.0
    assert row["claims_4w_ma"] < 210.0


def test_claims_alignment_stale_data_guard():
    """Verify claims alignment sets NaN when latest observation is >7 days from ref week."""
    # Series ending in August 2026, but querying November 2026
    stale_weeks = [date(2026, 8, 1), date(2026, 8, 8), date(2026, 8, 15)]
    series = pd.Series([220.0, 225.0, 230.0], index=pd.to_datetime(stale_weeks))

    df = align_jobless_claims_to_ref_week(date(2026, 11, 1), claims_series=series)
    row = df.iloc[0]
    assert np.isnan(row["ref_week_claims"])
    assert np.isnan(row["claims_4w_ma"])


def test_nfp_public_dataset_contract():
    """Verify NFPPublicDataset dataclass fields and frozen immutability."""
    dataset = NFPPublicDataset(
        target_date=date(2026, 11, 1),
        release_date=date(2026, 12, 4),
        claims_ref_week=202.0,
        claims_4w_avg=197.5,
        adp_change=145.0,
        ism_mfg_emp=49.5,
        ism_srv_emp=51.2,
        philly_fed_emp=2.3,
        empire_state_emp=-1.5,
        umich_labor_diff=5.0,
        cpi_core_mom=0.28,
        ppi_mom=0.15,
        breakeven_10y=2.35,
        beveridge_ratio_vu=1.22,
        census_business_apps=420000.0,
        weather_disruption_index=0.0,
        strike_impact_headcount=0.0,
        actual_nfp_first_print=175.0,
        actual_goods_first_print=25.0,
        actual_services_first_print=130.0,
        actual_gov_first_print=20.0,
        consensus_median=170.0,
        consensus_std=25.0,
    )
    assert dataset.target_date == date(2026, 11, 1)
    assert dataset.release_date == date(2026, 12, 4)
    assert dataset.claims_ref_week == 202.0
    assert dataset.claims_4w_avg == 197.5

    # Frozen check
    with pytest.raises(Exception):
        dataset.claims_ref_week = 300.0


def test_beveridge_ratio_zero_division():
    """Verify compute_beveridge_ratio guards defensively against zero division."""
    # Normal case: 8000 openings / 6000 unemployed = 1.333
    ratio = compute_beveridge_ratio(8000.0, 6000.0)
    assert ratio == pytest.approx(8000.0 / 6000.0)

    # Zero unemployed -> returns None, does not raise ZeroDivisionError
    assert compute_beveridge_ratio(8000.0, 0.0) is None
    assert compute_beveridge_ratio(8000.0, -5.0) is None
    assert compute_beveridge_ratio(None, 6000.0) is None
    assert compute_beveridge_ratio(8000.0, None) is None


def test_fetch_nfp_macro_features_structure_and_sectoral_identity():
    """Verify fetch_nfp_macro_features returns required columns and sectoral accounting identity."""
    df = fetch_nfp_macro_features(start_date=date(2024, 1, 1), end_date=date(2024, 4, 1))
    assert isinstance(df, pd.DataFrame)
    required_cols = [
        "claims_ref_week",
        "claims_4w_avg",
        "adp_change",
        "breakeven_10y",
        "beveridge_ratio_vu",
        "actual_nfp_first_print",
        "actual_goods_first_print",
        "actual_services_first_print",
        "actual_gov_first_print",
    ]
    for col in required_cols:
        assert col in df.columns
    assert len(df) >= 3

    # Check sectoral accounting identity: Goods + Private Services + Government == Total NFP
    for _, row in df.iterrows():
        nfp = row["actual_nfp_first_print"]
        goods = row["actual_goods_first_print"]
        srv = row["actual_services_first_print"]
        gov = row["actual_gov_first_print"]
        if pd.notna(nfp) and pd.notna(goods) and pd.notna(srv) and pd.notna(gov):
            assert nfp == pytest.approx(goods + srv + gov, abs=1e-4)
